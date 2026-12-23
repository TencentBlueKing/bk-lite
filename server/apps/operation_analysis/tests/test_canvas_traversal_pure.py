from apps.operation_analysis.services.dashboard_datasource_acquisition import _collect_datasource_ids
from apps.operation_analysis.services.named_option_datasources import iter_input_config_carriers
from apps.operation_analysis.views.share_view import _collect_related_topology_inst_uuids, _view_sets_has_scene_widget, _walk_data_source_ids


def test_share_canvas_refs_visit_nested_dicts_without_pruning_data_source_values():
    tree = {
        "dataSource": {"dataSource": "07"},
        "children": [{"dataSource": True}, {"dataSource": "invalid"}, {"relatedTopology": {"inst_uuid": " abc "}}],
    }

    assert _walk_data_source_ids(tree) == {1, 7}
    assert _collect_related_topology_inst_uuids(tree) == {"abc"}


def test_scene_widget_search_stops_at_first_match():
    class LaterBranch(dict):
        def values(self):
            yield {"widgetType": "room3D"}
            raise AssertionError("visited after first match")

    assert _view_sets_has_scene_widget(LaterBranch(), "room3D")


def test_named_option_carriers_keep_preorder_and_identity():
    parent = {"inputConfig": {}, "child": [{"inputConfig": {}}, {"inputConfig": None}]}

    carriers = iter_input_config_carriers(parent)
    assert len(carriers) == 2
    assert carriers[0] is parent
    assert carriers[1] is parent["child"][0]


def test_dashboard_acquisition_skips_matched_key_subtree():
    tree = {"dataSource": {"dataSource": 7}, "child": [{"dataSourceId": "9"}, {"dataSource": "-2"}]}

    assert _collect_datasource_ids(tree) == {9}
