import pytest

from apps.monitor.filters.monitor_alert import MonitorAlertFilter
from apps.monitor.models import MonitorAlert, MonitorInstance, MonitorObject
from apps.monitor.services.host_process_index import HOST_PROCESS_DOT_LIMIT, process_instance_ids_for_host

HOST_ID = "('zone_os_10.0.0.1',)"
OTHER_HOST_ID = "('zone_os_10.0.0.2',)"


def _alert(instance_id):
    return MonitorAlert.objects.create(
        monitor_instance_id=instance_id,
        level="warning",
        status="new",
        alert_type="alert",
    )


@pytest.mark.django_db
def test_process_host_alert_filter_keeps_visible_processes_on_that_host():
    process_object = MonitorObject.objects.create(name="Process", level="derivative")
    host_object = MonitorObject.objects.create(name="Host", level="base")
    MonitorInstance.objects.create(
        id="('zone_os_10.0.0.1', 'nginx')",
        name="nginx",
        monitor_object=process_object,
    )
    MonitorInstance.objects.create(
        id="('zone_os_10.0.0.2', 'redis')",
        name="redis",
        monitor_object=process_object,
    )
    MonitorInstance.objects.create(
        id="('zone_os_10.0.0.1', 'python')",
        name="python",
        monitor_object=process_object,
        is_active=False,
    )
    MonitorInstance.objects.create(
        id="('zone_os_10.0.0.1', 'gone')",
        name="gone",
        monitor_object=process_object,
        is_deleted=True,
    )
    MonitorInstance.objects.create(id=HOST_ID, name="host", monitor_object=host_object)
    nginx = _alert("('zone_os_10.0.0.1', 'nginx')")
    _alert("('zone_os_10.0.0.2', 'redis')")
    _alert("('zone_os_10.0.0.1', 'python')")
    _alert("('zone_os_10.0.0.1', 'gone')")
    _alert(HOST_ID)

    matched = MonitorAlertFilter({"process_host_id": HOST_ID}, queryset=MonitorAlert.objects.all()).qs

    assert list(matched.values_list("id", flat=True)) == [nginx.id]


@pytest.mark.django_db
def test_process_host_alert_filter_unknown_host_is_empty_not_everything():
    _alert(HOST_ID)

    matched = MonitorAlertFilter(
        {"process_host_id": "('missing',)"},
        queryset=MonitorAlert.objects.all(),
    ).qs

    assert list(matched) == []


@pytest.mark.django_db
def test_process_instance_ids_include_processes_past_the_dot_window():
    process_object = MonitorObject.objects.create(name="Process", level="derivative")
    for index in range(HOST_PROCESS_DOT_LIMIT + 2):
        MonitorInstance.objects.create(
            id=f"('zone_os_10.0.0.1', 'p{index:02d}')",
            name=f"p{index:02d}",
            monitor_object=process_object,
        )

    ids = process_instance_ids_for_host(HOST_ID)

    assert len(ids) == HOST_PROCESS_DOT_LIMIT + 2
    assert f"('zone_os_10.0.0.1', 'p{HOST_PROCESS_DOT_LIMIT + 1:02d}')" in ids
    assert process_instance_ids_for_host("") == []
    assert process_instance_ids_for_host(OTHER_HOST_ID) == []
