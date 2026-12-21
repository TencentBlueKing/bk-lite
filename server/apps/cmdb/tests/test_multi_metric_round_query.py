"""完成轮次短窗口必须读到 CollectBase 拼出的每一个指标。

VictoriaMetrics 会把 ``(A or B)[Ns]`` 当成隐式子查询。窗口短于默认步长时，
``last_over_time`` 返回空，Server 随后把本轮判成 empty_raw。
本测试在 ``VM_REPRO_URL`` 指向真实 VictoriaMetrics 时执行；未提供地址则跳过。
"""
import json
import os
import time
import urllib.parse
import urllib.request

import pytest

from apps.cmdb.collection.collect_plugin.base import CollectBase
from apps.cmdb.collection.query_vm import Collection

VM_REPRO_URL = os.getenv("VM_REPRO_URL", "").rstrip("/")


class _ThreeMetricCollect(CollectBase):
    @property
    def _metrics(self):
        return [
            "qcloud_cvm_info_gauge",
            "qcloud_clb_info_gauge",
            "qcloud_eip_info_gauge",
        ]

    def format_data(self, data):
        self.result["raw"] = data

    def format_metrics(self):
        self.result["formatted"] = True


def _import_samples(base, instance_id, sample_ts):
    millis = int(sample_ts * 1000)
    lines = [
        f'qcloud_cvm_info_gauge{{instance_id="{instance_id}",resource_id="ins-1"}} 300 {millis}',
        f'qcloud_clb_info_gauge{{instance_id="{instance_id}",resource_id="lb-1"}} 1 {millis}',
        f'qcloud_eip_info_gauge{{instance_id="{instance_id}",resource_id="eip-1"}} 1 {millis}',
    ]
    req = urllib.request.Request(
        f"{base}/api/v1/import/prometheus",
        data=("\n".join(lines) + "\n").encode(),
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        assert resp.status in (200, 204)


def _wait_until_sample_visible(base, instance_id, timeout=45):
    """VictoriaMetrics 默认要等 search.latencyOffset 后，新写入样本才可查。"""
    deadline = time.time() + timeout
    query = f'qcloud_cvm_info_gauge{{instance_id="{instance_id}"}}'
    while time.time() < deadline:
        body = urllib.parse.urlencode({"query": query}).encode()
        req = urllib.request.Request(
            f"{base}/prometheus/api/v1/query",
            data=body,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode())
        rows = (payload.get("data") or {}).get("result") or []
        if rows:
            return
        time.sleep(1)
    raise AssertionError("导入的样本在超时前仍不可查询")


@pytest.mark.integration
@pytest.mark.skipif(not VM_REPRO_URL, reason="需要 VM_REPRO_URL 指向可写入的 VictoriaMetrics")
def test_completed_round_query_returns_every_collect_base_metric(monkeypatch):
    instance_id = f"cmdb_or_round_{int(time.time())}"
    # VictoriaMetrics 默认 search.latencyOffset=30s，样本必须早于该窗口才能被查询看到。
    started_at = time.time() - 60
    sample_ts = started_at + 15.57
    completed_at = started_at + 15.914
    _import_samples(VM_REPRO_URL, instance_id, sample_ts)
    _wait_until_sample_visible(VM_REPRO_URL, instance_id)

    monkeypatch.setattr("apps.cmdb.collection.query_vm.VICTORIAMETRICS_HOST", VM_REPRO_URL)
    runner = _ThreeMetricCollect(inst_name="acct", inst_id=1, task_id=instance_id.split("_")[-1])
    runner._instance_id = instance_id
    sql = runner.prom_sql()

    payload = Collection().query(
        sql,
        retries=1,
        min_timestamp=started_at,
        max_timestamp=completed_at,
    )
    rows = ((payload or {}).get("data") or {}).get("result") or []
    names = sorted(row["metric"]["__name__"] for row in rows)
    assert names == [
        "qcloud_clb_info_gauge",
        "qcloud_cvm_info_gauge",
        "qcloud_eip_info_gauge",
    ]
    for row in rows:
        assert float(row["value"][1]) in (1.0, 300.0)
