import pytest

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.monitor.management.services.plugin_migrate import _cleanup_orphan_objects
from apps.monitor.models import MonitorPlugin
from apps.monitor.models.monitor_metrics import Metric, MetricGroup
from apps.monitor.models.monitor_object import MonitorObject
from apps.monitor.services.collector_release_plugin import CollectorReleasePluginService
from apps.monitor.services.plugin import MonitorPluginService

pytestmark = pytest.mark.django_db


def _metric(name, query):
    return {
        "metric_group": "default",
        "name": name,
        "display_name": name,
        "query": query,
        "unit": "",
        "data_type": "gauge",
        "description": "",
        "instance_id_keys": ["instance_id"],
    }


def _object_body(name, query):
    return {
        "name": name,
        "description": "",
        "instance_id_keys": ["instance_id"],
        "metrics": [_metric("cpu_usage_total", query)],
    }


def _payload(plugin, collect_type, status_query, *, object_name=None, objects=None, version="0.5.3"):
    metrics = {
        "plugin": plugin,
        "plugin_desc": "pack desc",
        "status_query": status_query,
        "collector": "Telegraf",
        "collect_type": collect_type,
    }
    if objects is None:
        metrics.update(_object_body(object_name, status_query))
    else:
        metrics["is_compound_object"] = True
        metrics["objects"] = objects
    return {
        "collector": "Telegraf",
        "collect_type": collect_type,
        "version": version,
        "metrics": metrics,
        "ui": {},
        "templates": [],
    }


def _seed_plugin(plugin_name, object_names, collect_type, query, status_query):
    plugin = MonitorPlugin.objects.create(
        name=plugin_name,
        description="original plugin",
        status_query=status_query,
        collector="Telegraf",
        collect_type=collect_type,
        is_pre=True,
    )
    objects = []
    metrics = []
    for object_name in object_names:
        monitor_object = MonitorObject.objects.create(
            name=object_name,
            description="original object",
            instance_id_keys=["instance_id"],
            is_builtin=True,
        )
        objects.append(monitor_object)
        group = MetricGroup.objects.create(monitor_object=monitor_object, monitor_plugin=plugin, name="default")
        metrics.append(
            Metric.objects.create(
                monitor_object=monitor_object,
                monitor_plugin=plugin,
                metric_group=group,
                name="cpu_usage_total",
                display_name="CPU",
                query=query,
                unit="",
                data_type="gauge",
                description="original metric",
                instance_id_keys=["instance_id"],
                is_pre=True,
            )
        )
    plugin.monitor_object.add(*objects)
    return plugin, objects, metrics


def _assert_plugin_untouched(plugin, objects, metrics, collect_type, status_query, query):
    plugin.refresh_from_db()
    assert plugin.description == "original plugin"
    assert plugin.status_query == status_query
    assert plugin.collect_type == collect_type
    assert plugin.collector == "Telegraf"
    assert set(plugin.monitor_object.values_list("name", flat=True)) == {item.name for item in objects}
    for monitor_object in objects:
        assert MonitorObject.objects.filter(pk=monitor_object.pk, name=monitor_object.name).exists()
    for metric in metrics:
        metric.refresh_from_db()
        assert metric.query == query
        assert metric.description == "original metric"
    _cleanup_orphan_objects()
    for monitor_object in objects:
        assert MonitorObject.objects.filter(pk=monitor_object.pk).exists()
    for metric in metrics:
        assert Metric.objects.filter(pk=metric.pk, query=query).exists()


def test_pack_import_rejects_cross_object_name_collision_without_replacing_plugin(monkeypatch):
    plugin, objects, metrics = _seed_plugin("Telegraf", ["Host"], "host", "original_query", "original_status")
    logged = []
    monkeypatch.setattr(
        "apps.monitor.services.collector_release_plugin.logger.exception",
        lambda *args, **kwargs: logged.append(args),
    )

    with pytest.raises(BaseAppException) as exc_info:
        CollectorReleasePluginService.import_from_pack(
            _payload("Telegraf", "host", "incoming_status", object_name="Redis", version="0.5.2")
        )

    assert logged == []

    message = str(exc_info.value)
    assert "Telegraf" in message
    assert "库中原关联对象：Host" in message
    assert "采集包声明对象：Redis" in message
    assert "采集类型" not in message
    assert not MonitorObject.objects.filter(name="Redis").exists()
    assert not Metric.objects.filter(query="incoming_status").exists()
    _assert_plugin_untouched(plugin, objects, metrics, "host", "original_status", "original_query")


