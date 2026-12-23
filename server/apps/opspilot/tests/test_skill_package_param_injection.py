"""按包注入，凭据脱敏，交错调用不串染。"""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend


@pytest.fixture
def execution(tmp_path):
    seen = []

    def record(command, timeout, env):
        seen.append((command, env))
        return SimpleNamespace(output=env.get("TOKEN", "empty"), exit_code=0)

    backend = LocalSkillBackend(
        SimpleNamespace(workspace=str(tmp_path), execute_command=record),
        params_by_package={"pkg-a": {"TOKEN": "secret-A"}, "pkg-b": {"TOKEN": "secret-B"}},
        secret_values=["secret-A", "secret-B"],
    )
    return backend, seen


@pytest.mark.parametrize("command", ["python x", "python /skills/pkg-a/x /skills/pkg-b/y"])
def test_no_unique_package_no_credential(execution, command):
    backend, seen = execution
    assert backend.execute(command).output == "empty"
    assert seen[0][1] == {}


def test_concurrent_execute_does_not_leak_across_packages(execution):
    backend, seen = execution
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(backend.execute, ["python /skills/pkg-a/x", "python /skills/pkg-b/y"] * 8))
    assert all(result.output == "***" for result in results)
    assert len(seen) == len(results)
    for command, env in seen:
        assert env == {"TOKEN": "secret-A" if "pkg-a" in command else "secret-B"}
