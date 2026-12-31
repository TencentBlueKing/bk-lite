"""用 SECRET_KEY 派生 OpsPilot 内置系统令牌，并幂等写入哈希和指定接口范围。"""

import hashlib
import hmac

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import IntegrityError, transaction

from apps.core.logger import opspilot_logger as logger
from apps.core.openapi.opspilot_builtin_scope import (
    APM_TRACE_ENDPOINTS,
    OPSPILOT_BUILTIN_SYSTEM_ID,
    OPSPILOT_BUILTIN_TOKEN_NAME,
    opspilot_builtin_scope,
)
from apps.core.openapi.token_scope import SCOPE_ALL
from apps.system_mgmt.models import SystemAPIToken

_LABEL = OPSPILOT_BUILTIN_TOKEN_NAME
_CREATED_LOG = "event=opspilot_builtin_token_created system_id=%s token_id=%s"
_UPDATED_LOG = "event=opspilot_builtin_token_updated system_id=%s token_id=%s"
_REJECTED_LOG = "event=opspilot_builtin_token_rejected failed_stage=%s error_type=%s"


class BuiltinOpenApiTokenError(Exception):
    """预期失败。消息不含密钥材料。"""


def derive_builtin_secret(secret_key: str | None = None) -> str:
    try:
        key = settings.SECRET_KEY if secret_key is None else secret_key
    except ImproperlyConfigured:
        key = ""
    if not isinstance(key, str) or not key:
        logger.warning(_REJECTED_LOG, "derive_secret", "BuiltinOpenApiTokenError")
        raise BuiltinOpenApiTokenError("SECRET_KEY 为空，无法派生内置令牌")
    digest = hmac.new(key.encode("utf-8"), _LABEL.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{SystemAPIToken.PREFIX}{digest}"


def sync_builtin_openapi_token(*, upgrade_trace_scope: bool = False) -> str:
    """常规初始化保留已有名单。仅在明确升级时给上一版完整默认名单补入链路查询。"""
    secret = derive_builtin_secret()
    secret_hash = SystemAPIToken.hash_secret(secret)
    scope = opspilot_builtin_scope()
    with transaction.atomic():
        row = SystemAPIToken.objects.select_for_update().filter(system_id=OPSPILOT_BUILTIN_SYSTEM_ID, name=OPSPILOT_BUILTIN_TOKEN_NAME).first()
        if row is None:
            try:
                with transaction.atomic():
                    row = SystemAPIToken.objects.create(
                        system_id=OPSPILOT_BUILTIN_SYSTEM_ID,
                        name=OPSPILOT_BUILTIN_TOKEN_NAME,
                        secret_hash=secret_hash,
                        scope=scope,
                        enabled=True,
                        expires_at=None,
                        created_by="system",
                        created_by_domain="domain.com",
                    )
            except IntegrityError:
                row = (
                    SystemAPIToken.objects.select_for_update().filter(system_id=OPSPILOT_BUILTIN_SYSTEM_ID, name=OPSPILOT_BUILTIN_TOKEN_NAME).first()
                )
                if row is None:
                    logger.warning(_REJECTED_LOG, "create", "IntegrityError")
                    raise BuiltinOpenApiTokenError("内置令牌创建冲突") from None
            else:
                logger.info(_CREATED_LOG, row.system_id, row.pk)
                return "created"

        row.secret_hash = secret_hash
        if row.scope == SCOPE_ALL or (upgrade_trace_scope and row.scope == _previous_default(scope)):
            row.scope = scope
        row.save(update_fields=["secret_hash", "scope", "updated_at"])
        logger.info(_UPDATED_LOG, row.system_id, row.pk)
        return "updated"


def _previous_default(scope: dict) -> dict:
    return {**scope, "endpoints": [key for key in scope["endpoints"] if key not in APM_TRACE_ENDPOINTS]}
