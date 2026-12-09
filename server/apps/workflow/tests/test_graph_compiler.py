import pytest

from apps.workflow.services.definitions import DefinitionValidationError, validate_conductor_definition
from apps.workflow.services.graph_compiler import compile_canvas_graph


def _definition(*references):
    return {
        "name": "draft",
        "version": 1,
        "schemaVersion": 2,
        "tasks": [
            {
                "name": "bklite_notification",
                "taskReferenceName": reference,
                "type": "SIMPLE",
                "inputParameters": {
                    "notification_type": "EMAIL",
                    "channel_id": 1,
                    "body": reference,
                },
            }
            for reference in references
        ],
    }


def _metadata(edges):
    return {
        "control_flow_mode": "EDGES",
        "trigger_nodes": [{"id": "trigger_form"}],
        "return_nodes": [],
        "edges": edges,
    }


def test_linear_edges_define_execution_order_without_reordering_authored_nodes():
    definition = _definition("third", "first", "second")
    metadata = _metadata(
        [
            {"source": "trigger_form", "target": "first"},
            {"source": "first", "target": "second"},
            {"source": "second", "target": "third"},
        ]
    )

    compiled = compile_canvas_graph(definition, metadata)

    assert [task["taskReferenceName"] for task in compiled["tasks"]] == ["first", "second", "third"]
    assert [task["taskReferenceName"] for task in definition["tasks"]] == ["third", "first", "second"]


def test_parallel_edges_generate_hidden_conductor_fork_and_join():
    definition = _definition("start", "left", "right", "finish")
    metadata = _metadata(
        [
            {"source": "trigger_form", "target": "start"},
            {"source": "start", "target": "left"},
            {"source": "start", "target": "right"},
            {"source": "left", "target": "finish"},
            {"source": "right", "target": "finish"},
        ]
    )

    compiled = compile_canvas_graph(definition, metadata)

    assert [task["type"] for task in compiled["tasks"]] == ["SIMPLE", "FORK_JOIN", "JOIN", "SIMPLE"]
    assert [[item["taskReferenceName"] for item in branch] for branch in compiled["tasks"][1]["forkTasks"]] == [["left"], ["right"]]
    assert compiled["tasks"][2]["joinOn"] == ["left", "right"]
    assert all(not task["taskReferenceName"].startswith("__auto_") for task in definition["tasks"])


def test_explicit_join_replaces_hidden_join_and_fails_on_timeout():
    definition = _definition("start", "left", "right", "gate", "finish")
    definition["tasks"][3].update(
        name="join",
        type="JOIN",
        joinOn=[],
        timeoutSeconds=1800,
        timeoutPolicy="TIME_OUT_WF",
        inputParameters={"timeoutSeconds": 1800},
    )
    metadata = _metadata(
        [
            {"source": "trigger_form", "target": "start"},
            {"source": "start", "target": "left"},
            {"source": "start", "target": "right"},
            {"source": "left", "target": "gate"},
            {"source": "right", "target": "gate"},
            {"source": "gate", "target": "finish"},
        ]
    )

    compiled = compile_canvas_graph(definition, metadata)

    assert [task["taskReferenceName"] for task in compiled["tasks"]] == ["start", "__auto_fork_start", "gate", "finish"]
    assert compiled["tasks"][2]["joinOn"] == ["left", "right"]
    assert compiled["tasks"][2]["timeoutSeconds"] == 1800
    assert compiled["tasks"][2]["timeoutPolicy"] == "TIME_OUT_WF"
    assert compiled["tasks"][2]["taskDefinition"]["timeoutSeconds"] == 1800
    assert compiled["tasks"][2]["taskDefinition"]["timeoutPolicy"] == "TIME_OUT_WF"
    assert compiled["tasks"][2]["taskDefinition"]["responseTimeoutSeconds"] == 0
    assert all(not task["taskReferenceName"].startswith("__auto_join") for task in compiled["tasks"])


def test_explicit_join_rejects_mutex_condition_exits():
    definition = _definition("condition", "archive", "alert", "gate")
    definition["tasks"][0].update(
        name="condition",
        type="SWITCH",
        inputParameters={"left_0": "${workflow.input.matches}", "right_0": True},
        evaluatorType="javascript",
        expression="($.left_0 == $.right_0) ? 'true' : 'false'",
        decisionCases={"true": [], "false": []},
        defaultCase=[],
    )
    definition["tasks"][3].update(
        name="join",
        type="JOIN",
        joinOn=[],
        timeoutSeconds=1800,
        inputParameters={"timeoutSeconds": 1800},
    )
    metadata = _metadata(
        [
            {"source": "trigger_form", "target": "condition"},
            {"source": "condition", "sourceHandle": "true", "target": "archive"},
            {"source": "condition", "sourceHandle": "false", "target": "alert"},
            {"source": "archive", "target": "gate"},
            {"source": "alert", "target": "gate"},
        ]
    )

    with pytest.raises(DefinitionValidationError, match="互斥"):
        compile_canvas_graph(definition, metadata)


