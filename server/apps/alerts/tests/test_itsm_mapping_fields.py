"""转工单快照补充等级中文名、起止时间和监控源，并按映射传给 ITSM。"""

import json
import uuid
from datetime import datetime
from datetime import timezone as dt_timezone
from unittest.mock import patch

import pytest
from django.utils import timezone

from apps.alerts.action.matcher import event_matches
from apps.alerts.action.payload import build_match_payload
from apps.alerts.aggregation.builder.alert_builder import AlertBuilder
from apps.alerts.aggregation.processor.instant_dispatcher import InstantAlertDispatcher, InstantStrategyCache
from apps.alerts.aggregation.recovery.timeout_checker import TimeoutChecker
from apps.alerts.constants.constants import AlarmStrategyType, EventAction, LevelType
from apps.alerts.itsm.config import ItsmError, form_data, validate_config
from apps.alerts.itsm.service import enqueue_creation, evaluate_creation, execute_creation, retry_creation
from apps.alerts.itsm.snapshot import capture_snapshot
from apps.alerts.models.alert_operator import AlarmStrategy
from apps.alerts.models.alert_source import AlertSource
from apps.alerts.models.itsm import AlertItsmTicket
from apps.alerts.models.models import Alert, Event, Level
from apps.alerts.models.outbox import AlertOutbox
from apps.alerts.notification_templates.timefmt import format_template_datetime
from apps.alerts.service.outbox import deliver_outbox_record
from apps.alerts.tests.test_itsm_client import create_calls, itsm_connection, response  # noqa: F401
from apps.alerts.tests.test_itsm_service import configure_itsm, prepare, rule  # noqa: F401

UTC_START = datetime(2026, 12, 24, 2, 0, tzinfo=dt_timezone.utc)
SHANGHAI_START = "2026-12-24 10:00:00"
UTC_CLOSE = datetime(2026, 12, 24, 4, 30, tzinfo=dt_timezone.utc)
SHANGHAI_CLOSE = "2026-12-24 12:30:00"
SUCCESS = {"result": True, "code": "20000", "data": {"id": "ticket-map-1"}}
NEW_FIELDS = ("level_name", "first_event_time", "closed_at")
FULL_BINDINGS = [
    {"name": "ticket__title", "from": "field", "value": "title"},
    {"name": "severity", "from": "field", "value": "level_name"},
    {"name": "started", "from": "field", "value": "first_event_time"},
    {"name": "ended", "from": "field", "value": "closed_at"},
    {"name": "sources", "from": "field", "value": "push_source_ids"},
]


def make_alert(**kwargs):
    values = {"alert_id": uuid.uuid4().hex, "title": "CPU 高负载", "content": "测试告警", "level": "1", "team": [1]}
    values.update(kwargs)
    return Alert.objects.create(**values)


def seed_levels(names=None):
    names = names or {0: "严重", 1: "错误", 2: "警告", 3: "提醒"}
    for level_id, display in names.items():
        Level.objects.update_or_create(
            level_id=level_id,
            level_type=LevelType.ALERT,
            defaults={"level_name": display, "level_display_name": display},
        )
    AlertBuilder._valid_alert_levels = None


def attach_event(alert_obj, *, name="Prometheus", push_source_id="k8s-prod"):
    source = AlertSource.objects.create(name=name, source_id=uuid.uuid4().hex, source_type="restful", secret="x")
    event = Event.objects.create(
        source=source,
        raw_data={},
        title=alert_obj.title,
        level=alert_obj.level,
        event_id=f"EVENT-{uuid.uuid4().hex}",
        push_source_id=push_source_id,
        start_time=timezone.now(),
        action=EventAction.CREATED,
    )
    alert_obj.events.add(event)
    return event


def itsm_config(bindings):
    return {
        "connection": "dev",
        "workflow_key": "workflow",
        "form_bindings": bindings,
        "close_alert_on_ticket_closed": False,
    }


def posted_form(http):
    calls = create_calls(http)
    assert calls
    return calls[-1].kwargs["json"]["form_data"]


def execute_with_form(link, body=None, status=200):
    payload = body or {"result": True, "code": "20000", "data": {"id": f"ticket-{uuid.uuid4().hex}"}}
    with patch("requests.Session.request", return_value=response(payload, status)) as http:
        execute_creation(link.current_execution_id)
        return posted_form(http) if status == 200 else http


