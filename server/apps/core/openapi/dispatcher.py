"""invoke 分发器：权限位 → schema 校验 → 身份注入 → 本地调用 → envelope 包装。

身份注入不变式（design.md 3.3.1，安全红线 2）：
- 身份（user / 授权组织集合）只来自认证结果；
- 选择（组织锚点等业务参数）可来自客户端，但被校验或被函数内权限逻辑自然约束；
- 客户端请求中的身份字段在 schema 层已无法混入（serializer 拒绝未知字段，
  registry 拒绝声明身份字段）。

强制超时：settings.OPENAPI_INVOKE_TIMEOUT > 0 时经线程池施加硬超时
（生产配置）；为 0 时同步执行（开发 / 测试，pytest 事务型用例依赖同连接）。
"""

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError

from django.conf import settings
from django.http import QueryDict
from rest_framework import serializers

from apps.core.logger import openapi_logger as logger
from apps.core.openapi.envelope import ErrorCode, fail, ok
from apps.core.openapi.identity import CREDENTIAL_API_TOKEN, CREDENTIAL_JWT, CREDENTIAL_SYSTEM_TOKEN, CallerIdentity
from apps.core.openapi.registry import INJECT_TEAM_LIST, INJECT_TEAM_LIST_WITH_USER, INJECT_USER_INFO, Endpoint
from apps.core.openapi.token_scope import allows_internal

_executor = None

# 部分 nats_api 仍以自由文本 message 表达组织越权，网关据此
# 映射到冻结清单定义的 TEAM_OUT_OF_SCOPE(403)。暴露函数改用结构化错误码后，
# 本表可随之退役（见 m1-notes 软错误映射）。
_TEAM_SCOPE_MARKERS = ("无权访问该组织", "无权限访问该组织", "组织数据", "out of scope")


def _get_executor():
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(
            max_workers=int(getattr(settings, "OPENAPI_INVOKE_POOL_SIZE", 8)),
            thread_name_prefix="openapi-invoke",
        )
    return _executor


def _check_permission(identity: CallerIdentity, endpoint: Endpoint) -> bool:
    """复用 HasPermission 同款权限数据模型（app → 权限名集合）自行实现等价判断。

    fail-closed：声明了 permission 而用户权限数据为空时拒绝。
    未声明 permission 时不做菜单校验（网关默认）。钥匙名单在 dispatch 入口另判。
    """
    if not endpoint.permission:
        return True
    if identity.is_superuser:
        return True
    if endpoint.permission_app and f"{endpoint.permission_app}--admin" in (identity.roles or []):
        return True
    required = {p.strip() for p in endpoint.permission.split(",") if p.strip()}
    granted = identity.permission.get(endpoint.permission_app, set())
    if not isinstance(granted, set):
        granted = set(granted or [])
    return bool(required & granted)


def _build_kwargs(identity: CallerIdentity, endpoint: Endpoint, validated: dict):
    kwargs = dict(validated)
    for schema_field, param_name in endpoint.param_map.items():
        if schema_field in kwargs:
            kwargs[param_name] = kwargs.pop(schema_field)

    if endpoint.team_free:
        return kwargs

    if endpoint.inject == INJECT_TEAM_LIST:
        kwargs["team"] = list(identity.team_ids)
        return kwargs

    if endpoint.inject == INJECT_TEAM_LIST_WITH_USER:
        kwargs["team"] = list(identity.team_ids)
        user_info = {"user": identity.user, "domain": identity.domain}
        if identity.credential_type == CREDENTIAL_SYSTEM_TOKEN:
            user_info["include_children"] = bool(identity.include_children)
        kwargs["user_info"] = user_info
        return kwargs

    if endpoint.inject == INJECT_USER_INFO:
        user_info = {"user": identity.user, "domain": identity.domain}
        anchor = kwargs.pop("team", None)
        include_children = kwargs.pop("include_children", None)
        if identity.credential_type in (CREDENTIAL_API_TOKEN, CREDENTIAL_SYSTEM_TOKEN):
            # 单组织收窄凭据：锚点强制取绑定/传入组织，客户端传值被覆盖
            anchor = identity.team_ids[0] if identity.team_ids else None
        if anchor is None:
            return kwargs, fail(ErrorCode.SCHEMA_INVALID, "team (organization anchor) is required")
        user_info["team"] = int(anchor)
        if include_children is not None:
            user_info["include_children"] = bool(include_children)
        kwargs["user_info"] = user_info
        return kwargs

    return kwargs


def _call(endpoint: Endpoint, kwargs: dict):
    timeout = float(getattr(settings, "OPENAPI_INVOKE_TIMEOUT", 0) or 0)
    if timeout <= 0:
        return endpoint.func(**kwargs)
    future = _get_executor().submit(endpoint.func, **kwargs)
    try:
        return future.result(timeout=timeout)
    except FutureTimeoutError:
        future.cancel()
        raise