def test_edge_mode_rejects_hand_authored_engine_fork_nodes():
    definition = _definition("start")
    definition["tasks"][0]["type"] = "FORK_JOIN"

    with pytest.raises(DefinitionValidationError, match="不允许手工配置"):
        compile_canvas_graph(definition, _metadata([{"source": "trigger_form", "target": "start"}]))


@pytest.mark.parametrize("connected_case", ["false", "true"])
@pytest.mark.parametrize("downstream", [("notify",), ("notify", "finish")])
def test_switch_with_only_one_connected_exit_keeps_tasks_inside_that_case(connected_case, downstream):
    definition = _definition("condition", *downstream)
    definition["tasks"][0].update(
        name="condition",
        type="SWITCH",
        inputParameters={"left_0": "${workflow.input.matches}", "right_0": True},
        evaluatorType="javascript",
        expression="($.left_0 == $.right_0) ? 'true' : 'false'",
        decisionCases={"true": [], "false": []},
        defaultCase=[],
    )
    metadata = _metadata(
        [
            {"source": "trigger_form", "target": "condition"},
            {"source": "condition", "sourceHandle": connected_case, "target": "notify"},
            *[{"source": source, "target": target} for source, target in zip(downstream, downstream[1:])],
        ]
    )

    compiled = compile_canvas_graph(definition, metadata)

    assert [task["taskReferenceName"] for task in compiled["tasks"]] == ["condition"]
    condition = compiled["tasks"][0]
    assert [task["taskReferenceName"] for task in condition["decisionCases"][connected_case]] == list(downstream)
    other_case = "true" if connected_case == "false" else "false"
    assert condition["decisionCases"][other_case] == []
    assert condition["defaultCase"] == []
    assert condition["expression"] == definition["tasks"][0]["expression"]
    assert definition["tasks"][0]["decisionCases"] == {"true": [], "false": []}


@pytest.mark.parametrize("return_case", [None, "true", "false"])
def test_switch_without_downstream_tasks_keeps_valid_empty_cases(return_case):
    definition = _definition("condition")
    definition["tasks"][0].update(
        name="condition",
        type="SWITCH",
        inputParameters={"left_0": "${workflow.input.matches}", "right_0": True},
        evaluatorType="javascript",
        expression="($.left_0 == $.right_0) ? 'true' : 'false'",
        decisionCases={"true": [], "false": []},
        defaultCase=[],
    )
    metadata = _metadata([{"source": "trigger_form", "target": "condition"}])
    if return_case is not None:
        metadata["return_nodes"] = [{"id": "return_webhook"}]
        metadata["edges"].append({"source": "condition", "sourceHandle": return_case, "target": "return_webhook"})

    compiled = compile_canvas_graph(definition, metadata)

    assert compiled["tasks"] == definition["tasks"]
    assert validate_conductor_definition(compiled) == compiled


def test_switch_keeps_shared_successor_after_both_cases():
    definition = _definition("condition", "yes", "no", "finish")
    definition["tasks"][0].update(type="SWITCH", decisionCases={"true": [], "false": []}, defaultCase=[])
    metadata = _metadata(
        [
            {"source": "trigger_form", "target": "condition"},
            {"source": "condition", "sourceHandle": "true", "target": "yes"},
            {"source": "condition", "sourceHandle": "false", "target": "no"},
            {"source": "yes", "target": "finish"},
            {"source": "no", "target": "finish"},
        ]
    )

    compiled = compile_canvas_graph(definition, metadata)

    assert [task["taskReferenceName"] for task in compiled["tasks"]] == ["condition", "finish"]
    assert [task["taskReferenceName"] for task in compiled["tasks"][0]["decisionCases"]["true"]] == ["yes"]
    assert [task["taskReferenceName"] for task in compiled["tasks"][0]["decisionCases"]["false"]] == ["no"]


def test_switch_keeps_a_branch_that_finishes_directly_at_webhook_return_node():
    definition = _definition("condition", "notify")
    definition["tasks"][0].update(
        name="condition",
        type="SWITCH",
        inputParameters={"left_0": "${system.execution_id}", "right_0": ""},
        evaluatorType="javascript",
        expression="($.left_0 == $.right_0) ? 'true' : 'false'",
        decisionCases={"true": [], "false": []},
        defaultCase=[],
    )
    metadata = _metadata(
        [
            {"source": "trigger_form", "target": "condition"},
            {"source": "condition", "sourceHandle": "true", "target": "notify"},
            {"source": "condition", "sourceHandle": "false", "target": "return_webhook"},
            {"source": "notify", "target": "return_webhook"},
        ]
    )
    metadata["return_nodes"] = [{"id": "return_webhook"}]

    compiled = compile_canvas_graph(definition, metadata)

    condition = compiled["tasks"][0]
    assert [task["taskReferenceName"] for task in condition["decisionCases"]["true"]] == ["notify"]
    assert condition["decisionCases"]["false"] == []


