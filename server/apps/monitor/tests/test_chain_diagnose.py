"""链路排查：PromQL 带 agent_id、数据步三种结论、5 分钟缓存、扫描和通知、越权 403。"""

import json

import pytest
from django.core.cache.backends.locmem import LocMemCache

from apps.core.exceptions.base_app_exception import ForbiddenException
from apps.core.utils.current_team_scope import CurrentTeamDataScope
from apps.monitor.models.monitor_object import MonitorInstance, MonitorInstanceOrganization, MonitorObject, MonitorObjectType
from apps.monitor.models.monitor_policy import MonitorAlert, MonitorPolicy, PolicyGroup, PolicyGroupRule, PolicyOrganization
from apps.monitor.models.plugin import MonitorPlugin
from apps.monitor.services.chain_diagnose import agent_instance_count_query, chain_payload, covering_policies
from apps.monitor.views import monitor_instance as monitor_instance_view
from apps.monitor.views.monitor_policy import MonitorPolicyViewSet

pytestmark = pytest.mark.django_db


def test_agent_count_query_puts_agent_id_in_the_selector_and_counts_instance_id():
    query = agent_instance_count_query(
        "any({instance_type='mssql', collect_type='database'}) by (instance_id)",
        "10.0.0.8-3",
    )
    assert query.startswith("count by (instance_id) (")
    assert 'agent_id="10.0.0.8-3"' in query
    assert query.endswith("[10m])")
    assert "by (instance_id)" not in query[len("count by (instance_id)") :]

    bare = agent_instance_count_query("up", "10.0.0.9-1")
    assert bare == 'count by (instance_id) (up{agent_id="10.0.0.9-1"}[10m])'


def _object(name="DiagHost"):
    return MonitorObject.objects.create(name=name, instance_id_keys=["instance_id"], default_metric="up")


def _instance(monitor_object, name):
    return MonitorInstance.objects.create(id=f"('{name}',)", name=name, monitor_object=monitor_object)


def _policy(monitor_object, name, source, **extra):
    policy = MonitorPolicy.objects.create(
        monitor_object=monitor_object,
        name=name,
        algorithm="max",
        query_condition={"type": "pmq", "query": "up"},
        source=source,
        enable=extra.pop("enable", True),
        **extra,
    )
    PolicyOrganization.objects.create(policy=policy, organization=1)
    return policy


def test_open_leaves_later_hops_pending_and_stop_blocks_diagnose(monkeypatch):
    monitor_object = _object()
    instance = _instance(monitor_object, "blocked")
    from apps.monitor.models.collect_config import CollectConfig

    CollectConfig.objects.create(
        id="collect-blocked",
        monitor_instance=instance,
        collector="Telegraf",
        collect_type="cpu",
        config_type="toml",
        file_type="toml",
        executor_node_removed=True,
    )

    def explode(*args, **kwargs):
        raise AssertionError("stopped chain must not query metrics")

    monkeypatch.setattr("apps.monitor.services.chain_diagnose._metric_facts", explode)
    opened = chain_payload(instance, diagnose=False)
    diagnosed = chain_payload(instance, diagnose=True)

    assert [hop["state"] for hop in opened["hops"]] == ["stop", "unchecked", "pending", "pending", "pending"]
    assert opened["diagnosed_at"] is None
    assert [hop["state"] for hop in diagnosed["hops"]] == ["stop", "unchecked", "unchecked", "unchecked", "unchecked"]
    assert diagnosed["diagnosed_at"]


def test_entry_from_alert_or_policy_shows_the_source_hop_before_diagnose(monkeypatch):
    monitor_object = _object()
    monitor_object.display_name = "主机"
    monitor_object.save(update_fields=["display_name"])
    instance = _instance(monitor_object, "from-source")

    def explode(*args, **kwargs):
        raise AssertionError("opening the tab must not query metrics")

    monkeypatch.setattr("apps.monitor.services.chain_diagnose._metric_facts", explode)

    notice_open = chain_payload(instance, diagnose=False, focus="notice")
    scan_open = chain_payload(instance, diagnose=False, focus="scan")
    plain_open = chain_payload(instance, diagnose=False, focus="data")

    assert [hop["state"] for hop in notice_open["hops"]][2:] == ["pending", "pending", "na"]
    assert notice_open["hops"][4]["summary"] == "近 24 小时无告警"
    assert [hop["state"] for hop in scan_open["hops"]][2:] == ["pending", "stop", "pending"]
    assert scan_open["hops"][3]["summary"] == "没有策略覆盖"
    assert scan_open["hops"][3]["advice_kind"] == "action"
    assert scan_open["hops"][3]["advice_items"] == ["把实例加入已有策略组，或新建一条覆盖它的策略"]
    assert scan_open["hops"][3]["next_step"] == "把实例加入已有策略组，或新建一条覆盖它的策略"
    coverage_links = scan_open["hops"][3]["advice_links"]
    assert [link["kind"] for link in coverage_links] == ["policy_group", "policy_create"]
    assert [link["item_index"] for link in coverage_links] == [0, 0]
    assert {link["monitor_object_name"] for link in coverage_links} == {"主机"}
    assert all(link["purpose"] == "" and "url" not in link for link in coverage_links)
    assert notice_open["hops"][4]["advice_links"] == []
    assert plain_open["hops"][2]["advice_links"] == []
    assert [hop["state"] for hop in plain_open["hops"]][2:] == ["pending", "pending", "pending"]
    assert plain_open["hops"][0]["summary"] == "没有采集配置"
    assert plain_open["hops"][1]["summary"] == "没有采集配置"


