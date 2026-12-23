"""告警中心通用查询：告警和事件分开，时间上限和空结果。"""

from datetime import datetime, timedelta, timezone

import pytest

from apps.alerts.constants.constants import AlertsSourceTypes
from apps.alerts.models.alert_source import AlertSource
from apps.alerts.models.models import Alert, Event
from apps.alerts.services.generic_query import GenericQueryError, query_alert_center
from apps.alerts.services.generic_query_limits import ALERT_CENTER_LIST_MAX, DETAIL_PAGE_SIZE_MAX, RANGE_MAX_SECONDS, STAT_GROUP_MAX

pytestmark = pytest.mark.django_db

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _range(seconds):
    return [START.isoformat(), (START + timedelta(seconds=seconds)).isoformat()]


def _source():
    return AlertSource.objects.create(name="webhook", source_id="src-1", source_type=AlertsSourceTypes.WEBHOOK)


def _alert(alert_id, *, level="warning", created_at=None, title=None, content="content", resource_name=None):
    alert = Alert.objects.create(
        alert_id=alert_id,
        level=level,
        title=alert_id if title is None else title,
        content=content,
        resource_name=resource_name,
        fingerprint=alert_id,
        team=[1],
        source_name="webhook",
    )
    if created_at:
        Alert.objects.filter(pk=alert.pk).update(created_at=created_at)
    return alert


def _event(event_id, source, *, level="warning", start_time=None, title=None, description="", resource_name=None):
    return Event.objects.create(
        source=source,
        raw_data={},
        title=event_id if title is None else title,
        description=description,
        resource_name=resource_name,
        level=level,
        start_time=start_time or START + timedelta(hours=1),
        event_id=event_id,
        team=[1],
    )


def test_alert_and_event_queries_do_not_share_rows():
    source = _source()
    _alert("ALERT-1", created_at=START + timedelta(hours=2))
    _event("EVENT-1", source)
    day = _range(24 * 60 * 60)

    alerts = query_alert_center(
        Alert.objects.all(),
        query_object="alert",
        analysis_mode="detail",
        time_field="created_at",
        time_range=day,
        page=1,
        page_size=20,
    )
    events = query_alert_center(
        Event.objects.all(),
        query_object="event",
        analysis_mode="count",
        time_field="start_time",
        time_range=day,
    )

    assert [item["alert_id"] for item in alerts["items"]] == ["ALERT-1"]
    assert alerts["page"] == 1
    assert alerts["page_size"] == 20
    assert "event_id" not in alerts["items"][0]
    assert events["record_count"] == 1
    assert "query_object" not in events
    assert "aggregation" not in events


def test_alert_center_requires_time_and_rejects_ranges_over_90_days():
    _alert("ALERT-1", created_at=START + timedelta(days=1))
    with pytest.raises(GenericQueryError, match="时间范围不能为空"):
        query_alert_center(Alert.objects.all(), query_object="alert", analysis_mode="count", time_field="created_at")
    allowed = query_alert_center(
        Alert.objects.all(),
        query_object="alert",
        analysis_mode="count",
        time_field="created_at",
        time_range=_range(RANGE_MAX_SECONDS),
    )
    assert allowed["record_count"] == 1
    with pytest.raises(GenericQueryError, match="90"):
        query_alert_center(
            Alert.objects.all(),
            query_object="alert",
            analysis_mode="count",
            time_field="created_at",
            time_range=_range(RANGE_MAX_SECONDS + 1),
        )


def test_alert_center_rejects_group_and_order_the_mode_does_not_use():
    with pytest.raises(GenericQueryError, match="不支持分组、排序"):
        query_alert_center(
            None,
            query_object="alert",
            analysis_mode="count",
            group_by="level",
            order_by="created_at",
            order_dir="desc",
        )


def test_alert_center_distribution_uses_return_limit_and_rejects_page():
    day = _range(24 * 60 * 60)
    _alert("ALERT-1", created_at=START + timedelta(hours=1))
    _alert("ALERT-2", level="fatal", created_at=START + timedelta(hours=2))
    _alert("ALERT-3", created_at=START + timedelta(hours=3))
    limited = query_alert_center(
        Alert.objects.all(),
        query_object="alert",
        analysis_mode="distribution",
        time_field="created_at",
        time_range=day,
        group_by="level",
        page_size=1,
    )
    assert limited["items"] == [{"level": "预警", "record_count": 2}]
    assert "count" not in limited
    assert "page_size" not in limited
    with pytest.raises(GenericQueryError, match="不支持页码"):
        query_alert_center(
            Alert.objects.all(),
            query_object="alert",
            analysis_mode="distribution",
            time_field="created_at",
            time_range=day,
            group_by="level",
            page=2,
        )


