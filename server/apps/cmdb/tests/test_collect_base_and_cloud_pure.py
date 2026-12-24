# -*- coding: utf-8 -*-
"""CollectBase 共享逻辑 + aliyun/qcloud 采集插件纯方法测试。

CollectBase：prom_sql 构造、convert_datetime_format ISO 转换、run() 编排、
check_metrics 断言。aliyun/qcloud：inst_name 拼接、belong 关联、check_task_id。
只 mock 真实外部边界（CollectModels DB、VM 查询）。
"""
import time
from types import SimpleNamespace

import pytest

from apps.cmdb.collection.collect_plugin.base import CollectBase, is_failed_vm_metric
from apps.cmdb.collection.collect_util import timestamp_gt_one_day_ago
from apps.cmdb.collection.metrics_cannula import MetricsCannula

# --------------------------------------------------------------------------
# collect_util
# --------------------------------------------------------------------------


def test_timestamp_gt_one_day_ago():
    now = int(time.time())
    assert timestamp_gt_one_day_ago(now - 30) is False  # 30 秒前：未超一天
    assert timestamp_gt_one_day_ago(now - 2 * 86400) is True  # 两天前：超一天


# --------------------------------------------------------------------------
# CollectBase（最小具体子类，不触发 DB）
# --------------------------------------------------------------------------


class _DummyCollect(CollectBase):
    @property
    def _metrics(self):
        return ["host_info_gauge", "host_proc_info_gauge"]

    def format_data(self, data):
        self.result["raw"] = data

    def format_metrics(self):
        self.result["formatted"] = True


def _dummy(monkeypatch, model_id="host"):
    # 直接给定 inst_name，避免 __init__ 走 get_collect_inst() 的 DB
    runner = _DummyCollect(inst_name="h1", inst_id=1, task_id=42)
    monkeypatch.setattr(type(runner), "model_id", property(lambda self: model_id))
    return runner


def test_collect_base_init_metrics_dict(monkeypatch):
    r = _dummy(monkeypatch)
    # 每个 metric 一个空列表。主机指标名本身已是 VM 序列名，不会多出别名。
    assert set(r.collection_metrics_dict.keys()) == {"host_info_gauge", "host_proc_info_gauge"}
    assert r.collection_metrics_dict["host_info_gauge"] == []
    assert r._instance_id == "cmdb_42"
    assert r.asso == "assos"


class _PcMetricCollect(CollectBase):
    formatted = False

    @property
    def _metrics(self):
        return ["pc_info", "pc_software_info"]

    def format_data(self, data):
        for row in data["result"]:
            name = row["metric"]["__name__"]
            self.collection_metrics_dict[name].append(row["metric"])

    def format_metrics(self):
        self.formatted = True


def test_pc_metric_buckets_accept_vm_series_name():
    runner = _PcMetricCollect(inst_name="pc-task", inst_id="cmdb_7", task_id=7)
    assert runner.collection_metrics_dict["pc_info"] is runner.collection_metrics_dict["pc_info_gauge"]
    software = runner.collection_metrics_dict
    assert software["pc_software_info"] is software["pc_software_info_gauge"]


