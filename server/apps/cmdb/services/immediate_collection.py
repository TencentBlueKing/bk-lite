import ipaddress
import re
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.timezone import now

from apps.cmdb.collection.round_identity import same_collection_round
from apps.cmdb.constants.constants import CollectPluginTypes, CollectRunStatusType
from apps.cmdb.models.collect_access_check import CollectAccessCheck
from apps.cmdb.models.immediate_collection_run import ImmediateCollectionRun
from apps.cmdb.tasks.celery_tasks import sync_collect_task
from apps.core.logger import cmdb_logger as logger
from apps.core.utils.numeric import int_or_default
from apps.core.utils.projection import pick_attrs
from apps.core.utils.web_utils import WebUtils
from apps.rpc.node_mgmt import NodeMgmt

_ERROR_CODE = {
    "NodeBusy": "node_busy",
    "AcceptanceMetricMissing": "acceptance_missing",
    "not_linux": "not_linux",
}
_FAILURE_TEXT = {
    "node_busy": "节点正在执行另一次采集",
    "not_linux": "采集节点不是 Linux",
    "acceptance_missing": "采集器没有返回接纳结果",
    "missing_round_key": "采集器没有带回这一轮的身份",
    "dispatch_failed": "指令没有下发到节点",
    "config_missing": "采集配置还没有下发到节点",
    "node_mismatch": "执行节点不匹配",
    "withdraw_failed": "暂停配置没有撤回，周期采集可能继续",
    "periodic_in_progress": "周期任务正在采集，本次手动执行已终止。",
    "stage_timeout": "超过时限，没有收到完成回程",
    "collect_failed": "目标资源没有采集成功",
    "collection_failed": "目标资源没有采集成功",
    "snmp_no_response": "设备没有 SNMP 响应",
    "authentication_failed": "认证失败",
    "credential_user": "用户名不正确",
    "credential_password": "密码不正确",
    "credential_user_or_password": "用户名或密码不正确",
    "credential_database": "数据库名不正确",
    "credential_token": "令牌不正确",
    "target_unreachable": "目标不可达",
    "tls_validation_failed": "证书校验没有通过",
    "plugin_timeout": "采集超时",
    "marker_not_published": "采集已结束，但完成标记没有写入",
    "channel_upload_failed": "这一通道的数据没有上报成功",
    "sync_failed": "写入 CMDB 失败",
    "credential_ok": "凭据可用",
    "probe_ok": "探测通过",
    "network_unreachable": "网络不通",
    "credential_rejected": "凭据不正确",
    "permission_denied": "权限不足",
    "no_response": "无响应",
    "protocol_or_tls": "协议或证书不符",
    "service_unavailable": "服务不可用",
    "rate_limited": "请求被限流",
    "unsupported": "不能测",
    "probe_error": "探测异常",
    "system_error": "系统错误",
    "no_credential": "凭据未配置",
    "tcp_connection_refused": "连接被拒绝",
    "tcp_connect_timeout": "连接超时",
    "tcp_connect_failed": "连接失败",
    "tcp_no_route": "没有路由",
    "dns_resolution_failed": "解析失败",
    "domain_missing": "域名缺失",
    "tls_handshake_failed": "握手失败",
    "service_credential_rejected": "服务凭据不正确",
    "enable_rejected": "Enable 未通过",
    "local_channel_ok": "本机执行通道可用",
    "capability_denied": "权限不足",
    "protocol_mismatch": "对端不是预期协议",
    "redfish_protocol_mismatch": "对端不是预期协议",
    "influxdb_protocol_mismatch": "对端不是预期协议",
}
_UNKNOWN_REASON = "未能判定具体原因"
_FAILURE_SAMPLE_RE = re.compile(r"^[A-Za-z0-9._:-]{1,255}\|[a-z_]{1,32}\|[a-z][a-z0-9_]{0,63}$")
_DECISION_TEXT = {
    "empty_raw": "这一轮没有读到可写入的数据",
    "pc_empty": "没有发现 PC 的最新上报",
    "all_raw_failed": "这一轮采集结果全部失败",
    "partial": "有一部分数据没有写入",
    "collection_exception": "采集执行失败",
    "result_persistence": "采集结果没有写入",
    "timeout": "采集执行超时",
    "force_stop": "采集被停止",
    "sync_blocked": "同步已停止",
    "ip_scan_no_targets": "所选范围没有可扫描的地址",
    "ip_scan_probe_error": "探活没有完成",
    "ip_scan_no_reply": "没有发现在线地址",
    "asset_sync_failed": "资产没有写入",
    "unclassified": "写入 CMDB 失败",
    "config_version_changed": "节点配置已变化，这一轮没有写入",
}
_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_TIMEOUT_DETAIL_RE = re.compile(r"^(?:\S{1,64} 的)?(?:远程脚本|采集调用)在[1-9][0-9]{0,4}秒内没有返回$")
_SCRIPT_DETAIL_RE = re.compile(r"^(?:\S{1,64} 的)?(?:脚本输出不符合解析条件，无法解析(?:。脚本输出：\S.{0,100})?" r"|脚本退出码为 [1-9][0-9]{0,4}(?:。脚本输出：\S.{0,100})?)$")
_TIMEOUT_GUIDE = "可先调大超时时间；调大后仍超时，就是目标上的采集命令卡住了。"
_DISPATCH_DETAIL_RE = re.compile(
    r"^(?:采集器访问 https?://[A-Za-z0-9._:-]{1,80}(?::[0-9]{1,5})?"
    r"(?:/[A-Za-z0-9._~:/?#&=%-]{0,120})? 时|采集器插件 [a-z0-9_]{1,32} )"
    r"(?:连接被重置|连接被拒绝|超时|域名无法解析|网络不可达)$"
)
_STACK_RE = re.compile(r"Traceback \(most recent call last\)|File [\"'].+[\"'], line \d+|\b[A-Za-z_][A-Za-z0-9_]*(?:Error|Exception)\b")
_MAX_LOGS = 50
# 表单 timeout 是单目标预算。配置采集默认 80 路并行，整轮按波次加上报收口。
_TARGETS_PER_WAVE = 80
_PUBLISH_SLACK_SECONDS = 120
_MAX_STAGE_BUDGET_SECONDS = 2 * 60 * 60
_MAX_BUDGET_TARGETS = 10_000
_ACTIVE_STAGES = (
    ImmediateCollectionRun.STAGE_DISPATCH,
    ImmediateCollectionRun.STAGE_COLLECT,
    ImmediateCollectionRun.STAGE_UPLOAD,
    ImmediateCollectionRun.STAGE_SYNC,
)


