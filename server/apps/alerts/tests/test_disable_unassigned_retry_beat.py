"""启动初始化停用未分派周期兜底：只在任务仍启用时写库。"""

import sys
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django_celery_beat.models import CrontabSchedule, PeriodicTask

from apps.alerts.config import CELERY_BEAT_SCHEDULE
from apps.core import celery as celery_mod
from apps.core.management.commands.batch_init import Command

SEED_COMMANDS = {
    "init_alert_sources",
    "init_alert_levels",
    "init_system_settings",
    "init_alert_rules",
    "init_itsm_integration",
    "backfill_alert_dimensions",
    "backfill_event_default_team",
}


def _make_task(name, enabled=True):
    schedule, _ = CrontabSchedule.objects.get_or_create(
        minute="*/5",
        hour="*",
        day_of_week="*",
        day_of_month="*",
        month_of_year="*",
    )
    return PeriodicTask.objects.create(
        name=name,
        task=f"apps.alerts.tasks.tasks.{name}",
        crontab=schedule,
        enabled=enabled,
    )


def _init_alerts_without_seed_commands(monkeypatch):
    real_call_command = call_command

    def _call_command(name, *args, **kwargs):
        if name in SEED_COMMANDS:
            return None
        return real_call_command(name, *args, **kwargs)

    monkeypatch.setattr(
        "apps.core.management.commands.batch_init.call_command",
        _call_command,
    )
    cmd = Command()
    cmd.stdout = SimpleNamespace(write=lambda *_args, **_kwargs: None)
    cmd._init_alerts()


@pytest.mark.django_db
def test_init_alerts_disables_existing_unassigned_retry_beat_task(monkeypatch, settings):
    settings.IS_USE_CELERY = True
    retry = _make_task("beat_retry_unassigned_assignment", enabled=True)
    sibling = _make_task("beat_close_alert", enabled=True)

    _init_alerts_without_seed_commands(monkeypatch)

    retry.refresh_from_db()
    sibling.refresh_from_db()
    assert retry.enabled is False
    assert sibling.enabled is True


@pytest.mark.django_db
def test_disable_skips_missing_or_already_disabled_retry_task(settings):
    settings.IS_USE_CELERY = True
    call_command("disable_unassigned_assignment_retry_beat")

    disabled = _make_task("beat_retry_unassigned_assignment", enabled=False)
    changed_at = disabled.date_changed
    call_command("disable_unassigned_assignment_retry_beat")

    disabled.refresh_from_db()
    assert disabled.enabled is False
    assert disabled.date_changed == changed_at
    assert PeriodicTask.objects.filter(name="beat_retry_unassigned_assignment").count() == 1


@pytest.mark.django_db
def test_beat_setup_does_not_reenable_disabled_unassigned_retry(mocker, settings):
    settings.IS_USE_CELERY = True
    retry = _make_task("beat_retry_unassigned_assignment", enabled=True)
    call_command("disable_unassigned_assignment_retry_beat")

    settings.CELERY_BEAT_SCHEDULE = CELERY_BEAT_SCHEDULE
    settings.CELERY_BEAT_SCHEDULE_COMPLETE = True
    settings.CELERY_BEAT_SCHEDULE_RECONCILE_MODE = "shadow"
    fake_sys = mocker.MagicMock()
    fake_sys.modules = {name: module for name, module in sys.modules.items() if name != "pytest"}
    mocker.patch.object(celery_mod, "sys", fake_sys)

    celery_mod.setup_periodic_tasks(sender=None)

    retry.refresh_from_db()
    assert retry.enabled is False
    assert PeriodicTask.objects.get(name="beat_close_alert").enabled is True
    assert "beat_retry_unassigned_assignment" not in CELERY_BEAT_SCHEDULE