@pytest.mark.django_db
def test_pc_run_writes_gauge_rows_when_round_metadata_is_missing(monkeypatch):
    from apps.cmdb.tests.test_pc_reconcile_service import InMemoryGraph

    graph = InMemoryGraph()
    monkeypatch.setattr("apps.cmdb.services.pc_discovery.GraphClient", lambda *a, **k: graph)
    task = SimpleNamespace(id=7, team=[1], data_cleanup_strategy="")
    runner = _PcMetricCollect(inst_name="pc-task", inst_id="cmdb_7", task_id=7, collect_inst=task)
    runner.query_data = lambda: {
        "result": [
            {
                "metric": {
                    "__name__": "pc_info_gauge",
                    "bk_obj_id": "pc",
                    "inst_name": "WIN-E52E0142-F9D8-AF4E-9017-7E8B53CDEE40",
                    "host_name": "OMCEXCHANGE02",
                    "ip_addr": "10.11.27.31",
                    "os_type": "windows",
                    "collection_target": "10.11.27.31",
                    "collect_status": "success",
                },
                "value": [1753200000, "1"],
            },
            {
                "metric": {
                    "__name__": "pc_software_info_gauge",
                    "bk_obj_id": "pc_software",
                    "inst_name": "SW-001",
                    "pc_inst_name": "WIN-E52E0142-F9D8-AF4E-9017-7E8B53CDEE40",
                    "name": "Chrome",
                    "software_key": "chrome",
                    "collection_target": "10.11.27.31",
                    "collect_status": "success",
                },
                "value": [1753200000, "1"],
            },
        ]
    }

    result = runner.run()

    assert runner.formatted is False
    assert "WIN-E52E0142-F9D8-AF4E-9017-7E8B53CDEE40" in graph.store
    assert "SW-001" in graph.store
    summary = result["__task_format_data__"]["pc_summary"]
    assert summary["pc_total"] == 1
    assert summary["pc_partial"] == 1
    assert summary["software_added"] == 1
    assert result["__task_format_data__"]["delete"] == []


@pytest.mark.django_db
def test_complete_windows_round_keeps_the_pc_it_just_wrote(monkeypatch):
    """插件先写入 PC，再把模型结果交给通用对账。完整快照不能把刚写入的那台删掉。"""
    from apps.cmdb.constants.constants import DataCleanupStrategy
    from apps.cmdb.tests.test_pc_reconcile_service import InMemoryGraph

    PCCollectionPlugin = pytest.importorskip("apps.cmdb_enterprise.collect.pc").PCCollectionPlugin

    graph = InMemoryGraph()
    monkeypatch.setattr("apps.cmdb.services.pc_discovery.GraphClient", lambda *a, **k: graph)
    monkeypatch.setattr("apps.cmdb.collection.common.GraphClient", lambda *a, **k: graph)
    monkeypatch.setattr("apps.cmdb.collection.metrics_cannula.GraphClient", lambda *a, **k: graph)
    monkeypatch.setattr("apps.cmdb.services.model.ModelManage.search_model_attr", lambda model_id: [])
    monkeypatch.setattr("apps.cmdb.collection.common.write_collect_instance_change_records", lambda *a, **k: None)
    monkeypatch.setattr("apps.cmdb.services.collect_reconcile.load_write_context", lambda task_id: None)
    monkeypatch.setattr(
        "apps.cmdb.services.auto_relation_reconcile.schedule_incoming_rule_full_sync_by_model_ids",
        lambda *a, **k: None,
    )
    inst_name = "WIN-E52E0142-F9D8-AF4E-9017-7E8B53CDEE40"
    task = SimpleNamespace(
        id=7,
        team=[1],
        model_id="pc",
        name="pc-windows",
        data_cleanup_strategy=DataCleanupStrategy.IMMEDIATELY,
        expire_days=0,
        instances=[],
    )

    class _Reader:
        def __init__(self, _task):
            pass

        def get_many(self, _lookups, *, model_id):
            return {}

    def _query_data(self):
        return {
            "result": [
                {
                    "metric": {
                        "__name__": "pc_info",
                        "bk_obj_id": "pc",
                        "inst_name": inst_name,
                        "os_type": "windows",
                        "host_name": "OMCEXCHANGE02",
                        "ip_addr": "10.11.27.31",
                        "collect_status": "success",
                    },
                    "value": [1753200000, "1"],
                }
            ]
        }

    monkeypatch.setattr(PCCollectionPlugin, "query_data", _query_data)
    monkeypatch.setattr(PCCollectionPlugin, "round_metadata_reader_factory", _Reader)
    cannula = MetricsCannula(
        None,
        [1],
        None,
        7,
        PCCollectionPlugin,
        filter_collect_task=False,
        data_cleanup_strategy=DataCleanupStrategy.IMMEDIATELY,
        plugin_kwargs={"collect_inst": task, "snapshot_complete": True},
        reconcile_task_assets=True,
        task=task,
    )
    result = cannula.collect_controller()

    assert inst_name in graph.store
    deleted = [item.get("inst_name") for item in result.get("pc", {}).get("delete", {}).get("success", [])]
    assert deleted == []


