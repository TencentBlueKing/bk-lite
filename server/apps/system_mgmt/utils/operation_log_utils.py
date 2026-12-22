"""
操作日志工具函数
"""
from django.db import transaction
from ipware import get_client_ip

from apps.core.logger import system_mgmt_logger as logger
from apps.core.utils.builtin_app_i18n import localized_app_display_name
from apps.system_mgmt.models.app import App
from apps.system_mgmt.models.operation_log import OperationLog

OPERATION_LOG_WRITE_FAILED = "event=operation_log_write_failed failed_stage=persist error_type=%s"
SENSITIVE_VALUE_PLACEHOLDER = "已修改"
DETAIL_LIST_LIMIT = 50
_SENSITIVE_KEY_MARKERS = (
    "password",
    "token",
    "secret",
    "otp",
    "access_key",
    "private_key",
    "command",
    "passwd",
    "authorization",
)
# token_id 是规格要求保留的令牌引用。片段 token 会命中这个键，读接口还会再脱敏一次。
_REFERENCE_ID_KEYS = frozenset({"token_id"})
_RECORDED_OUTCOMES = frozenset(
    {
        OperationLog.OUTCOME_SUCCESS,
        OperationLog.OUTCOME_FAILURE,
        OperationLog.OUTCOME_ACCEPTED,
    }
)


def _key_is_sensitive(key):
    lowered = str(key).lower()
    if lowered in _REFERENCE_ID_KEYS:
        return False
    return any(marker in lowered for marker in _SENSITIVE_KEY_MARKERS)


def sanitize_operation_detail(value):
    """递归脱敏 detail。字段名不区分大小写，命中敏感片段时值改为「已修改」。"""
    if isinstance(value, dict):
        redacted = {}
        for key, child in value.items():
            if _key_is_sensitive(key):
                redacted[key] = SENSITIVE_VALUE_PLACEHOLDER
            else:
                redacted[key] = sanitize_operation_detail(child)
        return redacted
    if isinstance(value, list):
        return [sanitize_operation_detail(item) for item in value]
    if isinstance(value, tuple):
        return [sanitize_operation_detail(item) for item in value]
    return value


def _truncate_detail_lists(value):
    """列表超过 50 项时只留前 50 项，并在同一层带上原始长度。"""
    if isinstance(value, dict):
        output = {}
        overflow = []
        for key, child in value.items():
            if isinstance(child, list):
                if len(child) > DETAIL_LIST_LIMIT:
                    overflow.append((key, len(child)))
                    child = child[:DETAIL_LIST_LIMIT]
                output[key] = [_truncate_detail_lists(item) for item in child]
            else:
                output[key] = _truncate_detail_lists(child)
        if overflow and "total" not in output:
            if len(overflow) == 1:
                output["total"] = overflow[0][1]
            else:
                for key, length in overflow:
                    total_key = f"{key}_total"
                    if total_key not in output:
                        output[total_key] = length
        return output
    if isinstance(value, list):
        return [_truncate_detail_lists(item) for item in value]
    return value


def bound_operation_detail(value):
    """写入前脱敏，并把超长列表截断。读接口只脱敏，不改已经落库的列表。"""
    return _truncate_detail_lists(sanitize_operation_detail(value))


def normalize_outcome(outcome):
    if outcome in _RECORDED_OUTCOMES:
        return outcome
    return OperationLog.OUTCOME_UNRECORDED


def normalize_failure_reason(outcome, failure_reason):
    if outcome != OperationLog.OUTCOME_FAILURE:
        return ""
    return failure_reason or ""


def _localized_app_label(name, display_name="", is_build_in=True, loader=None):
    if loader and is_build_in:
        translated = localized_app_display_name(name, loader)
        if translated:
            return translated
    return display_name or name or ""


def app_display_name_map(names=None, loader=None):
    queryset = App.objects.all()
    if names is not None:
        queryset = queryset.filter(name__in=set(names))
    return {
        name: _localized_app_label(name, display_name, is_build_in, loader)
        for name, display_name, is_build_in in queryset.values_list("name", "display_name", "is_build_in")
    }


def resolve_app_display_name(app, mapping=None, loader=None):
    if mapping is None:
        mapping = app_display_name_map([app] if app else [], loader=loader)
    if app in mapping:
        return mapping[app]
    if loader:
        translated = localized_app_display_name(app, loader)
        if translated:
            return translated
    return app or ""


def persist_operation_log(
    *,
    username,
    source_ip,
    app,
    action_type,
    summary="",
    domain="domain.com",
    target_type="",
    target_id="",
    target_name="",
    detail=None,
    outcome="",
    failure_reason="",
    idempotency_key=None,
):
    recorded_outcome = normalize_outcome(outcome)
    fields = {
        "username": username,
        "source_ip": source_ip,
        "app": app,
        "action_type": action_type,
        "summary": summary,
        "domain": domain,
        "target_type": target_type or "",
        "target_id": str(target_id or ""),
        "target_name": target_name or "",
        "detail": bound_operation_detail(detail or {}),
        "outcome": recorded_outcome,
        "failure_reason": normalize_failure_reason(recorded_outcome, failure_reason),
    }
    if idempotency_key is not None:
        fields["idempotency_key"] = idempotency_key
    # 嵌套 atomic 只建保存点。插入失败只回滚这一条，外层业务事务保持可用。
    with transaction.atomic():
        return OperationLog.objects.create(**fields)


def record_operation_log_failure(exc):
    logger.error(OPERATION_LOG_WRITE_FAILED, type(exc).__name__, exc_info=True)


def log_operation(
    request,
    action_type,
    app,
    summary,
    *,
    target_type="",
    target_id="",
    target_name="",
    detail=None,
    outcome="",
    failure_reason="",
):
    """
    记录操作日志。新参数均可选；未传 outcome 时存空字符串，表示未记录。
    写入失败只记错误，不影响主业务。
    """
    try:
        client_ip, _ = get_client_ip(request)
        return persist_operation_log(
            username=request.user.username,
            source_ip=client_ip or "0.0.0.0",
            app=app,
            action_type=action_type,
            summary=summary,
            domain=getattr(request.user, "domain", "domain.com"),
            target_type=target_type,
            target_id=target_id,
            target_name=target_name,
            detail=detail,
            outcome=outcome,
            failure_reason=failure_reason,
        )
    except Exception as exc:
        record_operation_log_failure(exc)
        return None


def success_logger_for(app, *, default_target_type=""):
    """绑定页面所属应用与默认对象类型。写入与脱敏仍由 log_operation 负责，调用方只提交业务字段。"""

    def record(request, action_type, summary, *, target_type=default_target_type, target_id="", target_name="", detail=None):
        log_operation(
            request,
            action_type,
            app,
            summary,
            target_type=target_type,
            target_id="" if target_id is None else target_id,
            target_name=target_name or "",
            detail=detail,
            outcome=OperationLog.OUTCOME_SUCCESS,
        )

    return record