def latest_run_payload(task):
    run = ImmediateCollectionRun.objects.filter(collect_task=task).order_by("-id").first()
    if run is None:
        return None
    return _payload(run)


def expire_open_run(task):
    run = _open_run(task)
    if run is None:
        return None
    error_stage = run.stage if run.stage in _ACTIVE_STAGES else ImmediateCollectionRun.STAGE_DISPATCH
    run.stage = ImmediateCollectionRun.STAGE_FAILED
    run.error_stage = error_stage
    run.error_code = "stage_timeout"
    run.finished_at = now()
    _append_log(run, run.error_stage, _failure_text("stage_timeout"), "stage_timeout")
    run.save(update_fields=["stage", "error_stage", "error_code", "finished_at", "logs"])
    return _payload(run)


def expire_stale_open_runs():
    expired = 0
    runs = ImmediateCollectionRun.objects.filter(finished_at__isnull=True).select_related("collect_task")
    current = now()
    for run in runs:
        budget = _stage_budget_seconds(run.collect_task)
        anchor = _last_activity_at(run)
        if anchor and anchor <= current - timedelta(seconds=budget):
            expire_open_run(run.collect_task)
            expired += 1
    return expired


def settle_synced_run(task_id, exec_status, digest):
    from apps.cmdb.models.collect_model import CollectModels

    task = CollectModels.objects.filter(id=task_id).first()
    run = _open_run(task) if task is not None else None
    if task is None or run is None or run.stage not in {ImmediateCollectionRun.STAGE_UPLOAD, ImmediateCollectionRun.STAGE_SYNC}:
        return None
    digest = digest or {}
    if str(digest.get("decision") or "") == "config_version_changed":
        run.stage = ImmediateCollectionRun.STAGE_FAILED
        run.finished_at = now()
        run.error_stage = ImmediateCollectionRun.STAGE_SYNC
        run.error_code = "config_version_changed"
        _append_log(run, ImmediateCollectionRun.STAGE_SYNC, _DECISION_TEXT["config_version_changed"], "config_version_changed")
        run.save(update_fields=["stage", "finished_at", "error_stage", "error_code", "logs"])
        return _payload(run)
    success_count, failure_count = _sync_counts(digest)
    failed = exec_status in {CollectRunStatusType.ERROR, CollectRunStatusType.PARTIAL_SUCCESS} or failure_count > 0
    if failed and failure_count == 0:
        failure_count = 1
    task.exec_time = now()
    task.save(update_fields=["exec_time"])
    run.stage = ImmediateCollectionRun.STAGE_FAILED if failed else ImmediateCollectionRun.STAGE_FINISHED
    run.finished_at = now()
    run.error_stage = ImmediateCollectionRun.STAGE_SYNC if failed else ""
    run.error_code = "sync_failed" if failed else ""
    _append_log(
        run,
        ImmediateCollectionRun.STAGE_SYNC,
        _sync_log_text(task, digest, success_count, failure_count, failed, exec_status),
        run.error_code,
    )
    run.save(update_fields=["stage", "finished_at", "error_stage", "error_code", "logs"])
    return _payload(run)