def test_failed_gauge_row_is_not_written(monkeypatch):
    from apps.cmdb.services.pc_discovery import publish_pc_collected_metrics
    from apps.cmdb.tests.test_pc_reconcile_service import InMemoryGraph

    graph = InMemoryGraph()
    monkeypatch.setattr("apps.cmdb.services.pc_discovery.GraphClient", lambda *a, **k: graph)
    plugin = SimpleNamespace(
        raw_data=[
            {
                "metric": {
                    "__name__": "pc_info_gauge",
                    "bk_obj_id": "pc",
                    "inst_name": "WIN-FAIL",
                    "os_type": "windows",
                    "collection_target": "10.11.27.30",
                    "collect_status": "failed",
                },
                "value": [1753200000, "1"],
            }
        ],
        result={},
        get_collect_inst=lambda: SimpleNamespace(id=7, team=[1], data_cleanup_strategy=""),
        TASK_FORMAT_DATA_KEY="__task_format_data__",
        _MODEL_ID="pc",
    )
    publish_pc_collected_metrics(plugin)
    summary = plugin.result["__task_format_data__"]["pc_summary"]
    assert graph.store == {}
    assert plugin.result["__task_format_data__"]["delete"] == []
    assert summary["pc_total"] == 1
    assert summary["pc_failed"] == 1
    assert summary["pc_complete"] == 0
    assert plugin.result["__task_format_data__"]["update"] == [
        {"inst_name": "10.11.27.30", "model_id": "pc", "_status": "failed", "_error": "COLLECT_FAILED"}
    ]
    assert plugin._MODEL_ID is None


@pytest.mark.django_db
def test_failed_pc_keeps_successful_peer_and_skips_software_only_failure(monkeypatch):
    from apps.cmdb.constants.constants import CollectRunStatusType
    from apps.cmdb.services.pc_discovery import publish_pc_collected_metrics
    from apps.cmdb.tasks.celery_tasks import _decide_collect_exec_status
    from apps.cmdb.tests.test_pc_reconcile_service import InMemoryGraph

    graph = InMemoryGraph()
    monkeypatch.setattr("apps.cmdb.services.pc_discovery.GraphClient", lambda *a, **k: graph)
    plugin = SimpleNamespace(
        raw_data=[
            {
                "metric": {
                    "__name__": "pc_info_gauge",
                    "bk_obj_id": "pc",
                    "inst_name": "WIN-OK",
                    "os_type": "windows",
                    "collection_target": "10.11.27.31",
                    "collect_status": "success",
                },
                "value": [1753200000, "1"],
            },
            {
                "metric": {
                    "__name__": "pc_info_gauge",
                    "bk_obj_id": "pc",
                    "inst_name": "WIN-FAIL",
                    "os_type": "windows",
                    "collection_target": "10.11.27.30",
                    "collect_status": "failed",
                },
                "value": [1753200000, "1"],
            },
            {
                "metric": {
                    "__name__": "pc_info_gauge",
                    "bk_obj_id": "pc",
                    "inst_name": "WIN-FAIL",
                    "collection_target": "10.11.27.30",
                    "cmdb_collect_error": "duplicate",
                },
                "value": [1753200001, "1"],
            },
            {
                "metric": {
                    "__name__": "pc_software_info_gauge",
                    "bk_obj_id": "pc_software",
                    "inst_name": "SW-FAIL",
                    "collect_status": "failed",
                },
                "value": [1753200000, "1"],
            },
        ],
        result={},
        get_collect_inst=lambda: SimpleNamespace(id=7, team=[1], data_cleanup_strategy=""),
        TASK_FORMAT_DATA_KEY="__task_format_data__",
        _MODEL_ID="pc",
    )
    publish_pc_collected_metrics(plugin)
    summary = plugin.result["__task_format_data__"]["pc_summary"]
    assert "WIN-OK" in graph.store
    assert "WIN-FAIL" not in graph.store
    assert plugin.result["__task_format_data__"]["delete"] == []
    assert summary["pc_total"] == 2
    assert summary["pc_partial"] == 1
    assert summary["pc_failed"] == 1
    status = _decide_collect_exec_status(
        {
            "add": 1,
            "add_error": 0,
            "update": 1,
            "update_error": 1,
            "delete": 0,
            "delete_error": 0,
            "association": 0,
            "association_error": 0,
            "collect_success": 1,
            "collect_failed": 1,
        },
        raw_data=[{"__time__": "t"}],
        pc_summary=summary,
    )
    assert status == CollectRunStatusType.PARTIAL_SUCCESS


