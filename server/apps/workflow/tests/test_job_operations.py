import json
from base64 import b64encode

import pytest

from apps.workflow.atom_packages.bklite_file_distribute.runtime.handler import execute as execute_file_distribute_atom
from apps.workflow.atom_packages.bklite_job_execute.runtime.handler import execute as execute_job_atom
from apps.workflow.services.job_operations import execute_custom_script, execute_file_distribute


class FakeExecutor:
    def __init__(self, details):
        self.details = details
        self.submissions = []
        self._wait_results = dict(details) if isinstance(details, dict) else {}

    def submit(self, **kwargs):
        task_id = len(self.submissions) + 1
        self.submissions.append(kwargs)
        if not isinstance(self.details, dict):
            self._wait_results[task_id] = self.details[task_id - 1]
        return task_id

    def submit_file_distribute(self, **kwargs):
        return self.submit(**kwargs)

    def wait(self, task_id, **kwargs):
        if task_id in self._wait_results:
            return self._wait_results[task_id]
        return self.details[task_id - 1]


class FakeTargetGateway:
    def __init__(self):
        self.calls = []

    def resolve(self, source, source_ids):
        self.calls.append((source, source_ids))
        if source != "job_mgmt":
            return []
        return [
            {
                "id": f"manual:{source_id}",
                "source": "job_mgmt",
                "source_id": source_id,
                "name": f"job-host-{source_id}",
                "ip": "10.0.0.5",
                "operating_system": "linux",
                "cloud_region_id": 1,
                "connected": None,
            }
            for source_id in source_ids
        ]


def _inputs(*targets, script_type="shell", script_content="echo ok"):
    return {
        "targets": list(targets),
        "script_type": script_type,
        "script_content": script_content,
        "execution_params": "--check",
        "timeout_seconds": 60,
        "team": 7,
        "actor": {"username": "operator", "domain": "example.com"},
    }


def _target(source_id, operating_system="linux", source="node_mgmt"):
    return {
        "id": f"{source}:{source_id}",
        "source": source,
        "source_id": source_id,
        "name": f"host-{source_id}",
        "ip": "10.0.0.1",
        "operating_system": operating_system,
    }


def test_job_bindings_submit_each_value_as_one_parameter():
    runner = FakeExecutor([{"execution_results": [{"target_key": "n1", "status": "success"}]}])
    script = 'message="$1"\nprintf "%s\\n" "${HOME}"'
    literal = b64encode(json.dumps("${workflow.input.message}").encode()).decode()
    inputs = {
        **_inputs(_target("n1")),
        "script_content": {"encoded": b64encode(json.dumps(script).encode()).decode()},
        "execution_param_bindings": [
            {"kind": "reference", "value": "带空格 的消息\n下一行"},
            {"kind": "reference", "value": ""},
            {"kind": "literal", "encoded": literal},
            {"kind": "reference", "value": [7, 9]},
            {"kind": "reference", "value": {"b": False, "a": "two words"}},
            {"kind": "reference", "value": 0},
            {"kind": "reference", "value": "带空格 的消息\n下一行"},
        ],
    }

    execute_custom_script(inputs, executor=runner)

    assert runner.submissions[0]["script_content"] == script
    assert [item["value"] for item in runner.submissions[0]["params"]] == [
        "带空格 的消息\n下一行",
        "",
        "${workflow.input.message}",
        "[7,9]",
        '{"a":"two words","b":false}',
        "0",
        "带空格 的消息\n下一行",
    ]


@pytest.mark.parametrize(
    "binding, message",
    [
        ({"kind": "reference"}, "执行参数 2 缺少上游值"),
        ({"kind": "reference", "value": None}, "执行参数 2 缺少上游值"),
        ({"kind": "reference", "value": "x" * 4001}, "执行参数超过长度限制"),
        ({"kind": "literal", "encoded": "invalid!"}, "执行参数 2 的字面量非法"),
        ({"kind": "reference", "value": "\x00"}, "执行参数 2 包含空字符"),
    ],
)
def test_invalid_job_binding_stops_before_submission(binding, message):
    runner = FakeExecutor([])
    inputs = {
        **_inputs(_target("n1")),
        "execution_param_bindings": [{"kind": "reference", "value": ""}, binding],
    }

    with pytest.raises(ValueError, match=message):
        execute_custom_script(inputs, executor=runner)

    assert runner.submissions == []


