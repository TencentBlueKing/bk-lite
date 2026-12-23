import pytest
from django.utils import timezone

from apps.workflow.models import Workflow, WorkflowExecution, WorkflowVersion
from apps.workflow.services.atoms import ATOM_CATALOG
from apps.workflow.services.conductor import ConductorRejected, ConductorUnavailable, ExecutionStartUnknown
from apps.workflow.services.data_contracts import (
    redact_sensitive_inputs,
    resolve_secret_envelopes,
    validate_and_compile_workflow_data_contract,
    validate_job_execution_param_bindings,
)
from apps.workflow.services.definitions import DefinitionValidationError, validate_workflow_inputs
from apps.workflow.services.runtime import reconcile_unknown_execution, start_debug_execution, start_execution

CATALOG = {
    "source": {
        "input_schema": {"type": "object", "properties": {}},
        "output_schema": {
            "type": "object",
            "properties": {"count": {"type": "integer"}, "token": {"type": "string", "sensitive": True}},
        },
    },
    "sink": {
        "input_schema": {
            "type": "object",
            "properties": {
                "value": {"type": "number"},
                "label": {"type": "string"},
                "secret": {"type": "string", "secretCompatible": True},
            },
        },
        "output_schema": {"type": "object", "properties": {"result": {"type": "number"}}},
    },
}


def contract():
    return {
        "version": 1,
        "systemContextVersion": 1,
        "inputs": [
            {
                "parameterId": "input:service",
                "key": "service",
                "name": "服务",
                "schema": {"type": "string"},
                "required": True,
                "group": "basic",
                "order": 0,
                "sensitive": False,
            },
            {
                "parameterId": "input:api_token",
                "key": "api_token",
                "name": "Token",
                "schema": {"type": "string"},
                "required": True,
                "group": "advanced",
                "order": 1,
                "sensitive": True,
            },
        ],
        "constants": [],
        "outputs": [],
    }


def definition(sink_inputs):
    return {
        "tasks": [
            {"name": "source", "taskReferenceName": "source_1", "type": "SIMPLE", "inputParameters": {}},
            {"name": "sink", "taskReferenceName": "sink_1", "type": "SIMPLE", "inputParameters": sink_inputs},
        ]
    }


def test_compiles_trigger_input_index_and_accepts_integer_to_number_reference():
    data_contract = contract()
    compiled, metadata = validate_and_compile_workflow_data_contract(
        definition({"value": "${source_1.output.count}", "label": "${system.execution_id}"}),
        {"data_contract": data_contract},
        atom_catalog=CATALOG,
        strict=True,
    )

    assert metadata["input_schema"]["required"] == ["service", "api_token"]
    assert compiled["variables"] == {}
    assert compiled["outputParameters"] == {}
    assert compiled["tasks"][1]["inputParameters"]["label"] == "${workflow.input.__system.execution_id}"


def test_compiled_system_context_reference_can_be_published():
    compiled, _ = validate_and_compile_workflow_data_contract(
        definition({"label": "${workflow.input.__system.actor_name}"}),
        {"data_contract": contract()},
        atom_catalog=CATALOG,
        strict=True,
    )

    assert compiled["tasks"][1]["inputParameters"]["label"] == "${workflow.input.__system.actor_name}"

    with pytest.raises(DefinitionValidationError, match="数据引用不存在"):
        validate_and_compile_workflow_data_contract(
            definition({"label": "${workflow.input.__system.missing}"}),
            {"data_contract": contract()},
            atom_catalog=CATALOG,
            strict=True,
        )


def test_string_fields_accept_object_reference_for_text_coercion():
    validate_and_compile_workflow_data_contract(
        definition({"label": "${source_1.output}", "value": "${source_1.output.count}"}),
        {"data_contract": contract()},
        atom_catalog=CATALOG,
        strict=True,
    )

    with pytest.raises(DefinitionValidationError, match="不能绑定到 number"):
        validate_and_compile_workflow_data_contract(
            definition({"value": "${source_1.output}"}),
            {"data_contract": contract()},
            atom_catalog=CATALOG,
            strict=True,
        )