def deliver_itsm(record_id):
    kind = AlertOutbox.objects.filter(pk=record_id).values_list("kind", flat=True).first()
    if kind in {"itsm_evaluate", "itsm_create", "itsm_sync"}:
        deliver_outbox_record(record_id)


@pytest.fixture
def mapped_alert():
    seed_levels()
    return make_alert(
        level="1",
        first_event_time=UTC_START,
        closed_at=None,
        push_source_ids=["k8s-prod"],
        source_name="Prometheus",
    )


@pytest.mark.django_db
def test_active_snapshot_includes_mapping_fields(mapped_alert):
    snapshot = capture_snapshot(mapped_alert)
    assert snapshot["level"] == "1"
    assert snapshot["level_name"] == "错误"
    assert snapshot["first_event_time"] == SHANGHAI_START
    assert snapshot["closed_at"] == ""
    assert snapshot["push_source_ids"] == ["k8s-prod"]


@pytest.mark.django_db
def test_level_stays_id_when_display_name_is_added(mapped_alert):
    mapped_alert.level = "0"
    mapped_alert.save(update_fields=["level"])
    snapshot = capture_snapshot(mapped_alert)
    assert snapshot["level"] == "0"
    assert snapshot["level_name"] == "严重"


@pytest.mark.django_db
@pytest.mark.parametrize("level,name", [("0", "严重"), ("1", "错误"), ("2", "警告"), ("3", "提醒")])
def test_builtin_level_names_come_from_level_table(level, name):
    seed_levels()
    snapshot = capture_snapshot(make_alert(level=level))
    assert snapshot["level"] == level
    assert snapshot["level_name"] == name


@pytest.mark.django_db
def test_renamed_level_display_is_used_in_new_snapshot():
    seed_levels({0: "紧急"})
    snapshot = capture_snapshot(make_alert(level="0"))
    assert snapshot["level"] == "0"
    assert snapshot["level_name"] == "紧急"


@pytest.mark.django_db
def test_missing_level_falls_back_to_raw_id():
    seed_levels({0: "严重"})
    snapshot = capture_snapshot(make_alert(level="9"))
    assert snapshot["level"] == "9"
    assert snapshot["level_name"] == "9"


@pytest.mark.django_db
def test_start_time_is_formatted_in_shanghai(mapped_alert):
    assert capture_snapshot(mapped_alert)["first_event_time"] == SHANGHAI_START


@pytest.mark.django_db
def test_missing_start_time_is_empty_string():
    seed_levels()
    assert capture_snapshot(make_alert(first_event_time=None))["first_event_time"] == ""


@pytest.mark.django_db
def test_open_alert_end_time_is_empty_string(mapped_alert):
    assert capture_snapshot(mapped_alert)["closed_at"] == ""


@pytest.mark.django_db
def test_closed_alert_end_time_is_formatted(mapped_alert):
    mapped_alert.closed_at = UTC_CLOSE
    mapped_alert.save(update_fields=["closed_at"])
    assert capture_snapshot(mapped_alert)["closed_at"] == SHANGHAI_CLOSE


@pytest.mark.django_db
def test_snapshot_times_are_json_serializable_strings(mapped_alert):
    mapped_alert.closed_at = UTC_CLOSE
    mapped_alert.save(update_fields=["closed_at"])
    snapshot = capture_snapshot(mapped_alert)
    assert isinstance(snapshot["first_event_time"], str)
    assert isinstance(snapshot["closed_at"], str)
    json.dumps(snapshot)


@pytest.mark.django_db
def test_push_source_ids_stay_sorted_unique_list():
    seed_levels()
    snapshot = capture_snapshot(make_alert(push_source_ids=["k8s-prod", "lite-monitor"]))
    assert snapshot["push_source_ids"] == ["k8s-prod", "lite-monitor"]


@pytest.mark.django_db
def test_missing_push_source_ids_become_empty_list():
    seed_levels()
    created = make_alert()
    Alert.objects.filter(pk=created.pk).update(push_source_ids=[])
    created.refresh_from_db()
    assert capture_snapshot(created)["push_source_ids"] == []


