from django.utils.timezone import now

from apps.cmdb.collection.round_identity import same_collection_round
from apps.cmdb.constants.constants import CollectPluginTypes, CollectRunStatusType
from apps.cmdb.models.collect_access_check import CollectAccessCheck
from apps.cmdb.models.immediate_collection_run import ImmediateCollectionRun
from apps.cmdb.tasks.celery_tasks import sync_collect_task
from apps.core.logger import cmdb_logger as logger
from apps.core.utils.web_utils import WebUtils
from apps.rpc.node_mgmt import NodeMgmt

_ERROR_CODE = {
    "NodeBusy": "node_busy",
    "AcceptanceMetricMissing": "acceptance_missing",
    "not_linux": "not_linux",
}
_MAX_LOGS = 50


def latest_run_payload(task):
    run = ImmediateCollectionRun.objects.filter(collect_task=task).order_by("-id").first()
    if run is None:
        return None
    return _payload(run)


def expire_open_run(task):
    run = _open_run(task)
    if run is None:
        return None
    run.stage = ImmediateCollectionRun.STAGE_FAILED
    run.error_stage = run.error_stage or ImmediateCollectionRun.STAGE_DISPATCH
    run.error_code = "stage_timeout"
    _append_log(run, run.error_stage, "这一段超时", "stage_timeout")
    run.save(update_fields=["stage", "error_stage", "error_code", "logs"])
    return _payload(run)


class ImmediateCollectionService:
    @classmethod
    def start(cls, task, operator):
        if getattr(task, "task_type", "") == CollectPluginTypes.K8S:
            return WebUtils.response_error(error_message="K8s 不支持立即采集", status_code=400)
        if not bool(getattr(task, "enabled", True)):
            return WebUtils.response_error(error_message="任务已关闭", status_code=400)
        if CollectAccessCheck.objects.filter(task_id=task.pk, status="running").exists():
            return WebUtils.response_error(
                {"error_code": "check_running"},
                error_message="连通性测试进行中",
                status_code=409,
            )
        open_run = _open_run(task)
        if open_run is not None:
            return WebUtils.response_success(_payload(open_run))

        run = ImmediateCollectionRun.objects.create(
            collect_task=task,
            stage=ImmediateCollectionRun.STAGE_DISPATCH,
            operator=operator or "",
            started_at=now(),
            logs=[],
        )
        config_id = f"cmdb_{task.id}"
        node_id = _node_id(task)
        try:
            result = NodeMgmt().run_telegraf_child_configs_once(
                request_id=f"immediate-{run.id}",
                config_ids=[config_id],
                expected_node_id=node_id,
                organization_ids=list(task.team or []),
            )
        except Exception as exc:  # noqa: BLE001 - 节点 RPC 是外部边界
            logger.error(
                "event=immediate_collection_failed run_id=%s task_id=%s failed_stage=dispatch error_type=%s",
                run.id,
                task.id,
                type(exc).__name__,
            )
            result = {"status": "failed", "channels": {config_id: {"status": "failed", "error_type": "dispatch_failed"}}}
        _apply_dispatch(run, result, config_id)
        return WebUtils.response_success(_payload(run))

    @classmethod
    def apply_marker(cls, task, marker):
        run = _open_run(task)
        if run is None or not same_collection_round({"round_key": run.round_key}, marker or {}):
            return None
        marker = marker or {}
        channel = str(marker.get("channel") or "device")
        if marker.get("ok", True) is False:
            run.stage = ImmediateCollectionRun.STAGE_FAILED
            run.error_stage = ImmediateCollectionRun.STAGE_UPLOAD
            run.error_code = "channel_upload_failed"
            run.finished_at = now()
            _append_log(run, ImmediateCollectionRun.STAGE_UPLOAD, "通道上报失败", "channel_upload_failed", channel=channel)
            run.save(update_fields=["stage", "error_stage", "error_code", "finished_at", "logs"])
            return _payload(run)
        if _expects_topology(task):
            _append_log(run, ImmediateCollectionRun.STAGE_UPLOAD, "通道已上报", "", channel=channel)
            arrived = {item.get("channel") for item in run.logs if item.get("result") == "通道已上报"}
            if {"device", "topology"} - arrived:
                run.save(update_fields=["logs"])
                return _payload(run)
        run.stage = ImmediateCollectionRun.STAGE_UPLOAD
        _append_log(run, ImmediateCollectionRun.STAGE_UPLOAD, "完成标记已写入", "")
        run.save(update_fields=["stage", "logs"])
        task.sync_status = "pending"
        task.sync_round = run.round_key
        task.exec_status = CollectRunStatusType.SUCCESS
        task.save(update_fields=["sync_status", "sync_round", "exec_status"])
        return _payload(run)

    @classmethod
    def apply_direct_sync(cls, task, *, written: bool):
        task.sync_status = "success" if written else "failed"
        task.save(update_fields=["sync_status"])
        run = _open_run(task)
        if run is None:
            return None
        _append_log(run, ImmediateCollectionRun.STAGE_UPLOAD, "结果已送达 CMDB", "")
        if written:
            run.stage = ImmediateCollectionRun.STAGE_FINISHED
            run.finished_at = now()
            run.error_stage = ""
            run.error_code = ""
        else:
            run.stage = ImmediateCollectionRun.STAGE_FAILED
            run.error_stage = ImmediateCollectionRun.STAGE_SYNC
            run.error_code = "sync_failed"
            run.finished_at = now()
            _append_log(run, ImmediateCollectionRun.STAGE_SYNC, "落库失败", "sync_failed")
        run.save(update_fields=["stage", "finished_at", "error_stage", "error_code", "logs"])
        return _payload(run)

    @classmethod
    def sync(cls, task, operator):
        if task.sync_status not in {"pending", "failed"}:
            return WebUtils.response_error(error_message="没有已上报的一轮", status_code=400)
        run = ImmediateCollectionRun.objects.filter(collect_task=task).order_by("-id").first()
        task.sync_status = "running"
        task.save(update_fields=["sync_status"])
        if run is not None and run.finished_at is None:
            run.stage = ImmediateCollectionRun.STAGE_SYNC
            _append_log(run, ImmediateCollectionRun.STAGE_SYNC, "开始写入这一轮", "")
            run.save(update_fields=["stage", "logs"])
        try:
            outcome = write_uploaded_round(task)
        except Exception as exc:  # noqa: BLE001 - 同步写入边界
            logger.error(
                "event=immediate_collection_failed task_id=%s failed_stage=sync error_type=%s",
                task.id,
                type(exc).__name__,
            )
            outcome = {"success_count": 0, "failure_count": 1}
        success_count = int(outcome.get("success_count") or 0)
        failure_count = int(outcome.get("failure_count") or 0)
        failed = failure_count > 0
        task.sync_status = "failed" if failed else "success"
        task.exec_time = now()
        task.save(update_fields=["sync_status", "exec_time"])
        if run is not None:
            run.stage = ImmediateCollectionRun.STAGE_FAILED if failed else ImmediateCollectionRun.STAGE_FINISHED
            run.finished_at = now()
            run.error_stage = ImmediateCollectionRun.STAGE_SYNC if failed else ""
            run.error_code = "sync_failed" if failed else ""
            _append_log(
                run,
                ImmediateCollectionRun.STAGE_SYNC,
                f"成功 {success_count} 条，失败 {failure_count} 条",
                run.error_code,
            )
            run.save(update_fields=["stage", "finished_at", "error_stage", "error_code", "logs"])
        return WebUtils.response_success(_payload(run) if run is not None else None)