def test_alert_center_detail_returns_all_rows_until_the_cap(monkeypatch):
    _alert("ALERT-1", created_at=START + timedelta(minutes=1))
    day = _range(3600)
    listed = query_alert_center(
        Alert.objects.all(),
        query_object="alert",
        analysis_mode="detail",
        time_field="created_at",
        time_range=day,
    )
    assert [item["alert_id"] for item in listed] == ["ALERT-1"]
    with pytest.raises(GenericQueryError, match="必须同时填写"):
        query_alert_center(
            Alert.objects.all(),
            query_object="alert",
            analysis_mode="detail",
            time_field="created_at",
            time_range=day,
            page=1,
        )
    monkeypatch.setattr("apps.alerts.services.generic_query.ALERT_CENTER_LIST_MAX", 0)
    with pytest.raises(GenericQueryError, match="告警超过 0 条"):
        query_alert_center(
            Alert.objects.all(),
            query_object="alert",
            analysis_mode="detail",
            time_field="created_at",
            time_range=day,
        )
    assert ALERT_CENTER_LIST_MAX == 500


def test_unpaged_alert_rows_stop_before_the_next_page_when_the_reply_budget_is_full(monkeypatch):
    from apps.alerts.services.generic_query import _collect_presented_batches

    monkeypatch.setattr("apps.alerts.services.generic_query.DETAIL_PAGE_SIZE_MAX", 1)
    monkeypatch.setattr("apps.core.utils.nats_reply_budget.NATS_REPLY_BODY_MAX_BYTES", 20)
    calls = []

    def fetch(offset, limit):
        calls.append((offset, limit))
        return [{"id": offset, "blob": "x" * 40}]

    with pytest.raises(GenericQueryError, match="结果超出单条消息上限，请缩小范围"):
        _collect_presented_batches(3, fetch)

    assert calls == [(0, 1)]


def test_alert_center_page_group_and_empty_results():
    with pytest.raises(GenericQueryError, match=str(DETAIL_PAGE_SIZE_MAX)):
        query_alert_center(
            Alert.objects.all(),
            query_object="alert",
            analysis_mode="detail",
            time_field="created_at",
            time_range=_range(3600),
            page=1,
            page_size=DETAIL_PAGE_SIZE_MAX + 1,
        )
    with pytest.raises(GenericQueryError, match="不支持分页"):
        query_alert_center(
            Alert.objects.all(),
            query_object="alert",
            analysis_mode="count",
            time_field="created_at",
            time_range=_range(3600),
            page=1,
        )
    empty = query_alert_center(
        Alert.objects.all(),
        query_object="alert",
        analysis_mode="detail",
        time_field="created_at",
        time_range=_range(3600),
        page=1,
        page_size=20,
    )
    zero = query_alert_center(
        Alert.objects.all(),
        query_object="alert",
        analysis_mode="count",
        time_field="created_at",
        time_range=_range(3600),
    )
    assert "status" not in empty
    assert empty["items"] == []
    assert "status" not in zero
    assert zero["record_count"] == 0
    assert "fields" not in zero

    for index in range(STAT_GROUP_MAX + 1):
        _alert(f"ALERT-{index}", level=f"L{index}", created_at=START + timedelta(minutes=1))
    with pytest.raises(GenericQueryError, match=str(STAT_GROUP_MAX)):
        query_alert_center(
            Alert.objects.all(),
            query_object="alert",
            analysis_mode="distribution",
            time_field="created_at",
            time_range=_range(24 * 60 * 60),
            group_by="level",
        )
    limited = query_alert_center(
        Alert.objects.all(),
        query_object="alert",
        analysis_mode="distribution",
        time_field="created_at",
        time_range=_range(24 * 60 * 60),
        group_by="level",
        page_size=10,
    )
    assert len(limited["items"]) == 10


