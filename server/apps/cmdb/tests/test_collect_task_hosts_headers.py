import pytest

from apps.cmdb.models.collect_model import CollectModels
from apps.cmdb.node_configs.cloud.vmware import VmwareNodeParams
from apps.cmdb.node_configs.ssh.host import HostNodeParams


def _host_task(host_count, ip_fmt="10.0.{}.{}", start=1):
    instances = []
    for index in range(host_count):
        octet = start + index
        instances.append({"ip_addr": ip_fmt.format(octet // 256, octet % 256)})
    return CollectModels(
        id=35,
        name="host-task",
        task_type="host",
        model_id="host",
        driver_type="job",
        cycle_value_type="cycle",
        credential=[{"username": "admin", "password": "secret", "port": 22}],
        timeout=60,
        params={},
        instances=instances,
        ip_range="",
        access_point=[{"id": "node-1", "ip": "192.0.2.10"}],
    )


@pytest.mark.unit
def test_small_host_task_keeps_inline_hosts_header():
    headers = HostNodeParams(_host_task(100)).custom_headers()

    assert headers["cmdbhosts"].count(",") == 99
    assert "cmdbquery_task_hosts" not in headers
    assert headers["cmdbcollect_task_id"] == "35"


@pytest.mark.unit
def test_host_task_at_count_threshold_sets_query_flag_without_host_list():
    headers = HostNodeParams(_host_task(400)).custom_headers()

    assert headers["cmdbquery_task_hosts"] == "1"
    assert "cmdbhosts" not in headers
    assert headers["cmdbcollect_task_id"] == "35"


@pytest.mark.unit
def test_host_task_below_count_threshold_stays_inline():
    headers = HostNodeParams(_host_task(399)).custom_headers()

    assert "cmdbquery_task_hosts" not in headers
    assert headers["cmdbhosts"].count(",") == 398


@pytest.mark.unit
def test_long_host_tokens_switch_to_query_before_count_threshold():
    task = _host_task(0)
    task.instances = [{"ip_addr": f"very-long-hostname-{index:03d}.example.internal"} for index in range(250)]

    headers = HostNodeParams(task).custom_headers()

    assert headers["cmdbquery_task_hosts"] == "1"
    assert "cmdbhosts" not in headers


@pytest.mark.unit
def test_vmware_query_flag_omits_hostname_list():
    task = CollectModels(
        id=6,
        name="vmware-task",
        task_type="vm",
        model_id="vmware_vc",
        driver_type="protocol",
        cycle_value_type="cycle",
        credential={"username": "vc", "password": "secret", "port": 443, "ssl": False},
        timeout=60,
        params={},
        instances=[{"ip_addr": f"192.168.{index // 256}.{index % 256}"} for index in range(400)],
        ip_range="",
        access_point=[{"id": "node-1", "ip": "192.0.2.10"}],
    )

    headers = VmwareNodeParams(task).custom_headers()

    assert headers["cmdbquery_task_hosts"] == "1"
    assert "cmdbhostname" not in headers
    assert "cmdbhosts" not in headers


@pytest.mark.unit
def test_empty_host_list_stays_inline():
    headers = HostNodeParams(_host_task(0)).custom_headers()

    assert "cmdbquery_task_hosts" not in headers
    assert headers["cmdbhosts"] == ""
