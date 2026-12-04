import shlex
import subprocess

import pytest

from apps.opspilot.services import job_followup_validation as validation
from apps.opspilot.services.job_followup_validation import check_followup_shell, validate_followup_shell


@pytest.mark.asyncio
async def test_shell_validation_parses_a_valid_script_without_running_it(monkeypatch, tmp_path):
    script_marker = tmp_path / "script ran"
    startup_marker = tmp_path / "startup ran"
    startup = tmp_path / "bash-env"
    startup.write_text(f"touch {shlex.quote(str(startup_marker))}\n")
    monkeypatch.setenv("BASH_ENV", str(startup))

    issue = await validate_followup_shell(
        {
            "script_type": "shell",
            "script_content": f"  printf ready > {shlex.quote(str(script_marker))}  ",
            "verification_script": "  [[ -s /example/result ]]  ",
        }
    )

    assert issue is None
    assert not script_marker.exists()
    assert not startup_marker.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "section"),
    [
        ("script_content", "主操作段"),
        ("verification_script", "独立核验段"),
        ("transition_probe", "前后标识读取段"),
        ("diagnostic_script", "可选诊断段"),
    ],
)
async def test_shell_validation_names_the_failed_section_and_line_without_leaking_the_source(field, section):
    candidate = {
        "script_type": "shell",
        "script_content": "printf changed",
        "verification_script": "test -f /example/result",
        field: "\n  printf ready\n) secret-script-sentinel\n",
    }

    result = await check_followup_shell(candidate)
    assert result.fields == (field,)
    assert result.reason == await validate_followup_shell(candidate)

    assert section in result.reason
    assert "第 2 行" in result.reason
    assert "secret-script-sentinel" not in result.reason


@pytest.mark.asyncio
async def test_shell_validation_checks_the_composed_body_even_when_sections_parse():
    assert await validate_followup_shell({"script_type": "shell", "script_content": "cat <<EOF"}) is None

    issue = await check_followup_shell(
        {
            "script_type": "shell",
            "script_content": "cat <<EOF",
            "verification_script": "test -f /example/result",
        }
    )

    assert issue.fields == ("script_content",)
    assert "合成脚本" in issue.reason
    assert "主操作段" in issue.reason


@pytest.mark.asyncio
async def test_shell_validation_locates_verification_eof_and_leaves_valid_assignments_out():
    issue = await check_followup_shell(
        {
            "script_type": "shell",
            "script_content": 'service_name="component"\nmanager_path=/usr/bin/example-manager\n: "$service_name" "$manager_path"',
            "verification_script": 'present="expected state"\nif [ -n "$present" ]; then\n    printf "%s\\n" "$present"',
            "diagnostic_script": "value=unknown\nprintf '%s\\n' \"$value\"",
        }
    )

    assert issue.fields == ("verification_script",)
    assert "独立核验段" in issue.reason and "脚本意外结束" in issue.reason


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["verification_script", "transition_probe", "diagnostic_script"])
async def test_shell_validation_identifies_a_section_that_only_fails_in_its_wrapper(field):
    issue = await check_followup_shell(
        {
            "script_type": "shell",
            "script_content": "service_name=component\nprintf '%s\\n' \"$service_name\"",
            "verification_script": "test -n component",
            field: "cat <<SCRIPT_MARKER",
        }
    )

    assert issue.fields == (field,)
    assert "合成脚本" in issue.reason
    assert "SCRIPT_MARKER" not in issue.reason


@pytest.mark.asyncio
@pytest.mark.parametrize("script", ["# comment only", "\\"])
async def test_shell_validation_locates_diagnostics_that_leave_their_subshell_empty(script):
    issue = await check_followup_shell(
        {"script_type": "shell", "script_content": "printf changed", "verification_script": "test 1 = 1", "diagnostic_script": script}
    )

    assert issue.fields == ("diagnostic_script",)
    assert "合成脚本" in issue.reason and "可选诊断段" in issue.reason


@pytest.mark.asyncio
async def test_shell_validation_does_not_assign_a_wrapper_error_to_valid_fields(monkeypatch):
    def invalid_wrapper(operation, verification, *args):
        return f"{operation}\n{verification}\nif true; then\n"

    monkeypatch.setattr(validation, "_custom_script_content", invalid_wrapper)
    issue = await check_followup_shell({"script_type": "shell", "script_content": "value=known", "verification_script": "printf checked"})

    assert issue.fields == ()
    assert "合成脚本" in issue.reason and "脚本意外结束" in issue.reason


@pytest.mark.asyncio
async def test_shell_validation_reports_each_invalid_section_without_copying_code():
    issue = await check_followup_shell(
        {
            "script_type": "shell",
            "script_content": "value=$(echo private-operation-sentinel",
            "verification_script": 'echo "private-verification-sentinel',
            "diagnostic_script": "value=known",
        }
    )

    assert issue.fields == ("script_content", "verification_script")
    assert "主操作段" in issue.reason and "独立核验段" in issue.reason
    assert "sentinel" not in issue.reason


@pytest.mark.asyncio
async def test_shell_validation_accepts_line_endings_normalized_by_the_job_runner():
    issue = await validate_followup_shell(
        {
            "script_type": "shell",
            "script_content": "if true; then\r\n    printf ready\r\nfi",
            "verification_script": "test -f /example/result",
        }
    )

    assert issue is None


@pytest.mark.asyncio
async def test_shell_validation_leaves_other_script_types_to_their_normal_flow():
    assert await validate_followup_shell({"script_type": "python", "script_content": "print('hello')"}) is None


@pytest.mark.asyncio
async def test_shell_validation_reports_an_oversized_body(monkeypatch):
    def run_unexpectedly(*args, **kwargs):
        pytest.fail("An oversized script must be rejected before starting Bash")

    monkeypatch.setattr(subprocess, "run", run_unexpectedly)

    issue = await validate_followup_shell({"script_type": "shell", "script_content": "#" + "字" * 22_000})

    assert "64 KiB" in issue


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (subprocess.TimeoutExpired("/bin/bash", 1), "Bash 语法校验超时"),
        (FileNotFoundError("private-parser-path-sentinel"), "无法启动 Bash 语法校验"),
    ],
)
async def test_shell_validation_returns_a_safe_reason_when_the_parser_fails(monkeypatch, failure, expected):
    def run_failing_parser(*args, **kwargs):
        raise failure

    monkeypatch.setattr(subprocess, "run", run_failing_parser)

    issue = await validate_followup_shell({"script_type": "shell", "script_content": "printf ready"})

    assert expected in issue
    assert "private-parser-path-sentinel" not in issue
