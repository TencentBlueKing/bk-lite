"""数据库工具对旧配置、实例选择与批量执行的约定。测试不建立数据库连接。"""

from importlib import import_module

import pytest


@pytest.mark.parametrize("driver", ["mysql", "mssql", "postgres", "oracle"])
def test_instance_selection_and_batch_order(driver):
    module = import_module(f"apps.opspilot.metis.llm.tools.{driver}.connection")
    configured = getattr(module, f"get_{driver}_instances_from_configurable")
    resolve = getattr(module, f"resolve_{driver}_instance")
    build = getattr(module, f"build_{driver}_normalized_from_runnable")
    data = {
        f"{driver}_instances": [None, {"host": "a", "name": "shared"}, {"host": "b", "id": "target", "name": "shared"}],
        f"{driver}_default_instance_id": "target",
    }
    rows, default_id = configured(data)
    assert rows[0]["id"] == f"{driver}-2"
    assert resolve(rows, default_id) is rows[1]
    assert resolve(rows, "unknown") is rows[0]
    assert resolve(rows, default_id, instance_name="shared") is rows[0]
    assert resolve(rows, default_id, instance_name="shared", instance_id="target") is rows[1]
    with pytest.raises(ValueError, match="instance not found"):
        resolve(rows, default_id, instance_name="shared", instance_id="missing")

    batch = build({"configurable": data})
    assert batch["mode"] == "multi"
    assert [(item["index"], item["raw"]["host"]) for item in batch["items"]] == [(0, "a"), (1, "b")]
    single = build({"configurable": data}, instance_id="target")
    assert single["mode"] == "single"
    assert not single["legacy_single"]
    assert [item["index"] for item in single["items"]] == [0]
    assert single["items"][0]["raw"] == rows[1]


@pytest.mark.parametrize("driver", ["mysql", "mssql", "oracle"])
def test_flat_config_only_rejects_explicit_selection_for_direct_connection(driver, monkeypatch):
    module = import_module(f"apps.opspilot.metis.llm.tools.{driver}.connection")
    monkeypatch.setattr(module, f"_create_{driver}_connection", lambda params: params)
    connect = getattr(module, f"get_{driver}_connection")
    build = getattr(module, f"build_{driver}_normalized_from_runnable")
    legacy = {"configurable": {"host": "local", f"{driver}_instances": "invalid"}}
    assert build(legacy, instance_id="missing")["legacy_single"]
    assert connect(legacy)["host"] == "local"
    with pytest.raises(ValueError, match="legacy single-instance"):
        connect(legacy, instance_id="missing")