def _sync_counts(digest) -> tuple[int, int]:
    write_keys = ("add_success", "update_success", "delete_success", "add_error", "update_error", "delete_error", "association_error")
    if any(key in digest for key in write_keys):
        success = sum(int(digest.get(key) or 0) for key in ("add_success", "update_success", "delete_success"))
        failed = sum(int(digest.get(key) or 0) for key in ("add_error", "update_error", "delete_error", "association_error"))
        return success, failed
    return int(digest.get("collect_success") or 0), int(digest.get("collect_failed") or 0)


def _sync_failure_reasons(task) -> str:
    format_data = getattr(task, "format_data", None) or {}
    if not isinstance(format_data, dict):
        return ""
    grouped = []
    index = {}
    for key in ("add", "update", "delete", "association"):
        rows = format_data.get(key) or []
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict) or row.get("_status") == "success":
                continue
            text = _public_reason(row.get("_error"))
            if not text:
                continue
            label = _instance_label(row)
            if text not in index:
                if len(grouped) == 3:
                    continue
                index[text] = len(grouped)
                grouped.append((text, []))
            names = grouped[index[text]][1]
            if label and label not in names and len(names) < 3:
                names.append(label)
    if grouped:
        return "；".join(f"{reason}（{'、'.join(names)}）" if names else reason for reason, names in grouped)
    return _public_reason(format_data.get("__sync_blocked_reason__"))


def _sync_log_text(task, digest, success_count, failure_count, failed, exec_status) -> str:
    summary = f"成功 {success_count} 条，失败 {failure_count} 条"
    if not failed:
        return summary
    reason = _sync_failure_reasons(task) or _decision_reason(digest, exec_status)
    return f"{summary}。{reason}"


def _decision_reason(digest, exec_status) -> str:
    decision = str((digest or {}).get("decision") or "")
    if decision in _DECISION_TEXT:
        return _DECISION_TEXT[decision]
    if exec_status == CollectRunStatusType.PARTIAL_SUCCESS:
        return _DECISION_TEXT["partial"]
    if exec_status == CollectRunStatusType.TIME_OUT:
        return _DECISION_TEXT["timeout"]
    return _FAILURE_TEXT["sync_failed"]


def _instance_label(row: dict) -> str:
    for key in ("inst_name", "ip", "name"):
        text = _public_reason(row.get(key))
        if text:
            return text
    return ""


def _optional_count(value):
    if value is None or value == "":
        return None
    return int_or_default(value)


def _collect_result_text(message, *, failed: bool, error_code: str) -> str:
    done = _optional_count(message.get("done"))
    total = _optional_count(message.get("total"))
    missed = _optional_count(message.get("failed"))
    if missed is None and done is not None and total is not None:
        missed = max(total - done, 0)
    reason = _reason_text(error_code)
    head = (reason or _FAILURE_TEXT["collect_failed"]) if failed else "目标采集结束"
    if done is None or missed is None:
        if not failed and reason:
            text = f"{head}。{reason}"
        else:
            text = head
        return _with_timeout_hint(_with_timeout_detail(text, message), error_code)
    if missed and not (failed and done == 0):
        counts = f"成功 {done}，失败 {missed}"
    else:
        counts = f"成功 {done}，未完成 {missed}"
    if failed:
        text = f"{head}，{counts}"
    elif missed and reason:
        text = f"{head}，{counts}。{reason}"
    else:
        text = f"{head}，{counts}"
    return _with_timeout_hint(_with_timeout_detail(text, message), error_code)


