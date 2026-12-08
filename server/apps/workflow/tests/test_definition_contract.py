import base64
import copy
import json

import pytest

from apps.workflow.services.atoms import TASK_DEFINITIONS
from apps.workflow.services.definitions import (
    DefinitionValidationError,
    build_health_inspection_canvas_metadata,
    build_health_inspection_definition,
    compile_disabled_nodes,
    escape_conductor_literal_text,
    prepare_definition_for_publish,
    restore_job_execution_inputs,
    validate_condition_nodes,
    validate_conductor_definition,
    validate_user_facing_node_titles,
)


def test_empty_user_facing_node_title_is_rejected():
    definition = {
        "tasks": [
            {"name": "bklite_job_execute", "taskReferenceName": "scan", "type": "SIMPLE", "inputParameters": {}},
            {
                "name": "approval_decision",
                "taskReferenceName": "approval_decision",
                "type": "SWITCH",
                "decisionCases": {"true": [], "false": []},
                "defaultCase": [],
            },
        ]
    }
    metadata = {"node_titles": {"scan": "", "approval_decision": ""}}

    with pytest.raises(DefinitionValidationError, match="节点 scan 必须填写节点名称"):
        validate_user_facing_node_titles(definition, metadata)

    validate_user_facing_node_titles(
        definition,
        {"node_titles": {"scan": "巡检扫描"}},
    )


def test_missing_node_title_is_allowed_for_legacy_drafts():
    definition = {
        "tasks": [
            {"name": "bklite_job_execute", "taskReferenceName": "scan", "type": "SIMPLE", "inputParameters": {}},
        ]
    }
    validate_user_facing_node_titles(definition, {"node_titles": {}})


def test_health_starter_is_native_conductor_definition():
    definition = build_health_inspection_definition()

    assert "apiVersion" not in definition
    assert "spec" not in definition
    assert definition["schemaVersion"] == 2
    assert [task["type"] for task in definition["tasks"]] == ["SIMPLE", "SIMPLE", "SIMPLE", "SIMPLE"]
    assert definition["tasks"][-1]["name"] == "bklite_notification"


def test_health_starter_ends_at_report_without_form_return():
    metadata = build_health_inspection_canvas_metadata()

    assert metadata["return_nodes"] == []
    assert metadata["edges"] == [
        {"id": "trigger-scan", "source": "trigger_form", "target": "scan"},
        {"id": "scan-summarize", "source": "scan", "target": "summarize"},
        {"id": "summarize-report", "source": "summarize", "target": "report"},
        {"id": "report-notify", "source": "report", "target": "notify"},
    ]
    fields = metadata["trigger_nodes"][0]["input_schema"]["properties"]
    assert fields["targets"]["x-widget"] == "target-selector"
    assert "report_template" not in fields
    assert "rules" not in fields


def test_escape_conductor_literal_text_doubles_bare_dollar_braces():
    assert escape_conductor_literal_text("x=${collected_at}y") == "x=$${collected_at}y"
    assert escape_conductor_literal_text("already=$${ok}") == "already=$${ok}"
    assert escape_conductor_literal_text("no braces $var") == "no braces $var"


def test_prepare_definition_preserves_script_content_literals_for_conductor():
    definition = build_health_inspection_definition()
    script = "echo \"${HOME}\"\nprintf '%s' '$${workflow.input.message}'"
    definition["tasks"][0]["inputParameters"]["script_content"] = script
    published = prepare_definition_for_publish(definition, engine_name="escape_demo", version=1)
    encoded = published["tasks"][0]["inputParameters"]["script_content"]["encoded"]
    assert "${" not in encoded
    assert json.loads(base64.b64decode(encoded)) == script
    assert published["tasks"][0]["inputParameters"]["targets"] == "${workflow.input.targets}"
    restored = restore_job_execution_inputs(published)
    assert validate_conductor_definition(restored)["tasks"][0]["inputParameters"]["script_content"] == script


