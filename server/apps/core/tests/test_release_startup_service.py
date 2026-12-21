import os
import shutil
import subprocess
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
    (supervisor_conf_dir / "opspilot_wecom_aibot_long_connection.conf").write_text(
        "[program:opspilot_wecom_aibot_long_connection]\n",
        encoding="utf-8",
    )
    (supervisor_conf_dir / "opspilot_feishu_long_connection.conf").write_text(
        "[program:opspilot_feishu_long_connection]\n",
        encoding="utf-8",
    )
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


def test_opspilot_celery_worker_is_packaged_without_default_worker_exclude():
    dockerfile = (RELEASE_DIR / "Dockerfile").read_text(encoding="utf-8")
    from apps.core.celery_runtime.config import RuntimeConfig
    from apps.core.tests.test_celery_runtime_pure import runtime_env

    celery_conf = RuntimeConfig.from_env(runtime_env()).supervisor_config()
    opspilot_conf = (RELEASE_DIR / "supervisor/opspilot_celery.conf").read_text(encoding="utf-8")
    startup = STARTUP_SCRIPT.read_text(encoding="utf-8")

    assert "opspilot_celery.conf" in dockerfile
    assert "opspilot_wecom_aibot_long_connection.conf" in dockerfile
    assert "opspilot_feishu_long_connection.conf" in dockerfile
    assert "-X" not in celery_conf
    assert "opspilot_channel" not in celery_conf
    assert "--pool=prefork" in celery_conf
    assert "--pool threads" not in celery_conf
    assert "--pool prefork" in opspilot_conf
    assert "-Q opspilot_channel,opspilot_wiki,opspilot_maintenance,opspilot_chat_parse" in opspilot_conf
    assert 'rm -f "$SUPERVISOR_CONF_DIR/opspilot_celery.conf"' in startup
    assert 'rm -f "$SUPERVISOR_CONF_DIR/opspilot_wecom_aibot_long_connection.conf"' in startup
    assert 'rm -f "$SUPERVISOR_CONF_DIR/opspilot_feishu_long_connection.conf"' in startup
    assert "SUPERVISOR_CONF_DIR=${SUPERVISOR_CONF_DIR:-/etc/supervisor/conf.d}" in startup


def test_release_startup_removes_opspilot_celery_conf_when_opspilot_not_installed(tmp_path):
    result, commands = _run_startup(tmp_path, migrate_returncode=0, install_apps="system_mgmt,console_mgmt")
    conf_dir = tmp_path / "supervisor"

    assert result.returncode == 0
    assert commands[-1] == "supervisord:-n"
    assert "删除 opspilot 专用 supervisor 配置" in result.stdout
    assert not (conf_dir / "opspilot_celery.conf").exists()
    assert not (conf_dir / "opspilot_wecom_aibot_long_connection.conf").exists()
    assert not (conf_dir / "opspilot_feishu_long_connection.conf").exists()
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


def test_release_startup_keeps_opspilot_celery_conf_when_opspilot_installed(tmp_path):
    result, _commands = _run_startup(tmp_path, migrate_returncode=0, install_apps="system_mgmt,console_mgmt,opspilot")
    conf_dir = tmp_path / "supervisor"

    assert result.returncode == 0
    assert (conf_dir / "opspilot_celery.conf").exists()
    assert (conf_dir / "opspilot_wecom_aibot_long_connection.conf").exists()
    assert (conf_dir / "opspilot_feishu_long_connection.conf").exists()
    assert (conf_dir / "consumer.conf").exists()
    assert (conf_dir / "celery.conf").exists()
    assert not (conf_dir / "job_celery.conf").exists()


def test_release_startup_keeps_opspilot_celery_conf_when_install_apps_empty(tmp_path):
    result, _commands = _run_startup(tmp_path, migrate_returncode=0, install_apps="")
    conf_dir = tmp_path / "supervisor"

    assert result.returncode == 0
    assert (conf_dir / "opspilot_celery.conf").exists()
    assert (conf_dir / "opspilot_wecom_aibot_long_connection.conf").exists()
    assert (conf_dir / "opspilot_feishu_long_connection.conf").exists()
    assert (conf_dir / "job_celery.conf").exists()


def test_job_celery_worker_consumes_job_queue_and_follows_install(tmp_path):
    dockerfile = (RELEASE_DIR / "Dockerfile").read_text(encoding="utf-8")
    job_conf = (RELEASE_DIR / "supervisor/job_celery.conf").read_text(encoding="utf-8")
    celery_conf = (RELEASE_DIR / "supervisor/celery.conf").read_text(encoding="utf-8")
    startup = STARTUP_SCRIPT.read_text(encoding="utf-8")

    assert "job_celery.conf" in dockerfile
    assert "-Q job " in job_conf
    assert "--pool prefork" in job_conf
    assert "-Q" not in celery_conf
    assert 'rm -f "$SUPERVISOR_CONF_DIR/job_celery.conf"' in startup
    assert "JOB_CELERY_CONCURRENCY=${JOB_CELERY_CONCURRENCY:-2}" in startup

    removed, _commands = _run_startup(tmp_path, migrate_returncode=0, install_apps="system_mgmt,opspilot")
    assert removed.returncode == 0
    assert not (tmp_path / "supervisor/job_celery.conf").exists()

    kept, _commands = _run_startup(tmp_path, migrate_returncode=0, install_apps="system_mgmt,job_mgmt")
    assert kept.returncode == 0
    assert (tmp_path / "supervisor/job_celery.conf").exists()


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


def test_release_celery_workers_use_prefork_and_child_recycle():
    worker_confs = [
        RELEASE_DIR / "supervisor/job_celery.conf",
        RELEASE_DIR / "supervisor/opspilot_celery.conf",
        RELEASE_DIR / "supervisor/dashboard_report_render_worker.conf",
        RELEASE_DIR / "supervisor/patch_maintenance.conf",
    ]
    recycle_flags = (
        "--pool prefork",
        "--max-tasks-per-child=%(ENV_CELERY_MAX_TASKS_PER_CHILD)s",
        "--max-memory-per-child=%(ENV_CELERY_MAX_MEMORY_PER_CHILD)s",
    )
    for conf_path in worker_confs:
        content = conf_path.read_text(encoding="utf-8")
        assert "--pool threads" not in content
        for flag in recycle_flags:
            assert flag in content, f"{conf_path.name} missing {flag}"

    startup = STARTUP_SCRIPT.read_text(encoding="utf-8")
    assert "export CELERY_CONCURRENCY=" not in startup
    assert "CELERY_MAX_TASKS_PER_CHILD=${CELERY_MAX_TASKS_PER_CHILD:-200}" in startup
    assert "CELERY_MAX_MEMORY_PER_CHILD=${CELERY_MAX_MEMORY_PER_CHILD:-512000}" in startup

    from apps.core.celery_runtime.config import RuntimeConfig
    from apps.core.tests.test_celery_runtime_pure import runtime_env

    beat = RuntimeConfig.from_env(runtime_env()).supervisor_config().split("[program:beat]", 1)[1]
    assert "--max-tasks-per-child" not in beat
    assert "--max-memory-per-child" not in beat
    assert "--pool" not in beat
