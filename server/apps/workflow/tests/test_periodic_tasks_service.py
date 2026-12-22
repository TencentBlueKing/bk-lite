"""验证真实的 Beat 注册、消息过期和调度命令单轮执行。"""

import configparser
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from celery import Celery
from django.utils import timezone
from kombu.transport.memory import Channel

from apps.core.celery_runtime.routing import configure_routes


@pytest.mark.parametrize(
    "name,queue,seconds",
    [
        ("workflow_trigger_scheduler", "state", 15),
        ("workflow_artifact_cleanup", "background", 3600),
    ],
)
def test_workflow_beat_publishes_routed_expiring_messages(settings, monkeypatch, name, queue, seconds):
    from apps.workflow import tasks  # noqa: F401

    for variable in ("CELERY_BROKER_URL", "CELERY_BROKER_READ_URL", "CELERY_BROKER_WRITE_URL"):
        monkeypatch.delenv(variable, raising=False)
    entry = settings.CELERY_BEAT_SCHEDULE[name]
    assert entry["schedule"] == seconds
    app = Celery("workflow_test", broker="memory://", set_as_current=False, fixups=[])
    configure_routes(app)
    Channel.queues.clear()
    try:
        started = timezone.now()
        app.tasks[entry["task"]].apply_async(**entry.get("options", {}))
        with app.connection_for_read() as connection:
            message = connection.SimpleQueue(queue).get(block=False)
            assert message.headers["task"] == entry["task"]
            expires_at = datetime.fromisoformat(message.headers["expires"])
            assert started + timedelta(seconds=seconds) <= expires_at <= timezone.now() + timedelta(seconds=seconds)
            message.ack()
    finally:
        app.close()
        Channel.queues.clear()


@pytest.mark.django_db
def test_trigger_tick_runs_exactly_one_cycle(mocker):
    from apps.workflow import tasks

    calls = []
    steps = [
        "run_due_cron_triggers",
        "expire_due_interactions",
        "retry_pending_interaction_deliveries",
        "sync_active_executions",
        "dispatch_pending_async_callbacks",
    ]
    for index, method in enumerate(steps):

        def invoke(i=index):
            calls.append(i)
            return {}

        mocker.patch(f"apps.workflow.management.commands.run_workflow_trigger_scheduler.{method}", side_effect=invoke)
    tasks.run_trigger_scheduler()
    assert calls == list(range(5))


@pytest.mark.django_db
def test_cleanup_propagates_failure_and_next_tick_can_retry(mocker):
    from apps.workflow.tasks import cleanup_artifacts

    mocker.patch("apps.workflow.management.commands.run_workflow_artifact_cleanup_scheduler.close_old_connections")
    cleanup = mocker.patch(
        "apps.workflow.management.commands.run_workflow_artifact_cleanup_scheduler.cleanup_expired_artifacts",
        side_effect=[RuntimeError("storage unavailable"), {}],
    )
    with pytest.raises(RuntimeError, match="storage unavailable"):
        cleanup_artifacts()
    cleanup_artifacts()
    assert cleanup.call_args_list == [mocker.call(batch_size=100)] * 2


@pytest.mark.parametrize("enabled,beat,expected", [("true", "true", "false"), ("true", "false", "false"), ("false", "false", "true")])
def test_release_starts_local_schedulers_only_without_celery(tmp_path, enabled, beat, expected):
    if not shutil.which("bash") or os.name == "nt":
        pytest.skip("需要 Linux 容器启动脚本环境")
    release = Path("support-files/release")
    shutil.copy(release / "supervisor/workflow_worker.conf", tmp_path)
    python = tmp_path / "python3"
    python.write_text(f'#!/bin/sh\nif [ "$1" = "-m" ]; then exec "{sys.executable}" "$@"; fi\n')
    python.chmod(0o755)
    supervisord = tmp_path / "supervisord"
    supervisord.write_text('#!/bin/sh\nprintf "%s" "$WORKFLOW_LOCAL_SCHEDULERS" > "$SUPERVISOR_CONF_DIR/local"\n')
    supervisord.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "SUPERVISOR_CONF_DIR": str(tmp_path),
        "INSTALL_APPS": "workflow",
        "ENABLE_CELERY": enabled,
        "CELERY_RUN_BEAT": beat,
    }
    subprocess.run(["bash", str(release / "startup.sh")], env=env, check=True)
    local = (tmp_path / "local").read_text()
    assert local == expected
    config = configparser.ConfigParser(interpolation=None)
    config.read_string((tmp_path / "workflow_worker.conf").read_text() % {"ENV_WORKFLOW_LOCAL_SCHEDULERS": local, "ENV_PROJECT_DIR": "/apps"})
    assert config["program:workflow_worker"]["autostart"] == "true"
    assert config["program:workflow_trigger_scheduler"]["autostart"] == expected
    assert config["program:workflow_artifact_cleanup"]["autostart"] == expected
