"""策略生命周期和批量创建的行为测试。"""

from types import SimpleNamespace

import pytest

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.monitor.models import MonitorAlert, MonitorAlertMetricSnapshot, MonitorEvent
from apps.monitor.models.monitor_object import MonitorObject
from apps.monitor.models.monitor_policy import MonitorPolicy, PolicyOrganization
from apps.monitor.services import policy_lifecycle
from apps.monitor.views.monitor_policy import MonitorPolicyViewSet

pytestmark = pytest.mark.django_db


def _vs():
    return MonitorPolicyViewSet()


def _policy_obj(**kwargs):
    base = dict(
        enable_alerts=["threshold"],
        source={"type": "instance", "values": ["b", "a"]},
        group_by=["instance_id"],
        query_condition={"type": "pmq", "query": "up"},
        monitor_object_id=1,
        collect_type="snmp",
    )
    base.update(kwargs)
    return SimpleNamespace(**base)


class TestIsNoDataAlertEnabled:
    def test_true(self):
        assert policy_lifecycle.is_no_data_alert_enabled(["no_data"]) is True

    def test_false(self):
        assert policy_lifecycle.is_no_data_alert_enabled(["threshold"]) is False

    def test_missing_alerts(self):
        assert policy_lifecycle.is_no_data_alert_enabled(None) is False


class TestNormalizeBaselineSource:
    def test_sorts_values(self):
        out = policy_lifecycle._normalize_baseline_source({"type": "instance", "values": ["b", "a", "c"]})
        assert out["values"] == ["a", "b", "c"]

    def test_empty_source(self):
        assert policy_lifecycle._normalize_baseline_source(None) == {}

    def test_non_dict_passthrough(self):
        assert policy_lifecycle._normalize_baseline_source("x") == "x"


class TestBaselineState:
    def test_get_state_normalizes_source(self):
        state = policy_lifecycle.get_baseline_state(_policy_obj())
        assert state["source"]["values"] == ["a", "b"]
        assert state["monitor_object"] == 1

    def test_missing_alerts(self):
        assert policy_lifecycle.get_baseline_state(None) == {}

    def test_state_changed(self):
        old = policy_lifecycle.get_baseline_state(_policy_obj())
        changed = _policy_obj(group_by=["instance_id", "device"])
        assert policy_lifecycle.baseline_state_changed(old, changed) is True
        assert policy_lifecycle.baseline_state_changed(old, _policy_obj()) is False

    def test_state_changed_empty_inputs(self):
        assert policy_lifecycle.baseline_state_changed({}, _policy_obj()) is False


class TestShouldUpdateBaselines:
    def test_both_disabled_false(self):
        old = _policy_obj(enable_alerts=["threshold"])
        new = _policy_obj(enable_alerts=["threshold"])
        assert policy_lifecycle.should_update_policy_baselines(old, policy_lifecycle.get_baseline_state(old), new) is False

    def test_toggle_enables_update(self):
        old = _policy_obj(enable_alerts=["threshold"])
        new = _policy_obj(enable_alerts=["no_data"])
        assert policy_lifecycle.should_update_policy_baselines(old, policy_lifecycle.get_baseline_state(old), new) is True

    def test_state_change_when_both_enabled(self):
        old = _policy_obj(enable_alerts=["no_data"])
        new = _policy_obj(enable_alerts=["no_data"], group_by=["x"])
        assert policy_lifecycle.should_update_policy_baselines(old, policy_lifecycle.get_baseline_state(old), new) is True


class TestConfigChangeReason:
    def test_scope_changed(self):
        old = policy_lifecycle.get_baseline_state(_policy_obj())
        new = _policy_obj(source={"type": "instance", "values": ["z"]})
        assert policy_lifecycle.get_policy_config_change_reason(old, new) == "policy_scope_changed"

    def test_group_by_changed(self):
        old = policy_lifecycle.get_baseline_state(_policy_obj())
        new = _policy_obj(group_by=["x"])
        assert policy_lifecycle.get_policy_config_change_reason(old, new) == "policy_group_by_changed"

    def test_query_condition_changed(self):
        old = policy_lifecycle.get_baseline_state(_policy_obj())
        new = _policy_obj(query_condition={"type": "pmq", "query": "down"})
        assert policy_lifecycle.get_policy_config_change_reason(old, new) == "policy_query_condition_changed"

    def test_monitor_target_changed(self):
        old = policy_lifecycle.get_baseline_state(_policy_obj())
        new = _policy_obj(collect_type="trap")
        assert policy_lifecycle.get_policy_config_change_reason(old, new) == "policy_monitor_target_changed"

    def test_no_change(self):
        old = policy_lifecycle.get_baseline_state(_policy_obj())
        assert policy_lifecycle.get_policy_config_change_reason(old, _policy_obj()) == ""