def job_param_definition(*bindings):
    return {
        "tasks": [
            {"name": "source", "taskReferenceName": "source_1", "type": "SIMPLE", "inputParameters": {}},
            {
                "name": "bklite_job_execute",
                "taskReferenceName": "job",
                "type": "SIMPLE",
                "inputParameters": {
                    "targets": ["node:demo"],
                    "script_type": "shell",
                    "script_content": 'printf "%s" "${HOME}" "${system.execution_id}"',
                    "execution_params": "legacy $${missing.output.message}",
                    "execution_param_bindings": list(bindings),
                },
            },
        ],
    }


def test_compiles_job_bindings_without_scanning_literal_script_or_values():
    candidate = job_param_definition(
        {"kind": "literal", "value": {"example": "${system.execution_id}"}},
        {"kind": "reference", "expression": "${workflow.input.service}"},
        {"kind": "reference", "expression": "${source_1.output.count}"},
    )
    atom_catalog = {**CATALOG, "bklite_job_execute": ATOM_CATALOG["bklite_job_execute"]}

    compiled, _ = validate_and_compile_workflow_data_contract(candidate, {"data_contract": contract()}, atom_catalog=atom_catalog, strict=True)

    assert compiled["tasks"][1]["inputParameters"] == candidate["tasks"][1]["inputParameters"]


def test_job_bindings_validate_legacy_metadata_and_single_node_debug_draft():
    atom_catalog = {**CATALOG, "bklite_job_execute": ATOM_CATALOG["bklite_job_execute"]}
    metadata = {"input_schema": {"type": "object", "properties": {"message": {"type": "string"}, "token": {"type": "string", "sensitive": True}}}}
    allowed = job_param_definition({"kind": "reference", "expression": "${workflow.input.message}"})
    validate_and_compile_workflow_data_contract(allowed, metadata, atom_catalog=atom_catalog, strict=True)

    sensitive = job_param_definition({"kind": "reference", "expression": "${workflow.input.token}"})
    with pytest.raises(DefinitionValidationError, match="敏感值"):
        validate_and_compile_workflow_data_contract(sensitive, metadata, atom_catalog=atom_catalog, strict=True)
    with pytest.raises(DefinitionValidationError, match="敏感值"):
        validate_job_execution_param_bindings(sensitive, metadata, atom_catalog, task_reference="job")

    unreachable = job_param_definition({"kind": "reference", "expression": "${source_1.output.count}"})
    unreachable["tasks"].reverse()
    with pytest.raises(DefinitionValidationError, match="不保证可用"):
        validate_job_execution_param_bindings(unreachable, metadata, atom_catalog, task_reference="job")


def test_job_binding_respects_sensitivity_declared_only_by_a_trigger():
    candidate = job_param_definition({"kind": "reference", "expression": "${workflow.input.service}"})
    atom_catalog = {**CATALOG, "bklite_job_execute": ATOM_CATALOG["bklite_job_execute"]}
    metadata = {
        "data_contract": contract(),
        "trigger_nodes": [{"input_schema": {"type": "object", "properties": {"service": {"type": "string", "sensitive": True}}}}],
    }

    with pytest.raises(DefinitionValidationError, match="敏感值"):
        validate_and_compile_workflow_data_contract(candidate, metadata, atom_catalog=atom_catalog, strict=True)


@pytest.mark.parametrize("path", ["*", "['token']", ".token"])
def test_job_binding_rejects_extended_paths_even_with_additional_properties(path):
    atom_catalog = {
        "source": {
            "output_schema": {
                "type": "object",
                "properties": {"token": {"type": "string", "sensitive": True}},
                "additionalProperties": {"type": "string"},
            }
        },
        "bklite_job_execute": ATOM_CATALOG["bklite_job_execute"],
    }
    metadata = {"data_contract": contract()}
    ordinary = job_param_definition({"kind": "reference", "expression": "${source_1.output.普通-label}"})
    validate_and_compile_workflow_data_contract(ordinary, metadata, atom_catalog=atom_catalog, strict=True)

    extended = job_param_definition({"kind": "reference", "expression": "${source_1.output." + path + "}"})
    with pytest.raises(DefinitionValidationError, match="execution_param_bindings"):
        validate_and_compile_workflow_data_contract(extended, metadata, atom_catalog=atom_catalog, strict=True)


