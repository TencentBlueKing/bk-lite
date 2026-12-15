import pytest

from apps.monitor.models import MonitorInstance, MonitorObject
from apps.monitor.nats import monitor as nm
from apps.monitor.services.host_process_index import (
    HOST_PROCESS_DOT_LIMIT,
    HOST_PROCESS_HOST_ID_LIMIT,
    _prefix_for_host,
    list_processes_for_hosts,
    parse_host_monitor_ids,
)

HOST_ID = "('zone_os_10.0.0.1',)"
OTHER_HOST_ID = "('zone_os_10.0.0.2',)"


def test_prefix_for_host_one_tuple_repr_matches_process_storage_id():
    host_id = "('NmY1NjRiNTg1YTBk',)"
    process_id = "('NmY1NjRiNTg1YTBk', 'docker')"
    prefix = _prefix_for_host(host_id)
    assert prefix == "('NmY1NjRiNTg1YTBk',"
    assert process_id.startswith(prefix)
    assert not process_id.startswith(f"{host_id[:-1]},")


@pytest.mark.django_db
def test_list_processes_for_hosts_groups_by_host_and_skips_deleted():
    process_object = MonitorObject.objects.create(name="Process", level="derivative")
    MonitorInstance.objects.create(
        id="('zone_os_10.0.0.1', 'nginx')",
        name="nginx-host",
        monitor_object=process_object,
    )
    MonitorInstance.objects.create(
        id="('zone_os_10.0.0.1', 'java')",
        name="java-host",
        monitor_object=process_object,
    )
    MonitorInstance.objects.create(
        id="('zone_os_10.0.0.2', 'redis')",
        name="redis-host",
        monitor_object=process_object,
    )
    MonitorInstance.objects.create(
        id="('zone_os_10.0.0.1', 'gone')",
        name="gone",
        monitor_object=process_object,
        is_deleted=True,
    )
    MonitorInstance.objects.create(
        id="('zone_os_10.0.0.1', 'python')",
        name="python-inactive",
        monitor_object=process_object,
        is_active=False,
    )

    items = list_processes_for_hosts([HOST_ID, OTHER_HOST_ID, HOST_ID, ""])
    by_host = {item["monitor_id"]: item for item in items}

    assert [item["name"] for item in by_host[HOST_ID]["processes"]] == ["java", "nginx"]
    assert by_host[HOST_ID]["overflow"] == 0
    assert [item["name"] for item in by_host[OTHER_HOST_ID]["processes"]] == ["redis"]
    assert "gone" not in {item["name"] for item in by_host[HOST_ID]["processes"]}
    assert "python" not in {item["name"] for item in by_host[HOST_ID]["processes"]}


@pytest.mark.django_db
def test_list_processes_for_hosts_caps_dots_and_counts_overflow():
    process_object = MonitorObject.objects.create(name="Process", level="derivative")
    for index in range(HOST_PROCESS_DOT_LIMIT + 2):
        MonitorInstance.objects.create(
            id=f"('zone_os_10.0.0.1', 'p{index:02d}')",
            name=f"p{index:02d}",
            monitor_object=process_object,
        )

    items = list_processes_for_hosts([HOST_ID])

    assert len(items[0]["processes"]) == HOST_PROCESS_DOT_LIMIT - 1
    assert items[0]["overflow"] == 3
    assert items[0]["processes"][0]["name"] == "p00"
    assert items[0]["processes"][-1]["name"] == "p10"


@pytest.mark.django_db
def test_list_processes_for_hosts_keeps_twelve_without_overflow():
    process_object = MonitorObject.objects.create(name="Process", level="derivative")
    for index in range(HOST_PROCESS_DOT_LIMIT):
        MonitorInstance.objects.create(
            id=f"('zone_os_10.0.0.1', 'p{index:02d}')",
            name=f"p{index:02d}",
            monitor_object=process_object,
        )

    items = list_processes_for_hosts([HOST_ID])

    assert len(items[0]["processes"]) == HOST_PROCESS_DOT_LIMIT
    assert items[0]["overflow"] == 0


def test_parse_host_monitor_ids_rejects_string_and_over_limit():
    assert parse_host_monitor_ids(None) == []
    with pytest.raises(ValueError, match="必须是列表"):
        parse_host_monitor_ids(HOST_ID)
    with pytest.raises(ValueError, match="必须是列表"):
        parse_host_monitor_ids(1)
    with pytest.raises(ValueError, match="不能超过"):
        parse_host_monitor_ids(["h"] * (HOST_PROCESS_HOST_ID_LIMIT + 1))


def test_list_host_monitor_processes_requires_actor():
    out = nm.list_host_monitor_processes(host_monitor_ids=[HOST_ID], user_info=None)
    assert out["result"] is False
    assert out["message"] == "缺少用户或组织信息"


def test_list_host_monitor_processes_rejects_non_list(monkeypatch):
    monkeypatch.setattr(
        nm,
        "_get_nats_actor_scope",
        lambda user_info: (None, 1, False, frozenset({1}), False, None),
    )
    out = nm.list_host_monitor_processes(host_monitor_ids=HOST_ID, user_info={"user": "u", "team": 1})
    assert out["result"] is False
    assert "列表" in out["message"]


def test_list_host_monitor_processes_rejects_over_limit(monkeypatch):
    monkeypatch.setattr(
        nm,
        "_get_nats_actor_scope",
        lambda user_info: (None, 1, False, frozenset({1}), False, None),
    )
    out = nm.list_host_monitor_processes(
        host_monitor_ids=[HOST_ID] * (HOST_PROCESS_HOST_ID_LIMIT + 1),
        user_info={"user": "u", "team": 1},
    )
    assert out["result"] is False
    assert "不能超过" in out["message"]


@pytest.mark.django_db
def test_list_host_monitor_processes_drops_unauthorized_hosts(monkeypatch):
    process_object = MonitorObject.objects.create(name="Process", level="derivative")
    MonitorInstance.objects.create(
        id="('zone_os_10.0.0.1', 'nginx')",
        name="nginx-host",
        monitor_object=process_object,
    )
    MonitorInstance.objects.create(
        id="('zone_os_10.0.0.2', 'redis')",
        name="redis-host",
        monitor_object=process_object,
    )
    monkeypatch.setattr(
        nm,
        "_get_nats_actor_scope",
        lambda user_info: (None, 1, False, frozenset({1}), False, None),
    )
    monkeypatch.setattr(
        nm,
        "_get_authorized_monitor_instances",
        lambda *args, **kwargs: ({HOST_ID: object()}, None),
    )

    out = nm.list_host_monitor_processes(
        host_monitor_ids=[HOST_ID, OTHER_HOST_ID],
        user_info={"user": "u", "team": 1, "domain": "default"},
    )

    assert out["result"] is True
    by_host = {item["monitor_id"]: item for item in out["data"]["items"]}
    assert [item["name"] for item in by_host[HOST_ID]["processes"]] == ["nginx"]
    assert OTHER_HOST_ID not in by_host