def write_uploaded_round(task):
    sync_collect_task(task.id, task.task_id or "", None, None, resolve_latest_round=True)
    return {"success_count": 1, "failure_count": 0}


def _expects_topology(task) -> bool:
    params = getattr(task, "params", None) or {}
    model_id = getattr(task, "model_id", "")
    task_type = getattr(task, "task_type", "")
    return (model_id == "network" or task_type == CollectPluginTypes.SNMP) and bool(params.get("has_network_topo"))


def _open_run(task):
    return ImmediateCollectionRun.objects.filter(collect_task=task, finished_at__isnull=True).order_by("-id").first()


def _node_id(task) -> str:
    access_point = getattr(task, "access_point", None) or []
    item = access_point[0] if access_point and isinstance(access_point[0], dict) else {}
    return str(item.get("id") or "")


def _payload(run):
    return {
        "id": f"run-{run.id}",
        "stage": run.stage,
        "round_key": run.round_key,
        "operator": run.operator,
        "started_at": run.started_at.isoformat() if run.started_at else "",
        "finished_at": run.finished_at.isoformat() if run.finished_at else "",
        "error_stage": run.error_stage,
        "error_code": run.error_code,
        "logs": run.logs,
    }


def _append_log(run, stage, text, error_code, channel=""):
    logs = list(run.logs or [])
    logs.append(
        {
            "time": now().isoformat(),
            "stage": stage,
            "result": text,
            "error_code": error_code,
            "target": "",
            "channel": channel,
        }
    )
    run.logs = logs[-_MAX_LOGS:]


def _apply_dispatch(run, result, config_id):
    channels = (result or {}).get("channels") if isinstance(result, dict) else {}
    channel = channels.get(config_id) if isinstance(channels, dict) else None
    status = str((channel or {}).get("status") or "")
    if status in {"accepted", "duplicate_active"}:
        run.stage = ImmediateCollectionRun.STAGE_COLLECT
        run.round_key = str((channel or {}).get("round_key") or "")[:128]
        _append_log(run, ImmediateCollectionRun.STAGE_DISPATCH, "采集器已确认接收本次执行指令", "")
        run.save(update_fields=["stage", "round_key", "logs"])
        return
    raw_error = str((channel or {}).get("error_type") or "dispatch_failed")
    error_code = _ERROR_CODE.get(raw_error, raw_error if raw_error.replace("_", "").isalnum() else "dispatch_failed")
    error_code = error_code[:64]
    run.stage = ImmediateCollectionRun.STAGE_FAILED
    run.error_stage = ImmediateCollectionRun.STAGE_DISPATCH
    run.error_code = error_code
    run.finished_at = now()
    _append_log(run, ImmediateCollectionRun.STAGE_DISPATCH, "指令下发失败", error_code)
    run.save(update_fields=["stage", "error_stage", "error_code", "finished_at", "logs"])
    task = run.collect_task
    task.exec_status = CollectRunStatusType.ERROR
    task.save(update_fields=["exec_status"])
