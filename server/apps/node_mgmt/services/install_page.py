"""安装维护页：当前云区域、当前组织下的远程任务、手动安装和批量命令。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.core.exceptions.base_app_exception import ValidationAppException
from apps.core.logger import node_mgmt_logger as logger
from apps.core.models.maintainer_info import maintainer_kwargs
from apps.node_mgmt.constants.installer import InstallerConstants
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.constants.package import PackageConstants
from apps.node_mgmt.models import Node, PackageVersion
from apps.node_mgmt.models.installer import (
    ControllerBulkAttempt,
    ControllerBulkBatch,
    ControllerManualInstall,
    ControllerManualInstallHost,
    ControllerTask,
    ControllerTaskNode,
)
from apps.node_mgmt.services.bulk_install import ACCEPTED_STATUSES, BulkInstallService
from apps.node_mgmt.services.installer import InstallerService
from apps.node_mgmt.utils.task_result_schema import normalize_task_result_for_read

PAGE_SIZE_DEFAULT = 20
PAGE_SIZE_MAX = 100
ADJUST_SUCCESS_COUNTS = frozenset({10, 50, 100, 500, 1000})
REMOTE_TYPES = ("install", "uninstall")
IN_PROGRESS_STATUSES = frozenset({"", "waiting", "running"})
RETRYABLE_STATUSES = frozenset({"error", "timeout", "cancelled"})
_SECRET_KEYS = frozenset({"password", "private_key", "passphrase", "token", "command"})

ADJUSTED_LOG = "install page bulk batch adjusted batch_id=%s"
RETRY_LOG = "install page remote retry accepted task_id=%s node_count=%s"
EXPIRED_LOG = "install page marked expired bulk batches count=%s"
MANUAL_LOG = "install page manual install recorded record_id=%s host_count=%s"
_UNKNOWN_CONTROLLER_VERSION = "unknown"
_BULK_STATUSES = frozenset(
    {
        InstallerConstants.BULK_STATUS_ACTIVE,
        InstallerConstants.BULK_STATUS_EXPIRED,
        InstallerConstants.BULK_STATUS_REVOKED,
        InstallerConstants.BULK_STATUS_DISABLED,
    }
)
_ARCHITECTURES = frozenset({NodeConstants.X86_64_ARCH, NodeConstants.ARM64_ARCH})
_OPERATING_SYSTEMS = frozenset({NodeConstants.LINUX_OS, NodeConstants.WINDOWS_OS})


@dataclass(frozen=True)
class InstallPageFilters:
    ip: str = ""
    os: str = ""
    package_version: str = ""
    cpu_architecture: str = ""
    status: str = ""
    created_from: datetime | None = None
    created_to: datetime | None = None
    expires_from: datetime | None = None
    expires_to: datetime | None = None


def parse_page(page, page_size) -> tuple[int, int]:
    parsed_page = _positive_int(1 if page in (None, "") else page, "分页参数不合法")
    parsed_size = _positive_int(PAGE_SIZE_DEFAULT if page_size in (None, "") else page_size, "分页参数不合法")
    if parsed_size > PAGE_SIZE_MAX:
        raise ValidationAppException("分页参数不合法")
    return parsed_page, parsed_size


def parse_cloud_region_id(value) -> int:
    return _positive_int(value, "云区域不合法")


def parse_install_page_filters(params, *, kind: str) -> InstallPageFilters:
    created_from, created_to = _time_window(params, "created_from", "created_to")
    expires_from, expires_to = (None, None)
    cpu_architecture = ""
    status = ""
    if kind == "bulk":
        expires_from, expires_to = _time_window(params, "expires_from", "expires_to")
        status = _choice(params.get("status"), _BULK_STATUSES, "状态不合法")
    if kind == "manual":
        cpu_architecture = _choice(params.get("cpu_architecture"), _ARCHITECTURES, "CPU 架构不合法")
    return InstallPageFilters(
        ip=str(params.get("ip") or "").strip(),
        os=_choice(params.get("os"), _OPERATING_SYSTEMS, "操作系统不合法"),
        package_version=_package_version(params.get("package_version")),
        cpu_architecture=cpu_architecture,
        status=status,
        created_from=created_from,
        created_to=created_to,
        expires_from=expires_from,
        expires_to=expires_to,
    )


def _positive_int(value, message: str) -> int:
    if isinstance(value, bool):
        raise ValidationAppException(message)
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValidationAppException(message) from None
    if number < 1:
        raise ValidationAppException(message)
    return number


def _choice(value, allowed: frozenset[str], message: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if text not in allowed:
        raise ValidationAppException(message)
    return text


def _package_version(value) -> str:
    text = str(value or "").strip()
    if len(text) > 100:
        raise ValidationAppException("包版本不合法")
    return text


def _parse_filter_time(value) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    parsed = parse_datetime(text)
    if parsed is None:
        raise ValidationAppException("时间不合法")
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def _time_window(params, start_key: str, end_key: str) -> tuple[datetime | None, datetime | None]:
    start = _parse_filter_time(params.get(start_key))
    end = _parse_filter_time(params.get(end_key))
    if start is not None and end is not None and start > end:
        raise ValidationAppException("时间不合法")
    return start, end


def _apply_time_window(queryset, field: str, start: datetime | None, end: datetime | None):
    if start is not None:
        queryset = queryset.filter(**{f"{field}__gte": start})
    if end is not None:
        queryset = queryset.filter(**{f"{field}__lte": end})
    return queryset


def _version_tokens(value: str) -> list[str]:
    return [token for token in (part.strip() for part in str(value or "").split(",")) if token and token != _UNKNOWN_CONTROLLER_VERSION]


def _page_payload(total: int, page: int, page_size: int, items: list) -> dict:
    return {"count": total, "page": page, "page_size": page_size, "items": items}


def _strip_secrets(value):
    if isinstance(value, dict):
        return {key: _strip_secrets(child) for key, child in value.items() if str(key).lower() not in _SECRET_KEYS}
    if isinstance(value, list):
        return [_strip_secrets(item) for item in value]
    return value


def _public_result(result):
    return _strip_secrets(normalize_task_result_for_read(_strip_secrets(result)))


class InstallPageService:
    @staticmethod
    def list_remote_tasks(
        *,
        cloud_region_id: int,
        organization_id: int,
        task_type: str,
        page: int,
        page_size: int,
        filters: InstallPageFilters | None = None,
    ) -> dict:
        selected = filters or InstallPageFilters()
        task_ids = _visible_remote_task_ids(cloud_region_id, organization_id, task_type)
        if selected.created_from is not None or selected.created_to is not None:
            task_ids = set(
                _apply_time_window(
                    ControllerTask.objects.filter(id__in=task_ids),
                    "created_at",
                    selected.created_from,
                    selected.created_to,
                ).values_list("id", flat=True)
            )
        if selected.ip or selected.os or selected.package_version:
            task_ids = _remote_ids_for_host_filters(
                task_ids,
                organization_id,
                selected.ip,
                selected.os,
                selected.package_version,
            )
        queryset = ControllerTask.objects.filter(id__in=task_ids).order_by("-created_at", "-id")
        total = queryset.count()
        tasks = list(queryset[(page - 1) * page_size : page * page_size])
        return _page_payload(total, page, page_size, _remote_task_items(tasks, organization_id))

    @staticmethod
    def get_visible_remote_task(task_id: int, cloud_region_id: int, organization_id: int) -> ControllerTask | None:
        task = ControllerTask.objects.filter(id=task_id, cloud_region_id=cloud_region_id, type__in=REMOTE_TYPES).first()
        if task is None:
            return None
        if task.organization_id is not None:
            if task.organization_id != organization_id:
                return None
            return task
        if _legacy_task_matches(task.id, organization_id):
            return task
        return None

    @staticmethod
    def visible_remote_nodes(task: ControllerTask, organization_id: int) -> list[ControllerTaskNode]:
        nodes = list(ControllerTaskNode.objects.filter(task_id=task.id).order_by("id"))
        if task.organization_id is not None:
            if task.organization_id != organization_id:
                return []
            return nodes
        return [node for node in nodes if organization_id in ControllerTaskNode.normalized_organizations(node.organizations)]

    @staticmethod
    def list_remote_nodes(*, task: ControllerTask, organization_id: int, page: int, page_size: int) -> dict:
        nodes = InstallPageService.visible_remote_nodes(task, organization_id)
        total = len(nodes)
        start = (page - 1) * page_size
        page_nodes = nodes[start : start + page_size]
        return _page_payload(total, page, page_size, [_remote_node_item(node) for node in page_nodes])

    @staticmethod
    def assert_retryable(task: ControllerTask, nodes: list[ControllerTaskNode]) -> None:
        if task.type != "install":
            raise ValidationAppException("卸载任务不能重试")
        for node in nodes:
            if InstallerService.requires_manual_recovery(node.result):
                raise ValidationAppException("Manual recovery is required before this node can be retried")
        for node in nodes:
            if node.status not in RETRYABLE_STATUSES:
                raise ValidationAppException("只能重试失败的安装")

    @staticmethod
    def record_manual_install(
        *,
        cloud_region_id: int,
        organization_id: int,
        package_version_id: int,
        operating_system: str,
        cpu_architecture: str,
        hosts: list[dict],
        username: str,
        domain: str,
    ) -> int:
        record = ControllerManualInstall.objects.create(
            cloud_region_id=cloud_region_id,
            organization_id=organization_id,
            package_version_id=package_version_id,
            os=operating_system,
            cpu_architecture=cpu_architecture or "",
            **maintainer_kwargs(operator=(username or "")[:32], domain=domain or "domain.com"),
        )
        ControllerManualInstallHost.objects.bulk_create(
            [
                ControllerManualInstallHost(
                    record=record,
                    ip=str(host.get("ip") or "")[:100],
                    node_name=str(host.get("node_name") or "")[:200],
                    node_id=str(host.get("node_id") or "")[:100],
                )
                for host in hosts
            ]
        )
        logger.info(MANUAL_LOG, record.id, len(hosts))
        return record.id

    @staticmethod
    def list_manual_installs(
        *,
        cloud_region_id: int,
        organization_id: int,
        page: int,
        page_size: int,
        filters: InstallPageFilters | None = None,
    ) -> dict:
        selected = filters or InstallPageFilters()
        queryset = ControllerManualInstall.objects.filter(cloud_region_id=cloud_region_id, organization_id=organization_id)
        queryset = _apply_time_window(queryset, "created_at", selected.created_from, selected.created_to)
        if selected.os:
            queryset = queryset.filter(os=selected.os)
        if selected.cpu_architecture:
            queryset = queryset.filter(cpu_architecture=selected.cpu_architecture)
        if selected.package_version:
            queryset = queryset.filter(package_version_id__in=_package_ids(selected.package_version))
        if selected.ip:
            record_ids = ControllerManualInstallHost.objects.filter(
                ip=selected.ip,
                record__cloud_region_id=cloud_region_id,
                record__organization_id=organization_id,
            ).values_list("record_id", flat=True)
            queryset = queryset.filter(id__in=record_ids)
        queryset = queryset.order_by("-created_at", "-id")
        total = queryset.count()
        records = list(queryset[(page - 1) * page_size : page * page_size])
        return _page_payload(total, page, page_size, _manual_items(records))

    @staticmethod
    def list_manual_hosts(*, record_id: int, cloud_region_id: int, organization_id: int, page: int, page_size: int) -> dict | None:
        record = ControllerManualInstall.objects.filter(
            id=record_id,
            cloud_region_id=cloud_region_id,
            organization_id=organization_id,
        ).first()
        if record is None:
            return None
        queryset = record.hosts.order_by("id")
        total = queryset.count()
        hosts = list(queryset[(page - 1) * page_size : page * page_size])
        existing = _existing_node_ids([host.node_id for host in hosts])
        now = timezone.now()
        items = [
            {
                "id": host.id,
                "ip": host.ip,
                "node_name": host.node_name,
                "node_id": host.node_id,
                "status": _manual_status(record.created_at, host.node_id, existing, now),
            }
            for host in hosts
        ]
        return _page_payload(total, page, page_size, items)

    @staticmethod
    def list_bulk_batches(
        *,
        cloud_region_id: int,
        organization_id: int,
        page: int,
        page_size: int,
        filters: InstallPageFilters | None = None,
    ) -> dict:
        selected = filters or InstallPageFilters()
        _mark_expired_batches(cloud_region_id, organization_id)
        queryset = ControllerBulkBatch.objects.filter(cloud_region_id=cloud_region_id, organization_id=organization_id)
        queryset = _apply_time_window(queryset, "created_at", selected.created_from, selected.created_to)
        queryset = _apply_time_window(queryset, "expires_at", selected.expires_from, selected.expires_to)
        if selected.status:
            queryset = queryset.filter(status=selected.status)
        if selected.os or selected.package_version:
            packages = PackageVersion.objects.all()
            if selected.os:
                packages = packages.filter(os=selected.os)
            if selected.package_version:
                packages = packages.filter(version=selected.package_version)
            queryset = queryset.filter(package_version_id__in=packages.values_list("id", flat=True))
        if selected.ip:
            batch_ids = ControllerBulkAttempt.objects.filter(
                ip=selected.ip,
                batch__cloud_region_id=cloud_region_id,
                batch__organization_id=organization_id,
            ).values_list("batch_id", flat=True)
            queryset = queryset.filter(id__in=batch_ids)
        queryset = queryset.annotate(
            accepted_count=Count("attempts", filter=Q(attempts__status__in=ACCEPTED_STATUSES)),
        ).order_by("-created_at", "-id")
        total = queryset.count()
        batches = list(queryset[(page - 1) * page_size : page * page_size])
        return _page_payload(total, page, page_size, _bulk_items(batches))

    @staticmethod
    def list_bulk_attempts(*, batch: ControllerBulkBatch, page: int, page_size: int) -> dict:
        queryset = batch.attempts.order_by("id")
        total = queryset.count()
        attempts = list(queryset[(page - 1) * page_size : page * page_size])
        items = [
            {
                "id": attempt.id,
                "ip": attempt.ip,
                "node_name": attempt.node_name,
                "cpu_architecture": attempt.cpu_architecture,
                "status": attempt.status,
                "message": attempt.message,
            }
            for attempt in attempts
        ]
        return _page_payload(total, page, page_size, items)

    @staticmethod
    def adjust_batch(batch: ControllerBulkBatch, *, expires_in_days: int, max_success_count: int, package_id: int) -> dict:
        if expires_in_days < InstallerConstants.BULK_MIN_EXPIRE_DAYS or expires_in_days > InstallerConstants.BULK_MAX_EXPIRE_DAYS:
            raise ValidationAppException("到期天数必须在 1 到 1095 之间")
        if max_success_count not in ADJUST_SUCCESS_COUNTS:
            raise ValidationAppException("成功台数不在可选范围内")
        with transaction.atomic():
            locked = ControllerBulkBatch.objects.select_for_update().get(pk=batch.pk)
            if locked.status in {InstallerConstants.BULK_STATUS_REVOKED, InstallerConstants.BULK_STATUS_DISABLED}:
                raise ValidationAppException("已撤销或已停用的批量命令不能调整")
            current = PackageVersion.objects.filter(id=locked.package_version_id).only("os").first()
            operating_system = current.os if current is not None else ""
            replacement = _replacement_package(package_id, operating_system)
            if replacement is None:
                raise ValidationAppException("没有匹配的控制器版本")
            expires_at = locked.created_at + timedelta(days=expires_in_days)
            now = timezone.now()
            if now >= expires_at:
                status = InstallerConstants.BULK_STATUS_EXPIRED
            elif locked.status == InstallerConstants.BULK_STATUS_EXPIRED:
                status = InstallerConstants.BULK_STATUS_ACTIVE
            else:
                status = locked.status
            locked.expires_at = expires_at
            locked.max_success_count = max_success_count
            locked.package_version_id = replacement.id
            locked.status = status
            locked.updated_at = now
            locked.save(
                update_fields=["expires_at", "max_success_count", "package_version_id", "status", "updated_at"],
            )
        logger.info(ADJUSTED_LOG, locked.id)
        return {
            "id": locked.id,
            "cloud_region_id": locked.cloud_region_id,
            "status": locked.status,
            "expires_at": locked.expires_at.isoformat(),
            "max_success_count": locked.max_success_count,
            "package_version_id": locked.package_version_id,
            "expires_in_days": expires_in_days,
        }


def _visible_remote_task_ids(cloud_region_id: int, organization_id: int, task_type: str) -> set[int]:
    types = [task_type] if task_type else list(REMOTE_TYPES)
    owned = set(
        ControllerTask.objects.filter(
            cloud_region_id=cloud_region_id,
            organization_id=organization_id,
            type__in=types,
        ).values_list("id", flat=True)
    )
    legacy_ids = set()
    rows = ControllerTaskNode.objects.filter(
        task__cloud_region_id=cloud_region_id,
        task__organization_id__isnull=True,
        task__type__in=types,
    ).values_list("task_id", "organizations")
    for task_id, organizations in rows:
        if organization_id in ControllerTaskNode.normalized_organizations(organizations):
            legacy_ids.add(task_id)
    return owned | legacy_ids


def _legacy_task_matches(task_id: int, organization_id: int) -> bool:
    rows = ControllerTaskNode.objects.filter(task_id=task_id).values_list("organizations", flat=True)
    return any(organization_id in ControllerTaskNode.normalized_organizations(organizations) for organizations in rows)


def _package_ids(version: str):
    return PackageVersion.objects.filter(version=version).values_list("id", flat=True)


def _task_node_visible(task: ControllerTask, node: ControllerTaskNode, organization_id: int) -> bool:
    if task.organization_id is not None:
        return task.organization_id == organization_id
    return organization_id in ControllerTaskNode.normalized_organizations(node.organizations)


def _remote_ids_for_host_filters(
    task_ids: set[int],
    organization_id: int,
    ip: str,
    operating_system: str,
    package_version: str,
) -> set[int]:
    if not task_ids:
        return set()
    tasks = {task.id: task for task in ControllerTask.objects.filter(id__in=task_ids)}
    version_ids = set(_package_ids(package_version)) if package_version else set()
    matched = set()
    pending = []
    for task in tasks.values():
        if package_version and task.type == "install" and task.package_version_id not in version_ids:
            continue
        if ip or operating_system or (package_version and task.type != "install"):
            pending.append(task.id)
            continue
        matched.add(task.id)
    if not pending:
        return matched
    nodes = ControllerTaskNode.objects.filter(task_id__in=pending)
    if ip:
        nodes = nodes.filter(ip=ip)
    if operating_system:
        nodes = nodes.filter(os=operating_system)
    for node in nodes:
        task = tasks.get(node.task_id)
        if task is None or not _task_node_visible(task, node, organization_id):
            continue
        if package_version and task.type != "install" and package_version not in _version_tokens(node.controller_version):
            continue
        matched.add(task.id)
    return matched


def _remote_task_items(tasks: list[ControllerTask], organization_id: int) -> list[dict]:
    if not tasks:
        return []
    grouped: dict[int, list[ControllerTaskNode]] = {}
    for node in ControllerTaskNode.objects.filter(task_id__in=[task.id for task in tasks]).order_by("id"):
        grouped.setdefault(node.task_id, []).append(node)
    package_ids = [task.package_version_id for task in tasks if task.type == "install" and task.package_version_id]
    versions = dict(PackageVersion.objects.filter(id__in=package_ids).values_list("id", "version"))
    items = []
    for task in tasks:
        visible = (
            InstallPageService.visible_remote_nodes(task, organization_id)
            if task.id not in grouped
            else _filter_loaded_nodes(task, grouped.get(task.id, []), organization_id)
        )
        success_count = 0
        failure_count = 0
        running_count = 0
        operating_systems = []
        for node in visible:
            if node.status == "success":
                success_count += 1
            elif node.status in IN_PROGRESS_STATUSES:
                running_count += 1
            else:
                failure_count += 1
            if node.os and node.os not in operating_systems:
                operating_systems.append(node.os)
        items.append(
            {
                "id": task.id,
                "created_at": task.created_at.isoformat(),
                "created_by": task.created_by,
                "type": task.type,
                "os": operating_systems[0] if len(operating_systems) == 1 else ",".join(operating_systems),
                "package_version": _remote_package_version(task, visible, versions),
                "success_count": success_count,
                "failure_count": failure_count,
                "running_count": running_count,
            }
        )
    return items


def _remote_package_version(task: ControllerTask, nodes: list[ControllerTaskNode], versions: dict[int, str]) -> str:
    if task.type == "install":
        return versions.get(task.package_version_id, "")
    tokens = []
    for node in nodes:
        for token in _version_tokens(node.controller_version):
            if token not in tokens:
                tokens.append(token)
    return ",".join(tokens)


def _filter_loaded_nodes(task: ControllerTask, nodes: list[ControllerTaskNode], organization_id: int) -> list[ControllerTaskNode]:
    if task.organization_id is not None:
        if task.organization_id != organization_id:
            return []
        return nodes
    return [node for node in nodes if organization_id in ControllerTaskNode.normalized_organizations(node.organizations)]


def _remote_node_item(node: ControllerTaskNode) -> dict:
    return {
        "task_node_id": node.id,
        "ip": node.ip,
        "node_name": node.node_name,
        "node_id": node.node_id,
        "os": node.os,
        "status": node.status,
        "username": node.username,
        "port": node.port,
        "winrm_scheme": node.winrm_scheme,
        "winrm_transport": node.winrm_transport,
        "winrm_cert_validation": node.winrm_cert_validation,
        "result": _public_result(node.result),
    }


def _manual_items(records: list[ControllerManualInstall]) -> list[dict]:
    if not records:
        return []
    hosts = list(ControllerManualInstallHost.objects.filter(record_id__in=[record.id for record in records]).order_by("id"))
    existing = _existing_node_ids([host.node_id for host in hosts])
    grouped: dict[int, list[ControllerManualInstallHost]] = {}
    for host in hosts:
        grouped.setdefault(host.record_id, []).append(host)
    versions = dict(PackageVersion.objects.filter(id__in=[record.package_version_id for record in records]).values_list("id", "version"))
    now = timezone.now()
    items = []
    for record in records:
        counts = {"waiting": 0, "installed": 0, "incomplete": 0}
        record_hosts = grouped.get(record.id, [])
        for host in record_hosts:
            counts[_manual_status(record.created_at, host.node_id, existing, now)] += 1
        items.append(
            {
                "id": record.id,
                "created_at": record.created_at.isoformat(),
                "created_by": record.created_by,
                "os": record.os,
                "cpu_architecture": record.cpu_architecture,
                "package_version": versions.get(record.package_version_id, ""),
                "package_version_id": record.package_version_id,
                "host_count": len(record_hosts),
                "waiting_count": counts["waiting"],
                "installed_count": counts["installed"],
                "incomplete_count": counts["incomplete"],
            }
        )
    return items


def _manual_status(created_at, node_id: str, existing_ids: set[str], now) -> str:
    if node_id and node_id in existing_ids:
        return "installed"
    if now < created_at + timedelta(seconds=InstallerConstants.INSTALL_TOKEN_EXPIRE_TIME):
        return "waiting"
    return "incomplete"


def _existing_node_ids(node_ids: list[str]) -> set[str]:
    wanted = [node_id for node_id in node_ids if node_id]
    if not wanted:
        return set()
    return set(Node.objects.filter(id__in=wanted).values_list("id", flat=True))


def _mark_expired_batches(cloud_region_id: int, organization_id: int) -> None:
    now = timezone.now()
    updated = ControllerBulkBatch.objects.filter(
        cloud_region_id=cloud_region_id,
        organization_id=organization_id,
        status=InstallerConstants.BULK_STATUS_ACTIVE,
        expires_at__lte=now,
    ).update(status=InstallerConstants.BULK_STATUS_EXPIRED, updated_at=now)
    if updated:
        logger.info(EXPIRED_LOG, updated)


def _bulk_items(batches: list[ControllerBulkBatch]) -> list[dict]:
    packages = {
        package.id: package
        for package in PackageVersion.objects.filter(id__in=[batch.package_version_id for batch in batches]).only("id", "os", "version")
    }
    items = []
    for batch in batches:
        package = packages.get(batch.package_version_id)
        items.append(
            {
                "id": batch.id,
                "created_at": batch.created_at.isoformat(),
                "created_by": batch.created_by,
                "os": package.os if package is not None else "",
                "package_version": package.version if package is not None else "",
                "package_version_id": batch.package_version_id,
                "accepted_count": batch.accepted_count,
                "max_success_count": batch.max_success_count,
                "expires_at": batch.expires_at.isoformat(),
                "status": batch.status,
            }
        )
    return items


def _replacement_package(package_id: int, operating_system: str) -> PackageVersion | None:
    package = PackageVersion.objects.filter(id=package_id).first()
    if (
        package is None
        or not operating_system
        or package.type != PackageConstants.TYPE_CONTROLLER
        or package.status != PackageVersion.STATUS_READY
        or package.os != operating_system
    ):
        return None
    if operating_system == NodeConstants.WINDOWS_OS:
        return BulkInstallService._package_for_arch(package.id, NodeConstants.X86_64_ARCH, NodeConstants.WINDOWS_OS)
    return package
