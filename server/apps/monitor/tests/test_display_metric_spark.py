import logging
from types import SimpleNamespace

import pytest

from apps.monitor.models.collect_config import CollectConfig
from apps.monitor.models.monitor_metrics import Metric, MetricGroup
from apps.monitor.models.monitor_object import MonitorInstance, MonitorObject
from apps.monitor.models.plugin import MonitorPlugin
from apps.monitor.services.metrics import Metrics
from apps.monitor.services.monitor_object import MonitorObjectService
from apps.monitor.services.range_step import query_range_point_count
from apps.monitor.utils.display_fields_metrics import (
    DISPLAY_SPARK_MAX_POINTS,
    DISPLAY_SPARK_STEP,
    DISPLAY_SPARK_TIMEOUT_SECONDS,
    DISPLAY_SPARK_WINDOW_SECONDS,
)
from apps.monitor.utils.unit_converter import UnitConverter

FROZEN_END = 1_700_000_900
SITE_ID = "('site',)"


def test_spark_window_is_sixteen_points():
    assert query_range_point_count(DISPLAY_SPARK_WINDOW_SECONDS, 60) == DISPLAY_SPARK_MAX_POINTS
    assert DISPLAY_SPARK_STEP == "60s"
    assert DISPLAY_SPARK_WINDOW_SECONDS == 15 * 60


def test_query_metric_sparks_keeps_latest_sixteen_points(monkeypatch):
    calls = {}

    class FakeVM:
        def query_range(self, query, start, end, step="5m", timeout=None):
            calls["args"] = (query, start, end, step)
            calls["timeout"] = timeout
            base = start
            return {
                "data": {
                    "result": [
                        {
                            "metric": {"instance_id": "site"},
                            "values": [[base + index * 60, str(index)] for index in range(20)],
                        }
                    ]
                }
            }

    monkeypatch.setattr("apps.monitor.services.monitor_object.time.time", lambda: FROZEN_END)
    monkeypatch.setattr("apps.monitor.services.monitor_object.VictoriaMetricsAPI", lambda: FakeVM())
    metric = SimpleNamespace(
        name="http_response_response_time",
        query="http_response_response_time{__$labels__}",
        instance_id_keys=["instance_id"],
        data_type="Number",
    )

    sparks = MonitorObjectService._query_metric_sparks(metric, [{"instance_id": SITE_ID}])

    query, start, end, step = calls["args"]
    assert "instance_id=~" in query and "site" in query
    assert start == FROZEN_END - DISPLAY_SPARK_WINDOW_SECONDS
    assert end == FROZEN_END
    assert step == DISPLAY_SPARK_STEP
    assert calls["timeout"] == DISPLAY_SPARK_TIMEOUT_SECONDS
    points = sparks[SITE_ID]
    assert len(points) == 16
    assert [point["value"] for point in points] == list(range(4, 20))
    assert points[0]["time"] == start + 4 * 60


def test_query_metric_sparks_picks_one_series_and_drops_empty(monkeypatch):
    class FakeVM:
        def query_range(self, query, start, end, step="5m", timeout=None):
            return {
                "data": {
                    "result": [
                        {
                            "metric": {"instance_id": "site", "agent_id": "later"},
                            "values": [[100, "1"], [200, "2"]],
                        },
                        {
                            "metric": {"instance_id": "site", "agent_id": "higher"},
                            "values": [[100, "9"], [160, "8"]],
                        },
                        {
                            "metric": {"instance_id": "empty", "agent_id": "nan"},
                            "values": [[100, "NaN"], [160, "inf"]],
                        },
                    ]
                }
            }

    monkeypatch.setattr("apps.monitor.services.monitor_object.time.time", lambda: FROZEN_END)
    monkeypatch.setattr("apps.monitor.services.monitor_object.VictoriaMetricsAPI", lambda: FakeVM())
    metric = SimpleNamespace(
        name="http_node_success_rate",
        query="http_node_success_rate{__$labels__}",
        instance_id_keys=["instance_id"],
        data_type="Number",
    )

    sparks = MonitorObjectService._query_metric_sparks(
        metric,
        [{"instance_id": SITE_ID}, {"instance_id": "('empty',)"}],
    )

    assert sparks[SITE_ID] == [{"time": 100, "value": 9.0}, {"time": 160, "value": 8.0}]
    assert "('empty',)" not in sparks