def test_restoring_and_republishing_a_legacy_job_preserves_the_executed_script():
    legacy = build_health_inspection_definition()
    legacy["tasks"][0]["inputParameters"].update(script_content='echo "$${HOME}"', execution_params="$${old}")

    restored = restore_job_execution_inputs(legacy)
    assert restored["tasks"][0]["inputParameters"]["execution_params"] == "$${old}"
    republished = prepare_definition_for_publish(restored, engine_name="escape_demo", version=2)

    encoded = republished["tasks"][0]["inputParameters"]["script_content"]["encoded"]
    assert json.loads(base64.b64decode(encoded)) == 'echo "${HOME}"'
    assert legacy["tasks"][0]["inputParameters"]["script_content"] == 'echo "$${HOME}"'


def test_compile_job_params_keeps_order_and_distinguishes_values_from_references():
    definition = build_health_inspection_definition()
    inputs = definition["tasks"][0]["inputParameters"]
    inputs["execution_param_bindings"] = [
        {"kind": "literal", "value": {"description": "中文 ${workflow.input.message}"}},
        {"kind": "reference", "expression": "${system.execution_id}"},
        {"kind": "literal", "value": ""},
    ]

    published = prepare_definition_for_publish(definition, engine_name="wf", version=1)
    first, second, third = published["tasks"][0]["inputParameters"]["execution_param_bindings"]

    assert first["kind"] == third["kind"] == "literal"
    assert json.loads(base64.b64decode(first["encoded"])) == {"description": "中文 ${workflow.input.message}"}
    assert second == {"kind": "reference", "value": "${workflow.input.__system.execution_id}"}
    assert json.loads(base64.b64decode(third["encoded"])) == ""
    assert inputs["execution_param_bindings"][1]["expression"] == "${system.execution_id}"
    restored = restore_job_execution_inputs(published)
    assert validate_conductor_definition(restored)["tasks"][0]["inputParameters"] == inputs


@pytest.mark.parametrize(
    "bindings",
    [
        "${workflow.input.params}",
        [{"kind": "reference", "expression": "prefix ${workflow.input.message}"}],
        [{"kind": "literal", "value": None}],
        [{"kind": "literal", "encoded": "ZGF0YQ=="}],
        [{"kind": "literal", "value": 0}] * 51,
    ],
)
def test_publish_rejects_invalid_job_param_binding_shapes(bindings):
    definition = build_health_inspection_definition()
    definition["tasks"][0]["inputParameters"]["execution_param_bindings"] = bindings

    with pytest.raises(DefinitionValidationError, match="execution_param_bindings"):
        prepare_definition_for_publish(definition, engine_name="wf", version=1)


@pytest.mark.parametrize(
    ("value", "reason"),
    [pytest.param("a\x00b", "执行参数 2 包含空字符", id="nul"), pytest.param("a" * 4001, "长度限制", id="length")],
)
def test_publish_reports_invalid_job_parameter_values(value, reason):
    definition = build_health_inspection_definition()
    definition["tasks"][0]["inputParameters"]["execution_param_bindings"] = [
        {"kind": "reference", "expression": "${system.execution_id}"},
        {"kind": "literal", "value": value},
    ]

    with pytest.raises(DefinitionValidationError, match=reason) as error:
        prepare_definition_for_publish(definition, engine_name="wf", version=1)
    assert error.value.params["field_key"] == "execution_param_bindings"


def test_disabled_node_references_check_only_active_job_parameter_bindings():
    definition = build_health_inspection_definition()
    job = definition["tasks"][0]
    inputs = job["inputParameters"]
    inputs["script_content"] = 'echo "${disabled.output.message}"'
    inputs["execution_param_bindings"] = [{"kind": "literal", "value": "${disabled.output.message}"}]
    definition["tasks"] = [{"name": "bklite_agent", "taskReferenceName": "disabled", "type": "SIMPLE", "inputParameters": {}}, job]
    metadata = {"disabled_nodes": ["disabled"]}

    assert compile_disabled_nodes(definition, metadata)["tasks"] == [job]

    inputs["execution_param_bindings"] = [{"kind": "reference", "expression": "${disabled.output.message}"}]
    with pytest.raises(DefinitionValidationError, match="停用节点 disabled 的输出仍被引用"):
        compile_disabled_nodes(definition, metadata)