def _reason_text(error_code: str) -> str:
    code = str(error_code or "").strip()
    if not code:
        return ""
    return _FAILURE_TEXT.get(code, _UNKNOWN_REASON)


def _failure_sample_text(message) -> str:
    raw = str((message or {}).get("failures") or "").strip()
    if not raw or raw == "-":
        return ""
    lines = []
    for item in raw.split(","):
        sample = item.strip()
        if not _FAILURE_SAMPLE_RE.fullmatch(sample):
            continue
        target, _stage, code = sample.split("|", 2)
        lines.append(f"{target} {_reason_text(code)}")
    shown = lines[:3]
    text = "；".join(shown)
    missed = _optional_count((message or {}).get("failed"))
    total = max(len(lines), missed or 0)
    if shown and total > len(shown):
        text = f"{text}；另有 {total - len(shown)} 个失败目标"
    return text


def _with_timeout_detail(text: str, message) -> str:
    detail = str((message or {}).get("detail") or "").strip()
    if (_TIMEOUT_DETAIL_RE.fullmatch(detail) or _SCRIPT_DETAIL_RE.fullmatch(detail)) and detail not in text:
        text = f"{text}。{detail}"
    samples = _failure_sample_text(message)
    if samples and samples not in text:
        text = f"{text}。{samples}"
    return text


_CONFIG_FILE_MODEL_IDS = frozenset({"config_file", "network_config_file"})
_UUID_HEX_RE = re.compile(r"^[0-9a-f]{32}$")
_DIRECT_SYNC_PROGRESS = "配置文件回传进度"


def oneshot_config_ids(task, *, test=False):
    ids = [f"cmdb_{task.id}"]
    if str(getattr(task, "model_id", "") or "") in _CONFIG_FILE_MODEL_IDS:
        child_ids = []
        for item in getattr(task, "instances", None) or []:
            if not isinstance(item, dict):
                continue
            raw = str(item.get("inst_uuid") or "").replace("-", "").lower()
            if _UUID_HEX_RE.fullmatch(raw):
                child_ids.append(f"cmdb_{task.id}_{raw}")
        if child_ids:
            ids = child_ids
    if test:
        return [f"{config_id}_test" for config_id in ids]
    return ids


def _with_timeout_hint(text: str, error_code: str) -> str:
    if error_code != "plugin_timeout" or _TIMEOUT_GUIDE in text:
        return text
    if "没有返回" in text:
        return f"{text}。{_TIMEOUT_GUIDE}"
    return f"{text}。时限内没有返回。{_TIMEOUT_GUIDE}"


def _public_reason(value) -> str:
    text = " ".join(str(value or "").split())
    if not text or _STACK_RE.search(text):
        return ""
    return text[:80]


def _failure_text(code: str, default: str = "dispatch_failed") -> str:
    if code:
        return _FAILURE_TEXT.get(code) or _UNKNOWN_REASON
    return _FAILURE_TEXT[default]


def _stable_code(raw: str, default: str) -> str:
    code = str(raw or "").strip()[:64]
    if code in _FAILURE_TEXT or _CODE_RE.fullmatch(code):
        return code
    return default