def test_host_run_still_uses_its_own_formatter():
    class _HostCollect(CollectBase):
        formatted = False

        @property
        def _metrics(self):
            return ["host_info_gauge"]

        def format_data(self, data):
            self.rows = [row["metric"]["__name__"] for row in data["result"]]

        def format_metrics(self):
            self.formatted = True
            self.result["host"] = [{"inst_name": "host-a"}]

    runner = _HostCollect(inst_name="host-a", inst_id="cmdb_42", task_id=42)
    runner.query_data = lambda: {"result": [{"metric": {"__name__": "host_info_gauge", "collect_status": "success"}, "value": [1, "1"]}]}
    result = runner.run()
    assert runner.formatted is True
    assert runner.rows == ["host_info_gauge"]
    assert result["host"][0]["inst_name"] == "host-a"


def test_task_format_payload_is_not_reconciled_as_instances(monkeypatch):
    seen = []
    deleted = []

    class _Graph:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def query_entity(self, _label, params):
            if any(item.get("field") == "collect_task" for item in params):
                return [{"_id": 1, "model_id": "pc", "inst_name": "WIN-EXISTING", "collect_task": 7}], 1
            return [], 0

    class _Management:
        def __init__(self, _organization, _inst_name, model_id, old_data, new_data, *_args, **_kwargs):
            seen.append(model_id)
            if model_id == "pc" and old_data and not new_data:
                deleted.extend(old_data)

        def controller(self):
            return {
                "add": {"success": [], "failed": []},
                "update": {"success": [], "failed": []},
                "delete": {"success": [], "failed": []},
            }

    monkeypatch.setattr("apps.cmdb.collection.metrics_cannula.GraphClient", lambda *_a, **_k: _Graph())
    monkeypatch.setattr("apps.cmdb.collection.metrics_cannula.Management", _Management)
    cannula = MetricsCannula(
        inst_id="cmdb_7",
        organization=[1],
        inst_name="pc-task",
        task_id=7,
        collect_plugin=SimpleNamespace(TASK_FORMAT_DATA_KEY="__task_format_data__"),
        default_metrics={
            "__task_format_data__": [{"inst_name": "WIN-NEW"}],
        },
        reconcile_task_assets=True,
        task=SimpleNamespace(model_id="pc", expire_days=0, instances=[]),
    )
    cannula._collect_models()
    assert seen == []
    assert deleted == []


def test_empty_pc_metrics_are_not_reconciled_as_full_delete(monkeypatch):
    """企业插件 run() 返回 {pc: []}。专用对账已写入，空列表不能再进通用立即清理。"""
    seen = []
    deleted = []

    class _Graph:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def query_entity(self, _label, params):
            if any(item.get("field") == "collect_task" for item in params):
                return [{"_id": 1, "model_id": "pc", "inst_name": "WIN-EXISTING", "collect_task": 7}], 1
            return [], 0

    class _Management:
        def __init__(self, _organization, _inst_name, model_id, old_data, new_data, *_args, **_kwargs):
            seen.append(model_id)
            if model_id == "pc" and old_data and not new_data:
                deleted.extend(old_data)

        def controller(self):
            return {
                "add": {"success": [], "failed": []},
                "update": {"success": [], "failed": []},
                "delete": {"success": [], "failed": []},
            }

    monkeypatch.setattr("apps.cmdb.collection.metrics_cannula.GraphClient", lambda *_a, **_k: _Graph())
    monkeypatch.setattr("apps.cmdb.collection.metrics_cannula.Management", _Management)
    cannula = MetricsCannula(
        inst_id="cmdb_7",
        organization=[1],
        inst_name="pc-task",
        task_id=7,
        collect_plugin=SimpleNamespace(TASK_FORMAT_DATA_KEY="__task_format_data__"),
        default_metrics={"pc": []},
        reconcile_task_assets=True,
        task=SimpleNamespace(model_id="pc", expire_days=0, instances=[]),
    )
    cannula._reconcile_for = lambda _model_id: None
    cannula._collect_models()
    assert seen == []
    assert deleted == []