def test_prepare_definition_keeps_notification_body_and_title_workflow_references():
    definition = {
        "tasks": [
            {
                "name": "bklite_agent",
                "taskReferenceName": "agent",
                "type": "SIMPLE",
                "inputParameters": {"agent_id": 1, "message": "分析"},
            },
            {
                "name": "bklite_notification",
                "taskReferenceName": "notify",
                "type": "SIMPLE",
                "inputParameters": {
                    "notification_type": "EMAIL",
                    "channel_id": 1,
                    "recipients": ["ops@example.com"],
                    "title": "完成：${agent.output.message}",
                    "body": "${agent.output.message}",
                },
            },
        ]
    }
    published = prepare_definition_for_publish(definition, engine_name="wf", version=1)
    notify = published["tasks"][1]["inputParameters"]
    assert notify["body"] == "${agent.output.message}"
    assert notify["title"] == "完成：${agent.output.message}"


def test_health_scripts_avoid_conductor_expression_braces():
    from apps.workflow.services.health_inspection_scripts import LINUX_HEALTH_SCRIPT, WINDOWS_HEALTH_SCRIPT

    assert "${" not in LINUX_HEALTH_SCRIPT
    assert "${" not in WINDOWS_HEALTH_SCRIPT


def test_publish_freezes_engine_identity_without_mutating_draft():
    draft = build_health_inspection_definition()
    draft["tasks"][0]["inputParameters"]["script_content"] = "Write-Output ok"
    original = copy.deepcopy(draft)

    published = prepare_definition_for_publish(
        draft,
        engine_name="bklite_workflow_42",
        version=3,
    )

    assert draft == original
    assert published["name"] == "bklite_workflow_42"
    assert published["version"] == 3


def test_unknown_simple_atom_is_rejected():
    definition = build_health_inspection_definition()
    definition["tasks"][0]["name"] = "unknown_atom"

    with pytest.raises(DefinitionValidationError, match="unknown_atom"):
        prepare_definition_for_publish(definition, engine_name="wf", version=1)


def test_job_scan_tasks_do_not_retry_non_idempotent_submission():
    definitions = {definition["name"]: definition for definition in TASK_DEFINITIONS}

    assert definitions["bklite_job_execute"]["retryCount"] == 0
    assert definitions["bklite_job_execute"]["responseTimeoutSeconds"] > 3600
    assert "bklite_inspection_scan" not in definitions
    assert "bklite_inspection_scan_linux" not in definitions
    assert "bklite_inspection_scan_windows" not in definitions

    workflow_definition = build_health_inspection_definition()
    scan = workflow_definition["tasks"][0]
    assert scan["name"] == "bklite_job_execute"
    assert scan["inputParameters"]["targets"] == "${workflow.input.targets}"
    assert scan["inputParameters"]["actor"] == "${workflow.input.actor}"
    assert scan["inputParameters"]["script_type"] == "shell"
    assert scan["inputParameters"]["script_content"] == ""
    assert scan["inputParameters"]["execution_params"] == ""
    assert scan["inputParameters"]["timeout_seconds"] == 600
    assert "linux_script_content" not in scan["inputParameters"]
    assert "windows_script_content" not in scan["inputParameters"]
    assert "failure_policy" not in scan["inputParameters"]


def test_health_starter_is_composed_from_configurable_general_atoms():
    definition = build_health_inspection_definition()
    tasks = definition["tasks"]

    scan = tasks[0]
    assert scan["name"] == "bklite_job_execute"
    assert scan["inputParameters"]["targets"] == "${workflow.input.targets}"
    assert scan["inputParameters"]["script_content"] == ""
    assert "failure_policy" not in scan["inputParameters"]
    assert "variant" not in scan["inputParameters"]

    summarize = tasks[1]
    assert summarize["name"] == "bklite_data_transform"
    assert summarize["inputParameters"]["data"] == "${scan.output}"
    assert {item["name"] for item in summarize["inputParameters"]["queries"]} == {"summary", "metric_summary", "data"}

    report = tasks[2]
    assert report["name"] == "bklite_document_render"
    assert "template" not in report["inputParameters"]
    assert report["inputParameters"]["data"] == "${summarize.output}"
    notify = tasks[3]
    assert notify["name"] == "bklite_notification"
    assert notify["inputParameters"]["report_artifact"] == "${report.output.artifact}"
    assert notify["inputParameters"]["recipients"] == ["${workflow.input.__system.actor_name}"]
    assert "channel_id" not in notify["inputParameters"]


