import pytest

from apps.monitor.models import MonitorInstance, MonitorObject
from apps.monitor.services.host_process_index import HOST_PROCESS_DOT_LIMIT, _prefix_for_host, list_processes_for_hosts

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

    assert len(items[0]["processes"]) == HOST_PROCESS_DOT_LIMIT
    assert items[0]["overflow"] == 2
    assert items[0]["processes"][0]["name"] == "p00"
