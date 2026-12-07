import shutil
import subprocess

import pytest

from apps.opspilot.services.job_probe_redirection import probe_file_redirect_issue
from apps.opspilot.services.job_read_only_validation import validate_read_only_probe
from apps.opspilot.services.job_service_lifecycle import (
    is_service_discovery_script,
    requested_service_restart,
    service_discovery_diagnostic,
    service_discovery_has_ambiguous_owner,
    service_discovery_observations,
    service_discovery_script,
    service_operation_from_receipt,
)

_ORIGINAL = "在Linux系统上进行重启chronyd服务并自动查看服务运行状态的运维任务。"
_SYSTEMD = "Id=widget.service\nLoadState=loaded\nActiveState=active\nSubState=running\nMainPID=4061"
_SUPERVISOR = "widget                         RUNNING   pid 4061, uptime 0:00:05"


@pytest.mark.parametrize(
    ("requests", "expected"),
    [
        ([_ORIGINAL], "chronyd"),
        (["请重启 widget.service 并检查其运行状态。"], "widget.service"),
        (["Restart the widget service and check its status."], "widget"),
        (["不要重启 widget 并检查状态"], None),
        (["重启 widget 并检查状态，然后清理日志"], None),
        (["重启 widget 和 cache 并检查状态"], None),
        (["重启 `widget; rm /tmp/data` 并检查状态"], None),
        (["systemctl restart widget && systemctl status widget"], None),
        ([_ORIGINAL, "也重启 cache"], None),
    ],
)
def test_only_one_standard_restart_and_status_request_has_typed_intent(requests, expected):
    assert requested_service_restart(requests) == expected


@pytest.fixture
def manager_commands(tmp_path):
    for command, prefix in (("systemctl", "SYSTEMD"), ("supervisorctl", "SUPERVISOR")):
        path = tmp_path / command
        path.write_text(
            f'#!/bin/sh\ncase " $* " in *" restart "*) exit 99;; esac\n'
            f'printf "%s\\n" "${prefix}_OUTPUT"\n'
            f'[ ! "${prefix}_ERROR" ] || printf "%s\\n" "${prefix}_ERROR" >&2\nexit "${prefix}_EXIT"\n',
            encoding="utf-8",
        )
        path.chmod(0o700)
    (tmp_path / "head").symlink_to(shutil.which("head"))

    def invoke(script, *, systemd="", supervisor="", systemd_error="", supervisor_error="", systemd_exit=0, supervisor_exit=0):
        return subprocess.run(
            [shutil.which("bash"), "-c", script],
            env={
                "PATH": str(tmp_path),
                "SYSTEMD_OUTPUT": systemd,
                "SUPERVISOR_OUTPUT": supervisor,
                "SYSTEMD_ERROR": systemd_error,
                "SUPERVISOR_ERROR": supervisor_error,
                "SYSTEMD_EXIT": str(systemd_exit),
                "SUPERVISOR_EXIT": str(supervisor_exit),
            },
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )

    return invoke


def _receipt(output, *, exit_code=0):
    return {
        "task_id": 17,
        "status": "成功",
        "execution_status": "success",
        "targets": [{"name": "测试节点", "ip": "192.0.2.42", "stdout": output, "stderr": "", "exit_code": exit_code}],
    }


@pytest.mark.parametrize(
    ("manager", "query", "other_exit", "expected_operation"),
    [
        ("systemd", _SYSTEMD, 1, "systemctl --no-ask-password restart -- widget.service"),
        ("supervisor", _SUPERVISOR, 1, "supervisorctl restart widget"),
    ],
)
def test_native_evidence_compiles_only_the_identified_manager_and_checks_actual_pid(manager_commands, manager, query, other_exit, expected_operation):
    discovery = service_discovery_script("widget")
    values = {manager: query, ("supervisor_exit" if manager == "systemd" else "systemd_exit"): other_exit}
    found = manager_commands(discovery, **values)
    assert found.returncode == 0
    operation = service_operation_from_receipt("widget", _receipt(found.stdout))
    assert operation is not None
    assert not probe_file_redirect_issue(operation.status_query) and not validate_read_only_probe(operation.status_query)
    action = operation.arguments
    assert action["script_content"] == expected_operation and action["prepare_followup"] is False
    assert action["name"] == "重启 widget 服务并核验状态"
    assert manager_commands(action["transition_probe"], **values).stdout == "4061\n"
    updated = {**values, manager: query.replace("4061", "4090")}
    assert manager_commands(action["transition_probe"], **updated).stdout == "4090\n"
    observed = manager_commands(action["verification_script"], **updated)
    assert observed.returncode == 0
    assert "RUNNING" in observed.stdout and "4090" in observed.stdout


@pytest.mark.parametrize(
    "outputs",
    [
        {"systemd": _SYSTEMD, "supervisor": _SUPERVISOR},
        {"systemd": _SYSTEMD.replace("widget.service", "other.service")},
        {"supervisor": _SUPERVISOR.replace("widget", "group:widget")},
        {"supervisor": _SUPERVISOR.replace("4061", "0")},
        {"supervisor": _SUPERVISOR + "\n" + _SUPERVISOR},
        {"systemd": _SYSTEMD.replace("MainPID=4061", "MainPID=0\nMainPID=4061")},
        {"systemd": _SYSTEMD, "systemd_exit": 1, "supervisor": _SUPERVISOR, "supervisor_exit": 1},
        {},
    ],
)
def test_ambiguous_alias_absent_or_failed_probe_never_produces_an_operation(manager_commands, outputs):
    run = manager_commands(service_discovery_script("widget"), **outputs)
    assert run.returncode == 0
    assert service_operation_from_receipt("widget", _receipt(run.stdout)) is None