class ImmediateCollectionService:
    @classmethod
    def start(cls, task, operator):
        if getattr(task, "task_type", "") == CollectPluginTypes.K8S:
            return WebUtils.response_error(error_message="K8s 不支持立即采集", status_code=400)
        if CollectAccessCheck.objects.filter(task_id=task.pk, status="running").exists():
            return WebUtils.response_error(
                {"error_code": "check_running"},
                error_message="连通性测试进行中",
                status_code=409,
            )
        open_run = _open_run(task)
        if open_run is not None:
            return WebUtils.response_success(_payload(open_run))

        try:
            with transaction.atomic():
                run = ImmediateCollectionRun.objects.create(
                    collect_task=task,
                    stage=ImmediateCollectionRun.STAGE_DISPATCH,
                    operator=operator or "",
                    started_at=now(),
                    logs=[],
                )
        except IntegrityError:
            open_run = _open_run(task)
            if open_run is not None:
                return WebUtils.response_success(_payload(open_run))
            raise
        config_ids = oneshot_config_ids(task)
        node_id = _node_id(task)
        paused = not bool(getattr(task, "enabled", True))
        if paused and not _project_paused_task(task, run):
            return WebUtils.response_success(_payload(run))
        try:
            result = NodeMgmt().run_telegraf_child_configs_once(
                request_id=f"immediate-{run.id}",
                config_ids=config_ids,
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
            result = {
                "status": "failed",
                "channels": {config_id: {"status": "failed", "error_type": "dispatch_failed"} for config_id in config_ids},
            }
        finally:
            if paused:
                withdraw_warning = not _withdraw_paused_task(task, run)
            else:
                withdraw_warning = False
        _apply_dispatch(run, result, config_ids, withdraw_warning=withdraw_warning)
        return WebUtils.response_success(_payload(run))

    @classmethod
    def apply_progress(cls, task, message):
        run = _open_run(task)
        message = message or {}
        round_key = str(message.get("round_key") or "")
        if run is None or not round_key or run.round_key != round_key:
            return None
        stage = str(message.get("stage") or "")
        result = str(message.get("result") or "")
        channel = str(message.get("channel") or "")[:32]
        default_code = "collect_failed" if stage == "collect" else "marker_not_published"
        reported = str(message.get("error_code") or "").strip()
        if result == "failed":
            error_code = _stable_code(reported, default_code)
        else:
            error_code = reported if reported in _FAILURE_TEXT else ""
        if _progress_seen(run, stage, result, error_code, channel):
            return _payload(run)
        done = message.get("done")
        total = message.get("total")
        if stage == "collect" and result == "succeeded":
            _append_log(
                run,
                ImmediateCollectionRun.STAGE_COLLECT,
                _collect_result_text(message, failed=False, error_code=error_code),
                error_code,
                channel=channel,
                done=done,
                total=total,
            )
            if run.stage == ImmediateCollectionRun.STAGE_COLLECT:
                run.stage = ImmediateCollectionRun.STAGE_UPLOAD
            run.save(update_fields=["stage", "logs"])
            return _payload(run)
        if stage == "collect" and result == "failed":
            _append_log(
                run,
                ImmediateCollectionRun.STAGE_COLLECT,
                _collect_result_text(message, failed=True, error_code=error_code),
                error_code,
                channel=channel,
                done=done,
                total=total,
            )
            if str(getattr(task, "model_id", "") or "") in _CONFIG_FILE_MODEL_IDS:
                run.save(update_fields=["logs"])
                return _payload(run)
            run.stage = ImmediateCollectionRun.STAGE_FAILED
            run.error_stage = ImmediateCollectionRun.STAGE_COLLECT
            run.error_code = error_code
            run.finished_at = now()
            run.save(update_fields=["stage", "error_stage", "error_code", "finished_at", "logs"])
            return _payload(run)
        if stage == "upload" and result == "succeeded":
            _append_log(run, ImmediateCollectionRun.STAGE_UPLOAD, "完成标记已写入", "", channel=channel)
            run.stage = ImmediateCollectionRun.STAGE_UPLOAD
            run.save(update_fields=["stage", "logs"])
            _queue_sync(task.id)
            return _payload(run)
        if stage == "upload" and result == "failed":
            run.stage = ImmediateCollectionRun.STAGE_FAILED
            run.error_stage = ImmediateCollectionRun.STAGE_UPLOAD
            run.error_code = error_code
            run.finished_at = now()
            _append_log(
                run,
                ImmediateCollectionRun.STAGE_UPLOAD,
                _failure_text(error_code, "marker_not_published"),
                error_code,
                channel=channel,
            )
            run.save(update_fields=["stage", "error_stage", "error_code", "finished_at", "logs"])
            return _payload(run)
        return _payload(run)

    @classmethod
    def apply_marker(cls, task, marker):
        run = _open_run(task)
        if run is None or not same_collection_round({"round_key": run.round_key}, marker or {}):
            return None
        if any(item.get("result") == "完成标记已写入" for item in run.logs or []):
            return _payload(run)
        marker = marker or {}
        channel = str(marker.get("channel") or "device")
        if marker.get("ok", True) is False:
            run.stage = ImmediateCollectionRun.STAGE_FAILED
            run.error_stage = ImmediateCollectionRun.STAGE_UPLOAD
            run.error_code = "channel_upload_failed"
            run.finished_at = now()
            _append_log(run, ImmediateCollectionRun.STAGE_UPLOAD, _failure_text("channel_upload_failed"), "channel_upload_failed", channel=channel)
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
        _queue_sync(task.id)
        return _payload(run)

    @classmethod
    def apply_direct_sync(cls, task, *, written: bool, collect_failed: bool = False, instance_uuid: str = ""):
        with transaction.atomic():
            run = ImmediateCollectionRun.objects.select_for_update().filter(collect_task=task, finished_at__isnull=True).order_by("-id").first()
            if run is None:
                return None
            key = _config_file_callback_key(task, instance_uuid)
            if key is None:
                return _payload(run)
            state = _direct_sync_state(run)
            received = dict((state or {}).get("received") or {})
            if key in received:
                return _payload(run)
            if collect_failed:
                received[key] = "collect_failed"
            elif written:
                received[key] = "written"
            else:
                received[key] = "sync_failed"
            expected = _config_file_expected_callbacks(task)
            _upsert_direct_sync_log(run, received, expected)
            if len(received) < expected:
                run.save(update_fields=["logs"])
                return _payload(run)
            outcomes = set(received.values())
            if outcomes == {"collect_failed"}:
                run.stage = ImmediateCollectionRun.STAGE_FAILED
                run.error_stage = ImmediateCollectionRun.STAGE_COLLECT
                run.error_code = "collect_failed"
                run.finished_at = now()
                _append_log(run, ImmediateCollectionRun.STAGE_COLLECT, _failure_text("collect_failed"), "collect_failed")
                run.save(update_fields=["stage", "finished_at", "error_stage", "error_code", "logs"])
                return _payload(run)
            if "written" in outcomes or "sync_failed" in outcomes:
                _append_log(run, ImmediateCollectionRun.STAGE_UPLOAD, "结果已送达 CMDB", "")
            if "collect_failed" in outcomes:
                run.stage = ImmediateCollectionRun.STAGE_FAILED
                run.error_stage = ImmediateCollectionRun.STAGE_COLLECT
                run.error_code = "collect_failed"
                run.finished_at = now()
                _append_log(run, ImmediateCollectionRun.STAGE_COLLECT, _failure_text("collect_failed"), "collect_failed")
            elif "sync_failed" in outcomes:
                run.stage = ImmediateCollectionRun.STAGE_FAILED
                run.error_stage = ImmediateCollectionRun.STAGE_SYNC
                run.error_code = "sync_failed"
                run.finished_at = now()
                _append_log(run, ImmediateCollectionRun.STAGE_SYNC, _failure_text("sync_failed"), "sync_failed")
            else:
                run.stage = ImmediateCollectionRun.STAGE_FINISHED
                run.finished_at = now()
                run.error_stage = ""
                run.error_code = ""
            run.save(update_fields=["stage", "finished_at", "error_stage", "error_code", "logs"])
            return _payload(run)


def _project_paused_task(task, run) -> bool:
    """周期开关关闭时节点上没有常驻配置。手动这一轮临时下发，用完再撤。"""
    from apps.cmdb.services.collect_service import CollectModelService

    try:
        CollectModelService.push_butch_node_params(task)
    except Exception as exc:  # noqa: BLE001 - 节点下发是外部边界
        logger.error(
            "event=immediate_collection_failed run_id=%s task_id=%s failed_stage=dispatch error_type=%s",
            run.id,
            task.id,
            type(exc).__name__,
        )
        _finish_dispatch(run, "dispatch_failed", _failure_text("dispatch_failed"), change_exec_status=True)
        return False
    return True


def _withdraw_paused_task(task, run) -> bool:
    from apps.cmdb.services.collect_service import CollectModelService

    last_error = "RuntimeError"
    for _attempt in (1, 2):
        try:
            CollectModelService.delete_butch_node_params(task)
            return True
        except Exception as exc:  # noqa: BLE001 - 撤回失败不能改写这次手动执行的结果
            last_error = type(exc).__name__
            logger.error(
                "event=immediate_collection_withdraw_failed run_id=%s task_id=%s failed_stage=dispatch error_type=%s",
                run.id,
                task.id,
                last_error,
            )
    return False


def _expects_topology(task) -> bool:
    params = getattr(task, "params", None) or {}
    model_id = getattr(task, "model_id", "")
    task_type = getattr(task, "task_type", "")
    return (model_id == "network" or task_type == CollectPluginTypes.SNMP) and bool(params.get("has_network_topo"))


def _open_run(task):
    return ImmediateCollectionRun.objects.filter(collect_task=task, finished_at__isnull=True).order_by("-id").first()


def _stage_budget_seconds(task) -> int:
    per_target = int(getattr(task, "timeout", None) or 300)
    if per_target < 1:
        per_target = 300
    targets = _target_count(task)
    waves = (targets + _TARGETS_PER_WAVE - 1) // _TARGETS_PER_WAVE
    return min(_MAX_STAGE_BUDGET_SECONDS, per_target * max(1, waves) + _PUBLISH_SLACK_SECONDS)


def _target_count(task) -> int:
    instances = getattr(task, "instances", None) or []
    if isinstance(instances, list) and instances:
        return min(_MAX_BUDGET_TARGETS, len(instances))
    return _count_ip_range(getattr(task, "ip_range", None))


def _count_ip_range(value) -> int:
    text = str(value or "").strip()
    if not text:
        return 1
    total = 0
    for segment in text.split(","):
        segment = segment.strip()
        if not segment:
            continue
        total += _segment_count(segment)
        if total >= _MAX_BUDGET_TARGETS:
            return _MAX_BUDGET_TARGETS
    return max(1, total)


def _segment_count(segment: str) -> int:
    if "/" in segment:
        try:
            count = int(ipaddress.ip_network(segment, strict=False).num_addresses)
        except ValueError:
            return 1
        if count < 1:
            return 1
        return min(_MAX_BUDGET_TARGETS, count)
    if "-" in segment and segment.count(".") >= 3:
        start, _, end = segment.partition("-")
        try:
            count = int(ipaddress.IPv4Address(end.strip())) - int(ipaddress.IPv4Address(start.strip())) + 1
        except ValueError:
            return 1
        return count if count > 0 else 1
    return 1


def _last_activity_at(run):
    for item in reversed(run.logs or []):
        parsed = parse_datetime(str(item.get("time") or ""))
        if parsed is None:
            continue
        if timezone.is_naive(parsed):
            parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
        return parsed
    return run.started_at


def _node_id(task) -> str:
    access_point = getattr(task, "access_point", None) or []
    item = access_point[0] if access_point and isinstance(access_point[0], dict) else {}
    return str(item.get("id") or "")


def _payload(run):
    return {
        "id": f"run-{run.id}",
        **pick_attrs(run, "stage", "round_key", "operator"),
        "started_at": run.started_at.isoformat() if run.started_at else "",
        "finished_at": run.finished_at.isoformat() if run.finished_at else "",
        "error_stage": run.error_stage,
        "error_code": run.error_code,
        "logs": [public for item in (run.logs or []) if (public := _public_log(item))],
    }


# 完成标记和指标常在同一秒写入。立刻查 VictoriaMetrics 会落在样本可见之前。
_VM_INGEST_WAIT_SECONDS = 10


def _queue_sync(task_id):
    def _send():
        sync_collect_task.apply_async(
            args=(task_id,),
            kwargs={"resolve_latest_round": True},
            countdown=_VM_INGEST_WAIT_SECONDS,
        )

    transaction.on_commit(_send)


def _progress_seen(run, stage, result, error_code, channel):
    if result == "failed":
        return any(item.get("stage") == stage and item.get("error_code") == error_code and item.get("channel") == channel for item in run.logs or [])
    if stage == "collect" and result == "succeeded":
        return any(
            item.get("stage") == stage
            and str(item.get("result") or "").startswith("目标采集结束")
            and item.get("error_code") == error_code
            and item.get("channel") == channel
            for item in run.logs or []
        )
    expected = {("upload", "succeeded"): "完成标记已写入"}.get((stage, result))
    if expected is None:
        return False
    return any(
        item.get("stage") == stage and item.get("result") == expected and item.get("error_code") == error_code and item.get("channel") == channel
        for item in run.logs or []
    )


def _public_log(item):
    if not isinstance(item, dict) or item.get("result") == _DIRECT_SYNC_PROGRESS:
        return None
    return {key: value for key, value in item.items() if key not in {"received", "expected"}}


def _config_file_instance_uuids(task) -> set[str]:
    uuids = set()
    for item in getattr(task, "instances", None) or []:
        if not isinstance(item, dict):
            continue
        raw = str(item.get("inst_uuid") or "").strip().lower()
        if raw:
            uuids.add(raw)
    return uuids


def _config_file_callback_key(task, instance_uuid: str):
    allowed = _config_file_instance_uuids(task)
    raw = str(instance_uuid or "").strip().lower()
    if not allowed:
        return (raw or "-")[:64]
    if raw in allowed:
        return raw[:64]
    return None


def _config_file_expected_callbacks(task) -> int:
    return max(1, len(_config_file_instance_uuids(task)))


def _direct_sync_state(run):
    for item in reversed(run.logs or []):
        if isinstance(item, dict) and item.get("result") == _DIRECT_SYNC_PROGRESS:
            return item
    return None


def _upsert_direct_sync_log(run, received, expected):
    logs = [item for item in (run.logs or []) if not (isinstance(item, dict) and item.get("result") == _DIRECT_SYNC_PROGRESS)]
    logs.append(
        {
            "time": now().isoformat(),
            "stage": ImmediateCollectionRun.STAGE_UPLOAD,
            "result": _DIRECT_SYNC_PROGRESS,
            "error_code": "",
            "target": "",
            "channel": "",
            "received": received,
            "expected": expected,
        }
    )
    run.logs = logs[-_MAX_LOGS:]


def _append_log(run, stage, text, error_code, channel="", done=None, total=None):
    logs = list(run.logs or [])
    entry = {
        "time": now().isoformat(),
        "stage": stage,
        "result": text,
        "error_code": error_code,
        "target": "",
        "channel": channel,
    }
    if done is not None:
        entry["done"] = done
    if total is not None:
        entry["total"] = total
    logs.append(entry)
    run.logs = logs[-_MAX_LOGS:]


def _with_withdraw_warning(text: str, withdraw_warning: bool) -> str:
    if not withdraw_warning:
        return text
    return f"{text}。{_FAILURE_TEXT['withdraw_failed']}"


def _finish_dispatch(run, error_code, text, *, change_exec_status):
    run.stage = ImmediateCollectionRun.STAGE_FAILED
    run.error_stage = ImmediateCollectionRun.STAGE_DISPATCH
    run.error_code = error_code
    run.finished_at = now()
    _append_log(run, ImmediateCollectionRun.STAGE_DISPATCH, text, error_code)
    run.save(update_fields=["stage", "error_stage", "error_code", "finished_at", "logs"])
    if change_exec_status:
        task = run.collect_task
        task.exec_status = CollectRunStatusType.ERROR
        task.save(update_fields=["exec_status"])


def _dispatch_channel(result, config_ids):
    channels = (result or {}).get("channels") if isinstance(result, dict) else {}
    if not isinstance(channels, dict):
        channels = {}
    selected = {}
    for config_id in config_ids:
        channel = channels.get(config_id) or {}
        status = str(channel.get("status") or "")
        if status == "duplicate_active":
            return channel
        if status != "accepted":
            return channel
        selected = channel
    return selected


def _apply_dispatch(run, result, config_ids, withdraw_warning=False):
    channel = _dispatch_channel(result, config_ids)
    status = str((channel or {}).get("status") or "")
    if status == "duplicate_active":
        _finish_dispatch(
            run,
            "periodic_in_progress",
            _with_withdraw_warning(_failure_text("periodic_in_progress"), withdraw_warning),
            change_exec_status=False,
        )
        return
    if status == "accepted":
        round_key = str((channel or {}).get("round_key") or "")[:128]
        if not round_key:
            _finish_dispatch(
                run,
                "missing_round_key",
                _with_withdraw_warning(_failure_text("missing_round_key"), withdraw_warning),
                change_exec_status=False,
            )
            return
        run.stage = ImmediateCollectionRun.STAGE_COLLECT
        run.round_key = round_key
        _append_log(
            run,
            ImmediateCollectionRun.STAGE_DISPATCH,
            _with_withdraw_warning("采集器已确认接收本次执行指令", withdraw_warning),
            "withdraw_failed" if withdraw_warning else "",
        )
        run.save(update_fields=["stage", "round_key", "logs"])
        return
    raw_error = str((channel or {}).get("error_type") or "dispatch_failed")
    error_code = _stable_code(_ERROR_CODE.get(raw_error, raw_error), "dispatch_failed")
    detail = str((channel or {}).get("error_detail") or "").strip()
    reason = detail if _DISPATCH_DETAIL_RE.fullmatch(detail) else _failure_text(error_code)
    run.stage = ImmediateCollectionRun.STAGE_FAILED
    run.error_stage = ImmediateCollectionRun.STAGE_DISPATCH
    run.error_code = error_code
    run.finished_at = now()
    _append_log(run, ImmediateCollectionRun.STAGE_DISPATCH, _with_withdraw_warning(reason, withdraw_warning), error_code)
    run.save(update_fields=["stage", "error_stage", "error_code", "finished_at", "logs"])
    task = run.collect_task
    task.exec_status = CollectRunStatusType.ERROR
    task.save(update_fields=["exec_status"])
