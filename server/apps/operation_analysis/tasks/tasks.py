# -- coding: utf-8 --
from celery import shared_task

from apps.operation_analysis.models.subscription_models import (
    DashboardReportExecution,
)
from apps.operation_analysis.services.due_subscription_scanner import (
    DueSubscriptionScanner,
)
from apps.operation_analysis.services.execution_orchestrator import (
    ExecutionOrchestrator,
)
from apps.operation_analysis.services.execution_retention_cleanup_service import (
    ExecutionRetentionCleanupService,
)
from apps.operation_analysis.services.execution_service import (
    DashboardReportExecutionService,
)
from apps.operation_analysis.services.execution_timeout_checker import (
    ExecutionTimeoutChecker,
    execution_timeout_grace_seconds,
    execution_timeout_seconds,
)
from apps.operation_analysis.services.pdf_artifact_cleanup_service import (
    PdfArtifactCleanupService,
)


RENDER_TIME_LIMIT = execution_timeout_seconds() + execution_timeout_grace_seconds()


@shared_task(
    name="operation_analysis.render_dashboard_report",
    queue="dashboard_report_render",
    time_limit=RENDER_TIME_LIMIT,
    max_retries=0,
)
def render_dashboard_report_task(execution_id: int) -> dict:
    if not DashboardReportExecutionService.claim_render(execution_id, time_limit=RENDER_TIME_LIMIT):
        return {
            "claimed": False,
            "execution_id": execution_id,
        }

    try:
        execution = ExecutionOrchestrator.execute(execution_id)
    finally:
        DashboardReportExecution.objects.filter(pk=execution_id).update(render_slot=None)
    rendered = DashboardReportExecution.objects.filter(
        pk=execution_id,
        pdf_artifact__isnull=False,
    ).exists()
    return {
        "claimed": True,
        "execution_id": execution_id,
        "status": execution.status,
        "rendered": rendered,
    }


@shared_task(
    name="operation_analysis.scan_due_dashboard_report_subscriptions",
    max_retries=0,
)
def scan_due_dashboard_report_subscriptions_task() -> dict:
    """扫描到期订阅并创建 scheduled Execution；不执行 Render/Delivery。"""
    stats = DueSubscriptionScanner.scan()
    return {
        "scanned": stats.scanned,
        "created": stats.created,
        "skipped_in_flight": stats.skipped_in_flight,
        "already_exists": stats.already_exists,
        "skipped_other": stats.skipped_other,
    }


@shared_task(
    name="operation_analysis.converge_timed_out_dashboard_report_executions",
    max_retries=0,
)
def converge_timed_out_dashboard_report_executions_task() -> dict:
    """收敛超时/orphan running Execution；不重 claim、不重发。"""
    stats = ExecutionTimeoutChecker.sweep()
    return {
        "scanned": stats.scanned,
        "failed": stats.failed,
        "succeeded": stats.succeeded,
        "unknown": stats.unknown,
        "skipped": stats.skipped,
    }


@shared_task(
    name="operation_analysis.cleanup_expired_dashboard_report_pdf_artifacts",
    max_retries=0,
)
def cleanup_expired_dashboard_report_pdf_artifacts_task() -> dict:
    """清理已过期且所属 Execution 已终态的 PDF artifact（A7）。"""
    stats = PdfArtifactCleanupService.cleanup()
    return {
        "scanned": stats.scanned,
        "deleted": stats.deleted,
        "file_missing": stats.file_missing,
        "errors": stats.errors,
    }


@shared_task(
    name="operation_analysis.cleanup_expired_dashboard_report_executions",
    max_retries=0,
)
def cleanup_expired_dashboard_report_executions_task() -> dict:
    """分批清理超过保留期的终态 Execution 及级联 Snapshot（A8）。"""
    stats = ExecutionRetentionCleanupService.cleanup()
    return {
        "scanned": stats.scanned,
        "deleted": stats.deleted,
        "errors": stats.errors,
        "retention_days": stats.retention_days,
    }


@shared_task(
    name="operation_analysis.materialize_excel_candidate",
    max_retries=0,
)
def materialize_excel_candidate_task(slot_id: int) -> dict:
    """异步物化 Excel 候选槽；失败保留旧成功结果，旧任务晚到不覆盖新候选。"""
    from apps.operation_analysis.services.excel_materialize import ExcelMaterializer

    return ExcelMaterializer().materialize_candidate(int(slot_id))


@shared_task(
    name="operation_analysis.resubmit_excel_from_saved_source",
    max_retries=0,
)
def resubmit_excel_from_saved_source_task(datasource_id: int) -> dict:
    """在 Worker 内从已保存原文件复制候选并投递物化，避免 API 请求线程读 MinIO。"""
    from apps.operation_analysis.models.datasource_models import DataSourceAPIModel
    from apps.operation_analysis.services.excel_materialize import (
        submit_excel_candidate_from_saved_source,
    )

    try:
        datasource = DataSourceAPIModel.objects.get(pk=int(datasource_id))
    except DataSourceAPIModel.DoesNotExist:
        return {"ok": False, "code": "datasource_missing", "datasource_id": datasource_id}

    if datasource.source_type != DataSourceAPIModel.SOURCE_TYPE_EXCEL:
        DataSourceAPIModel.objects.filter(pk=datasource.id).update(excel_resubmit_pending=False)
        return {"ok": False, "code": "not_excel", "datasource_id": datasource_id}

    try:
        slot = submit_excel_candidate_from_saved_source(
            datasource,
            transform_config=datasource.transform_config if isinstance(datasource.transform_config, dict) else {},
            schedule=True,
        )
    except ValueError as exc:
        DataSourceAPIModel.objects.filter(pk=datasource.id).update(excel_resubmit_pending=False)
        return {"ok": False, "code": "excel_resubmit_failed", "message": str(exc)}

    # 候选创建事务里已经清掉标记。这里不再无条件清，避免盖掉提交之后新的投递失败。
    return {"ok": True, "slot_id": slot.id, "generation": slot.generation}


