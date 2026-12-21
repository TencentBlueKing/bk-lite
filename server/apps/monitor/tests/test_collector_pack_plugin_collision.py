import pytest

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.monitor.management.services.plugin_migrate import _cleanup_orphan_objects
from apps.monitor.models import MonitorPlugin
from apps.monitor.models.monitor_metrics import Metric, MetricGroup
from apps.monitor.models.monitor_object import MonitorObject
from apps.monitor.services.collector_release_plugin import CollectorReleasePluginService

pytestmark = pytest.mark.django_db


def _pack(plugin, collect_type, object_name, query):
    return {
        "collector": "Telegraf",
        "collect_type": collect_type,
        "version": "0.5.3",
        "metrics": {
            "plugin": plugin,
            "plugin_desc": "pack",
            "status_query": query,
            "name": object_name,
            "description": "",
            "instance_id_keys": ["instance_id"],
            "metrics": [
                {
                    "metric_group": "default",
                    "name": "cpu_usage_total",
                    "display_name": "CPU",
                    "query": query,
                    "unit": "",
                    "data_type": "gauge",
                    "description": "",
                    "instance_id_keys": ["instance_id"],
                }
            ],
        },
    }


def _seed(plugin_name, object_name, collect_type):
    monitor_object = MonitorObject.objects.create(name=object_name, instance_id_keys=["instance_id"])
    plugin = MonitorPlugin.objects.create(
        name=plugin_name,
        description="original plugin",
        status_query="original_query",
        collector="Telegraf",
        collect_type=collect_type,
    )
    plugin.monitor_object.add(monitor_object)
    group = MetricGroup.objects.create(monitor_object=monitor_object, monitor_plugin=plugin, name="default")
    metric = Metric.objects.create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        metric_group=group,
        name="cpu_usage_total",
        query="original_query",
        instance_id_keys=["instance_id"],
        is_pre=True,
    )
    return plugin, monitor_object, metric


def test_cross_object_collision_keeps_original():
    plugin, monitor_object, metric = _seed("Telegraf", "Host", "host")
    with pytest.raises(BaseAppException) as exc_info:
        CollectorReleasePluginService.import_from_pack(_pack("Telegraf", "host", "Redis", "incoming"))
    message = str(exc_info.value)
    assert "Telegraf" in message and "Host" in message and "Redis" in message
    plugin.refresh_from_db()
    metric.refresh_from_db()
    assert plugin.collect_type == "host" and plugin.status_query == "original_query"
    assert set(plugin.monitor_object.values_list("name", flat=True)) == {"Host"}
    assert metric.query == "original_query"
    assert not MonitorObject.objects.filter(name="Redis").exists()
    _cleanup_orphan_objects()
    assert MonitorObject.objects.filter(pk=monitor_object.pk).exists()


def test_collect_type_collision_keeps_original():
    plugin, monitor_object, metric = _seed("Host", "Host", "host")
    with pytest.raises(BaseAppException) as exc_info:
        CollectorReleasePluginService.import_from_pack(_pack("Host", "snmp", "Host", "incoming"))
    message = str(exc_info.value)
    assert "Host" in message and "库中原采集类型：host" in message and "snmp" in message
    plugin.refresh_from_db()
    metric.refresh_from_db()
    assert plugin.collect_type == "host" and metric.query == "original_query"
    _cleanup_orphan_objects()
    assert MonitorObject.objects.filter(pk=monitor_object.pk).exists()


def test_same_object_and_collect_type_upgrades():
    plugin, monitor_object, metric = _seed("Host", "Host", "host")
    result = CollectorReleasePluginService.import_from_pack(_pack("Host", "host", "Host", "upgraded"))
    plugin.refresh_from_db()
    metric.refresh_from_db()
    assert result["plugin"] == "Host" and plugin.collect_type == "host"
    assert plugin.status_query == "upgraded" and metric.query == "upgraded"
    assert set(plugin.monitor_object.values_list("name", flat=True)) == {"Host"}
    _cleanup_orphan_objects()
    assert MonitorObject.objects.filter(pk=monitor_object.pk).exists()