def test_alert_source_filter_does_not_multiply_distribution_count():
    source = _source()
    other = AlertSource.objects.create(name="other", source_id="src-2", source_type=AlertsSourceTypes.WEBHOOK)
    alert = _alert("ALERT-1", created_at=START + timedelta(hours=1))
    first = _event("EVENT-1", source)
    second = _event("EVENT-2", source)
    outsider = _event("EVENT-3", other)
    alert.events.add(first, second, outsider)
    _alert("ALERT-2", level="fatal", created_at=START + timedelta(hours=2))
    day = _range(24 * 60 * 60)

    counted = query_alert_center(
        Alert.objects.all(),
        query_object="alert",
        analysis_mode="count",
        source="src-1",
        time_field="created_at",
        time_range=day,
    )
    grouped = query_alert_center(
        Alert.objects.all(),
        query_object="alert",
        analysis_mode="distribution",
        source="src-1",
        time_field="created_at",
        time_range=day,
        group_by="level",
    )

    assert counted["record_count"] == 1
    assert grouped["items"] == [{"level": "预警", "record_count": 1}]
    assert "fields" not in grouped


def test_status_options_follow_query_object():
    _alert("ALERT-1", created_at=START + timedelta(hours=1))
    day = _range(24 * 60 * 60)
    with pytest.raises(GenericQueryError, match="状态不受支持"):
        query_alert_center(
            Alert.objects.all(),
            query_object="alert",
            analysis_mode="count",
            status="received",
            time_field="created_at",
            time_range=day,
        )
    with pytest.raises(GenericQueryError, match="状态不受支持"):
        query_alert_center(
            Event.objects.all(),
            query_object="event",
            analysis_mode="count",
            status="unassigned",
            time_field="start_time",
            time_range=day,
        )


def test_event_queryset_follows_event_rules_and_is_empty_without_rules(monkeypatch):
    from apps.alerts.nats.generic_query import query_alert_center as handler
    from apps.alerts.nats.generic_query import query_alert_center_counts as count_handler

    source = _source()
    own = _event("EVENT-OWN", source)
    Event.objects.create(
        source=source,
        raw_data={},
        title="other-org",
        description="",
        level="warning",
        start_time=START + timedelta(hours=1),
        event_id="EVENT-OTHER",
        team=[2],
    )
    rules = {"team": [], "instance": []}

    def fake_rules(user, current_team, app_name, permission_key, include_children=False):
        assert app_name == "alerts"
        assert permission_key == "event"
        assert current_team == 1
        return rules

    monkeypatch.setattr("apps.alerts.nats.generic_query.get_permission_rules", fake_rules)
    user_info = {
        "user": "alice",
        "domain": "example.com",
        "team": 1,
        "permission": {"alarm": ["Integration-View"]},
    }
    day = _range(24 * 60 * 60)

    empty = count_handler(
        query_object="event",
        time_field="start_time",
        time_range=day,
        user_info=user_info,
    )
    assert empty["result"] is True
    assert empty["data"] == [{"record_count": 0}]

    rules = {"team": [1], "instance": []}
    scoped = handler(
        query_object="event",
        time_field="start_time",
        time_range=day,
        page=1,
        page_size=20,
        user_info=user_info,
    )
    assert [item["event_id"] for item in scoped["data"]["items"]] == ["EVENT-OWN"]

    rules = {"team": [], "instance": [{"id": own.id}]}
    by_instance = count_handler(
        query_object="event",
        time_field="start_time",
        time_range=day,
        user_info=user_info,
    )
    assert by_instance["data"] == [{"record_count": 1}]

    denied = count_handler(
        query_object="event",
        time_field="start_time",
        time_range=day,
        user_info={**user_info, "permission": {"alarm": ["Alarms-Edit"]}},
    )
    assert denied["result"] is False
    assert denied["message"] == "权限不足"

    allowed = count_handler(
        query_object="event",
        time_field="start_time",
        time_range=day,
        user_info={**user_info, "permission": {"alarm": ["Alarms-View"]}},
    )
    assert allowed["result"] is True
    assert allowed["data"] == [{"record_count": 1}]


