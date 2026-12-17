"""OpenAPI 网关视图：统一 invoke 端点与 /openapi/v1/_me 内省端点。

@api_exempt 在此仅豁免平台登录态中间件保护——本模块每个视图第一步都执行
自带的双凭据强制认证（fail-closed），不是公开裸端点；身份永远从凭据推导，
不信任任何入站头，也不假设流量必经 Traefik（安全红线 2 纵深防御）。
"""

import hashlib
import hmac
import io
import json
import os
import re
import time

from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from ipware import get_client_ip

from apps.core.logger import openapi_logger as logger
from apps.core.logger import safe_exception_info, safe_log_value
from apps.core.openapi.call_audit import ENTRY_FORWARD_AUTH, ENTRY_INVOKE, persist_call_log
from apps.core.openapi.catalog import build_docs_catalog
from apps.core.openapi.dispatcher import dispatch
from apps.core.openapi.envelope import ErrorCode, fail, ok
from apps.core.openapi.identity import (
    CREDENTIAL_API_TOKEN,
    CREDENTIAL_JWT,
    CREDENTIAL_SYSTEM_TOKEN,
    AuthenticationFailed,
    CallerIdentity,
    authenticate_request,
)
from apps.core.openapi.registry import default_registry
from apps.core.openapi.token_scope import allows_external
from apps.core.utils.exempt import api_exempt


def _auth_error_response(exc: AuthenticationFailed):
    code = getattr(exc, "code", None) or ErrorCode.AUTH_INVALID
    return fail(code, str(exc) or "authentication failed")


def _try_authenticate(request):
    try:
        return authenticate_request(request), None
    except AuthenticationFailed as exc:
        return getattr(exc, "identity", None), _auth_error_response(exc)


# 只放宽邮件发送这一条，让最长 2.5 MiB 的 base64 附件能进入解析。5 MiB 是读入保护，不是对外的整段请求配额。
_NOTIFICATION_SEND = ("system-mgmt", "notification-channels/send")
_NOTIFICATION_SEND_MAX_BODY = 5 * 1024 * 1024


def _cache_notification_send_body(request, service, sub_path):
    """读入并缓存发送请求正文，使随后的 request.body 不再做全局 2.5 MiB 检查。"""
    if request.method == "GET" or (service, sub_path.strip("/")) != _NOTIFICATION_SEND:
        return None
    try:
        declared = int(request.META.get("CONTENT_LENGTH") or 0)
    except (TypeError, ValueError):
        declared = 0
    if declared > _NOTIFICATION_SEND_MAX_BODY:
        return fail(ErrorCode.SCHEMA_INVALID, "request body is too large")
    try:
        body = request.read()
    finally:
        request._stream.close()
    request._body = body
    request._stream = io.BytesIO(body)
    if len(body) > _NOTIFICATION_SEND_MAX_BODY:
        return fail(ErrorCode.SCHEMA_INVALID, "request body is too large")
    return None


def _extract_payload(request):
    if request.method == "GET":
        return {key: request.GET.get(key) for key in request.GET.keys()}, None
    body = request.body or b""
    if not body:
        return {}, None
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return None, fail(ErrorCode.SCHEMA_INVALID, "request body must be JSON")
    if not isinstance(payload, dict):
        return None, fail(ErrorCode.SCHEMA_INVALID, "request body must be a JSON object")
    return payload, None


def _audit_label(value, limit=128):
    if value is None:
        return "-"
    text = str(value).replace("\r", " ").replace("\n", " ").strip()
    if not text:
        return "-"
    return text[:limit]


def _audit(request, identity, response, started_at, *, persist=False, entry=""):
    try:
        team_ids = getattr(identity, "team_ids", None)
        request_digest = hashlib.sha256(request.body or b"").hexdigest()
        token_id = getattr(identity, "token_id", None)
        logger.info(
            "openapi_access user=%s domain=%s credential=%s token_id=%s token_name=%s "
            "team=%s caller=%s method=%s path=%s status=%s duration_ms=%d size=%d "
            "request_sha256=%s",
            getattr(identity, "user", None) or "-",
            getattr(identity, "domain", None) or "-",
            getattr(identity, "credential_type", None) or "-",
            token_id if token_id is not None else "-",
            _audit_label(getattr(identity, "token_name", None)),
            ",".join(str(t) for t in team_ids) if team_ids else "-",
            getattr(identity, "caller_system", None) or "-",
            request.method,
            request.path,
            getattr(response, "status_code", "-"),
            int((time.monotonic() - started_at) * 1000),
            len(getattr(response, "content", b"") or b""),
            request_digest,
        )
    except Exception as exc:  # 审计日志绝不影响主流程
        token_id = getattr(identity, "token_id", None)
        logger.error(
            "event=openapi_access_log_failed failed_stage=access_log error_type=%s token_id=%s path=%s",
            type(exc).__name__,
            token_id if token_id is not None else "-",
            safe_log_value(getattr(request, "path", ""), max_length=128),
            exc_info=safe_exception_info(exc),
        )
    if persist:
        persist_call_log(request, identity, response, entry=entry)