def _converge_stuck_excel_processing(*, deadline_seconds: int, limit: int) -> dict[str, int]:
    """期限内的 processing 不动；空时钟只补当前时间；超时槽比较更新为 failed，不重投。"""
    from datetime import timedelta

    from django.utils import timezone

    from apps.operation_analysis.models.datasource_models import DataSourceAPIModel
    from apps.operation_analysis.models.excel_materialization_models import ExcelMaterializationSlot
    from apps.operation_analysis.services.user_messages import oa_message

    now = timezone.now()
    bounded_limit = max(1, int(limit))
    deadline = max(60, int(deadline_seconds))
    expired_before = now - timedelta(seconds=deadline)
    processing = ExcelMaterializationSlot.objects.filter(
        role=ExcelMaterializationSlot.ROLE_CANDIDATE,
        status=ExcelMaterializationSlot.STATUS_PROCESSING,
        datasource__source_type=DataSourceAPIModel.SOURCE_TYPE_EXCEL,
    )
    missing_clock_ids = list(
        processing.filter(processing_started_at__isnull=True)
        .order_by("id")
        .values_list("id", flat=True)[:bounded_limit]
    )
    clock_filled = 0
    for slot_id in missing_clock_ids:
        clock_filled += ExcelMaterializationSlot.objects.filter(
            pk=slot_id,
            role=ExcelMaterializationSlot.ROLE_CANDIDATE,
            status=ExcelMaterializationSlot.STATUS_PROCESSING,
            processing_started_at__isnull=True,
        ).update(processing_started_at=now)

    expired_ids = list(
        processing.filter(processing_started_at__lte=expired_before)
        .order_by("id")
        .values_list("id", flat=True)[:bounded_limit]
    )
    summary = oa_message(
        "messages.excel_processing_expired",
        "处理中断，请用已保存文件重新处理",
    )[:512]
    expired = 0
    for slot_id in expired_ids:
        expired += ExcelMaterializationSlot.objects.filter(
            pk=slot_id,
            role=ExcelMaterializationSlot.ROLE_CANDIDATE,
            status=ExcelMaterializationSlot.STATUS_PROCESSING,
            processing_started_at__lte=expired_before,
        ).update(
            status=ExcelMaterializationSlot.STATUS_FAILED,
            error_code="excel_processing_expired",
            error_summary=summary,
        )
    return {"clock_filled": clock_filled, "expired": expired}


@shared_task(
    name="operation_analysis.rescan_pending_excel_materializations",
    max_retries=0,
)
def rescan_pending_excel_materializations_task(
    *,
    older_than_seconds: int = 60,
    limit: int = 50,
    processing_deadline_seconds: int = 900,
) -> dict:
    """补投长时间停留在 PENDING 的候选，并把超时的 processing 收敛为可重试失败。"""
    from datetime import timedelta

    from django.utils import timezone

    from apps.core.logger import operation_analysis_logger as logger
    from apps.operation_analysis.models.datasource_models import DataSourceAPIModel
    from apps.operation_analysis.models.excel_materialization_models import ExcelMaterializationSlot
    from apps.operation_analysis.services.excel_materialize import sweep_abandoned_excel_materializations
    from apps.operation_analysis.tasks.tasks import materialize_excel_candidate_task

    processing = _converge_stuck_excel_processing(
        deadline_seconds=processing_deadline_seconds,
        limit=limit,
    )
    cutoff = timezone.now() - timedelta(seconds=max(15, int(older_than_seconds)))
    pending = list(
        ExcelMaterializationSlot.objects.filter(
            role=ExcelMaterializationSlot.ROLE_CANDIDATE,
            status=ExcelMaterializationSlot.STATUS_PENDING,
            updated_at__lte=cutoff,
            datasource__source_type=DataSourceAPIModel.SOURCE_TYPE_EXCEL,
        )
        .order_by("id")
        .values_list("id", flat=True)[: max(1, int(limit))]
    )
    enqueued = 0
    for slot_id in pending:
        try:
            materialize_excel_candidate_task.delay(int(slot_id))
            enqueued += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "[ExcelMaterialize] rescan enqueue failed slot_id=%s err=%s",
                slot_id,
                type(exc).__name__,
            )

    pending_resubmits = list(
        DataSourceAPIModel.objects.filter(
            source_type=DataSourceAPIModel.SOURCE_TYPE_EXCEL,
            excel_resubmit_pending=True,
            updated_at__lte=cutoff,
        )
        .order_by("id")
        .values_list("id", flat=True)[: max(1, int(limit))]
    )
    resubmit_enqueued = 0
    for resubmit_id in pending_resubmits:
        try:
            resubmit_excel_from_saved_source_task.delay(int(resubmit_id))
            resubmit_enqueued += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "[ExcelMaterialize] rescan resubmit enqueue failed datasource_id=%s err=%s",
                resubmit_id,
                type(exc).__name__,
            )
    return {
        "scanned": len(pending),
        "enqueued": enqueued,
        "resubmit_scanned": len(pending_resubmits),
        "resubmit_enqueued": resubmit_enqueued,
        "processing_clock_filled": processing["clock_filled"],
        "processing_expired": processing["expired"],
        "sweep": sweep_abandoned_excel_materializations(limit=limit),
    }
