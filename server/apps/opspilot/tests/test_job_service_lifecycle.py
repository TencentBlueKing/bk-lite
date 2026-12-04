import shutil
import subprocess

import pytest

from apps.opspilot.services.job_probe_redirection import probe_file_redirect_issue
from apps.opspilot.services.job_read_only_validation import validate_read_only_probe
from apps.opspilot.services.job_service_lifecycle import (
    requested_service_restart,
    service_discovery_diagnostic,
    service_discovery_has_ambiguous_owner,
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
            f'#!/bin/sh\ncase " $* " in *" restart "*) exit 99;; esac\nprintf "%s\\n" "${prefix}_OUTPUT"\nexit "${prefix}_EXIT"\n',
            encoding="utf-8",
        )
        path.chmod(0o700)
    (tmp_path / "head").symlink_to(shutil.which("head"))

    def invoke(script, *, systemd="", supervisor="", systemd_exit=0, supervisor_exit=0):
        return subprocess.run(
            [shutil.which("bash"), "-c", script],
            env={
                "PATH": str(tmp_path),
                "SYSTEMD_OUTPUT": systemd,
                "SUPERVISOR_OUTPUT": supervisor,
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