class TestFormatCrontab:
    def test_min(self):
        cron = policy_lifecycle.format_crontab({"type": "min", "value": 5})
        assert cron.minute == "*/5"

    def test_hour(self):
        cron = policy_lifecycle.format_crontab({"type": "hour", "value": 2})
        assert cron.hour == "*/2"

    def test_day(self):
        cron = policy_lifecycle.format_crontab({"type": "day", "value": 1})
        assert cron.day_of_month == "*/1"

    def test_invalid_raises(self):
        with pytest.raises(BaseAppException):
            policy_lifecycle.format_crontab({"type": "week", "value": 1})

    def test_reuses_oldest_when_duplicates_exist(self):
        from django.utils import timezone
        from django_celery_beat.models import CrontabSchedule

        fields = {
            "minute": "*/7",
            "hour": "*",
            "day_of_month": "*",
            "month_of_year": "*",
            "day_of_week": "*",
            "timezone": timezone.get_current_timezone(),
        }
        first = CrontabSchedule.objects.create(**fields)
        CrontabSchedule.objects.create(**fields)

        cron = policy_lifecycle.format_crontab({"type": "min", "value": 7})

        assert cron.id == first.id
        assert CrontabSchedule.objects.filter(minute="*/7").count() == 2

    def test_creates_when_missing(self):
        from django_celery_beat.models import CrontabSchedule

        cron = policy_lifecycle.format_crontab({"type": "hour", "value": 3})

        assert (cron.minute, cron.hour) == ("0", "*/3")
        assert CrontabSchedule.objects.filter(hour="*/3").count() == 1


class TestCloseAlerts:
    def test_no_alerts_noop(self, mocker):
        notifier = mocker.patch("apps.monitor.services.policy_lifecycle.AlertLifecycleNotifier")
        policy_lifecycle.close_alerts(_policy_obj(), [], "system", "reason")
        notifier.assert_not_called()

    def test_closes_and_notifies(self, mocker, django_capture_on_commit_callbacks):
        notifier = mocker.patch("apps.monitor.services.policy_lifecycle.AlertLifecycleNotifier")
        obj = MonitorObject.objects.create(name="CAObj", level="base")
        policy = MonitorPolicy.objects.create(
            monitor_object=obj,
            name="p",
            algorithm="max",
            query_condition={},
            source={},
            group_by=[],
        )
        alert = MonitorAlert.objects.create(
            policy_id=policy.id,
            monitor_instance_id="h1",
            status="new",
        )
        with django_capture_on_commit_callbacks(execute=True):
            policy_lifecycle.close_alerts(policy, [alert], "admin", "manual")
        alert.refresh_from_db()
        assert alert.status == "closed"
        assert alert.operator == "admin"
        assert alert.alert_center_notified is False
        notifier.return_value.notify_alerts.assert_called_once()
        closed_events = MonitorEvent.objects.filter(alert_id=alert.id, action=MonitorEvent.Action.CLOSED)
        assert closed_events.count() == 1
        assert MonitorAlertMetricSnapshot.objects.filter(alert_id=alert.id).count() == 0

    def test_skips_recovered_alert(self, mocker):
        notifier = mocker.patch("apps.monitor.services.policy_lifecycle.AlertLifecycleNotifier")
        obj = MonitorObject.objects.create(name="CASkipObj", level="base")
        policy = MonitorPolicy.objects.create(
            monitor_object=obj,
            name="p",
            algorithm="max",
            query_condition={},
            source={},
            group_by=[],
        )
        alert = MonitorAlert.objects.create(
            policy_id=policy.id,
            monitor_instance_id="h1",
            status="recovered",
        )
        policy_lifecycle.close_alerts(policy, [alert], "admin", "manual")
        alert.refresh_from_db()
        assert alert.status == "recovered"
        assert MonitorEvent.objects.filter(alert_id=alert.id, action=MonitorEvent.Action.CLOSED).count() == 0
        notifier.assert_not_called()