@pytest.mark.django_db
def test_multiple_push_source_ids_are_kept_as_list():
    seed_levels()
    snapshot = capture_snapshot(make_alert(push_source_ids=["k8s-prod", "lite-monitor"]))
    assert snapshot["push_source_ids"] == ["k8s-prod", "lite-monitor"]
    assert not isinstance(snapshot["push_source_ids"], str)


@pytest.mark.django_db
def test_existing_snapshot_fields_keep_current_values(mapped_alert):
    attach_event(mapped_alert, name="Prometheus")
    snapshot = capture_snapshot(mapped_alert)
    assert snapshot["title"] == "CPU 高负载"
    assert snapshot["content"] == "测试告警"
    assert snapshot["status"] == mapped_alert.status
    assert snapshot["source_name"] == "Prometheus"
    assert snapshot["source_names"] == ["Prometheus"]


@pytest.mark.django_db
def test_validate_config_accepts_new_mapping_fields(setup_itsm):
    validate_config(itsm_config(FULL_BINDINGS), [1])


@pytest.mark.django_db
def test_validate_config_still_accepts_level_id(setup_itsm):
    validate_config(
        itsm_config([{"name": "ticket__title", "from": "field", "value": "title"}, {"name": "level", "from": "field", "value": "level"}]), [1]
    )


@pytest.mark.django_db
def test_validate_config_rejects_unknown_field(setup_itsm):
    with pytest.raises(ItsmError, match="请选择允许传递的告警字段"):
        validate_config(
            itsm_config([{"name": "ticket__title", "from": "field", "value": "title"}, {"name": "x", "from": "field", "value": "not_a_field"}]), [1]
        )


@pytest.mark.django_db
def test_form_data_returns_mapped_severity_times_and_sources(mapped_alert):
    mapped_alert.closed_at = UTC_CLOSE
    mapped_alert.save(update_fields=["closed_at"])
    snapshot = capture_snapshot(mapped_alert)
    assert form_data(itsm_config(FULL_BINDINGS), snapshot) == {
        "ticket__title": "CPU 高负载",
        "severity": "错误",
        "started": SHANGHAI_START,
        "ended": SHANGHAI_CLOSE,
        "sources": ["k8s-prod"],
    }


@pytest.mark.django_db
def test_form_data_allows_empty_end_time(mapped_alert):
    snapshot = capture_snapshot(mapped_alert)
    fields = form_data(itsm_config(FULL_BINDINGS), snapshot)
    assert fields["ended"] == ""


@pytest.mark.django_db
def test_form_data_keeps_push_source_ids_as_list(mapped_alert):
    mapped_alert.push_source_ids = ["k8s-prod", "lite-monitor"]
    mapped_alert.save(update_fields=["push_source_ids"])
    fields = form_data(itsm_config(FULL_BINDINGS), capture_snapshot(mapped_alert))
    assert fields["sources"] == ["k8s-prod", "lite-monitor"]


@pytest.mark.django_db
def test_unmapped_new_fields_are_absent_from_form_data(mapped_alert):
    fields = form_data(itsm_config([{"name": "ticket__title", "from": "field", "value": "title"}]), capture_snapshot(mapped_alert))
    assert fields == {"ticket__title": "CPU 高负载"}
    for key in (*NEW_FIELDS, "push_source_ids"):
        assert key not in fields


@pytest.mark.django_db
def test_title_only_rule_form_data_is_unchanged(mapped_alert):
    snapshot = capture_snapshot(mapped_alert)
    assert form_data(itsm_config([{"name": "ticket__title", "from": "field", "value": "title"}]), snapshot) == {"ticket__title": snapshot["title"]}


@pytest.mark.django_db
def test_job_payload_does_not_gain_itsm_derived_fields(mapped_alert):
    payload = build_match_payload(mapped_alert)
    for key in NEW_FIELDS:
        assert key not in payload
    assert payload["level"] == "1"
    assert payload["push_source_ids"] == ["k8s-prod"]


@pytest.mark.django_db
def test_itsm_rule_still_matches_level_id(setup_itsm):
    seed_levels()
    matched = make_alert(level="1")
    missed = make_alert(level="0")
    rule(match_rules=[[{"key": "level", "operator": "any_of", "value": ["1"]}]])
    snapshot = capture_snapshot(matched)
    assert snapshot["level_name"] == "错误"
    assert event_matches(snapshot, [[{"key": "level", "operator": "any_of", "value": ["1"]}]])
    assert enqueue_creation(matched) is not None
    assert enqueue_creation(missed) is None