def test_identity_mismatch_beats_an_empty_plugin_and_uses_agent_id(monkeypatch):
    monitor_object = _object()
    instance = _instance(monitor_object, "10.0.0.8")
    plugin = MonitorPlugin.objects.create(
        name="diag-cpu",
        display_name="CPU",
        status_query="any({instance_type='os'}) by (instance_id)",
    )
    plugin.monitor_object.add(monitor_object)
    from apps.monitor.models.collect_config import CollectConfig

    def allow(target):
        from apps.monitor.services.chain_diagnose import _hop

        return _hop("access", "pass", "配置已在节点上"), _hop("collector", "pass", "节点在线，Telegraf 正常"), False

    monkeypatch.setattr("apps.monitor.services.chain_diagnose._access_hops", allow)
    CollectConfig.objects.create(
        id="collect-identity",
        monitor_instance=instance,
        monitor_plugin=plugin,
        collector="Telegraf",
        collect_type="cpu",
        config_type="toml",
        file_type="toml",
        is_child=False,
    )
    monkeypatch.setattr(
        "apps.monitor.services.chain_diagnose._metric_facts",
        lambda instances: {
            "available": True,
            "by_instance": {
                instance.id: {
                    "report_status": "lost",
                    "collect_status": "lost",
                    "lost_plugins": ["CPU"],
                    "last_sample_at": None,
                }
            },
        },
    )
    monkeypatch.setattr(
        "apps.monitor.services.chain_diagnose._bound_nodes",
        lambda instance: [type("Node", (), {"id": "n1", "name": "node-a", "ip": "10.1.1.8", "cloud_region_id": 7})()],
    )
    seen = []

    def fake_query(promql, timeout=None):
        assert timeout is not None and 0 < timeout <= 10
        seen.append(promql)
        if len(seen) == 1:
            return {"data": {"result": [{"metric": {"instance_id": "('10.9.9.9',)"}}]}}
        return {"data": {"result": []}}

    monkeypatch.setattr("apps.monitor.services.chain_diagnose.query_promql", fake_query)
    empty = MonitorPlugin.objects.create(name="diag-mem", display_name="内存", status_query="mem_used")
    empty.monitor_object.add(monitor_object)
    CollectConfig.objects.create(
        id="collect-identity-mem",
        monitor_instance=instance,
        monitor_plugin=empty,
        collector="Telegraf",
        collect_type="mem",
        config_type="toml",
        file_type="toml",
        is_child=False,
    )

    payload = chain_payload(instance, diagnose=True)
    hops = {item["key"]: item for item in payload["hops"]}
    hop = hops["data"]

    assert hop["state"] == "stop"
    assert hop["summary"] == "身份不一致：节点上报的标识和本实例「10.0.0.8」对不上"
    assert "('10.0.0.8',)" not in hop["summary"]
    assert "('10.9.9.9',)" not in hop["summary"]
    assert hops["scan"]["state"] == "unchecked"
    assert hops["notice"]["state"] == "unchecked"
    assert hop["advice_kind"] == "action"
    assert hop["advice_items"] == ["把采集配置里的实例标识改成和上报一致"]
    assert [(link["kind"], link["item_index"]) for link in hop["advice_links"]] == [("asset_config", 0)]
    assert hop["advice_links"][0]["instance_id"] == instance.id
    assert seen
    assert all('agent_id="10.1.1.8-7"' in query and query.startswith("count by (instance_id) (") for query in seen)


def test_identity_mismatch_uses_instance_names_not_storage_ids():
    from apps.monitor.services.chain_diagnose import _identity_mismatch_summary

    monitor_object = _object(name="NameHost")
    own = _instance(monitor_object, "本机")
    reported = MonitorInstance.objects.create(
        id="('MjI3NzI3N2E0Y2Zh',)",
        name="fusion-collector",
        monitor_object=monitor_object,
    )
    summary = _identity_mismatch_summary(own, ["MjI3NzI3N2E0Y2Zh", reported.id])
    assert summary == "身份不一致：节点上报的是 fusion-collector，本实例是 本机"
    assert "MjI3NzI3N2E0Y2Zh" not in summary
    assert reported.id not in summary

    blank = MonitorInstance.objects.create(id="('blank',)", name="('blank',)", monitor_object=monitor_object)
    hidden = _identity_mismatch_summary(blank, ["not-a-known-instance"])
    assert hidden == "身份不一致：节点上报的标识和本实例对不上"
    assert "not-a-known-instance" not in hidden
    assert "('blank',)" not in hidden

    host = MonitorInstance.objects.create(id="('10.0.0.8',)", name="主机A", monitor_object=monitor_object)
    MonitorInstance.objects.create(id="('10.0.0.8', 'eth0')", name="网卡A", monitor_object=monitor_object)
    mixed = _identity_mismatch_summary(own, ["10.0.0.8", host.id, "('10.0.0.8', 'eth0')"])
    assert mixed == "身份不一致：节点上报的是 主机A、网卡A，本实例是 本机"


