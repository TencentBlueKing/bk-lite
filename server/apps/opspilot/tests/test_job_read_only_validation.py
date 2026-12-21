import subprocess
from types import SimpleNamespace

import pytest

from apps.opspilot.services import job_read_only_validation as validation


@pytest.mark.parametrize(
    "script",
    [
        "tr -d NUL </proc/$P/environ 2>/dev/null | sed -n '/^PATH=/p'",
        'echo "$(cat "/proc/${PID:-0}/environ")"',
        'root=/proc; field=environ; cat "$root/$PID/$field"',
        "cat '/pro'c/1/en'viron'",
        r"cat /proc/1/envi\ron",
        "cat /proc/self/task/1/environ",
        "cat /pr*/1/environ",
        "cat /etc/./shadow",
        "cat /root/.ssh/id_ed25519",
        "cat /run/secrets/service-password",
        "cat /app/.env.production",
        "cat .env.production",
        "cat .ssh/id_ed25519",
        'echo "${APP_SECRET_ACCESS_KEY:-}"',
    ],
)
def test_rejects_sensitive_reads_even_if_the_output_would_be_filtered(script):
    issue = validation.validate_read_only_probe(script)
    assert issue and ("敏感文件" in issue or "动态文件路径" in issue)
    assert script not in issue


@pytest.mark.parametrize(
    "script",
    [
        'cat "$INPUT_PATH"',
        'tr "\\0" " " < "$INPUT_PATH"',
        'head -n 1 "/proc/$pid/$LEAF"',
        'content=$(cat "${PATH_TO_READ}"); printf "%s\\n" "$content"',
        'awk "{print \\$1}" "$INPUT_PATH"',
    ],
)
def test_unknown_file_operands_are_rejected(script):
    assert "动态文件路径" in validation.validate_read_only_probe(script)


def test_accepts_read_only_management_probe_with_dynamic_pid_and_fixed_status_paths(monkeypatch):
    monkeypatch.setattr(validation.os.path, "isfile", lambda _: False)
    script = r"""
set -u
command -v supervisorctl >/dev/null 2>&1 && echo "present ($(command -v supervisorctl))"
for p in $(pgrep -x service-manager 2>/dev/null); do
  [ -f "/proc/$p/stat" ] || continue
  ST=$(cat "/proc/$p/stat")
  START=$(echo "$ST" | sed 's/^.*) //' | awk '{print $20}')
  echo "pid=$p start=$START exe=$(readlink "/proc/$p/exe" 2>/dev/null || echo '\<unknown\>')"
done
manager_parent=$(awk '{print $4}' /proc/$(pgrep -x service-manager | head -1)/stat 2>/dev/null)
cat "/proc/${manager_parent:-0}/comm"
readlink "$p"
supervisorctl status service-manager
"""

    assert validation.validate_read_only_probe(script) is None


@pytest.mark.parametrize("invocation", ["awk '[b]{print $1; exit}'", "awk '{print $2'", "awk '{print )}'"])
def test_rejects_invalid_awk_without_an_available_binary(monkeypatch, invocation):
    monkeypatch.setattr(validation.os.path, "isfile", lambda _: False)
    assert "语法校验" in validation.validate_read_only_probe(invocation)


@pytest.mark.parametrize(
    "invocation",
    [
        'awk "$AWK_SCRIPT"',
        "awk -f /tmp/input.awk",
        "awk 'BEGIN { system(\"write-marker\") }'",
        "awk 'BEGIN { getline < \"any-file\" }'",
        "awk 'BEGIN { print ENVIRON[\"TOKEN\"] }'",
        "awk '{ print $1 > \"output\" }'",
        "awk 'BEGIN { print 1/2; system(\"side-effect\"); print 3/4 }'",
        "awk 'BEGIN { print \\\n 1 > \"output\" }'",
    ],
)
def test_rejects_awk_external_programs_and_effectful_operators_before_compiling(monkeypatch, invocation):
    def unexpected_compiler(*args, **kwargs):
        pytest.fail("an effectful or dynamic program should be rejected before compilation")

    monkeypatch.setattr(validation, "_MAWK", "/bin/sh")
    monkeypatch.setattr(subprocess, "run", unexpected_compiler)
    assert "awk 程序必须" in validation.validate_read_only_probe(invocation)