def test_job_output_uses_unified_envelope_and_optional_json_marker():
    runner = FakeExecutor(
        [
            {
                "execution_results": [
                    {
                        "target_key": "n1",
                        "status": "success",
                        "exit_code": 0,
                        "stdout": 'log\nlast_result={"ignored":true}\nresult={"cpu":{"usage_percent":42}}',
                    }
                ]
            }
        ]
    )

    output = execute_custom_script(_inputs(_target("n1")), executor=runner)

    assert output["summary"] == {"total": 1, "succeeded": 1, "failed": 0}
    assert output["data"][0]["status"] == "SUCCESS"
    assert output["data"][0]["result"] == {"cpu": {"usage_percent": 42}}
    assert output["data"][0]["error"] is None


def test_job_output_extracts_json_marker_from_ansible_wrapped_stdout():
    wrapped_stdout = "\n\n".join(
        [
            '{"changed": true, "path": "C:\\\\Temp\\\\inspection.ps1"}',
            (
                '{"changed": true, "stdout": "result={\\"metric_count\\":1,'
                '\\"metrics\\":[{\\"category\\":\\"CPU\\",\\"value\\":12.5}]}\\r\\n", "rc": 0}'
            ),
            '{"changed": true}',
        ]
    )
    runner = FakeExecutor(
        [
            {
                "execution_results": [
                    {
                        "target_key": "n1",
                        "status": "success",
                        "exit_code": 0,
                        "stdout": wrapped_stdout,
                    }
                ]
            }
        ]
    )

    output = execute_custom_script(_inputs(_target("n1")), executor=runner)

    assert output["summary"] == {"total": 1, "succeeded": 1, "failed": 0}
    assert output["data"][0]["result"] == {
        "metric_count": 1,
        "metrics": [{"category": "CPU", "value": 12.5}],
    }


def test_parse_optional_data_only_reads_bounded_stdout_prefix():
    from apps.workflow.services.job_operations import MAX_CAPTURED_OUTPUT, _parse_optional_data

    marker = 'result={"ok":true}'
    # Marker sits beyond the capture window so unbounded parsing would find it.
    stdout = ("x" * (MAX_CAPTURED_OUTPUT + 1)) + "\n" + marker

    assert _parse_optional_data(stdout) is None
    assert _parse_optional_data(marker + "\n" + ("y" * MAX_CAPTURED_OUTPUT)) == {"ok": True}


def test_parse_optional_data_completes_json_past_capture_window_when_marker_is_in_prefix():
    from apps.workflow.services.job_operations import MAX_CAPTURED_OUTPUT, _parse_optional_data

    # 行首标记落在窗口内，但 JSON 本体很长并越过窗口。
    big = {"host": {"hostname": "win-1"}, "metrics": [{"name": f"m{i}", "value": i} for i in range(800)]}
    payload = json.dumps(big, ensure_ascii=False, separators=(",", ":"))
    stdout = "noise\nresult=" + payload + "\n"
    assert stdout.find("\nresult=") < MAX_CAPTURED_OUTPUT
    assert len(stdout) > MAX_CAPTURED_OUTPUT
    assert _parse_optional_data(stdout) == big


def test_parse_optional_data_unwraps_escaped_marker_inside_ansible_json_string():
    from apps.workflow.services.job_operations import MAX_CAPTURED_OUTPUT, _parse_optional_data

    big = {"host": {"hostname": "WIN-1"}, "metrics": [{"name": f"m{i}", "value": i} for i in range(500)], "conclusion": "健康"}
    inner = "result=" + json.dumps(big, ensure_ascii=False, separators=(",", ":"))
    wrapped = json.dumps({"changed": True, "stdout": inner, "rc": 0}, ensure_ascii=False)
    stdout = '{"changed": true, "path": "C:\\\\Temp\\\\a.ps1"}\n\n' + wrapped + '\n\n{"changed": true}\n'
    assert "result=" in stdout[:MAX_CAPTURED_OUTPUT]
    assert len(stdout) > MAX_CAPTURED_OUTPUT
    assert _parse_optional_data(stdout) == big


def test_invalid_result_marker_fails_the_node():
    runner = FakeExecutor([{"execution_results": [{"target_key": "n1", "status": "success", "exit_code": 0, "stdout": "result={bad"}]}])

    with pytest.raises(ValueError, match="有效 JSON"):
        execute_custom_script(_inputs(_target("n1")), executor=runner)