def _invoke(request, service, sub_path, identity):
    endpoint = default_registry.find(service, sub_path.strip("/"), request.method)
    if endpoint is None:
        # 对不存在的 path 与无权知晓的 path 返回一致，不泄漏资源存在性
        return fail(ErrorCode.NOT_FOUND, "no such endpoint")

    too_large = _cache_notification_send_body(request, service, sub_path)
    if too_large is not None:
        return too_large

    payload, error = _extract_payload(request)
    if error is not None:
        return error
    source_ip, _routable = get_client_ip(request)
    return dispatch(identity, endpoint, payload, source_ip=source_ip or "0.0.0.0")


@api_exempt
def invoke_view(request, service, sub_path):
    started_at = time.monotonic()
    identity = None
    response = None
    try:
        identity, response = _try_authenticate(request)
        if response is None:
            response = _invoke(request, service, sub_path, identity)
        return response
    finally:
        _audit(
            request,
            identity,
            response,
            started_at,
            persist=True,
            entry=ENTRY_INVOKE,
        )


@api_exempt
@require_http_methods(["GET"])
def me_view(request):
    started_at = time.monotonic()
    identity = None
    response = None
    try:
        identity, response = _try_authenticate(request)
        if response is None:
            include_anchor_scopes = request.GET.get("include_anchor_scopes", "").lower() in ("1", "true")
            response = ok(_build_me_payload(identity, include_anchor_scopes=include_anchor_scopes))
        return response
    finally:
        _audit(request, identity, response, started_at)


_FORWARDED_URI_RE = re.compile(r"^/openapi/(?P<version>[a-z0-9]+)/(?P<service>[a-z][a-z0-9-]*)(?:/|$)")
CREDENTIAL_CALLBACK = "callback"


def _uri_matches_callback_paths(forwarded_uri: str, service: str, callback_paths) -> bool:
    path = (forwarded_uri or "").split("?", 1)[0]
    prefix = f"/openapi/v1/{service}"
    if not path.startswith(prefix):
        return False
    remainder = path[len(prefix) :] or "/"
    if not remainder.startswith("/"):
        remainder = "/" + remainder
    for item in callback_paths or []:
        expected = item if str(item).startswith("/") else f"/{item}"
        expected = expected.rstrip("/") or "/"
        if remainder == expected or remainder == expected + "/" or remainder.startswith(expected + "/"):
            return True
    return False


def _try_callback_auth(request, matched, entry):
    """平台 worker 回调：路径命中 callback_paths 即放行，不查 API Key、不另要共享密钥。"""
    if not matched or entry is None:
        return None, False
    if not _uri_matches_callback_paths(request.META.get("HTTP_X_FORWARDED_URI", ""), matched.group("service"), entry.get("callback_paths")):
        return None, False
    acting = request.META.get("HTTP_X_BKLITE_ACTING_USER", "system@bklite")
    user, _, domain = acting.partition("@")
    team_raw = request.META.get("HTTP_X_BKLITE_ACTING_TEAM", "")
    team_ids = []
    if team_raw.isdigit():
        team_ids = [int(team_raw)]
    identity = CallerIdentity(
        user=user or "system",
        domain=domain or "bklite",
        credential_type=CREDENTIAL_CALLBACK,
        team_ids=team_ids,
        token_name="openapi-callback",
    )
    return identity, True


@api_exempt
@require_http_methods(["GET"])
def docs_view(request):
    """聚合接口目录：内部端点（含 schema 内省）+ 外部服务 doc_url 链接。"""
    started_at = time.monotonic()
    identity = None
    response = None
    try:
        identity, response = _try_authenticate(request)
        if response is not None:
            return response

        response = ok(build_docs_catalog())
        return response
    finally:
        _audit(request, identity, response, started_at)


@api_exempt
@require_http_methods(["GET"])
def provider_view(request):
    """Traefik providers.http 拉取端点，返回原生动态配置（非 envelope）。

    渲染结果内含解引用后的密钥值，必须以共享令牌保护；
    OPENAPI_PROVIDER_TOKEN 未配置时拒绝服务（fail-closed）。
    """
    expected = os.getenv("OPENAPI_PROVIDER_TOKEN", "")
    if not expected:
        logger.warning("OPENAPI_PROVIDER_TOKEN 未配置，provider 端点拒绝服务")
        return JsonResponse({"detail": "provider token unconfigured"}, status=503)
    presented = request.META.get("HTTP_X_PROVIDER_TOKEN", "")
    if not hmac.compare_digest(presented, expected):
        return fail(ErrorCode.AUTH_INVALID, "invalid provider token")

    from apps.core.openapi.renderer import refresh_snapshot

    config = refresh_snapshot(internal_services=default_registry.services())
    return JsonResponse(config)