def test_identity_found_on_the_node_is_not_reported_as_missing_data(monkeypatch):
    monitor_object = _object()
    instance = _instance(monitor_object, "10.0.0.9")
    plugin = MonitorPlugin.objects.create(name="diag-found", display_name="CPU", status_query="cpu_usage")
    plugin.monitor_object.add(monitor_object)
    from apps.monitor.models.collect_config import CollectConfig
    from apps.monitor.services.chain_diagnose import _hop

    CollectConfig.objects.create(
        id="collect-found",
        monitor_instance=instance,
        monitor_plugin=plugin,
        collector="Telegraf",
        collect_type="cpu",
        config_type="toml",
        file_type="toml",
    )
    monkeypatch.setattr(
        "apps.monitor.services.chain_diagnose._access_hops",
        lambda target: (_hop("access", "pass", "ok"), _hop("collector", "pass", "ok"), False),
    )
    monkeypatch.setattr(
        "apps.monitor.services.chain_diagnose._metric_facts",
        lambda instances: {
            "available": True,
            "by_instance": {instance.id: {"report_status": "lost", "collect_status": "lost", "lost_plugins": ["CPU"]}},
        },
    )
    monkeypatch.setattr(
        "apps.monitor.services.chain_diagnose._bound_nodes",
        lambda target: [type("Node", (), {"id": "n1", "name": "node-a", "ip": "10.1.1.9", "cloud_region_id": 7})()],
    )
    monkeypatch.setattr(
        "apps.monitor.services.chain_diagnose.query_promql",
        lambda promql, timeout=None: {"data": {"result": [{"metric": {"instance_id": "10.0.0.9"}}]}},
    )

    found_hops = {item["key"]: item for item in chain_payload(instance, diagnose=True)["hops"]}
    hop = found_hops["data"]

    assert hop["state"] == "warn"
    assert hop["summary"] == "节点近 10 分钟有本实例数据，上报状态可能刚恢复"
    assert found_hops["scan"]["state"] == "stop"
    assert found_hops["scan"]["summary"] == "没有策略覆盖"
    assert hop["advice_kind"] == "wait"
    assert hop["next_step"] == "稍后再排查"
    assert hop["advice_links"] == []

    cache_key_instance = _instance(monitor_object, "10.0.0.10")
    CollectConfig.objects.create(
        id="collect-empty",
        monitor_instance=cache_key_instance,
        monitor_plugin=plugin,
        collector="Telegraf",
        collect_type="cpu",
        config_type="toml",
        file_type="toml",
    )
    monkeypatch.setattr(
        "apps.monitor.services.chain_diagnose._metric_facts",
        lambda instances: {
            "available": True,
            "by_instance": {cache_key_instance.id: {"report_status": "lost", "collect_status": "lost", "lost_plugins": ["CPU"]}},
        },
    )
    monkeypatch.setattr(
        "apps.monitor.services.chain_diagnose.query_promql",
        lambda promql, timeout=None: {"data": {"result": []}},
    )

    empty_hop = next(item for item in chain_payload(cache_key_instance, diagnose=True)["hops"] if item["key"] == "data")

    assert empty_hop["state"] == "stop"
    assert empty_hop["summary"] == "节点 node-a 近 10 分钟没有CPU的数据"
    assert empty_hop["advice_kind"] == "check"
    assert empty_hop["advice_items"] == ["看采集器日志里的报错", "查采集目标是否通", "核对账号和凭据"]
    assert empty_hop["next_step"] == ""
    assert [(link["kind"], link["purpose"], link["item_index"], link["node_id"]) for link in empty_hop["advice_links"]] == [
        ("node", "log", 0, "n1"),
        ("asset_config", "", 2, None),
    ]


def test_data_hop_is_cached_for_five_minutes(monkeypatch):
    monitor_object = _object()
    instance = _instance(monitor_object, "cached")
    local = LocMemCache("chain-diagnose", {})
    monkeypatch.setattr("apps.monitor.services.chain_diagnose.cache", local)
    calls = {"metrics": 0}

    def metrics(instances):
        calls["metrics"] += 1
        return {
            "available": True,
            "by_instance": {
                instance.id: {
                    "report_status": "normal",
                    "collect_status": "normal",
                    "lost_plugins": [],
                    "last_sample_at": "2026-12-02T07:15:00+00:00",
                }
            },
        }

    monkeypatch.setattr("apps.monitor.services.chain_diagnose._metric_facts", metrics)
    first = chain_payload(instance, diagnose=True)
    second = chain_payload(instance, diagnose=True)
    data_hop = next(item for item in second["hops"] if item["key"] == "data")

    assert calls["metrics"] == 1
    assert first["data_cached_at"] == second["data_cached_at"]
    assert data_hop["state"] == "pass"
    assert data_hop["summary"].startswith("最近样本 ")


def test_lost_instance_without_a_node_stops_at_no_data(monkeypatch):
    monitor_object = _object()
    instance = _instance(monitor_object, "manual")
    monkeypatch.setattr(
        "apps.monitor.services.chain_diagnose._metric_facts",
        lambda instances: {
            "available": True,
            "by_instance": {
                instance.id: {
                    "report_status": "lost",
                    "collect_status": "lost",
                    "lost_plugins": [],
                    "last_sample_at": None,
                }
            },
        },
    )
    payload = chain_payload(instance, diagnose=True)
    hops = {item["key"]: item for item in payload["hops"]}
    hop = hops["data"]
    assert hop["summary"] == "近 10 分钟无本实例数据"
    assert hop["advice_kind"] == "check"
    assert hop["advice_items"] == ["确认推送方还在上报", "核对推送里的实例标识和本实例一致"]
    assert hop["next_step"] == ""
    assert hop["advice_links"] == []
    assert hops["scan"]["state"] == "unchecked"
    assert hops["notice"]["state"] == "unchecked"


