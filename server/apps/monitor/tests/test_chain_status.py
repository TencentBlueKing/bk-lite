"""列表卡点：判定表优先级、当前页一次查询、超时降级、超限拒绝、租户隔离。"""

import logging
import time
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.core.exceptions.base_app_exception import ValidationAppException
from apps.core.utils.current_team_scope import CurrentTeamDataScope
from apps.monitor.models.collect_config import CollectConfig
from apps.monitor.models.monitor_object import MonitorInstance, MonitorInstanceOrganization, MonitorObject
from apps.monitor.models.monitor_policy import PolicyGroupMembership
from apps.monitor.models.plugin import MonitorPlugin
from apps.monitor.services.chain_status import CHAIN_PROBLEM_TOO_MANY, decide_blocker, load_chain_statuses
from apps.monitor.services.generic_query import GenericQueryError
from apps.monitor.services.generic_query_limits import INSTANCE_LIST_MAX
from apps.monitor.services.monitor_instance import InstanceSearch
from apps.monitor.services.monitor_object import MonitorObjectService
from apps.monitor.views import monitor_instance as monitor_instance_view
from apps.node_mgmt.models.sidecar import ChildConfig, Collector, CollectorConfiguration, Node, NodeCollectorConfiguration

pytestmark = pytest.mark.django_db

SECRET = "password=SENTINEL_QUERY_SECRET_9912"


def _facts(**overrides):
    base = dict(
        has_config=True,
        removed=False,
        missing=False,
        node_lost=False,
        abnormal_label="",
        credential_code="",
        vm_available=True,
        report_status="normal",
        collect_status="normal",
        lost_count=0,
        membership_state="member",
    )
    base.update(overrides)
    return base


class TestDecideBlocker:
    def test_table_and_priority(self):
        cases = [
            (
                _facts(
                    removed=True,
                    missing=True,
                    node_lost=True,
                    abnormal_label="异常",
                    report_status="lost",
                    membership_state=None,
                ),
                "access_node_removed",
            ),
            (_facts(removed=True), "access_node_removed"),
            (_facts(missing=True, node_lost=True), "access_config_missing"),
            (_facts(node_lost=True, abnormal_label="异常"), "collector_node_lost"),
            (_facts(abnormal_label="停止"), "collector_abnormal"),
            (_facts(abnormal_label="停止", credential_code="disabled"), "collector_abnormal"),
            (_facts(node_lost=True, credential_code="forbidden"), "collector_node_lost"),
            (_facts(credential_code="forbidden", report_status="lost", vm_available=False), "collector_credential_forbidden"),
            (_facts(credential_code="disabled", report_status="lost"), "collector_credential_disabled"),
            (_facts(credential_code="not_found"), "collector_credential_not_found"),
            (_facts(credential_code="apply_failed", report_status="lost"), "no_data"),
            (_facts(report_status="normal", collect_status="lost", lost_count=2, membership_state=None), "collector_partial"),
            (_facts(report_status="lost", membership_state=None), "no_data"),
            (_facts(report_status="lost"), "no_data"),
            (_facts(membership_state=None), "not_in_group"),
            (_facts(membership_state="failed"), "not_in_group"),
            (_facts(has_config=False, report_status="lost"), "no_data"),
            (_facts(), "ok"),
            (_facts(vm_available=False, membership_state=None), None),
            (_facts(removed=True, vm_available=False), "access_node_removed"),
        ]
        for facts, code in cases:
            blocker = decide_blocker(facts)
            assert (None if blocker is None else blocker["code"]) == code

    def test_labels(self):
        assert decide_blocker(_facts(removed=True))["label"] == "停在 接入 · 采集节点已删除"
        assert decide_blocker(_facts(missing=True))["label"] == "停在 接入 · 节点上没有这份配置"
        assert decide_blocker(_facts(node_lost=True))["label"] == "停在 采集器 · 节点失联"
        assert decide_blocker(_facts(abnormal_label="异常"))["label"] == "停在 采集器 · 异常"
        assert decide_blocker(_facts(credential_code="forbidden"))["label"] == "停在 采集器 · 没有凭据权限"
        assert decide_blocker(_facts(credential_code="disabled"))["label"] == "停在 采集器 · 凭据已停用"
        assert decide_blocker(_facts(credential_code="not_found"))["label"] == "停在 采集器 · 凭据找不到"
        assert decide_blocker(_facts(collect_status="lost", lost_count=3))["label"] == "采集器部分异常 · 3 个插件无上报"
        assert decide_blocker(_facts(report_status="lost"))["label"] == "无本实例数据 · 点排查看原因"
        assert decide_blocker(_facts(membership_state=None))["label"] == "未入组"
        assert decide_blocker(_facts(membership_state="failed"))["label"] == "未入组 · 加入失败"
        assert decide_blocker(_facts())["label"] == "采集正常"


