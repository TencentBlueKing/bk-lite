from types import SimpleNamespace

import pytest
from django.urls import resolve

from apps.core.backends import AuthBackend
from apps.core.utils.module_scope import client_id_from_request

TICKET_PATH = "/api/v1/itsm/api/tickets/batch_options/"


@pytest.mark.parametrize("resolved", [False, True])
def test_ticket_module_scope_uses_builtin_client(request_factory, resolved):
    request = request_factory.get(TICKET_PATH)
    if resolved:
        request.resolver_match = resolve(request.path)
    assert client_id_from_request(request) == "itsp"


@pytest.mark.parametrize(
    "role, permissions, expected_status",
    [
        ("itsm--admin", {}, 403),
        ("itsp--admin", {}, 403),
        ("itsp--admin", {"itsp": {"ticket-View"}}, 405),
        ("itsp--user", {"itsm": {"ticket-View"}}, 403),
        ("itsp--user", {"itsp": {"ticket-View"}}, 405),
    ],
)
def test_ticket_view_only_accepts_builtin_grants(request_factory, role, permissions, expected_status):
    request = request_factory.get(TICKET_PATH)
    request.resolver_match = resolve(request.path)
    request.user = SimpleNamespace(is_superuser=AuthBackend.get_is_superuser(request, {"roles": [role]}), permission=permissions, locale="en")

    # GET 通过鉴权后才会由只接受 POST 的视图返回 405。
    assert request.resolver_match.func(request).status_code == expected_status


@pytest.mark.django_db
@pytest.mark.parametrize("role", ["itsm--admin", "itsp--admin"])
def test_desk_admin_cannot_bypass_job_permissions_or_gain_platform_privileges(request_factory, monkeypatch, role):
    def unauthorized_catalog(*args, **kwargs):
        pytest.fail("Reading the job catalog requires separate job permissions")

    monkeypatch.setattr("apps.itsm.views.workflow_jobs._job_catalog", unauthorized_catalog)
    request = request_factory.get("/api/v1/itsm/api/workflows/job-options/")
    request.resolver_match = resolve(request.path)
    info = {"username": "desk-admin", "roles": [role], "permission": {"itsp": ["workflow-Edit"]}}
    request.user = AuthBackend().set_user_info(request, info, {})

    assert request.user.permission["itsp"] == {"workflow-Edit"}
    assert request.resolver_match.func(request).status_code == 403
    request.user.refresh_from_db()
    assert not request.user.is_superuser
    assert not request.user.is_staff


def test_desk_keeps_platform_admin_rights(request_factory):
    request = request_factory.get(TICKET_PATH)
    assert AuthBackend.get_is_superuser(request, {"is_superuser": True})
