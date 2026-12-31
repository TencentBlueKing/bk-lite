"""运营分析监控指标按内部名合并、按实例重找与维度交集。"""

import logging
from types import SimpleNamespace

import pytest

from apps.monitor.models import CollectConfig, Metric, MetricGroup, MonitorInstance, MonitorInstanceOrganization, MonitorObject, MonitorPlugin
from apps.monitor.nats import generic_query as gq
from apps.monitor.nats import monitor as nm

pytestmark = pytest.mark.django_db

USER_INFO = {"user": "admin", "domain": "domain.com", "team": 1, "include_children": False, "locale": "zh-Hans"}
TIME_RANGE = ["2026-01-01T00:00:00+00:00", "2026-01-01T01:00:00+00:00"]


def _scope_superuser(user_info):
    del user_info
    return SimpleNamespace(username="admin", domain="domain.com"), 1, False, frozenset({1}), True, None


def _scope_viewer(user_info):
    del user_info
    return SimpleNamespace(username="viewer", domain="domain.com"), 1, False, frozenset({1}), False, None


def _object(name="CollapseHost"):
    return MonitorObject.objects.create(name=name, level="base", instance_id_keys=["instance_id"])


def _plugin(obj, name, *, collector="Telegraf", collect_type="host"):
    plugin = MonitorPlugin.objects.create(name=name, collector=collector, collect_type=collect_type, status_query=f"{name}_up")
    plugin.monitor_object.add(obj)
    return plugin


def _metric(obj, plugin, name, *, display_name="", unit="percent", query=None, dimensions=None, metric_id=None):
    group, _ = MetricGroup.objects.get_or_create(monitor_object=obj, monitor_plugin=plugin, name="g")
    kwargs = dict(
        monitor_object=obj,
        monitor_plugin=plugin,
        metric_group=group,
        name=name,
        display_name=display_name or name,
        unit=unit,
        query=query or f"{name}{{__$labels__}}",
        instance_id_keys=["instance_id"],
        dimensions=dimensions or [],
    )
    if metric_id is not None:
        kwargs["id"] = metric_id
    return Metric.objects.create(**kwargs)


def _instance(obj, instance_id, org=1):
    instance = MonitorInstance.objects.create(id=instance_id, name=instance_id, monitor_object=obj, is_active=True)
    MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=org)
    return instance


def _config(instance, plugin, *, config_id, monitor_plugin=True):
    return CollectConfig.objects.create(
        id=config_id,
        monitor_instance=instance,
        monitor_plugin=plugin if monitor_plugin else None,
        collector=plugin.collector,
        collect_type=plugin.collect_type,
        config_type=plugin.name,
        file_type="toml",
        is_child=True,
    )


def _stub_plugins(monkeypatch, mapping):
    def fake(monitor_object, instance_ids, locale="zh-Hans"):
        del monitor_object, locale
        return {instance_id: set(mapping.get(instance_id) or mapping.get(str(instance_id)) or []) for instance_id in instance_ids}

    monkeypatch.setattr("apps.monitor.services.metric_name_collapse.plugin_ids_by_instance", fake)
    monkeypatch.setattr("apps.monitor.nats.monitor.plugin_ids_by_instance", fake, raising=False)


@pytest.fixture
def catalog(monkeypatch):
    monkeypatch.setattr(nm, "_get_nats_actor_scope", _scope_superuser)
    obj = _object()
    plugin_a = _plugin(obj, "PluginA", collect_type="host")
    plugin_b = _plugin(obj, "PluginB", collect_type="host-remote")
    unused = _plugin(obj, "PluginUnused", collect_type="host-unused")
    cpu_a = _metric(obj, plugin_a, "cpu_usage_percent", display_name="CPU 使用率", query="cpu_usage_percent_local{__$labels__}")
    cpu_b = _metric(obj, plugin_b, "cpu_usage_percent", display_name="CPU 使用率", query="cpu_usage_percent_remote{__$labels__}")
    other = _metric(obj, unused, "mem_usage", display_name="内存使用率")
    host_a = _instance(obj, "('host-a',)")
    host_b = _instance(obj, "('host-b',)")
    _config(host_a, plugin_a, config_id="cfg-a")
    _config(host_b, plugin_b, config_id="cfg-b")
    return {
        "obj": obj,
        "plugin_a": plugin_a,
        "plugin_b": plugin_b,
        "cpu_a": cpu_a,
        "cpu_b": cpu_b,
        "other": other,
        "host_a": host_a,
        "host_b": host_b,
    }


