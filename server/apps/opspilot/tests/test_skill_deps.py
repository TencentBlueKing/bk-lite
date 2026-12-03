"""技能包依赖装进自己的目录，清单不变就不再安装。"""

from apps.opspilot.services.skill_package.skill_deps import ensure_skill_deps, run_skill_entry


def test_ensure_skill_deps_installs_once_into_package_dir(tmp_path):
    package = tmp_path / "pkg"
    package.mkdir()
    manifest = package / "requirements.txt"
    manifest.write_text("example-pkg\n", encoding="utf-8")
    deps = tmp_path / "deps"
    calls = []

    def runner(command):
        calls.append(command)

    assert ensure_skill_deps(package, deps, runner=runner) is True
    assert ensure_skill_deps(package, deps, runner=runner) is False
    assert len(calls) == 1
    command = calls[0]
    assert "--target" in command
    assert str(deps) in command
    assert "-r" in command
    assert str(manifest) in command
    assert "install" in command


def test_pyproject_is_used_only_when_requirements_is_absent(tmp_path):
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "requirements.txt").write_text("from-requirements\n", encoding="utf-8")
    (package / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
    calls = []
    ensure_skill_deps(package, tmp_path / "deps", runner=calls.append)
    assert calls[0][calls[0].index("-r") + 1] == str(package / "requirements.txt")
    assert calls[0][-1] != str(package)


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
