"""编排探针契约：/healthz 与 /readyz。

覆盖四件事：
1. 未认证即可访问（探针由 LB / kubelet 调用，不可能携带 Token）；
2. liveness 不依赖数据库，DB 故障时不放大故障；
3. readiness 在数据库不可用时返回 503；
4. 缓存只在配置了共享后端时才参与判断——本地缓存/占位缓存不判未就绪，
   但共享后端读不回时判未就绪。

测试工程默认把缓存替换成 DummyCache（见 server/conftest.py），所以这里不依赖
真实 Redis，靠的是后端类型判断与探针聚合逻辑本身的契约。
"""

import json

import pytest
from django.db import connection
from django.test import Client, RequestFactory

from apps.base import health


@pytest.mark.unit
def test_healthz_is_reachable_without_authentication():
    response = Client().get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.unit
def test_healthz_does_not_touch_database(monkeypatch):
    def _boom():
        raise AssertionError("healthz 不应访问数据库")

    monkeypatch.setattr(connection, "ensure_connection", _boom)

    assert Client().get("/healthz").status_code == 200


@pytest.mark.unit
def test_probes_are_login_exempt():
    assert health.healthz.login_exempt is True
    assert health.readyz.login_exempt is True


@pytest.mark.unit
def test_check_cache_is_skipped_for_local_backends(monkeypatch):
    monkeypatch.setattr(health, "_cache_backend", lambda: "django.core.cache.backends.locmem.LocMemCache")

    assert health._check_cache() is None


@pytest.mark.unit
def test_check_cache_verifies_shared_backends(monkeypatch):
    monkeypatch.setattr(health, "_cache_backend", lambda: "django.core.cache.backends.redis.RedisCache")

    # 测试工程用的是 DummyCache：写进去读不回，必须判定为不可用。
    with pytest.raises(RuntimeError):
        health._check_cache()


@pytest.mark.django_db
@pytest.mark.integration
def test_readyz_reports_ok_when_database_is_healthy():
    response = Client().get("/readyz")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["checks"]["database"] == "ok"


@pytest.mark.django_db
@pytest.mark.integration
def test_readyz_returns_503_when_database_is_unavailable(monkeypatch):
    def _boom():
        raise OSError("connection refused")

    monkeypatch.setattr(connection, "ensure_connection", _boom)

    response = Client().get("/readyz")

    assert response.status_code == 503
    payload = response.json()
    assert payload["status"] == "unready"
    assert payload["checks"]["database"] == "OSError"


@pytest.mark.django_db
@pytest.mark.integration
def test_readyz_returns_503_when_shared_cache_is_unavailable(monkeypatch):
    monkeypatch.setattr(health, "_cache_backend", lambda: "django.core.cache.backends.redis.RedisCache")

    response = Client().get("/readyz")

    assert response.status_code == 503
    assert response.json()["checks"]["cache"] == "RuntimeError"


@pytest.mark.unit
def test_probe_payload_omits_cache_when_not_applicable(monkeypatch):
    monkeypatch.setattr(health, "_cache_backend", lambda: "django.core.cache.backends.dummy.DummyCache")
    monkeypatch.setattr(health, "_check_database", lambda: "ok")

    # 直接用 RequestFactory 绕开 DB 夹具，只验证聚合结果里不出现 cache 项。
    response = health.readyz(RequestFactory().get("/readyz"))

    assert response.status_code == 200
    assert json.loads(response.content) == {"status": "ok", "checks": {"database": "ok"}}