def test_script_failures_stay_in_results_and_do_not_stop_the_report():
    runner = FakeExecutor([{"execution_results": [{"target_key": "n1", "status": "failed", "stderr": "boom"}]}])

    output = execute_custom_script(_inputs(_target("n1")), executor=runner)

    assert output["summary"] == {"total": 1, "succeeded": 0, "failed": 1}
    assert output["data"][0]["status"] == "FAILED"
    assert output["data"][0]["error"] == "boom"


def test_targets_are_grouped_by_source_for_one_script_type():
    runner = FakeExecutor(
        [
            {"execution_results": [{"target_key": "n1", "status": "success", "stdout": "ok"}]},
            {"execution_results": [{"target_key": "5", "status": "success", "stdout": "ok"}]},
        ]
    )

    output = execute_custom_script(
        _inputs(
            _target("n1", "linux", "node_mgmt"),
            _target(5, "linux", "job_mgmt"),
        ),
        executor=runner,
    )

    assert [(item["target_source"], item["script_type"], item["params"]) for item in runner.submissions] == [
        ("node_mgmt", "shell", [{"value": "--check"}]),
        ("manual", "shell", [{"value": "--check"}]),
    ]
    assert output["summary"] == {"total": 2, "succeeded": 2, "failed": 0}


def test_mixed_os_targets_are_submitted_like_job_platform_without_prefilter():
    """与作业平台对齐：同一种脚本可混选 Linux/Windows，整批下发，不在编排侧预拒。"""
    runner = FakeExecutor(
        [
            {
                "execution_results": [
                    {"target_key": "win-1", "status": "success", "exit_code": 0, "stdout": "ok"},
                    {
                        "target_key": "linux-1",
                        "status": "failed",
                        "exit_code": 1,
                        "stderr": "win_shell incompatible",
                    },
                ]
            }
        ]
    )

    output = execute_custom_script(
        _inputs(
            _target("win-1", "windows", "node_mgmt"),
            _target("linux-1", "linux", "node_mgmt"),
            script_type="powershell",
            script_content="Write-Output ok",
        ),
        executor=runner,
    )

    assert len(runner.submissions) == 1
    assert runner.submissions[0]["script_type"] == "powershell"
    assert [node["source_id"] for node in runner.submissions[0]["nodes"]] == ["win-1", "linux-1"]
    assert output["summary"] == {"total": 2, "succeeded": 1, "failed": 1}
    by_ip_os = {(item["target"]["operating_system"], item["status"]): item for item in output["data"]}
    assert by_ip_os[("windows", "SUCCESS")]["exit_code"] == 0
    assert by_ip_os[("linux", "FAILED")]["error"] == "win_shell incompatible"


def test_job_atom_accepts_mixed_os_targets_for_single_script_type():
    class MixedOsGateway:
        def __init__(self):
            self.calls = []

        def resolve(self, source, source_ids):
            self.calls.append((source, list(source_ids)))
            catalog = {
                "5": {
                    "id": "manual:5",
                    "source": "job_mgmt",
                    "source_id": "5",
                    "name": "win-host",
                    "ip": "10.10.90.120",
                    "operating_system": "windows",
                    "cloud_region_id": 5,
                    "connected": True,
                },
                "3": {
                    "id": "manual:3",
                    "source": "job_mgmt",
                    "source_id": "3",
                    "name": "linux-host",
                    "ip": "192.168.64.5",
                    "operating_system": "linux",
                    "cloud_region_id": 5,
                    "connected": True,
                },
            }
            return [catalog[source_id] for source_id in source_ids if source_id in catalog]

    gateway = MixedOsGateway()
    runner = FakeExecutor(
        [
            {
                "execution_results": [
                    {"target_key": "5", "status": "success", "exit_code": 0, "stdout": "ok"},
                    {"target_key": "3", "status": "failed", "exit_code": 1, "stderr": "module mismatch"},
                ]
            }
        ]
    )

    output = execute_job_atom(
        {
            "targets": ["manual:5", "manual:3"],
            "script_type": "powershell",
            "script_content": "Write-Output ok",
            "execution_params": "",
            "timeout_seconds": 60,
            "team": 1,
            "actor": {"username": "admin", "domain": "domain.com"},
            "__bklite_context": {
                "organization_id": 1,
                "actor": {"username": "admin", "domain": "domain.com"},
            },
        },
        gateway=gateway,
        executor=runner,
    )

    assert gateway.calls == [("job_mgmt", ["5", "3"])]
    assert runner.submissions[0]["script_type"] == "powershell"
    assert output["summary"] == {"total": 2, "succeeded": 1, "failed": 1}


