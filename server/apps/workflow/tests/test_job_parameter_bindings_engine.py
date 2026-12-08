import os
import subprocess
import sys
import time
from urllib.parse import urlsplit

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.job_mgmt.services.script_execution_runner import ScriptExecutionRunner
from apps.job_mgmt.services.script_params_service import ScriptParamsService
from apps.workflow.atom_packages.bklite_job_execute.runtime.handler import execute
from apps.workflow.management.commands.run_workflow_worker import Command
from apps.workflow.models import AtomExecution, Workflow
from apps.workflow.services.conductor import ConductorClient
from apps.workflow.views import WorkflowViewSet


class LocalJobTarget:
    def __init__(self, script):
        self.script = script

    def resolve(self, source, source_ids):
        assert source == "job_mgmt" and source_ids == ["1"]
        return [
            {
                "id": "manual:1",
                "source": source,
                "source_id": "1",
                "name": "isolated-test-interpreter",
                "ip": "127.0.0.1",
                "operating_system": "linux",
            }
        ]

    def submit(self, *, script_content, script_type, params, **kwargs):
        assert script_content == self.script
        arguments = ScriptParamsService.params_to_string(params)
        source, _ = ScriptExecutionRunner.prepare_script_with_params(script_content, arguments, script_type)
        result = subprocess.run([sys.executable, "-"], input=source, text=True, capture_output=True, timeout=5, check=True)
        self.stdout = result.stdout
        return 1

    def wait(self, *args, **kwargs):
        return {"execution_results": [{"target_key": "1", "status": "success", "stdout": self.stdout}]}


def _post(workflow, user, action, data=None):
    request = APIRequestFactory().post(f"/workflows/{workflow.id}/{action}/", data or {}, format="json")
    request.COOKIES["current_team"] = "7"
    force_authenticate(request, user=user)
    return WorkflowViewSet.as_view({"post": action})(request, pk=workflow.id)


def _run_job(conductor, execution, expected_reference, script):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        task = conductor.poll_task("bklite_job_execute", "job-bindings-verifier")
        if task:
            break
        time.sleep(0.1)
    else:
        pytest.fail("流程引擎未下发作业任务")
    assert task["workflowInstanceId"] == execution["conductor_workflow_id"]
    assert task["referenceTaskName"] == expected_reference
    local_job = LocalJobTarget(script)
    Command._execute_task(
        conductor,
        "job-bindings-verifier",
        "bklite_job_execute",
        task,
        handler=lambda inputs: execute(inputs, gateway=local_job, executor=local_job),
    )
    completed = AtomExecution.objects.get(conductor_task_id=task["taskId"])
    assert completed.status == AtomExecution.Status.COMPLETED, completed.error_message
    return completed.output["data"][0]["result"]


@pytest.mark.django_db(transaction=True)
def test_published_workflow_and_node_debug_run_the_same_script_arguments(mocker):
    engine_url = os.environ.get("WORKFLOW_JOB_BINDINGS_TEST_ENGINE")
    if not engine_url:
        pytest.skip("WORKFLOW_JOB_BINDINGS_TEST_ENGINE must point to a dedicated test Conductor instance")
    assert urlsplit(engine_url).hostname in {"127.0.0.1", "::1"}
    conductor = ConductorClient(base_url=engine_url)
    mocker.patch("apps.workflow.views.ConductorClient", return_value=conductor)

    user = get_user_model().objects.create(username="job-binding-operator", domain="example.com", is_superuser=True)
    message = '告警 内容\n带引号 "x" 和 ${workflow.input.empty}'
    settings = {"messages": ["两 个", ""], "ok": False}
    trigger_inputs = {"message": message, "empty": "", "settings": settings, "team": 99}
    target = ["manual:1"]
    source_script = 'import json, sys\nprint("result=" + json.dumps({"args": sys.argv[1:]}))'
    script = 'import json, sys\nprint("result=" + json.dumps({"args": sys.argv[1:], "script_literal": "${HOME}"}))'
    input_schema = {
        "type": "object",
        "properties": {"message": {"type": "string"}, "empty": {"type": "string"}, "settings": {"type": "object"}, "team": {"type": "integer"}},
    }
    bindings = [
        {"kind": "reference", "expression": "${workflow.input.message}"},
        {"kind": "reference", "expression": "${workflow.input.empty}"},
        {"kind": "reference", "expression": "${upstream.output.summary.succeeded}"},
        {"kind": "reference", "expression": "${workflow.input.settings}"},
        {"kind": "literal", "value": "${workflow.input.message}"},
        {"kind": "reference", "expression": "${workflow.input.team}"},
        {"kind": "reference", "expression": "${workflow.input.message}"},
    ]
    job_inputs = {
        "targets": target,
        "script_type": "python",
        "script_content": script,
        "execution_param_bindings": bindings,
    }
    definition = {
        "tasks": [
            {
                "name": "bklite_job_execute",
                "taskReferenceName": "upstream",
                "type": "SIMPLE",
                "inputParameters": {"targets": target, "script_type": "python", "script_content": source_script, "execution_params": "a b"},
            },
            {"name": "bklite_job_execute", "taskReferenceName": "run_script", "type": "SIMPLE", "inputParameters": job_inputs},
        ]
    }
    workflow = Workflow.objects.create(name="执行参数一致性", team=[7], definition=definition, canvas_metadata={"input_schema": input_schema})
    publish = _post(workflow, user, "publish")
    assert publish.status_code == 200, publish.data

    request = APIRequestFactory().get(f"/workflows/{workflow.id}/launch-plan/")
    request.COOKIES["current_team"] = "7"
    force_authenticate(request, user=user)
    plan = WorkflowViewSet.as_view({"get": "launch_plan"})(request, pk=workflow.id)
    assert plan.status_code == 200, plan.data
    production = _post(workflow, user, "run", {"launch_token": plan.data["launch_token"], "inputs": trigger_inputs})
    assert production.status_code == 201, production.data
    assert _run_job(conductor, production.data, "upstream", source_script) == {"args": ["a", "b"]}
    production_result = _run_job(conductor, production.data, "run_script", script)

    debug = _post(
        workflow,
        user,
        "debug",
        {
            "task_reference": "run_script",
            "confirmed": True,
            "inputs": {key: value for key, value in trigger_inputs.items() if key != "team"},
            "node_inputs": {
                **job_inputs,
                "execution_param_bindings": [*bindings[:2], {"kind": "literal", "value": 1}, *bindings[3:]],
            },
        },
    )
    assert debug.status_code == 201, debug.data
    debug_result = _run_job(conductor, debug.data, "run_script", script)

    expected = {
        "args": [message, "", "1", '{"messages":["两 个",""],"ok":false}', "${workflow.input.message}", "7", message],
        "script_literal": "${HOME}",
    }
    assert production_result == debug_result == expected
