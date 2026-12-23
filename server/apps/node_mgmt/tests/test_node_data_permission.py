"""节点数据权限按配置页 instance/云区域规则解析。"""
from types import SimpleNamespace

import pytest

from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.models import CloudRegion, Node, NodeOrganization
from apps.node_mgmt.utils import permission as node_permission

pytestmark = pytest.mark.django_db


def _user():
    return SimpleNamespace(username="node-rule-user", domain="domain.com")


def _region(name):
    return CloudRegion.objects.create(
        name=name,
        created_by="tester",
        updated_by="tester",
    )


def _node(region, node_id, organization=1):
    node = Node.objects.create(
        id=node_id,
        name=node_id,
        ip="10.0.0.1",
        operating_system="linux",
        collector_configuration_directory="/etc/sidecar",
        cloud_region=region,
        created_by="tester",
        updated_by="tester",
    )
    NodeOrganization.objects.create(node=node, organization=organization)
    return node


def test_missing_rules_keep_org_scope(monkeypatch):
    monkeypatch.setattr(
        node_permission,
        "get_permissions_rules",
        lambda *args, **kwargs: {"result": True, "data": {}, "team": [1]},
    )

    permission = node_permission.get_node_data_permission(_user(), 1)

    assert permission == {"instance": [], "team": [1]}


def test_admin_all_bucket_keeps_org_scope(monkeypatch):
    monkeypatch.setattr(
        node_permission,
        "get_permissions_rules",
        lambda *args, **kwargs: {"result": True, "data": {"all": {"instance": [], "team": [1]}}, "team": [1]},
    )

    permission = node_permission.get_node_data_permission(_user(), 1)

    assert permission == {"instance": [], "team": [1]}


def test_specified_instance_rule_does_not_fall_back_to_org(monkeypatch):
    region = _region("rule-region")
    allowed = _node(region, "node-allowed")
    _node(region, "node-denied")
    monkeypatch.setattr(
        node_permission,
        "get_permissions_rules",
        lambda *args, **kwargs: {
            "result": True,
            "data": {
                str(region.id): {
                    "instance": [{"id": allowed.id, "name": allowed.name, "permission": ["View"]}],
                    "team": [],
                }
            },
            "team": [1],
        },
    )

    permission = node_permission.get_node_data_permission(_user(), 1, organization_ids=[1])

    assert permission["team"] == []
    assert permission["instance"] == [{"id": allowed.id, "name": allowed.name, "permission": ["View"]}]


def test_all_instances_in_one_region_does_not_grant_other_region(monkeypatch):
    region_all = _region("rule-region-all")
    region_other = _region("rule-region-other")
    allowed = _node(region_all, "node-region-all")
    _node(region_other, "node-region-other")
    monkeypatch.setattr(
        node_permission,
        "get_permissions_rules",
        lambda *args, **kwargs: {
            "result": True,
            "data": {
                str(region_all.id): {"instance": [], "team": [1]},
                str(region_other.id): {"instance": [], "team": []},
            },
            "team": [1],
        },
    )

    permission = node_permission.get_node_data_permission(_user(), 1, organization_ids=[1])

    assert permission["team"] == []
    assert [row["id"] for row in permission["instance"]] == [allowed.id]
    assert permission["instance"][0]["permission"] == NodeConstants.DEFAULT_PERMISSION


def test_view_only_all_in_one_region_keeps_view_permission(monkeypatch):
    region = _region("rule-region-view-all")
    allowed = _node(region, "node-region-view-all")
    monkeypatch.setattr(
        node_permission,
        "get_permissions_rules",
        lambda *args, **kwargs: {
            "result": True,
            "data": {
                str(region.id): {
                    "instance": [],
                    "team": [{"id": 1, "permission": ["View"]}],
                }
            },
            "team": [1],
        },
    )

    permission = node_permission.get_node_data_permission(_user(), 1, organization_ids=[1])

    assert permission["team"] == []
    assert permission["instance"] == [{"id": allowed.id, "permission": ["View"]}]


def test_region_all_operate_unions_with_named_view(monkeypatch):
    region = _region("rule-region-union")
    named = _node(region, "node-named-view")
    monkeypatch.setattr(
        node_permission,
        "get_permissions_rules",
        lambda *args, **kwargs: {
            "result": True,
            "data": {
                str(region.id): {
                    "instance": [{"id": named.id, "name": named.name, "permission": ["View"]}],
                    "team": [{"id": 1, "permission": ["View", "Operate"]}],
                }
            },
            "team": [1],
        },
    )

    permission = node_permission.get_node_data_permission(_user(), 1, organization_ids=[1])

    assert permission["team"] == []
    assert permission["instance"][0]["id"] == named.id
    assert permission["instance"][0]["permission"] == ["View", "Operate"]


def test_permission_rpc_failure_is_fail_closed(monkeypatch):
    monkeypatch.setattr(node_permission, "get_permissions_rules", lambda *args, **kwargs: {})

    assert node_permission.get_node_data_permission(_user(), 1) == {}