def test_job_atom_revalidates_selected_references_with_trusted_execution_identity():
    gateway = FakeTargetGateway()
    runner = FakeExecutor([{"execution_results": [{"target_key": "5", "status": "success", "stdout": "ok"}]}])

    output = execute_job_atom(
        {
            **_inputs("manual:5"),
            "team": 999,
            "actor": {"username": "spoofed", "domain": "attacker.example"},
            "__bklite_context": {
                "organization_id": 7,
                "actor": {"username": "operator", "domain": "example.com"},
            },
        },
        gateway=gateway,
        executor=runner,
    )

    assert gateway.calls == [("job_mgmt", ["5"])]
    assert runner.submissions[0]["team"] == 7
    assert runner.submissions[0]["actor"] == {"username": "operator", "domain": "example.com"}
    assert runner.submissions[0]["nodes"][0]["id"] == "manual:5"
    assert output["summary"] == {"total": 1, "succeeded": 1, "failed": 0}


def test_job_atom_rejects_fixed_targets_without_trusted_execution_context():
    with pytest.raises(ValueError, match="缺少可信流程上下文"):
        execute_job_atom(_inputs("manual:5"), gateway=FakeTargetGateway(), executor=FakeExecutor([]))


def test_execute_custom_script_resumes_prior_job_task_ids_without_resubmit():
    runner = FakeExecutor([{"execution_results": [{"target_key": "5", "status": "success", "stdout": "ok"}]}])
    checkpoints = []

    output = execute_custom_script(
        {
            "targets": [
                {
                    "id": "manual:5",
                    "source": "job_mgmt",
                    "source_id": "5",
                    "name": "host",
                    "ip": "10.0.0.5",
                    "operating_system": "linux",
                }
            ],
            "script_type": "shell",
            "script_content": "echo ok",
            "team": 7,
            "actor": {"username": "operator", "domain": "example.com"},
            "__job_task_ids": [1],
            "__job_submit_checkpoint": checkpoints.append,
        },
        executor=runner,
    )

    assert runner.submissions == []
    assert checkpoints == []
    assert output["job_task_ids"] == [1]
    assert output["summary"] == {"total": 1, "succeeded": 1, "failed": 0}


def test_execute_custom_script_checkpoints_job_ids_after_submit():
    runner = FakeExecutor([{"execution_results": [{"target_key": "5", "status": "success", "stdout": "ok"}]}])
    checkpoints = []

    output = execute_custom_script(
        {
            "targets": [
                {
                    "id": "manual:5",
                    "source": "job_mgmt",
                    "source_id": "5",
                    "name": "host",
                    "ip": "10.0.0.5",
                    "operating_system": "linux",
                }
            ],
            "script_type": "shell",
            "script_content": "echo ok",
            "team": 7,
            "actor": {"username": "operator", "domain": "example.com"},
            "__job_submit_checkpoint": checkpoints.append,
        },
        executor=runner,
    )

    assert len(runner.submissions) == 1
    assert checkpoints == [[1]]
    assert output["job_task_ids"] == [1]
    assert output["job_submit_ledger"] == {"manual": 1}


def test_execute_custom_script_resumes_partial_ledger_without_resubmitting_done_groups():
    runner = FakeExecutor(
        {
            101: {"execution_results": [{"target_key": "5", "status": "success", "stdout": "ok"}]},
            1: {"execution_results": [{"target_key": "n1", "status": "success", "stdout": "ok"}]},
        }
    )
    checkpoints = []

    output = execute_custom_script(
        {
            "targets": [
                {
                    "id": "manual:5",
                    "source": "job_mgmt",
                    "source_id": "5",
                    "name": "host-a",
                    "ip": "10.0.0.5",
                    "operating_system": "linux",
                },
                {
                    "id": "node:n1",
                    "source": "node_mgmt",
                    "source_id": "n1",
                    "name": "host-b",
                    "ip": "10.0.0.6",
                    "operating_system": "linux",
                },
            ],
            "script_type": "shell",
            "script_content": "echo ok",
            "team": 7,
            "actor": {"username": "operator", "domain": "example.com"},
            "__job_submit_ledger": {"manual": 101},
            "__job_submit_checkpoint": checkpoints.append,
            "__bklite_context": {"execution_id": "exec-1"},
            "__atom_execution_id": 9,
        },
        executor=runner,
    )

    assert len(runner.submissions) == 1
    assert runner.submissions[0]["target_source"] == "node_mgmt"
    assert runner.submissions[0]["idempotency_key"] == "workflow:exec-1:atom:9:group:node_mgmt"
    assert output["job_submit_ledger"]["manual"] == 101
    assert "node_mgmt" in output["job_submit_ledger"]
    assert checkpoints


