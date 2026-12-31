import logging
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from apps.cmdb.nats.nats import cmdb_get_collect_task_hosts
from apps.core.exceptions.base_app_exception import BaseAppException


def _host_task():
    return SimpleNamespace(
        id=35,
        model_id="host",
        driver_type="job",
        decrypt_credentials=[{"username": "admin", "password": "secret", "port": 22}],
        timeout=60,
        params={},
        instances=[{"ip_addr": "10.0.0.1"}, {"ip_addr": "10.0.0.2"}],
        ip_range="",
        access_point=[{"id": "node-1", "ip": "192.0.2.10"}],
        task_type="host",
    )


@pytest.mark.unit
def test_collect_task_hosts_handler_returns_host_field_and_hosts(monkeypatch):
    queryset = MagicMock()
    queryset.first.return_value = _host_task()
    monkeypatch.setattr("apps.cmdb.models.collect_model.CollectModels.objects.filter", lambda **kwargs: queryset)

    result = cmdb_get_collect_task_hosts({"collect_task_id": 35})
    string_id_result = cmdb_get_collect_task_hosts({"collect_task_id": "35"})

    assert result == {"host_field": "hosts", "hosts": "10.0.0.1,10.0.0.2"}
    assert string_id_result == result
    assert "password" not in result
    assert "secret" not in str(result)


@pytest.mark.unit
def test_collect_task_hosts_handler_rejects_missing_task(monkeypatch):
    queryset = MagicMock()
    queryset.first.return_value = None
    monkeypatch.setattr("apps.cmdb.models.collect_model.CollectModels.objects.filter", lambda **kwargs: queryset)

    with pytest.raises(BaseAppException, match="not_found"):
        cmdb_get_collect_task_hosts({"collect_task_id": 99})


@pytest.mark.unit
def test_collect_task_hosts_handler_rejects_invalid_payload():
    with pytest.raises(BaseAppException, match="invalid"):
        cmdb_get_collect_task_hosts("bad")


@pytest.mark.unit
def test_collect_task_hosts_handler_logs_failure_without_host_list(monkeypatch, caplog):
    sentinel_hosts = "10.9.8.7,10.9.8.8"
    queryset = MagicMock()
    queryset.first.return_value = _host_task()
    monkeypatch.setattr("apps.cmdb.models.collect_model.CollectModels.objects.filter", lambda **kwargs: queryset)

    def boom(*args, **kwargs):
        raise RuntimeError(sentinel_hosts)

    monkeypatch.setattr("apps.cmdb.node_configs.config_factory.NodeParamsFactory.get_node_params", boom)

    with caplog.at_level(logging.WARNING, logger="cmdb"):
        with pytest.raises(BaseAppException, match="hosts_unavailable"):
            cmdb_get_collect_task_hosts({"collect_task_id": 35})

    records = [record for record in caplog.records if record.msg.startswith("event=collect_task_hosts_lookup_failed")]
    assert len(records) == 1
    assert records[0].msg == "event=collect_task_hosts_lookup_failed collect_task_id=%s failed_stage=build_hosts error_type=%s"
    assert records[0].args == (35, "RuntimeError")
    assert records[0].getMessage() == "event=collect_task_hosts_lookup_failed collect_task_id=35 failed_stage=build_hosts error_type=RuntimeError"
    assert sentinel_hosts not in caplog.text


@pytest.mark.unit
@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"collect_task_id": None},
        {"collect_task_id": "abc"},
        {"collect_task_id": True},
        {"collect_task_id": False},
        {"collect_task_id": 1.9},
        {"collect_task_id": 0},
        {"collect_task_id": -1},
        {"collect_task_id": "0"},
        {"collect_task_id": "-1"},
        {"collect_task_id": "1.9"},
        {"collect_task_id": float("inf")},
    ],
)
def test_collect_task_hosts_handler_rejects_invalid_task_id(payload):
    with pytest.raises(BaseAppException, match="invalid"):
        cmdb_get_collect_task_hosts(payload)


@pytest.mark.unit
def test_collect_task_hosts_handler_returns_vmware_hostname(monkeypatch):
    task = SimpleNamespace(
        id=6,
        model_id="vmware_vc",
        driver_type="protocol",
        decrypt_credentials={"username": "vc", "password": "secret", "port": 443, "ssl": False},
        timeout=60,
        params={},
        instances=[{"ip_addr": "192.168.1.10"}, {"ip_addr": "192.168.1.11"}],
        ip_range="",
        access_point=[{"id": "node-1", "ip": "192.0.2.10"}],
        task_type="vm",
    )
    queryset = MagicMock()
    queryset.first.return_value = task
    monkeypatch.setattr("apps.cmdb.models.collect_model.CollectModels.objects.filter", lambda **kwargs: queryset)

    result = cmdb_get_collect_task_hosts({"collect_task_id": 6})

    assert result == {"host_field": "hostname", "hosts": "192.168.1.10,192.168.1.11"}
    assert "password" not in result


@pytest.mark.unit
def test_collect_task_hosts_handler_rejects_invalid_host_field(monkeypatch):
    queryset = MagicMock()
    queryset.first.return_value = _host_task()
    monkeypatch.setattr("apps.cmdb.models.collect_model.CollectModels.objects.filter", lambda **kwargs: queryset)

    class BadNodeParams:
        def get_hosts(self):
            return "ip_addr", "10.0.0.1"

    monkeypatch.setattr(
        "apps.cmdb.node_configs.config_factory.NodeParamsFactory.get_node_params",
        lambda *args, **kwargs: BadNodeParams(),
    )

    with pytest.raises(BaseAppException, match="invalid_host_field"):
        cmdb_get_collect_task_hosts({"collect_task_id": 35})


@pytest.mark.unit
def test_collect_task_hosts_handler_duplicate_lookup_returns_same_hosts(monkeypatch):
    queryset = MagicMock()
    queryset.first.return_value = _host_task()
    monkeypatch.setattr("apps.cmdb.models.collect_model.CollectModels.objects.filter", lambda **kwargs: queryset)

    first = cmdb_get_collect_task_hosts({"collect_task_id": 35})
    second = cmdb_get_collect_task_hosts({"collect_task_id": 35})

    assert first == second == {"host_field": "hosts", "hosts": "10.0.0.1,10.0.0.2"}


@pytest.mark.unit
def test_collect_task_hosts_handler_returns_cloud_host(monkeypatch):
    task = SimpleNamespace(
        id=9,
        model_id="volcengine_account",
        driver_type="protocol",
        decrypt_credentials={"accessKey": "ak", "accessSecret": "sk", "regions": {"resource_id": "cn-beijing"}},
        timeout=60,
        params={"host": "open.volcengineapi.com"},
        instances=[],
        ip_range="",
        access_point=[{"id": "node-1", "ip": "192.0.2.10"}],
        task_type="cloud",
    )
    queryset = MagicMock()
    queryset.first.return_value = task
    monkeypatch.setattr("apps.cmdb.models.collect_model.CollectModels.objects.filter", lambda **kwargs: queryset)

    result = cmdb_get_collect_task_hosts({"collect_task_id": 9})

    assert result == {"host_field": "host", "hosts": "open.volcengineapi.com"}
    assert "sk" not in str(result)
