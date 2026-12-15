"""RUM 页面写入口：恰好一条操作日志，个人视图和查询不写。"""

from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.rum.views.applications import RumApplicationViewSet, RumSnippetsView
from apps.rum.views.compliance import RumComplianceViewSet
from apps.rum.views.cwv import RumSavedViewViewSet
from apps.rum.views.funnels import RumFunnelViewSet
from apps.rum.views.monitors import RumMonitorViewSet
from apps.rum.views.releases import RumReleaseViewSet, RumSourcemapCredentialRotateView, RumSourcemapView
from apps.system_mgmt.models.operation_log import OperationLog

pytestmark = pytest.mark.django_db
factory = APIRequestFactory()

KEY_SENTINEL = "rum-reissue-key-sentinel-9f3a"
TOKEN_SENTINEL = "rum-sourcemap-token-sentinel-9f3a"
MAP_SENTINEL = b"rum-sourcemap-bytes-sentinel-9f3a"
QUERY_SENTINEL = "rum-monitor-query-sentinel-9f3a"
STEP_SENTINEL = "rum-funnel-step-sentinel-9f3a"
USER_SENTINEL = "rum-end-user-sentinel-9f3a"


def _request(method, path, data=None, **extra):
    caller = getattr(factory, method)
    if method == "get":
        request = caller(path, data or {})
    else:
        request = caller(path, {} if data is None else data, format=extra.get("format", "json"))
    user = SimpleNamespace(username="ops", domain="domain.com", is_superuser=True, is_authenticated=True, id=1, pk=1)
    force_authenticate(request, user=user)
    request.user = user
    return request


def _ok(response):
    assert 200 <= response.status_code < 300, getattr(response, "data", response.status_code)
    return response


def _assert_absent(sentinel):
    row = OperationLog.objects.get()
    rendered = f"{row.summary} {row.detail}"
    assert sentinel not in rendered


def _apps(**methods):
    defaults = {
        "create_application": lambda actor, body: (1, {"application": body.get("application"), "browserKeys": [KEY_SENTINEL]}),
        "update_application": lambda actor, name, body: (1, {"application": name, "browserKeys": [KEY_SENTINEL]}),
        "reissue_key": lambda actor, name: (1, {"application": name, "browserKeys": [KEY_SENTINEL]}),
        "disable_application": lambda actor, name: (1, {"application": name, "enabled": False}),
        "list_applications": lambda actor: {"applications": []},
        "snippets": lambda body: {"npm": KEY_SENTINEL},
    }
    defaults.update(methods)
    return SimpleNamespace(**defaults)


def _case_create_application(monkeypatch):
    monkeypatch.setattr("apps.rum.views.applications._service", lambda: _apps())
    response = _ok(RumApplicationViewSet.as_view({"post": "create"})(_request("post", "/rum/applications/", {"application": "checkout"})))
    assert KEY_SENTINEL in response.data["browserKeys"]
    _assert_absent(KEY_SENTINEL)


def _case_update_application(monkeypatch):
    monkeypatch.setattr("apps.rum.views.applications._service", lambda: _apps())
    response = _ok(
        RumApplicationViewSet.as_view({"put": "update"})(
            _request("put", "/rum/applications/checkout/", {"origins": ["https://shop.example"]}), pk="checkout"
        )
    )
    assert KEY_SENTINEL in response.data["browserKeys"]
    _assert_absent(KEY_SENTINEL)


def _case_disable_application(monkeypatch):
    monkeypatch.setattr("apps.rum.views.applications._service", lambda: _apps())
    _ok(RumApplicationViewSet.as_view({"post": "disable"})(_request("post", "/rum/applications/checkout/disable/"), pk="checkout"))


def _case_reissue_key(monkeypatch):
    monkeypatch.setattr("apps.rum.views.applications._service", lambda: _apps())
    response = _ok(RumApplicationViewSet.as_view({"post": "keys"})(_request("post", "/rum/applications/checkout/keys/"), pk="checkout"))
    assert response.data["browserKeys"] == [KEY_SENTINEL]
    _assert_absent(KEY_SENTINEL)