def test_general_control_flow_and_approval_definition_is_accepted():
    definition = {
        "name": "change_with_approval",
        "version": 1,
        "schemaVersion": 2,
        "inputParameters": ["environment"],
        "tasks": [
            {
                "name": "approval",
                "taskReferenceName": "approval",
                "type": "HUMAN",
                "inputParameters": {
                    "interactionType": "APPROVAL",
                    "title": "确认执行",
                    "candidates": ["alice"],
                    "publicContext": {"environment": "${workflow.input.environment}"},
                },
            },
            {
                "name": "approval_branch",
                "taskReferenceName": "approval_branch",
                "type": "SWITCH",
                "inputParameters": {"decision": "${approval.output.approved}"},
                "evaluatorType": "value-param",
                "expression": "decision",
                "decisionCases": {
                    "true": [
                        {
                            "name": "bklite_notification",
                            "taskReferenceName": "notify_approved",
                            "type": "SIMPLE",
                            "inputParameters": {"notification_type": "EMAIL", "channel_id": 1, "recipients": ["alice"], "title": "通过", "body": "已通过"},
                        }
                    ],
                    "false": [
                        {
                            "name": "bklite_notification",
                            "taskReferenceName": "notify_rejected",
                            "type": "SIMPLE",
                            "inputParameters": {"notification_type": "EMAIL", "channel_id": 1, "recipients": ["alice"], "title": "驳回", "body": "已驳回"},
                        }
                    ],
                },
            },
        ],
    }

    published = prepare_definition_for_publish(definition, engine_name="wf", version=1)

    assert published["tasks"][0]["type"] == "HUMAN"


def test_structured_condition_switch_is_accepted():
    definition = {
        "tasks": [
            {
                "name": "condition",
                "taskReferenceName": "condition_1",
                "type": "SWITCH",
                "inputParameters": {
                    "left_0": "${workflow.input.cpu}",
                    "right_0": 80,
                    "left_1": "${workflow.input.region}",
                    "right_1": "${workflow.input.expected_region}",
                },
                "evaluatorType": "javascript",
                "expression": "($.left_0 >= $.right_0 && $.left_1 == $.right_1) ? 'true' : 'false'",
                "decisionCases": {"true": [], "false": []},
                "defaultCase": [],
            }
        ]
    }

    assert validate_conductor_definition(definition)["tasks"][0]["name"] == "condition"


@pytest.mark.parametrize(
    "expression",
    [
        "($.left_0.indexOf($.right_0) < 0) ? 'true' : 'false'",
        "($.left_0.indexOf($.right_0) == 0) ? 'true' : 'false'",
        "($.left_0.slice($.left_0.length - $.right_0.length) == $.right_0) ? 'true' : 'false'",
    ],
)
def test_structured_condition_supports_migrated_string_operators(expression):
    definition = {
        "tasks": [
            {
                "name": "condition",
                "taskReferenceName": "condition_1",
                "type": "SWITCH",
                "inputParameters": {"left_0": "${workflow.input.message}", "right_0": "error"},
                "evaluatorType": "javascript",
                "expression": expression,
                "decisionCases": {"true": [], "false": []},
                "defaultCase": [],
            }
        ]
    }

    assert validate_conductor_definition(definition)["tasks"][0]["expression"] == expression


def test_grouped_condition_expression_keeps_group_parentheses():
    definition = {
        "tasks": [
            {
                "name": "condition",
                "taskReferenceName": "condition_1",
                "type": "SWITCH",
                "inputParameters": {
                    "left_0": "${workflow.input.cpu}",
                    "right_0": 80,
                    "left_1": "${workflow.input.region}",
                    "right_1": "cn",
                    "left_2": "${workflow.input.force}",
                    "right_2": True,
                },
                "evaluatorType": "javascript",
                "expression": "(($.left_0 == $.right_0 && $.left_1 == $.right_1) || ($.left_2 == $.right_2)) ? 'publish' : 'false'",
                "decisionCases": {"publish": []},
                "defaultCase": [],
            }
        ]
    }

    assert validate_conductor_definition(definition)["tasks"][0]["decisionCases"] == {"publish": []}


