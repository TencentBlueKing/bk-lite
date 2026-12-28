from apps.operation_analysis.services.analysis_write_grant import apply_write_grant

DASHBOARD = {"widgets": [{"i": "c1", "name": "主机"}, {"i": "c2", "name": "主机告警"}], "groups": [{"i": "g", "name": "图表"}]}
SCREEN = {
    "screenId": "s1",
    "items": [
        {"id": "c1", "name": "A", "kind": "widget", "chartType": "table"},
        {"id": "c2", "name": "B", "kind": "widget", "chartType": "line"},
    ],
}


def apply(proposal, snapshot, utterance, canvas=DASHBOARD, surface="dashboard"):
    return apply_write_grant(proposal, snapshot, surface=surface, canvas=canvas, utterance=utterance)


def grant(**extra):
    payload = {"grants": [], "exclude": [], "values": {}, "requirements": []}
    payload.update(extra)
    return payload


def test_title_grant_does_not_write_other_fields_or_widgets():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "c1", "name": "故障", "h": 30, "valueConfig": {"dataSource": 5}}]},
        grant(grants=[{"target": "c1", "fields": ["name"]}]),
        "把主机的标题改成故障",
    )
    assert written["layout"] == [{"i": "c1", "name": "故障"}]


def test_delete_requires_a_delete_grant_and_cannot_spill():
    removed = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "c2", "removed": True}]},
        grant(grants=[{"target": "c1", "fields": ["name"]}]),
        "把主机的标题改成故障",
    )
    allowed = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "c2", "removed": True}]},
        grant(grants=[{"target": "c2", "fields": ["removed"], "delete": True}]),
        "删除主机告警",
    )
    kept = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "c2", "removed": True}]},
        grant(grants=[{"target": "c2", "fields": ["removed"], "delete": True}]),
        "不要删除主机告警",
    )
    assert removed["layout"] == []
    assert allowed["layout"] == [{"i": "c2", "removed": True}]
    assert kept["layout"] == []


def test_property_removal_does_not_delete_the_widget():
    written = apply(
        {"schemaVersion": "1.0", "items": [{"id": "c2", "removed": True}]},
        grant(grants=[{"target": "c2", "fields": ["removed"], "delete": True}]),
        "去掉主机告警里的图例",
        canvas=SCREEN,
        surface="screen",
    )
    assert written["items"] == []


def test_unlisted_wording_writes_when_the_grant_allows_it():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "c1", "h": 12}]},
        grant(grants=[{"target": "c1", "fields": ["h"]}], values={"c1": {"h": {"compare": "gt"}}}),
        "把这个调大一点",
        canvas={"widgets": [{"i": "c1", "name": "主机", "h": 8}]},
    )
    assert written["layout"] == [{"i": "c1", "h": 12}]


def test_new_chart_cannot_rewrite_existing_components():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "new", "name": "工单", "h": 8}, {"i": "c1", "name": "被改掉"}]},
        grant(grants=[{"target": "new", "fields": ["name", "h"], "create": True}]),
        "搭一张折线图，标题写工单，高度用8",
    )
    assert {"i": "new", "name": "工单", "h": 8} in written["layout"]
    assert all(item.get("i") != "c1" or item.get("name") != "被改掉" for item in written["layout"])