def _metrics_present(monkeypatch, instance):
    monkeypatch.setattr(
        "apps.monitor.services.chain_diagnose._metric_facts",
        lambda instances: {
            "available": True,
            "by_instance": {
                instance.id: {
                    "report_status": "normal",
                    "collect_status": "normal",
                    "lost_plugins": [],
                    "last_sample_at": "2026-12-08T07:34:00+00:00",
                }
            },
        },
    )


def test_scan_and_notice_hops_follow_the_latest_records(monkeypatch):
    monitor_object = _object()
    instance = _instance(monitor_object, "covered")
    _metrics_present(monkeypatch, instance)
    MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=8)
    failed = _policy(
        monitor_object,
        "磁盘",
        {"type": "instance", "values": [instance.id]},
        last_scan_result="failed",
        last_scan_detail={"stage": "query", "reason_code": "query_timeout"},
    )
    _policy(monitor_object, "关掉的", {"type": "instance", "values": [instance.id]}, enable=False, last_scan_result="failed")
    org_policy = _policy(monitor_object, "组织策略", {"type": "organization", "values": [8]}, last_scan_result="ok")
    group = PolicyGroup.objects.create(organization=1, monitor_object=monitor_object, name="默认组")
    plugin = MonitorPlugin.objects.create(name="diag-group-plugin")
    rule_policy = _policy(
        monitor_object,
        "组规则",
        {"type": "instance", "values": [instance.id]},
        last_scan_result="locked",
        last_scan_detail={"locked_rounds": 2},
    )
    PolicyGroupRule.objects.create(group=group, plugin=plugin, policy=rule_policy, name="组规则")
    from apps.system_mgmt.models.channel import Channel

    wecom = Channel.objects.create(name="企业微信", channel_type="enterprise_wechat", description="企业微信")
    MonitorAlert.objects.create(
        policy_id=failed.id,
        monitor_instance_id=instance.id,
        monitor_instance_name=instance.name,
        status="new",
        level="warning",
        content="磁盘空间不足",
        notice_state="all_failed",
        notice_logs=[{"channel_id": wecom.id, "channel_name": "企业微信", "success": False, "error": "invalid"}],
    )

    hops = {hop["key"]: hop for hop in chain_payload(instance, diagnose=True)["hops"]}

    assert {policy.id for policy in covering_policies(instance)} == {failed.id, org_policy.id, rule_policy.id}
    assert hops["scan"]["state"] == "warn"
    assert hops["scan"]["advice_kind"] == "action"
    assert hops["scan"]["advice_items"] == ["看该策略最近一次扫描的失败原因"]
    assert "磁盘：失败" in hops["scan"]["summary"]
    assert "组规则：被锁跳过，已连续跳过 2 轮" in hops["scan"]["summary"]
    assert hops["notice"]["state"] == "warn"
    assert hops["notice"]["evidence"]["alerts"][0]["notice_result"]["failed_channels"] == ["企业微信"]
    assert hops["notice"]["evidence"]["alerts"][0]["title"] == "磁盘空间不足"
    assert str(instance.id) not in hops["notice"]["evidence"]["alerts"][0]["title"]

    MonitorAlert.objects.filter(monitor_instance_id=instance.id).delete()
    quiet = {hop["key"]: hop for hop in chain_payload(instance, diagnose=True)["hops"]}
    assert quiet["notice"]["state"] == "na"
    assert quiet["notice"]["summary"] == "近 24 小时无告警"


@pytest.mark.parametrize(
    "states, expected",
    [
        (["disabled", "all_success"], ("pass", "通知全部成功")),
        (["disabled", "disabled"], ("na", "未开通知")),
        (["pending", "disabled"], ("warn", "有通知待发送或等待重试")),
    ],
)
def test_notice_hop_ignores_disabled_alerts_and_never_reuses_pending(monkeypatch, states, expected):
    from apps.monitor.services.chain_diagnose import _notice_hop

    monitor_object = _object()
    instance = _instance(monitor_object, "notice-mix")
    for _ in states:
        MonitorAlert.objects.create(policy_id=0, monitor_instance_id=instance.id, level="warning", status="new")
    rolled = iter(states)
    monkeypatch.setattr(
        "apps.monitor.services.chain_diagnose.notice_result_for_alert",
        lambda alert, include_channels: {"state": next(rolled)},
    )

    hop = _notice_hop(instance)

    assert (hop["state"], hop["summary"]) == expected


def test_chain_diagnose_rejects_another_teams_instance(monkeypatch):
    monitor_object = _object()
    instance = _instance(monitor_object, "secret")
    MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=1)
    monkeypatch.setattr(
        monitor_instance_view,
        "resolve_current_team_data_scope",
        lambda request: CurrentTeamDataScope(2, frozenset({2}), False, "tester", "default", False),
    )
    monkeypatch.setattr(
        monitor_instance_view,
        "get_permission_rules",
        lambda *args, **kwargs: {"team": [2], "instance": []},
    )
    request = type("Request", (), {})()
    request.GET = {"instance_id": instance.id}
    request.data = {"instance_id": instance.id}
    request.user = type("User", (), {"is_superuser": False, "id": 2, "group_list": []})()
    view = monitor_instance_view.MonitorInstanceViewSet()

    with pytest.raises(ForbiddenException):
        view.chain(request, str(monitor_object.id))
    with pytest.raises(ForbiddenException):
        view.chain_diagnose(request, str(monitor_object.id))


