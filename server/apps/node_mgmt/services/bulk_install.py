"""批量安装命令：Linux 用一条 curl，Windows 用引导程序短命令，每台用 --node_ip 受理。"""

from __future__ import annotations

import ipaddress
import shlex
import uuid
from dataclasses import dataclass
from datetime import timedelta

from asgiref.sync import async_to_sync
from django.db import transaction
from django.db.models import Count, Max, Q
from django.utils import timezone
from nats.js.errors import ObjectNotFoundError

from apps.core.exceptions.base_app_exception import ValidationAppException
from apps.core.logger import node_logger as logger
from apps.core.models.maintainer_info import maintainer_kwargs
from apps.node_mgmt.constants.controller import ControllerConstants
from apps.node_mgmt.constants.installer import InstallerConstants
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.constants.package import PackageConstants
from apps.node_mgmt.models import CloudRegion, PackageVersion, SidecarEnv
from apps.node_mgmt.models.installer import ControllerBulkAttempt, ControllerBulkBatch
from apps.node_mgmt.models.sidecar import Node, NodeOrganization
from apps.node_mgmt.services.install_token import InstallTokenService
from apps.node_mgmt.services.module_push import normalize_push_targets
from apps.node_mgmt.services.package import PackageService
from apps.node_mgmt.utils.architecture import normalize_cpu_architecture
from apps.node_mgmt.utils.s3 import jetstream_connection
from apps.rpc.jetstream import JetStreamService

ACCEPTED_STATUSES = (
    InstallerConstants.BULK_ATTEMPT_INSTALLING,
    InstallerConstants.BULK_ATTEMPT_INSTALLED,
)
TERMINAL_BATCH_MESSAGES = {
    InstallerConstants.BULK_STATUS_REVOKED: "批量命令已撤销",
    InstallerConstants.BULK_STATUS_EXPIRED: "批量命令已过期",
    InstallerConstants.BULK_STATUS_DISABLED: "批量命令已停用",
}
_RESULT_STAGES = frozenset({"download", "install", "interrupted"})
_RESULT_STEPS = {
    "fetch_session": "获取安装会话",
    "clock_check": "校验节点时间",
    "prepare_directories": "准备目录",
    "prepare_dirs": "准备目录",
    "download_package": "下载安装包",
    "download": "下载安装包",
    "stop_service": "停止控制器服务",
    "extract_package": "解压安装包",
    "extract": "解压安装包",
    "configure_runtime": "写入运行配置",
    "write_config": "写入运行配置",
    "run_package_installer": "执行安装程序",
    "install": "执行安装程序",
    "install_complete": "完成安装",
    "complete": "完成安装",
}
_RESULT_ERRORS = {
    "object_missing": "对象存储中未找到所需安装包",
    "bucket_missing": "对象存储桶缺失或未初始化",
    "auth": "访问所需资源时认证失败",
    "connection": "安装过程中连接所需服务失败",
    "timeout": "安装步骤在完成前超时",
    "certificate": "证书不受信任",
    "file_busy": "目标文件正被运行中的进程占用，无法替换",
    "permission": "权限不足，安装步骤被阻止",
    "disk": "目标主机磁盘空间不足",
    "package_invalid": "下载的安装包无效或已损坏",
    "manual_recovery_required": "已保留原安装，但需要人工恢复后才能继续",
    "arch_mismatch": "安装包架构与目标主机不匹配",
    "clock_skew": "节点与 Server 的时钟偏差超过允许阈值",
}


def _validated_stage(value) -> str:
    if isinstance(value, str) and value in _RESULT_STAGES:
        return value
    return ""