class TestMonitorMetricsCollapse:
    def test_default_catalog_keeps_plugin_rows_and_labels(self, catalog):
        out = nm.monitor_metrics(catalog["obj"].id, user_info={"locale": "en"})
        assert out["result"] is True
        names = [row["name"] for row in out["data"] if row["name"] == "cpu_usage_percent"]
        assert names == ["cpu_usage_percent", "cpu_usage_percent"]
        cpu = next(row for row in out["data"] if row["id"] == catalog["cpu_a"].id)
        assert cpu["option_label"] == f"{cpu['display_name']}（PluginA）"
        assert "legacy_ids" not in cpu

    def test_default_catalog_ignores_instance_ids_when_compact_is_off(self, catalog):
        out = nm.monitor_metrics(
            catalog["obj"].id,
            user_info=USER_INFO,
            compact="false",
            instance_ids=[catalog["host_a"].id],
        )
        assert out["result"] is True
        names = [row["name"] for row in out["data"] if row["name"] == "cpu_usage_percent"]
        assert names == ["cpu_usage_percent", "cpu_usage_percent"]
        cpu = next(row for row in out["data"] if row["id"] == catalog["cpu_a"].id)
        assert cpu["option_label"] == f"{cpu['display_name']}（PluginA）"
        assert "legacy_ids" not in cpu

    def test_compact_without_instances_returns_empty_catalog(self, catalog):
        out = nm.monitor_metrics(
            catalog["obj"].id,
            user_info=USER_INFO,
            compact="true",
        )
        assert out["result"] is True
        assert out["data"] == []

    def test_compact_unions_instance_plugins_and_keeps_legacy_ids(self, catalog, monkeypatch):
        _stub_plugins(
            monkeypatch,
            {
                catalog["host_a"].id: [catalog["plugin_a"].id],
                catalog["host_b"].id: [catalog["plugin_b"].id],
            },
        )
        out = nm.monitor_metrics(
            catalog["obj"].id,
            user_info=USER_INFO,
            compact="true",
            instance_ids=[catalog["host_a"].id, catalog["host_b"].id],
        )
        assert out["result"] is True
        assert [row["name"] for row in out["data"]] == ["cpu_usage_percent"]
        row = out["data"][0]
        representative = min(catalog["cpu_a"].id, catalog["cpu_b"].id)
        assert row["id"] == representative
        assert set(row["legacy_ids"]) == {catalog["cpu_a"].id, catalog["cpu_b"].id}
        assert set(row) == {"id", "option_label", "name", "display_name", "unit", "legacy_ids"}
        assert row["option_label"] == row["display_name"]
        assert "PluginA" not in row["option_label"]
        assert catalog["other"].id not in row["legacy_ids"]

    def test_collapse_distinguishes_ifmib_32_and_64_bit_and_name_collisions(self, monkeypatch):
        monkeypatch.setattr(nm, "_get_nats_actor_scope", _scope_superuser)
        obj = _object("Switch")
        plugin = _plugin(obj, "CiscoSNMP", collect_type="snmp")
        plugin_b = _plugin(obj, "HuaweiSNMP", collect_type="snmp")
        in_32 = _metric(obj, plugin, "interface_ifInOctets", display_name="接口接收流量速率")
        in_64 = _metric(obj, plugin, "interface_ifHCInOctets", display_name="接口接收流量速率")
        cpu_a = _metric(obj, plugin, "cpu_usage_percent", display_name="CPU 使用率")
        cpu_b = _metric(obj, plugin_b, "device_cpu_usage", display_name="CPU 使用率")
        host = _instance(obj, "('sw-1',)")
        _stub_plugins(monkeypatch, {host.id: [plugin.id, plugin_b.id]})
        out = nm.monitor_metrics(
            obj.id,
            user_info=USER_INFO,
            compact=True,
            instance_ids=[host.id],
        )
        by_name = {row["name"]: row for row in out["data"]}
        assert by_name["interface_ifInOctets"]["display_name"] == "接口接收流量速率（32 位）"
        assert by_name["interface_ifHCInOctets"]["display_name"] == "接口接收流量速率（64 位）"
        assert by_name["cpu_usage_percent"]["option_label"].endswith("（cpu_usage_percent）")
        assert by_name["device_cpu_usage"]["option_label"].endswith("（device_cpu_usage）")
        assert in_32.id in by_name["interface_ifInOctets"]["legacy_ids"]
        assert in_64.id in by_name["interface_ifHCInOctets"]["legacy_ids"]
        assert cpu_a.id in by_name["cpu_usage_percent"]["legacy_ids"]
        assert cpu_b.id in by_name["device_cpu_usage"]["legacy_ids"]

    def test_collapse_rejects_unauthorized_instance(self, catalog, monkeypatch):
        monkeypatch.setattr(nm, "_get_nats_actor_scope", _scope_viewer)
        monkeypatch.setattr(
            "apps.monitor.services.authorized_metric_query.get_permission_rules",
            lambda *args, **kwargs: {"instance": [], "team": []},
        )
        monkeypatch.setattr(
            "apps.monitor.services.authorized_metric_query.permission_filter",
            lambda model, permission, **kwargs: model.objects.none(),
        )
        out = nm.monitor_metrics(
            catalog["obj"].id,
            user_info={**USER_INFO, "user": "viewer"},
            compact=True,
            instance_ids=[catalog["host_a"].id],
        )
        assert out["result"] is False
        assert out["data"] == []

    def test_collapse_report_only_instance_without_collect_config(self, catalog, monkeypatch):
        report_only = _instance(catalog["obj"], "('k8s-pod',)")
        _stub_plugins(monkeypatch, {report_only.id: [catalog["plugin_a"].id]})
        out = nm.monitor_metrics(
            catalog["obj"].id,
            user_info=USER_INFO,
            compact=True,
            instance_ids=[report_only.id],
        )
        assert out["result"] is True
        assert [row["name"] for row in out["data"]] == ["cpu_usage_percent"]
        assert catalog["cpu_a"].id in out["data"][0]["legacy_ids"]

    def test_collapse_uses_collect_config_and_legacy_plugin_mapping(self, catalog, monkeypatch):
        class EmptyVM:
            def query(self, query, step="5m", time=None):
                del query, step, time
                return {"data": {"result": []}}

        monkeypatch.setattr("apps.monitor.services.effective_plugins.VictoriaMetricsAPI", EmptyVM)
        CollectConfig.objects.filter(id="cfg-a").update(monitor_plugin=None)
        out = nm.monitor_metrics(
            catalog["obj"].id,
            user_info=USER_INFO,
            compact=True,
            instance_ids=[catalog["host_a"].id],
        )
        assert out["result"] is True
        assert [row["name"] for row in out["data"]] == ["cpu_usage_percent"]
        assert catalog["cpu_a"].id in out["data"][0]["legacy_ids"]
        assert catalog["cpu_b"].id not in out["data"][0]["legacy_ids"]

    def test_collapse_report_only_uses_reported_plugin(self, catalog, monkeypatch):
        report_only = _instance(catalog["obj"], "('k8s-pod',)")
        catalog["plugin_a"].status_query = "plugin_a_up"
        catalog["plugin_a"].save(update_fields=["status_query"])

        class ReportedVM:
            def query(self, query, step="5m", time=None):
                del step, time
                if "plugin_a_up" in query:
                    return {"data": {"result": [{"metric": {"instance_id": "k8s-pod"}, "value": [1, "1"]}]}}
                return {"data": {"result": []}}

        monkeypatch.setattr("apps.monitor.services.effective_plugins.VictoriaMetricsAPI", ReportedVM)
        out = nm.monitor_metrics(
            catalog["obj"].id,
            user_info=USER_INFO,
            compact=True,
            instance_ids=[report_only.id],
        )
        assert out["result"] is True
        assert [row["name"] for row in out["data"]] == ["cpu_usage_percent"]
        assert catalog["cpu_a"].id in out["data"][0]["legacy_ids"]

    def test_collapse_derived_child_inherits_parent_collect_config(self, catalog, monkeypatch):
        class EmptyVM:
            def query(self, query, step="5m", time=None):
                del query, step, time
                return {"data": {"result": []}}

        monkeypatch.setattr("apps.monitor.services.effective_plugins.VictoriaMetricsAPI", EmptyVM)
        child = _instance(catalog["obj"], "('host-a', 'proc')")
        out = nm.monitor_metrics(
            catalog["obj"].id,
            user_info=USER_INFO,
            compact=True,
            instance_ids=[child.id],
        )
        assert out["result"] is True
        assert [row["name"] for row in out["data"]] == ["cpu_usage_percent"]
        assert catalog["cpu_a"].id in out["data"][0]["legacy_ids"]
        assert catalog["cpu_b"].id not in out["data"][0]["legacy_ids"]

    def test_collapse_does_not_treat_prefix_neighbor_as_same_instance(self, catalog, monkeypatch):
        class EmptyVM:
            def query(self, query, step="5m", time=None):
                del query, step, time
                return {"data": {"result": []}}

        monkeypatch.setattr("apps.monitor.services.effective_plugins.VictoriaMetricsAPI", EmptyVM)
        neighbor = _instance(catalog["obj"], "('host-ab',)")
        _config(neighbor, catalog["plugin_b"], config_id="cfg-ab")
        out = nm.monitor_metrics(
            catalog["obj"].id,
            user_info=USER_INFO,
            compact=True,
            instance_ids=[catalog["host_a"].id],
        )
        assert out["result"] is True
        assert catalog["cpu_a"].id in out["data"][0]["legacy_ids"]
        assert catalog["cpu_b"].id not in out["data"][0]["legacy_ids"]

    def test_compact_catalog_skips_metrics_with_empty_query(self, catalog, monkeypatch):
        catalog["cpu_a"].query = ""
        catalog["cpu_a"].save(update_fields=["query"])
        _stub_plugins(monkeypatch, {catalog["host_a"].id: [catalog["plugin_a"].id]})
        out = nm.monitor_metrics(
            catalog["obj"].id,
            user_info=USER_INFO,
            compact=True,
            instance_ids=[catalog["host_a"].id],
        )
        assert out["result"] is True
        assert out["data"] == []

    def test_multi_instance_status_query_is_not_repeated_per_instance(self, catalog, monkeypatch):
        report_a = _instance(catalog["obj"], "('k8s-a',)")
        report_b = _instance(catalog["obj"], "('k8s-b',)")
        catalog["plugin_a"].status_query = "PluginA_up{}"
        catalog["plugin_a"].save(update_fields=["status_query"])
        catalog["plugin_b"].status_query = "PluginB_up{}"
        catalog["plugin_b"].save(update_fields=["status_query"])
        queries = []

        class CountingVM:
            def query(self, query, step="5m", time=None):
                del step, time
                queries.append(query)
                return {"data": {"result": []}}

        monkeypatch.setattr("apps.monitor.services.effective_plugins.VictoriaMetricsAPI", CountingVM)
        monkeypatch.setattr("apps.monitor.services.metric_name_collapse.VictoriaMetricsAPI", CountingVM, raising=False)
        nm.monitor_metrics(
            catalog["obj"].id,
            user_info=USER_INFO,
            compact=True,
            instance_ids=[report_a.id, report_b.id],
        )
        plugin_a_queries = [query for query in queries if "PluginA_up" in query]
        plugin_b_queries = [query for query in queries if "PluginB_up" in query]
        assert len(plugin_a_queries) == 1
        assert len(plugin_b_queries) == 1
        assert 'instance_id=~"' in plugin_a_queries[0]
        assert "k8s\\\\-a" in plugin_a_queries[0]
        assert "k8s\\\\-b" in plugin_a_queries[0]
        assert 'instance_id=~"' in plugin_b_queries[0]
        assert "k8s\\\\-a" in plugin_b_queries[0]
        assert "k8s\\\\-b" in plugin_b_queries[0]

    def test_reported_plugin_status_failure_keeps_collect_config_and_logs_once(self, catalog, monkeypatch, caplog):
        class FailingVM:
            def query(self, query, step="5m", time=None):
                del query, step, time
                raise RuntimeError("status query failed")

        monkeypatch.setattr("apps.monitor.services.effective_plugins.VictoriaMetricsAPI", FailingVM)
        with caplog.at_level(logging.WARNING, logger="monitor"):
            out = nm.monitor_metrics(
                catalog["obj"].id,
                user_info=USER_INFO,
                compact=True,
                instance_ids=[catalog["host_a"].id],
            )
        assert out["result"] is True
        assert catalog["cpu_a"].id in out["data"][0]["legacy_ids"]
        records = [record for record in caplog.records if "Failed to query monitor plugin status" in record.getMessage()]
        assert records
        message = records[0].getMessage()
        assert "plugin_id=" in message
        assert "failed_stage=reported_plugin_status" in message
        assert "error_type=RuntimeError" in message
        assert records[0].exc_info is not None