@pytest.mark.django_db(transaction=True)
def test_instant_alert_posts_mapped_severity_times_and_sources(setup_itsm):
    seed_levels()
    InstantStrategyCache.cache_clear()
    AlarmStrategy.objects.create(
        name="即时转工单",
        strategy_type=AlarmStrategyType.INSTANT,
        is_active=True,
        team=[1],
        dispatch_team=[1],
        match_rules=[[{"key": "title", "operator": "contains", "value": "即时"}]],
        params={"alert_template": {"title": "{title}", "description": "即时告警"}},
    )
    rule(action_config=itsm_config(FULL_BINDINGS), match_rules=[[{"key": "title", "operator": "contains", "value": "即时"}]])
    source = AlertSource.objects.create(name="即时源", source_id="itsm-map-instant", source_type="restful", secret="x")
    event = Event.objects.create(
        source=source,
        raw_data={},
        title="即时映射事件",
        description="推送事件",
        level="1",
        event_id="EVENT-ITSM-MAP-INSTANT",
        push_source_id="restful",
        start_time=timezone.now(),
        action=EventAction.CREATED,
    )
    captured = {}

    def remote(method, url, **kwargs):
        if method == "POST":
            captured["form"] = kwargs["json"]["form_data"]
        return response(SUCCESS)

    with patch("apps.alerts.tasks.deliver_alert_outbox.delay", side_effect=deliver_itsm), patch("requests.Session.request", side_effect=remote):
        InstantAlertDispatcher.dispatch([[event]])
    created = Alert.objects.get(title="即时映射事件")
    assert captured["form"]["severity"] == "错误"
    assert captured["form"]["started"] == format_template_datetime(created.first_event_time, "Asia/Shanghai")
    assert captured["form"]["ended"] == ""
    assert captured["form"]["sources"] == ["restful"]


@pytest.mark.django_db
def test_aggregated_alert_posts_formatted_first_event_time(setup_itsm):
    seed_levels()
    strategy = AlarmStrategy.objects.create(name="聚合转工单", dispatch_team=[1], team=[1], params={"window_size": 10})
    rule(action_config=itsm_config(FULL_BINDINGS), match_rules=[[{"key": "title", "operator": "eq", "value": "聚合映射告警"}]])
    source = AlertSource.objects.create(name="聚合源", source_id="itsm-map-agg", source_type="restful", secret="x")
    event = Event.objects.create(
        source=source,
        raw_data={},
        title="聚合映射告警",
        level="1",
        event_id="EVENT-ITSM-MAP-AGG",
        push_source_id="k8s-prod",
        start_time=UTC_START,
        action=EventAction.CREATED,
    )
    created = AlertBuilder._create_new_alert(
        {
            "fingerprint": "itsm-map-agg",
            "alert_level": "1",
            "alert_title": "聚合映射告警",
            "alert_description": "聚合内容",
            "first_event_time": UTC_START,
            "last_event_time": UTC_START,
        },
        strategy,
        [[event.pk]],
        "resource_id",
    )
    record = AlertOutbox.objects.get(kind="itsm_evaluate", payload__alert_pk=created.pk)
    evaluate_creation(record.pk)
    link = AlertItsmTicket.objects.get(alert=created)
    form = execute_with_form(link)
    created.refresh_from_db()
    assert form["started"] == format_template_datetime(created.first_event_time, "Asia/Shanghai")
    assert form["started"] == SHANGHAI_START
    assert form["ended"] == ""
    assert form["sources"] == ["k8s-prod"]


@pytest.mark.django_db
def test_open_alert_ticket_posts_empty_end_time(setup_itsm, mapped_alert):
    rule(action_config=itsm_config(FULL_BINDINGS))
    form = execute_with_form(prepare(mapped_alert))
    assert form["ended"] == ""


@pytest.mark.django_db
def test_single_monitor_source_posts_one_item_list(setup_itsm, mapped_alert):
    rule(action_config=itsm_config(FULL_BINDINGS))
    form = execute_with_form(prepare(mapped_alert))
    assert form["sources"] == ["k8s-prod"]