def test_scan_instances_lists_blockers_for_a_group_rule(monkeypatch):
    monitor_object = _object()
    visible = _instance(monitor_object, "visible")
    hidden = _instance(monitor_object, "hidden")
    MonitorInstanceOrganization.objects.create(monitor_instance=visible, organization=1)
    MonitorInstanceOrganization.objects.create(monitor_instance=hidden, organization=2)
    policy = _policy(monitor_object, "组规则列表", {"type": "instance", "values": ["visible", hidden.id]}, last_scan_result="zero_hit")
    group = PolicyGroup.objects.create(organization=1, monitor_object=monitor_object, name="组")
    plugin = MonitorPlugin.objects.create(name="diag-rule-plugin")
    PolicyGroupRule.objects.create(group=group, plugin=plugin, policy=policy, name="规则")
    monkeypatch.setattr(
        "apps.monitor.views.monitor_policy.resolve_current_team_data_scope",
        lambda request: CurrentTeamDataScope(1, frozenset({1}), False, "tester", "default", False),
    )
    monkeypatch.setattr(
        "apps.monitor.views.monitor_policy.get_permission_rules",
        lambda *args, **kwargs: {"team": [1], "instance": []},
    )
    request = type("Request", (), {})()
    request.user = type("User", (), {"is_superuser": False, "id": 1, "group_list": []})()
    request.GET = {}
    request.query_params = {}
    request.COOKIES = {"current_team": "1", "include_children": "0"}
    view = MonitorPolicyViewSet()
    view.request = request
    view.action = "scan_instances"
    view.kwargs = {"pk": policy.id}

    response = view.scan_instances(request, pk=policy.id)
    payload = json.loads(response.content)["data"]

    assert payload["total"] == 1
    assert payload["results"][0]["instance_id"] == visible.id
    assert payload["results"][0]["instance_name"] == "visible"
    assert payload["results"][0]["blocker"]["code"] != "ok"


def test_partial_plugin_loss_asks_for_two_checks(monkeypatch):
    monitor_object = _object()
    instance = _instance(monitor_object, "partial")
    monkeypatch.setattr(
        "apps.monitor.services.chain_diagnose._metric_facts",
        lambda instances: {
            "available": True,
            "by_instance": {
                instance.id: {
                    "report_status": "normal",
                    "collect_status": "lost",
                    "lost_plugins": ["CPU", "内存"],
                    "last_sample_at": "2026-12-02T07:15:00+00:00",
                }
            },
        },
    )

    hops = {item["key"]: item for item in chain_payload(instance, diagnose=True)["hops"]}
    hop = hops["data"]

    assert hop["state"] == "warn"
    assert hop["advice_kind"] == "check"
    assert hop["advice_items"] == ["在 Telegraf 日志里搜这些插件的报错", "核对它们的目标和凭据"]
    assert hop["next_step"] == ""
    assert hops["scan"]["summary"] == "没有策略覆盖"


@pytest.mark.parametrize(
    "result, kind, items",
    [
        ("failed", "action", ["看该策略最近一次扫描的失败原因"]),
        ("locked", "wait", ["等占用的那轮结束"]),
        ("zero_hit", "action", ["核对策略实例范围是否包含本实例"]),
    ],
)
def test_scan_warn_advice_follows_the_heaviest_result(monkeypatch, result, kind, items):
    monitor_object = _object()
    instance = _instance(monitor_object, f"scan-{result}")
    _metrics_present(monkeypatch, instance)
    _policy(monitor_object, "磁盘", {"type": "instance", "values": [instance.id]}, last_scan_result=result)

    hop = next(item for item in chain_payload(instance, diagnose=True)["hops"] if item["key"] == "scan")

    assert hop["state"] == "warn"
    assert hop["advice_kind"] == kind
    assert hop["advice_items"] == items
    assert hop["next_step"] == items[0]
    if result == "locked":
        assert hop["advice_links"] == []
    else:
        assert [(link["kind"], link["policy_name"], link["item_index"]) for link in hop["advice_links"]] == [("policy", "磁盘", 0)]


def test_k8s_without_node_config_describes_cluster_collection(monkeypatch):
    object_type = MonitorObjectType.objects.create(id="K8S", name="K8S")
    cluster = MonitorObject.objects.create(
        name="Cluster",
        type=object_type,
        instance_id_keys=["instance_id"],
        default_metric="up",
    )
    pod = MonitorObject.objects.create(
        name="Pod",
        type=object_type,
        level="derivative",
        parent=cluster,
        instance_id_keys=["instance_id", "pod"],
        default_metric="up",
    )
    instance = _instance(cluster, "local-cluster")
    derived = _instance(pod, "pod-a")
    monkeypatch.setattr(
        "apps.monitor.services.chain_diagnose._metric_facts",
        lambda instances: {
            "available": True,
            "by_instance": {
                instance.id: {
                    "report_status": "lost",
                    "collect_status": "lost",
                    "lost_plugins": [],
                    "last_sample_at": None,
                }
            },
        },
    )

    hops = {item["key"]: item for item in chain_payload(instance, diagnose=True)["hops"]}
    opened = chain_payload(derived, diagnose=False)

    assert hops["access"]["state"] == "na"
    assert hops["access"]["summary"] == "采集器装在集群里，不经过节点采集配置"
    assert hops["collector"]["state"] == "na"
    assert hops["collector"]["summary"] == "平台看不到集群内采集器是否在跑"
    assert hops["data"]["advice_items"] == ["看集群里的采集器是否在运行", "看它能否连上该云区域的 NATS"]
    assert hops["data"]["advice_links"] == []
    assert hops["scan"]["state"] == "unchecked"
    assert hops["notice"]["state"] == "unchecked"
    assert opened["hops"][0]["summary"] == "采集器装在集群里，不经过节点采集配置"
    assert opened["hops"][1]["summary"] == "平台看不到集群内采集器是否在跑"


