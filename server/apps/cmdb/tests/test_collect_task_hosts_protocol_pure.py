import pytest

from apps.cmdb.models.collect_model import CollectModels
from apps.cmdb.node_configs.ssh.host import HostNodeParams


def _host_task(host_count):
    instances = [{"ip_addr": f"10.0.{index // 256}.{index % 256}"} for index in range(1, host_count + 1)]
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


def _legacy_inline_headers(task):
    node_params = HostNodeParams(task)
    host_field, hosts = node_params.get_hosts()
    headers = dict(node_params.custom_headers())
    headers.pop("cmdbquery_task_hosts", None)
    headers[f"cmdb{host_field}"] = hosts
    return headers


@pytest.mark.unit
def test_old_producer_always_inlines_hosts_even_above_threshold():
    headers = _legacy_inline_headers(_host_task(400))

    assert "cmdbquery_task_hosts" not in headers
    assert headers["cmdbhosts"].count(",") == 399
    assert headers["cmdbcollect_task_id"] == "35"


@pytest.mark.unit
def test_new_producer_query_headers_keep_task_id_and_omit_host_list():
    headers = HostNodeParams(_host_task(400)).custom_headers()

    assert headers["cmdbquery_task_hosts"] == "1"
    assert "cmdbhosts" not in headers
    assert "cmdbhostname" not in headers
    assert "cmdbhost" not in headers
    assert headers["cmdbcollect_task_id"] == "35"


@pytest.mark.unit
def test_rollback_producer_small_task_headers_stay_compatible_with_old_consumer():
    headers = HostNodeParams(_host_task(2)).custom_headers()

    assert "cmdbquery_task_hosts" not in headers
    assert headers["cmdbhosts"] == "10.0.0.1,10.0.0.2"
    assert headers["cmdbcollect_task_id"] == "35"
