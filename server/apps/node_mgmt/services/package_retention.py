import re
from dataclasses import dataclass
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from apps.core.logger import node_logger as logger
from apps.node_mgmt.constants.installer import InstallerConstants
from apps.node_mgmt.constants.package import PackageConstants
from apps.node_mgmt.models.installer import CollectorTask, ControllerBulkBatch, ControllerManualInstall, ControllerTask, ControllerTaskNode
from apps.node_mgmt.models.package import PackageVersion
from apps.node_mgmt.models.sidecar import Collector
from apps.node_mgmt.services.package import PackageService

RETENTION_VERSION_PATTERN = re.compile(r"^v?\d+(\.\d+)*$")
TERMINAL_TASK_STATUSES = frozenset({"finished", "success", "error", "timeout", "cancelled"})
SYSTEM_CREATED_BY = ("system", "")
CANDIDATE_STATUSES = (PackageVersion.STATUS_READY, PackageVersion.STATUS_DELETING)


@dataclass(frozen=True)
class RetentionPlan:
    package_type: str
    os: str
    cpu_architecture: str
    object: str
    keep: tuple[PackageVersion, ...]
    delete: tuple[PackageVersion, ...]
    protected_ids: frozenset[int]


@dataclass(frozen=True)
class RetentionResult:
    deleted: int
    failed: int


def parse_retention_version(version: str) -> tuple[int, ...] | None:
    if not version or RETENTION_VERSION_PATTERN.fullmatch(version) is None:
        return None
    raw = version.removeprefix("v")
    return tuple(int(part) for part in raw.split("."))


def _unfinished_status_q():
    return ~Q(status__in=TERMINAL_TASK_STATUSES)


def _collect_protected_ids(package_type, os, cpu_architecture, object_name, current_package_id) -> set[int]:
    protected: set[int] = set()
    if current_package_id:
        protected.add(int(current_package_id))

    unfinished = _unfinished_status_q()
    protected.update(ControllerTask.objects.filter(unfinished).exclude(package_version_id=0).values_list("package_version_id", flat=True))
    protected.update(
        ControllerTaskNode.objects.filter(unfinished).exclude(resolved_package_version_id=0).values_list("resolved_package_version_id", flat=True)
    )
    protected.update(CollectorTask.objects.filter(unfinished).exclude(package_version_id=0).values_list("package_version_id", flat=True))
    protected.update(
        ControllerBulkBatch.objects.filter(status=InstallerConstants.BULK_STATUS_ACTIVE)
        .exclude(package_version_id=0)
        .values_list("package_version_id", flat=True)
    )
    expire_after = timezone.now() - timedelta(seconds=InstallerConstants.INSTALL_TOKEN_EXPIRE_TIME)
    protected.update(
        ControllerManualInstall.objects.filter(created_at__gte=expire_after)
        .exclude(package_version_id=0)
        .values_list("package_version_id", flat=True)
    )

    if package_type == PackageConstants.TYPE_COLLECTOR:
        imported_versions = list(
            Collector.objects.filter(
                name=object_name,
                node_operating_system=os,
                cpu_architecture=cpu_architecture,
            )
            .exclude(imported_package_version="")
            .values_list("imported_package_version", flat=True)
        )
        if imported_versions:
            protected.update(
                PackageVersion.objects.filter(
                    type=package_type,
                    os=os,
                    cpu_architecture=cpu_architecture,
                    object=object_name,
                    version__in=imported_versions,
                ).values_list("id", flat=True)
            )

    return {int(package_id) for package_id in protected if package_id}


def plan_retention(package_type, os, cpu_architecture, object, keep, current_package_id) -> RetentionPlan:
    candidates = []
    for row in PackageVersion.objects.filter(
        type=package_type,
        os=os,
        cpu_architecture=cpu_architecture,
        object=object,
        status__in=CANDIDATE_STATUSES,
        created_by__in=SYSTEM_CREATED_BY,
    ):
        if parse_retention_version(row.version) is None:
            continue
        candidates.append(row)

    ranked = [row for row in candidates if row.status == PackageVersion.STATUS_READY]
    ranked.sort(key=lambda row: (parse_retention_version(row.version), row.id), reverse=True)

    protected_ids = _collect_protected_ids(package_type, os, cpu_architecture, object, current_package_id)
    keep_ids = {row.id for row in ranked[:keep]} | protected_ids
    keep_rows = tuple(row for row in candidates if row.id in keep_ids)
    delete_rows = tuple(sorted((row for row in candidates if row.id not in keep_ids), key=lambda row: row.id))
    return RetentionPlan(
        package_type=package_type,
        os=os,
        cpu_architecture=cpu_architecture,
        object=object,
        keep=keep_rows,
        delete=delete_rows,
        protected_ids=frozenset(protected_ids),
    )


def apply_retention(plan: RetentionPlan) -> RetentionResult:
    deleted = 0
    failed = 0
    for row in plan.delete:
        failed_stage = "delete_object"
        try:
            PackageService.delete_file(row)
            failed_stage = "delete_row"
            deleted_count, _ = PackageVersion.objects.filter(
                pk=row.pk,
                status=PackageVersion.STATUS_DELETING,
            ).delete()
            if deleted_count < 1:
                raise RuntimeError("package row was not deleted")
        except Exception as error:  # noqa: BLE001  单行失败只记账并继续，避免一行阻断整组清理
            failed += 1
            logger.warning(
                "event=package_retention_delete_failed package_id=%s version=%s failed_stage=%s error_type=%s",
                row.pk,
                row.version,
                failed_stage,
                type(error).__name__,
            )
            continue
        deleted += 1
        logger.debug(
            "event=package_retention_deleted package_id=%s version=%s",
            row.pk,
            row.version,
        )
    return RetentionResult(deleted=deleted, failed=failed)


def _version_list(rows) -> str:
    return ",".join(row.version for row in rows)


def run_retention(package_type, os, cpu_architecture, object, keep, current_package_id, dry_run) -> RetentionResult:
    plan = plan_retention(package_type, os, cpu_architecture, object, keep, current_package_id)
    logger.info(
        "event=package_retention_plan package_type=%s os=%s cpu_architecture=%s object=%s "
        "keep_versions=%s delete_versions=%s protected_count=%s dry_run=%s",
        plan.package_type,
        plan.os,
        plan.cpu_architecture,
        plan.object,
        _version_list(plan.keep),
        _version_list(plan.delete),
        len(plan.protected_ids),
        dry_run,
    )
    if dry_run:
        result = RetentionResult(deleted=0, failed=0)
    else:
        result = apply_retention(plan)
    logger.info(
        "event=package_retention_result deleted=%s failed=%s",
        result.deleted,
        result.failed,
    )
    return result
