"""数据存储剩余容量按 bytes 输出，使用率与剩余量同源于 vCenter summary（p398_1333）。"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from common.cmp.cloud_apis.resource_apis.cw_vmware import Vmware

METRICS = Path(__file__).resolve().parents[3] / "server/apps/monitor/support-files/plugins/Telegraf/http/vmware/metrics.json"
GIB = 1024**3
TIB = 1024**4


def _datastore(moid, capacity, free, accessible=True):
    return SimpleNamespace(_moId=moid, summary=SimpleNamespace(capacity=capacity, freeSpace=free, accessible=accessible))


def _collect(*datastores):
    """走真实入口 get_weops_monitor_data，只替换 vCenter 连接与性能计数器查询。"""
    driver = Vmware.__new__(Vmware)
    view = SimpleNamespace(view=list(datastores))
    driver.content = SimpleNamespace(rootFolder=None, viewManager=SimpleNamespace(CreateContainerView=lambda *_args: view))
    driver.monitor_data = lambda *_args, **_kwargs: {"result": False, "message": "no perf data"}
    driver.monitor_data_batch = lambda *_args, **_kwargs: {"result": False, "message": "no perf data"}

    result = driver.get_weops_monitor_data(
        resourceId=",".join(item._moId for item in datastores),
        StartTime="2026-12-31 11:55:00",
        EndTime="2026-12-31 12:00:00",
        context={"resources": [{"bk_obj_id": "vmware_ds"}]},
    )
    assert result["result"] is True
    return {moid: {name: points[0][1] for name, points in metrics.items()} for moid, metrics in result["data"].items()}


@pytest.mark.parametrize(
    ("capacity", "free", "used_percent"),
    [
        (10 * TIB, 2 * TIB, 80.0),
        (3 * TIB, 1 * TIB, 66.667),
        (500 * GIB, 500 * GIB, 0.0),
        (500 * GIB, 0, 100.0),
    ],
)
def test_free_capacity_is_source_bytes_and_matches_usage(capacity, free, used_percent):
    data = _collect(_datastore("datastore-1", capacity, free))

    assert data["datastore-1"] == {"disk_free_average": free, "disk_used_average": used_percent, "store_accessible": 1}


def test_each_datastore_keeps_its_own_capacity():
    data = _collect(_datastore("datastore-1", 10 * TIB, 2 * TIB), _datastore("datastore-2", 1 * TIB, 768 * GIB))

    assert (data["datastore-1"]["disk_free_average"], data["datastore-1"]["disk_used_average"]) == (2 * TIB, 80.0)
    assert (data["datastore-2"]["disk_free_average"], data["datastore-2"]["disk_used_average"]) == (768 * GIB, 25.0)


@pytest.mark.parametrize(
    ("broken", "accessible"),
    [
        (_datastore("datastore-1", 10 * TIB, 2 * TIB, accessible=False), 0),
        (_datastore("datastore-1", 0, 0), 1),
    ],
)
def test_datastore_without_valid_capacity_does_not_affect_others(broken, accessible):
    data = _collect(broken, _datastore("datastore-2", 1 * TIB, 768 * GIB))

    assert data["datastore-1"] == {"store_accessible": accessible}
    assert data["datastore-2"]["disk_free_average"] == 768 * GIB


def test_plugin_declares_free_capacity_in_bytes():
    objects = json.loads(METRICS.read_text(encoding="utf-8"))["objects"]
    datastore = next(item for item in objects if item["name"] == "DataStorage")
    units = {item["name"]: item["unit"] for item in datastore["metrics"]}

    assert units["disk_free_average_gauge"] == "bytes"
    assert units["disk_used_average_gauge"] == "percent"
