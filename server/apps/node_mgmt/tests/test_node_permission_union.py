from types import SimpleNamespace

from apps.node_mgmt.utils.permission import add_node_permissions, get_node_permissions


class _Organizations(list):
    def all(self):
        return self


def _node(node_id="node-1", organizations=None):
    return SimpleNamespace(
        id=node_id,
        nodeorganization_set=_Organizations([SimpleNamespace(organization=org) for org in (organizations or [1])]),
    )


def test_node_list_unions_all_operate_with_named_view():
    items = [{"id": "node-1", "organization": [1]}]
    add_node_permissions(
        {
            "team": [{"id": 1, "permission": ["View", "Operate"]}],
            "instance": [{"id": "node-1", "permission": ["View"]}],
        },
        items,
    )

    assert items[0]["permission"] == ["View", "Operate"]


def test_node_list_unions_all_view_with_named_operate():
    items = [
        {"id": "node-operate", "organization": [1]},
        {"id": "node-view", "organization": [1]},
    ]
    add_node_permissions(
        {
            "team": [{"id": 1, "permission": ["View"]}],
            "instance": [{"id": "node-operate", "permission": ["View", "Operate"]}],
        },
        items,
    )

    assert items[0]["permission"] == ["View", "Operate"]
    assert items[1]["permission"] == ["View"]


def test_node_write_keeps_operate_when_all_instances_are_operable_and_named_row_is_view():
    permissions = get_node_permissions(
        _node(),
        {
            "team": [{"id": 1, "permission": ["View", "Operate"]}],
            "instance": [{"id": "node-1", "permission": ["View"]}],
        },
    )

    assert permissions == ["View", "Operate"]
