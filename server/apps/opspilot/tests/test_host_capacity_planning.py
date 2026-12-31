"""内置主机容量规划 Skill 的工作区、配置、计算及 Excel 交付契约。"""

import json
import runpy
import sys
from datetime import datetime
from itertools import pairwise
from pathlib import Path

import pytest
from openpyxl import load_workbook

SCRIPT = Path(__file__).resolve().parents[1] / "support-files/skill_packages/host-capacity-planning/scripts/run.py"


@pytest.fixture
def planner(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CAPACITY_CONFIG", raising=False)

    def execute(*args):
        monkeypatch.setattr(sys, "argv", [str(SCRIPT), *args])
        runpy.run_path(str(SCRIPT), run_name="__main__")
        return json.loads(capsys.readouterr().out)

    return execute


@pytest.fixture
def gateway(tmp_path):
    folder = tmp_path / "large_tool_results"
    folder.mkdir()

    def put(name, items, **extra):
        page = {"page": 1, "page_size": 100, "count": len(items), "items": items, **extra}
        response = {"success": True, "data": {"body": {"result": True, "data": page}}}
        (folder / name).write_text(json.dumps(response), encoding="utf-8")

    def relation(kind, *peers):
        return {"model_asst_id": kind, "inst_count": len(peers), "inst_list": peers}

    system = {"model_id": "system", "inst_uuid": "system-id", "inst_name": "业务平台"}
    put("system", [system])
    put("objects", [{"name": "Host", "id": 71}])
    apps = []
    for app in ("web", "api"):
        edge = {"src_inst_uuid": "system-id", "dst_inst_uuid": app}
        apps.append({"model_id": "application", "inst_uuid": app, "inst_name": app, **edge})
        hosts = [
            {
                "model_id": "host",
                "inst_uuid": name,
                "inst_name": "=" + name,
                "src_inst_uuid": app,
                "dst_inst_uuid": name,
                "monitor_id": "monitor-" + name,
                "cpu_core": 8,
                "memory": 16,
            }
            for name in (["shared", "second"] if app == "web" else ["shared"])
        ]
        put(app, [relation("system_contains_application", {**system, **edge}), relation("application_run_host", *hosts)])
    put("links", [relation("system_contains_application", *apps)])
    return put


def test_check_supplies_valid_cmdb_filters_and_honors_partial_policy(planner, monkeypatch):
    monkeypatch.setenv("CAPACITY_CONFIG", '{"days":14,"profile":"自定义","cpu":{"high":80}}')
    result = planner("check")
    assert result["days"] == 14
    assert result["profile"] == "自定义"
    for key, operator in [("exact", "str="), ("contains", "str*")]:
        assert json.loads(result["system_filters"][key]) == [{"field": "inst_name", "type": operator, "value": "SYSTEM"}]


@pytest.mark.parametrize("invalid", ['{"days":0}', '{"cpu":{"low":75}}', '{"days":7,"days":30}', '{"unknown":"SECRET"}', "{"])
def test_bad_policy_stops_before_query_and_does_not_echo_configuration(planner, monkeypatch, invalid):
    monkeypatch.setenv("CAPACITY_CONFIG", invalid)
    result = planner("check")
    assert result["status"] == "blocked" and result["terminal"]
    assert "SECRET" not in result["reply"]
    assert "requests" not in result


def test_exact_gateway_window_to_xlsx(planner, gateway):
    plan = planner("plan", "--start", "2026-01-01T08:00:00+08:00", "--end", "2026-01-01T08:10:00+08:00")
    assert plan["assets"] == plan["linked"] == 2
    assert [r["body"]["metric"] for r in plan["requests"]] == ["cpu_usage_total", "mem_used_percent", "disk_used_percent"]
    for request, values, page in zip(plan["requests"], [(20, 96, 20), (20, 35, 20), (10, 25, 12)], ("c", "m", "d")):
        assert request["method"] == "GET" and request["path"] == "monitor/metrics/history"
        body = request["body"]
        assert body["step"] == "5m" and body["monitor_obj_id"] == 71
        assert body["instance_ids"] == ["monitor-shared", "monitor-second"]
        start = int(datetime.fromisoformat(body["start"]).timestamp())
        points = [{"timestamp": start + i * 300, "value": v} for i, v in enumerate(values)]
        gateway(page, [{"instance_id": "monitor-shared", "series": [{"points": points}]}], skipped_instance_ids=["monitor-second"])

    result = planner("live", "--cpu", "c", "--mem", "m", "--disk", "d")
    assert result["attachment"]["filename"] == "主机容量规划与扩缩容分析报表.xlsx"
    assert result["categories"] == {"扩容": 0, "缩容": 0, "扩缩容": 1, "保持现状": 0, "持续观察": 1}
    assert result["points"] == [3, 3, 3] and result["incomplete"] == [1, 1, 1]
    assert result["net_cpu_cores"] == 4 and result["net_memory_gib"] == -8
    assert "可见主机 2 台" in result["reply"]
    book = load_workbook(result["attachment"]["sandbox_path"])
    assert book.sheetnames == ["分析概览", "资产明细", "决策依据"]
    detail = book["资产明细"]
    assert detail.auto_filter.ref == "A2:AL4"
    assert detail["B3"].data_type == "s"
    headers, shared, skipped = list(detail.values)[1:]
    first = dict(zip(headers, shared))
    assert (first["资产UUID"], first["所属应用"], first["建议配置"]) == ("shared", "web、api", "12C8G")
    assert first["CPU峰值"] == 0.96 and first["CPU首次峰值时间"] == "2026-01-01 08:05"
    assert first["预计差额"] is None
    second = dict(zip(headers, skipped))
    assert second["最终分类"] == "持续观察" and second["CPU峰值"] is None
    assert "未识别或无权限" in second["数据质量与计价说明"]


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        ("missing-app", "关联页与系统范围不一致"),
        ("outside-scope", "监控实例与请求清单不匹配"),
        ("reused-page", "同一页不得重复"),
        ("changed-policy", "策略变化"),
        ("incomplete-page", "页内条数不符"),
    ],
)
def test_partial_or_mixed_scope_cannot_publish(planner, gateway, monkeypatch, failure, reason):
    if failure == "missing-app":
        Path("large_tool_results/api").unlink()
        result = planner("plan")
    else:
        planner("plan")
        for page in ("c", "m", "d"):
            gateway(page, [], skipped_instance_ids=["monitor-shared", "monitor-second"])
        if failure == "outside-scope":
            gateway("c", [], skipped_instance_ids=["monitor-shared", "monitor-other"])
        if failure == "changed-policy":
            monkeypatch.setenv("CAPACITY_CONFIG", '{"mem":{"high":90}}')
        if failure == "incomplete-page":
            gateway("c", [], count=1)
        result = planner("live", "--cpu", "c", "--mem", "c" if failure == "reused-page" else "m", "--disk", "d")
    assert result["status"] == "blocked" and result["terminal"]
    assert reason in result["reply"]
    assert "attachment" not in result and not list(Path.cwd().glob("*.xlsx"))


