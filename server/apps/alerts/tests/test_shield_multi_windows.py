"""多窗口屏蔽策略的真实链路和场景验收。

时钟固定到场景时刻后，走屏蔽检查、列表当前结果和监控源补准入。
"""

import datetime
import json
from zoneinfo import ZoneInfo

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.alerts.common.shield import execute_shield_check_for_events
from apps.alerts.common.shield_replay import replay_settled_monitor_shields
from apps.alerts.common.source_adapter.constants import build_nats_source_config
from apps.alerts.constants.constants import EventAction, EventStatus, LevelType
from apps.alerts.models.alert_operator import AlertShield
from apps.alerts.models.alert_source import AlertSource
from apps.alerts.models.models import Event, Level
from apps.alerts.tasks.tasks import sync_shield
from apps.alerts.views.assignment_shield import AlertShieldModelViewSet

SHANGHAI = ZoneInfo("Asia/Shanghai")
WEEKEND = {"type": "week", "week_month": [6, 7], "start_time": "00:00:00", "end_time": "23:59:59"}
NATIONAL_DAY = {"type": "one", "start_time": "2026-10-01 00:00:00", "end_time": "2026-10-07 23:59:59"}
NEW_YEAR = {"type": "one", "start_time": "2026-01-01 00:00:00", "end_time": "2026-01-03 23:59:59"}
NON_TRADING = {"windows": [WEEKEND, NATIONAL_DAY, NEW_YEAR]}
GAP_WINDOWS = {
    "windows": [
        {"type": "one", "start_time": "2026-10-01 00:00:00", "end_time": "2026-10-03 23:59:59"},
        {"type": "one", "start_time": "2026-10-06 00:00:00", "end_time": "2026-10-07 23:59:59"},
    ]
}


def _at(text):
    return datetime.datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=SHANGHAI)


def _freeze(monkeypatch, moment):
    monkeypatch.setattr("apps.alerts.common.shield.timezone.now", lambda: moment)
    monkeypatch.setattr("apps.alerts.utils.shield_runtime.timezone.now", lambda: moment)
    monkeypatch.setattr("apps.alerts.common.shield_replay.timezone.now", lambda: moment)
    monkeypatch.setattr("apps.alerts.utils.shield_runtime.resolve_display_timezone", lambda usernames: "Asia/Shanghai")
    monkeypatch.setattr(
        "apps.alerts.notification_templates.timefmt.resolve_display_timezone",
        lambda usernames: "Asia/Shanghai",
    )


@pytest.fixture
def source(db):
    return AlertSource.objects.create(name="源1", source_id="shield-multi", source_type="restful", secret="x")


@pytest.fixture
def monitor_source(db):
    return AlertSource.objects.create(
        name="NATS",
        source_id="nats-multi",
        source_type="nats",
        secret="src-secret",
        config=build_nats_source_config(),
    )


@pytest.fixture
def levels(db):
    for level_id in (0, 1, 2, 3):
        Level.objects.create(
            level_id=level_id,
            level_name=f"L{level_id}",
            level_display_name=f"等级{level_id}",
            level_type=LevelType.EVENT,
        )


@pytest.fixture
def superuser(authenticated_user):
    authenticated_user.is_superuser = True
    return authenticated_user


def _event(source, event_id, title="cpu high", **over):
    defaults = dict(
        source=source,
        raw_data={},
        title=title,
        level="0",
        start_time=timezone.now(),
        event_id=event_id,
        status=EventStatus.RECEIVED,
    )
    defaults.update(over)
    return Event.objects.create(**defaults)


def _shield(name, suppression_time, **over):
    defaults = dict(
        name=name,
        match_type="all",
        match_rules=[],
        suppression_time=suppression_time,
        is_active=True,
        created_by="alice",
    )
    defaults.update(over)
    return AlertShield.objects.create(**defaults)


def _render(response):
    response.render()
    return json.loads(response.content)


def _call(superuser, method, path, action, data=None, **kwargs):
    factory = APIRequestFactory()
    request = getattr(factory, method)(path, data=data, format="json") if data is not None else getattr(factory, method)(path)
    force_authenticate(request, user=superuser)
    response = AlertShieldModelViewSet.as_view({method: action})(request, **kwargs)
    body = _render(response)
    return response, body