def test_task_format_payload_outside_pc_keeps_original_behavior(monkeypatch):
    seen = []

    class _Graph:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def query_entity(self, *_args, **_kwargs):
            return [], 0

    class _Management:
        def __init__(self, _organization, _inst_name, model_id, *_args, **_kwargs):
            seen.append(model_id)

        def controller(self):
            return {
                "add": {"success": [], "failed": []},
                "update": {"success": [], "failed": []},
                "delete": {"success": [], "failed": []},
            }

    monkeypatch.setattr("apps.cmdb.collection.metrics_cannula.GraphClient", lambda *_a, **_k: _Graph())
    monkeypatch.setattr("apps.cmdb.collection.metrics_cannula.Management", _Management)
    cannula = MetricsCannula(
        inst_id="cmdb_7",
        organization=[1],
        inst_name="host-task",
        task_id=7,
        collect_plugin=SimpleNamespace(TASK_FORMAT_DATA_KEY="__task_format_data__"),
        default_metrics={"__task_format_data__": [{"inst_name": "host-a"}]},
        reconcile_task_assets=True,
        task=SimpleNamespace(model_id="host", expire_days=0, instances=[]),
    )
    cannula._reconcile_for = lambda _model_id: None
    result = cannula._collect_models()
    assert seen == ["__task_format_data__"]
    assert result["all"] == 1


def test_collect_base_init_backfills_inst_name_from_list_instances(monkeypatch):
    monkeypatch.setattr(
        CollectBase,
        "get_collect_inst",
        lambda self: SimpleNamespace(instances=[{"inst_name": "host-a"}], model_id="host"),
    )
    runner = _DummyCollect(inst_name="", inst_id=1, task_id=42)
    assert runner.inst_name == "host-a"


def test_collect_base_init_does_not_backfill_first_name_when_multiple_instances(monkeypatch):
    monkeypatch.setattr(
        CollectBase,
        "get_collect_inst",
        lambda self: SimpleNamespace(
            instances=[{"inst_name": "host-a", "_id": "h1"}, {"inst_name": "host-b", "_id": "h2"}],
            model_id="host",
        ),
    )
    runner = _DummyCollect(inst_name="", inst_id=None, task_id=42)
    assert runner.inst_name == ""


def test_collect_base_init_skips_dict_instances_for_ip_tasks(monkeypatch):
    monkeypatch.setattr(
        CollectBase,
        "get_collect_inst",
        lambda self: SimpleNamespace(instances={"subnet_ids": [714], "scan_method": "icmp"}, model_id="ip"),
    )
    runner = _DummyCollect(inst_name="", inst_id=None, task_id=294)
    assert runner.inst_name == ""


def test_collect_base_prom_sql(monkeypatch):
    r = _dummy(monkeypatch)
    sql = r.prom_sql()
    assert sql == "{__name__=~\"^(host_info_gauge|host_proc_info_gauge)$\",instance_id='cmdb_42'}"
    assert " or " not in sql


def test_collect_base_prom_sql_keeps_single_metric_selector(monkeypatch):
    class _SingleMetricCollect(_DummyCollect):
        @property
        def _metrics(self):
            return ["host_info_gauge"]

    runner = _SingleMetricCollect(inst_name="h1", inst_id=1, task_id=42)
    monkeypatch.setattr(type(runner), "model_id", property(lambda self: "host"))
    assert runner.prom_sql() == "host_info_gauge{instance_id='cmdb_42'}"


def test_collect_base_check_metrics(monkeypatch):
    r = _dummy(monkeypatch)
    assert r.check_metrics() is True


