"""应用拓扑层配置（team 作用域）服务测试。"""

import pytest

from apps.cmdb.services import app_topo_layer_config as svc
from apps.cmdb.services.app_topo_layer import normalize_app_topo_layer
from apps.core.exceptions.base_app_exception import BaseAppException


@pytest.mark.django_db
def test_ensure_defaults_idempotent():
    rows = svc.ensure_team_layers(1)
    assert [r.layer_id for r in rows] == ["service", "host", "appService", "infrastructure"]
    assert all(r.is_builtin for r in rows)
    again = svc.ensure_team_layers(1)
    assert len(again) == 4


@pytest.mark.django_db
def test_teams_isolated():
    svc.ensure_team_layers(1)
    svc.create_layer(1, {"name": "自定义层"}, "admin")
    team2 = svc.list_layers(2)
    assert [x["layer_id"] for x in team2] == ["service", "host", "appService", "infrastructure"]
    team1 = svc.list_layers(1)
    assert any(x["name"] == "自定义层" for x in team1)


@pytest.mark.django_db
def test_create_update_delete_custom():
    svc.ensure_team_layers(1)
    created = svc.create_layer(1, {"name": "中间层", "color": "#123456"}, "admin")
    assert created["is_builtin"] is False
    assert created["order"] == 4
    updated = svc.update_layer(1, created["layer_id"], {"name": "中间层2", "color": "#abcdef"}, "admin")
    assert updated["name"] == "中间层2" and updated["color"] == "#abcdef"
    svc.delete_layer(1, created["layer_id"], "admin")
    assert all(x["layer_id"] != created["layer_id"] for x in svc.list_layers(1))


@pytest.mark.django_db
def test_builtin_cannot_be_deleted():
    svc.ensure_team_layers(1)
    with pytest.raises(BaseAppException):
        svc.delete_layer(1, "service", "admin")


@pytest.mark.django_db
def test_reorder():
    svc.ensure_team_layers(1)
    ordered = ["infrastructure", "host", "service", "appService"]
    rows = svc.reorder_layers(1, ordered, "admin")
    assert [x["layer_id"] for x in rows] == ordered
    with pytest.raises(BaseAppException):
        svc.reorder_layers(1, ["unknown"], "admin")


def test_normalize_accepts_custom_layer_id():
    assert normalize_app_topo_layer("layer_abc123") == "layer_abc123"
    assert normalize_app_topo_layer("服务层") == "service"
    assert normalize_app_topo_layer("") == "none"
    with pytest.raises(BaseAppException):
        normalize_app_topo_layer("1bad")