def _runtime(superuser, name):
    _, body = _call(superuser, "get", "/shield/", "list")
    items = body["data"]["items"] if isinstance(body["data"], dict) else body["data"]
    return {item["name"]: item for item in items}[name]["runtime_status"]


def _check(source, event_id, title="cpu high"):
    event = _event(source, event_id, title=title)
    execute_shield_check_for_events([event.event_id])
    event.refresh_from_db()
    return event


def _task_check(source, event_id, title="cpu high"):
    event = _event(source, event_id, title=title)
    sync_shield([event.event_id])
    event.refresh_from_db()
    return event


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("moment", "shielded", "runtime"),
    [
        ("2026-10-03 10:00:00", True, "shielding"),
        ("2026-10-05 10:00:00", True, "shielding"),
        ("2026-01-02 10:00:00", True, "shielding"),
        ("2026-10-12 10:00:00", False, "outside"),
        ("2026-10-08 10:00:00", False, "outside"),
    ],
)
def test_scenario_non_trading_days_in_one_strategy(source, superuser, monkeypatch, moment, shielded, runtime):
    _freeze(monkeypatch, _at(moment))
    _shield("非证券交易日", NON_TRADING)
    event = _check(source, f"E-{moment}")

    assert (event.status == EventStatus.SHIELD) is shielded
    assert _runtime(superuser, "非证券交易日") == runtime
    shield = AlertShield.objects.get(name="非证券交易日")
    _, detail = _call(superuser, "get", f"/shield/{shield.id}/", "retrieve", pk=str(shield.id))
    assert detail["data"]["runtime_status"] == runtime


@pytest.mark.django_db
def test_scenario_filter_still_requires_rule_match(source, superuser, monkeypatch):
    _shield(
        "非证券交易日过滤",
        NON_TRADING,
        match_type="filter",
        match_rules=[[{"key": "title", "operator": "contains", "value": "CPU"}]],
    )

    _freeze(monkeypatch, _at("2026-10-03 10:00:00"))
    cpu = _check(source, "E-cpu", title="CPU高")
    memory = _check(source, "E-mem", title="内存正常")
    assert cpu.status == EventStatus.SHIELD
    assert memory.status == EventStatus.RECEIVED
    assert _runtime(superuser, "非证券交易日过滤") == "shielding"

    _freeze(monkeypatch, _at("2026-10-12 10:00:00"))
    later = _check(source, "E-cpu-later", title="CPU高")
    assert later.status == EventStatus.RECEIVED
    assert _runtime(superuser, "非证券交易日过滤") == "outside"


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("moment", "shielded", "runtime"),
    [
        ("2026-09-30 23:59:59", False, "not_started"),
        ("2026-10-01 00:00:00", True, "shielding"),
        ("2026-10-04 12:00:00", False, "outside"),
        ("2026-10-06 00:00:00", True, "shielding"),
        ("2026-10-08 00:00:00", False, "expired"),
    ],
)
def test_scenario_gap_between_one_time_windows(source, superuser, monkeypatch, moment, shielded, runtime):
    _freeze(monkeypatch, _at(moment))
    _shield("两段单次", GAP_WINDOWS)
    event = _check(source, f"E-gap-{moment}")

    assert (event.status == EventStatus.SHIELD) is shielded
    assert _runtime(superuser, "两段单次") == runtime


@pytest.mark.django_db
def test_scenario_legacy_daily_window_still_shields(source, superuser, monkeypatch):
    _freeze(monkeypatch, _at("2026-10-12 10:00:00"))
    _shield("旧每天", {"type": "day", "start_time": "00:00:00", "end_time": "23:59:59"})
    event = _check(source, "E-legacy")

    assert event.status == EventStatus.SHIELD
    assert _runtime(superuser, "旧每天") == "shielding"


@pytest.mark.django_db
def test_scenario_disabled_does_not_shield_inside_window(source, superuser, monkeypatch):
    _freeze(monkeypatch, _at("2026-10-03 10:00:00"))
    shield = _shield("非证券交易日", NON_TRADING)
    first = _check(source, "E-before-off")
    assert first.status == EventStatus.SHIELD

    response, body = _call(
        superuser,
        "patch",
        f"/shield/{shield.id}/",
        "partial_update",
        data={"is_active": False},
        pk=str(shield.id),
    )
    assert response.status_code == status.HTTP_200_OK
    assert body["data"]["runtime_status"] == "disabled"

    later = _check(source, "E-after-off")
    assert later.status == EventStatus.RECEIVED
    assert _runtime(superuser, "非证券交易日") == "disabled"