def test_collect_base_convert_datetime_format():
    out = CollectBase.convert_datetime_format("2025-01-02 03:04:05")
    assert out == "2025-01-02T03:04:05+00:00"


def test_collect_base_convert_datetime_empty():
    assert CollectBase.convert_datetime_format("") == ""


def test_collect_base_convert_datetime_invalid():
    # 非法格式 → 捕获异常返回空串（不抛）
    assert CollectBase.convert_datetime_format("not-a-time") == ""


def test_collect_base_run_orchestration(monkeypatch):
    r = _dummy(monkeypatch)
    # query_data 走 Collection().query，mock 成返回固定结构
    monkeypatch.setattr(r, "query_data", lambda: {"result": [{"metric": {}, "value": [1, "1"]}]})
    out = r.run()
    assert out["formatted"] is True
    assert r.raw_data == [{"metric": {}, "value": [1, "1"]}]


def test_collect_base_run_keeps_failed_raw_rows_but_formats_only_success(monkeypatch):
    runner = _dummy(monkeypatch)
    rows = [
        {
            "metric": {"__name__": "host_info_gauge", "host": "10.0.0.1"},
            "value": [1, "1"],
        },
        {
            "metric": {
                "__name__": "network_info_gauge",
                "host": "10.0.0.2",
                "collect_status": "failed",
            },
            "value": [1, "0"],
        },
        {
            "metric": {
                "__name__": "cloud_info_gauge",
                "host": "10.0.0.3",
                "cmdb_collect_error": "auth failed",
            },
            "value": [1, "0"],
        },
    ]
    monkeypatch.setattr(runner, "query_data", lambda: {"result": rows})

    result = runner.run()

    assert runner.raw_data == rows
    assert result["raw"]["result"] == [rows[0]]


def test_collect_base_query_data(monkeypatch):
    r = _dummy(monkeypatch)
    captured = {}

    class _FakeCollection:
        def query(self, sql):
            captured["sql"] = sql
            return {"data": {"result": [1, 2, 3]}}

    monkeypatch.setattr("apps.cmdb.collection.collect_plugin.base.Collection", lambda: _FakeCollection())
    out = r.query_data()
    assert out == {"result": [1, 2, 3]}
    assert "instance_id='cmdb_42'" in captured["sql"]


def test_collect_base_query_data_uses_completed_round_bounds(monkeypatch):
    runner = _DummyCollect(
        inst_name="h1",
        inst_id=1,
        task_id=42,
        round_ts=1_700_000_100,
        round_completed_at=1_700_000_200,
    )
    captured = {}

    class _FakeCollection:
        def query(self, sql, **kwargs):
            captured["sql"] = sql
            captured["kwargs"] = kwargs
            return {"data": {"result": []}}

    monkeypatch.setattr("apps.cmdb.collection.collect_plugin.base.Collection", lambda: _FakeCollection())

    assert runner.query_data() == {"result": []}
    assert captured["kwargs"] == {
        "min_timestamp": 1_700_000_100,
        "max_timestamp": 1_700_000_200,
    }


def test_collect_base_keeps_explicit_snapshot_completeness():
    complete = _DummyCollect(inst_name="h1", inst_id=1, task_id=42, snapshot_complete=True)
    partial = _DummyCollect(inst_name="h1", inst_id=1, task_id=42, snapshot_complete=False)

    assert complete.snapshot_complete is True
    assert partial.snapshot_complete is False


def test_collect_error_marks_the_metric_failed_even_if_status_was_overwritten():
    assert is_failed_vm_metric({"metric": {"collect_status": "success", "collect_error": "tls_handshake_failed"}}) is True
    assert is_failed_vm_metric({"metric": {"collect_status": "failed"}}) is True
    assert is_failed_vm_metric({"metric": {"collect_status": "success", "issuer": "CN=Test"}}) is False


# --------------------------------------------------------------------------
# Aliyun 纯方法
# --------------------------------------------------------------------------


