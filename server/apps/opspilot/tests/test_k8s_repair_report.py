"""从批量修复工具入口校验缓存补全、报告分组、修复建议文本和卡片派发。"""

import json
import sys
import types

# node.py 间接依赖重型可选驱动模块，测试环境用空 stub 顶替。
for _mod_name in ("oracledb", "pyodbc"):
    sys.modules.setdefault(_mod_name, types.ModuleType(_mod_name))

_falkordb = types.ModuleType("falkordb")
_falkordb.Graph = type("Graph", (), {})
sys.modules.setdefault("falkordb", _falkordb)

_falkordb_asyncio = types.ModuleType("falkordb.asyncio")
_falkordb_asyncio.FalkorDB = type("FalkorDB", (), {})
sys.modules.setdefault("falkordb.asyncio", _falkordb_asyncio)

from unittest.mock import patch  # noqa: E402

import pytest  # noqa: E402

from apps.opspilot.metis.llm.chain.node import ToolsNodes  # noqa: E402


def _cache_two_deployments():
    """两个 deployment，各一个 issue：payment 缺资源限制（high）、auth 以 root 运行（critical）。"""
    return {
        "cluster_name": "test-cluster",
        "deployments": [
            {"name": "payment", "namespace": "prod", "issues": ["未设置资源限制"], "config_analysis": {}},
            {"name": "auth", "namespace": "prod", "issues": ["容器以 root 用户运行"], "config_analysis": {}},
        ],
    }


async def _invoke(cache, **overrides):
    """构建工具并在边界调用，返回 (返回文案, {事件名: payload})。

    patch 掉 ``dispatch_custom_event`` / ``adispatch_custom_event`` 以捕获派发事件
    （同时避免在非 graph 运行上下文中调用时抛错）。
    """
    node = ToolsNodes()
    node._skill_package_capabilities = {"repair_diff_report"}
    tool = node._build_bulk_repair_tool(_analysis_cache=cache)
    captured = []

    def _capture(name, payload, *args, **kwargs):
        captured.append((name, payload))

    async def _acapture(name, payload, *args, **kwargs):
        captured.append((name, payload))

    params = dict(
        title="K8S 配置修复对比",
        context_name="",
        items=[],
        group_by="target",
        expected_target_count=0,
        target_names=[],
    )
    params.update(overrides)

    runnable_config = {"configurable": {"execution_id": "feature-test-repair-report"}}
    with (
        patch("apps.opspilot.metis.llm.chain.node.dispatch_custom_event", _capture),
        patch("langchain_core.callbacks.dispatch_custom_event", _capture),
        patch("langchain_core.callbacks.adispatch_custom_event", _acapture),
    ):
        result = await tool.coroutine(**params, config=runnable_config)
    return result, dict(captured)


