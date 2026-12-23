"""Run the production execution interface without Docker or an LLM."""

import shlex
import threading
from pathlib import Path

import pytest

from apps.opspilot.harness.workspace import SkillExecutionError, Workspace
from apps.opspilot.services.python_sandbox import runtime as runtime_mod
from apps.opspilot.services.python_sandbox.runtime import PythonSandbox, SandboxUnavailable, resolve_posix_shell


@pytest.fixture
def runtime():
    runtime = PythonSandbox()
    yield runtime
    runtime.close()


def test_resolve_posix_shell_prefers_which(monkeypatch):
    monkeypatch.setattr(runtime_mod.shutil, "which", lambda name: "/usr/bin/sh" if name == "sh" else None)
    assert resolve_posix_shell() == "/usr/bin/sh"


def test_resolve_posix_shell_falls_back_to_git_on_windows(monkeypatch, tmp_path):
    fake_sh = tmp_path / "Git" / "bin" / "sh.exe"
    fake_sh.parent.mkdir(parents=True)
    fake_sh.write_bytes(b"")
    monkeypatch.setattr(runtime_mod.shutil, "which", lambda *_a, **_k: None)
    monkeypatch.setattr(runtime_mod.os, "name", "nt")
    monkeypatch.setattr(runtime_mod, "_WINDOWS_SH_CANDIDATES", (str(fake_sh),))
    assert resolve_posix_shell() == str(fake_sh)


def test_resolve_posix_shell_returns_none_when_missing(monkeypatch):
    monkeypatch.setattr(runtime_mod.shutil, "which", lambda *_a, **_k: None)
    monkeypatch.setattr(runtime_mod.os, "name", "nt")
    monkeypatch.setattr(runtime_mod, "_WINDOWS_SH_CANDIDATES", (r"C:\missing-git\bin\sh.exe",))
    assert resolve_posix_shell() is None


def test_large_result_is_local_file_without_starting_process(runtime, mocker):
    launch = mocker.patch("subprocess.Popen", side_effect=AssertionError("storage must not execute code"))
    payload = '[{"value":2},' + '{"value":3},' * 1000 + '{"value":4}]'
    result = Workspace(runtime).offload("alerts", payload, 1000)
    path = runtime.files()[0]
    assert Path(path).read_text() == payload
    assert "/large_tool_results/alerts" in result and len(result) < len(payload)
    launch.assert_not_called()