def test_access_and_collector_stops_carry_one_next_step(monkeypatch):
    from apps.monitor.services.chain_diagnose import _access_hops

    instance = type("Instance", (), {"id": "inst"})()

    def install(facts):
        monkeypatch.setattr(
            "apps.monitor.services.chain_diagnose._config_facts",
            lambda instance_ids, bound=facts: bound,
        )

    def base(**updates):
        facts = {
            "configured": {"inst"},
            "removed": set(),
            "missing": set(),
            "node_lost": set(),
            "abnormal": {},
            "node_ids": {},
        }
        facts.update(updates)
        return facts

    cases = [
        (base(removed={"inst"}), "access", "action", ["重新指定采集节点并下发"]),
        (base(missing={"inst"}), "access", "action", ["重新下发这份采集配置"]),
        (base(node_lost={"inst"}), "collector", "action", ["先恢复节点心跳"]),
        (base(abnormal={"inst": "异常"}), "collector", "action", ["打开该节点的 Telegraf 日志，看最近的错误"]),
        (base(abnormal={"inst": "停止"}), "collector", "action", ["到节点管理启动 Telegraf"]),
        (base(abnormal={"inst": "未启动"}), "collector", "action", ["到节点管理启动 Telegraf"]),
        (base(abnormal={"inst": "安装失败"}), "collector", "action", ["到节点管理重装 Telegraf"]),
        (base(abnormal={"inst": "安装中"}), "collector", "wait", ["等安装完成后再看"]),
        (base(abnormal={"inst": "未知的"}), "collector", "check", ["刷新节点状态", "仍是未知就看采集器日志"]),
        (base(abnormal={"inst": "其他"}), "collector", "action", ["到节点管理查看该采集器状态"]),
        (base(credential={"inst": "forbidden"}), "collector", "action", ["重新绑定凭据并下发"]),
        (base(credential={"inst": "disabled"}), "collector", "action", ["重新绑定凭据并下发"]),
        (base(credential={"inst": "not_found"}), "collector", "action", ["重新绑定凭据并下发"]),
        (base(abnormal={"inst": "停止"}, credential={"inst": "disabled"}), "collector", "action", ["到节点管理启动 Telegraf"]),
    ]
    for facts, key, kind, items in cases:
        install(facts)
        access, collector, stopped = _access_hops(instance)
        hop = access if key == "access" else collector
        assert stopped is True
        assert hop["key"] == key
        assert hop["state"] == "stop"
        assert hop["advice_kind"] == kind
        assert hop["advice_items"] == items
        assert hop["next_step"] == (items[0] if len(items) == 1 else "")
        kinds = [link["kind"] for link in hop["advice_links"]]
        if facts["removed"]:
            assert kinds == ["asset_reassign"]
            assert hop["advice_links"][0]["instance_id"] == "inst"
            assert "url" not in hop["advice_links"][0]
        elif facts["missing"] or (facts.get("credential") or {}).get("inst"):
            if facts["abnormal"]:
                assert kinds == []
            else:
                assert kinds == ["asset_config"]
                assert hop["advice_links"][0]["instance_id"] == "inst"
                if (facts.get("credential") or {}).get("inst") == "disabled":
                    assert hop["summary"] == "停在 采集器 · 凭据已停用"
        else:
            assert kinds == []

    install(base(credential={"inst": "apply_failed"}))
    access, collector, stopped = _access_hops(instance)
    assert stopped is False
    assert collector["summary"] == "节点在线，Telegraf 正常"

    install(base())
    access, collector, stopped = _access_hops(instance)
    assert stopped is False
    assert access["next_step"] == ""
    assert access["advice_items"] == []
    assert access["advice_links"] == []
    assert collector["next_step"] == ""
    assert collector["advice_items"] == []
    assert collector["advice_links"] == []


def _collect_nodes(instance, specs):
    from datetime import timedelta

    from django.utils import timezone

    from apps.monitor.models.collect_config import CollectConfig
    from apps.node_mgmt.models.cloud_region import CloudRegion
    from apps.node_mgmt.models.sidecar import ChildConfig, Collector, CollectorConfiguration, Node, NodeCollectorConfiguration

    collector, _created = Collector.objects.get_or_create(
        name="Telegraf",
        node_operating_system="linux",
        cpu_architecture="x86_64",
        defaults={
            "id": "telegraf-chain-advice",
            "service_type": "svc",
            "executable_path": "/bin/telegraf",
            "execute_parameters": "-c",
        },
    )
    nodes = []
    for index, spec in enumerate(specs):
        region = CloudRegion.objects.create(name=f"{spec['name']}-{index}-{instance.name}")
        node = Node.objects.create(
            id=spec["id"],
            name=spec["name"],
            ip=spec["ip"],
            operating_system="linux",
            collector_configuration_directory="/etc/telegraf",
            cloud_region=region,
            status={"collectors": [{"collector_name": "telegraf", "status": spec["status"]}]},
        )
        parent = CollectorConfiguration.objects.create(name=f"cfg-{node.id}", collector=collector, cloud_region=region)
        NodeCollectorConfiguration.objects.create(node=node, collector_config=parent)
        config_id = f"collect-{node.id}"
        CollectConfig.objects.create(
            id=config_id,
            monitor_instance=instance,
            collector="Telegraf",
            collect_type="cpu",
            config_type="toml",
            file_type="toml",
            is_child=True,
        )
        ChildConfig.objects.create(id=config_id, collect_type="cpu", config_type="toml", content="x", collector_config=parent)
        if spec.get("stale"):
            Node.objects.filter(id=node.id).update(updated_at=timezone.now() - timedelta(seconds=180))
        nodes.append(node)
    return nodes