class TestHandlePolicyEnableChange:
    def test_no_change_noop(self, mocker):
        spy = mocker.patch.object(MonitorPolicy.objects, "filter")
        policy_lifecycle.handle_policy_enable_change(1, True, True)
        spy.assert_not_called()

    def test_disable_closes_alerts(self, mocker):
        mocker.patch("apps.monitor.services.policy_lifecycle.AlertLifecycleNotifier")
        obj = MonitorObject.objects.create(name="HPECObj", level="base")
        policy = MonitorPolicy.objects.create(
            monitor_object=obj,
            name="p",
            algorithm="max",
            query_condition={},
            source={},
            group_by=[],
        )
        alert = MonitorAlert.objects.create(policy_id=policy.id, monitor_instance_id="h1", status="new")
        policy_lifecycle.handle_policy_enable_change(policy.id, True, False)
        alert.refresh_from_db()
        assert alert.status == "closed"
        assert MonitorEvent.objects.filter(alert_id=alert.id, action=MonitorEvent.Action.CLOSED).count() == 1

    def test_enable_sets_last_run_time(self):
        obj = MonitorObject.objects.create(name="HPECObj2", level="base")
        policy = MonitorPolicy.objects.create(
            monitor_object=obj,
            name="p",
            algorithm="max",
            query_condition={},
            source={},
            group_by=[],
            last_run_time=None,
        )
        policy_lifecycle.handle_policy_enable_change(policy.id, False, True)
        policy.refresh_from_db()
        assert policy.last_run_time is not None

    def test_enable_toggle_syncs_periodic_task(self, mocker):
        """停用策略必须同步停掉 Beat 派发，重新启用再恢复（issue #5777 P2）。"""
        from django_celery_beat.models import PeriodicTask

        mocker.patch("apps.monitor.services.policy_lifecycle.AlertLifecycleNotifier")
        obj = MonitorObject.objects.create(name="HPECObj3", level="base")
        policy = MonitorPolicy.objects.create(
            monitor_object=obj,
            name="p",
            algorithm="max",
            query_condition={},
            source={},
            group_by=[],
            enable=True,
        )
        policy_lifecycle.update_or_create_task(policy.id, {"type": "min", "value": 5})
        task_name = f"scan_policy_task_{policy.id}"
        assert PeriodicTask.objects.get(name=task_name).enabled is True

        MonitorPolicy.objects.filter(id=policy.id).update(enable=False)
        policy_lifecycle.handle_policy_enable_change(policy.id, True, False)
        assert PeriodicTask.objects.get(name=task_name).enabled is False

        # 停用状态下修改 schedule，不得把任务重新派发
        policy_lifecycle.update_or_create_task(policy.id, {"type": "min", "value": 10})
        task = PeriodicTask.objects.get(name=task_name)
        assert task.enabled is False
        assert task.crontab.minute == "*/10"

        MonitorPolicy.objects.filter(id=policy.id).update(enable=True)
        policy_lifecycle.handle_policy_enable_change(policy.id, False, True)
        assert PeriodicTask.objects.get(name=task_name).enabled is True

    def test_enable_without_instances_stays_undispatched(self, mocker):
        from django_celery_beat.models import PeriodicTask

        mocker.patch("apps.monitor.services.policy_lifecycle.AlertLifecycleNotifier")
        obj = MonitorObject.objects.create(name="HPECObj4", level="base")
        policy = MonitorPolicy.objects.create(
            monitor_object=obj,
            name="p",
            algorithm="max",
            query_condition={},
            source={"type": "instance", "values": []},
            group_by=[],
            enable=False,
        )
        policy_lifecycle.update_or_create_task(policy.id, {"type": "min", "value": 5})
        PeriodicTask.objects.filter(name=f"scan_policy_task_{policy.id}").update(enabled=False)
        MonitorPolicy.objects.filter(id=policy.id).update(enable=True)
        policy_lifecycle.handle_policy_enable_change(policy.id, False, True)
        assert PeriodicTask.objects.get(name=f"scan_policy_task_{policy.id}").enabled is False


class TestGetBulkPolicyAssets:
    def test_empty_ids(self):
        assert _vs().get_bulk_policy_assets(1, []) == []

    def test_missing_asset_raises(self):
        obj = MonitorObject.objects.create(name="BulkObj", level="base")
        with pytest.raises(BaseAppException):
            _vs().get_bulk_policy_assets(obj.id, ["('missing',)"])

    def test_returns_assets_with_orgs(self):
        from apps.monitor.models import MonitorInstance, MonitorInstanceOrganization

        obj = MonitorObject.objects.create(name="BulkObj2", level="base")
        inst = MonitorInstance.objects.create(id="('h1',)", name="h1", monitor_object=obj)
        MonitorInstanceOrganization.objects.create(monitor_instance=inst, organization=7)
        assets = _vs().get_bulk_policy_assets(obj.id, ["('h1',)"])
        assert len(assets) == 1
        assert assets[0]["instance_id"] == "('h1',)"
        assert assets[0]["organizations"] == [7]