class TestQueryMonitorMetricRemap:
    def _prepare_query(self, monkeypatch, catalog, plugin_map):
        monkeypatch.setattr(gq, "_get_nats_actor_scope", _scope_superuser)
        _stub_plugins(monkeypatch, plugin_map)
        monkeypatch.setattr(gq, "metric_instance_labels", lambda ids: {item: item for item in ids})

    def test_legacy_metric_id_queries_instance_plugin(self, catalog, monkeypatch):
        self._prepare_query(monkeypatch, catalog, {catalog["host_b"].id: [catalog["plugin_b"].id]})
        captured = []

        def fake_range(self, query, start, end, step, timeout=None):
            del self, start, end, step, timeout
            captured.append(query)
            return {
                "status": "success",
                "data": {"result": [{"metric": {"instance_id": "host-b"}, "values": [[1767225600, "1"]]}]},
            }

        monkeypatch.setattr(gq.VictoriaMetricsAPI, "query_range", fake_range)
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=catalog["cpu_a"].id,
            instance_ids=[catalog["host_b"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is True
        assert captured
        assert "cpu_usage_percent_remote" in captured[0]
        assert "cpu_usage_percent_local" not in captured[0]
        assert result["data"][0]["value"] == 1.0

    def test_mixed_templates_split_queries_and_concat_series(self, catalog, monkeypatch):
        self._prepare_query(
            monkeypatch,
            catalog,
            {
                catalog["host_a"].id: [catalog["plugin_a"].id],
                catalog["host_b"].id: [catalog["plugin_b"].id],
            },
        )
        queries = []

        def fake_range(self, query, start, end, step, timeout=None):
            del self, start, end, step, timeout
            queries.append(query)
            host = "host-a" if "host-a" in query or "host\\\\-a" in query else "host-b"
            return {
                "status": "success",
                "data": {"result": [{"metric": {"instance_id": host}, "values": [[1767225600, "2"]]}]},
            }

        monkeypatch.setattr(gq.VictoriaMetricsAPI, "query_range", fake_range)
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=min(catalog["cpu_a"].id, catalog["cpu_b"].id),
            instance_ids=[catalog["host_a"].id, catalog["host_b"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is True
        assert len(queries) == 2
        assert {row["instance_id"] for row in result["data"]} == {"host-a", "host-b"}

    def test_same_instance_multi_plugin_same_name_does_not_fail(self, catalog, monkeypatch):
        catalog["cpu_b"].query = "cpu_usage_percent_remote{__$labels__}"
        catalog["cpu_b"].save(update_fields=["query"])
        self._prepare_query(
            monkeypatch,
            catalog,
            {catalog["host_a"].id: [catalog["plugin_a"].id, catalog["plugin_b"].id]},
        )
        queries = []

        def fake_range(self, query, start, end, step, timeout=None):
            del self, start, end, step, timeout
            queries.append(query)
            return {
                "status": "success",
                "data": {"result": [{"metric": {"instance_id": "host-a"}, "values": [[1767225600, "3"]]}]},
            }

        monkeypatch.setattr(gq.VictoriaMetricsAPI, "query_range", fake_range)
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=catalog["cpu_a"].id,
            instance_ids=[catalog["host_a"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is True
        assert queries
        assert " or " in queries[0]
        assert result["data"][0]["value"] == 3.0

    def test_process_alive_multi_plugin_uses_label_replace_max(self, monkeypatch):
        monkeypatch.setattr(gq, "_get_nats_actor_scope", _scope_superuser)
        obj = _object("Process")
        local = _plugin(obj, "Process", collect_type="process")
        remote = _plugin(obj, "Process Remote", collect_type="process-remote")
        local_metric = _metric(obj, local, "process_alive", query="process_alive_local{__$labels__}")
        remote_metric = _metric(obj, remote, "process_alive", query="process_alive_remote{__$labels__}")
        host = _instance(obj, "('proc-a',)")
        _stub_plugins(monkeypatch, {host.id: [local.id, remote.id]})
        monkeypatch.setattr(gq, "metric_instance_labels", lambda ids: {item: item for item in ids})
        queries = []

        def fake_range(self, query, start, end, step, timeout=None):
            del self, start, end, step, timeout
            queries.append(query)
            return {
                "status": "success",
                "data": {"result": [{"metric": {"instance_id": "proc-a"}, "values": [[1767225600, "1"]]}]},
            }

        monkeypatch.setattr(gq.VictoriaMetricsAPI, "query_range", fake_range)
        result = gq.query_monitor_metric(
            monitor_object_id=obj.id,
            metric_id=local_metric.id,
            instance_ids=[host.id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is True
        assert queries
        assert "label_replace" in queries[0]
        assert "bk_process_src" in queries[0]
        assert "max by (instance_id, process_name)" in queries[0]
        assert "process_alive_local" in queries[0]
        assert "process_alive_remote" in queries[0]
        assert remote_metric.id != local_metric.id

    def test_union_rejects_mismatched_instance_id_keys(self, catalog, monkeypatch):
        catalog["cpu_b"].instance_id_keys = ["instance_id", "cpu"]
        catalog["cpu_b"].save(update_fields=["instance_id_keys"])
        self._prepare_query(
            monkeypatch,
            catalog,
            {catalog["host_a"].id: [catalog["plugin_a"].id, catalog["plugin_b"].id]},
        )
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=catalog["cpu_a"].id,
            instance_ids=[catalog["host_a"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is False
        assert "契约" in result["message"] or "标识" in result["message"]

    def test_union_rejects_mismatched_script_isolation(self, catalog, monkeypatch):
        catalog["plugin_b"].collect_type = "script"
        catalog["plugin_b"].template_type = "script"
        catalog["plugin_b"].template_id = "script-b"
        catalog["plugin_b"].save(update_fields=["collect_type", "template_type", "template_id"])
        self._prepare_query(
            monkeypatch,
            catalog,
            {catalog["host_a"].id: [catalog["plugin_a"].id, catalog["plugin_b"].id]},
        )
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=catalog["cpu_a"].id,
            instance_ids=[catalog["host_a"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is False
        assert "契约" in result["message"] or "隔离" in result["message"]

    def test_union_query_over_byte_budget_fails_clearly(self, catalog, monkeypatch):
        catalog["cpu_a"].query = "cpu_usage_percent_local{" + ("a" * 20000) + ",__$labels__}"
        catalog["cpu_a"].save(update_fields=["query"])
        catalog["cpu_b"].query = "cpu_usage_percent_remote{" + ("b" * 20000) + ",__$labels__}"
        catalog["cpu_b"].save(update_fields=["query"])
        self._prepare_query(
            monkeypatch,
            catalog,
            {catalog["host_a"].id: [catalog["plugin_a"].id, catalog["plugin_b"].id]},
        )
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=catalog["cpu_a"].id,
            instance_ids=[catalog["host_a"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is False
        assert "长度" in result["message"] or "上限" in result["message"]

    def test_query_timeout_budget_returns_error(self, catalog, monkeypatch):
        self._prepare_query(
            monkeypatch,
            catalog,
            {
                catalog["host_a"].id: [catalog["plugin_a"].id],
                catalog["host_b"].id: [catalog["plugin_b"].id],
            },
        )
        ticks = iter([0, 0, 16, 16, 16])
        monkeypatch.setattr(gq.time, "monotonic", lambda: next(ticks, 16))
        monkeypatch.setattr(
            gq.VictoriaMetricsAPI,
            "query_range",
            lambda self, query, start, end, step, timeout=None: {
                "status": "success",
                "data": {"result": [{"metric": {"instance_id": "host-a"}, "values": [[1767225600, "1"]]}]},
            },
        )
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=catalog["cpu_a"].id,
            instance_ids=[catalog["host_a"].id, catalog["host_b"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is False
        assert "超时" in result["message"]

    def test_query_payload_limit_returns_error(self, catalog, monkeypatch):
        self._prepare_query(monkeypatch, catalog, {catalog["host_a"].id: [catalog["plugin_a"].id]})
        monkeypatch.setattr("apps.core.utils.nats_reply_budget.NATS_REPLY_BODY_MAX_BYTES", 20)
        monkeypatch.setattr("apps.monitor.services.generic_query.NATS_REPLY_BODY_MAX_BYTES", 20)
        monkeypatch.setattr(
            gq.VictoriaMetricsAPI,
            "query_range",
            lambda self, query, start, end, step, timeout=None: {
                "status": "success",
                "data": {"result": [{"metric": {"instance_id": "host-a"}, "values": [[1767225600, "1"]]}]},
            },
        )
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=catalog["cpu_a"].id,
            instance_ids=[catalog["host_a"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is False
        assert "上限" in result["message"]

    def test_partial_instances_without_metric_are_skipped(self, catalog, monkeypatch):
        self._prepare_query(
            monkeypatch,
            catalog,
            {
                catalog["host_a"].id: [catalog["plugin_a"].id],
                catalog["host_b"].id: [],
            },
        )
        monkeypatch.setattr(
            gq.VictoriaMetricsAPI,
            "query_range",
            lambda self, query, start, end, step, timeout=None: {
                "status": "success",
                "data": {"result": [{"metric": {"instance_id": "host-a"}, "values": [[1767225600, "4"]]}]},
            },
        )
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=catalog["cpu_a"].id,
            instance_ids=[catalog["host_a"].id, catalog["host_b"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is True
        assert [row["instance_id"] for row in result["data"]] == ["host-a"]

    def test_all_instances_without_metric_return_empty(self, catalog, monkeypatch):
        self._prepare_query(monkeypatch, catalog, {catalog["host_a"].id: [], catalog["host_b"].id: []})
        queried = []
        monkeypatch.setattr(
            gq.VictoriaMetricsAPI,
            "query_range",
            lambda *args, **kwargs: queried.append(1) or {"status": "success", "data": {"result": []}},
        )
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=catalog["cpu_a"].id,
            instance_ids=[catalog["host_a"].id, catalog["host_b"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is True
        assert result["data"] == []
        assert queried == []

    def _query_mixed_units(self, catalog, monkeypatch, unit_a, unit_b):
        catalog["cpu_a"].unit = unit_a
        catalog["cpu_a"].save(update_fields=["unit"])
        catalog["cpu_b"].unit = unit_b
        catalog["cpu_b"].save(update_fields=["unit"])
        self._prepare_query(
            monkeypatch,
            catalog,
            {
                catalog["host_a"].id: [catalog["plugin_a"].id],
                catalog["host_b"].id: [catalog["plugin_b"].id],
            },
        )

        def fake_range(self, query, start, end, step, timeout=None):
            del self, start, end, step, timeout
            instance_id = "host-a" if "host-a" in query or "host\\-a" in query else "host-b"
            return {
                "status": "success",
                "data": {"result": [{"metric": {"instance_id": instance_id}, "values": [[1767225600, "1"]]}]},
            }

        monkeypatch.setattr(gq.VictoriaMetricsAPI, "query_range", fake_range)
        return gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=catalog["cpu_a"].id,
            instance_ids=[catalog["host_a"].id, catalog["host_b"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )

    def test_unit_mismatch_fails(self, catalog, monkeypatch):
        result = self._query_mixed_units(catalog, monkeypatch, "percent", "bytes")
        assert result["result"] is False
        assert "单位" in result["message"]

    def test_percent_and_percent_sign_are_same_unit(self, catalog, monkeypatch):
        result = self._query_mixed_units(catalog, monkeypatch, "percent", "%")
        assert result["result"] is True
        assert {row["unit"] for row in result["data"]} == {"percent"}

    def test_blank_and_none_are_same_unit(self, catalog, monkeypatch):
        result = self._query_mixed_units(catalog, monkeypatch, "", "none")
        assert result["result"] is True
        assert {row["unit"] for row in result["data"]} == {"none"}

    def test_counts_and_short_are_same_unit(self, catalog, monkeypatch):
        result = self._query_mixed_units(catalog, monkeypatch, "counts", "short")
        assert result["result"] is True
        assert {row["unit"] for row in result["data"]} == {"counts"}

    def test_percentunit_and_percent_are_rejected(self, catalog, monkeypatch):
        result = self._query_mixed_units(catalog, monkeypatch, "percentunit", "percent")
        assert result["result"] is False
        assert result["message"] == "实际命中的指标单位不一致"

    def test_rpm_and_percent_are_rejected(self, catalog, monkeypatch):
        result = self._query_mixed_units(catalog, monkeypatch, "rpm", "percent")
        assert result["result"] is False
        assert result["message"] == "实际命中的指标单位不一致"

    def test_different_enum_json_units_are_rejected(self, catalog, monkeypatch):
        result = self._query_mixed_units(
            catalog,
            monkeypatch,
            '[{"id": 1, "name": "up"}]',
            '[{"id": 0, "name": "down"}]',
        )
        assert result["result"] is False
        assert result["message"] == "实际命中的指标单位不一致"

    def test_filter_must_be_declared_by_every_hit_metric(self, catalog, monkeypatch):
        catalog["cpu_a"].dimensions = [{"name": "cpu"}]
        catalog["cpu_a"].save(update_fields=["dimensions"])
        catalog["cpu_b"].dimensions = [{"name": "mode"}]
        catalog["cpu_b"].save(update_fields=["dimensions"])
        self._prepare_query(
            monkeypatch,
            catalog,
            {
                catalog["host_a"].id: [catalog["plugin_a"].id],
                catalog["host_b"].id: [catalog["plugin_b"].id],
            },
        )
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=catalog["cpu_a"].id,
            instance_ids=[catalog["host_a"].id, catalog["host_b"].id],
            time_range=TIME_RANGE,
            step="5m",
            filters=[{"field": "cpu", "op": "eq", "value": "cpu-total"}],
            user_info=USER_INFO,
        )
        assert result["result"] is False

    def test_concatenated_series_still_respect_limit(self, catalog, monkeypatch):
        self._prepare_query(
            monkeypatch,
            catalog,
            {
                catalog["host_a"].id: [catalog["plugin_a"].id],
                catalog["host_b"].id: [catalog["plugin_b"].id],
            },
        )

        def fake_range(self, query, start, end, step, timeout=None):
            del self, start, end, step, timeout
            prefix = "a" if "host-a" in query or "host\\\\-a" in query else "b"
            result = [{"metric": {"instance_id": f"{prefix}-{index}"}, "values": [[1767225600, "1"]]} for index in range(11)]
            return {"status": "success", "data": {"result": result}}

        monkeypatch.setattr(gq.VictoriaMetricsAPI, "query_range", fake_range)
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=catalog["cpu_a"].id,
            instance_ids=[catalog["host_a"].id, catalog["host_b"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is False
        assert "序列" in result["message"]


class TestListMetricDimensionsWithInstances:
    def test_without_instance_ids_keeps_single_metric_dimensions(self, catalog, monkeypatch):
        monkeypatch.setattr(nm, "_get_nats_actor_scope", _scope_superuser)
        catalog["cpu_a"].dimensions = [{"name": "cpu", "description": "CPU"}]
        catalog["cpu_a"].save(update_fields=["dimensions"])
        out = nm.list_metric_dimensions(catalog["cpu_a"].id, user_info=USER_INFO)
        assert out["result"] is True
        assert out["data"] == [{"name": "cpu", "label": "CPU", "value_type": "string"}]
        listed = nm.list_metric_dimensions([catalog["cpu_a"].id], user_info=USER_INFO)
        assert listed["result"] is True
        assert listed["data"] == out["data"]

    def test_with_instance_ids_returns_intersection(self, catalog, monkeypatch):
        monkeypatch.setattr(nm, "_get_nats_actor_scope", _scope_superuser)
        catalog["cpu_a"].dimensions = [{"name": "cpu"}, {"name": "mode"}]
        catalog["cpu_a"].save(update_fields=["dimensions"])
        catalog["cpu_b"].dimensions = [{"name": "mode"}, {"name": "core"}]
        catalog["cpu_b"].save(update_fields=["dimensions"])
        _stub_plugins(
            monkeypatch,
            {
                catalog["host_a"].id: [catalog["plugin_a"].id],
                catalog["host_b"].id: [catalog["plugin_b"].id],
            },
        )
        out = nm.list_metric_dimensions(
            catalog["cpu_a"].id,
            user_info=USER_INFO,
            instance_ids=[catalog["host_a"].id, catalog["host_b"].id],
            monitor_object_id=catalog["obj"].id,
        )
        assert out["result"] is True
        assert [row["name"] for row in out["data"]] == ["mode"]

    def test_unauthorized_instance_is_rejected(self, catalog, monkeypatch):
        monkeypatch.setattr(nm, "_get_nats_actor_scope", _scope_viewer)
        monkeypatch.setattr(
            "apps.monitor.services.authorized_metric_query.get_permission_rules",
            lambda *args, **kwargs: {"instance": [], "team": []},
        )
        monkeypatch.setattr(
            "apps.monitor.services.authorized_metric_query.permission_filter",
            lambda model, permission, **kwargs: model.objects.none(),
        )
        out = nm.list_metric_dimensions(
            catalog["cpu_a"].id,
            user_info={**USER_INFO, "user": "viewer"},
            instance_ids=[catalog["host_a"].id],
            monitor_object_id=catalog["obj"].id,
        )
        assert out["result"] is False
        assert out["data"] == []

    def test_empty_intersection_returns_empty_list(self, catalog, monkeypatch):
        monkeypatch.setattr(nm, "_get_nats_actor_scope", _scope_superuser)
        catalog["cpu_a"].dimensions = [{"name": "cpu"}]
        catalog["cpu_a"].save(update_fields=["dimensions"])
        catalog["cpu_b"].dimensions = [{"name": "mode"}]
        catalog["cpu_b"].save(update_fields=["dimensions"])
        _stub_plugins(
            monkeypatch,
            {
                catalog["host_a"].id: [catalog["plugin_a"].id],
                catalog["host_b"].id: [catalog["plugin_b"].id],
            },
        )
        out = nm.list_metric_dimensions(
            catalog["cpu_a"].id,
            user_info=USER_INFO,
            instance_ids=[catalog["host_a"].id, catalog["host_b"].id],
        )
        assert out["result"] is True
        assert out["data"] == []


class TestQueryMonitorMetricMultiSelect:
    def _add_mem_metrics(self, catalog):
        catalog["mem_a"] = _metric(
            catalog["obj"],
            catalog["plugin_a"],
            "mem_usage",
            display_name="内存使用率",
            unit="bytes",
            query="mem_usage_local{__$labels__}",
        )
        catalog["mem_b"] = _metric(
            catalog["obj"],
            catalog["plugin_b"],
            "mem_usage",
            display_name="内存使用率",
            unit="bytes",
            query="mem_usage_remote{__$labels__}",
        )
        return catalog

    def _prepare_mixed(self, monkeypatch, catalog):
        self._prepare_query = TestQueryMonitorMetricRemap._prepare_query
        TestQueryMonitorMetricRemap()._prepare_query(
            monkeypatch,
            catalog,
            {
                catalog["host_a"].id: [catalog["plugin_a"].id],
                catalog["host_b"].id: [catalog["plugin_b"].id],
            },
        )

    def _fake_range(self, monkeypatch):
        def fake_range(self, query, start, end, step, timeout=None):
            del self, start, end, step, timeout
            instance_id = "host-a" if "host-a" in query or "host\\-a" in query else "host-b"
            value = "2" if "mem_usage" in query else "1"
            return {
                "status": "success",
                "data": {"result": [{"metric": {"instance_id": instance_id}, "values": [[1767225600, value]]}]},
            }

        monkeypatch.setattr(gq.VictoriaMetricsAPI, "query_range", fake_range)

    def test_scalar_metric_id_still_queries(self, catalog, monkeypatch):
        self._prepare_mixed(monkeypatch, catalog)
        self._fake_range(monkeypatch)
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=str(catalog["cpu_a"].id),
            instance_ids=[catalog["host_a"].id, catalog["host_b"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is True
        assert result["data"]
        assert all(" - " not in str(row["series"]) for row in result["data"])
        assert {row["metric_name"] for row in result["data"]} == {"cpu_usage_percent"}

    def test_two_metrics_return_prefixed_series_and_own_units(self, catalog, monkeypatch):
        self._add_mem_metrics(catalog)
        self._prepare_mixed(monkeypatch, catalog)
        self._fake_range(monkeypatch)
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=[catalog["cpu_a"].id, catalog["mem_a"].id],
            instance_ids=[catalog["host_a"].id, catalog["host_b"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is True
        series = {row["series"] for row in result["data"]}
        assert any(name.startswith("CPU 使用率 - ") or name.startswith("cpu_usage_percent - ") for name in series)
        assert {row["metric_name"] for row in result["data"]} == {"cpu_usage_percent", "mem_usage"}
        assert {row["metric_label"] for row in result["data"]}
        units = {row["metric_name"]: row["unit"] for row in result["data"]}
        assert units["cpu_usage_percent"] == "percent"
        assert units["mem_usage"] == "bytes"

    def test_more_than_five_metrics_are_rejected(self, catalog, monkeypatch):
        extras = [_metric(catalog["obj"], catalog["plugin_a"], f"extra_{index}", display_name=f"额外{index}") for index in range(5)]
        self._prepare_mixed(monkeypatch, catalog)
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=[catalog["cpu_a"].id, *[item.id for item in extras]],
            instance_ids=[catalog["host_a"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is False
        assert "5" in result["message"]

    def test_empty_metric_id_list_is_rejected(self, catalog, monkeypatch):
        self._prepare_mixed(monkeypatch, catalog)
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=[],
            instance_ids=[catalog["host_a"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is False
        assert result["message"] == "指标不能为空"

    def test_representative_and_legacy_ids_are_deduped(self, catalog, monkeypatch):
        self._prepare_mixed(monkeypatch, catalog)
        queries = []

        def fake_range(self, query, start, end, step, timeout=None):
            del self, start, end, step, timeout
            queries.append(query)
            instance_id = "host-a" if "host-a" in query or "host\\-a" in query else "host-b"
            return {
                "status": "success",
                "data": {"result": [{"metric": {"instance_id": instance_id}, "values": [[1767225600, "1"]]}]},
            }

        monkeypatch.setattr(gq.VictoriaMetricsAPI, "query_range", fake_range)
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=[catalog["cpu_a"].id, catalog["cpu_b"].id],
            instance_ids=[catalog["host_a"].id, catalog["host_b"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is True
        assert len(queries) == 2
        assert all(" - " not in row["series"] for row in result["data"])

    def test_plugin_ids_are_resolved_once_for_multi_select(self, catalog, monkeypatch):
        self._add_mem_metrics(catalog)
        self._prepare_mixed(monkeypatch, catalog)
        calls = {"count": 0}
        original = __import__("apps.monitor.services.metric_name_collapse", fromlist=["plugin_ids_by_instance"]).plugin_ids_by_instance

        def counted(*args, **kwargs):
            calls["count"] += 1
            return original(*args, **kwargs)

        monkeypatch.setattr("apps.monitor.services.metric_name_collapse.plugin_ids_by_instance", counted)
        self._fake_range(monkeypatch)
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=[catalog["cpu_a"].id, catalog["mem_a"].id],
            instance_ids=[catalog["host_a"].id, catalog["host_b"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is True
        assert calls["count"] == 1

    def test_metric_missing_on_all_instances_is_skipped(self, catalog, monkeypatch):
        self._prepare_mixed(monkeypatch, catalog)
        self._fake_range(monkeypatch)
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=[catalog["cpu_a"].id, catalog["other"].id],
            instance_ids=[catalog["host_a"].id, catalog["host_b"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is True
        assert {row["metric_name"] for row in result["data"]} == {"cpu_usage_percent"}

    def test_all_metrics_missing_return_empty(self, catalog, monkeypatch):
        self._prepare_mixed(monkeypatch, catalog)
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=[catalog["other"].id],
            instance_ids=[catalog["host_a"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is True
        assert result["data"] == []

    def test_combined_series_over_limit_fails(self, catalog, monkeypatch):
        self._add_mem_metrics(catalog)
        self._prepare_mixed(monkeypatch, catalog)

        def fake_range(self, query, start, end, step, timeout=None):
            del self, start, end, step, timeout
            prefix = "mem" if "mem_usage" in query else "cpu"
            return {
                "status": "success",
                "data": {"result": [{"metric": {"instance_id": f"{prefix}-{index}"}, "values": [[1767225600, "1"]]} for index in range(11)]},
            }

        monkeypatch.setattr(gq.VictoriaMetricsAPI, "query_range", fake_range)
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=[catalog["cpu_a"].id, catalog["mem_a"].id],
            instance_ids=[catalog["host_a"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is False
        assert "20" in result["message"]

    def test_multi_select_timeout_budget_is_shared(self, catalog, monkeypatch):
        self._add_mem_metrics(catalog)
        self._prepare_mixed(monkeypatch, catalog)
        ticks = iter([0, 0, 16, 16, 16, 16])
        monkeypatch.setattr(gq.time, "monotonic", lambda: next(ticks, 16))
        self._fake_range(monkeypatch)
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=[catalog["cpu_a"].id, catalog["mem_a"].id],
            instance_ids=[catalog["host_a"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is False
        assert "超时" in result["message"]

    def test_same_metric_unit_mismatch_still_fails(self, catalog, monkeypatch):
        catalog["cpu_b"].unit = "bytes"
        catalog["cpu_b"].save(update_fields=["unit"])
        self._prepare_mixed(monkeypatch, catalog)
        result = gq.query_monitor_metric(
            monitor_object_id=catalog["obj"].id,
            metric_id=[catalog["cpu_a"].id],
            instance_ids=[catalog["host_a"].id, catalog["host_b"].id],
            time_range=TIME_RANGE,
            step="5m",
            user_info=USER_INFO,
        )
        assert result["result"] is False
        assert "单位" in result["message"]


class TestListMetricDimensionsMultiSelect:
    def test_empty_metric_id_list_returns_empty(self, catalog, monkeypatch):
        monkeypatch.setattr(nm, "_get_nats_actor_scope", _scope_superuser)
        out = nm.list_metric_dimensions([], user_info=USER_INFO)
        assert out["result"] is True
        assert out["data"] == []

    def test_multi_metric_dimensions_are_intersected(self, catalog, monkeypatch):
        monkeypatch.setattr(nm, "_get_nats_actor_scope", _scope_superuser)
        catalog["cpu_a"].dimensions = [{"name": "cpu"}, {"name": "mode"}]
        catalog["cpu_a"].save(update_fields=["dimensions"])
        mem = _metric(catalog["obj"], catalog["plugin_a"], "mem_usage", display_name="内存使用率", dimensions=[{"name": "mode"}, {"name": "disk"}])
        _stub_plugins(monkeypatch, {catalog["host_a"].id: [catalog["plugin_a"].id]})
        out = nm.list_metric_dimensions(
            [catalog["cpu_a"].id, mem.id],
            user_info=USER_INFO,
            instance_ids=[catalog["host_a"].id],
            monitor_object_id=catalog["obj"].id,
        )
        assert out["result"] is True
        assert [row["name"] for row in out["data"]] == ["mode"]

    def test_unauthorized_instance_is_rejected_for_multi_select(self, catalog, monkeypatch):
        monkeypatch.setattr(nm, "_get_nats_actor_scope", _scope_viewer)
        monkeypatch.setattr(
            "apps.monitor.services.authorized_metric_query.get_permission_rules",
            lambda *args, **kwargs: {"instance": [], "team": []},
        )
        monkeypatch.setattr(
            "apps.monitor.services.authorized_metric_query.permission_filter",
            lambda model, permission, **kwargs: model.objects.none(),
        )
        out = nm.list_metric_dimensions(
            [catalog["cpu_a"].id, catalog["cpu_b"].id],
            user_info={**USER_INFO, "user": "viewer"},
            instance_ids=[catalog["host_a"].id],
            monitor_object_id=catalog["obj"].id,
        )
        assert out["result"] is False
        assert out["data"] == []


class TestUnchangedQueryPaths:
    def test_prepare_still_uses_requested_metric_id(self, catalog, mocker):
        from apps.monitor.services.authorized_metric_query import AuthorizedMetricQueryService

        mocker.patch(
            "apps.monitor.services.authorized_metric_query.Metrics.get_metrics_range",
            return_value={"status": "success", "data": {"result": []}},
        )
        service = AuthorizedMetricQueryService(
            user=SimpleNamespace(username="admin", domain="domain.com", is_superuser=True),
            current_team=1,
            include_children=False,
        )
        prepared = service.prepare(
            {
                "monitor_object_id": catalog["obj"].id,
                "metric_id": catalog["cpu_a"].id,
                "instance_ids": [catalog["host_b"].id],
                "start": 1000,
                "end": 61000,
                "step": "60s",
            }
        )
        assert prepared.metric.id == catalog["cpu_a"].id
        assert "cpu_usage_percent" in prepared.query