def _aliyun(monkeypatch, model_id="aliyun_ecs", task_id="7"):
    from apps.cmdb.collection.collect_plugin.aliyun import AliyunCollectMetrics

    # _metrics property 会触发 get_collection_plugin/DB；构造期需绕开 check_metrics 用的 _metrics
    monkeypatch.setattr(AliyunCollectMetrics, "_metrics", property(lambda self: ["m_info_gauge"]))
    monkeypatch.setattr(AliyunCollectMetrics, "model_id", property(lambda self: model_id))
    return AliyunCollectMetrics(inst_name="阿里云生产", inst_id=1, task_id=task_id)


def test_aliyun_set_instance_inst_name(monkeypatch):
    from apps.cmdb.collection.collect_plugin.aliyun import AliyunCollectMetrics

    name = AliyunCollectMetrics.set_instance_inst_name({"resource_name": "web", "resource_id": "i-001"})
    assert name == "web(i-001)"


def test_aliyun_check_task_id(monkeypatch):
    # instance_id 形如 "{account}_{task_id}"；split 出的是字符串，故 self.task_id 也须为字符串才匹配
    r = _aliyun(monkeypatch, task_id="7")
    assert r.check_task_id("acct_7") is True
    assert r.check_task_id("acct_99") is False


def test_aliyun_check_task_id_accepts_django_integer_pk(monkeypatch):
    # Django 主键是整数，必须与标签中的字符串任务 ID 匹配。
    r = _aliyun(monkeypatch, task_id=7)
    assert r.check_task_id("acct_7") is True


def test_aliyun_set_asso_instances(monkeypatch):
    r = _aliyun(monkeypatch)
    out = r.set_asso_instances({}, model_id="aliyun_ecs")
    assert out == [
        {
            "model_id": "aliyun_account",
            "inst_name": "阿里云生产",
            "asst_id": "belong",
            "model_asst_id": "aliyun_ecs_belong_aliyun_account",
        }
    ]


# --------------------------------------------------------------------------
# QCloud 纯方法
# --------------------------------------------------------------------------


def _qcloud(monkeypatch, model_id="qcloud_cvm"):
    from apps.cmdb.collection.collect_plugin.qcloud import QCloudCollectMetrics

    monkeypatch.setattr(QCloudCollectMetrics, "_metrics", property(lambda self: ["m_info_gauge"]))
    monkeypatch.setattr(QCloudCollectMetrics, "model_id", property(lambda self: model_id))
    return QCloudCollectMetrics(inst_name="腾讯云生产", inst_id=1, task_id=3)


def test_qcloud_set_instance_inst_name():
    from apps.cmdb.collection.collect_plugin.qcloud import QCloudCollectMetrics

    name = QCloudCollectMetrics.set_instance_inst_name({"resource_name": "cvm", "resource_id": "ins-9"})
    assert name == "cvm_ins-9"


def test_qcloud_set_asso_instances(monkeypatch):
    r = _qcloud(monkeypatch)
    out = r.set_asso_instances({}, model_id="qcloud_cvm")
    assert out == [
        {
            "model_id": "qcloud",
            "inst_name": "腾讯云生产",
            "asst_id": "belong",
            "model_asst_id": "qcloud_cvm_belong_qcloud",
        }
    ]


def test_qcloud_format_metrics_skips_collect_error(monkeypatch):
    """qcloud format_metrics：带 cmdb_collect_error 的指标被跳过，不进 result。"""
    r = _qcloud(monkeypatch, model_id="qcloud_cvm")
    monkeypatch.setattr(
        type(r),
        "model_field_mapping",
        property(lambda self: {"qcloud_cvm": {"name": "resource_name"}}),
    )
    r.collection_metrics_dict = {
        "qcloud_cvm_info_gauge": [
            {"cmdb_collect_error": "auth failed", "resource_name": "x", "resource_id": "1"},
            {"resource_name": "ok", "resource_id": "2"},
        ]
    }
    r.format_metrics()
    assert r.result["qcloud_cvm"] == [{"name": "ok"}]