class TestEnrichBulkPolicyTemplates:
    def test_missing_metric_name_raises(self):
        obj = MonitorObject.objects.create(name="EnrichObj", level="base")
        with pytest.raises(BaseAppException):
            _vs().enrich_bulk_policy_templates(obj.id, [{}])

    def test_metric_not_found_raises(self):
        obj = MonitorObject.objects.create(name="EnrichObj2", level="base")
        with pytest.raises(BaseAppException):
            _vs().enrich_bulk_policy_templates(obj.id, [{"metric_name": "nope"}])

    def test_enriches_with_metric_id_and_unit(self):
        from apps.monitor.models.monitor_metrics import Metric, MetricGroup
        from apps.monitor.models.plugin import MonitorPlugin

        obj = MonitorObject.objects.create(name="EnrichObj3", level="base")
        plugin = MonitorPlugin.objects.create(name="EnrichPlugin")
        group = MetricGroup.objects.create(monitor_object=obj, monitor_plugin=plugin, name="g")
        metric = Metric.objects.create(
            monitor_object=obj,
            monitor_plugin=plugin,
            metric_group=group,
            name="cpu",
            unit="percent",
        )
        out = _vs().enrich_bulk_policy_templates(obj.id, [{"metric_name": "cpu"}])
        assert out[0]["metric_id"] == metric.id
        assert out[0]["metric_unit"] == "percent"

    def test_none_unit_normalized_to_empty(self):
        from apps.monitor.models.monitor_metrics import Metric, MetricGroup
        from apps.monitor.models.plugin import MonitorPlugin

        obj = MonitorObject.objects.create(name="EnrichObj4", level="base")
        plugin = MonitorPlugin.objects.create(name="EnrichPlugin4")
        group = MetricGroup.objects.create(monitor_object=obj, monitor_plugin=plugin, name="g")
        Metric.objects.create(
            monitor_object=obj,
            monitor_plugin=plugin,
            metric_group=group,
            name="cnt",
            unit="none",
        )
        out = _vs().enrich_bulk_policy_templates(obj.id, [{"metric_name": "cnt"}])
        assert out[0]["metric_unit"] == ""


class TestUpdatePolicyOrganizations:
    def test_syncs_org_diff(self):
        obj = MonitorObject.objects.create(name="UPOObj", level="base")
        policy = MonitorPolicy.objects.create(
            monitor_object=obj,
            name="p",
            algorithm="max",
            query_condition={},
            source={},
            group_by=[],
        )
        PolicyOrganization.objects.create(policy=policy, organization=1)
        PolicyOrganization.objects.create(policy=policy, organization=2)
        policy_lifecycle.update_policy_organizations(policy.id, [2, 3])
        orgs = set(PolicyOrganization.objects.filter(policy_id=policy.id).values_list("organization", flat=True))
        assert orgs == {2, 3}


class TestSecondSchedule:
    def test_reuses_oldest_interval(self):
        from django_celery_beat.models import IntervalSchedule

        first = IntervalSchedule.objects.create(every=15, period=IntervalSchedule.SECONDS)
        IntervalSchedule.objects.create(every=15, period=IntervalSchedule.SECONDS)

        interval = policy_lifecycle.format_interval({"type": "sec", "value": 15})

        assert interval.id == first.id
        assert IntervalSchedule.objects.filter(every=15, period=IntervalSchedule.SECONDS).count() == 2

    def test_seconds_task_has_only_interval_and_disabled_policy_stays_off(self):
        from django_celery_beat.models import IntervalSchedule, PeriodicTask

        obj = MonitorObject.objects.create(name="SecTaskObj", level="base")
        policy = MonitorPolicy.objects.create(
            monitor_object=obj,
            name="p",
            algorithm="max",
            query_condition={},
            source={"type": "instance", "values": ["h1"]},
            group_by=[],
            enable=False,
        )
        policy_lifecycle.update_or_create_task(policy.id, {"type": "sec", "value": 15})
        task = PeriodicTask.objects.select_related("interval", "crontab").get(name=f"scan_policy_task_{policy.id}")
        assert task.enabled is False
        assert task.interval.every == 15
        assert task.interval.period == IntervalSchedule.SECONDS
        assert task.crontab_id is None

        policy_lifecycle.update_or_create_task(policy.id, {"type": "min", "value": 5})
        task = PeriodicTask.objects.select_related("interval", "crontab").get(name=f"scan_policy_task_{policy.id}")
        assert task.enabled is False
        assert task.interval_id is None
        assert task.crontab.minute == "*/5"