def _object():
    return MonitorObject.objects.create(name="ChainHost", display_name="主机", instance_id_keys=["instance_id"], default_metric="up")


def _instance(monitor_object, name):
    return MonitorInstance.objects.create(id=f"('{name}',)", name=name, monitor_object=monitor_object)


def _node(name, *, status=None, stale=False):
    from apps.node_mgmt.models.cloud_region import CloudRegion

    region = CloudRegion.objects.create(name=f"region-{name}")
    collector, _created = Collector.objects.get_or_create(
        name="Telegraf",
        node_operating_system="linux",
        cpu_architecture="x86_64",
        defaults={
            "id": "telegraf-chain",
            "service_type": "svc",
            "executable_path": "/bin/telegraf",
            "execute_parameters": "-c",
        },
    )
    node = Node.objects.create(
        id=f"node-{name}",
        name=name,
        ip="10.0.0.8",
        operating_system="linux",
        collector_configuration_directory="/etc/telegraf",
        cloud_region=region,
        status=status or {"collectors": [{"collector_name": "Telegraf", "status": 0}]},
    )
    parent = CollectorConfiguration.objects.create(name=f"cfg-{name}", collector=collector, cloud_region=region)
    NodeCollectorConfiguration.objects.create(node=node, collector_config=parent)
    if stale:
        Node.objects.filter(id=node.id).update(updated_at=timezone.now() - timedelta(seconds=180))
        node.refresh_from_db()
    return node, parent


def _bind(instance, parent, *, removed=False, child=True):
    config_id = f"collect-{instance.name}"
    config = CollectConfig.objects.create(
        id=config_id,
        monitor_instance=instance,
        collector="Telegraf",
        collect_type="cpu",
        config_type="toml",
        file_type="toml",
        is_child=child,
        executor_node_removed=removed,
    )
    if child and not removed:
        ChildConfig.objects.create(
            id=config_id,
            collect_type="cpu",
            config_type="toml",
            content="x",
            collector_config=parent,
        )
    return config


def test_removed_node_stops_at_access_before_later_signals():
    monitor_object = _object()
    instance = _instance(monitor_object, "removed")
    _alive, parent = _node("removed")
    _bind(instance, parent, removed=True)

    row = load_chain_statuses([instance])[instance.id]

    assert row["blocker"]["code"] == "access_node_removed"
    assert row["blocker"]["hop"] == "access"


def test_missing_child_config_and_stale_or_abnormal_collector():
    monitor_object = _object()
    missing = _instance(monitor_object, "missing")
    stale = _instance(monitor_object, "stale")
    abnormal = _instance(monitor_object, "abnormal")
    _bind(missing, _node("missing-parent")[1], child=False)
    _bind(stale, _node("stale", stale=True)[1])
    _bind(abnormal, _node("abnormal", status={"collectors": [{"collector_name": "telegraf", "status": 3}]})[1])

    rows = load_chain_statuses([missing, stale, abnormal])

    assert rows[missing.id]["blocker"]["code"] == "access_config_missing"
    assert rows[stale.id]["blocker"]["label"] == "停在 采集器 · 节点失联"
    assert rows[abnormal.id]["blocker"]["label"] == "停在 采集器 · 停止"