@pytest.mark.django_db
def test_scenario_monitor_replay_waits_in_window_and_resumes_in_gap(levels, monitor_source, monkeypatch, settings):
    from apps.alerts.common import shield_replay

    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "shield-multi-replay",
        }
    }
    cache.close()
    cache.delete(shield_replay.CURSOR_KEY)
    cache.delete(shield_replay.SHIELD_SET_KEY)

    _shield("两段单次", GAP_WINDOWS)
    _freeze(monkeypatch, _at("2026-10-02 10:00:00"))
    created = Event.objects.create(
        source=monitor_source,
        push_source_id="lite-monitor",
        raw_data={
            "title": "cpu high",
            "level": "1",
            "external_id": "alert-gap",
            "action": EventAction.CREATED,
            "start_time": str(int(_at("2026-10-02 10:00:00").timestamp())),
            "push_source_id": "lite-monitor",
        },
        title="cpu high",
        level="1",
        start_time=_at("2026-10-02 10:00:00"),
        event_id="E-monitor-gap",
        external_id="alert-gap",
        action=EventAction.CREATED,
        status=EventStatus.RECEIVED,
        team=[1],
    )
    execute_shield_check_for_events([created.event_id])
    created.refresh_from_db()
    assert created.status == EventStatus.SHIELD

    other = _event(monitor_source, "E-other-source", push_source_id="k8s", status=EventStatus.SHIELD)

    _freeze(monkeypatch, _at("2026-10-03 23:59:59"))
    waiting = replay_settled_monitor_shields()
    created.refresh_from_db()
    assert waiting["replayed"] == 0
    assert created.status == EventStatus.SHIELD
    assert created.shield_settled_at is None

    _freeze(monkeypatch, _at("2026-10-04 12:00:00"))
    resumed = replay_settled_monitor_shields()
    created.refresh_from_db()
    other.refresh_from_db()
    assert resumed["replayed"] == 1
    assert created.shield_settled_at is not None
    assert Event.objects.filter(external_id="alert-gap", status=EventStatus.RECEIVED).exclude(pk=created.pk).exists()
    assert other.status == EventStatus.SHIELD
    assert other.shield_settled_at is None


@pytest.mark.django_db
def test_scenario_monitor_replay_waits_when_next_window_already_started(levels, monitor_source, monkeypatch, settings):
    from apps.alerts.common import shield_replay

    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "shield-multi-replay-next",
        }
    }
    cache.close()
    cache.delete(shield_replay.CURSOR_KEY)
    cache.delete(shield_replay.SHIELD_SET_KEY)

    _shield("两段单次", GAP_WINDOWS)
    _freeze(monkeypatch, _at("2026-10-02 10:00:00"))
    created = Event.objects.create(
        source=monitor_source,
        push_source_id="lite-monitor",
        raw_data={
            "title": "cpu high",
            "level": "1",
            "external_id": "alert-next",
            "action": EventAction.CREATED,
            "start_time": str(int(_at("2026-10-02 10:00:00").timestamp())),
            "push_source_id": "lite-monitor",
        },
        title="cpu high",
        level="1",
        start_time=_at("2026-10-02 10:00:00"),
        event_id="E-monitor-next",
        external_id="alert-next",
        action=EventAction.CREATED,
        status=EventStatus.SHIELD,
        team=[1],
    )

    _freeze(monkeypatch, _at("2026-10-06 00:00:00"))
    result = replay_settled_monitor_shields()
    created.refresh_from_db()
    assert result["replayed"] == 0
    assert created.status == EventStatus.SHIELD
    assert created.shield_settled_at is None


@pytest.mark.django_db
def test_scenario_other_strategy_still_shields_when_first_is_outside(source, superuser, monkeypatch):
    _freeze(monkeypatch, _at("2026-10-12 10:00:00"))
    _shield("策略A", NON_TRADING)
    _shield("策略B", {"type": "day", "start_time": "09:00:00", "end_time": "18:00:00"})
    event = _check(source, "E-or")

    _, body = _call(superuser, "get", "/shield/", "list")
    items = body["data"]["items"] if isinstance(body["data"], dict) else body["data"]
    listed = {item["name"]: item["runtime_status"] for item in items}

    assert listed["策略A"] == "outside"
    assert listed["策略B"] == "shielding"
    assert event.status == EventStatus.SHIELD


