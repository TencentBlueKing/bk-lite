"""控制台登录凭证按空闲超时失效，第三方凭证固定 24 小时。"""

import logging
import time
from datetime import timedelta

import jwt
import pytest
from django.contrib.auth.hashers import make_password
from django.core.cache import close_caches
from django.test.utils import override_settings
from django.utils import timezone

from apps.core.logger import SafeLogException
from apps.system_mgmt.models import User
from apps.system_mgmt.models.system_settings import SystemSettings
from apps.system_mgmt.nats.common import _build_jwt_payload, _verify_token
from apps.system_mgmt.utils.login_session import (
    CONSOLE_CREDENTIAL_MAX_AGE_SECONDS,
    EXTERNAL_CREDENTIAL_TTL_SECONDS,
    external_claims,
    idle_deadline,
    refresh_console_activity,
    remember_console_login,
)

pytestmark = pytest.mark.django_db

_LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "login-idle-session",
    }
}


@pytest.fixture(autouse=True)
def isolated_cache():
    with override_settings(CACHES=_LOCMEM):
        close_caches()
        yield
        close_caches()


def _user(username="idle-user"):
    user = User.objects.create(
        username=username,
        display_name="Idle",
        email=f"{username}@example.com",
        password=make_password("OldP@ssw0rd!"),
        domain="domain.com",
        disabled=False,
        group_list=[],
        role_list=[],
    )
    User.objects.filter(pk=user.pk).update(password_last_modified=timezone.now() - timedelta(days=30))
    user.refresh_from_db()
    return user


def _encode(claims):
    return jwt.encode(claims, "test-secret", algorithm="HS256")


def _idle(hours):
    SystemSettings.objects.update_or_create(
        key="login_expired_time",
        defaults={"value": str(hours)},
    )


def test_new_console_token_expires_in_seven_days(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    _idle(2)
    user = _user()
    before = int(time.time())
    token = _encode(_build_jwt_payload(user.id))
    claims = jwt.decode(token, "test-secret", algorithms=["HS256"])

    assert claims["exp"] - claims["login_time"] == CONSOLE_CREDENTIAL_MAX_AGE_SECONDS
    assert claims["exp"] >= before + CONSOLE_CREDENTIAL_MAX_AGE_SECONDS


def test_console_request_inside_idle_window_does_not_extend_it(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    _idle(2)
    user = _user("inside-window")
    claims = _build_jwt_payload(user.id)
    token = _encode(claims)
    base = claims["login_time"]
    monkeypatch.setattr("apps.system_mgmt.nats.common.time.time", lambda: base + 3600)

    assert _verify_token(token).id == user.id

    monkeypatch.setattr("apps.system_mgmt.nats.common.time.time", lambda: base + 2 * 3600 + 5)
    with pytest.raises(Exception, match="Token is invalid"):
        _verify_token(token)


def test_idle_uses_the_current_policy_hours(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    _idle(24)
    user = _user("policy-change")
    claims = _build_jwt_payload(user.id)
    token = _encode(claims)
    base = claims["login_time"]
    monkeypatch.setattr("apps.system_mgmt.nats.common.time.time", lambda: base + 3 * 3600)

    assert _verify_token(token).id == user.id
    _idle(2)
    with pytest.raises(Exception, match="Token is invalid"):
        _verify_token(token)


def test_external_token_ignores_idle_and_lasts_24_hours(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    _idle(2)
    user = _user("external-user")
    claims = external_claims(user.id, now=int(time.time()) - 3 * 3600)
    token = _encode(claims)

    assert claims["exp"] - claims["login_time"] == EXTERNAL_CREDENTIAL_TTL_SECONDS
    assert _verify_token(token).id == user.id


def test_heartbeat_extends_until_idle_and_coalesces(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    _idle(2)
    user = _user("heartbeat-user")
    claims = _build_jwt_payload(user.id)
    first_deadline = idle_deadline(claims)
    extended = refresh_console_activity(claims, now=claims["login_time"] + 60)
    assert extended == claims["login_time"] + 60 + 2 * 3600
    assert extended > first_deadline

    coalesced = refresh_console_activity(claims, now=claims["login_time"] + 70)
    assert coalesced == extended

    with pytest.raises(Exception, match="Token is invalid"):
        refresh_console_activity(claims, now=extended + 1)
    assert idle_deadline(claims) == extended


def test_external_heartbeat_does_not_move_its_expiry(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    user = _user("external-heartbeat")
    claims = external_claims(user.id)
    with pytest.raises(Exception, match="Token is invalid"):
        refresh_console_activity(claims, now=claims["login_time"] + 120)
    assert idle_deadline(claims) == claims["exp"]


def test_activity_cache_write_failure_keeps_login_and_omits_the_error_body(monkeypatch, caplog):
    secret = "redis://sentinel-secret"
    original = RuntimeError(secret)

    def explode(*args, **kwargs):
        raise original

    monkeypatch.setattr("apps.system_mgmt.utils.login_session.cache.set", explode)
    caplog.set_level(logging.WARNING, logger="system-manager")

    remember_console_login("jti-write-failed", 100)

    records = [record for record in caplog.records if record.name == "system-manager" and record.levelno == logging.WARNING]
    assert len(records) == 1
    record = records[0]
    assert record.msg == ("event=console_activity_cache_write_failed failed_stage=cache_set jti=%s error_type=%s")
    assert record.args == ("jti-write-failed", "RuntimeError")
    assert record.getMessage() == ("event=console_activity_cache_write_failed failed_stage=cache_set " "jti=jti-write-failed error_type=RuntimeError")
    assert record.exc_info is not None
    assert record.exc_info[0] is SafeLogException
    assert record.exc_info[2] is original.__traceback__
    formatted = logging.Formatter().format(record)
    assert secret not in record.getMessage()
    assert secret not in formatted
    assert secret not in caplog.text


def test_password_change_still_rejects_console_token_after_heartbeat(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    _idle(2)
    user = _user("heartbeat-password")
    claims = _build_jwt_payload(user.id)
    refresh_console_activity(claims, now=claims["login_time"] + 60)
    user.password_last_modified = timezone.now() + timedelta(seconds=5)
    user.save()
    with pytest.raises(Exception, match="revoked due to password change"):
        _verify_token(_encode(claims))