def test_cleared_credential_stops_before_metrics_and_apply_failure_does_not(monkeypatch):
    monitor_object = _object()
    cleared = _instance(monitor_object, "cleared")
    failed = _instance(monitor_object, "apply-failed")
    mixed = _instance(monitor_object, "mixed")
    cleared_config = _bind(cleared, _node("cleared")[1])
    failed_config = _bind(failed, _node("apply-failed")[1])
    _mixed_node, mixed_parent = _node("mixed")
    _bind(mixed, mixed_parent)
    second = CollectConfig.objects.create(
        id="collect-mixed-other",
        monitor_instance=mixed,
        collector="Telegraf",
        collect_type="mem",
        config_type="toml",
        file_type="toml",
        is_child=True,
        vault_sync_error="not_found",
    )
    ChildConfig.objects.create(
        id=second.id,
        collect_type="mem",
        config_type="toml",
        content="x",
        collector_config=mixed_parent,
    )
    cleared_config.vault_sync_error = "disabled"
    failed_config.vault_sync_error = "apply_failed"
    cleared_config.save(update_fields=["vault_sync_error"])
    failed_config.save(update_fields=["vault_sync_error"])
    CollectConfig.objects.filter(monitor_instance=mixed, id=f"collect-{mixed.name}").update(vault_sync_error="forbidden")

    def explode(*args, **kwargs):
        raise GenericQueryError("promql down")

    monkeypatch.setattr("apps.monitor.services.chain_status._report_maps", explode)

    rows = load_chain_statuses([cleared, failed, mixed])

    assert rows[cleared.id]["blocker"]["code"] == "collector_credential_disabled"
    assert rows[cleared.id]["blocker"]["hop"] == "collector"
    assert rows[failed.id]["blocker"] is None
    assert rows[mixed.id]["blocker"]["code"] == "collector_credential_forbidden"
    assert second.vault_sync_error == "not_found"


def test_partial_plugins_use_one_metrics_query(monkeypatch):
    monitor_object = _object()
    instance = _instance(monitor_object, "partial")
    node, parent = _node("partial")
    cpu = MonitorPlugin.objects.create(name="chain-cpu", display_name="CPU", collector="Telegraf", collect_type="cpu", status_query="cpu_usage")
    mem = MonitorPlugin.objects.create(name="chain-mem", display_name="内存", collector="Telegraf", collect_type="mem", status_query="mem_usage")
    cpu.monitor_object.add(monitor_object)
    mem.monitor_object.add(monitor_object)
    for plugin, suffix in ((cpu, "cpu"), (mem, "mem")):
        config_id = f"collect-partial-{suffix}"
        CollectConfig.objects.create(
            id=config_id,
            monitor_instance=instance,
            monitor_plugin=plugin,
            collector="Telegraf",
            collect_type=plugin.collect_type,
            config_type="toml",
            file_type="toml",
            is_child=True,
        )
        ChildConfig.objects.create(id=config_id, collect_type=plugin.collect_type, config_type="toml", content="x", collector_config=parent)
    PolicyGroupMembership.objects.create(monitor_instance=instance, state=PolicyGroupMembership.STATE_MEMBER)
    calls = []

    def fake_maps(instances, plugins_by_object, vm_api, configured, deadline, population=None):
        assert deadline is not None and deadline > time.monotonic()
        calls.append(list(instances))
        return {(monitor_object.id, cpu.id): {instance.id: timezone.now().timestamp()}}

    monkeypatch.setattr("apps.monitor.services.chain_status._report_maps", fake_maps)
    other = _instance(monitor_object, "partial-peer")
    _bind(other, parent)

    rows = load_chain_statuses([instance, other])

    assert len(calls) == 1
    assert {item.id for item in calls[0]} == {instance.id, other.id}
    assert rows[instance.id]["blocker"]["code"] == "collector_partial"
    assert rows[instance.id]["lost_plugins"] == ["内存"]
    assert rows[instance.id]["report_status"] == "normal"
    assert rows[instance.id]["collect_status"] == "lost"
    assert node.id


def test_metrics_timeout_clears_blocker_and_hides_the_query(monkeypatch, caplog):
    monitor_object = _object()
    instance = _instance(monitor_object, "timeout")
    _bind(instance, _node("timeout")[1])
    PolicyGroupMembership.objects.create(monitor_instance=instance, state=PolicyGroupMembership.STATE_MEMBER)

    def explode(*args, **kwargs):
        raise GenericQueryError(f"promql {SECRET}")

    monkeypatch.setattr("apps.monitor.services.chain_status._report_maps", explode)
    caplog.set_level(logging.WARNING, logger="monitor")

    row = load_chain_statuses([instance])[instance.id]

    assert row["blocker"] is None
    assert row["report_status"] is None
    assert row["collect_status"] is None
    assert SECRET not in caplog.text
    record = next(item for item in caplog.records if item.msg.startswith("event=chain_status_metrics_unavailable"))
    assert record.args == ("status_query", "GenericQueryError")