def _link_rows(hop):
    return [
        (link["kind"], link["purpose"], link["item_index"], link["node_id"], link["policy_id"], link["cloud_region_id"])
        for link in hop["advice_links"]
    ]


def test_collector_links_follow_the_worst_status_and_skip_a_missing_region(monkeypatch):
    monitor_object = _object()
    monitor_object.display_name = "主机"
    monitor_object.save(update_fields=["display_name"])
    instance = _instance(monitor_object, "collector-links")
    severe, lesser = _collect_nodes(
        instance,
        [
            {"id": "node-severe", "name": "fusion-collector", "ip": "172.19.0.4", "status": 2},
            {"id": "node-lesser", "name": "quiet-collector", "ip": "172.19.0.5", "status": 3},
        ],
    )

    hops = {item["key"]: item for item in chain_payload(instance, diagnose=False)["hops"]}
    collector = hops["collector"]

    assert collector["advice_items"] == ["打开该节点的 Telegraf 日志，看最近的错误"]
    assert _link_rows(collector) == [("node", "log", 0, severe.id, None, severe.cloud_region_id)]
    link = collector["advice_links"][0]
    assert link["title"] == "fusion-collector · 172.19.0.4"
    assert link["node_ip"] == "172.19.0.4"
    assert link["monitor_object_name"] == "主机"
    assert link["instance_id"] == instance.id
    assert link["instance_name"] == "collector-links"
    assert "url" not in link
    assert hops["access"]["advice_links"] == []
    assert hops["data"]["advice_links"] == []

    real = __import__("apps.monitor.services.chain_diagnose", fromlist=["_nodes_in_order"])._nodes_in_order

    def drop_region(node_ids):
        nodes = real(node_ids)
        for node in nodes:
            if node.id == severe.id:
                node.cloud_region_id = None
        return nodes

    monkeypatch.setattr("apps.monitor.services.chain_diagnose._nodes_in_order", drop_region)
    cleared = {item["key"]: item for item in chain_payload(instance, diagnose=False)["hops"]}["collector"]
    assert cleared["advice_items"] == ["打开该节点的 Telegraf 日志，看最近的错误"]
    assert cleared["advice_links"] == []
    assert lesser.id


def test_node_purposes_match_the_collector_state():
    cases = [
        (3, "到节点管理启动 Telegraf", [("node", "start", 0)]),
        (4, "到节点管理启动 Telegraf", [("node", "start", 0)]),
        (12, "到节点管理重装 Telegraf", [("node", "reinstall", 0)]),
        (10, "等安装完成后再看", []),
        (1, "刷新节点状态", [("node", "refresh", 0), ("node", "log", 1)]),
    ]
    for index, (status, sentence, expected) in enumerate(cases):
        monitor_object = _object(f"PurposeHost-{status}-{index}")
        instance = _instance(monitor_object, f"purpose-{status}-{index}")
        nodes = _collect_nodes(
            instance,
            [{"id": f"node-purpose-{status}-{index}", "name": f"node-{status}", "ip": f"10.8.0.{index + 1}", "status": status}],
        )
        if status == 4:
            nodes.extend(
                _collect_nodes(
                    instance,
                    [{"id": f"node-purpose-11-{index}", "name": "later", "ip": "10.8.0.20", "status": 11}],
                )
            )
        collector = next(item for item in chain_payload(instance, diagnose=False)["hops"] if item["key"] == "collector")
        assert sentence in collector["advice_items"]
        assert [(link["kind"], link["purpose"], link["item_index"]) for link in collector["advice_links"]] == expected
        if expected:
            assert {link["node_id"] for link in collector["advice_links"]} == {nodes[0].id}


def test_lost_node_link_uses_only_the_stale_heartbeat():
    monitor_object = _object()
    instance = _instance(monitor_object, "lost-link")
    stale, fresh = _collect_nodes(
        instance,
        [
            {"id": "node-stale", "name": "stale-node", "ip": "10.2.0.1", "status": 0, "stale": True},
            {"id": "node-fresh", "name": "fresh-node", "ip": "10.2.0.2", "status": 2},
        ],
    )

    collector = next(item for item in chain_payload(instance, diagnose=False)["hops"] if item["key"] == "collector")

    assert collector["advice_items"] == ["先恢复节点心跳"]
    assert _link_rows(collector) == [("node", "locate", 0, stale.id, None, stale.cloud_region_id)]
    assert fresh.id not in {link["node_id"] for link in collector["advice_links"]}


def test_unlisted_collector_status_links_the_worst_code(monkeypatch):
    from apps.monitor.services import chain_status

    monitor_object = _object()
    instance = _instance(monitor_object, "unlisted")
    node = _collect_nodes(
        instance,
        [{"id": "node-unlisted", "name": "odd-node", "ip": "10.3.0.1", "status": 2}],
    )[0]
    monkeypatch.delitem(chain_status.COLLECTOR_STATUS_LABELS, 2)

    collector = next(item for item in chain_payload(instance, diagnose=False)["hops"] if item["key"] == "collector")

    assert collector["advice_items"] == ["到节点管理查看该采集器状态"]
    assert _link_rows(collector) == [("node", "status", 0, node.id, None, node.cloud_region_id)]