def test_named_exits_keep_first_match_order():
    definition = {
        "tasks": [
            {
                "name": "condition",
                "taskReferenceName": "condition_1",
                "type": "SWITCH",
                "inputParameters": {
                    "left_0": "${workflow.input.code}",
                    "right_0": 0,
                    "left_1": "${workflow.input.code}",
                    "right_1": 0,
                },
                "evaluatorType": "javascript",
                "expression": "($.left_0 == $.right_0) ? 'success' : ($.left_1 != $.right_1) ? 'fail' : 'false'",
                "decisionCases": {"success": [], "fail": []},
                "defaultCase": [],
            }
        ]
    }

    published = validate_conductor_definition(definition)
    assert published["tasks"][0]["expression"].startswith("($.left_0 == $.right_0) ? 'success'")
    assert set(published["tasks"][0]["decisionCases"]) == {"success", "fail"}
    assert published["tasks"][0]["defaultCase"] == []


def test_condition_nodes_reject_empty_group_empty_rule_duplicate_name_and_missing_fallback():
    exit_config = {
        "id": "success",
        "name": "成功",
        "order": 0,
        "groupsRelation": "AND",
        "groups": [
            {
                "id": "group_1",
                "logic": "AND",
                "rules": [{"left": "${workflow.input.code}", "operator": "EQ", "rightKind": "literal", "right": 0}],
            }
        ],
    }
    with pytest.raises(DefinitionValidationError, match="不匹配"):
        validate_condition_nodes({"condition_nodes": {"condition_1": {"fallback": False, "exits": [exit_config]}}})
    with pytest.raises(DefinitionValidationError, match="规则组"):
        validate_condition_nodes({"condition_nodes": {"condition_1": {"exits": [{**exit_config, "groups": []}]}}})
    with pytest.raises(DefinitionValidationError, match="空规则组"):
        validate_condition_nodes(
            {
                "condition_nodes": {
                    "condition_1": {
                        "exits": [{**exit_config, "groups": [{"id": "group_1", "logic": "AND", "rules": []}]}],
                    }
                }
            }
        )
    with pytest.raises(DefinitionValidationError, match="空规则"):
        validate_condition_nodes(
            {
                "condition_nodes": {
                    "condition_1": {
                        "exits": [
                            {
                                **exit_config,
                                "groups": [
                                    {
                                        "id": "group_1",
                                        "logic": "AND",
                                        "rules": [{"left": "", "operator": "EQ", "rightKind": "literal", "right": 0}],
                                    }
                                ],
                            }
                        ],
                    }
                }
            }
        )
    with pytest.raises(DefinitionValidationError, match="重复"):
        validate_condition_nodes(
            {
                "condition_nodes": {
                    "condition_1": {"exits": [exit_config, {**exit_config, "id": "other"}]},
                }
            }
        )


def test_condition_rejects_unparenthesized_mixed_and_or():
    definition = {
        "tasks": [
            {
                "name": "condition",
                "taskReferenceName": "condition_1",
                "type": "SWITCH",
                "inputParameters": {
                    "left_0": "${workflow.input.cpu}",
                    "right_0": 80,
                    "left_1": "${workflow.input.region}",
                    "right_1": "cn",
                    "left_2": "${workflow.input.force}",
                    "right_2": True,
                },
                "evaluatorType": "javascript",
                "expression": "($.left_0 == $.right_0 && $.left_1 == $.right_1 || $.left_2 == $.right_2) ? 'publish' : 'false'",
                "decisionCases": {"publish": []},
                "defaultCase": [],
            }
        ]
    }

    with pytest.raises(DefinitionValidationError, match="括号"):
        validate_conductor_definition(definition)


def test_condition_rejects_free_javascript_expression():
    definition = {
        "tasks": [
            {
                "name": "condition",
                "taskReferenceName": "condition_1",
                "type": "SWITCH",
                "inputParameters": {"left_0": "${workflow.input.cpu}", "right_0": 80},
                "evaluatorType": "javascript",
                "expression": "process.exit(1)",
                "decisionCases": {"true": [], "false": []},
            }
        ]
    }

    with pytest.raises(DefinitionValidationError, match="结构化条件"):
        validate_conductor_definition(definition)


def test_control_nesting_deeper_than_five_is_rejected():
    nested = [
        {
            "name": "bklite_notification",
            "taskReferenceName": "leaf",
            "type": "SIMPLE",
            "inputParameters": {
                "notification_type": "EMAIL",
                "channel_id": 1,
                "body": "leaf",
            },
        }
    ]
    for depth in range(6, 0, -1):
        nested = [
            {
                "name": f"router_{depth}",
                "taskReferenceName": f"router_{depth}",
                "type": "SWITCH",
                "decisionCases": {"true": nested},
            }
        ]

    with pytest.raises(DefinitionValidationError, match="嵌套深度"):
        validate_conductor_definition({"tasks": nested})