def test_pack_import_rejects_collect_type_collision_without_replacing_plugin():
    plugin, objects, metrics = _seed_plugin("Host", ["Host"], "host", "original_query", "original_status")

    with pytest.raises(BaseAppException) as exc_info:
        CollectorReleasePluginService.import_from_pack(
            _payload("Host", "snmp", "incoming_status", object_name="Host", version="0.5.2")
        )

    message = str(exc_info.value)
    assert "「Host」" in message
    assert "库中原采集类型：host" in message
    assert "采集包声明采集类型：snmp" in message
    assert "关联对象" not in message
    assert Metric.objects.filter(query="incoming_status").count() == 0
    _assert_plugin_untouched(plugin, objects, metrics, "host", "original_status", "original_query")


def test_pack_import_upgrades_same_object_and_collect_type():
    plugin, objects, metrics = _seed_plugin("Host", ["Host"], "host", "original_query", "original_status")

    result = CollectorReleasePluginService.import_from_pack(
        _payload("Host", "host", "upgraded_status", object_name="Host", version="0.5.3")
    )

    plugin.refresh_from_db()
    assert result["plugin"] == "Host"
    assert result["pack_version"] == "0.5.3"
    assert plugin.pack_version == "0.5.3"
    assert plugin.status_query == "upgraded_status"
    assert plugin.collect_type == "host"
    assert plugin.collector == "Telegraf"
    assert set(plugin.monitor_object.values_list("name", flat=True)) == {"Host"}
    metrics[0].refresh_from_db()
    assert metrics[0].query == "upgraded_status"
    _cleanup_orphan_objects()
    assert MonitorObject.objects.filter(pk=objects[0].pk, name="Host").exists()
    assert Metric.objects.filter(pk=metrics[0].pk, monitor_plugin=plugin).exists()


def test_pack_import_upgrades_compound_plugin_when_object_set_matches():
    plugin, objects, metrics = _seed_plugin(
        "Host",
        ["Host", "Process"],
        "host",
        "original_query",
        "original_status",
    )
    objects_payload = [
        {**_object_body("Process", "child_query"), "level": "derivative"},
        {**_object_body("Host", "base_query"), "level": "base"},
    ]

    result = CollectorReleasePluginService.import_from_pack(
        _payload("Host", "host", "upgraded_status", objects=objects_payload, version="1.2.0")
    )

    plugin.refresh_from_db()
    assert result["pack_version"] == "1.2.0"
    assert plugin.status_query == "upgraded_status"
    assert plugin.collect_type == "host"
    assert set(plugin.monitor_object.values_list("name", flat=True)) == {"Host", "Process"}
    queries = set(Metric.objects.filter(monitor_plugin=plugin).values_list("query", flat=True))
    assert queries == {"base_query", "child_query"}
    _cleanup_orphan_objects()
    assert MonitorObject.objects.filter(name__in=["Host", "Process"]).count() == 2
    assert set(plugin.monitor_object.values_list("name", flat=True)) == {"Host", "Process"}


def test_pack_import_still_logs_unexpected_failure(monkeypatch):
    def _boom(data, *, reject_identity_conflict=False):
        raise RuntimeError("boom-sentinel")

    monkeypatch.setattr(MonitorPluginService, "import_monitor_plugin", staticmethod(_boom))
    logged = []

    def _capture(message, *args, **kwargs):
        logged.append((message, args))

    monkeypatch.setattr("apps.monitor.services.collector_release_plugin.logger.exception", _capture)

    with pytest.raises(BaseAppException) as exc_info:
        CollectorReleasePluginService.import_from_pack(
            _payload("CustomProbe", "exec", "custom_status", object_name="CustomObj", version="1.0.0")
        )

    assert str(exc_info.value) == "boom-sentinel"
    assert logged == [("collector release plugin import failed", ())]


def test_pack_import_creates_plugin_when_name_is_new():
    result = CollectorReleasePluginService.import_from_pack(
        _payload("CustomProbe", "exec", "custom_status", object_name="CustomObj", version="1.0.0")
    )

    plugin = MonitorPlugin.objects.get(name="CustomProbe")
    assert result["plugin"] == "CustomProbe"
    assert plugin.collect_type == "exec"
    assert plugin.status_query == "custom_status"
    assert list(plugin.monitor_object.values_list("name", flat=True)) == ["CustomObj"]
    assert Metric.objects.filter(monitor_plugin=plugin, name="cpu_usage_total").exists()