@pytest.mark.parametrize("path", ["output", "output.secret_data", "output.secret_data.description"])
def test_job_bindings_refuse_sensitive_output_ancestors_and_descendants(path):
    source = {
        "output_schema": {
            "type": "object",
            "properties": {
                "secret_data": {"type": "object", "sensitive": True, "properties": {"description": {"type": "string"}}},
            },
        },
    }
    atom_catalog = {"source": source, "bklite_job_execute": ATOM_CATALOG["bklite_job_execute"]}
    candidate = job_param_definition({"kind": "reference", "expression": "${source_1." + path + "}"})

    with pytest.raises(DefinitionValidationError, match="敏感值"):
        validate_and_compile_workflow_data_contract(candidate, {"data_contract": contract()}, atom_catalog=atom_catalog, strict=True)


def test_draft_keeps_broken_reference_but_strict_validation_blocks_it():
    broken = definition({"value": "${missing.output.value}"})
    validate_and_compile_workflow_data_contract(broken, {"data_contract": contract()}, atom_catalog=CATALOG, strict=False)

    with pytest.raises(DefinitionValidationError, match="数据引用不存在"):
        validate_and_compile_workflow_data_contract(broken, {"data_contract": contract()}, atom_catalog=CATALOG, strict=True)


def test_branch_output_is_not_available_after_branch_controller():
    candidate = {
        "tasks": [
            {
                "name": "switch",
                "taskReferenceName": "switch_1",
                "type": "SWITCH",
                "decisionCases": {"yes": [{"name": "source", "taskReferenceName": "branch_source", "type": "SIMPLE", "inputParameters": {}}]},
            },
            {"name": "sink", "taskReferenceName": "sink_1", "type": "SIMPLE", "inputParameters": {"value": "${branch_source.output.count}"}},
        ]
    }
    with pytest.raises(DefinitionValidationError, match="当前路径不保证可用"):
        validate_and_compile_workflow_data_contract(candidate, {"data_contract": contract()}, atom_catalog=CATALOG, strict=True)


def test_condition_references_and_operator_types_are_validated():
    candidate = {
        "tasks": [
            {"name": "source", "taskReferenceName": "source_1", "type": "SIMPLE", "inputParameters": {}},
            {
                "name": "condition",
                "taskReferenceName": "condition_1",
                "type": "SWITCH",
                "inputParameters": {"left_0": "${source_1.output.count}", "right_0": 80},
                "evaluatorType": "javascript",
                "expression": "($.left_0 >= $.right_0) ? 'true' : 'false'",
                "decisionCases": {"true": [], "false": []},
            },
        ]
    }
    validate_and_compile_workflow_data_contract(
        candidate,
        {"data_contract": contract()},
        atom_catalog=CATALOG,
        strict=True,
    )

    candidate["tasks"][1]["inputParameters"]["left_0"] = "${missing.output.count}"
    with pytest.raises(DefinitionValidationError, match="数据引用不存在"):
        validate_and_compile_workflow_data_contract(
            candidate,
            {"data_contract": contract()},
            atom_catalog=CATALOG,
            strict=True,
        )


def test_condition_rejects_numeric_operator_for_string_reference():
    candidate = {
        "tasks": [
            {
                "name": "condition",
                "taskReferenceName": "condition_1",
                "type": "SWITCH",
                "inputParameters": {"left_0": "${workflow.input.service}", "right_0": "z"},
                "evaluatorType": "javascript",
                "expression": "($.left_0 > $.right_0) ? 'true' : 'false'",
                "decisionCases": {"true": [], "false": []},
            }
        ]
    }
    with pytest.raises(DefinitionValidationError, match="数值类型"):
        validate_and_compile_workflow_data_contract(
            candidate,
            {"data_contract": contract()},
            atom_catalog=CATALOG,
            strict=True,
        )


@pytest.mark.parametrize(
    "expression",
    [
        "($.left_0.indexOf($.right_0) < 0) ? 'true' : 'false'",
        "($.left_0.indexOf($.right_0) == 0) ? 'true' : 'false'",
        "($.left_0.slice($.left_0.length - $.right_0.length) == $.right_0) ? 'true' : 'false'",
    ],
)
def test_condition_accepts_migrated_string_operators(expression):
    candidate = {
        "tasks": [
            {
                "name": "condition",
                "taskReferenceName": "condition_1",
                "type": "SWITCH",
                "inputParameters": {"left_0": "${workflow.input.service}", "right_0": "ops"},
                "evaluatorType": "javascript",
                "expression": expression,
                "decisionCases": {"true": [], "false": []},
            }
        ]
    }

    validate_and_compile_workflow_data_contract(
        candidate,
        {"data_contract": contract()},
        atom_catalog=CATALOG,
        strict=True,
    )