@pytest.mark.django_db
def test_scenario_page_payload_create_then_delete_new_year_window(source, superuser, monkeypatch):
    response, body = _call(
        superuser,
        "post",
        "/shield/",
        "create",
        data={
            "name": "非证券交易日",
            "match_type": "all",
            "match_rules": [],
            "suppression_time": NON_TRADING,
        },
    )
    assert response.status_code == status.HTTP_201_CREATED
    shield_id = body["data"]["id"]
    stored = AlertShield.objects.get(id=shield_id)
    assert stored.suppression_time["windows"] == [WEEKEND, NATIONAL_DAY, NEW_YEAR]

    _freeze(monkeypatch, _at("2026-10-05 10:00:00"))
    holiday = _check(source, "E-page-holiday")
    assert holiday.status == EventStatus.SHIELD

    update, updated = _call(
        superuser,
        "put",
        f"/shield/{shield_id}/",
        "update",
        data={
            "name": "非证券交易日",
            "match_type": "all",
            "match_rules": [],
            "suppression_time": {"windows": [WEEKEND, NATIONAL_DAY]},
        },
        pk=str(shield_id),
    )
    assert update.status_code == status.HTTP_200_OK
    stored.refresh_from_db()
    assert stored.suppression_time["windows"] == [WEEKEND, NATIONAL_DAY]

    _freeze(monkeypatch, _at("2026-01-02 10:00:00"))
    new_year = _check(source, "E-page-new-year")
    assert new_year.status == EventStatus.RECEIVED
    assert updated["data"]["suppression_time"]["windows"] == [WEEKEND, NATIONAL_DAY]


@pytest.mark.django_db
def test_internal_api_rejects_array_suppression_time(superuser):
    response, body = _call(
        superuser,
        "post",
        "/shield/",
        "create",
        data={
            "name": "数组时间",
            "match_type": "all",
            "match_rules": [],
            "suppression_time": [WEEKEND],
        },
    )
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert body["result"] is False
    assert not AlertShield.objects.filter(name="数组时间").exists()


LEGACY_EMPTY = {}
LEGACY_DAY = {"type": "day", "start_time": "09:00:00", "end_time": "18:00:00"}
LEGACY_WEEK = {"type": "week", "week_month": [1], "start_time": "00:00:00", "end_time": "23:59:59"}
LEGACY_MONTH = {"type": "month", "week_month": [12], "start_time": "00:00:00", "end_time": "23:59:59"}
LEGACY_ONCE = {"type": "one", "start_time": "2026-10-01 00:00:00", "end_time": "2026-10-07 23:59:59"}
LEGACY_DAY_ALL = {"type": "day", "start_time": "00:00:00", "end_time": "23:59:59"}


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("name", "window", "moment", "shielded", "runtime"),
    [
        ("旧空对象", LEGACY_EMPTY, "2026-10-12 10:00:00", True, "shielding"),
        ("旧每天白天", LEGACY_DAY, "2026-10-12 10:00:00", True, "shielding"),
        ("旧每天白天", LEGACY_DAY, "2026-10-12 20:00:00", False, "outside"),
        ("旧每周一", LEGACY_WEEK, "2026-10-12 10:00:00", True, "shielding"),
        ("旧每周一", LEGACY_WEEK, "2026-10-13 10:00:00", False, "outside"),
        ("旧每月12日", LEGACY_MONTH, "2026-10-12 10:00:00", True, "shielding"),
        ("旧每月12日", LEGACY_MONTH, "2026-10-13 10:00:00", False, "outside"),
        ("旧单次国庆", LEGACY_ONCE, "2026-10-05 10:00:00", True, "shielding"),
        ("旧单次国庆", LEGACY_ONCE, "2026-10-12 10:00:00", False, "expired"),
    ],
)
def test_scenario_legacy_shield_task_keeps_old_windows(source, superuser, monkeypatch, name, window, moment, shielded, runtime):
    _freeze(monkeypatch, _at(moment))
    shield = _shield(name, window)
    event = _task_check(source, f"E-{name}-{moment}")

    assert (event.status == EventStatus.SHIELD) is shielded
    assert _runtime(superuser, name) == runtime
    stored = AlertShield.objects.get(id=shield.id)
    assert stored.suppression_time == window
    assert "windows" not in stored.suppression_time
    _, detail = _call(superuser, "get", f"/shield/{shield.id}/", "retrieve", pk=str(shield.id))
    assert detail["data"]["suppression_time"] == window
    assert detail["data"]["runtime_status"] == runtime