OPERATION_LOG_ENTRY = "openapi"


def _expand_comma_lists(serializer_class, payload):
    """普通 GET 数组保留 CSV，显式 key[] 逐项取值，JSON 数组保持原样。"""
    if not isinstance(payload, dict):
        return payload
    query = isinstance(payload, QueryDict)
    expanded = payload.dict() if query else dict(payload)
    for name, field in serializer_class().fields.items():
        if not isinstance(field, serializers.ListField):
            continue
        alias = f"{name}[]"
        if query and alias in payload:
            del expanded[alias]
            expanded[name] = payload.getlist(alias)
            continue
        value = expanded.get(name)
        if isinstance(value, str):
            expanded[name] = [item for item in value.split(",") if item != ""]
    return expanded


def dispatch(identity: CallerIdentity, endpoint: Endpoint, payload: dict, source_ip=None):
    if identity.credential_type != CREDENTIAL_JWT and not allows_internal(identity.token_scope, endpoint.method, endpoint.path):
        return fail(ErrorCode.SCOPE_DENIED, "endpoint not in token scope")
    if not _check_permission(identity, endpoint):
        return fail(ErrorCode.PERM_MISSING, "permission denied")

    if isinstance(payload, QueryDict) and any(key.endswith("[]") and key[:-2] in payload for key in payload):
        return fail(ErrorCode.SCHEMA_INVALID, "cannot combine key and key[]")
    serializer = endpoint.serializer_class(data=_expand_comma_lists(endpoint.serializer_class, payload))
    if not serializer.is_valid():
        detail = "; ".join(f"{name}: {errors[0]}" for name, errors in list(serializer.errors.items())[:5])
        return fail(ErrorCode.SCHEMA_INVALID, detail or "invalid request")

    built = _build_kwargs(identity, endpoint, dict(serializer.validated_data))
    if isinstance(built, tuple):
        return built[1]
    if endpoint.pass_caller:
        built["caller"] = identity

    try:
        result = _call(endpoint, built)
    except FutureTimeoutError:
        logger.warning("openapi invoke timeout: %s", endpoint.path)
        return fail(ErrorCode.TIMEOUT, "invoke timeout")
    except Exception:
        logger.exception("openapi invoke error: %s", endpoint.path)
        return fail(ErrorCode.INTERNAL_ERROR, "internal error")

    # 现有 nats_api 软错误约定 {"result": False, "message": ...} 统一映射。
    # 组织越权类软错误单独识别为 TEAM_OUT_OF_SCOPE(403)：函数按注入的授权集合
    # 拒绝越界组织参数是网关的核心授权语义，冻结清单为其定义了专属错误码，
    # 不能与普通业务拒绝混为 400。
    if isinstance(result, dict) and result.get("result") is False:
        message = str(result.get("message", "rejected"))
        if result.get("code") == ErrorCode.TEAM_OUT_OF_SCOPE or any(marker in message for marker in _TEAM_SCOPE_MARKERS):
            return fail(ErrorCode.TEAM_OUT_OF_SCOPE, message)
        return fail(ErrorCode.BUSINESS_REJECTED, message)
    _write_declared_operation_log(identity, endpoint, built, result, source_ip)
    return ok(result)


def _write_declared_operation_log(identity: CallerIdentity, endpoint: Endpoint, kwargs: dict, result, source_ip):
    """业务成功后按端点声明写一条。超时、异常和 result:false 不会进入这里。"""
    spec = getattr(endpoint, "operation_log", None)
    if spec is None:
        return None
    from apps.core.operation_log import OperationOutcome
    from apps.system_mgmt.utils.operation_log_utils import persist_operation_log, record_operation_log_failure

    try:
        described = spec.describe(kwargs, result) if spec.describe else {}
        if not isinstance(described, dict):
            described = {}
        extra = described.get("detail")
        if not isinstance(extra, dict):
            extra = {}
        detail = {
            **extra,
            "entry": OPERATION_LOG_ENTRY,
            "credential_type": identity.credential_type,
            "token_id": identity.token_id,
            "caller_system": identity.caller_system,
        }
        return persist_operation_log(
            username=identity.user or "",
            source_ip=source_ip or "0.0.0.0",
            app=endpoint.permission_app,
            action_type=spec.action,
            summary=spec.summary,
            domain=identity.domain or "domain.com",
            target_type=described.get("target_type") or "",
            target_id=described.get("target_id") or "",
            target_name=described.get("target_name") or "",
            detail=detail,
            outcome=OperationOutcome.SUCCESS,
        )
    except Exception as exc:
        record_operation_log_failure(exc)
        return None