def test_sensitive_reference_requires_secret_compatible_and_cannot_be_templated():
    valid = definition({"secret": "${workflow.input.api_token}"})
    validate_and_compile_workflow_data_contract(valid, {"data_contract": contract()}, atom_catalog=CATALOG, strict=True)

    invalid = definition({"label": "token=${workflow.input.api_token}"})
    with pytest.raises(DefinitionValidationError, match="文本模板不能使用敏感值"):
        validate_and_compile_workflow_data_contract(invalid, {"data_contract": contract()}, atom_catalog=CATALOG, strict=True)

    control_flow = {
        "tasks": [
            {
                "name": "condition",
                "taskReferenceName": "condition_1",
                "type": "SWITCH",
                "inputParameters": {"switchCaseValue": "${workflow.input.api_token}"},
                "decisionCases": {"yes": []},
            }
        ]
    }
    with pytest.raises(DefinitionValidationError, match="敏感值不能用于控制流"):
        validate_and_compile_workflow_data_contract(
            control_flow,
            {"data_contract": contract()},
            atom_catalog=CATALOG,
            strict=True,
        )


def test_sensitive_input_is_redacted_without_mutating_other_values():
    result = redact_sensitive_inputs(
        {"service": "billing", "api_token": "secret-value", "__system": {"execution_id": "e-1"}},
        {"data_contract": contract()},
    )
    assert result == {"service": "billing", "api_token": "***", "__system": {"execution_id": "e-1"}}


def test_runtime_input_uses_declared_literal_default_without_treating_empty_as_missing():
    schema = {
        "type": "object",
        "properties": {"region": {"type": "string", "default": "cn"}, "label": {"type": "string", "default": "fallback"}},
        "required": ["region"],
        "additionalProperties": False,
    }

    assert validate_workflow_inputs({"label": ""}, schema) == {"region": "cn", "label": ""}


def test_legacy_constants_and_outputs_are_rejected():
    data_contract = contract()
    data_contract["constants"] = [{"parameterId": "constant:limit", "key": "limit", "name": "限制", "schema": {"type": "integer"}, "value": 10}]

    with pytest.raises(DefinitionValidationError, match="设置数据和对应的 Return"):
        validate_and_compile_workflow_data_contract(
            definition({"value": 1}),
            {"data_contract": data_contract},
            atom_catalog=CATALOG,
            strict=True,
        )


@pytest.mark.django_db
def test_runtime_persists_redacted_sensitive_input_and_sends_encrypted_envelope_to_engine(mocker):
    metadata = {"data_contract": contract()}
    workflow = Workflow.objects.create(
        name="敏感输入流程",
        team=[7],
        definition=definition({"secret": "${workflow.input.api_token}"}),
        current_version=1,
        status=Workflow.Status.PUBLISHED,
        enabled=True,
    )
    WorkflowVersion.objects.create(
        workflow=workflow,
        version=1,
        definition=workflow.definition,
        canvas_metadata=metadata,
    )
    conductor = mocker.Mock()
    conductor.start_workflow.return_value = "conductor-sensitive-1"

    execution = start_execution(
        workflow,
        inputs={"service": "billing", "api_token": "secret-value"},
        started_by="alice",
        domain="example.com",
        client=conductor,
    )

    assert execution.input["api_token"] == "***"
    conductor_token = conductor.start_workflow.call_args.kwargs["inputs"]["api_token"]
    assert conductor_token != "secret-value"
    assert resolve_secret_envelopes(conductor_token) == "secret-value"
    assert execution.input["__system"]["workflow_id"] == str(workflow.pk)