@pytest.fixture
def analyze(monkeypatch):
    script = runpy.run_path(str(SCRIPT))
    host = {"inst_uuid": "h", "cpu_core": 8, "memory": 16, "cloud": "X", "region": "R", "currency": "CNY", "period": "monthly", "instance_type": "m8"}

    def calculate(cpu, mem, *, fields=None, config=None, cpu_issue=""):
        monkeypatch.setenv("CAPACITY_CONFIG", json.dumps(config or {}))
        samples = [(cpu, cpu, cpu_issue), (mem, mem, ""), (30, 30, "")]
        return script["analyze"]({**host, **(fields or {})}, samples, script["resources"]())

    return calculate


@pytest.mark.parametrize(
    ("cpu", "mem", "target", "category"),
    [
        (75, 75, "12C20G", "扩容"),
        (75, 50, "12C16G", "扩容"),
        (75, 35, "12C8G", "扩缩容"),
        (50, 75, "8C20G", "扩容"),
        (50, 50, "8C16G", "保持现状"),
        (50, 35, "8C8G", "缩容"),
        (35, 75, "4C20G", "扩缩容"),
        (35, 50, "4C16G", "缩容"),
        (35, 35, "4C8G", "缩容"),
        (0, 0, "8C16G", "保持现状"),
        (None, 75, "8C20G", "扩容"),
        (None, None, "8C16G", "持续观察"),
    ],
)
def test_resource_dimensions_are_independent(analyze, cpu, mem, target, category):
    assert analyze(cpu, mem)[4:6] == [target, category]


def test_exclusions_safety_and_floors(analyze):
    assert analyze(90, 10, config={"exclude": ["h"]})[4:6] == ["8C16G", "保持现状"]
    assert analyze(90, 10, fields={"database": True})[4:6] == ["8C16G", "保持现状"]
    assert analyze(90, 10, fields={"cpu_core": 2, "memory": 4})[4] == "6C4G"
    assert analyze(60, 30, config={"cpu": {"low": 60}})[4] == "8C8G"
    assert analyze(20, 30, cpu_issue="缺测")[4] == "8C8G"
    assert analyze(20, 30, fields={"cpu_core": None})[24:26] == [None, 8]


def test_catalog_rounds_both_dimensions_up_and_compares_like_prices(analyze):
    billing = {"cloud": "X", "region": "R", "currency": "CNY", "period": "monthly"}
    config = {
        "strict_clouds": ["X"],
        "catalog": [
            {**billing, "sku": "m8", "cores": 8, "gib": 16, "price": 100},
            {**billing, "sku": "m12", "cores": 12, "gib": 16, "price": 120},
        ],
    }
    row = analyze(80, 20, config=config)
    assert row[4:6] == ["12C16G", "扩容"]
    assert row[17:23] == ["12C8G", "m8", "m12", 100, 120, 20]
    assert analyze(80, 20, config=config, fields={"currency": "USD"})[20:23] == [None, None, None]
    with pytest.raises(ValueError, match="无满足目标"):
        analyze(80, 80, config=config)


def test_unit_pricing_requires_same_region_and_billing_period(analyze):
    rate = {"cloud": "X", "region": "R", "currency": "CNY", "period": "monthly", "cpu": 2, "mem": 1}
    config = {"rates": [rate]}
    assert analyze(20, 80, config=config)[20:23] == [32, 28, -4]
    for mismatch in ({"region": "other"}, {"period": "hourly"}):
        assert analyze(20, 80, config=config, fields=mismatch)[20:23] == [None, None, None]


def test_long_windows_split_without_sampling_gaps():
    tasks = runpy.run_path(str(SCRIPT))["tasks_for"]
    ids = [str(i) for i in range(100)]
    month = list(tasks(ids, 0, 30 * 86400, 300))
    assert [len(t["ids"]) for t in month] == [34, 34, 32]
    assert [mid for t in month for mid in t["ids"]] == ids
    year = list(tasks(["a"], 0, 366 * 86400, 300))
    assert year[0]["start"] == 0 and year[-1]["end"] == 366 * 86400
    assert all(a["end"] + 300 == b["start"] for a, b in pairwise(year))
