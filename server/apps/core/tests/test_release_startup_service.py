import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
STARTUP_SCRIPT = REPOSITORY_ROOT / "server/support-files/release/startup.sh"
pytestmark = pytest.mark.integration


def _bash_executable() -> str | None:
    found = shutil.which("bash")
    if found:
        return found
    for candidate in (
        Path(r"C:\Program Files\Git\bin\bash.exe"),
        Path(r"C:\Program Files\Git\usr\bin\bash.exe"),
    ):
        if candidate.exists():
            return str(candidate)
    return None


def _bash_path(path: Path) -> str:
    resolved = str(path.resolve())
    if len(resolved) >= 2 and resolved[1] == ":":
        return "/" + resolved[0].lower() + resolved[2:].replace("\\", "/")
    return resolved.replace("\\", "/")


def _supervisor_conf_dir(tmp_path):
    supervisor_conf_dir = tmp_path / "supervisor"
    supervisor_conf_dir.mkdir(parents=True, exist_ok=True)
    (supervisor_conf_dir / "consumer.conf").write_text("[program:consumer]\n", encoding="utf-8")
    (supervisor_conf_dir / "opspilot_celery.conf").write_text("[program:opspilot_celery]\n", encoding="utf-8")
    (supervisor_conf_dir / "celery.conf").write_text("[program:celery]\n", encoding="utf-8")
    (supervisor_conf_dir / "job_celery.conf").write_text("[program:job_celery]\n", encoding="utf-8")
    (supervisor_conf_dir / "workflow_worker.conf").write_text(
        "[program:workflow_worker]\n",
        encoding="utf-8",
    )
    return supervisor_conf_dir