@api_exempt
def forward_auth_view(request):
    """Traefik ForwardAuth 回调：认证 + 外部服务级授权（required_roles）。

    与 invoke 路径复用同一认证函数与错误序列化器（错误体逐字段同构）。
    """
    started_at = time.monotonic()
    identity = None
    response = None
    try:
        forwarded_uri = request.META.get("HTTP_X_FORWARDED_URI", "")
        matched = _FORWARDED_URI_RE.match(forwarded_uri)
        from apps.core.openapi.renderer import get_external_entry

        entry = get_external_entry(matched.group("service")) if matched else None
        identity, callback_ok = _try_callback_auth(request, matched, entry)
        if not callback_ok:
            identity, response = _try_authenticate(request)
            if response is not None:
                return response
        if entry is None:
            # 快照中查无该外部服务：fail-closed，且与 invoke 的 404 语义一致
            response = fail(ErrorCode.NOT_FOUND, "no such endpoint")
            return response

        if not callback_ok:
            if identity.credential_type == CREDENTIAL_SYSTEM_TOKEN:
                response = fail(ErrorCode.ROLE_REQUIRED, "service role required")
                return response

            if identity.credential_type != CREDENTIAL_JWT and not allows_external(identity.token_scope, matched.group("service")):
                response = fail(ErrorCode.SCOPE_DENIED, "endpoint not in token scope")
                return response

            required = set(entry["required_roles"])
            # 空列表语义（冻结）：放行任意已认证身份（api_token / JWT）
            if required and not identity.is_superuser and not (required & set(identity.roles)):
                response = fail(ErrorCode.ROLE_REQUIRED, "service role required")
                return response

        response = JsonResponse({"result": True})
        response["X-BK-User"] = f"{identity.user}@{identity.domain}"
        response["X-BK-Team"] = ",".join(str(t) for t in identity.team_ids)
        # X-On-Behalf-Of：仅服务账号（API 令牌）场景回显原值，其余场景覆盖清除
        if identity.credential_type == CREDENTIAL_API_TOKEN:
            response["X-On-Behalf-Of"] = request.META.get("HTTP_X_ON_BEHALF_OF", "")
        else:
            response["X-On-Behalf-Of"] = ""
        return response
    finally:
        _audit(
            request,
            identity,
            response,
            started_at,
            persist=True,
            entry=ENTRY_FORWARD_AUTH,
        )


def _build_anchor_scopes(identity):
    from apps.system_mgmt.utils.group_utils import GroupUtils

    anchor_scopes = []
    for team_id in identity.team_ids:
        try:
            # 必须与锚点式端点（cmdb）实际的授权展开同源：用带 group_list 过滤的
            # get_user_authorized_child_groups，而非无过滤的全子树展开——否则
            # _me 会向第三方超报可见组织范围，调用后却得空结果
            cascaded = sorted(
                GroupUtils.get_user_authorized_child_groups(
                    user_group_list=identity.team_ids,
                    target_group_id=team_id,
                    include_children=True,
                )
            )
        except Exception:
            logger.exception("anchor scope resolution failed for group %s", team_id)
            cascaded = [team_id]
        anchor_scopes.append({"anchor": team_id, "cascaded_group_ids": cascaded})
    return anchor_scopes


def _build_me_payload(identity, include_anchor_scopes=False):
    from apps.core.openapi.renderer import get_external_services
    from apps.system_mgmt.models import Group

    if identity.groups is not None:
        groups = identity.groups
    else:
        name_map = dict(Group.objects.filter(id__in=identity.team_ids).values_list("id", "name"))
        groups = [{"id": team_id, "name": name_map.get(team_id, "")} for team_id in identity.team_ids]

    services = [{"name": name, "kind": "internal"} for name in default_registry.services()] + [
        {"name": name, "kind": "external"} for name in get_external_services()
    ]

    payload = {
        "user": identity.user,
        "domain": identity.domain,
        "credential_type": identity.credential_type,
        "groups": groups,
        "roles": identity.roles,
        "services": services,
        "caller_system": identity.caller_system,
    }
    # 超管 JWT 的 team_ids 为全部组织，逐个展开子树代价随组织数平方增长，故仅按需计算
    if include_anchor_scopes:
        payload["anchor_scopes"] = _build_anchor_scopes(identity)
    return payload