@pytest.mark.django_db
def test_runtime_seals_entry_only_sensitive_field_absent_from_shared_contract(mocker):
    metadata = {
        "data_contract": {
            "version": 1,
            "systemContextVersion": 1,
            "inputs": [{"key": "service", "sensitive": False}],
            "constants": [],
            "outputs": [],
        },
        "trigger_nodes": [
            {
                "id": "trigger_form",
                "trigger_type": "FORM",
                "input_schema": {"type": "object", "properties": {"service": {"type": "string"}}},
            },
            {
                "id": "trigger_webhook",
                "trigger_type": "WEBHOOK",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "service": {"type": "string"},
                        "webhook_secret": {"type": "string", "sensitive": True},
                    },
                },
            },
        ],
    }
    workflow = Workflow.objects.create(
        name="入口独有敏感字段",
        team=[7],
        definition={"tasks": []},
        current_version=1,
        status=Workflow.Status.PUBLISHED,
        enabled=True,
    )
    WorkflowVersion.objects.create(workflow=workflow, version=1, definition={"tasks": []}, canvas_metadata=metadata)
    conductor = mocker.Mock()
    conductor.start_workflow.return_value = "conductor-entry-secret"

    execution = start_execution(
        workflow,
        inputs={"service": "billing", "webhook_secret": "entry-secret"},
        started_by="alice",
        domain="example.com",
        client=conductor,
        entry_input_schema=metadata["trigger_nodes"][1]["input_schema"],
    )

    assert execution.input["webhook_secret"] == "***"
    assert "entry-secret" not in str(execution.input)
    sealed = conductor.start_workflow.call_args.kwargs["inputs"]["webhook_secret"]
    assert resolve_secret_envelopes(sealed) == "entry-secret"


@pytest.mark.django_db
def test_start_marks_unknown_instead_of_failed_when_conductor_response_is_lost(mocker):
    metadata = {"data_contract": contract()}
    workflow = Workflow.objects.create(
        name="启动回执未知",
        team=[7],
        definition={"tasks": []},
        current_version=1,
        status=Workflow.Status.PUBLISHED,
        enabled=True,
    )
    WorkflowVersion.objects.create(workflow=workflow, version=1, definition={"tasks": []}, canvas_metadata=metadata)
    conductor = mocker.Mock()
    conductor.start_workflow.side_effect = ConductorUnavailable("timeout after accept")

    with pytest.raises(ExecutionStartUnknown):
        start_execution(
            workflow,
            inputs={"service": "billing", "api_token": "secret-value"},
            started_by="alice",
            domain="example.com",
            client=conductor,
        )

    execution = WorkflowExecution.objects.get(workflow=workflow)
    assert execution.status == WorkflowExecution.Status.UNKNOWN
    assert execution.conductor_workflow_id is None
    assert execution.failed_stage == "conductor_start"
    assert execution.finished_at is None


def _published_engine_workflow(*, engine_name: str, definition: dict):
    workflow = Workflow.objects.create(
        name=engine_name,
        team=[7],
        engine_name=engine_name,
        definition=definition,
        current_version=1,
        status=Workflow.Status.PUBLISHED,
        enabled=True,
    )
    WorkflowVersion.objects.create(workflow=workflow, version=1, definition=definition, canvas_metadata={})
    return workflow


@pytest.mark.django_db
@pytest.mark.parametrize("response_lost", [False, True])
def test_late_start_response_preserves_reconciled_execution(mocker, response_lost):
    from apps.workflow.services.executions import sync_active_executions

    workflow = _published_engine_workflow(engine_name="engine-reconciled", definition={"tasks": []})
    conductor = mocker.Mock()
    conductor.find_workflow_ids_by_correlation_id.return_value = ["engine-1"]
    conductor.get_execution.return_value = {"status": "COMPLETED", "output": {"final": True}}

    def reconcile_before_reply(*args, **kwargs):
        assert sync_active_executions(client=conductor)["synchronized"] == 1
        if response_lost:
            raise ConductorUnavailable("timeout after accept")
        return "engine-1"

    conductor.start_workflow.side_effect = reconcile_before_reply
    execution = start_execution(workflow, inputs={}, started_by="alice", domain="example.com", client=conductor)
    assert execution.status == WorkflowExecution.Status.SUCCEEDED
    execution.refresh_from_db()
    assert execution.status == WorkflowExecution.Status.SUCCEEDED
    assert execution.conductor_workflow_id == "engine-1"
    assert execution.output == {"final": True}
    assert execution.input["execution_id"] == str(execution.pk)
    conductor.start_workflow.assert_called_once()


@pytest.mark.django_db
def test_missing_engine_definition_is_registered_before_start(mocker):
    definition = {"name": "engine-missing", "version": 1, "tasks": []}
    workflow = _published_engine_workflow(engine_name="engine-missing", definition=definition)
    conductor = mocker.Mock()
    conductor.get_workflow_definition.return_value = None
    conductor.start_workflow.return_value = "conductor-registered"

    execution = start_execution(
        workflow,
        inputs={},
        started_by="alice",
        domain="example.com",
        client=conductor,
    )

    assert execution.status == WorkflowExecution.Status.RUNNING
    assert execution.conductor_workflow_id == "conductor-registered"
    conductor.register_task_definitions.assert_called_once()
    conductor.register_workflow.assert_called_once_with(definition)
    conductor.get_workflow_definition.assert_called_once_with("engine-missing", 1)