def test_discovery_is_compatible_with_the_existing_read_only_guards():
    script = service_discovery_script("widget")
    assert script.strip() != ":"
    assert not probe_file_redirect_issue(script)
    assert not validate_read_only_probe(script)


def test_discovery_receipt_reports_distinct_ambiguous_unproven_and_malformed_causes(manager_commands):
    script = service_discovery_script("widget")
    ambiguous = _receipt(manager_commands(script, systemd=_SYSTEMD, supervisor=_SUPERVISOR).stdout)
    unproven = _receipt(manager_commands(script).stdout)
    malformed = _receipt(unproven["targets"][0]["stdout"].splitlines()[0])
    assert service_discovery_has_ambiguous_owner("widget", ambiguous)
    assert "多个原生管理接口" in service_discovery_diagnostic("widget", ambiguous)
    assert not service_discovery_has_ambiguous_owner("widget", unproven)
    assert "systemctl、supervisorctl" in service_discovery_diagnostic("widget", unproven)
    assert "回执不完整" in service_discovery_diagnostic("widget", malformed)


def test_fixed_discovery_identifies_an_unavailable_interface_and_an_unregistered_object(manager_commands):
    script = service_discovery_script("widget")
    result = manager_commands(
        script,
        systemd_error="System has not been booted with systemd as init system (PID 1). Can't operate.\nFailed to connect to bus: Host is down",
        systemd_exit=1,
        supervisor="widget: ERROR (no such process)",
        supervisor_exit=4,
    )
    receipt = _receipt(result.stdout)
    bus, supervisor = service_discovery_observations("widget", receipt)
    assert bus.status == "unavailable" and bus.query.startswith("systemctl ")
    assert supervisor.status == "not_registered" and supervisor.object_name == "widget"
    assert supervisor.query == "supervisorctl status widget"
    assert "不可用" in service_discovery_diagnostic("widget", receipt) and "未注册" in service_discovery_diagnostic("widget", receipt)
    assert service_operation_from_receipt("widget", receipt) is None


@pytest.mark.parametrize(
    ("systemd", "systemd_exit", "supervisor", "supervisor_exit", "statuses"),
    [
        (
            _SYSTEMD.replace("loaded", "not-found").replace("active\n", "inactive\n").replace("running", "dead").replace("4061", "0"),
            1,
            "widget STOPPED Not started",
            3,
            ("not_registered", "registered"),
        ),
        (
            _SYSTEMD.replace("active\n", "inactive\n").replace("running", "dead").replace("4061", "0"),
            0,
            "other: ERROR (no such process)",
            4,
            ("registered", "unknown"),
        ),
        ("Unit widget.service could not be found.", 1, "widget STOPPED Not started", 3, ("not_registered", "registered")),
        (_SYSTEMD, 124, "widget STOPPED Not started", 3, ("unknown", "registered")),
    ],
)
def test_registered_stopped_objects_are_evidence_but_cannot_authorize_restart(
    manager_commands, systemd, systemd_exit, supervisor, supervisor_exit, statuses
):
    result = manager_commands(
        service_discovery_script("widget"), systemd=systemd, systemd_exit=systemd_exit, supervisor=supervisor, supervisor_exit=supervisor_exit
    )
    receipt = _receipt(result.stdout)
    statuses_found = tuple(observation.status for observation in service_discovery_observations("widget", receipt))
    assert statuses_found == statuses
    assert service_operation_from_receipt("widget", receipt) is None


def test_native_errors_remain_bounded_and_are_never_positive_receipts(manager_commands):
    result = manager_commands(
        service_discovery_script("widget"),
        systemd_error=_SYSTEMD,
        supervisor_error="unix:///tmp/secret-marker.sock refused connection",
        supervisor_exit=1,
    )
    receipt = _receipt(result.stdout)
    systemd, supervisor = service_discovery_observations("widget", receipt)
    assert systemd.status == "unknown" and supervisor.status == "unavailable"
    assert "secret-marker" not in result.stdout and not result.stderr
    assert service_operation_from_receipt("widget", receipt) is None


def test_missing_client_and_oversized_response_never_authorize_restart(manager_commands, tmp_path):
    (tmp_path / "systemctl").unlink()
    result = manager_commands(service_discovery_script("widget"), supervisor=_SUPERVISOR + "\n" + "x" * 6000)
    receipt = _receipt(result.stdout)
    systemd, supervisor = service_discovery_observations("widget", receipt)
    assert systemd.status == "absent" and supervisor.status == "unknown"
    assert service_operation_from_receipt("widget", receipt) is None


def test_legacy_discovery_protocol_is_still_readable():
    receipt = _receipt("OPSPILOT_SERVICE_DISCOVERY_V1\nsystemd unproven\nsupervisor owner widget 4061\nOPSPILOT_SERVICE_DISCOVERY_END\n")
    systemd, supervisor = service_discovery_observations("widget", receipt)
    assert systemd.status == "unknown" and supervisor.status == "owner" and supervisor.pid == 4061
    assert service_operation_from_receipt("widget", receipt).status_query == "supervisorctl status widget"
    script = service_discovery_script("widget")
    assert is_service_discovery_script("widget", script)
    assert not is_service_discovery_script("widget", script + "\nprintf extra")