def test_chain_problem_rejects_an_unbounded_scope_and_honors_the_name_filter(monkeypatch):
    monitor_object = _object()
    MonitorInstance.objects.bulk_create(
        [MonitorInstance(id=f"('bulk-{index}',)", name=f"bulk-{index}", monitor_object=monitor_object) for index in range(INSTANCE_LIST_MAX + 1)]
    )
    wanted = _instance(monitor_object, "TargetHost")
    monkeypatch.setattr(MonitorObjectService, "get_instances_by_metric", lambda *args, **kwargs: {})

    with pytest.raises(ValidationAppException) as raised:
        MonitorObjectService.get_monitor_instance(
            monitor_object.id,
            page=1,
            page_size=10,
            name=None,
            qs=MonitorInstance.objects.all(),
            chain_problem=True,
        )
    assert str(raised.value) == CHAIN_PROBLEM_TOO_MANY

    listed = MonitorObjectService.get_monitor_instance(
        monitor_object.id,
        page=1,
        page_size=10,
        name="TargetHost",
        qs=MonitorInstance.objects.all(),
        chain_problem=True,
    )
    assert [item["instance_id"] for item in listed["results"]] == [wanted.id]


def test_primary_object_chain_problem_counts_after_name_and_upgrade_filters(monkeypatch):
    monitor_object = _object()
    MonitorInstance.objects.bulk_create(
        [MonitorInstance(id=f"('bulk-{index}',)", name=f"bulk-{index}", monitor_object=monitor_object) for index in range(INSTANCE_LIST_MAX + 1)]
    )
    problem = _instance(monitor_object, "alpha-problem")
    healthy = _instance(monitor_object, "alpha-healthy")
    plugin = MonitorPlugin.objects.create(
        name="chain-stale-pack",
        collector="Telegraf",
        collect_type="cpu",
        pack_content_sha256="new-sha",
    )
    CollectConfig.objects.create(
        id="collect-alpha-problem",
        monitor_instance=problem,
        monitor_plugin=plugin,
        collector="Telegraf",
        collect_type="cpu",
        config_type="toml",
        file_type="toml",
        applied_content_sha256="old-sha",
    )
    loaded = []

    def fake_load(instances, **kwargs):
        loaded.append({instance.id for instance in instances})
        rows = {}
        for instance in instances:
            healthy_row = str(instance.name).endswith("-healthy")
            rows[instance.id] = {
                "instance_id": instance.id,
                "report_status": "normal" if healthy_row else "lost",
                "collect_status": "normal",
                "last_sample_at": None,
                "lost_plugins": [],
                "blocker": {"code": "ok", "hop": "ok", "label": "采集正常"} if healthy_row else {"code": "no_data", "hop": "data", "label": "无本实例数据"},
            }
        return rows

    monkeypatch.setattr("apps.monitor.services.chain_status.load_chain_statuses", fake_load)

    def search(extra, qs=None):
        return InstanceSearch(
            monitor_object,
            {"page": 1, "page_size": 10, "chain_problem": 1, **extra},
            qs=MonitorInstance.objects.all() if qs is None else qs,
        ).get_objs_v2()

    with pytest.raises(ValidationAppException) as raised:
        search({})
    assert str(raised.value) == CHAIN_PROBLEM_TOO_MANY
    assert loaded == []

    with pytest.raises(ValidationAppException) as still_wide:
        search({"name": "bulk-"})
    assert str(still_wide.value) == CHAIN_PROBLEM_TOO_MANY
    assert loaded == []

    listed = search({"name": "alpha"})
    assert loaded == [{problem.id, healthy.id}]
    assert listed["count"] == 1
    assert [item["instance_id"] for item in listed["results"]] == [problem.id]

    upgraded = search({"need_update": True})
    assert loaded[-1] == {problem.id}
    assert [item["instance_id"] for item in upgraded["results"]] == [problem.id]

    scoped = search({}, qs=MonitorInstance.objects.filter(id=healthy.id))
    assert loaded[-1] == {healthy.id}
    assert scoped["count"] == 0
    assert scoped["results"] == []