@pytest.mark.asyncio
class TestAutoGenerateFromCache:
    """items 为空时从分析缓存自动生成修复项。"""

    async def test_auto_generates_one_item_per_issue(self):
        """假设缓存有 2 个 deployment 各 1 个 issue；当 items 留空调用；那么返回"共 2 项修复"。"""
        result, _ = await _invoke(_cache_two_deployments(), expected_target_count=2)
        assert "已生成修复对比报告" in result
        assert "共 2 项修复" in result

    async def test_returns_structured_repair_payload_for_post_processing(self):
        """工具结果必须携带完整 items，供 DeepAgent 后处理派发对比事件。"""
        node = ToolsNodes()
        node._skill_package_capabilities = {"repair_diff_report"}
        tool = node._build_bulk_repair_tool(_analysis_cache=_cache_two_deployments())
        runnable_config = {"configurable": {"execution_id": "exec-repair-e2e"}}

        with patch("apps.opspilot.metis.llm.chain.node.dispatch_custom_event"):
            result = await tool.ainvoke(
                {
                    "title": "K8S 配置修复对比",
                    "context_name": "test-cluster",
                    "items": [],
                    "group_by": "target",
                    "expected_target_count": 2,
                    "target_names": [],
                },
                config=runnable_config,
            )

        assert "已生成修复对比报告" in result
        parsed = json.loads(result)
        assert parsed["cluster_name"] == "test-cluster"
        assert len(parsed["items"]) == 2

    async def test_repair_diff_report_reaches_real_runnable_event_stream(self):
        """不使用 dispatch mock，验证工具内部派发的对比事件进入 Runnable 事件流。

        关键路径不依赖 post_process：与 repair_commands / docx 同一工具回调上下文。
        """
        node = ToolsNodes()
        node._skill_package_capabilities = {"repair_diff_report"}
        tool = node._build_bulk_repair_tool(_analysis_cache=_cache_two_deployments())
        from langchain_core.runnables import RunnableLambda

        async def _repair_pipeline(args, config):
            return await tool.ainvoke(args, config=config)

        event_names = []
        pipeline = RunnableLambda(_repair_pipeline)
        async for event in pipeline.astream_events(
            {
                "title": "K8S 配置修复对比",
                "context_name": "test-cluster",
                "items": [],
                "group_by": "target",
                "expected_target_count": 2,
                "target_names": [],
            },
            config={"configurable": {"execution_id": "exec-real-event-stream"}},
            version="v2",
        ):
            if event.get("event") == "on_custom_event":
                event_names.append(event.get("name"))

        assert "repair_diff_report" in event_names

    async def test_tool_marks_diff_emitted_to_skip_post_process_duplicate(self):
        """工具内已派发对比卡片时，返回值需标记，避免后处理再发一张。"""
        result, events = await _invoke(_cache_two_deployments(), expected_target_count=2)
        parsed = json.loads(result)
        assert parsed.get("_report_emitted_capability") == "repair_diff_report"
        assert "repair_diff_report" in events
        assert len(events["repair_diff_report"]["items"]) == 2

    async def test_repair_diff_skipped_when_capability_not_enabled(self):
        """未声明 repair_diff_report 时，工具内不得派发对比卡（与 commands 门禁分离）。"""
        node = ToolsNodes()
        node._skill_package_capabilities = set()  # 故意不声明
        tool = node._build_bulk_repair_tool(_analysis_cache=_cache_two_deployments())
        captured = []

        async def _acapture(name, payload, *args, **kwargs):
            captured.append(name)

        with patch("langchain_core.callbacks.adispatch_custom_event", _acapture):
            result = await tool.ainvoke(
                {
                    "title": "K8S 配置修复对比",
                    "context_name": "test-cluster",
                    "items": [],
                    "group_by": "target",
                    "expected_target_count": 2,
                    "target_names": [],
                },
                config={"configurable": {"execution_id": "exec-no-cap-diff"}},
            )

        assert "repair_commands" in captured
        assert "repair_diff_report" not in captured
        assert json.loads(result).get("_report_emitted_capability") is None

    async def test_repair_diff_dispatched_when_capability_enabled(self):
        """声明 repair_diff_report 时，与 repair_commands 同路 await 派发对比卡。"""
        result, events = await _invoke(_cache_two_deployments(), expected_target_count=2)
        assert "repair_diff_report" in events
        assert json.loads(result).get("_report_emitted_capability") == "repair_diff_report"

    async def test_severity_mapping_root_critical_resource_high(self):
        """root issue ⇒ severity=critical，资源限制 issue ⇒ severity=high（按目标聚合后体现在 diff 项上）。"""
        _, events = await _invoke(_cache_two_deployments(), expected_target_count=2)
        report = events["repair_diff_report"]
        by_name = {item["workload_name"]: item for item in report["items"]}
        assert by_name["auth"]["severity"] == "critical"
        assert by_name["payment"]["severity"] == "high"

    async def test_groups_repair_items_by_namespace(self):
        cache = _cache_two_deployments()
        cache["deployments"].append({"name": "worker", "namespace": "staging", "issues": ["未设置资源限制"], "config_analysis": {}})

        result, _ = await _invoke(cache, group_by="namespace", expected_target_count=3)

        parsed = json.loads(result)
        assert {item["namespace"] for item in parsed["items"]} == {"prod", "staging"}
        assert {item["workload_type"] for item in parsed["items"]} == {"Scope"}

    async def test_groups_repair_items_by_severity(self):
        result, _ = await _invoke(_cache_two_deployments(), group_by="severity", expected_target_count=2)

        parsed = json.loads(result)
        assert {item["severity"] for item in parsed["items"]} == {"critical", "high"}
        assert {item["workload_type"] for item in parsed["items"]} == {"Severity"}

    async def test_fix_commands_dispatched_per_issue(self):
        """为每个 issue 生成 kubectl patch 修复命令，并通过 repair_commands 事件派发。"""
        _, events = await _invoke(_cache_two_deployments(), expected_target_count=2)
        assert "repair_commands" in events
        commands_md = events["repair_commands"]["commands_markdown"]
        assert "kubectl patch deployment payment" in commands_md or "kubectl patch deployment" in commands_md
        assert "payment" in commands_md
        assert "auth" in commands_md