@pytest.mark.django_db
def test_aggregated_alert_posts_all_monitor_sources(setup_itsm):
    seed_levels()
    strategy = AlarmStrategy.objects.create(name="多监控源转工单", dispatch_team=[1], team=[1], params={"window_size": 10})
    rule(action_config=itsm_config(FULL_BINDINGS), match_rules=[[{"key": "title", "operator": "eq", "value": "多源聚合告警"}]])
    source = AlertSource.objects.create(name="多源", source_id="itsm-map-multi", source_type="restful", secret="x")
    first = Event.objects.create(
        source=source,
        raw_data={},
        title="多源聚合告警",
        level="1",
        event_id="EVENT-ITSM-MAP-MULTI-1",
        push_source_id="lite-monitor",
        start_time=UTC_START,
        action=EventAction.CREATED,
    )
    second = Event.objects.create(
        source=source,
        raw_data={},
        title="多源聚合告警",
        level="1",
        event_id="EVENT-ITSM-MAP-MULTI-2",
        push_source_id="k8s-prod",
        start_time=UTC_START,
        action=EventAction.CREATED,
    )
    created = AlertBuilder._create_new_alert(
        {
            "fingerprint": "itsm-map-multi",
            "alert_level": "1",
            "alert_title": "多源聚合告警",
            "alert_description": "多源",
            "first_event_time": UTC_START,
            "last_event_time": UTC_START,
        },
        strategy,
        [[first.pk, second.pk]],
        "resource_id",
    )
    record = AlertOutbox.objects.get(kind="itsm_evaluate", payload__alert_pk=created.pk)
    snapshot = record.payload["snapshot"]
    evaluate_creation(record.pk)
    form = execute_with_form(AlertItsmTicket.objects.get(alert=created))
    created.refresh_from_db()
    assert created.push_source_ids == ["k8s-prod", "lite-monitor"]
    assert form["sources"] == snapshot["push_source_ids"] == created.push_source_ids


@pytest.mark.django_db
def test_title_and_content_rule_does_not_post_new_fields(setup_itsm, mapped_alert):
    rule(
        action_config=itsm_config(
            [
                {"name": "ticket__title", "from": "field", "value": "title"},
                {"name": "content", "from": "field", "value": "content"},
            ]
        )
    )
    form = execute_with_form(prepare(mapped_alert))
    assert form == {"ticket__title": "CPU 高负载", "content": "测试告警"}


@pytest.mark.django_db
def test_custom_itsm_fields_receive_mapped_alert_values(setup_itsm, mapped_alert):
    mapped_alert.push_source_ids = ["k8s-prod", "lite-monitor"]
    mapped_alert.save(update_fields=["push_source_ids"])
    rule(
        action_config=itsm_config(
            [
                {"name": "ticket__title", "from": "field", "value": "title"},
                {"name": "richText_reason", "from": "field", "value": "level_name"},
                {"name": "extra_info", "from": "field", "value": "push_source_ids"},
            ]
        )
    )
    form = execute_with_form(prepare(mapped_alert))
    assert form["richText_reason"] == "错误"
    assert form["extra_info"] == ["k8s-prod", "lite-monitor"]


@pytest.mark.django_db
def test_level_id_match_still_creates_ticket_after_level_name_is_snapshotted(setup_itsm):
    seed_levels()
    matched = make_alert(level="1", first_event_time=UTC_START, push_source_ids=["k8s-prod"])
    missed = make_alert(level="0", first_event_time=UTC_START, push_source_ids=["k8s-prod"])
    rule(action_config=itsm_config(FULL_BINDINGS), match_rules=[[{"key": "level", "operator": "any_of", "value": ["1"]}]])
    form = execute_with_form(prepare(matched))
    assert form["severity"] == "错误"
    assert enqueue_creation(missed) is None
    assert not AlertItsmTicket.objects.filter(alert=missed).exists()


@pytest.mark.django_db
def test_close_after_auto_create_does_not_refresh_end_time_on_retry(setup_itsm, mapped_alert):
    created_rule = rule(action_config=itsm_config(FULL_BINDINGS))
    link = prepare(mapped_alert)
    execute_with_form(link, {"result": False, "code": "40000"}, 400)
    mapped_alert.closed_at = UTC_CLOSE
    mapped_alert.save(update_fields=["closed_at"])
    retried, created = retry_creation(mapped_alert.pk, created_rule.pk, "alice", "retry-close", [1])
    assert created
    form = execute_with_form(AlertItsmTicket.objects.get(pk=link.pk))
    assert retried.input_snapshot["payload"]["closed_at"] == ""
    assert form["ended"] == ""


