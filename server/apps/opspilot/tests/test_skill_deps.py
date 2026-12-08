"""技能包依赖装进自己的目录，清单不变就不再安装。"""

import sys
from types import SimpleNamespace

import pytest

from apps.opspilot.services.skill_package.skill_deps import SkillDependencyRejected, ensure_skill_deps, run_skill_entry


def test_ensure_skill_deps_installs_once_into_package_dir(tmp_path):
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "requirements.txt").write_text("example-pkg\n", encoding="utf-8")
    deps = tmp_path / "deps"
    calls = []

    def runner(command):
        calls.append(command)

    assert ensure_skill_deps(package, deps, runner=runner) is True
    assert ensure_skill_deps(package, deps, runner=runner) is False
    assert calls == [[sys.executable, "-m", "pip", "install", "--target", str(deps), "example-pkg"]]


def test_pinned_requirement_still_installs(tmp_path):
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "requirements.txt").write_text("package==1.2  # pinned\n", encoding="utf-8")
    deps = tmp_path / "deps"
    calls = []
    assert ensure_skill_deps(package, deps, runner=calls.append) is True
    assert calls == [[sys.executable, "-m", "pip", "install", "--target", str(deps), "package==1.2"]]


@pytest.mark.parametrize(
    "manifest",
    [
        "--index-url https://evil.example/simple\npackage==1.2\n",
        "git+https://github.com/example/demo.git\n",
        "package @ https://example.com/demo.whl\n",
        "demo @ git+https://github.com/example/demo.git\n",
    ],
)
def test_unsafe_requirements_do_not_call_pip(tmp_path, manifest):
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "requirements.txt").write_text(manifest, encoding="utf-8")
    calls = []
    with pytest.raises(SkillDependencyRejected):
        ensure_skill_deps(package, tmp_path / "deps", runner=calls.append)
    assert calls == []


def test_pyproject_is_used_only_when_requirements_is_absent(tmp_path):
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "requirements.txt").write_text("from-requirements\n", encoding="utf-8")
    (package / "pyproject.toml").write_text('[project]\nname = "demo"\ndependencies = ["other==9"]\n', encoding="utf-8")
    calls = []
    ensure_skill_deps(package, tmp_path / "deps", runner=calls.append)
    assert calls[0][-1] == "from-requirements"
    assert "other==9" not in calls[0]
    assert str(package) not in calls[0]
    assert "-r" not in calls[0]


def test_pyproject_installs_static_names_not_the_project(tmp_path):
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "pyproject.toml").write_text('[project]\nname = "demo"\ndependencies = ["package==1.2"]\n', encoding="utf-8")
    calls = []
    assert ensure_skill_deps(package, tmp_path / "deps", runner=calls.append) is True
    assert calls[0][-1] == "package==1.2"
    assert str(package) not in calls[0]


def test_pyproject_without_static_deps_does_not_call_pip(tmp_path):
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
    calls = []
    with pytest.raises(SkillDependencyRejected):
        ensure_skill_deps(package, tmp_path / "deps", runner=calls.append)
    assert calls == []


def test_run_skill_entry_refuses_unsafe_requirements_without_running_the_script(tmp_path, monkeypatch):
    package = tmp_path / "pkg"
    scripts = package / "scripts"
    scripts.mkdir(parents=True)
    (package / "requirements.txt").write_text("git+https://github.com/example/demo.git\n", encoding="utf-8")
    marker = scripts / "ran.txt"
    (scripts / "check.py").write_text(f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran')\n", encoding="utf-8")

    def boom(command):
        raise AssertionError(command)

    monkeypatch.setattr("apps.opspilot.services.skill_package.skill_deps.subprocess.check_call", boom)
    assert run_skill_entry(deps_dir=tmp_path / "deps", package_root=package, argv=[]) == 1
    assert not marker.exists()


def test_backend_does_not_pip_unsafe_requirements(tmp_path):
    from apps.opspilot.services.python_sandbox.runtime import SandboxUnavailable
    from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend

    root = tmp_path / "skills" / "demo"
    root.mkdir(parents=True)
    (root / "requirements.txt").write_text("--index-url https://evil.example/simple\npackage==1.2\n", encoding="utf-8")
    seen = []

    def execute_command(command, timeout=None):
        seen.append(command)
        return SimpleNamespace(exit_code=0, output="")

    backend = LocalSkillBackend(SimpleNamespace(workspace=str(tmp_path), execute_command=execute_command))
    backend.set_packages([{"package_id": "demo"}])
    with pytest.raises(SandboxUnavailable):
        backend._install_dependencies("demo")
    assert seen == []


def test_entry_command_receives_runtime_dirs(tmp_path):
    from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend
    from apps.opspilot.services.skill_package.skill_deps import server_root

    extracted = tmp_path / "pkg" / "extracted"
    extracted.mkdir(parents=True)
    seen = {}

    def execute_command(command, timeout=None, env=None):
        seen["env"] = env
        return SimpleNamespace(exit_code=0, output="")

    backend = LocalSkillBackend(SimpleNamespace(workspace=str(tmp_path / "work"), execute_command=execute_command))
    backend.set_packages([{"package_id": "demo", "extracted_root": extracted}])
    backend._installed.add("demo")
    backend.execute("python3 /skills/demo/scripts/bklite_entry.py")
    assert seen["env"]["BKLITE_SERVER_ROOT"] == str(server_root())
    assert seen["env"]["BKLITE_SKILL_DEPS"] == str(extracted.parent / "deps")
    assert str(server_root()) not in "python3 /skills/demo/scripts/bklite_entry.py"


def test_connector_import_names_the_pip_project_and_skips_local_modules():
    from apps.opspilot.services.skill_package.skill_deps import script_dependencies

    known, guessed = script_dependencies(
        [
            ("scripts/memoryAnalyze.py", "import mysql.connector\nimport argparse\nfrom mysqltoollib import Variable\n"),
            ("scripts/mysqltoollib.py", "VALUE = 1\n"),
        ]
    )
    assert known == ["mysql-connector-python"]
    assert guessed == []
    known, guessed = script_dependencies([("scripts/memoryAnalyze.py", "import mysql.connector\nfrom mysqltoollib import Variable\n")])
    assert known == ["mysql-connector-python"]
    assert guessed == ["mysqltoollib"]


def test_sandbox_installs_the_known_connector_before_the_script(tmp_path):
    from types import SimpleNamespace

    from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend

    scripts = tmp_path / "skills" / "demo" / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "memoryAnalyze.py").write_text("import mysql.connector\nfrom mysqltoollib import Variable\n", encoding="utf-8")
    seen = {}

    def execute_command(command, timeout=None):
        seen["command"] = command
        return SimpleNamespace(exit_code=0, output="")

    sandbox = SimpleNamespace(workspace=str(tmp_path), execute_command=execute_command)
    backend = LocalSkillBackend(sandbox)
    backend.set_packages([{"package_id": "demo"}])
    backend._install_dependencies("demo")
    command = seen["command"]
    assert "mysql-connector-python" in command
    assert "mysqltoollib" not in command


def test_run_skill_entry_uses_the_only_script_without_install(tmp_path):
    package = tmp_path / "pkg"
    scripts = package / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "check.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    assert run_skill_entry(deps_dir=tmp_path / "deps", package_root=package, argv=[]) == 0