def test_chain_status_drops_instances_outside_the_team_and_instance_grant(monkeypatch):
    monitor_object = _object()
    own = _instance(monitor_object, "own")
    other = _instance(monitor_object, "other")
    granted = _instance(monitor_object, "granted")
    hidden = _instance(monitor_object, "hidden")
    MonitorInstanceOrganization.objects.create(monitor_instance=own, organization=1)
    MonitorInstanceOrganization.objects.create(monitor_instance=other, organization=2)
    MonitorInstanceOrganization.objects.create(monitor_instance=granted, organization=1)
    MonitorInstanceOrganization.objects.create(monitor_instance=hidden, organization=1)

    def scope_for(team_ids):
        return CurrentTeamDataScope(next(iter(team_ids)), frozenset(team_ids), False, "tester", "default", False)

    rules = {"mode": "team"}

    def fake_rules(*args, **kwargs):
        if rules["mode"] == "team":
            return {"team": [1], "instance": []}
        return {"team": [], "instance": [{"id": granted.id, "permission": ["View"]}]}

    monkeypatch.setattr(monitor_instance_view, "resolve_current_team_data_scope", lambda request: scope_for(request.team_ids))
    monkeypatch.setattr(monitor_instance_view, "get_permission_rules", fake_rules)

    def call(team_ids, ids):
        request = type("Request", (), {})()
        request.data = {"instance_ids": ids}
        request.GET = {}
        request.team_ids = team_ids
        request.user = type("User", (), {"is_superuser": False, "group_list": []})()
        response = monitor_instance_view.MonitorInstanceViewSet().chain_status(request, str(monitor_object.id))
        import json

        return [item["instance_id"] for item in json.loads(response.content)["data"]["results"]]

    assert call({1}, [own.id, other.id]) == [own.id]
    rules["mode"] = "instance"
    assert call({1}, [granted.id, hidden.id]) == [granted.id]


def test_chain_status_rejects_more_than_200_ids():
    request = type("Request", (), {})()
    request.data = {"instance_ids": [f"('h-{index}',)" for index in range(201)]}
    request.user = type("User", (), {"is_superuser": True})()
    with pytest.raises(ValidationAppException, match="200"):
        monitor_instance_view.MonitorInstanceViewSet().chain_status(request, "1")


def test_existing_binding_requires_installed_node_provider(monkeypatch):
    from django.apps import apps

    instance = _instance(_object(), "existing")
    _, parent = _node("existing")
    _bind(instance, parent)
    installed = apps.is_installed
    monkeypatch.setattr(apps, "is_installed", lambda name: name != "apps.node_mgmt" and installed(name))
    with pytest.raises(ValidationAppException, match="节点管理未安装"):
        load_chain_statuses([instance])


def test_chain_uses_all_heartbeat_reports_and_prioritizes_the_reported_name(django_assert_num_queries):
    from apps.monitor.services.chain_status import _config_facts

    obj = _object()
    instances = [_instance(obj, f"multi-{i}") for i in range(4)]
    for i, instance in enumerate(instances):
        node, parent = _node(instance.name)
        _bind(instance, parent)
        reports = [
            None,
            {"collector_id": "telegraf-chain", "collector_name": "Vector", "status": 2},
            {"collector_id": "telegraf-chain", "name": "Vector", "status": 2},
            {"collector_name": " TeLeGrAf ", "status": 321},
            {"collector_name": " TeLeGrAf ", "status": "3"},
            {"collector_id": "telegraf-chain", "status": 12},
        ]
        Node.objects.filter(id=node.id).update(status={"collectors": reports})
    with django_assert_num_queries(5):
        facts = _config_facts([instance.id for instance in instances])
    assert facts["abnormal"] == {instance.id: "安装失败" for instance in instances}


def test_chain_ignores_unstructured_heartbeat_and_missing_reports():
    obj = _object()
    instance = _instance(obj, "no-report")
    node, parent = _node(instance.name)
    _bind(instance, parent)
    for status in (["not a mapping"], {"collectors": {"status": 2}}, {"collectors": [None, {"status": 2}]}):
        Node.objects.filter(id=node.id).update(status=status)
        assert load_chain_statuses([instance])[instance.id]["blocker"]["code"] == "no_data"