@pytest.mark.django_db
def test_failed_retry_reuses_frozen_mapping_values(setup_itsm, mapped_alert):
    created_rule = rule(action_config=itsm_config(FULL_BINDINGS))
    link = prepare(mapped_alert)
    execute_with_form(link, {"result": False, "code": "40000"}, 400)
    mapped_alert.closed_at = UTC_CLOSE
    mapped_alert.level = "0"
    mapped_alert.save(update_fields=["closed_at", "level"])
    Level.objects.filter(level_type=LevelType.ALERT, level_id=1).update(level_display_name="紧急后")
    retried, created = retry_creation(mapped_alert.pk, created_rule.pk, "alice", "retry-frozen", [1])
    assert created
    form = execute_with_form(AlertItsmTicket.objects.get(alert=mapped_alert))
    assert retried.input_snapshot["payload"]["level_name"] == "错误"
    assert form["severity"] == "错误"
    assert form["ended"] == ""
    assert form["started"] == SHANGHAI_START
    assert form["sources"] == ["k8s-prod"]


@pytest.mark.django_db
def test_observing_session_enqueues_new_fields_only_after_confirm(setup_itsm):
    seed_levels()
    observing = make_alert(
        is_session_alert=True,
        session_status="observing",
        session_end_time=timezone.now(),
        first_event_time=UTC_START,
        push_source_ids=["k8s-prod"],
        level="1",
    )
    rule(action_config=itsm_config(FULL_BINDINGS))
    assert enqueue_creation(observing) is None
    TimeoutChecker._confirm_session_alert(observing)
    record = AlertOutbox.objects.get(kind="itsm_evaluate", payload__alert_pk=observing.pk)
    snapshot = record.payload["snapshot"]
    assert snapshot["level_name"] == "错误"
    assert snapshot["first_event_time"] == SHANGHAI_START
    assert snapshot["closed_at"] == ""
    assert snapshot["push_source_ids"] == ["k8s-prod"]


@pytest.mark.django_db
def test_queued_ticket_keeps_frozen_level_name(setup_itsm, mapped_alert):
    rule(action_config=itsm_config(FULL_BINDINGS))
    record = enqueue_creation(mapped_alert)
    Level.objects.filter(level_type=LevelType.ALERT, level_id=1).update(level_display_name="紧急")
    evaluate_creation(record.pk)
    form = execute_with_form(AlertItsmTicket.objects.get(alert=mapped_alert))
    assert record.payload["snapshot"]["level_name"] == "错误"
    assert form["severity"] == "错误"


@pytest.mark.django_db
def test_two_teams_post_their_own_snapshot_fields(setup_itsm):
    seed_levels()
    setup_itsm["teams"] = [1, 2]
    first = make_alert(level="1", first_event_time=UTC_START, push_source_ids=["k8s-prod"], title="团队一告警")
    second = Alert.objects.create(
        alert_id=uuid.uuid4().hex,
        title="团队二告警",
        content="测试告警",
        level="0",
        team=[2],
        first_event_time=UTC_CLOSE,
        push_source_ids=["lite-monitor"],
    )
    rule(name="团队一规则", team=[1], action_config=itsm_config(FULL_BINDINGS), match_rules=[[{"key": "title", "operator": "eq", "value": "团队一告警"}]])
    rule(name="团队二规则", team=[2], action_config=itsm_config(FULL_BINDINGS), match_rules=[[{"key": "title", "operator": "eq", "value": "团队二告警"}]])
    first_form = execute_with_form(prepare(first))
    second_form = execute_with_form(prepare(second))
    assert first_form["ticket__title"] == "团队一告警"
    assert first_form["severity"] == "错误"
    assert first_form["started"] == SHANGHAI_START
    assert first_form["sources"] == ["k8s-prod"]
    assert second_form["ticket__title"] == "团队二告警"
    assert second_form["severity"] == "严重"
    assert second_form["started"] == SHANGHAI_CLOSE
    assert second_form["sources"] == ["lite-monitor"]