def _case_create_monitor(monkeypatch):
    monkeypatch.setattr("apps.rum.views.monitors._assignable_orgs", lambda request: {10})
    monkeypatch.setattr(
        "apps.rum.views.monitors._service",
        lambda: SimpleNamespace(
            create_monitor=lambda actor, body, assignable_orgs: {
                "id": "m1",
                "name": "错误率",
                "application": "checkout",
                "query": body.get("query"),
            }
        ),
    )
    _ok(RumMonitorViewSet.as_view({"post": "create"})(_request("post", "/rum/monitors/", {"name": "错误率", "query": QUERY_SENTINEL})))
    _assert_absent(QUERY_SENTINEL)


def _case_update_monitor(monkeypatch):
    monkeypatch.setattr("apps.rum.views.monitors._assignable_orgs", lambda request: {10})
    monkeypatch.setattr("apps.rum.views.monitors._visible_orgs", lambda request: {10})
    monkeypatch.setattr(
        "apps.rum.views.monitors._service",
        lambda: SimpleNamespace(
            update_monitor=lambda actor, policy_id, body, assignable_orgs, visible_orgs: {
                "id": policy_id,
                "name": "错误率",
                "application": "checkout",
                "query": QUERY_SENTINEL,
            }
        ),
    )
    _ok(RumMonitorViewSet.as_view({"put": "update"})(_request("put", "/rum/monitors/m1/", {"query": QUERY_SENTINEL}), pk="m1"))
    _assert_absent(QUERY_SENTINEL)


def _case_delete_monitor(monkeypatch):
    monkeypatch.setattr("apps.rum.views.monitors._visible_orgs", lambda request: {10})
    monkeypatch.setattr("apps.rum.views.monitors._service", lambda: SimpleNamespace(delete_monitor=lambda policy_id, visible_orgs: None))
    _ok(RumMonitorViewSet.as_view({"delete": "destroy"})(_request("delete", "/rum/monitors/m1/"), pk="m1"))


def _case_create_funnel(monkeypatch):
    monkeypatch.setattr(
        "apps.rum.views.funnels._service",
        lambda: SimpleNamespace(create_funnel=lambda actor, body: {"id": "f1", "name": "下单", "application": "checkout", "steps": [STEP_SENTINEL]}),
    )
    _ok(RumFunnelViewSet.as_view({"post": "create"})(_request("post", "/rum/funnels/", {"name": "下单", "steps": [STEP_SENTINEL]})))
    _assert_absent(STEP_SENTINEL)


def _case_update_funnel(monkeypatch):
    monkeypatch.setattr(
        "apps.rum.views.funnels._service",
        lambda: SimpleNamespace(
            update_funnel=lambda actor, funnel_id, body: {"id": funnel_id, "name": "下单", "application": "checkout", "steps": [STEP_SENTINEL]}
        ),
    )
    _ok(RumFunnelViewSet.as_view({"put": "update"})(_request("put", "/rum/funnels/f1/", {"steps": [STEP_SENTINEL]}), pk="f1"))
    _assert_absent(STEP_SENTINEL)


def _case_delete_funnel(monkeypatch):
    monkeypatch.setattr("apps.rum.views.funnels._service", lambda: SimpleNamespace(delete_funnel=lambda funnel_id: None))
    _ok(RumFunnelViewSet.as_view({"delete": "destroy"})(_request("delete", "/rum/funnels/f1/"), pk="f1"))


def _case_baseline(monkeypatch):
    monkeypatch.setattr(
        "apps.rum.views.releases._service",
        lambda: SimpleNamespace(
            put_baseline=lambda actor, application, body: {"application": application, "baselineRelease": body["baselineRelease"]}
        ),
    )
    _ok(
        RumReleaseViewSet.as_view({"put": "put_baseline"})(
            _request("put", "/rum/releases/baselines/checkout/", {"baselineRelease": "1.2.0"}),
            application="checkout",
        )
    )


def _case_upload(monkeypatch):
    monkeypatch.setattr(
        "apps.rum.views.releases._service",
        lambda: SimpleNamespace(upload_sourcemap=lambda actor, form, raw: {"application": form["application"], "bytes": raw.decode()}),
    )
    upload = SimpleUploadedFile("app.js.map", MAP_SENTINEL, content_type="application/json")
    request = factory.post(
        "/rum/sourcemaps/",
        {"application": "checkout", "release": "1.2.0", "asset": "app.js", "file": upload},
        format="multipart",
    )
    user = SimpleNamespace(username="ops", is_superuser=True, is_authenticated=True, id=1, pk=1)
    force_authenticate(request, user=user)
    request.user = user
    response = _ok(RumSourcemapView.as_view()(request))
    assert MAP_SENTINEL.decode() in response.data["bytes"]
    _assert_absent(MAP_SENTINEL.decode())


