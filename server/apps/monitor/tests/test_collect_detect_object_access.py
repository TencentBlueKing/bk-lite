from types import SimpleNamespace

import pytest

from apps.core.exceptions.base_app_exception import UnauthorizedException
from apps.monitor.views import collect_detect


def test_object_team_grant_allows_collect_detect(monkeypatch):
    monkeypatch.setattr(
        collect_detect,
        "get_permission_rules",
        lambda *args, **kwargs: {"team": [{"id": 3, "permission": ["View"]}], "instance": []},
    )
    collect_detect._ensure_monitor_object_access(
        SimpleNamespace(user=SimpleNamespace()),
        10,
        {"is_superuser": False, "current_team": 3, "include_children": False},
    )


def test_missing_team_grant_denies_collect_detect(monkeypatch):
    monkeypatch.setattr(
        collect_detect,
        "get_permission_rules",
        lambda *args, **kwargs: {"team": [], "instance": []},
    )
    with pytest.raises(UnauthorizedException):
        collect_detect._ensure_monitor_object_access(
            SimpleNamespace(user=SimpleNamespace()),
            10,
            {"is_superuser": False, "current_team": 3, "include_children": False},
        )
