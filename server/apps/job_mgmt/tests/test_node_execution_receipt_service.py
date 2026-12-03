import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from apps.job_mgmt.constants import ExecutionStatus, ScriptType, TargetSource
from apps.job_mgmt.services.script_execution_runner import ScriptExecutionRunner
from apps.rpc.executor import Executor
from nats_client.exceptions import NatsClientException


@pytest.mark.parametrize(
    ("envelope", "status", "exit_code", "output"),
    [
        ({"success": True, "result": "ok"}, ExecutionStatus.SUCCESS, 0, "ok"),
        ({"success": True, "result": {"stdout": "structured", "exit_code": 0}}, ExecutionStatus.SUCCESS, 0, "structured"),
        (
            {"success": False, "code": "execution_failure", "error": "Command execution failed with exit code 7: exit status 7", "result": "details"},
            ExecutionStatus.FAILED,
            7,
            "details",
        ),
        (
            {"success": False, "error": "Command execution failed with exit code 8: exit status 8", "result": "older node"},
            ExecutionStatus.FAILED,
            8,
            "older node",
        ),
        (
            {"success": False, "code": "execution_failure", "exit_code": 17, "error": "process failed", "result": "details"},
            ExecutionStatus.FAILED,
            17,
            "details",
        ),
        (
            {"success": False, "code": "timeout", "error": "Command timed out", "result": "partial"},
            ExecutionStatus.TIMEOUT,
            None,
            "partial",
        ),
        (
            {
                "success": False,
                "code": "dependency_failure",
                "error": "runtime unavailable",
                "result": "Command execution failed with exit code 7: exit status 7",
            },
            ExecutionStatus.FAILED,
            None,
            "Command execution failed with exit code 7: exit status 7",
        ),
    ],
)
def test_node_job_keeps_executor_outcome_without_deriving_exit_from_output(mocker, envelope, status, exit_code, output):
    connection = AsyncMock()
    connection.request.return_value = SimpleNamespace(data=json.dumps(envelope).encode())
    mocker.patch("nats_client.clients.get_nc_client", AsyncMock(return_value=connection))
    mocker.patch.object(ScriptExecutionRunner, "is_cancelled", return_value=False)
    result = ScriptExecutionRunner(99).execute_script_on_target({"node_id": "n1"}, TargetSource.NODE_MGMT, "echo test", ScriptType.SHELL, 60, 99)
    assert result["status"] == status
    assert result["exit_code"] == exit_code
    assert result["stdout"] == output
    if status == ExecutionStatus.SUCCESS:
        assert result["stderr"] == ""
    else:
        assert envelope["error"] in result["stderr"]


def test_default_node_stream_caller_still_receives_rpc_errors(mocker):
    connection = AsyncMock()
    connection.request.return_value = SimpleNamespace(data=b'{"success":false,"error":"runtime unavailable"}')
    mocker.patch("nats_client.clients.get_nc_client", AsyncMock(return_value=connection))
    with pytest.raises(NatsClientException, match="runtime unavailable"):
        Executor("node-1").execute_local_stream("echo test")


def test_failed_node_receipt_preserves_rpc_redaction(mocker):
    connection = AsyncMock()
    wire = {"success": False, "error": "failed: password=secret-marker", "result": "diagnostic: passphrase=secret-marker"}
    connection.request.return_value = SimpleNamespace(data=json.dumps(wire).encode())
    mocker.patch("nats_client.clients.get_nc_client", AsyncMock(return_value=connection))
    result = Executor("node-1").execute_local_stream("echo test", with_status=True)
    assert result["stdout"] == "diagnostic: passphrase=***"
    assert result["stderr"] == "failed: password=***"


@pytest.mark.parametrize(
    "envelope",
    [{"success": "false", "error": "node unavailable"}, {"result": "untrusted"}, {"success": True, "exit_code": "7"}],
)
def test_invalid_node_execution_receipt_cannot_report_success(mocker, envelope):
    connection = AsyncMock()
    connection.request.return_value = SimpleNamespace(data=json.dumps(envelope).encode())
    mocker.patch("nats_client.clients.get_nc_client", AsyncMock(return_value=connection))
    mocker.patch.object(ScriptExecutionRunner, "is_cancelled", return_value=False)
    result = ScriptExecutionRunner(99).execute_script_on_target({"node_id": "n1"}, TargetSource.NODE_MGMT, "echo test", ScriptType.SHELL, 60, 99)
    assert result["status"] == ExecutionStatus.FAILED
    assert result["exit_code"] is None
    assert "执行器回执" in result["error_message"]
