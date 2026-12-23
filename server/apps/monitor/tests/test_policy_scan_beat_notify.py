"""空策略组入组和策略启停必须通知 Beat 重载调度表。"""

import pytest
from django_celery_beat.models import PeriodicTask, PeriodicTasks

from apps.monitor.models import (
    CollectConfig,
    Metric,
    MetricGroup,
    MonitorInstance,
    MonitorInstanceOrganization,
    MonitorObject,
    MonitorPlugin,
    PolicyTemplate,
)
from apps.monitor.services.policy_group import PolicyGroupService
from apps.monitor.services.policy_source_cleanup import PolicySourceCleanupService
from apps.monitor.views.monitor_policy import MonitorPolicyViewSet

pytestmark = pytest.mark.django_db


def _object():
    return MonitorObject.objects.create(name="BeatNotifyObj", level="base")


def _plugin(monitor_object):
    plugin = MonitorPlugin.objects.create(name="BeatNotifyPlugin", collector="Telegraf", collect_type="host")
    plugin.monitor_object.add(monitor_object)
    return plugin


def _template(monitor_object, plugin):
    metric_group, _ = MetricGroup.objects.get_or_create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        name="os",
    )
    Metric.objects.get_or_create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        name="cpu_usage_total",
        defaults={"metric_group": metric_group},
    )
    return PolicyTemplate.objects.create(
        key="builtin-beat-notify",
        scope_key="builtin",
        template_type=PolicyTemplate.TYPE_BUILTIN,
        organization=None,
        monitor_object=monitor_object,
        plugin=plugin,
        name="CPU",
        config={"metric_name": "cpu_usage_total", "threshold": [{"level": "warning", "value": 80, "method": ">="}]},
    )


def _instance(monitor_object, name):
    instance = MonitorInstance.objects.create(id=f"('{name}',)", name=name, monitor_object=monitor_object)
    MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=1)
    return instance


def _collect(instance, plugin):
    return CollectConfig.objects.create(
        id=f"cfg-{instance.name}-{plugin.name}",
        monitor_instance=instance,
        monitor_plugin=plugin,
        collector="Telegraf",
        collect_type="host",
    )


def test_first_join_and_last_leave_notify_beat():
    monitor_object = _object()
    plugin = _plugin(monitor_object)
    group = PolicyGroupService.create_from_templates(
        organization=1,
        monitor_object=monitor_object,
        name="空组首次入组",
        templates=[_template(monitor_object, plugin)],
    )
    policy = group.rules.get().policy
    task_name = f"scan_policy_task_{policy.id}"
    assert PeriodicTask.objects.get(name=task_name).enabled is False

    host = _instance(monitor_object, "beat-host")
    _collect(host, plugin)
    before_join = PeriodicTasks.last_change()

    PolicyGroupService.join(instance=host, group=group)

    assert PeriodicTask.objects.get(name=task_name).enabled is True
    after_join = PeriodicTasks.last_change()
    assert after_join is not None
    assert before_join is None or after_join > before_join

    before_leave = PeriodicTasks.last_change()
    PolicyGroupService.leave(instance=host)

    assert PeriodicTask.objects.get(name=task_name).enabled is False
    after_leave = PeriodicTasks.last_change()
    assert after_leave is not None
    assert before_leave is None or after_leave > before_leave


def test_policy_enable_change_notifies_beat(mocker):
    mocker.patch("apps.monitor.views.monitor_policy.AlertLifecycleNotifier")
    monitor_object = MonitorObject.objects.create(name="BeatEnableObj", level="base")
    from apps.monitor.models import MonitorPolicy

    policy = MonitorPolicy.objects.create(
        monitor_object=monitor_object,
        name="beat-enable",
        algorithm="max",
        query_condition={},
        source={"type": "instance", "values": ["('beat-host',)"]},
        group_by=[],
        enable=True,
    )
    view = MonitorPolicyViewSet()
    view.update_or_create_task(policy.id, {"type": "min", "value": 5})
    before = PeriodicTasks.last_change()

    view.handle_policy_enable_change(policy.id, True, False)

    assert PeriodicTask.objects.get(name=f"scan_policy_task_{policy.id}").enabled is False
    after = PeriodicTasks.last_change()
    assert after is not None
    assert before is None or after > before


def test_source_cleanup_disable_notifies_beat():
    monitor_object = MonitorObject.objects.create(
        name="BeatCleanupObj",
        level="base",
        instance_id_keys=["instance_id"],
    )
    from apps.monitor.models import MonitorPolicy

    policy = MonitorPolicy.objects.create(
        monitor_object=monitor_object,
        name="beat-cleanup",
        algorithm="max",
        query_condition={"type": "pmq", "query": "up"},
        source={"type": "instance", "values": ["('gone',)"]},
        group_by=["instance_id"],
        enable=True,
    )
    MonitorPolicyViewSet().update_or_create_task(policy.id, {"type": "min", "value": 5})
    before = PeriodicTasks.last_change()

    PolicySourceCleanupService.cleanup_by_instance_ids(["('gone',)"])

    policy.refresh_from_db()
    assert policy.enable is False
    assert PeriodicTask.objects.get(name=f"scan_policy_task_{policy.id}").enabled is False
    after = PeriodicTasks.last_change()
    assert after is not None
    assert before is None or after > before