def _join_ons(tasks):
    found = []
    for task in tasks:
        if task.get("type") == "JOIN":
            found.append((task["taskReferenceName"], task.get("joinOn")))
        for branch in task.get("forkTasks") or []:
            found.extend(_join_ons(branch))
        for branch in (task.get("decisionCases") or {}).values():
            found.extend(_join_ons(branch))
        found.extend(_join_ons(task.get("defaultCase") or []))
    return found


def test_explicit_join_on_one_exit_waits_only_for_tasks_that_can_reach_it():
    definition = _definition("condition", "splitter", "approval", "backup", "gate", "publish", "notify")
    definition["tasks"][0].update(
        name="condition",
        type="SWITCH",
        inputParameters={"left_0": "${workflow.input.env}", "right_0": "prod"},
        evaluatorType="javascript",
        expression="($.left_0 == $.right_0) ? 'prod' : 'false'",
        decisionCases={"prod": []},
        defaultCase=[],
    )
    definition["tasks"][4].update(
        name="join",
        type="JOIN",
        joinOn=[],
        timeoutSeconds=1800,
        timeoutPolicy="TIME_OUT_WF",
        inputParameters={"timeoutSeconds": 1800},
    )
    metadata = _metadata(
        [
            {"source": "trigger_form", "target": "condition"},
            {"source": "condition", "sourceHandle": "prod", "target": "splitter"},
            {"source": "splitter", "target": "approval"},
            {"source": "splitter", "target": "backup"},
            {"source": "approval", "target": "gate"},
            {"source": "backup", "target": "gate"},
            {"source": "gate", "target": "publish"},
            {"source": "condition", "sourceHandle": "false", "target": "notify"},
        ]
    )

    compiled = compile_canvas_graph(definition, metadata)

    assert _join_ons(compiled["tasks"]) == [("gate", ["approval", "backup"])]
    condition = compiled["tasks"][0]
    assert [task["taskReferenceName"] for task in condition["defaultCase"]] == ["notify"]
    assert all(task["type"] != "JOIN" or task["name"] == "join" for task in compiled["tasks"])


def _condition_task(expression, decision_cases, inputs):
    definition = _definition("condition")
    definition["tasks"][0].update(
        name="condition",
        type="SWITCH",
        inputParameters=inputs,
        evaluatorType="javascript",
        expression=expression,
        decisionCases=decision_cases,
        defaultCase=[],
    )
    return definition


def test_named_exit_string_operators_gain_missing_field_guards():
    expression = (
        "($.left_0.indexOf($.right_0) < 0) ? 'miss' : "
        "($.left_1.indexOf($.right_1) == 0) ? 'prefix' : "
        "($.left_2.slice($.left_2.length - $.right_2.length) == $.right_2) ? 'suffix' : 'false'"
    )
    inputs = {
        "left_0": "${workflow.input.message}",
        "right_0": "error",
        "left_1": "${workflow.input.message}",
        "right_1": "error",
        "left_2": "${workflow.input.message}",
        "right_2": "error",
    }
    compiled = compile_canvas_graph(
        _condition_task(expression, {"miss": [], "prefix": [], "suffix": []}, inputs),
        _metadata([{"source": "trigger_form", "target": "condition"}]),
    )
    compiled_expression = compiled["tasks"][0]["expression"]
    assert "($.left_0 != null && $.right_0 != null && $.left_0.indexOf($.right_0) < 0)" in compiled_expression
    assert "($.left_1 != null && $.right_1 != null && $.left_1.indexOf($.right_1) == 0)" in compiled_expression
    assert "($.left_2 != null && $.right_2 != null && $.left_2.slice($.left_2.length - $.right_2.length) == $.right_2)" in compiled_expression
    validate_conductor_definition(compiled)


def test_legacy_string_operators_stay_unguarded_when_field_missing():
    expression = (
        "($.left_0.indexOf($.right_0) < 0 && $.left_1.indexOf($.right_1) == 0"
        " && $.left_2.slice($.left_2.length - $.right_2.length) == $.right_2) ? 'true' : 'false'"
    )
    inputs = {
        "left_0": "${workflow.input.message}",
        "right_0": "error",
        "left_1": "${workflow.input.message}",
        "right_1": "error",
        "left_2": "${workflow.input.message}",
        "right_2": "error",
    }
    compiled = compile_canvas_graph(
        _condition_task(expression, {"true": [], "false": []}, inputs),
        _metadata([{"source": "trigger_form", "target": "condition"}]),
    )
    assert compiled["tasks"][0]["expression"] == expression
    assert set(compiled["tasks"][0]["decisionCases"]) == {"true", "false"}
    validate_conductor_definition(compiled)