def _validated_exit_code(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        code = value
    elif isinstance(value, str) and value.isascii() and value.isdigit():
        code = int(value)
    else:
        return None
    if 0 <= code <= 255:
        return code
    return None


def _validated_token(value, allowed: dict[str, str]) -> str:
    if isinstance(value, str) and value in allowed:
        return value
    return ""


def _without_exit_code(message: str) -> str:
    marker = "（退出码 "
    if marker in message and message.endswith("）"):
        return message[: message.index(marker)]
    return message


def _failed_attempt_message(stage, exit_code, operating_system: str = NodeConstants.LINUX_OS, step=None, error_type=None) -> str:
    normalized = _validated_stage(stage)
    code = _validated_exit_code(exit_code)
    if normalized == "download":
        base = "下载控制器包失败" if operating_system == NodeConstants.WINDOWS_OS else "下载安装脚本失败"
    elif normalized == "install":
        base = "安装器执行失败" if code is None else f"安装器执行失败（退出码 {code}）"
    elif normalized == "interrupted":
        return "安装被中断"
    else:
        base = "安装失败"
    step_label = _RESULT_STEPS.get(_validated_token(step, _RESULT_STEPS), "")
    error_label = _RESULT_ERRORS.get(_validated_token(error_type, _RESULT_ERRORS), "")
    if not step_label and not error_label:
        return base
    text = f"{step_label}失败" if step_label else _without_exit_code(base)
    if error_label:
        text = f"{text}：{error_label}"
    if code is not None:
        text = f"{text}（退出码 {code}）"
    return text[:500]


@dataclass
class EnrollOutcome:
    accepted: bool
    message: str = ""
    install_token: str = ""
    node_id: str = ""


class BulkInstallService:
    @staticmethod
    def create_batch(
        *,
        cloud_region_id: int,
        package_id: int,
        max_success_count: int,
        expires_in_days: int,
        push_targets: list[str],
        organization_id: int,
        username: str,
        domain: str,
        actor_scope: dict,
    ) -> dict:
        package = PackageVersion.objects.filter(id=package_id).first()
        if (
            package is None
            or package.type != PackageConstants.TYPE_CONTROLLER
            or package.status != PackageVersion.STATUS_READY
            or package.os not in {NodeConstants.LINUX_OS, NodeConstants.WINDOWS_OS}
        ):
            raise ValidationAppException("没有匹配的控制器版本")
        if package.os == NodeConstants.WINDOWS_OS:
            resolved = BulkInstallService._package_for_arch(package.id, NodeConstants.X86_64_ARCH, NodeConstants.WINDOWS_OS)
            if resolved is None:
                raise ValidationAppException("没有匹配的控制器版本")
            package = resolved
            if not BulkInstallService._windows_bootstrap_present():
                raise ValidationAppException("没有匹配的引导程序")
        if not CloudRegion.objects.filter(id=cloud_region_id).exists():
            raise ValidationAppException("云区域不存在")
        server_url = BulkInstallService._server_url(cloud_region_id)
        now = timezone.now()
        batch = ControllerBulkBatch.objects.create(
            token=str(uuid.uuid4()),
            cloud_region_id=cloud_region_id,
            organization_id=organization_id,
            package_version_id=package.id,
            max_success_count=max_success_count,
            expires_at=now + timedelta(days=expires_in_days),
            status=InstallerConstants.BULK_STATUS_ACTIVE,
            push_targets=normalize_push_targets(push_targets),
            actor_scope=actor_scope or {},
            **maintainer_kwargs(operator=username[:32], domain=domain),
        )
        logger.info(
            "bulk install batch created batch_id=%s max_success_count=%s",
            batch.id,
            batch.max_success_count,
        )
        return BulkInstallService._batch_payload(batch, server_url)

    @staticmethod
    def progress(*, batch: ControllerBulkBatch) -> dict:
        BulkInstallService._refresh_batch(batch)
        batch.refresh_from_db()
        return BulkInstallService._batch_payload(batch, BulkInstallService._server_url(batch.cloud_region_id))

    @staticmethod
    def revoke(*, batch: ControllerBulkBatch, username: str) -> dict:
        with transaction.atomic():
            locked = ControllerBulkBatch.objects.select_for_update().get(pk=batch.pk)
            if locked.status == InstallerConstants.BULK_STATUS_ACTIVE:
                locked.status = InstallerConstants.BULK_STATUS_REVOKED
                locked.revoked_by = (username or "")[:32]
                locked.save(update_fields=["status", "revoked_by", "updated_at"])
                logger.info("bulk install batch revoked batch_id=%s", locked.id)
            batch = locked
        return BulkInstallService._batch_payload(batch, BulkInstallService._server_url(batch.cloud_region_id))

    @staticmethod
    def copy_batch(*, batch: ControllerBulkBatch) -> dict:
        BulkInstallService._refresh_batch(batch)
        batch.refresh_from_db()
        operating_system = _package_operating_system(batch.package_version_id)
        server_url = BulkInstallService._server_url(batch.cloud_region_id)
        command = ""
        if batch.status == InstallerConstants.BULK_STATUS_ACTIVE:
            command = build_bulk_command(server_url, batch.token, operating_system=operating_system)
        payload = {"command": command}
        if operating_system == NodeConstants.WINDOWS_OS:
            payload["download"] = windows_bootstrap_download_info(batch.id)
        return payload

    @staticmethod
    def render_bootstrap(token: str) -> str:
        batch = ControllerBulkBatch.objects.filter(token=token).first()
        if batch is None:
            raise ValidationAppException("批量命令不存在")
        server_url = BulkInstallService._server_url(batch.cloud_region_id).rstrip("/")
        return render_bulk_bootstrap_script(
            enroll_url=f"{server_url}/api/v1/node_mgmt/open_api/installer/bulk_enroll",
            result_url=f"{server_url}/api/v1/node_mgmt/open_api/installer/bulk_result",
            linux_bootstrap_url_prefix=f"{server_url}/api/v1/node_mgmt/open_api/installer/linux_bootstrap?token=",
            batch_token=batch.token,
        )

    @staticmethod
    def enroll(*, token: str, node_ip: str, hostname: str, cpu_architecture: str, operating_system: str = "") -> EnrollOutcome:
        batch = ControllerBulkBatch.objects.filter(token=token).first()
        if batch is None:
            return EnrollOutcome(False, "批量命令不存在")
        normalized_ip = _parse_ipv4(node_ip)
        normalized_name = _normalize_hostname(hostname)
        normalized_arch = normalize_cpu_architecture(cpu_architecture)
        with transaction.atomic():
            locked_region = CloudRegion.objects.select_for_update().filter(id=batch.cloud_region_id).first()
            locked = ControllerBulkBatch.objects.select_for_update().get(pk=batch.pk)
            if locked_region is None:
                return BulkInstallService._reject(locked, "", "", "", "云区域不存在", count_failure=False)
            BulkInstallService._release_timed_out_attempts(locked)
            locked.refresh_from_db()
            terminal = BulkInstallService._terminal_message(locked)
            if terminal:
                return BulkInstallService._reject(locked, normalized_ip or "", normalized_name, normalized_arch, terminal, count_failure=False)
            package = PackageVersion.objects.filter(id=locked.package_version_id).first()
            batch_os = package.os if package is not None else ""
            if not _submitted_os_matches(batch_os, operating_system):
                return BulkInstallService._reject(
                    locked,
                    normalized_ip or str(node_ip or "")[:64],
                    normalized_name,
                    normalized_arch,
                    "没有匹配的控制器版本",
                    count_failure=True,
                )
            if not normalized_ip:
                return BulkInstallService._reject(locked, str(node_ip or "")[:64], normalized_name, normalized_arch, "IP 地址不合法", count_failure=True)
            if not normalized_name:
                return BulkInstallService._reject(locked, normalized_ip, "", normalized_arch, "读不到主机名", count_failure=True)
            if not normalized_arch or not BulkInstallService._package_for_arch(locked.package_version_id, normalized_arch, batch_os):
                return BulkInstallService._reject(
                    locked,
                    normalized_ip,
                    normalized_name,
                    normalized_arch,
                    "没有匹配的控制器版本",
                    count_failure=True,
                )
            existing = Node.objects.filter(cloud_region_id=locked.cloud_region_id, ip=normalized_ip).order_by("id").first()
            if existing is not None:
                message = f"IP {normalized_ip} 重复，节点 {existing.name}"
                return BulkInstallService._reject(
                    locked,
                    normalized_ip,
                    existing.name,
                    normalized_arch,
                    message,
                    status=InstallerConstants.BULK_ATTEMPT_DUPLICATE,
                    count_failure=False,
                )
            installing = (
                ControllerBulkAttempt.objects.select_for_update()
                .filter(
                    batch__cloud_region_id=locked.cloud_region_id,
                    ip=normalized_ip,
                    status=InstallerConstants.BULK_ATTEMPT_INSTALLING,
                )
                .order_by("id")
                .first()
            )
            if installing is not None:
                message = f"IP {normalized_ip} 重复，正在安装"
                if installing.node_name:
                    message = f"IP {normalized_ip} 重复，节点 {installing.node_name}"
                return BulkInstallService._reject(
                    locked,
                    normalized_ip,
                    installing.node_name,
                    normalized_arch,
                    message,
                    status=InstallerConstants.BULK_ATTEMPT_DUPLICATE,
                    count_failure=False,
                )
            accepted_count = ControllerBulkAttempt.objects.filter(batch=locked, status__in=ACCEPTED_STATUSES).count()
            if accepted_count >= locked.max_success_count:
                return BulkInstallService._reject(
                    locked,
                    normalized_ip,
                    normalized_name,
                    normalized_arch,
                    "成功台数已满",
                    count_failure=False,
                )
            node_id = str(uuid.uuid4())
            maintainer = maintainer_kwargs(operator=locked.created_by, domain=locked.domain)
            install_directory = (
                InstallerConstants.WINDOWS_INSTALL_DEFAULT_DIR
                if batch_os == NodeConstants.WINDOWS_OS
                else InstallerConstants.LINUX_INSTALL_DEFAULT_DIR
            )
            node = Node.objects.create(
                id=node_id,
                name=normalized_name,
                ip=normalized_ip,
                operating_system=batch_os,
                cpu_architecture=normalized_arch,
                collector_configuration_directory=install_directory,
                cloud_region_id=locked.cloud_region_id,
                install_method=ControllerConstants.MANUAL,
                **maintainer,
            )
            NodeOrganization.objects.create(node=node, organization=locked.organization_id, **maintainer)
            ControllerBulkAttempt.objects.create(
                batch=locked,
                ip=normalized_ip,
                node_name=normalized_name,
                cpu_architecture=normalized_arch,
                node_id=node_id,
                status=InstallerConstants.BULK_ATTEMPT_INSTALLING,
                message="",
            )
            install_token = InstallTokenService.generate_install_token(
                node_id=node_id,
                ip=normalized_ip,
                user=locked.created_by or "bulk",
                os=batch_os,
                package_id=locked.package_version_id,
                cloud_region_id=locked.cloud_region_id,
                organizations=[locked.organization_id],
                node_name=normalized_name,
                cpu_architecture=normalized_arch,
                install_mode="manual",
            )
        logger.debug("bulk install enroll batch_id=%s outcome=installing", batch.id)
        return EnrollOutcome(True, install_token=install_token, node_id=node_id)

    @staticmethod
    def report(*, token: str, node_id: str, outcome: str, stage=None, exit_code=None, step=None, error_type=None) -> EnrollOutcome:
        batch = ControllerBulkBatch.objects.filter(token=token).first()
        if batch is None:
            return EnrollOutcome(False, "批量命令不存在")
        if outcome not in {"success", "failed"}:
            return EnrollOutcome(False, "安装结果不合法")
        with transaction.atomic():
            CloudRegion.objects.select_for_update().filter(id=batch.cloud_region_id).first()
            locked = ControllerBulkBatch.objects.select_for_update().get(pk=batch.pk)
            attempt = (
                ControllerBulkAttempt.objects.select_for_update()
                .filter(batch=locked, node_id=node_id, status=InstallerConstants.BULK_ATTEMPT_INSTALLING)
                .first()
            )
            if attempt is None:
                return EnrollOutcome(False, "安装状态已结束")
            if outcome == "success":
                attempt.status = InstallerConstants.BULK_ATTEMPT_INSTALLED
                attempt.message = ""
                attempt.save(update_fields=["status", "message", "updated_at"])
                logger.debug("bulk install enroll batch_id=%s outcome=installed", locked.id)
                return EnrollOutcome(True, node_id=node_id)
            BulkInstallService._delete_placeholder_node(attempt.node_id)
            message = _failed_attempt_message(
                stage,
                exit_code,
                _package_operating_system(locked.package_version_id),
                step=step,
                error_type=error_type,
            )
            attempt.status = InstallerConstants.BULK_ATTEMPT_FAILED
            attempt.message = message
            attempt.counts_toward_disable = True
            attempt.save(update_fields=["status", "message", "counts_toward_disable", "updated_at"])
            BulkInstallService._disable_if_needed(locked)
            logger.debug("bulk install enroll batch_id=%s outcome=failed", locked.id)
            return EnrollOutcome(True, message=message, node_id=node_id)

    @staticmethod
    def _reject(
        batch: ControllerBulkBatch,
        ip: str,
        node_name: str,
        cpu_architecture: str,
        message: str,
        *,
        status: str = InstallerConstants.BULK_ATTEMPT_FAILED,
        count_failure: bool,
    ) -> EnrollOutcome:
        ControllerBulkAttempt.objects.create(
            batch=batch,
            ip=(ip or "")[:64],
            node_name=(node_name or "")[:100],
            cpu_architecture=(cpu_architecture or "")[:20],
            status=status,
            message=message[:500],
            counts_toward_disable=count_failure,
        )
        if count_failure:
            BulkInstallService._disable_if_needed(batch)
        logger.debug("bulk install enroll batch_id=%s outcome=%s", batch.id, status)
        return EnrollOutcome(False, message)

    @staticmethod
    def _disable_if_needed(batch: ControllerBulkBatch) -> None:
        if batch.status != InstallerConstants.BULK_STATUS_ACTIVE:
            return
        failure_count = ControllerBulkAttempt.objects.filter(batch=batch, counts_toward_disable=True).count()
        if failure_count >= batch.max_success_count * InstallerConstants.BULK_FAILURE_MULTIPLIER:
            batch.status = InstallerConstants.BULK_STATUS_DISABLED
            batch.save(update_fields=["status", "updated_at"])
            logger.info("bulk install batch disabled batch_id=%s", batch.id)

    @staticmethod
    def _terminal_message(batch: ControllerBulkBatch) -> str:
        if batch.status == InstallerConstants.BULK_STATUS_ACTIVE and timezone.now() >= batch.expires_at:
            batch.status = InstallerConstants.BULK_STATUS_EXPIRED
            batch.save(update_fields=["status", "updated_at"])
        if batch.status == InstallerConstants.BULK_STATUS_ACTIVE:
            failure_count = ControllerBulkAttempt.objects.filter(batch=batch, counts_toward_disable=True).count()
            if failure_count >= batch.max_success_count * InstallerConstants.BULK_FAILURE_MULTIPLIER:
                batch.status = InstallerConstants.BULK_STATUS_DISABLED
                batch.save(update_fields=["status", "updated_at"])
        return TERMINAL_BATCH_MESSAGES.get(batch.status, "")

    @staticmethod
    def _release_timed_out_attempts(batch: ControllerBulkBatch) -> None:
        deadline = timezone.now() - timedelta(seconds=InstallerConstants.BULK_INSTALL_TIMEOUT_SECONDS)
        timed_out_ids = list(
            ControllerBulkAttempt.objects.filter(
                batch__cloud_region_id=batch.cloud_region_id,
                status=InstallerConstants.BULK_ATTEMPT_INSTALLING,
                created_at__lt=deadline,
            )
            .order_by("id")
            .values_list("id", flat=True)[: InstallerConstants.BULK_TIMEOUT_RELEASE_LIMIT]
        )
        timed_out = ControllerBulkAttempt.objects.select_for_update().filter(id__in=timed_out_ids).order_by("id")
        for attempt in timed_out:
            if BulkInstallService._placeholder_has_reported(attempt.node_id):
                attempt.status = InstallerConstants.BULK_ATTEMPT_INSTALLED
                attempt.message = ""
                attempt.save(update_fields=["status", "message", "updated_at"])
                continue
            BulkInstallService._delete_placeholder_node(attempt.node_id)
            attempt.status = InstallerConstants.BULK_ATTEMPT_TIMEOUT
            attempt.message = "安装超时"
            attempt.save(update_fields=["status", "message", "updated_at"])

    @staticmethod
    def _placeholder_has_reported(node_id: str) -> bool:
        if not node_id:
            return False
        node = Node.objects.select_for_update().filter(id=node_id).first()
        return node is not None and bool(node.status)

    @staticmethod
    def _delete_placeholder_node(node_id: str) -> None:
        if not node_id:
            return
        Node.objects.filter(id=node_id).delete()

    @staticmethod
    def _package_for_arch(package_id: int, cpu_architecture: str, operating_system: str):
        resolved = PackageService.resolve_package_by_architecture(package_id, cpu_architecture)
        if resolved is None or resolved.os != operating_system or resolved.status != PackageVersion.STATUS_READY:
            return None
        if resolved.type != PackageConstants.TYPE_CONTROLLER:
            return None
        return resolved

    @staticmethod
    def _windows_bootstrap_present() -> bool:
        object_key = InstallerConstants.build_latest_bootstrap_path(NodeConstants.WINDOWS_OS, NodeConstants.X86_64_ARCH)

        async def _exists() -> bool:
            async with jetstream_connection(JetStreamService()) as jetstream:
                try:
                    await jetstream.object_store.get_info(object_key)
                except ObjectNotFoundError:
                    return False
                return True

        return async_to_sync(_exists)()

    @staticmethod
    def _refresh_batch(batch: ControllerBulkBatch) -> None:
        with transaction.atomic():
            locked = ControllerBulkBatch.objects.select_for_update().get(pk=batch.pk)
            BulkInstallService._release_timed_out_attempts(locked)
            BulkInstallService._terminal_message(locked)

    @staticmethod
    def _server_url(cloud_region_id: int) -> str:
        env = SidecarEnv.objects.filter(cloud_region_id=cloud_region_id, key=NodeConstants.SERVER_URL_KEY).first()
        value = (env.value if env else "").strip()
        if not value:
            raise ValidationAppException("缺少节点服务地址")
        return value

    @staticmethod
    def _batch_payload(batch: ControllerBulkBatch, server_url: str) -> dict:
        accepted_count = ControllerBulkAttempt.objects.filter(batch=batch, status__in=ACCEPTED_STATUSES).count()
        failure_count = ControllerBulkAttempt.objects.filter(batch=batch, counts_toward_disable=True).count()
        # 已装好的 IP 再执行一次只会得到「重复」，不能盖掉它真实的安装结果。
        grouped = list(
            batch.attempts.values("ip")
            .annotate(
                last_id=Max("id"),
                last_real_id=Max("id", filter=~Q(status=InstallerConstants.BULK_ATTEMPT_DUPLICATE)),
                attempt_count=Count("id"),
            )
            .order_by("-last_id")[: InstallerConstants.BULK_PROGRESS_ITEM_LIMIT]
        )
        attempt_counts = {row["last_real_id"] or row["last_id"]: row["attempt_count"] for row in grouped}
        attempts = list(batch.attempts.filter(id__in=list(attempt_counts)).order_by("id"))
        node_ids = [item.node_id for item in attempts if item.node_id and item.status in ACCEPTED_STATUSES]
        reported_ids: set[str] = set()
        if node_ids:
            reported_ids = {node_id for node_id, node_status in Node.objects.filter(id__in=node_ids).values_list("id", "status") if node_status}
        operating_system = _package_operating_system(batch.package_version_id)
        payload = {
            "batch_id": batch.id,
            "status": batch.status,
            "max_success_count": batch.max_success_count,
            "accepted_count": accepted_count,
            "failure_count": failure_count,
            "expires_at": batch.expires_at.isoformat(),
            "command": build_bulk_command(server_url, batch.token, operating_system=operating_system),
            "items": [
                {
                    "ip": item.ip,
                    "node_name": item.node_name,
                    "cpu_architecture": item.cpu_architecture,
                    "status": item.status,
                    "message": item.message,
                    "online": item.status in ACCEPTED_STATUSES and item.node_id in reported_ids,
                    "attempt_count": attempt_counts[item.id],
                }
                for item in attempts
            ],
        }
        if operating_system == NodeConstants.WINDOWS_OS:
            payload["download"] = windows_bootstrap_download_info(batch.id)
        return payload


def build_bulk_command(server_url: str, token: str, *, operating_system: str = NodeConstants.LINUX_OS) -> str:
    if operating_system == NodeConstants.WINDOWS_OS:
        server = server_url.rstrip("/")
        return "bklite-controller-bootstrap.exe " f'--server "{server}" ' f"--bulk-token {token} " '--node_ip "<主机IP>" ' "--require-https --skip-tls"
    bootstrap_url = f"{server_url.rstrip('/')}/api/v1/node_mgmt/open_api/installer/bulk_bootstrap?token={token}"
    return f"curl -fsSLk {shlex.quote(bootstrap_url)} | sudo bash -s -- --node_ip <主机IP>"


def render_bulk_bootstrap_script(*, enroll_url: str, result_url: str, linux_bootstrap_url_prefix: str, batch_token: str) -> str:
    token = shlex.quote(batch_token)
    enroll = shlex.quote(enroll_url)
    result = shlex.quote(result_url)
    prefix = shlex.quote(linux_bootstrap_url_prefix)
    return f"""#!/bin/sh
set -eu
BATCH_TOKEN={token}
ENROLL_URL={enroll}
RESULT_URL={result}
BOOTSTRAP_PREFIX={prefix}
NODE_IP=""
REPORTED=0
BULK_STEP=""
BULK_ERROR=""
DIAG_FILE=""
while [ "$#" -gt 0 ]; do
  if [ "$1" = "--node_ip" ]; then
    if [ "$#" -lt 2 ]; then
      echo "IP 地址不合法" >&2
      exit 1
    fi
    NODE_IP="$2"
    shift 2
  else
    echo "Error: unsupported argument $1" >&2
    exit 1
  fi
done
if [ -z "$NODE_IP" ]; then
  echo "--node_ip is required" >&2
  exit 1
fi
printf '%s\\n' "$NODE_IP" | grep -Eq '^([0-9]{{1,3}}\\.){{3}}[0-9]{{1,3}}$' || {{
  echo "IP 地址不合法" >&2
  exit 1
}}
found=0
if command -v ip >/dev/null 2>&1; then
  for addr in $(ip -4 -o addr show | awk '{{print $4}}' | cut -d/ -f1); do
    if [ "$addr" = "$NODE_IP" ]; then
      found=1
    fi
  done
fi
if [ "$found" -ne 1 ] && command -v ifconfig >/dev/null 2>&1; then
  for addr in $(ifconfig | awk '/inet / {{ gsub(/addr:/, "", $2); print $2 }}'); do
    if [ "$addr" = "$NODE_IP" ]; then
      found=1
    fi
  done
fi
if [ "$found" -ne 1 ]; then
  echo "本机网卡上没有这个地址" >&2
  exit 1
fi
NODE_NAME=$(hostname 2>/dev/null || true)
NODE_NAME=$(printf '%s' "$NODE_NAME" | tr -d '\\r\\n')
if [ -z "$NODE_NAME" ]; then
  echo "读不到主机名" >&2
  exit 1
fi
DETECTED_ARCH=$(uname -m | tr '[:upper:]' '[:lower:]')
if [ "$DETECTED_ARCH" = "amd64" ]; then
  DETECTED_ARCH="x86_64"
elif [ "$DETECTED_ARCH" = "aarch64" ]; then
  DETECTED_ARCH="arm64"
fi
BODY=$(mktemp)
BOOTSTRAP_FILE=""
cleanup() {{
  rm -f "$BODY"
  if [ -n "$BOOTSTRAP_FILE" ]; then
    rm -f "$BOOTSTRAP_FILE"
  fi
  if [ -n "$DIAG_FILE" ]; then
    rm -f "$DIAG_FILE"
  fi
}}
read_bulk_diag() {{
  BULK_STEP=""
  BULK_ERROR=""
  if [ ! -f "$DIAG_FILE" ]; then
    return 0
  fi
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in
      step=*)
        _value=${{line#step=}}
        if printf '%s' "$_value" | grep -Eq '^[a-z_]{{1,64}}$'; then
          BULK_STEP="$_value"
        fi
        ;;
      error_type=*)
        _value=${{line#error_type=}}
        if printf '%s' "$_value" | grep -Eq '^[a-z_]{{1,64}}$'; then
          BULK_ERROR="$_value"
        fi
        ;;
    esac
  done < "$DIAG_FILE"
}}
report_outcome() {{
  if [ "$REPORTED" -eq 1 ]; then
    return 0
  fi
  REPORTED=1
  _outcome="$1"
  read_bulk_diag
  set -- curl -sSLk -o /dev/null -X POST "$RESULT_URL" \
    --connect-timeout 5 --max-time 15 \
    --data-urlencode "token=$BATCH_TOKEN" \
    --data-urlencode "node_id=$NODE_ID" \
    --data-urlencode "outcome=$_outcome" \
    --data-urlencode "stage=$STAGE" \
    --data-urlencode "exit_code=$installer_status"
  if [ "$_outcome" = "failed" ] && [ -n "$BULK_STEP" ]; then
    set -- "$@" --data-urlencode "step=$BULK_STEP"
  fi
  if [ "$_outcome" = "failed" ] && [ -n "$BULK_ERROR" ]; then
    set -- "$@" --data-urlencode "error_type=$BULK_ERROR"
  fi
  for _try in 1 2 3 4; do
    if "$@"; then
      return 0
    fi
    if [ "$_try" -lt 4 ]; then
      sleep 2
    fi
  done
  return 0
}}
on_interrupt() {{
  STAGE=interrupted
  report_outcome failed
  exit 130
}}
trap cleanup 0
CODE=$(curl -sSLk -o "$BODY" -w '%{{http_code}}' -X POST "$ENROLL_URL" \
  --data-urlencode "token=$BATCH_TOKEN" \
  --data-urlencode "node_ip=$NODE_IP" \
  --data-urlencode "hostname=$NODE_NAME" \
  --data-urlencode "cpu_architecture=$DETECTED_ARCH" \
  --data-urlencode "os=linux")
if [ "$CODE" != "200" ]; then
  cat "$BODY" >&2
  exit 1
fi
INSTALL_TOKEN=$(sed -n '1p' "$BODY")
NODE_ID=$(sed -n '2p' "$BODY")
if [ -z "$INSTALL_TOKEN" ] || [ -z "$NODE_ID" ]; then
  echo "安装受理失败" >&2
  exit 1
fi
installer_status=0
STAGE=download
trap 'on_interrupt' HUP INT TERM
DIAG_FILE=$(mktemp)
export BKLITE_BULK_DIAG="$DIAG_FILE"
BOOTSTRAP_FILE=$(mktemp)
curl -fsSLk "$BOOTSTRAP_PREFIX$INSTALL_TOKEN" -o "$BOOTSTRAP_FILE" || installer_status=$?
if [ "$installer_status" -eq 0 ]; then
  STAGE=install
  sh "$BOOTSTRAP_FILE" || installer_status=$?
fi
OUTCOME=failed
if [ "$installer_status" -eq 0 ]; then
  OUTCOME=success
fi
report_outcome "$OUTCOME"
exit "$installer_status"
"""


def windows_bootstrap_download_info(batch_id: int) -> dict:
    return {
        "filename": InstallerConstants.WINDOWS_BOOTSTRAP_FILENAME,
        "url": f"/api/proxy/node_mgmt/api/installer/controller/bulk_install/{batch_id}/bootstrap/",
    }


def _package_operating_system(package_id: int) -> str:
    package = PackageVersion.objects.filter(id=package_id).only("os").first()
    if package is None:
        return NodeConstants.LINUX_OS
    return package.os


def _submitted_os_matches(batch_os: str, submitted: str) -> bool:
    normalized = str(submitted or "").strip().lower()
    if batch_os == NodeConstants.WINDOWS_OS:
        return normalized == NodeConstants.WINDOWS_OS
    if batch_os == NodeConstants.LINUX_OS:
        return normalized in {"", NodeConstants.LINUX_OS}
    return False


def _parse_ipv4(value: str) -> str:
    try:
        parsed = ipaddress.ip_address(str(value or "").strip())
    except ValueError:
        return ""
    if parsed.version != 4:
        return ""
    return str(parsed)


def _normalize_hostname(value: str) -> str:
    hostname = str(value or "").replace("\r", "").replace("\n", "").strip()
    return hostname[:100]
