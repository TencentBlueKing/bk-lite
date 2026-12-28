from types import SimpleNamespace

import pytest

from apps.core.utils.current_team_scope import CurrentTeamDataScope
from apps.monitor.utils import actor_context


def test_actor_context_keeps_scope_and_original_request(monkeypatch):
    scope = CurrentTeamDataScope(3, frozenset({3, 4}), True, "actor", "domain", False)
    request = SimpleNamespace(user=SimpleNamespace(group_list=[{"id": "3"}, "4", "invalid"]))
    monkeypatch.setattr(actor_context, "resolve_current_team_data_scope", lambda actual: scope)
    monkeypatch.setattr(actor_context, "client_id_from_request", lambda actual: "monitor")

    assert actor_context.build_actor_context(request) == {
        "username": "actor",
        "domain": "domain",
        "current_team": 3,
        "app": "monitor",
        "include_children": True,
        "is_superuser": False,
        "group_list": [3, 4],
        "data_scope": scope,
        "request": request,
    }


def test_actor_context_preserves_scope_rejection(monkeypatch):
    rejection = RuntimeError("scope rejected")

    def reject(request):
        raise rejection

    monkeypatch.setattr(actor_context, "resolve_current_team_data_scope", reject)

    with pytest.raises(RuntimeError) as caught:
        actor_context.build_actor_context(SimpleNamespace())

    assert caught.value is rejection


def test_package_context_remains_optional_without_monitor(monkeypatch):
    from apps.node_mgmt.views import package

    monkeypatch.setattr(package.apps, "is_installed", lambda app: False)

    assert package._build_actor_context_optional(SimpleNamespace()) is None


def test_optional_callers_keep_their_error_contract(monkeypatch):
    from apps.cmdb.services import scan_push_monitor
    from apps.node_mgmt.views import package

    def reject(request):
        raise RuntimeError("scope rejected")

    monkeypatch.setattr(actor_context, "build_actor_context", reject)
    monkeypatch.setattr(package.apps, "is_installed", lambda app: True)

    request = SimpleNamespace()
    assert package._build_actor_context_optional(request) is None
    assert scan_push_monitor._actor_context_from_request(request) is None
    assert scan_push_monitor._actor_context_from_request(None) is None