@pytest.mark.django_db
def test_scenario_legacy_filter_shield_task_still_requires_rule_match(source, superuser, monkeypatch):
    _freeze(monkeypatch, _at("2026-10-12 10:00:00"))
    _shield(
        "旧过滤每天",
        LEGACY_DAY_ALL,
        match_type="filter",
        match_rules=[[{"key": "title", "operator": "contains", "value": "CPU"}]],
    )
    cpu = _task_check(source, "E-legacy-cpu", title="CPU高")
    memory = _task_check(source, "E-legacy-mem", title="内存正常")

    assert cpu.status == EventStatus.SHIELD
    assert memory.status == EventStatus.RECEIVED
    assert _runtime(superuser, "旧过滤每天") == "shielding"


@pytest.mark.django_db
def test_scenario_legacy_daily_still_shields_when_multi_window_is_outside(source, superuser, monkeypatch):
    _freeze(monkeypatch, _at("2026-10-12 10:00:00"))
    _shield("非证券交易日", NON_TRADING)
    _shield("旧每天白天", LEGACY_DAY)
    event = _task_check(source, "E-legacy-and-multi")

    _, body = _call(superuser, "get", "/shield/", "list")
    items = body["data"]["items"] if isinstance(body["data"], dict) else body["data"]
    listed = {item["name"]: item for item in items}

    assert listed["非证券交易日"]["runtime_status"] == "outside"
    assert listed["旧每天白天"]["runtime_status"] == "shielding"
    assert listed["旧每天白天"]["suppression_time"] == LEGACY_DAY
    assert event.status == EventStatus.SHIELD


@pytest.mark.django_db
def test_scenario_legacy_once_window_end_replays_monitor_event(levels, monitor_source, monkeypatch, settings):
    from apps.alerts.common import shield_replay

    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "shield-legacy-replay",
        }
    }
    cache.close()
    cache.delete(shield_replay.CURSOR_KEY)
    cache.delete(shield_replay.SHIELD_SET_KEY)

    _shield("旧单次国庆", LEGACY_ONCE)
    _freeze(monkeypatch, _at("2026-10-05 10:00:00"))
    created = Event.objects.create(
        source=monitor_source,
        push_source_id="lite-monitor",
        raw_data={
            "title": "cpu high",
            "level": "1",
            "external_id": "alert-legacy-once",
            "action": EventAction.CREATED,
            "start_time": str(int(_at("2026-10-05 10:00:00").timestamp())),
            "push_source_id": "lite-monitor",
        },
        title="cpu high",
        level="1",
        start_time=_at("2026-10-05 10:00:00"),
        event_id="E-legacy-once",
        external_id="alert-legacy-once",
        action=EventAction.CREATED,
        status=EventStatus.RECEIVED,
        team=[1],
    )
    sync_shield([created.event_id])
    created.refresh_from_db()
    assert created.status == EventStatus.SHIELD

    _freeze(monkeypatch, _at("2026-10-12 10:00:00"))
    resumed = replay_settled_monitor_shields()
    created.refresh_from_db()
    assert resumed["replayed"] == 1
    assert created.shield_settled_at is not None
    assert Event.objects.filter(external_id="alert-legacy-once", status=EventStatus.RECEIVED).exclude(pk=created.pk).exists()


@pytest.mark.django_db
def test_scenario_legacy_update_keeps_single_object(superuser):
    shield = _shield("旧每天全天", LEGACY_DAY_ALL)
    response, body = _call(
        superuser,
        "put",
        f"/shield/{shield.id}/",
        "update",
        data={
            "name": "旧每天全天",
            "match_type": "all",
            "match_rules": [],
            "suppression_time": LEGACY_DAY_ALL,
        },
        pk=str(shield.id),
    )
    shield.refresh_from_db()
    assert response.status_code == status.HTTP_200_OK
    assert body["data"]["suppression_time"] == LEGACY_DAY_ALL
    assert shield.suppression_time == LEGACY_DAY_ALL
    assert "windows" not in shield.suppression_time