@pytest.mark.asyncio
class TestTargetNamesFilter:
    """target_names 作为范围过滤器，只保留指定目标。"""

    async def test_filter_keeps_only_named_targets(self):
        """假设 target_names=['payment']；当调用工具；那么只剩 payment（共 1 项修复），不含 auth。"""
        result, events = await _invoke(_cache_two_deployments(), target_names=["payment"], expected_target_count=1)
        assert "共 1 项修复" in result
        report = events["repair_diff_report"]
        names = {item["workload_name"] for item in report["items"]}
        assert names == {"payment"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "header", "fallback"),
    [
        ("target", "# 单点", "# (建议配置)"),
        ("category", "# ns/service (Job)", "# (建议配置)"),
        ("all", "# ns/service - 单点", "# (建议配置)"),
        ("scope", "# service (Job", "replicas: 3  # 多副本高可用"),
        ("severity", "# ns/service", "replicas: 3  # 多副本高可用"),
    ],
)
async def test_only_before_is_provided(mode, header, fallback):
    item = {"target_name": "service", "namespace": "ns", "target_type": "Job", "summary": "单点", "before": " original "}
    result, _ = await _invoke({}, items=[item], group_by=mode)
    diff = json.loads(result)["items"][0]
    assert diff["before_yaml"] == f"{header}\noriginal"
    assert diff["after_yaml"] == f"{header}\n{fallback}"


@pytest.mark.asyncio
async def test_target_group_retains_input_order_for_same_name_and_namespace():
    items = [{"target_name": "service", "namespace": "ns", "target_type": kind} for kind in ("Job", "Deployment", "Job")]
    result, _ = await _invoke({}, items=items, group_by="target")
    assert [row["workload_type"] for row in json.loads(result)["items"]] == ["Job", "Deployment", "Job"]


@pytest.mark.asyncio
@pytest.mark.parametrize("issue", ["未设置资源限制", "资源请求", "存活探针", "就绪探针", "安全"])
async def test_single_and_grouped_deployments_display_the_same_patch(issue):
    deployments = [
        {"name": name, "namespace": "apps", "config_analysis": {"containers": [{"issues": [issue]}]}}
        for name in ("api", "worker")
    ]
    _, single = await _invoke({"deployments": deployments}, target_names=[" API "])
    _, grouped = await _invoke({"deployments": deployments})
    single_md = single["repair_commands"]["commands_markdown"]
    grouped_md = grouped["repair_commands"]["commands_markdown"]

    assert "kubectl patch deployment api -n apps" in single_md
    assert "worker" not in single_md
    assert "for dep in api worker; do" in grouped_md
    single_json = single_md.split(" -p '", 1)[1].split("'\n", 1)[0]
    grouped_json = grouped_md.split("PATCH='", 1)[1].split("'\n", 1)[0]
    assert json.loads(single_json) == json.loads(grouped_json.replace("$dep", "api"))
