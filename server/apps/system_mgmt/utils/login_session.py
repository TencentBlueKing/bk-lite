"""控制台空闲会话与白名单第三方凭证。

控制台凭证按 login_expired_time 计算空闲，并以 7 天为硬上限。
第三方凭证固定 24 小时，不读取空闲设置，也不共用控制台的活动时间。
"""

import os
import time
from uuid import uuid4

import jwt
from django.core.cache import cache

from apps.core.logger import safe_exception_info
from apps.core.logger import system_mgmt_logger as logger
from apps.system_mgmt.models.system_settings import SystemSettings

CONSOLE_CREDENTIAL_MAX_AGE_SECONDS = 7 * 24 * 3600
EXTERNAL_CREDENTIAL_TTL_SECONDS = 24 * 3600
HEARTBEAT_COALESCE_SECONDS = 30
ACTIVITY_CACHE_GRACE_SECONDS = 60
TOKEN_USE_CONSOLE = "console"
TOKEN_USE_EXTERNAL = "external"
_ACTIVITY_PREFIX = "jwt:last_activity:"


def idle_limit_seconds():
    setting = SystemSettings.objects.filter(key="login_expired_time").first()
    if setting:
        return int(float(setting.value) * 3600)
    return 24 * 3600


def console_claims(user_id, now=None):
    issued_at = int(time.time()) if now is None else int(now)
    claims = {
        "user_id": user_id,
        "login_time": issued_at,
        "jti": uuid4().hex,
        "token_use": TOKEN_USE_CONSOLE,
        "exp": issued_at + CONSOLE_CREDENTIAL_MAX_AGE_SECONDS,
    }
    return claims


def external_claims(user_id, now=None):
    issued_at = int(time.time()) if now is None else int(now)
    return {
        "user_id": user_id,
        "login_time": issued_at,
        "jti": uuid4().hex,
        "token_use": TOKEN_USE_EXTERNAL,
        "exp": issued_at + EXTERNAL_CREDENTIAL_TTL_SECONDS,
    }


def encode_claims(claims):
    secret_key = os.getenv("SECRET_KEY")
    algorithm = os.getenv("JWT_ALGORITHM", "HS256")
    return jwt.encode(claims, key=secret_key, algorithm=algorithm)


def decode_claims(token):
    secret_key = os.getenv("SECRET_KEY")
    algorithm = os.getenv("JWT_ALGORITHM", "HS256")
    return jwt.decode(token, key=secret_key, algorithms=[algorithm], options={"verify_exp": False})


def remember_console_login(jti, login_time):
    _write_activity(jti, int(login_time), idle_limit_seconds())


def reject_if_console_idle(claims, now=None):
    if claims.get("token_use") != TOKEN_USE_CONSOLE:
        return
    current = int(time.time()) if now is None else int(now)
    last = _activity_base(claims)
    if current - last > idle_limit_seconds():
        raise Exception("Token is invalid")


def idle_deadline(claims, now=None):
    if claims.get("token_use") == TOKEN_USE_CONSOLE:
        last = _activity_base(claims)
        return last + idle_limit_seconds()
    exp = claims.get("exp")
    if exp is None:
        return None
    return int(exp)


def refresh_console_activity(claims, now=None):
    if claims.get("token_use") != TOKEN_USE_CONSOLE:
        raise Exception("Token is invalid")
    current = int(time.time()) if now is None else int(now)
    limit = idle_limit_seconds()
    last = _activity_base(claims)
    if current - last > limit:
        raise Exception("Token is invalid")
    if current - last < HEARTBEAT_COALESCE_SECONDS:
        return last + limit
    _write_activity(claims["jti"], current, limit)
    return current + limit


def _activity_base(claims):
    login_time = int(claims["login_time"])
    stored = _read_activity(claims.get("jti"))
    if stored is None:
        return login_time
    return stored


def _read_activity(jti):
    if not jti:
        return None
    try:
        stored = cache.get(f"{_ACTIVITY_PREFIX}{jti}")
    except Exception as error:
        raise Exception("Token is invalid") from error
    if stored is None:
        return None
    return int(stored)


def _write_activity(jti, at, idle_seconds):
    if not jti:
        return
    try:
        cache.set(
            f"{_ACTIVITY_PREFIX}{jti}",
            int(at),
            timeout=int(idle_seconds) + ACTIVITY_CACHE_GRACE_SECONDS,
        )
    except Exception as error:
        logger.warning(
            "event=console_activity_cache_write_failed failed_stage=cache_set jti=%s error_type=%s",
            jti,
            type(error).__name__,
            exc_info=safe_exception_info(error),
        )
        return
