"""仅通过授权目录获取接口元数据，运行中不从全局注册表补齐缺失项。"""

from asgiref.sync import sync_to_async
from django.db import DatabaseError

from apps.core.openapi.opspilot_builtin_scope import (
    CATALOG_ENDPOINT,
    OPSPILOT_BUILTIN_ENDPOINTS,
    OPSPILOT_BUILTIN_SYSTEM_ID,
    OPSPILOT_BUILTIN_TOKEN_NAME,
)
from apps.core.openapi.token_scope import MODE_ALL, endpoint_key, is_canonical_scope
from apps.opspilot.metis.llm.tools.openapi_http import invoke_openapi_http
from apps.system_mgmt.models import SystemAPIToken


@sync_to_async
def authorized_endpoints(config) -> list[dict]:
    method, path = CATALOG_ENDPOINT.split()
    try:
        reply = invoke_openapi_http(method, path, {}, None, config)
        response = reply.get("data")
        if not reply.get("success") or not isinstance(response, dict) or response.get("status") != 200:
            return []
        body = response.get("body")
        if not isinstance(body, dict) or body.get("result") is not True or not isinstance(body.get("data"), dict):
            return []
        rows = body["data"].get("endpoints")
        if not isinstance(rows, list) or not rows:
            return []
        # 目录已按调用人菜单过滤。内置令牌的实际范围还可能被管理员收窄。
        token = SystemAPIToken.objects.filter(system_id=OPSPILOT_BUILTIN_SYSTEM_ID, name=OPSPILOT_BUILTIN_TOKEN_NAME).first()
    except DatabaseError:
        # 目录不可用时仍允许常规工具检索，不能回退到未过滤的目录。
        return []
    if not token or not token.is_live() or not is_canonical_scope(token.scope):
        return []
    allowed = set(OPSPILOT_BUILTIN_ENDPOINTS)
    if token.scope["mode"] != MODE_ALL:
        allowed.intersection_update(token.scope["endpoints"])
    if CATALOG_ENDPOINT not in allowed:
        return []
    return [
        row
        for row in rows
        if isinstance(row, dict)
        and isinstance(row.get("summary"), str)
        and isinstance(row.get("request_schema"), dict)
        and endpoint_key(row.get("method"), row.get("path")) in allowed
    ]