@pytest.mark.django_db
def test_repeat_launch_does_not_restart_when_unknown_reconcile_is_empty(mocker):
    definition = {"name": "engine-retry", "version": 1, "tasks": []}
    workflow = _published_engine_workflow(engine_name="engine-retry", definition=definition)
    conductor = mocker.Mock()
    conductor.get_workflow_definition.return_value = None
    conductor.find_workflow_ids_by_correlation_id.return_value = []
    conductor.start_workflow.side_effect = ConductorUnavailable("timeout after accept")

    with pytest.raises(ExecutionStartUnknown):
        start_execution(
            workflow,
            inputs={},
            started_by="alice",
            domain="example.com",
            client=conductor,
            launch_token_hash="launch-token-retry",
        )

    with pytest.raises(ExecutionStartUnknown):
        start_execution(
            workflow,
            inputs={},
            started_by="alice",
            domain="example.com",
            client=conductor,
            launch_token_hash="launch-token-retry",
        )

    execution = WorkflowExecution.objects.get(workflow=workflow)
    assert execution.status == WorkflowExecution.Status.UNKNOWN
    assert execution.conductor_workflow_id in (None, "")
    assert conductor.start_workflow.call_count == 1
    conductor.find_workflow_ids_by_correlation_id.assert_called()


@pytest.mark.django_db
def test_start_marks_failed_when_conductor_clearly_rejects(mocker):
    definition = {"name": "engine-reject", "version": 1, "tasks": []}
    workflow = _published_engine_workflow(engine_name="engine-reject", definition=definition)
    conductor = mocker.Mock()
    conductor.get_workflow_definition.return_value = definition
    conductor.start_workflow.side_effect = ConductorRejected("Conductor 明确拒绝了请求")

    with pytest.raises(ConductorRejected):
        start_execution(
            workflow,
            inputs={},
            started_by="alice",
            domain="example.com",
            client=conductor,
        )

    execution = WorkflowExecution.objects.get(workflow=workflow)
    assert execution.status == WorkflowExecution.Status.FAILED
    assert execution.failed_stage == "conductor_start"
    assert execution.finished_at is not None
    assert execution.conductor_workflow_id in (None, "")


@pytest.mark.django_db(transaction=True)
def test_debug_start_keeps_local_identity_when_conductor_unavailable(mocker):
    definition = {
        "tasks": [
            {
                "name": "bklite_http",
                "taskReferenceName": "http_1",
                "type": "SIMPLE",
                "inputParameters": {"url": "http://127.0.0.1/health", "method": "GET"},
            }
        ]
    }
    workflow = Workflow.objects.create(
        name="调试保留身份",
        team=[7],
        definition=definition,
        status=Workflow.Status.PUBLISHED,
        enabled=True,
    )
    mocker.patch(
        "apps.workflow.services.runtime.available_atom_catalog",
        return_value={
            "bklite_http": {
                "key": "bklite_http",
                "built_in": True,
                "source_type": "BUILTIN",
                "input_schema": {"type": "object", "properties": {}},
                "output_schema": {"type": "object", "properties": {}},
            }
        },
    )
    mocker.patch(
        "apps.workflow.services.atoms.TASK_DEFINITIONS",
        [{"name": "bklite_http", "timeoutSeconds": 30}],
    )
    conductor = mocker.Mock()
    conductor.start_workflow.side_effect = ConductorUnavailable("timeout after accept")

    with pytest.raises(ExecutionStartUnknown):
        start_debug_execution(
            workflow,
            inputs={},
            started_by="alice",
            domain="example.com",
            client=conductor,
            definition_override=definition,
        )

    execution = WorkflowExecution.objects.get(workflow=workflow)
    assert execution.mode == WorkflowExecution.Mode.DEBUG
    assert execution.status == WorkflowExecution.Status.UNKNOWN
    assert execution.failed_stage == "conductor_start"
    assert execution.conductor_workflow_id in (None, "")
    conductor.register_workflow.assert_called_once()
    conductor.start_workflow.assert_called_once()