def _website(plugin_name="Website"):
    obj = MonitorObject.objects.create(
        name="Website",
        level="base",
        default_metric="any({instance_type='web'}) by (instance_id)",
        instance_id_keys=["instance_id"],
        supplementary_indicators=[],
        display_fields=[
            {
                "name": "Probe Result",
                "sort_order": 0,
                "metrics": [{"plugin": plugin_name, "metric": "http_response_result_code"}],
            },
            {
                "name": "Node Success Rate",
                "sort_order": 1,
                "metrics": [{"plugin": plugin_name, "metric": "http_node_success_rate"}],
            },
            {
                "name": "Response Time",
                "sort_order": 2,
                "metrics": [{"plugin": plugin_name, "metric": "http_response_response_time"}],
            },
            {
                "name": "HTTP Code",
                "sort_order": 3,
                "metrics": [{"plugin": plugin_name, "metric": "http_response_http_response_code"}],
            },
        ],
    )
    plugin = MonitorPlugin.objects.create(name=plugin_name, status_query="")
    group = MetricGroup.objects.create(monitor_object=obj, monitor_plugin=plugin, name="HTTP")
    specs = [
        ("http_response_result_code", "Enum", '[{"id":0,"name":"ok"}]'),
        ("http_node_success_rate", "Number", "percent"),
        ("http_response_response_time", "Number", "s"),
        ("http_response_http_response_code", "Number", "none"),
    ]
    for name, data_type, unit in specs:
        Metric.objects.create(
            monitor_object=obj,
            monitor_plugin=plugin,
            metric_group=group,
            name=name,
            display_name=name,
            query=f"{name}{{__$labels__}}",
            unit=unit,
            data_type=data_type,
            instance_id_keys=["instance_id"],
        )
    inst = MonitorInstance.objects.create(id=SITE_ID, name="https://example.test", monitor_object=obj)
    CollectConfig.objects.create(
        id=f"cc-{plugin_name}",
        monitor_instance=inst,
        monitor_plugin=plugin,
        collector="Telegraf",
        collect_type="web",
        config_type="child",
        file_type="toml",
    )
    return obj


class _ListVM:
    def __init__(self, range_handler):
        self.range_calls = []
        self.range_handler = range_handler

    def query(self, query, step=None, **kwargs):
        if "http_response_result_code" in query:
            value = "0"
        elif "http_node_success_rate" in query:
            value = "10"
        elif "http_response_response_time" in query:
            value = "0.05349"
        elif "http_response_http_response_code" in query:
            value = "200"
        else:
            raise AssertionError(query)
        return {"data": {"result": [{"metric": {"instance_id": "site"}, "value": [1, value]}]}}

    def query_range(self, query, start, end, step="5m", timeout=None):
        self.range_calls.append((query, start, end, step))
        return self.range_handler(query, start, end, step)


def _happy_range(query, start, end, step):
    if "http_response_result_code" in query:
        raise AssertionError("enum column must not query a range")
    if "http_node_success_rate" in query:
        return {"data": {"result": [{"metric": {"instance_id": "site"}, "values": [[start, "90"], [end, "99"]]}]}}
    if "http_response_response_time" in query:
        return {"data": {"result": [{"metric": {"instance_id": "site"}, "values": [[start, "0.01"], [end, "0.9"]]}]}}
    if "http_response_http_response_code" in query:
        return {"data": {"result": []}}
    raise AssertionError(query)


def _fill(obj, include_spark):
    rows = MonitorObjectService.fill_display_metrics_for_instance_ids(
        obj.id,
        [SITE_ID],
        include_spark=include_spark,
    )
    Metrics.convert_instance_list_metrics(obj.id, rows)
    return rows