def test_qcloud_format_metrics_skips_incomplete_identity(monkeypatch):
    """缺 resource_name 或 resource_id 的指标被跳过。"""
    r = _qcloud(monkeypatch, model_id="qcloud_cvm")
    monkeypatch.setattr(
        type(r),
        "model_field_mapping",
        property(lambda self: {"qcloud_cvm": {"name": "resource_name"}}),
    )
    r.collection_metrics_dict = {
        "qcloud_cvm_info_gauge": [
            {"resource_name": "noid"},  # 缺 resource_id
            {"resource_id": "noname"},  # 缺 resource_name
        ]
    }
    r.format_metrics()
    assert r.result["qcloud_cvm"] == []


def test_qcloud_cvm_metric_tag_label_becomes_list_and_blank_does_not_clear(monkeypatch):
    from apps.cmdb.collection.common import Management
    from apps.cmdb.collection.plugins.base import bind_collection_mapping
    from apps.cmdb.collection.plugins.community.cloud.qcloud import QCloudCollectionPlugin

    r = _qcloud(monkeypatch, model_id="qcloud_cvm")
    mapping = {model_id: bind_collection_mapping(r, fields) for model_id, fields in QCloudCollectionPlugin.field_mappings.items()}
    monkeypatch.setattr(type(r), "model_field_mapping", property(lambda self: mapping))
    r.collection_metrics_dict = {
        "qcloud_cvm_info_gauge": [
            {
                "resource_name": "cvm-a",
                "resource_id": "ins-1",
                "tag": "%5B%22owner%3Aacme%2Cinc%22%2C%22env%3Aprod%22%5D",
                "vcpus": "2",
                "memory_mb": "2048",
            },
            {"resource_name": "cvm-b", "resource_id": "ins-2", "vcpus": "1", "memory_mb": "1024"},
        ]
    }
    r.format_metrics()
    rows = {row["resource_id"]: row for row in r.result["qcloud_cvm"]}
    assert Management.coerce_collected_tag(rows["ins-1"])["tag"] == ["owner:acme,inc", "env:prod"]
    assert "tag" not in Management.coerce_collected_tag(rows["ins-2"])
    for model_id in ("qcloud_cvm", "qcloud_mysql", "qcloud_redis", "qcloud_rocketmq", "qcloud_bucket", "qcloud_domain"):
        assert QCloudCollectionPlugin.field_mappings[model_id]["tag"] == "tag"


def test_cloud_checks_time_before_status_and_only_until_first_fresh_sample():
    from apps.cmdb.collection.collect_plugin.hwcloud import HwCloudCollectMetrics

    collector = HwCloudCollectMetrics.__new__(HwCloudCollectMetrics)
    collector.timestamp_gt = False
    collector.collection_metrics_dict = {"host": []}

    def sample(ts, status):
        return {"metric": {"__name__": "host", "collect_status": status}, "value": [ts, "1"]}

    fresh = time.time()
    collector.format_data({"result": [sample(1, "failed"), sample(fresh, "success")]})
    assert not collector.timestamp_gt
    assert collector.collection_metrics_dict["host"] == []

    collector.format_data({"result": [sample(fresh, "failed"), sample(1, "success")]})
    assert collector.timestamp_gt
    assert collector.collection_metrics_dict["host"] == [{"__name__": "host", "collect_status": "success", "index_key": "host", "index_value": "1"}]


def test_cloud_task_filter_precedes_sample_unpack_and_time_check():
    from apps.cmdb.collection.collect_plugin.aliyun import AliyunCollectMetrics
    from apps.cmdb.collection.collect_plugin.volcengine import VolcengineCollectMetrics

    for cls, missing_id_error in [(AliyunCollectMetrics, KeyError), (VolcengineCollectMetrics, ValueError)]:
        collector = cls.__new__(cls)
        collector.task_id = 7
        collector.timestamp_gt = False
        collector.collection_metrics_dict = {"host": []}
        other = {"metric": {"__name__": "host", "instance_id": "cmdb_8"}, "value": []}
        own = {"metric": {"__name__": "host", "instance_id": "cmdb_7"}, "value": [time.time(), "2"]}
        collector.format_data({"result": [other, own]})
        assert [row["index_value"] for row in collector.collection_metrics_dict["host"]] == ["2"]
        with pytest.raises(missing_id_error):
            collector.format_data({"result": [{"metric": {"__name__": "host"}, "value": []}]})