@pytest.mark.django_db
def test_reconcile_unknown_execution_attaches_recovered_engine_id(mocker):
    workflow = Workflow.objects.create(
        name="对账恢复",
        team=[7],
        definition={"tasks": []},
        current_version=1,
        status=Workflow.Status.PUBLISHED,
        enabled=True,
    )
    execution = WorkflowExecution.objects.create(
        workflow=workflow,
        workflow_version=1,
        team=[7],
        status=WorkflowExecution.Status.UNKNOWN,
        failed_stage="conductor_start",
        reconcile_attempts=3,
        reconcile_next_at=timezone.now(),
    )
    conductor = mocker.Mock()
    conductor.find_workflow_ids_by_correlation_id.return_value = ["recovered-engine-1"]

    recovered = reconcile_unknown_execution(execution, client=conductor)

    assert recovered.status == WorkflowExecution.Status.RUNNING
    assert recovered.conductor_workflow_id == "recovered-engine-1"
    assert recovered.reconcile_attempts == 0
    assert recovered.reconcile_next_at is None
    conductor.find_workflow_ids_by_correlation_id.assert_called_once_with(str(execution.id))


@pytest.mark.django_db
def test_reconcile_queued_execution_attaches_recovered_engine_id(mocker):
    workflow = Workflow.objects.create(
        name="QUEUED 对账恢复",
        team=[7],
        definition={"tasks": []},
        current_version=1,
        status=Workflow.Status.PUBLISHED,
        enabled=True,
    )
    execution = WorkflowExecution.objects.create(
        workflow=workflow,
        workflow_version=1,
        team=[7],
        status=WorkflowExecution.Status.QUEUED,
    )
    conductor = mocker.Mock()
    conductor.find_workflow_ids_by_correlation_id.return_value = ["recovered-queued-engine"]

    recovered = reconcile_unknown_execution(execution, client=conductor)

    assert recovered.status == WorkflowExecution.Status.RUNNING
    assert recovered.conductor_workflow_id == "recovered-queued-engine"


@pytest.mark.django_db
def test_reconcile_empty_schedules_backoff_unless_disabled(mocker):
    workflow = Workflow.objects.create(
        name="对账退避",
        team=[7],
        definition={"tasks": []},
        current_version=1,
        status=Workflow.Status.PUBLISHED,
        enabled=True,
    )
    execution = WorkflowExecution.objects.create(
        workflow=workflow,
        workflow_version=1,
        team=[7],
        status=WorkflowExecution.Status.UNKNOWN,
        failed_stage="conductor_start",
    )
    conductor = mocker.Mock()
    conductor.find_workflow_ids_by_correlation_id.return_value = []

    pending = reconcile_unknown_execution(execution, client=conductor)

    assert pending.status == WorkflowExecution.Status.UNKNOWN
    assert pending.conductor_workflow_id in (None, "")
    assert pending.reconcile_attempts == 1
    assert pending.reconcile_next_at is not None
    assert pending.reconcile_next_at > timezone.now()

    launch_path = reconcile_unknown_execution(
        WorkflowExecution.objects.create(
            workflow=workflow,
            workflow_version=1,
            team=[7],
            status=WorkflowExecution.Status.QUEUED,
        ),
        client=conductor,
        schedule_backoff=False,
    )
    assert launch_path.reconcile_attempts == 0
    assert launch_path.reconcile_next_at is None


@pytest.mark.django_db
def test_runtime_does_not_persist_execution_when_sensitive_seal_fails(mocker):
    metadata = {"data_contract": contract()}
    workflow = Workflow.objects.create(
        name="加密失败不落库",
        team=[7],
        definition={"tasks": []},
        current_version=1,
        status=Workflow.Status.PUBLISHED,
        enabled=True,
    )
    WorkflowVersion.objects.create(workflow=workflow, version=1, definition={"tasks": []}, canvas_metadata=metadata)
    mocker.patch(
        "apps.workflow.services.data_contracts.EncryptMixin.get_cipher_suite",
        side_effect=RuntimeError("cipher unavailable"),
    )

    with pytest.raises(RuntimeError, match="cipher unavailable"):
        start_execution(
            workflow,
            inputs={"service": "billing", "api_token": "secret-value"},
            started_by="alice",
            domain="example.com",
            client=mocker.Mock(),
        )

    assert WorkflowExecution.objects.filter(workflow=workflow).count() == 0