def _case_rotate(monkeypatch):
    monkeypatch.setattr(
        "apps.rum.views.releases._service",
        lambda: SimpleNamespace(rotate_credential=lambda actor, application: {"application": application, "token": TOKEN_SENTINEL}),
    )
    response = _ok(RumSourcemapCredentialRotateView.as_view()(_request("post", "/rum/sourcemaps/checkout/credential/"), application="checkout"))
    assert response.data["token"] == TOKEN_SENTINEL
    _assert_absent(TOKEN_SENTINEL)


def _case_erase(monkeypatch):
    monkeypatch.setattr(
        "apps.rum.views.compliance._service",
        lambda: SimpleNamespace(
            erase=lambda actor, body: (
                3,
                {"ledger": {"id": "job-1", "endUserId": body["endUserId"]}, "identities": [{"value": body["endUserId"]}]},
            )
        ),
    )
    response = _ok(
        RumComplianceViewSet.as_view({"post": "create"})(
            _request("post", "/rum/compliance/erase/", {"application": "checkout", "endUserId": USER_SENTINEL})
        )
    )
    assert response.data["ledger"]["endUserId"] == USER_SENTINEL
    _assert_absent(USER_SENTINEL)


CASES = [
    ("create_application", "create", "新增 RUM 应用", _case_create_application),
    ("update_application", "update", "编辑 RUM 应用", _case_update_application),
    ("disable_application", "execute", "停用 RUM 应用", _case_disable_application),
    ("reissue_key", "execute", "重新签发 RUM 应用密钥", _case_reissue_key),
    ("create_monitor", "create", "新增 RUM 监控项", _case_create_monitor),
    ("update_monitor", "update", "编辑 RUM 监控项", _case_update_monitor),
    ("delete_monitor", "delete", "删除 RUM 监控项", _case_delete_monitor),
    ("create_funnel", "create", "新增漏斗", _case_create_funnel),
    ("update_funnel", "update", "编辑漏斗", _case_update_funnel),
    ("delete_funnel", "delete", "删除漏斗", _case_delete_funnel),
    ("put_baseline", "update", "设置 RUM 发布基线", _case_baseline),
    ("upload_sourcemap", "create", "上传 RUM sourcemap", _case_upload),
    ("rotate_credential", "execute", "轮换 RUM sourcemap 凭据", _case_rotate),
    ("erase", "execute", "创建 RUM 合规擦除任务", _case_erase),
]


@pytest.mark.parametrize(("case_name", "action", "summary", "runner"), CASES, ids=[item[0] for item in CASES])
def test_page_entry_writes_one_operation_log(case_name, action, summary, runner, monkeypatch):
    del case_name
    runner(monkeypatch)
    rows = list(OperationLog.objects.all())
    assert len(rows) == 1, [(row.app, row.action_type, row.summary) for row in rows]
    row = rows[0]
    assert row.app == "rum"
    assert row.action_type == action
    assert row.summary == summary
    assert row.outcome == OperationLog.OUTCOME_SUCCESS


@pytest.mark.parametrize("case_name", ["list_applications", "saved_view", "snippets"])
def test_personal_and_query_entries_write_no_operation_log(case_name, monkeypatch):
    if case_name == "list_applications":
        monkeypatch.setattr("apps.rum.views.applications._service", lambda: _apps())
        _ok(RumApplicationViewSet.as_view({"get": "list"})(_request("get", "/rum/applications/")))
    elif case_name == "saved_view":
        monkeypatch.setattr(
            "apps.rum.views.cwv._service",
            lambda: SimpleNamespace(create_saved_view=lambda actor, body: {"id": "sv-1", "name": body.get("name")}),
        )
        _ok(RumSavedViewViewSet.as_view({"post": "create"})(_request("post", "/rum/saved-views/", {"name": "我的视图"})))
    else:
        monkeypatch.setattr("apps.rum.views.applications._service", lambda: _apps())
        response = _ok(RumSnippetsView.as_view()(_request("post", "/rum/snippets/", {"application": "checkout"})))
        assert KEY_SENTINEL in response.data["npm"]
    assert OperationLog.objects.count() == 0
