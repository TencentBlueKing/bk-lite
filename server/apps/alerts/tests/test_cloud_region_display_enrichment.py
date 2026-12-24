"""告警丰富和通知使用云区域显示名。

对照 specs/changes/alert-cmdb-cloud-display/spec.md U20–U33、S1–S20。
"""

import json
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import pytest
from django.apps import apps
from django.core.cache.backends.locmem import LocMemCache

from apps.alerts.aggregation.builder.alert_builder import AlertBuilder
from apps.alerts.common.notify.base import NotifyParamsFormat
from apps.alerts.constants.init_data import BUILTIN_CMDB_OUTPUT_PROJECTION, init_enrichment_rules
from apps.alerts.enrichment.engine import EnrichmentEngine
from apps.alerts.enrichment.projection import project
from apps.alerts.models.enrichment import EnrichmentRule
from apps.alerts.notification_templates.binding import build_runtime_alert_context
from apps.alerts.notification_templates.renderer import build_alert_context, render_source
from apps.cmdb.nats import nats as N

add_cloud_display = import_module("apps.alerts.migrations.0046_builtin_cmdb_cloud_display").add_cloud_display

HOST = "63e4a531-b6bb-43cc-9eae-8eb8a09f795e"
APP = "a11a1111-b6bb-43cc-9eae-8eb8a09f795e"
REGION_NAME = "腾讯金融云"


def _host(**overrides):
    data = {
        "inst_uuid": HOST,
        "organization": [7],
        "ip_addr": "172.20.23.11",
        "inst_name": "prd-vsap-db1",
        "cloud": 2,
        "operator": "alice",
        "_id": 1,
        "_labels": [],
        "permission": {},
    }
    data.update(overrides)
    return data


def _event(**overrides):
    data = {
        "source_id": "prometheus",
        "source_name": "Prometheus",
        "resource_type": "host",
        "resource_id": HOST,
        "resource_name": "prd-vsap-db1",
        "cmdb_id": HOST,
        "item": "cpu_usage_core",
        "level": "0",
        "team": [7],
        "enrichment": {},
        "title": "cpu:cpu0单核CPU 使用率过高",
    }
    data.update(overrides)
    return data