def test_named_filters_are_and_and_source_name_follows_the_alert_source():
    source = _source()
    other = AlertSource.objects.create(name="other", source_id="src-2", source_type=AlertsSourceTypes.WEBHOOK)
    alert = _alert("ALERT-1", created_at=START + timedelta(hours=1))
    alert.source_name = "旧名称"
    alert.save(update_fields=["source_name"])
    alert.events.add(_event("EVENT-1", source), _event("EVENT-2", source), _event("EVENT-3", other))
    fatal = _alert("ALERT-2", level="fatal", created_at=START + timedelta(hours=2))
    day = _range(24 * 60 * 60)

    counted = query_alert_center(
        Alert.objects.all(),
        query_object="alert",
        analysis_mode="count",
        source="src-1",
        level="fatal",
        time_field="created_at",
        time_range=day,
    )
    grouped = query_alert_center(
        Alert.objects.all(),
        query_object="alert",
        analysis_mode="distribution",
        source="src-1",
        time_field="created_at",
        time_range=day,
        group_by="source_name",
    )
    detail = query_alert_center(
        Alert.objects.filter(pk=alert.pk),
        query_object="alert",
        analysis_mode="detail",
        time_field="created_at",
        time_range=day,
        page=1,
        page_size=20,
    )
    assert counted["record_count"] == 0
    assert grouped["items"] == [{"source_name": "other", "record_count": 1}]
    event_detail = query_alert_center(
        Event.objects.filter(event_id="EVENT-1"),
        query_object="event",
        analysis_mode="detail",
        time_field="start_time",
        time_range=day,
        page=1,
        page_size=20,
    )
    event_grouped = query_alert_center(
        Event.objects.all(),
        query_object="event",
        analysis_mode="distribution",
        time_field="start_time",
        time_range=day,
        group_by="source_name",
    )
    assert detail["items"][0]["source_name"] == "other"
    assert detail["items"][0]["level"] == "预警"
    assert detail["items"][0]["status"] == "未分派"
    assert "event_id" not in detail["items"][0]
    assert "fields" not in detail
    assert event_detail["items"][0]["source_id"] == "src-1"
    assert event_detail["items"][0]["source_name"] == "webhook"
    assert event_detail["items"][0]["level"] == "预警"
    assert "alert_id" not in event_detail["items"][0]
    assert {item["source_name"]: item["record_count"] for item in event_grouped["items"]} == {"webhook": 2, "other": 1}
    assert fatal.alert_id == "ALERT-2"


def test_text_keywords_match_name_object_and_content_and_stay_optional():
    day = _range(24 * 60 * 60)
    cpu = _alert(
        "ALERT-CPU",
        title="CPU使用率过高",
        content="主机负载持续升高",
        resource_name="web-01",
        created_at=START + timedelta(hours=1),
    )
    _alert(
        "ALERT-MEM",
        title="内存不足",
        content="可用内存过低",
        resource_name="db-01",
        created_at=START + timedelta(hours=2),
    )
    disk = _alert(
        "ALERT-DISK",
        title="磁盘空间不足",
        content="inode 即将用尽",
        resource_name="web-02",
        created_at=START + timedelta(hours=3),
    )
    base = dict(query_object="alert", time_field="created_at", time_range=day)

    untouched = query_alert_center(Alert.objects.all(), analysis_mode="count", **base)
    assert untouched["record_count"] == 3
    blank = query_alert_center(Alert.objects.all(), analysis_mode="count", title="  ", resource_name="", content=None, **base)
    assert blank["record_count"] == 3

    by_name = query_alert_center(Alert.objects.all(), analysis_mode="detail", title="cpu", page=1, page_size=20, **base)
    assert [item["alert_id"] for item in by_name["items"]] == [cpu.alert_id]
    by_object = query_alert_center(Alert.objects.all(), analysis_mode="count", resource_name="WEB", **base)
    assert by_object["record_count"] == 2
    by_content = query_alert_center(Alert.objects.all(), analysis_mode="detail", content="inode", **base)
    assert [item["alert_id"] for item in by_content] == [disk.alert_id]
    both = query_alert_center(
        Alert.objects.all(),
        analysis_mode="count",
        title="CPU",
        resource_name="web-01",
        content="负载",
        **base,
    )
    assert both["record_count"] == 1
    grouped = query_alert_center(
        Alert.objects.all(),
        analysis_mode="distribution",
        title="磁盘",
        group_by="level",
        **base,
    )
    assert grouped["items"] == [{"level": "预警", "record_count": 1}]

    with pytest.raises(GenericQueryError, match="告警名称必须是字符串"):
        query_alert_center(Alert.objects.all(), analysis_mode="count", title=["cpu"], **base)
    with pytest.raises(GenericQueryError, match="最长 200"):
        query_alert_center(Alert.objects.all(), analysis_mode="count", content="x" * 201, **base)