def test_data_log_links_keep_bound_nodes_with_a_region(monkeypatch):
    monitor_object = _object()
    instance = _instance(monitor_object, "partial-links")
    monkeypatch.setattr(
        "apps.monitor.services.chain_diagnose._metric_facts",
        lambda instances: {
            "available": True,
            "by_instance": {
                instance.id: {
                    "report_status": "normal",
                    "collect_status": "lost",
                    "lost_plugins": ["CPU"],
                    "last_sample_at": "2026-12-02T07:15:00+00:00",
                }
            },
        },
    )
    monkeypatch.setattr(
        "apps.monitor.services.chain_diagnose._bound_nodes",
        lambda target: [
            type("Node", (), {"id": "node-bound", "name": "bound", "ip": "10.4.0.1", "cloud_region_id": 9})(),
            type("Node", (), {"id": "node-bare", "name": "bare", "ip": "10.4.0.2", "cloud_region_id": None})(),
        ],
    )

    hop = next(item for item in chain_payload(instance, diagnose=True)["hops"] if item["key"] == "data")

    assert hop["advice_items"] == ["在 Telegraf 日志里搜这些插件的报错", "核对它们的目标和凭据"]
    assert _link_rows(hop) == [("node", "log", 0, "node-bound", None, 9)]


def test_scan_failure_links_only_the_result_that_owns_the_advice(monkeypatch):
    monitor_object = _object()
    monitor_object.display_name = "主机"
    monitor_object.save(update_fields=["display_name"])
    instance = _instance(monitor_object, "mixed-scan")
    _metrics_present(monkeypatch, instance)
    failed = _policy(
        monitor_object,
        "磁盘",
        {"type": "instance", "values": [instance.id]},
        last_scan_result="failed",
        last_scan_detail={"reason_code": "query_timeout"},
    )
    locked = _policy(
        monitor_object,
        "被锁的",
        {"type": "instance", "values": [instance.id]},
        last_scan_result="locked",
        last_scan_detail={"locked_rounds": 2},
    )
    zero = _policy(monitor_object, "空范围", {"type": "instance", "values": [instance.id]}, last_scan_result="zero_hit")

    hop = next(item for item in chain_payload(instance, diagnose=True)["hops"] if item["key"] == "scan")

    assert hop["advice_items"] == ["看该策略最近一次扫描的失败原因"]
    assert _link_rows(hop) == [("policy", "", 0, None, failed.id, None)]
    assert hop["advice_links"][0]["policy_name"] == "磁盘"
    assert hop["advice_links"][0]["monitor_object_name"] == "主机"
    assert locked.id not in {link["policy_id"] for link in hop["advice_links"]}
    assert zero.id not in {link["policy_id"] for link in hop["advice_links"]}


def test_notice_channel_link_is_once_and_waiting_has_none(monkeypatch):
    from apps.monitor.models.monitor_policy import MonitorAlertCenterDelivery
    from apps.system_mgmt.models.channel import Channel

    monitor_object = _object()
    instance = _instance(monitor_object, "notice-link")
    _metrics_present(monkeypatch, instance)
    policy = _policy(monitor_object, "通知策略", {"type": "instance", "values": [instance.id]}, last_scan_result="ok")
    wecom = Channel.objects.create(name="企业微信", channel_type="enterprise_wechat", description="企业微信")
    mail = Channel.objects.create(name="邮件", channel_type="email", description="邮件")
    for channel in (wecom, mail):
        MonitorAlert.objects.create(
            policy_id=policy.id,
            monitor_instance_id=instance.id,
            monitor_instance_name=instance.name,
            status="new",
            level="warning",
            notice_state="all_failed",
            notice_logs=[{"channel_id": channel.id, "channel_name": channel.name, "success": False, "error": "invalid"}],
        )

    failed = next(item for item in chain_payload(instance, diagnose=True)["hops"] if item["key"] == "notice")
    assert failed["summary"] == "有通知失败"
    assert [link["kind"] for link in failed["advice_links"]] == ["channel"]
    assert failed["advice_links"][0]["item_index"] == 0
    assert failed["advice_items"] == []

    MonitorAlert.objects.filter(monitor_instance_id=instance.id).delete()
    waiting = MonitorAlert.objects.create(
        policy_id=policy.id,
        monitor_instance_id=instance.id,
        monitor_instance_name=instance.name,
        status="new",
        level="warning",
        alert_center_notified=False,
        alert_center_retry_count=1,
        notice_logs=[],
    )
    retrying = next(item for item in chain_payload(instance, diagnose=True)["hops"] if item["key"] == "notice")
    assert retrying["summary"] == "有通知待发送或等待重试"
    assert retrying["advice_links"] == []

    MonitorAlertCenterDelivery.objects.create(
        alert=waiting,
        action="created",
        generation=1,
        delivery_id=f"delivery-{waiting.id}",
        channel_id=wecom.id,
        payload={},
        status=MonitorAlertCenterDelivery.Status.PENDING,
        attempts=0,
    )
    pending = next(item for item in chain_payload(instance, diagnose=True)["hops"] if item["key"] == "notice")
    assert pending["advice_links"] == []