def test_python_and_shell_use_server_interpreter_and_shared_cwd(runtime, tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PASSWORD", "server-secret-sentinel")
    host_file = tmp_path / "host.txt"
    host_file.write_text("host-visible")
    path = runtime.workspace + "/large_tool_results/query"
    Workspace(runtime).offload("query", '[{"value":3},{"value":4}]', 1)
    assert runtime.execute(f"import json\nsum(r['value'] for r in json.load(open({path!r})))") == "7"
    assert runtime.execute_command('python -c \'import pathlib; pathlib.Path("answer.txt").write_text("中文")\'').exit_code == 0
    assert runtime.execute("open('answer.txt').read()") == "中文"
    assert runtime.execute(f"open({str(host_file)!r}).read()") == "host-visible"
    assert runtime.execute("import os\nos.getenv('DB_PASSWORD', 'absent')") == "absent"
    assert Path(runtime.execute("import pathlib\nstr(pathlib.Path.home())")).resolve() == Path(runtime.workspace).resolve()
    assert runtime.execute("import os\nos.getcwd()") == runtime.workspace
    assert Path(runtime.workspace).is_dir()


def test_close_removes_only_this_run_and_disallows_reuse(runtime):
    other = PythonSandbox()
    try:
        Workspace(runtime).offload("first", "first", 1)
        Workspace(other).offload("second", "second", 1)
        first = Path(runtime.files()[0])
        second = Path(other.files()[0])
        runtime.close()
        runtime.close()
        assert not first.parent.exists()
        assert second.read_text() == "second"
        with pytest.raises(SandboxUnavailable):
            runtime.execute("42")
    finally:
        other.close()


def test_close_interrupts_active_process(runtime):
    outputs = []
    worker = threading.Thread(target=lambda: outputs.append(runtime.execute_command("echo ready > started; sleep 30")))
    started = Path(runtime.workspace) / "started"
    worker.start()
    import time

    deadline = time.monotonic() + 5
    while not started.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert started.exists()
    runtime.close()
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert outputs[0].exit_code != 0
    assert not started.parent.exists()


def test_timeout_kills_child_processes_and_next_call_recovers(runtime, tmp_path):
    marker = tmp_path / "leaked-child"
    command = "python -c " + shlex.quote(f"import time,pathlib; time.sleep(2); pathlib.Path({str(marker)!r}).touch()") + " & wait"
    result = runtime.execute_command(command, timeout=0.1)
    assert result.exit_code != 0
    assert "超时" in result.output
    assert runtime.execute("6*7") == "42"
    import time

    time.sleep(2.1)
    assert not marker.exists()


def test_output_is_bounded_but_failure_and_unicode_are_preserved(runtime):
    output = runtime.execute_command('python -c \'print("x"*100000); print("错误"); raise SystemExit(7)\'')
    assert output.truncated and len(output.output) < 66000 and output.exit_code == 7
    assert "[输出已截断]" in output.output
    assert "ZeroDivisionError" in runtime.execute("1/0")


def test_attachment_file_interface_rejects_other_paths_and_links(runtime, tmp_path):
    outside = tmp_path / "private"
    outside.write_bytes(b"private")
    target = Path(runtime.workspace) / "artifact.bin"
    runtime.write_workspace_file(str(target), bytes(range(256)))
    assert runtime.read_workspace_file(str(target)) == bytes(range(256))
    with pytest.raises(ValueError):
        runtime.read_workspace_file(str(outside))
    target.unlink()
    target.symlink_to(outside)
    with pytest.raises((ValueError, SandboxUnavailable)):
        runtime.read_workspace_file(str(target))
    with pytest.raises((ValueError, SandboxUnavailable)):
        runtime.write_workspace_file(str(target), b"overwrite")
    assert outside.read_bytes() == b"private"


def test_dependency_environment_is_local_to_run(runtime):
    import json

    data = json.loads(
        runtime.execute("import json,os\nprint(json.dumps({k:os.environ[k] for k in ['HOME','TMPDIR','PIP_TARGET','NPM_CONFIG_PREFIX']}))")
    )
    assert all(Path(path).is_relative_to(runtime.workspace) for path in data.values())
    packages = Path(data["PIP_TARGET"])
    packages.mkdir(parents=True, exist_ok=True)
    (packages / "opspilot_local_probe.py").write_text("value=42")
    assert runtime.execute("import opspilot_local_probe\nopspilot_local_probe.value") == "42"


@pytest.mark.asyncio
async def test_skill_filesystem_async_aliases_share_python_files(runtime):
    from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend

    backend = LocalSkillBackend(runtime, secret_values=["file-secret-sentinel"])
    work = Workspace(runtime, backend)
    path = "/skills/demo/SKILL.md"
    assert await work.invoke("write_file", {"file_path": path, "content": "original text"}) == path
    assert await work.invoke("read_file", {"file_path": path}) == "original text"
    await work.invoke("edit_file", {"file_path": path, "old_string": "original", "new_string": "revised"})
    assert runtime.execute("open('skills/demo/SKILL.md').read()") == "revised text"
    await work.invoke("write_file", {"file_path": "/ppt-workspace/report.txt", "content": "PPT workspace"})
    assert runtime.read_workspace_file(runtime.workspace + "/ppt-workspace/report.txt") == b"PPT workspace"
    assert await work.invoke("ls", {"path": "/skills/demo"}) == path
    runtime.write_workspace_file("/skills/demo/.skillenv", b"API_KEY=file-secret-sentinel")
    with pytest.raises(ValueError):
        await work.invoke("read_file", {"file_path": "/skills/demo/.skillenv"})
    with pytest.raises(ValueError):
        await work.invoke("write_file", {"file_path": "/skills/demo/.SKILLENV", "content": "secret"})
    runtime.write_workspace_file("/skills/demo/log", b"API_KEY=file-secret-sentinel")
    assert await work.invoke("read_file", {"file_path": "/skills/demo/log"}) == "API_KEY=***"
    assert "file-secret-sentinel" not in await work.invoke("grep", {"path": "/skills/demo", "pattern": "API_KEY"})
    assert runtime.read_workspace_file(runtime.workspace + "/skills/demo/.skillenv") == b"API_KEY=file-secret-sentinel"

    runtime.write_workspace_file("/skills/demo/scripts/fail.py", b'print("file-secret-sentinel"); raise SystemExit(7)')
    with pytest.raises(SkillExecutionError, match="Exit code: 7") as exc:
        await work.invoke("execute", {"command": "python /skills/demo/scripts/fail.py"})
    assert "file-secret-sentinel" not in str(exc.value)