def _builtin_rule(**overrides):
    data = {
        "name": "内置-CMDB资源丰富",
        "provider_type": "cmdb",
        "preset_key": "builtin_cmdb_resource",
        "input_binding": {"model_id": "resource_type", "inst_uuid": "cmdb_id"},
        "provider_config": {"query_timeout_seconds": 3},
        "output_projection": [dict(item) for item in BUILTIN_CMDB_OUTPUT_PROJECTION],
        "on_multiple": "first",
        "resolved_namespace": "cmdb",
        "namespace": "cmdb",
        "match_rules": [],
        "team": [],
        "is_active": True,
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def _install_cmdb_query(monkeypatch, hosts, region_name=REGION_NAME, region_error=None):
    host_by_uuid = {item["inst_uuid"]: item for item in hosts}

    def query_entity_by_uuids(inst_uuids, *, fields=None):
        return [host_by_uuid[item] for item in inst_uuids if item in host_by_uuid]

    def search_inst_batch(model_id, inst_uuids=None, inst_names=None):
        if model_id == "application":
            return {
                APP: {
                    "inst_uuid": APP,
                    "organization": [7],
                    "inst_name": "SAP总账系统:prd-非信创",
                    "_id": 2,
                }
            }
        return {item: host_by_uuid[item] for item in (inst_uuids or []) if item in host_by_uuid}

    monkeypatch.setattr(N.InstanceManage, "query_entity_by_uuids", query_entity_by_uuids)
    monkeypatch.setattr(N.InstanceManage, "search_inst_batch", search_inst_batch)
    monkeypatch.setattr(
        N.InstanceManage,
        "search_inst_by_monitor_ids",
        lambda monitor_ids: {monitor_id: [_host(monitor_id=monitor_id)] for monitor_id in monitor_ids},
    )
    client = Mock()
    if region_error is not None:
        client.cloud_region_list.side_effect = region_error
    else:
        client.cloud_region_list.return_value = [{"id": 2, "name": region_name}]
    monkeypatch.setattr("apps.rpc.node_mgmt.NodeMgmt", lambda *args, **kwargs: client)
    monkeypatch.setattr(
        "apps.alerts.enrichment.providers.cmdb.lookup_ci_context",
        lambda organization_ids, inst_uuids=None, **kwargs: {
            uid: [{"root_uuid": APP, "system_uuid": "", "ci_uuid": uid}] for uid in (inst_uuids or [])
        },
    )
    return client


def _render(alert, template):
    context = build_alert_context(alert, ["ops"], "assignment")
    return render_source(template, context, channel_type="enterprise_wechat_bot")


def test_u20_projection_keeps_cloud_id_and_display_name():
    records = [{"cloud": 2, "cloud_display": REGION_NAME, "ip_addr": "172.20.23.11"}]
    projection = [{"source": "cloud"}, {"source": "cloud_display"}]
    assert project(records, projection, "first") == {"cloud": 2, "cloud_display": REGION_NAME}


def test_u21_projection_does_not_auto_copy_display_name():
    records = [{"cloud": 2, "cloud_display": REGION_NAME}]
    assert project(records, [{"source": "cloud"}], "first") == {"cloud": 2}


def test_u22_missing_display_source_is_omitted():
    records = [{"cloud": 2}]
    assert project(records, [{"source": "cloud"}, {"source": "cloud_display"}], "first") == {"cloud": 2}


def test_u23_builtin_projection_includes_cloud_display():
    sources = [item["source"] for item in BUILTIN_CMDB_OUTPUT_PROJECTION]
    assert "cloud" in sources
    assert "cloud_display" in sources
    assert "owner" not in sources
    assert "business_system" not in sources
    assert "cloud_id_display" not in sources


@pytest.mark.django_db
def test_u24_init_creates_builtin_rule_with_cloud_display():
    init_enrichment_rules()
    rule = EnrichmentRule.objects.get(preset_key="builtin_cmdb_resource")
    assert {"source": "cloud_display"} in rule.output_projection


@pytest.mark.django_db
def test_u25_migration_appends_cloud_display_to_existing_builtin_rule():
    EnrichmentRule.objects.create(
        name="内置-CMDB资源丰富",
        preset_key="builtin_cmdb_resource",
        output_projection=[{"source": "ip_addr"}, {"source": "cloud"}],
    )
    add_cloud_display(apps, None)
    rule = EnrichmentRule.objects.get(preset_key="builtin_cmdb_resource")
    assert rule.output_projection == [{"source": "ip_addr"}, {"source": "cloud"}, {"source": "cloud_display"}]


@pytest.mark.django_db
def test_u26_migration_does_not_duplicate_cloud_display():
    EnrichmentRule.objects.create(
        name="内置-CMDB资源丰富",
        preset_key="builtin_cmdb_resource",
        output_projection=[{"source": "cloud"}, {"source": "cloud_display"}],
    )
    add_cloud_display(apps, None)
    add_cloud_display(apps, None)
    rule = EnrichmentRule.objects.get(preset_key="builtin_cmdb_resource")
    assert [item["source"] for item in rule.output_projection].count("cloud_display") == 1


@pytest.mark.django_db
def test_u27_migration_does_not_touch_custom_rules():
    custom = EnrichmentRule.objects.create(
        name="custom-cmdb",
        preset_key="",
        output_projection=[{"source": "cloud"}],
    )
    add_cloud_display(apps, None)
    custom.refresh_from_db()
    assert custom.output_projection == [{"source": "cloud"}]


@pytest.mark.django_db
def test_u28_init_does_not_overwrite_existing_builtin_fields():
    init_enrichment_rules()
    rule = EnrichmentRule.objects.get(preset_key="builtin_cmdb_resource")
    rule.is_active = False
    rule.output_projection = [{"source": "cloud"}]
    rule.save(update_fields=["is_active", "output_projection"])
    init_enrichment_rules()
    rule.refresh_from_db()
    assert rule.is_active is False
    assert rule.output_projection == [{"source": "cloud"}]


def test_u29_template_renders_cloud_display_name():
    alert = SimpleNamespace(enrichment={"cmdb": {"cloud": 2, "cloud_display": REGION_NAME}})
    result = _render(alert, "云区域：{{ enrichment.cmdb.cloud_display }}")
    assert result.value == "云区域：腾讯金融云"


def test_u30_template_still_renders_cloud_id_when_referenced():
    alert = SimpleNamespace(enrichment={"cmdb": {"cloud": 2, "cloud_display": REGION_NAME}})
    result = _render(alert, "云区域：{{ enrichment.cmdb.cloud }}")
    assert result.value == "云区域：2"


def test_u31_missing_cloud_display_uses_placeholder():
    alert = SimpleNamespace(enrichment={"cmdb": {"cloud": 2}})
    result = _render(alert, "云区域：{{ enrichment.cmdb.cloud_display }}")
    assert result.value == "云区域：—"
    assert result.missing_fields == ["enrichment.cmdb.cloud_display"]


def test_u32_event_template_renders_latest_cloud_display():
    result = render_source(
        "{{ events.latest.enrichment.cmdb.cloud_display }}",
        {"events": {"latest": {"enrichment": {"cmdb": {"cloud_display": REGION_NAME}}}}},
        channel_type="enterprise_wechat_bot",
    )
    assert result.value == REGION_NAME


def test_u33_fallback_content_lists_cloud_id_and_display(monkeypatch):
    alert = SimpleNamespace(
        title="CPU high",
        content="usage > 90%",
        enrichment={"cmdb": {"cloud": 2, "cloud_display": REGION_NAME}},
        format_created_at=lambda timezone: "2026-11-25 21:22:14",
    )
    monkeypatch.setattr(NotifyParamsFormat, "get_user_timezone", lambda self: None)
    content = NotifyParamsFormat(["ops"], [alert]).format_content()
    assert "enrichment.cmdb.cloud: 2" in content
    assert "enrichment.cmdb.cloud_display: 腾讯金融云" in content


def test_s1_screenshot_host_alert_enriches_and_renders_region_name(monkeypatch):
    _install_cmdb_query(monkeypatch, [_host()])
    event = _event()
    EnrichmentEngine(rules=[_builtin_rule()]).enrich_batch([event])
    merged = AlertBuilder._merge_enrichment([SimpleNamespace(enrichment=event["enrichment"])])
    alert = SimpleNamespace(
        title=event["title"],
        content="当前值94.98%",
        enrichment=merged,
        resource_name="prd-vsap-db1",
        item="cpu_usage_core",
    )
    body = _render(alert, "云区域：{{ enrichment.cmdb.cloud_display }}").value

    assert event["enrichment"]["cmdb"]["cloud"] == 2
    assert event["enrichment"]["cmdb"]["cloud_display"] == REGION_NAME
    assert merged["cmdb"]["cloud_display"] == REGION_NAME
    assert body == "云区域：腾讯金融云"


def test_s2_old_template_still_renders_numeric_cloud(monkeypatch):
    _install_cmdb_query(monkeypatch, [_host()])
    event = _event()
    EnrichmentEngine(rules=[_builtin_rule()]).enrich_batch([event])
    alert = SimpleNamespace(enrichment=event["enrichment"])
    assert _render(alert, "云区域：{{ enrichment.cmdb.cloud }}").value == "云区域：2"


def test_s3_alert_snapshot_json_contains_id_and_display_name(monkeypatch):
    _install_cmdb_query(monkeypatch, [_host()])
    event = _event()
    EnrichmentEngine(rules=[_builtin_rule()]).enrich_batch([event])
    payload = json.loads(json.dumps(event["enrichment"]))
    assert payload["cmdb"]["cloud"] == 2
    assert payload["cmdb"]["cloud_display"] == REGION_NAME


def test_s4_string_cloud_id_enriches_display_name(monkeypatch):
    _install_cmdb_query(monkeypatch, [_host(cloud="2")])
    event = _event()
    EnrichmentEngine(rules=[_builtin_rule()]).enrich_batch([event])
    alert = SimpleNamespace(enrichment=event["enrichment"])
    assert event["enrichment"]["cmdb"]["cloud"] == "2"
    assert event["enrichment"]["cmdb"]["cloud_display"] == REGION_NAME
    assert _render(alert, "云区域：{{ enrichment.cmdb.cloud_display }}").value == "云区域：腾讯金融云"


def test_s5_unknown_region_falls_back_to_id_and_still_renders(monkeypatch):
    _install_cmdb_query(monkeypatch, [_host(cloud=9)])
    event = _event()
    EnrichmentEngine(rules=[_builtin_rule()]).enrich_batch([event])
    alert = SimpleNamespace(enrichment=event["enrichment"])
    assert event["enrichment"]["cmdb"]["cloud_display"] == "9"
    assert _render(alert, "云区域：{{ enrichment.cmdb.cloud_display }}").value == "云区域：9"


def test_s6_region_list_failure_still_enriches_with_id_fallback(monkeypatch):
    _install_cmdb_query(monkeypatch, [_host()], region_error=RuntimeError("node down"))
    event = _event()
    EnrichmentEngine(rules=[_builtin_rule()]).enrich_batch([event])
    alert = SimpleNamespace(enrichment=event["enrichment"])
    assert event["enrichment"]["cmdb"]["cloud"] == 2
    assert event["enrichment"]["cmdb"]["cloud_display"] == "2"
    assert _render(alert, "云区域：{{ enrichment.cmdb.cloud_display }}").value == "云区域：2"


@patch("apps.alerts.enrichment.providers.cmdb.CMDB")
def test_s7_cmdb_query_failure_does_not_write_partial_display(mock_cmdb_cls):
    cmdb = MagicMock()
    mock_cmdb_cls.return_value = cmdb
    cmdb.search_instances_batch.side_effect = RuntimeError("cmdb down")
    event = _event()
    EnrichmentEngine(rules=[_builtin_rule()]).enrich_batch([event])
    alert = SimpleNamespace(enrichment=event.get("enrichment") or {})
    assert "cloud_display" not in str(event.get("enrichment"))
    rendered = _render(alert, "云区域：{{ enrichment.cmdb.cloud_display }}")
    assert rendered.value == "云区域：—"


def test_s8_custom_rule_projecting_only_cloud_keeps_id(monkeypatch):
    _install_cmdb_query(monkeypatch, [_host()])
    event = _event()
    rule = _builtin_rule(preset_key="", output_projection=[{"source": "cloud"}])
    EnrichmentEngine(rules=[rule]).enrich_batch([event])
    cmdb = event["enrichment"]["cmdb"]
    assert cmdb["cloud"] == 2
    assert "cloud_display" not in cmdb


def test_s9_custom_rule_can_project_cloud_display(monkeypatch):
    _install_cmdb_query(monkeypatch, [_host()])
    event = _event()
    rule = _builtin_rule(preset_key="", output_projection=[{"source": "cloud_display"}])
    EnrichmentEngine(rules=[rule]).enrich_batch([event])
    alert = SimpleNamespace(enrichment=event["enrichment"])
    assert event["enrichment"]["cmdb"]["cloud_display"] == REGION_NAME
    assert _render(alert, "{{ enrichment.cmdb.cloud_display }}").value == REGION_NAME


@pytest.mark.django_db
def test_s10_migrated_builtin_rule_enriches_new_events(monkeypatch):
    EnrichmentRule.objects.create(
        name="内置-CMDB资源丰富",
        preset_key="builtin_cmdb_resource",
        provider_type="cmdb",
        input_binding={"model_id": "resource_type", "inst_uuid": "cmdb_id"},
        output_projection=[{"source": "cloud"}],
        namespace="cmdb",
        is_active=True,
    )
    add_cloud_display(apps, None)
    rule = EnrichmentRule.objects.get(preset_key="builtin_cmdb_resource")
    _install_cmdb_query(monkeypatch, [_host()])
    event = _event()
    EnrichmentEngine(rules=[rule]).enrich_batch([event])
    assert event["enrichment"]["cmdb"]["cloud_display"] == REGION_NAME


@pytest.mark.django_db
def test_s11_historical_snapshot_is_not_backfilled():
    from apps.alerts.models.models import Alert

    stored = Alert.objects.create(
        alert_id="ALERT-HIST-CLOUD",
        level="0",
        title="cpu high",
        content="usage",
        fingerprint="fp-cloud-hist",
        enrichment={"cmdb": {"cloud": 2}},
    )
    add_cloud_display(apps, None)
    stored.refresh_from_db()
    alert = SimpleNamespace(enrichment=stored.enrichment)
    assert stored.enrichment == {"cmdb": {"cloud": 2}}
    assert _render(alert, "云区域：{{ enrichment.cmdb.cloud }}").value == "云区域：2"
    missing = _render(alert, "云区域：{{ enrichment.cmdb.cloud_display }}")
    assert missing.value == "云区域：—"


def test_s12_reminder_of_historical_alert_does_not_lookup_region_name(monkeypatch):
    client = Mock()
    monkeypatch.setattr("apps.rpc.node_mgmt.NodeMgmt", lambda *args, **kwargs: client)
    alert = SimpleNamespace(enrichment={"cmdb": {"cloud": 2}})
    reminder = render_source(
        "云区域：{{ enrichment.cmdb.cloud }}",
        build_alert_context(alert, ["ops"], "reminder"),
        channel_type="enterprise_wechat_bot",
    )
    recovery = render_source(
        "云区域：{{ enrichment.cmdb.cloud_display }}",
        build_alert_context(alert, ["ops"], "recovery"),
        channel_type="enterprise_wechat_bot",
    )
    assert reminder.value == "云区域：2"
    assert recovery.value == "云区域：—"
    client.cloud_region_list.assert_not_called()


def test_s13_renamed_region_applies_to_new_alerts_only(monkeypatch):
    _install_cmdb_query(monkeypatch, [_host()], region_name="腾讯金融云")
    old_event = _event()
    EnrichmentEngine(rules=[_builtin_rule()]).enrich_batch([old_event])
    _install_cmdb_query(monkeypatch, [_host()], region_name="金融云")
    new_event = _event()
    EnrichmentEngine(rules=[_builtin_rule()]).enrich_batch([new_event])
    assert old_event["enrichment"]["cmdb"]["cloud_display"] == "腾讯金融云"
    assert new_event["enrichment"]["cmdb"]["cloud_display"] == "金融云"


def test_s14_enrichment_cache_keeps_old_record_until_expiry(monkeypatch):
    monkeypatch.setattr(
        "apps.alerts.enrichment.providers.cmdb.lookup_ci_context",
        lambda organization_ids, inst_uuids=None, **kwargs: {},
    )
    cache = LocMemCache("cloud-display-enrichment", {})
    first = MagicMock()
    first.search_instances_batch.return_value = {HOST: {"inst_uuid": HOST, "cloud": 2}}
    second = MagicMock()
    second.search_instances_batch.return_value = {HOST: {"inst_uuid": HOST, "cloud": 2, "cloud_display": REGION_NAME}}
    rule = _builtin_rule()
    event_cached = _event()
    with patch("apps.alerts.enrichment.providers.cmdb.CMDB", return_value=first):
        EnrichmentEngine(rules=[rule], cache_backend=cache).enrich_batch([event_cached])
    event_hit = _event()
    with patch("apps.alerts.enrichment.providers.cmdb.CMDB", return_value=second):
        EnrichmentEngine(rules=[rule], cache_backend=cache).enrich_batch([event_hit])
    cache.clear()
    event_fresh = _event()
    with patch("apps.alerts.enrichment.providers.cmdb.CMDB", return_value=second):
        EnrichmentEngine(rules=[rule], cache_backend=cache).enrich_batch([event_fresh])

    assert "cloud_display" not in event_cached["enrichment"]["cmdb"]
    assert "cloud_display" not in event_hit["enrichment"]["cmdb"]
    assert event_fresh["enrichment"]["cmdb"]["cloud_display"] == REGION_NAME


def test_s15_builtin_projection_does_not_add_subnet_display_field():
    assert {"source": "cloud_id_display"} not in BUILTIN_CMDB_OUTPUT_PROJECTION


def test_s16_monitor_event_without_cloud_region_id_still_enriches_display(monkeypatch):
    _install_cmdb_query(monkeypatch, [_host()])
    event = _event(monitor_id="0001")
    event.pop("resource_id", None)
    EnrichmentEngine(rules=[_builtin_rule()]).enrich_batch([event])
    assert "cloud_region_id" not in event
    assert event["enrichment"]["cmdb"]["cloud_display"] == REGION_NAME


def test_s17_existing_ip_owner_and_service_fields_still_enrich(monkeypatch):
    _install_cmdb_query(monkeypatch, [_host()])
    event = _event()
    EnrichmentEngine(rules=[_builtin_rule()]).enrich_batch([event])
    cmdb = event["enrichment"]["cmdb"]
    assert cmdb["ip_addr"] == "172.20.23.11"
    assert cmdb["operator"] == "alice"
    assert event["service"] == "SAP总账系统:prd-非信创"
    assert cmdb["cloud_display"] == REGION_NAME


@pytest.mark.django_db
def test_s18_template_test_context_renders_display_name():
    alert = SimpleNamespace(
        alert_id="ALERT-1",
        title="cpu high",
        content="usage",
        level="0",
        status="unassigned",
        source_name="Prometheus",
        resource_id=HOST,
        resource_name="prd-vsap-db1",
        resource_type="host",
        item="cpu_usage_core",
        labels={},
        dimensions={},
        enrichment={"cmdb": {"cloud": 2, "cloud_display": REGION_NAME}},
        operator=[],
        owners=[],
        team=[7],
        created_at=None,
        first_event_time=None,
        last_event_time=None,
    )
    context = build_runtime_alert_context(alert, ["ops"], "test")
    production = render_source(
        "云区域：{{ enrichment.cmdb.cloud_display }}",
        build_alert_context(alert, ["ops"], "assignment"),
        channel_type="enterprise_wechat_bot",
    )
    tested = render_source(
        "云区域：{{ enrichment.cmdb.cloud_display }}",
        context,
        channel_type="enterprise_wechat_bot",
    )
    assert tested.value == production.value == "云区域：腾讯金融云"


def test_s19_untemplated_fallback_lists_display_name(monkeypatch):
    alert = SimpleNamespace(
        title="CPU high",
        content="usage > 90%",
        enrichment={"cmdb": {"cloud": 2, "cloud_display": REGION_NAME}},
        format_created_at=lambda timezone: "2026-11-25 21:22:14",
    )
    monkeypatch.setattr(NotifyParamsFormat, "get_user_timezone", lambda self: None)
    content = NotifyParamsFormat(["ops"], [alert]).format_content()
    assert "enrichment.cmdb.cloud_display: 腾讯金融云" in content


def test_s20_other_org_host_does_not_leak_region_name(monkeypatch):
    _install_cmdb_query(monkeypatch, [_host(organization=[9])])
    event = _event()
    EnrichmentEngine(rules=[_builtin_rule()]).enrich_batch([event])
    assert event.get("enrichment") in ({}, {"cmdb": {}}) or "cloud_display" not in str(event.get("enrichment"))
    assert REGION_NAME not in str(event.get("enrichment"))