def _run_startup(tmp_path, migrate_returncode, install_apps="opspilot", strict_mode=False, numpy_returncode=0):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(parents=True, exist_ok=True)
    command_log = tmp_path / "commands.log"
    supervisor_conf_dir = _supervisor_conf_dir(tmp_path)

    python_stub = fake_bin / "python3"
    python_stub.write_text(
        """#!/bin/bash
printf 'python3:%s\\n' "$*" >> "$COMMAND_LOG"
if [ "$*" = "-c import numpy" ]; then
    if [ "$NUMPY_RETURNCODE" -ne 0 ]; then
        echo "RuntimeError: NumPy was built with baseline optimizations (X86_V2)" >&2
    fi
    exit "$NUMPY_RETURNCODE"
fi
if [ "$2" = "apps.core.celery_runtime.launcher" ]; then
    exec "$TEST_PYTHON" "$@"
fi
if [ "$*" = "manage.py migrate" ]; then
    if [ "$MIGRATE_RETURNCODE" -ne 0 ]; then
        echo "migration failed: schema conflict" >&2
    fi
    exit "$MIGRATE_RETURNCODE"
fi
exit 0
"""
    )
    python_stub.chmod(0o755)

    supervisor_stub = fake_bin / "supervisord"
    supervisor_stub.write_text(
        """#!/bin/bash
printf 'im=%s snmp=%s\\n' "$ENABLE_IM_LONG_CONNECTION" "$ENABLE_SNMP_TRAP_BRIDGE"
printf 'supervisord:%s\\n' "$*" >> "$COMMAND_LOG"
exit 0
"""
    )
    supervisor_stub.chmod(0o755)

    env = os.environ.copy()
    env.update(
        {
            "COMMAND_LOG": _bash_path(command_log),
            "INSTALL_APPS": install_apps,
            "ENABLE_CELERY": "true",
            "TEST_PYTHON": sys.executable,
            "MIGRATE_RETURNCODE": str(migrate_returncode),
            "NUMPY_RETURNCODE": str(numpy_returncode),
            "SUPERVISOR_CONF_DIR": _bash_path(supervisor_conf_dir),
            "PATH": f"{_bash_path(fake_bin)}:{env['PATH']}",
        }
    )
    bash_executable = _bash_executable()
    if bash_executable is None:
        pytest.skip("bash is required to execute startup.sh")
    bash_command = [bash_executable]
    if strict_mode:
        bash_command.append("-e")
    result = subprocess.run(
        [*bash_command, str(STARTUP_SCRIPT)],
        cwd=REPOSITORY_ROOT / "server",
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    commands = command_log.read_text().splitlines()
    return result, commands


def test_release_startup_stops_when_migration_fails(tmp_path):
    result, commands = _run_startup(tmp_path, migrate_returncode=42, strict_mode=True)

    assert result.returncode == 42
    assert "migration failed: schema conflict" in result.stderr
    assert "数据库迁移失败，停止启动" in result.stderr
    assert commands == ["python3:-c import numpy", "python3:manage.py migrate"]


def test_release_startup_stops_when_numpy_import_fails(tmp_path):
    result, commands = _run_startup(tmp_path, migrate_returncode=0, numpy_returncode=1, strict_mode=True)

    assert result.returncode == 1
    assert "NumPy was built with baseline optimizations (X86_V2)" in result.stderr
    assert "NumPy 导入失败，停止启动" in result.stderr
    assert "数据库迁移失败，停止启动" not in result.stderr
    assert commands == ["python3:-c import numpy"]


def test_release_startup_keeps_existing_success_path(tmp_path):
    result, commands = _run_startup(tmp_path, migrate_returncode=0)

    assert result.returncode == 0
    assert commands == [
        "python3:-c import numpy",
        "python3:manage.py migrate",
        "python3:manage.py createcachetable django_cache",
        "python3:manage.py batch_init --apps=opspilot",
        "python3:manage.py collectstatic --noinput",
        f"python3:-m apps.core.celery_runtime.launcher --supervisor {tmp_path / 'supervisor/celery.conf'}",
        "python3:-m apps.core.celery_runtime.launcher --check",
        "supervisord:-n",
    ]


def test_release_startup_supports_empty_install_apps_on_first_start(tmp_path):
    result, commands = _run_startup(tmp_path, migrate_returncode=0, install_apps="")

    assert result.returncode == 0
    assert "python3:manage.py batch_init --apps=" in commands
    assert commands[-1] == "supervisord:-n"


def test_release_startup_recovers_after_migration_is_fixed(tmp_path):
    failed, commands = _run_startup(tmp_path, migrate_returncode=42)
    recovered, commands_after_recovery = _run_startup(tmp_path, migrate_returncode=0)

    assert failed.returncode == 42
    assert recovered.returncode == 0
    assert commands_after_recovery[: len(commands)] == commands
    assert commands_after_recovery[-1] == "supervisord:-n"


def test_release_startup_is_repeatable_with_existing_state(tmp_path):
    first, first_commands = _run_startup(tmp_path, migrate_returncode=0)
    second, all_commands = _run_startup(tmp_path, migrate_returncode=0)

    assert first.returncode == 0
    assert second.returncode == 0
    assert all_commands == first_commands * 2


def test_release_startup_does_not_continue_after_existing_state_migration_conflict(tmp_path):
    succeeded, existing_commands = _run_startup(tmp_path, migrate_returncode=0)
    failed, all_commands = _run_startup(tmp_path, migrate_returncode=42)

    assert succeeded.returncode == 0
    assert failed.returncode == 42
    assert all_commands == [*existing_commands, "python3:-c import numpy", "python3:manage.py migrate"]


RELEASE_DIR = REPOSITORY_ROOT / "server/support-files/release"


def test_release_image_rebuilds_numpy_without_x86_v2_baseline():
    dockerfile = (RELEASE_DIR / "Dockerfile").read_text(encoding="utf-8")
    rebuild = (RELEASE_DIR / "rebuild_numpy.sh").read_text(encoding="utf-8")

    assert "rebuild_numpy.sh" in dockerfile
    assert "--no-binary=numpy" in rebuild
    assert "-Dcpu-baseline=none" in rebuild
    assert "__cpu_baseline__" in rebuild
    assert "X86_V2" in rebuild


def test_release_startup_removes_opspilot_celery_conf_when_opspilot_not_installed(tmp_path):
    result, commands = _run_startup(tmp_path, migrate_returncode=0, install_apps="system_mgmt,console_mgmt")
    conf_dir = tmp_path / "supervisor"

    assert result.returncode == 0
    assert commands[-1] == "supervisord:-n"
    assert not (conf_dir / "opspilot_celery.conf").exists()
    assert not (conf_dir / "consumer.conf").exists()
    assert (conf_dir / "celery.conf").exists()
    assert not (conf_dir / "job_celery.conf").exists()


def test_workflow_runtime_is_packaged_and_removed_when_app_is_not_installed(tmp_path):
    dockerfile = (RELEASE_DIR / "Dockerfile").read_text(encoding="utf-8")
    startup = STARTUP_SCRIPT.read_text(encoding="utf-8")

    assert "workflow_worker.conf" in dockerfile
    assert 'rm -f "$SUPERVISOR_CONF_DIR/workflow_worker.conf"' in startup

    result, commands = _run_startup(tmp_path, migrate_returncode=0, install_apps="system_mgmt,console_mgmt")

    assert result.returncode == 0
    assert commands[-1] == "supervisord:-n"
    assert not (tmp_path / "supervisor/workflow_worker.conf").exists()


def test_release_startup_keeps_workflow_runtime_when_app_is_installed(tmp_path):
    result, commands = _run_startup(
        tmp_path,
        migrate_returncode=0,
        install_apps="system_mgmt,workflow",
    )

    assert result.returncode == 0
    assert commands[-1] == "supervisord:-n"
    assert (tmp_path / "supervisor/workflow_worker.conf").exists()


@pytest.mark.parametrize(
    "installed,expected",
    [
        ("system_mgmt,opspilot", {"opspilot"}),
        ("system_mgmt,job_mgmt", {"job"}),
        ("system_mgmt", set()),
        ("", {"job", "opspilot"}),
    ],
)
def test_release_generates_only_installed_workers_with_single_queue_ownership(tmp_path, installed, expected):
    result, _ = _run_startup(tmp_path, migrate_returncode=0, install_apps=installed)
    assert result.returncode == 0, result.stderr
    directory = tmp_path / "supervisor"
    config = (directory / "celery.conf").read_text()
    assert config.count("[program:beat]") == 1
    assert config.count("[program:celery_") == 4 + len(expected)
    assert config.count("-Q job ") == int("job" in expected)
    assert config.count("-Q opspilot_channel,opspilot_wiki,opspilot_maintenance,opspilot_chat_parse ") == int("opspilot" in expected)
    assert "-Q state,patch_maintenance " in config
    assert "-Q background,celery,dashboard_report_render " in config
    assert not (directory / "opspilot_celery.conf").exists()
    assert not (directory / "job_celery.conf").exists()


def test_cmdb_transfer_uses_existing_celery_worker_without_extra_process():
    from celery import Celery

    from apps.core.celery_runtime.routing import configure_routes

    app = Celery("transfer-route", broker="memory://", fixups=[], set_as_current=False)
    configure_routes(app)

    result = subprocess.run(["make", "-n", "celery", "POOL=background"], cwd=REPOSITORY_ROOT / "server", capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "--worker background" in result.stdout
    route = app.amqp.router.route({}, "apps.cmdb.tasks.transfer.execute_transfer")
    assert route["queue"].name == "background"
    app.close()
    assert "cmdb_transfer_worker.conf" not in (RELEASE_DIR / "Dockerfile").read_text()
    assert not (RELEASE_DIR / "supervisor/cmdb_transfer_worker.conf").exists()


def test_release_capacity_check_includes_every_pool():
    result = subprocess.run(
        [sys.executable, "-m", "apps.core.celery_runtime.launcher", "--check"],
        env={**os.environ, "ENABLE_CELERY": "true", "INSTALL_APPS": ""},
        cwd=REPOSITORY_ROOT / "server", capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "执行池数=6" in result.stdout
    assert "最大并发=14" in result.stdout


@pytest.mark.parametrize(
    "install_apps,im,snmp,expected",
    [
        ("", None, None, "im=false snmp=false"),
        ("", "true", "true", "im=true snmp=true"),
        ("alerts, opspilot", "true", "false", "im=true snmp=false"),
        ("alerts,opspilot", "false", "true", "im=false snmp=true"),
        ("alerts", "true", "true", "im=false snmp=true"),
        ("opspilot", "true", "true", "im=true snmp=false"),
        ("system_mgmt", "true", "true", "im=false snmp=false"),
    ],
)
def test_optional_consumers_follow_installed_apps_and_flags(tmp_path, monkeypatch, install_apps, im, snmp, expected):
    for key, value in (("ENABLE_IM_LONG_CONNECTION", im), ("ENABLE_SNMP_TRAP_BRIDGE", snmp)):
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    result, commands = _run_startup(tmp_path, migrate_returncode=0, install_apps=install_apps, strict_mode=True)
    assert result.returncode == 0
    assert commands[-1] == "supervisord:-n"
    assert expected in result.stdout.splitlines()


def test_optional_consumers_can_be_reenabled_on_restart(tmp_path, monkeypatch):
    dockerfile = (RELEASE_DIR / "Dockerfile").read_text()
    conf_dir = tmp_path / "supervisor"
    conf_dir.mkdir()
    for name, command, flag in (
        ("opspilot_im_long_connection", "run_im_long_connection", "ENABLE_IM_LONG_CONNECTION"),
        ("snmp_trap_bridge", "snmp_trap_bridge", "ENABLE_SNMP_TRAP_BRIDGE"),
    ):
        assert f"/etc/supervisor/conf.d/{name}.conf" in dockerfile
        conf = shutil.copy(RELEASE_DIR / f"supervisor/{name}.conf", conf_dir)
        config = Path(conf).read_text()
        assert f"command=python3 manage.py {command}" in config
        assert f"autostart=%(ENV_{flag})s" in config
    for enabled in ("true", "false", "true"):
        monkeypatch.setenv("ENABLE_IM_LONG_CONNECTION", enabled)
        monkeypatch.setenv("ENABLE_SNMP_TRAP_BRIDGE", enabled)
        result, commands = _run_startup(tmp_path, migrate_returncode=0, install_apps="")
        assert result.returncode == 0
        assert commands[-1] == "supervisord:-n"
        assert f"im={enabled} snmp={enabled}" in result.stdout.splitlines()
        assert (conf_dir / "opspilot_im_long_connection.conf").exists()
        assert (conf_dir / "snmp_trap_bridge.conf").exists()