def test_approval_without_candidates_is_rejected():
    definition = {
        "tasks": [
            {
                "name": "approval",
                "taskReferenceName": "approval",
                "type": "HUMAN",
                "inputParameters": {"title": "确认"},
            }
        ]
    }

    with pytest.raises(DefinitionValidationError, match="候选审批人"):
        prepare_definition_for_publish(definition, engine_name="wf", version=1)


def test_approval_without_fixed_decision_branches_is_rejected():
    definition = {
        "tasks": [
            {
                "name": "approval",
                "taskReferenceName": "approval",
                "type": "HUMAN",
                "inputParameters": {"title": "确认", "candidates": ["alice"]},
            }
        ]
    }

    with pytest.raises(DefinitionValidationError, match="true/false"):
        prepare_definition_for_publish(definition, engine_name="wf", version=1)


@pytest.mark.parametrize("task_type", ["DO_WHILE", "WAIT"])
def test_non_mvp_loop_and_wait_nodes_are_rejected(task_type):
    definition = {
        "tasks": [
            {
                "name": "unsupported",
                "taskReferenceName": "unsupported",
                "type": task_type,
                "loopCondition": "if ($.loop.iteration < 10) { true } else { false }",
                "loopOver": [
                    {
                        "name": "bklite_notification",
                        "taskReferenceName": "inside",
                        "type": "SIMPLE",
                        "inputParameters": {
                            "notification_type": "EMAIL",
                            "channel_id": 1,
                            "body": "inside",
                        },
                    }
                ],
            }
        ]
    }

    with pytest.raises(DefinitionValidationError, match="不支持的 Conductor 节点类型"):
        prepare_definition_for_publish(definition, engine_name="wf", version=1)


def test_atom_required_inputs_are_enforced_before_publish():
    definition = {
        "tasks": [
            {
                "name": "bklite_notification",
                "taskReferenceName": "notify",
                "type": "SIMPLE",
                "inputParameters": {
                    "channel_id": 1,
                    "recipients": ["ops@example.com"],
                    "title": "巡检完成",
                },
            }
        ]
    }

    with pytest.raises(DefinitionValidationError, match="notify.*body"):
        prepare_definition_for_publish(definition, engine_name="wf", version=1)


def test_atom_literal_inputs_follow_schema_but_conductor_references_remain_allowed():
    invalid = {
        "tasks": [
            {
                "name": "bklite_notification",
                "taskReferenceName": "notify",
                "type": "SIMPLE",
                "inputParameters": {
                    "notification_type": "EMAIL",
                    "channel_id": "not-an-integer",
                    "recipients": ["ops@example.com"],
                    "title": "巡检完成",
                    "body": "正文",
                },
            }
        ]
    }
    dynamic = copy.deepcopy(invalid)
    dynamic["tasks"][0]["inputParameters"]["channel_id"] = "${workflow.input.channel_id}"

    with pytest.raises(DefinitionValidationError, match="notify.*channel_id"):
        prepare_definition_for_publish(invalid, engine_name="wf", version=1)
    assert prepare_definition_for_publish(dynamic, engine_name="wf", version=1)["tasks"][0]["name"] == "bklite_notification"


@pytest.mark.django_db
def test_notification_atom_rejects_email_bound_to_nats_channel():
    from apps.system_mgmt.models import Channel, ChannelChoices

    nats = Channel.objects.create(
        name="告警中心",
        channel_type=ChannelChoices.NATS,
        config={"method_name": "receive_alert_events"},
        description="",
        team=[7],
    )
    definition = {
        "tasks": [
            {
                "name": "bklite_notification",
                "taskReferenceName": "notify",
                "type": "SIMPLE",
                "inputParameters": {
                    "notification_type": "EMAIL",
                    "channel_id": nats.id,
                    "recipients": ["1"],
                    "title": "巡检完成",
                    "body": "正文",
                },
            }
        ]
    }

    with pytest.raises(DefinitionValidationError, match="notify.*channel_id"):
        prepare_definition_for_publish(definition, engine_name="wf", version=1)
