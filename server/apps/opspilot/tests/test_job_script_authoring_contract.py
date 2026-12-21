import pytest
from langchain_core.utils.function_calling import convert_to_openai_tool

from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlanner
from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom


def test_custom_script_guidance_reaches_the_planner_and_the_executor():
    catalog = ToolExecutionPlanner(None)._catalog([job_mgmt_run_custom])
    assert "能在正式作业中安全检查的条件，直接写入正式脚本" in catalog
    assert "仅当操作确实依赖尚未核实的外部管理接口或其他执行前提时，才规划同目标只读预检" in catalog
    assert "prepare_followup=true" in catalog

    function = convert_to_openai_tool(job_mgmt_run_custom)["function"]
    assert "prepare_followup" in function["parameters"]["required"]
    parameters = function["parameters"]["properties"]
    assert "仅需查询的任务填 false" in parameters["prepare_followup"]["description"]
    script_description = parameters["script_content"]["description"]
    assert "只读" in script_description and "管理该对象" in script_description
    assert "检查退出码并传递失败" in script_description
    assert "独立只读核验" in parameters["verification_script"]["description"]
    assert "非零" in parameters["verification_script"]["description"]
    assert "可选诊断" in parameters["diagnostic_script"]["description"]
    assert "退出码" in parameters["diagnostic_script"]["description"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "sections",
    [
        {},
        {"verification_script": "test -f result"},
        {"diagnostic_script": "ls -ld ."},
        {"verification_script": "test -f result", "diagnostic_script": "ls -ld ."},
    ],
)
def test_custom_script_tool_forwards_only_supplied_sections(mocker, sections):
    submit = mocker.patch("apps.opspilot.metis.llm.tools.job_mgmt.tools.run_custom_script", return_value={"result": True})
    script = "touch result"
    job_mgmt_run_custom.invoke({"target_source": "节点管理目标", "target_ids": "node-1", "script_type": "shell", "script_content": script, **sections})
    kwargs = submit.call_args.kwargs
    assert kwargs["script_content"] == script
    assert {key: kwargs[key] for key in ("verification_script", "diagnostic_script") if key in kwargs} == sections


@pytest.mark.parametrize(("operation", "before", "expected"), [("printf v2 > item", "v1", 0), (":", "v1", 1), ("printf v2 > item", "", 1)])
def test_transition_checks_the_live_baseline_and_fails_closed(tmp_path, operation, before, expected):
    import subprocess

    from apps.opspilot.services.job_tool_service import _compose_shell_script

    item = tmp_path / "item"
    item.write_text(before)
    script = _compose_shell_script(operation, "test -s item", "", transition_probe="cat item")
    run = subprocess.run(["bash", "-c", script], cwd=tmp_path, capture_output=True, text=True, timeout=10)
    assert run.returncode == expected
    if not before:
        assert item.read_text() == ""
    if not expected:
        assert "v1" in run.stdout and "v2" in run.stdout


def test_summary_shows_verification_and_diagnostics_in_the_callers_timezone():
    from apps.opspilot.services.job_tool_service import confirmed_job_summary

    result = {
        "status": "成功",
        "finished_at": "2026-12-02T04:00:13Z",
        "targets": [
            {
                "name": "node-a",
                "exit_code": 0,
                "stdout": "operation output\n[主操作退出码] 0\nrevision v2 ready\n[必需核验退出码] 0\nreplica offline",
            }
        ],
    }
    text = confirmed_job_summary(9, result, user_timezone="Asia/Shanghai", verified=True)
    assert "revision v2 ready" in text and "replica offline" in text
    assert "12:00:13" in text and "退出码 0" in text
