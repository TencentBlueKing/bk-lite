import logging
import re
from types import SimpleNamespace

import pytest

from apps.monitor.models import Metric, MetricGroup, MonitorInstance, MonitorObject, MonitorPlugin
from apps.monitor.services.authorized_metric_query import AuthorizedMetricQueryError, AuthorizedMetricQueryService
from apps.monitor.services.metric_query_contract import QUERY_BYTE_BUDGET
from apps.monitor.services.metrics import Metrics, MetricsQueryBudgetExceeded

pytestmark = pytest.mark.django_db

VM_QUERY_LEN_LIMIT = 16384
SHORT_RANGE_QUERY = 'limitk(2001, avg(cpu_usage{instance_id=~"host000000000001|host000000000002", ' 'collect_type!="script"}) by (instance_id))'


def _service():
    return AuthorizedMetricQueryService(
        user=SimpleNamespace(username="root", domain="domain.com", is_superuser=True),
        current_team="1",
        include_children=False,
    )


def _contract(*, name, keys, query, dimensions=None):
    monitor_object = MonitorObject.objects.create(name=name, instance_id_keys=keys)
    plugin = MonitorPlugin.objects.create(name=f"{name}Plugin")
    group = MetricGroup.objects.create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        name=f"{name}Group",
    )
    metric = Metric.objects.create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        metric_group=group,
        name="cpu_usage",
        query=query,
        instance_id_keys=keys,
        dimensions=dimensions or [],
    )
    return monitor_object, metric


def _create_instances(monitor_object, instance_ids):
    MonitorInstance.objects.bulk_create(
        [MonitorInstance(id=instance_id, name=instance_id, monitor_object=monitor_object) for instance_id in instance_ids],
        batch_size=500,
    )


def _payload(monitor_object, metric, instance_ids, **extra):
    body = {
        "monitor_object_id": monitor_object.id,
        "metric_id": metric.id,
        "instance_ids": list(instance_ids),
        "start": 1000,
        "end": 61000,
        "step": "60s",
    }
    body.update(extra)
    return body


def _install_vm(monkeypatch, query_range):
    monkeypatch.setattr(
        "apps.monitor.services.metrics.VictoriaMetricsAPI",
        lambda: SimpleNamespace(query_range=query_range),
    )


def _regex_instance_ids(query: str) -> list[str]:
    matched = re.search(r'instance_id=~"([^"]*)"', query)
    assert matched, query
    return [item for item in matched.group(1).split("|") if item]


def _pod_pairs(query: str) -> list[tuple[str, str]]:
    return re.findall(r'cluster="([^"]+)", pod="([^"]+)"', query)


def _assert_partition(groups, expected):
    flat = [item for group in groups for item in group]
    assert sorted(flat) == sorted(expected)
    assert len(flat) == len(set(flat))
    assert all(group for group in groups)


def _assert_query_bytes(query: str):
    size = len(query.encode("utf-8"))
    assert size <= QUERY_BYTE_BUDGET
    assert size < VM_QUERY_LEN_LIMIT


def test_short_range_query_keeps_the_current_text_and_calls_vm_once(monkeypatch, caplog):
    monitor_object, metric = _contract(
        name="ShortRangeObject",
        keys=["instance_id"],
        query="cpu_usage{__$labels__}",
    )
    instance_ids = ["host000000000001", "host000000000002"]
    _create_instances(monitor_object, instance_ids)
    calls = []

    def query_range(query, start, end, step):
        calls.append((query, start, end, step))
        return {"status": "success", "data": {"result": []}}

    _install_vm(monkeypatch, query_range)
    caplog.set_level(logging.DEBUG, logger="monitor")

    result = _service().query_range(_payload(monitor_object, metric, instance_ids))

    assert result["status"] == "success"
    assert calls == [(SHORT_RANGE_QUERY, 1.0, 61.0, "60s")]
    assert [record for record in caplog.records if "metric_range_query_chunked" in record.getMessage()] == []


