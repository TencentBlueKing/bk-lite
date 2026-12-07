from xml.etree import ElementTree as ET

from apps.itsm.flowable.bpmn_builder import BPMN, build_bpmn
from apps.itsm.flowable.design_schema import DesignDocument
from apps.itsm.flowable.validator import validate_design


def design(first=None, second=None):
    return {
        "nodes": [
            {"id": "start", "type": "start"},
            {"id": "branch", "type": "branch", "name": "按金额分支"},
            {"id": "large", "type": "end"},
            {"id": "small", "type": "end"},
        ],
        "edges": [
            {"from": "start", "to": "branch"},
            first or {"from": "branch", "to": "large", "condition": {"field": "amount", "op": ">=", "value": 1000}},
            second or {"from": "branch", "to": "small", "default": True},
        ],
        "settings": {"fields": ["amount", "region"]},
    }


def test_edge_connection_handles_are_kept_for_canvas_only():
    payload = design()
    payload["edges"][1]["source_handle"] = "bottom"
    payload["edges"][1]["target_handle"] = "top"
    payload["edges"][1]["route_offset_x"] = 48
    payload["edges"][1]["route_offset_y"] = -24
    payload["edges"][1]["branch_id"] = "route_large"
    payload["edges"][1]["branch_x"] = 320
    payload["edges"][1]["branch_y"] = -80
    edge = DesignDocument.model_validate(payload).edges[1]
    assert (edge.source_handle, edge.target_handle) == ("bottom", "top")
    assert edge.route_offset_x == 48
    assert edge.route_offset_y == -24
    assert (edge.branch_id, edge.branch_x, edge.branch_y) == ("route_large", 320, -80)
    assert build_bpmn(payload) == build_bpmn(design())


def test_branch_gateway_requires_two_exits_one_default_and_condition():
    assert not validate_design(design())
    assert any("至少两条" in error for error in validate_design({**design(), "edges": design()["edges"][:2]}))
    assert any("默认分支" in error for error in validate_design(design(second={"from": "branch", "to": "small"})))
    assert any("默认分支" in error for error in validate_design(design(first={"from": "branch", "to": "large", "default": True})))
    assert any("配置条件" in error for error in validate_design(design(first={"from": "branch", "to": "large"})))


def test_unconfigured_branch_placeholder_has_clear_publish_error():
    payload = design()
    payload["nodes"][2] = {"id": "large", "type": "placeholder", "name": "选择节点"}
    assert any("空分支" in error and "选择节点" in error for error in validate_design(payload))


def test_detached_branch_keeps_draft_but_cannot_publish():
    payload = design()
    payload["settings"]["pending_branches"] = [{"id": "route1", "gateway_id": "branch", "name": "通过", "x": 200, "y": 50}]
    assert any("通过" in error and "尚未连接" in error for error in validate_design(payload))


def test_branch_gateway_rejects_invalid_field_and_incomplete_group():
    invalid = {"from": "branch", "to": "large", "condition": {"logic": "or", "items": [{"field": "missing", "op": "=", "value": 1}]}}
    assert any("字段" in error for error in validate_design(design(first=invalid)))
    invalid["condition"] = {"logic": "and", "items": [{"field": "amount", "op": ">", "value": ""}]}
    assert any("配置条件" in error for error in validate_design(design(first=invalid)))


def test_branch_gateway_serializes_independent_conditions_and_default():
    payload = design()
    payload["nodes"].append({"id": "region", "type": "end"})
    payload["edges"].insert(
        2, {"from": "branch", "to": "region", "name": "香港分支", "condition": {"logic": "and", "items": [{"field": "region", "op": "=", "value": "hk"}]}}
    )
    root = ET.fromstring(build_bpmn(payload))
    gateway = root.find(f'.//{{{BPMN}}}exclusiveGateway[@id="branch"]')
    assert gateway is not None
    assert gateway.get("default") == "flow_3_branch_small"
    expressions = {
        flow.get("targetRef"): flow.find(f"{{{BPMN}}}conditionExpression")
        for flow in root.findall(f".//{{{BPMN}}}sequenceFlow")
        if flow.get("sourceRef") == "branch"
    }
    assert expressions["large"].text == "${form_amount >= 1000}"
    assert expressions["region"].text == "${(form_region == 'hk')}"
    assert expressions["small"] is None
    assert [flow.get("targetRef") for flow in root.findall(f".//{{{BPMN}}}sequenceFlow") if flow.get("sourceRef") == "branch"] == [
        "large",
        "region",
        "small",
    ]
    assert root.find(f'.//{{{BPMN}}}sequenceFlow[@targetRef="region"]').get("name") == "香港分支"


def test_branch_gateway_compiles_nested_and_or_conditions():
    payload = design(
        first={
            "from": "branch",
            "to": "large",
            "condition": {
                "logic": "and",
                "items": [
                    {"field": "amount", "op": ">=", "value": 1000},
                    {
                        "logic": "or",
                        "items": [
                            {"field": "region", "op": "=", "value": "hk"},
                            {"field": "region", "op": "=", "value": "sh"},
                        ],
                    },
                ],
            },
        }
    )
    assert not validate_design(payload)
    root = ET.fromstring(build_bpmn(payload))
    expression = root.find(f'.//{{{BPMN}}}sequenceFlow[@targetRef="large"]/{{{BPMN}}}conditionExpression')
    assert expression.text == "${(form_amount >= 1000 && (form_region == 'hk' || form_region == 'sh'))}"


def test_branch_gateway_compiles_numeric_membership_as_numbers():
    payload = design(
        first={
            "from": "branch",
            "to": "large",
            "condition": {"field": "amount", "op": "in", "value": [100, 200]},
        }
    )
    assert not validate_design(payload)
    root = ET.fromstring(build_bpmn(payload))
    expression = root.find(f'.//{{{BPMN}}}sequenceFlow[@targetRef="large"]/{{{BPMN}}}conditionExpression')
    assert expression.text == "${(form_amount == 100 || form_amount == 200)}"


def test_branch_gateway_uses_submitted_form_variable_in_flowable():
    payload = design()
    root = ET.fromstring(build_bpmn(payload))
    expression = root.find(f'.//{{{BPMN}}}sequenceFlow[@targetRef="large"]/{{{BPMN}}}conditionExpression')
    assert expression.text == "${form_amount >= 1000}"


def test_parallel_gateway_rejects_conditional_exit():
    payload = design()
    payload["nodes"][1]["type"] = "parallel"
    assert any("并行网关" in error for error in validate_design(payload))


def test_legacy_exclusive_single_default_still_valid():
    payload = design()
    payload["nodes"][1]["type"] = "exclusive"
    payload["nodes"].pop()
    payload["edges"] = [payload["edges"][0], {"from": "branch", "to": "large", "default": True}]
    assert not validate_design(payload)