@pytest.mark.django_db
def test_execute_custom_script_blocks_submit_when_execution_terminated():
    from apps.workflow.models import Workflow, WorkflowExecution

    workflow = Workflow.objects.create(name="已终止禁提交", team=[7], definition={})
    execution = WorkflowExecution.objects.create(
        workflow=workflow,
        workflow_version=1,
        team=[7],
        status=WorkflowExecution.Status.TERMINATED,
    )
    runner = FakeExecutor([])

    with pytest.raises(ValueError, match="执行已终止"):
        execute_custom_script(
            {
                "targets": [
                    {
                        "id": "manual:5",
                        "source": "job_mgmt",
                        "source_id": "5",
                        "name": "host",
                        "ip": "10.0.0.5",
                        "operating_system": "linux",
                    }
                ],
                "script_type": "shell",
                "script_content": "echo ok",
                "team": 7,
                "actor": {"username": "operator", "domain": "example.com"},
                "__bklite_context": {"execution_id": str(execution.id)},
            },
            executor=runner,
        )

    assert runner.submissions == []


def test_file_distribute_output_uses_per_host_file_results():
    runner = FakeExecutor(
        [
            {
                "execution_results": [
                    {
                        "target_key": "n1",
                        "status": "success",
                        "file_results": [{"file_name": "a.conf", "success": True, "error": ""}],
                    }
                ]
            }
        ]
    )

    output = execute_file_distribute(
        {
            "targets": [_target("n1")],
            "files": [{"file_key": "job-files/a.conf", "name": "a.conf"}],
            "target_path": "/etc/nginx/",
            "overwrite_strategy": "overwrite",
            "timeout_seconds": 60,
            "team": 7,
            "actor": {"username": "operator", "domain": "example.com"},
        },
        executor=runner,
    )

    assert output["summary"] == {"total": 1, "succeeded": 1, "failed": 0}
    assert output["data"][0]["status"] == "SUCCESS"
    assert output["data"][0]["file_results"] == [{"file_name": "a.conf", "success": True, "error": ""}]
    assert runner.submissions[0]["file_keys"] == ["job-files/a.conf"]
    assert runner.submissions[0]["target_path"] == "/etc/nginx/"


def test_file_distribute_atom_revalidates_targets_with_trusted_context():
    gateway = FakeTargetGateway()
    runner = FakeExecutor(
        [
            {
                "execution_results": [
                    {
                        "target_key": "5",
                        "status": "success",
                        "file_results": [{"file_name": "a.conf", "success": True, "error": ""}],
                    }
                ]
            }
        ]
    )

    output = execute_file_distribute_atom(
        {
            "targets": ["manual:5"],
            "files": [{"file_key": "job-files/a.conf", "name": "a.conf"}],
            "target_path": "/tmp/",
            "overwrite_strategy": "skip",
            "timeout_seconds": 90,
            "team": 999,
            "actor": {"username": "spoofed", "domain": "attacker.example"},
            "__bklite_context": {
                "organization_id": 7,
                "actor": {"username": "operator", "domain": "example.com"},
            },
        },
        gateway=gateway,
        executor=runner,
    )

    assert gateway.calls == [("job_mgmt", ["5"])]
    assert runner.submissions[0]["team"] == 7
    assert runner.submissions[0]["overwrite_strategy"] == "skip"
    assert output["summary"]["succeeded"] == 1


def test_file_distribute_atom_rejects_missing_trusted_context():
    with pytest.raises(ValueError, match="缺少可信流程上下文"):
        execute_file_distribute_atom(
            {
                "targets": ["manual:5"],
                "files": [{"file_key": "job-files/a.conf", "name": "a.conf"}],
                "target_path": "/tmp/",
            },
            gateway=FakeTargetGateway(),
            executor=FakeExecutor([]),
        )