def test_mawk_is_called_only_in_compile_mode_with_no_target_inputs(monkeypatch):
    calls = []

    def compiler(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=2 if command[-1].startswith("[b]") else 0)

    monkeypatch.setattr(validation.os.path, "isfile", lambda _: True)
    monkeypatch.setattr(subprocess, "run", compiler)
    assert validation.validate_read_only_probe("awk 'BEGIN { print 1 }' /tmp/target-data") is None
    assert "语法校验" in validation.validate_read_only_probe("awk '[b]{print $1; exit}'")

    command, kwargs = calls[0]
    assert command == ("/usr/bin/mawk", "-W", "dump", "--", "BEGIN { print 1 }")
    assert kwargs["stdin"] == kwargs["stdout"] == kwargs["stderr"] == subprocess.DEVNULL
    assert kwargs["env"] == {"LC_ALL": "C"}
    assert 0 < kwargs["timeout"] <= 2


@pytest.mark.parametrize(
    "program", ["-f /tmp/filter", '"$PROGRAM"', "'1e command'", "'/key/r other'", "'1,3w output'", "'s/a/b/e'", "'s@a@b@w output'", "'1{p;e bad}'"]
)
def test_rejects_sed_scripts_that_can_execute_or_read_or_write_an_extra_file(program):
    assert "sed 程序必须" in validation.validate_read_only_probe(f"sed {program}")


@pytest.mark.parametrize(
    "script",
    [
        "printf 'data\\n' | sed -n '1n;/-c/{n;p}'",
        "printf 'data\\n' | sed -E -e 's/(x|y)/masked/g' -e '/skip/d'",
        "[ -f /etc/component/server.conf ] && ls -l /etc/component/server.conf",
        "cat /etc/os-release | head -n 8",
        "ps -eo pid,ppid,user,comm | grep component",
        "pgrep -fx service-manager",
    ],
)
def test_read_only_alternatives_are_available(script):
    assert validation.validate_read_only_probe(script) is None


@pytest.mark.parametrize(
    "script",
    ["cat /etc/service/app.conf", "awk '{print}' /opt/service/base.ini", "tr -d NUL < /var/service/server.cfg", "grep . /etc/service/base.yml"],
)
def test_rejects_direct_configuration_reads(script):
    assert "完整配置" in validation.validate_read_only_probe(script)


@pytest.mark.parametrize("script", ['tr "\\0" " " < "/proc/$PID/cmdline"', "ps -eo pid,args", "ps aux", "ps -ef", "pgrep -af component"])
def test_rejects_complete_process_command_lines(script):
    assert "进程命令行" in validation.validate_read_only_probe(script)


@pytest.mark.parametrize("script", ["printenv", "set", "export -p", "declare -p", "typeset -p"])
def test_rejects_process_environment_dumps(script):
    assert validation.validate_read_only_probe(script)


@pytest.mark.skipif(not validation.os.path.isfile(validation._MAWK), reason="需要部署使用的 mawk 编译器")
def test_real_mawk_compiles_begin_and_end_without_running_them():
    program = 'BEGIN { print "BEGIN_MARKER" } END { print "END_MARKER" }'
    compiled = subprocess.run(
        (validation._MAWK, "-W", "dump", "--", program), stdin=subprocess.DEVNULL, capture_output=True, env={"LC_ALL": "C"}, timeout=2, check=False
    )

    assert compiled.returncode == 0
    assert {b"BEGIN_MARKER", b"END_MARKER"}.isdisjoint(compiled.stdout.splitlines())
    assert "语法校验" in validation.validate_read_only_probe("awk '[b]{print $1; exit}'")