def test_single_key_over_long_query_is_chunked_and_merged(monkeypatch, caplog):
    monitor_object, metric = _contract(
        name="HostChunkObject",
        keys=["instance_id"],
        query="cpu_SENTINEL_QUERY{__$labels__}",
        dimensions=[{"name": "mode"}],
    )
    instance_ids = ["sentinelhost0001", *[f"h{index:015d}" for index in range(1, 1200)]]
    _create_instances(monitor_object, instance_ids)
    calls = []

    def query_range(query, start, end, step):
        calls.append((query, start, end, step))
        return {
            "status": "success",
            "data": {
                "resultType": "matrix",
                "result": [{"metric": {"chunk": str(len(calls))}, "values": [[start, "1"]]}],
            },
        }

    _install_vm(monkeypatch, query_range)
    caplog.set_level(logging.DEBUG, logger="monitor")

    result = _service().query_range(
        _payload(
            monitor_object,
            metric,
            instance_ids,
            filters=[{"label": "mode", "operator": "=", "value": "idle"}],
        )
    )

    assert len(calls) > 1
    queried_ids = []
    for query, start, end, step in calls:
        _assert_query_bytes(query)
        assert query.startswith("limitk(")
        assert 'mode="idle"' in query
        assert 'collect_type!="script"' in query
        assert "by (instance_id, mode)" in query
        assert (start, end, step) == (1.0, 61.0, "60s")
        queried_ids.append(_regex_instance_ids(query))
    _assert_partition(queried_ids, instance_ids)

    series = result["data"]["result"]
    assert [item["metric"]["chunk"] for item in series] == [str(index) for index in range(1, len(calls) + 1)]

    records = [record for record in caplog.records if record.name == "monitor" and "metric_range_query_chunked" in record.msg]
    assert len(records) == 1
    record = records[0]
    assert record.levelno == logging.DEBUG
    assert record.msg == "event=metric_range_query_chunked chunk_count=%s instance_count=%s"
    assert record.args == (len(calls), 1200)
    assert record.getMessage() == f"event=metric_range_query_chunked chunk_count={len(calls)} instance_count=1200"
    assert "sentinelhost0001" not in caplog.text
    assert "cpu_SENTINEL_QUERY" not in caplog.text
    assert "limitk(" not in caplog.text
    assert [item for item in caplog.records if item.name == "monitor" and item.levelno == logging.INFO and "chunk" in item.getMessage()] == []


def test_composite_key_over_long_query_is_chunked_without_crossing_pairs(monkeypatch):
    monitor_object, metric = _contract(
        name="PodChunkObject",
        keys=["cluster", "pod"],
        query="pod_cpu{__$labels__}",
    )
    pairs = [(f"c{index:015d}", f"p{index:015d}") for index in range(300)]
    instance_ids = [str((cluster, pod)) for cluster, pod in pairs]
    _create_instances(monitor_object, instance_ids)
    calls = []

    def query_range(query, start, end, step):
        calls.append(query)
        return {
            "status": "success",
            "data": {"result": [{"metric": {"chunk": str(len(calls))}, "values": [[start, "1"]]}]},
        }

    _install_vm(monkeypatch, query_range)

    result = _service().query_range(_payload(monitor_object, metric, instance_ids))

    assert len(calls) > 1
    found = []
    for query in calls:
        _assert_query_bytes(query)
        assert query.startswith("limitk(")
        assert "cluster=~" not in query
        assert "pod=~" not in query
        assert 'collect_type!="script"' in query
        assert "by (cluster, pod)" in query
        pairs_in_query = _pod_pairs(query)
        if len(pairs_in_query) > 1:
            assert " or " in query
        found.append(pairs_in_query)
    assert any(" or " in query for query in calls)
    _assert_partition(found, pairs)
    assert [item["metric"]["chunk"] for item in result["data"]["result"]] == [str(index) for index in range(1, len(calls) + 1)]


def test_merged_series_over_budget_raises_before_returning_chunks(monkeypatch):
    monkeypatch.setattr(Metrics, "RANGE_QUERY_MAX_SERIES", 1)
    monkeypatch.setattr("apps.monitor.services.authorized_metric_query.QUERY_BYTE_BUDGET", 100)
    monitor_object, metric = _contract(
        name="SeriesBudgetObject",
        keys=["instance_id"],
        query="cpu_usage{__$labels__}",
    )
    instance_ids = ["aaaa000000000001", "aaaa000000000002", "aaaa000000000003"]
    _create_instances(monitor_object, instance_ids)
    calls = []

    def query_range(query, start, end, step):
        calls.append(query)
        return {"status": "success", "data": {"result": [{"metric": {"id": instance_ids[len(calls) - 1]}, "values": [[start, "1"]]}]}}

    _install_vm(monkeypatch, query_range)

    with pytest.raises(MetricsQueryBudgetExceeded) as raised:
        _service().query_range(_payload(monitor_object, metric, instance_ids))

    assert len(calls) == 3
    assert raised.value.data["reason"] == "series"
    assert raised.value.data["actual"]["series"] == 3