def test_event_content_keyword_matches_description():
    source = _source()
    day = _range(24 * 60 * 60)
    _event("EVENT-HIT", source, title="磁盘告警", resource_name="db-01", description="inode 用尽")
    _event("EVENT-MISS", source, title="CPU告警", resource_name="web-01", description="负载高")
    listed = query_alert_center(
        Event.objects.all(),
        query_object="event",
        analysis_mode="detail",
        content="inode",
        resource_name="db",
        time_field="start_time",
        time_range=day,
    )
    assert [item["event_id"] for item in listed] == ["EVENT-HIT"]


def test_handler_applies_text_keywords_and_keeps_callers_that_omit_them(monkeypatch):
    from apps.alerts.nats import generic_query as handler_module

    hit = _alert(
        "ALERT-HIT",
        title="CPU使用率过高",
        content="负载升高",
        resource_name="web-01",
        created_at=START + timedelta(hours=1),
    )
    _alert(
        "ALERT-MISS",
        title="内存不足",
        content="可用内存过低",
        resource_name="db-01",
        created_at=START + timedelta(hours=2),
    )
    monkeypatch.setattr(handler_module, "_get_authorized_alert_queryset", lambda user_info: (Alert.objects.all(), None))
    user = {"is_superuser": True, "team": 1}
    day = _range(24 * 60 * 60)
    plain = handler_module.query_alert_center_counts(
        query_object="alert",
        time_field="created_at",
        time_range=day,
        user_info=user,
    )
    named = handler_module.query_alert_center(
        query_object="alert",
        time_field="created_at",
        time_range=day,
        title="cpu",
        resource_name="WEB",
        content="负载",
        page=1,
        page_size=20,
        user_info=user,
        extra_param="ignored",
    )
    rejected = handler_module.query_alert_center_distribution(
        query_object="alert",
        time_field="created_at",
        time_range=day,
        group_by="level",
        title={"name": "cpu"},
        user_info=user,
    )
    assert plain["result"] is True
    assert plain["data"] == [{"record_count": 2}]
    assert named["result"] is True
    assert [item["alert_id"] for item in named["data"]["items"]] == [hit.alert_id]
    assert rejected["result"] is False
    assert rejected["message"] == "告警名称必须是字符串"


def test_handler_ignores_undeclared_filters():
    from apps.alerts.nats.generic_query import query_alert_center as handler

    result = handler(query_object="both", analysis_mode="detail", user_info={}, filters=[{"field": "level"}])
    assert result["result"] is False
    assert "告警或事件" in result["message"]


def test_split_handlers_keep_positional_binding_and_fixed_modes(monkeypatch):
    from apps.alerts.nats import generic_query as handler

    calls = []
    monkeypatch.setattr(handler, "_center_queryset", lambda query_object, user_info: (object(), query_object))
    monkeypatch.setattr(
        handler,
        "run_alert_center_query",
        lambda queryset, **kwargs: calls.append(kwargs) or {"record_count": 3},
    )
    positional = ["alert", None, None, None, None, None, None, None, None, None, None, None, None, None, None, {"team": 1}]
    counted = handler.query_alert_center_counts(*positional, mode="detail", obsolete_filter="ignored")
    assert counted["data"] == [{"record_count": 3}]
    assert calls[-1]["analysis_mode"] == "count"
    assert calls[-1]["query_object"] == "alert"
    assert handler.query_alert_center(*positional, mode="count")["data"] == {"record_count": 3}
    assert calls[-1]["analysis_mode"] == "detail"
    assert handler.query_alert_center_distribution("alert", group_by="level", mode="detail")["result"] is True
    assert calls[-1]["analysis_mode"] == "distribution"
    assert calls[-1]["group_by"] == "level"
    assert handler.query_alert_center_counts("alert", group_by="level", page=1)["message"] == "当前查询不支持分组"
    rejected = handler.query_alert_center_counts("alert", page=1)
    assert rejected["message"] == "计数不支持分页"
    assert handler.query_alert_center_counts("alert", order_by="level")["message"] == "当前查询不支持排序"
    assert handler.query_alert_center("alert", analysis_mode="count")["message"] == "当前查询不支持该参数"