@pytest.mark.django_db
def test_display_metrics_omits_spark_unless_requested(monkeypatch):
    vm = _ListVM(_happy_range)
    monkeypatch.setattr("apps.monitor.services.monitor_object.time.time", lambda: FROZEN_END)
    monkeypatch.setattr("apps.monitor.services.monitor_object.VictoriaMetricsAPI", lambda: vm)
    obj = _website()

    rows = _fill(obj, include_spark=False)

    assert vm.range_calls == []
    rate = rows[0]["Website::http_node_success_rate"]
    assert float(rate["value"]) == pytest.approx(10)
    assert "spark" not in rate
    assert not any(str(key).startswith("__display_spark__") for key in rows[0])


@pytest.mark.django_db
def test_display_metrics_spark_keeps_instant_value_and_skips_enum(monkeypatch):
    vm = _ListVM(_happy_range)
    monkeypatch.setattr("apps.monitor.services.monitor_object.time.time", lambda: FROZEN_END)
    monkeypatch.setattr("apps.monitor.services.monitor_object.VictoriaMetricsAPI", lambda: vm)
    obj = _website()

    rows = _fill(obj, include_spark=True)
    row = rows[0]

    assert len(vm.range_calls) == 3
    for query, start, end, step in vm.range_calls:
        assert "http_response_result_code" not in query
        assert start == FROZEN_END - DISPLAY_SPARK_WINDOW_SECONDS
        assert end == FROZEN_END
        assert step == DISPLAY_SPARK_STEP

    assert row["Website::http_response_result_code"] == {"value": "0", "unit": ""}

    rate = row["Website::http_node_success_rate"]
    assert float(rate["value"]) == pytest.approx(10)
    assert rate["unit"] == "%"
    assert [point["value"] for point in rate["spark"]] == pytest.approx([90, 99])
    assert rate["spark"][-1]["value"] != float(rate["value"])

    converted, target = UnitConverter.auto_convert([0.05349], "s")
    spark_values = UnitConverter.convert_values([0.01, 0.9], "s", target)
    timing = row["Website::http_response_response_time"]
    assert target == "ms"
    assert float(timing["value"]) == pytest.approx(converted[0])
    assert timing["unit"] == UnitConverter.get_display_unit(target)
    assert [point["value"] for point in timing["spark"]] == pytest.approx(spark_values)

    code = row["Website::http_response_http_response_code"]
    assert float(code["value"]) == pytest.approx(200)
    assert "spark" not in code
    assert not any(str(key).startswith("__display_spark__") for key in row)


@pytest.mark.django_db
def test_display_metric_spark_failure_leaves_other_cells(monkeypatch, caplog):
    def range_handler(query, start, end, step):
        if "http_node_success_rate" in query:
            raise RuntimeError("vm down secret-query")
        if "http_response_response_time" in query:
            return {"data": {"result": [{"metric": {"instance_id": "site"}, "values": [[start, "0.02"]]}]}}
        return {"data": {"result": []}}

    vm = _ListVM(range_handler)
    monkeypatch.setattr("apps.monitor.services.monitor_object.time.time", lambda: FROZEN_END)
    monkeypatch.setattr("apps.monitor.services.monitor_object.VictoriaMetricsAPI", lambda: vm)
    obj = _website(plugin_name="WebsiteFail")

    with caplog.at_level(logging.WARNING, logger="monitor"):
        rows = _fill(obj, include_spark=True)

    row = rows[0]
    rate = row["WebsiteFail::http_node_success_rate"]
    assert float(rate["value"]) == pytest.approx(10)
    assert "spark" not in rate
    timing = row["WebsiteFail::http_response_response_time"]
    assert "spark" in timing
    assert row["WebsiteFail::http_response_result_code"] == {"value": "0", "unit": ""}

    records = [
        record
        for record in caplog.records
        if record.name == "monitor"
        and record.msg == ("event=display_metric_spark_failed failed_stage=%s error_type=%s monitor_object_id=%s metric=%s")
    ]
    assert len(records) == 1
    assert records[0].levelno == logging.WARNING
    assert records[0].args == ("query_range", "RuntimeError", obj.id, "http_node_success_rate")
    assert records[0].exc_info is None
    assert "secret-query" not in records[0].getMessage()
    assert not any(record.levelno >= logging.ERROR and "display_metric_spark" in record.getMessage() for record in caplog.records)
    assert not any("回填监控实例展示指标失败" in record.getMessage() for record in caplog.records)