def test_detect_gaps_covers_every_chunk(monkeypatch):
    monkeypatch.setattr("apps.monitor.services.authorized_metric_query.QUERY_BYTE_BUDGET", 110)
    monitor_object, metric = _contract(
        name="GapChunkObject",
        keys=["instance_id"],
        query="cpu_usage{__$labels__}",
    )
    instance_ids = ["bbbb000000000001", "bbbb000000000002", "bbbb000000000003"]
    _create_instances(monitor_object, instance_ids)
    calls = []

    def query_range(query, start, end, step):
        calls.append((query, str(step)))
        if str(step) == "60s":
            values = [[600, "1"]]
        else:
            values = [[second, "1"] for second in range(0, 601, 60)]
        return {
            "status": "success",
            "data": {"result": [{"metric": {"instance_id": instance_id}, "values": values} for instance_id in _regex_instance_ids(query)]},
        }

    _install_vm(monkeypatch, query_range)

    result = _service().query_range(
        _payload(
            monitor_object,
            metric,
            instance_ids,
            start=0,
            end=600000,
            step="5m",
            detect_gaps=True,
            collection_interval=60,
        )
    )

    primary = [query for query, step in calls if step != "60s"]
    detection = [query for query, step in calls if step == "60s"]
    assert len(primary) > 1
    assert len(detection) == len(primary)
    _assert_partition([_regex_instance_ids(query) for query in detection], instance_ids)
    for query in detection:
        _assert_query_bytes(query)
    gap_ids = [item["metric"]["instance_id"] for gap in result["data"]["gaps"] for item in gap["series"]]
    assert sorted(gap_ids) == sorted(instance_ids)
    assert result["data"]["gap_detection"] == {"status": "ok", "limited": False}


def test_single_instance_over_byte_budget_does_not_call_vm(monkeypatch, caplog):
    monitor_object, metric = _contract(
        name="HugeInstanceObject",
        keys=["instance_id"],
        query="HUGE_QUERY_SENTINEL" + ("x" * 20000) + "{__$labels__}",
    )
    instance_id = "h000000000000001"
    _create_instances(monitor_object, [instance_id])
    calls = []

    def query_range(*args, **kwargs):
        calls.append(args)
        raise AssertionError("单个超长实例不应访问 VictoriaMetrics")

    _install_vm(monkeypatch, query_range)
    caplog.set_level(logging.DEBUG, logger="monitor")

    with pytest.raises(AuthorizedMetricQueryError) as raised:
        _service().query_range(_payload(monitor_object, metric, [instance_id]))

    assert raised.value.code == "instance_query_too_long"
    assert calls == []
    assert "HUGE_QUERY_SENTINEL" not in caplog.text
    assert instance_id not in caplog.text


def test_vm_failure_in_one_chunk_fails_the_whole_query(monkeypatch):
    monkeypatch.setattr("apps.monitor.services.authorized_metric_query.QUERY_BYTE_BUDGET", 110)
    monitor_object, metric = _contract(
        name="ChunkFailureObject",
        keys=["instance_id"],
        query="cpu_usage{__$labels__}",
    )
    instance_ids = ["cccc000000000001", "cccc000000000002", "cccc000000000003"]
    _create_instances(monitor_object, instance_ids)
    calls = []

    def query_range(query, start, end, step):
        calls.append(query)
        if len(calls) >= 2:
            raise RuntimeError("vm chunk failed")
        return {"status": "success", "data": {"result": [{"metric": {"id": "kept"}, "values": [[start, "1"]]}]}}

    _install_vm(monkeypatch, query_range)

    with pytest.raises(RuntimeError, match="vm chunk failed"):
        _service().query_range(_payload(monitor_object, metric, instance_ids))

    assert len(calls) == 2


def test_card_budget_limits_each_chunk_and_truncates_the_merge(monkeypatch):
    monkeypatch.setattr("apps.monitor.services.authorized_metric_query.QUERY_BYTE_BUDGET", 110)
    monitor_object, metric = _contract(
        name="CardChunkObject",
        keys=["instance_id"],
        query="cpu_usage{__$labels__}",
    )
    instance_ids = ["dddd000000000001", "dddd000000000002", "dddd000000000003"]
    _create_instances(monitor_object, instance_ids)
    calls = []

    def query_range(query, start, end, step):
        calls.append((query, step))
        return {
            "status": "success",
            "data": {"result": [{"metric": {"n": f"{len(calls)}-{index}"}, "values": [[start, "1"]]} for index in range(150)]},
        }

    _install_vm(monkeypatch, query_range)

    result = _service().query_range(_payload(monitor_object, metric, instance_ids, card_budget=True))

    assert len(calls) == 3
    assert [query.startswith("limitk(201, ") for query, _step in calls] == [True, True, True]
    assert len(result["data"]["result"]) == Metrics.CARD_QUERY_MAX_SERIES
    assert result["data"]["series_budget"] == {
        "truncated": True,
        "limit": Metrics.CARD_QUERY_MAX_SERIES,
        "applied": True,
    }