def test_handler_rejects_unknown_query_object_and_keeps_extra_kwargs():
    from apps.alerts.nats.generic_query import query_alert_center as handler

    result = handler(query_object="both", analysis_mode="detail", user_info={}, extra_param="ignored")
    assert result["result"] is False
    assert "告警或事件" in result["message"]


def test_alert_level_must_be_a_known_choice():
    with pytest.raises(GenericQueryError, match="级别不受支持"):
        query_alert_center(
            Alert.objects.all(),
            query_object="alert",
            analysis_mode="count",
            level="unknown",
            time_field="created_at",
            time_range=_range(60),
        )


def test_handler_intersects_instance_grants_with_the_current_org(monkeypatch):
    from apps.alerts.nats import generic_query as handler_module

    inside = _alert("inside")
    outside = Alert.objects.create(
        alert_id="outside",
        level="warning",
        title="outside",
        content="content",
        fingerprint="outside",
        team=[9],
        source_name="webhook",
    )
    monkeypatch.setattr(handler_module, "_get_authorized_alert_queryset", lambda user_info: (Alert.objects.all(), None))
    result = handler_module.query_alert_center(
        query_object="alert",
        time_field="created_at",
        time_range=[(datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(), (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()],
        page=1,
        page_size=20,
        user_info={"team": 1, "include_children": False, "is_superuser": False, "group_tree": []},
    )
    assert result["result"] is True
    assert [item["alert_id"] for item in result["data"]["items"]] == [inside.alert_id]
    assert outside.alert_id not in [item["alert_id"] for item in result["data"]["items"]]


def test_source_options_only_include_sources_on_visible_alerts(monkeypatch):
    from apps.alerts.nats import generic_query as handler_module

    used = _source()
    AlertSource.objects.create(name="unused", source_id="src-unused", source_type=AlertsSourceTypes.WEBHOOK, is_active=True)
    alert = _alert("with-source")
    Event.objects.create(source=used, raw_data={}, title="event", level="warning", start_time=START, event_id="EVT-1")
    alert.events.add(Event.objects.get(event_id="EVT-1"))
    monkeypatch.setattr(handler_module, "_get_authorized_alert_queryset", lambda user_info: (Alert.objects.filter(pk=alert.pk), None))
    result = handler_module.list_alert_source_options(user_info={"team": 1, "include_children": False, "is_superuser": False, "group_tree": []})
    assert result["result"] is True
    assert result["data"] == [{"source_id": used.source_id, "name": used.name}]


def test_handler_translates_the_shared_permission_message():
    from apps.alerts.nats import generic_query as handler_module

    def denied(user_info):
        return None, {"result": False, "message": "Insufficient permissions"}

    handler_module._get_authorized_alert_queryset = denied
    try:
        result = handler_module.query_alert_center(query_object="alert", analysis_mode="count", user_info={"team": 1})
    finally:
        from apps.alerts.nats.nats import _get_authorized_alert_queryset

        handler_module._get_authorized_alert_queryset = _get_authorized_alert_queryset
    assert result["result"] is False
    assert result["message"] == "权限不足"


def test_alert_center_handlers_split_detail_count_and_distribution(monkeypatch):
    from apps.alerts.nats import generic_query as handler_module

    monkeypatch.setattr(handler_module, "_get_authorized_alert_queryset", lambda user_info: (Alert.objects.none(), None))
    user = {"is_superuser": True}
    retired = handler_module.query_alert_center(query_object="alert", analysis_mode="detail", user_info=user)
    assert retired["result"] is False
    assert "不支持该参数" in retired["message"]

    missing_group = handler_module.query_alert_center_distribution(query_object="alert", user_info=user)
    assert missing_group["result"] is False
    assert missing_group["message"] == "请选择分组"

    paged = handler_module.query_alert_center_counts(query_object="alert", page=1, page_size=20, user_info=user)
    assert paged["result"] is False
    assert paged["message"] == "计数不支持分页"
