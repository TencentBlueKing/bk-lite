"""探测关闭和存储登出日志：稳定模板、独立参数、哨兵不泄露。"""

from __future__ import annotations

import logging

import pytest
from core.collection.contracts import AccessProbeStatus

SENTINEL_PASSWORD = "must-not-be-logged-probe"


@pytest.mark.asyncio
async def test_network_config_probe_close_failure_logs_template_without_secret(monkeypatch, caplog):
    import plugins.inputs.network_config_file.network_config_file_info as module
    from plugins.inputs.network_config_file.network_config_file_info import NetworkConfigFileInfo

    class CloseFails:
        async def open(self):
            return None

        async def close(self):
            raise RuntimeError(f"close failed password={SENTINEL_PASSWORD}")

    test_logger = logging.getLogger("test.stargazer.network_config_probe_close")
    monkeypatch.setattr(module, "logger", test_logger)
    monkeypatch.setattr(module, "AsyncScrapli", lambda **kwargs: CloseFails())
    plugin = NetworkConfigFileInfo(
        {
            "host": "10.0.0.21",
            "username": "netops",
            "password": SENTINEL_PASSWORD,
            "device_type": "cisco_ios",
            "protocol_version": "2",
            "collect_task_id": "collect-21",
            "target_instance_uuid": "123e4567-e89b-42d3-a456-426614174000",
        }
    )

    with caplog.at_level(logging.DEBUG, logger=test_logger.name):
        result = await plugin.probe()

    assert result.status == AccessProbeStatus.READY
    records = [record for record in caplog.records if "event=network_config_probe_close_failed" in record.getMessage()]
    assert len(records) == 1
    message = records[0].getMessage()
    assert records[0].msg == "event=network_config_probe_close_failed task_id=%s failed_stage=probe_close error_type=%s"
    assert records[0].args == ("collect-21", "RuntimeError")
    assert "failed_stage=probe_close" in message
    assert "error_type=RuntimeError" in message
    assert SENTINEL_PASSWORD not in message
    joined = "\n".join(record.getMessage() for record in caplog.records)
    assert SENTINEL_PASSWORD not in joined


@pytest.mark.asyncio
async def test_pure_array_logout_failure_logs_template_without_secret(monkeypatch, caplog):
    from enterprise.plugins.inputs.pure_array import pure_array_info as module
    from enterprise.plugins.inputs.pure_array.pure_array_info import PureArrayManager

    test_logger = logging.getLogger("test.stargazer.pure_array_logout")
    monkeypatch.setattr(module, "logger", test_logger)
    manager = PureArrayManager(
        {
            "host": "10.0.0.30",
            "username": "admin",
            "password": SENTINEL_PASSWORD,
            "collection_task_id": "collect-30",
            "verify_tls": True,
        }
    )

    async def fake_login():
        return None

    async def fake_logout():
        raise RuntimeError(f"logout failed password={SENTINEL_PASSWORD}")

    manager._login = fake_login
    manager._logout = fake_logout

    with caplog.at_level(logging.WARNING, logger=test_logger.name):
        result = await manager.probe()

    assert result.status == AccessProbeStatus.READY
    records = [record for record in caplog.records if "event=pure_array_logout_ignored" in record.getMessage()]
    assert len(records) == 1
    message = records[0].getMessage()
    assert records[0].msg == "event=pure_array_logout_ignored task_id=%s failed_stage=logout error_type=%s"
    assert records[0].args == ("collect-30", "RuntimeError")
    assert SENTINEL_PASSWORD not in message


@pytest.mark.asyncio
async def test_hds_vsp_logout_failure_logs_template_without_secret(monkeypatch, caplog):
    from enterprise.plugins.inputs.hds_vsp import hds_vsp_info as module
    from enterprise.plugins.inputs.hds_vsp.hds_vsp_info import HdsVspManager

    test_logger = logging.getLogger("test.stargazer.hds_vsp_logout")
    monkeypatch.setattr(module, "logger", test_logger)
    manager = HdsVspManager(
        {
            "host": "10.0.0.34",
            "username": "admin",
            "password": SENTINEL_PASSWORD,
            "collection_task_id": "collect-34",
            "verify_tls": True,
        }
    )

    async def fake_fetch_list(*_args, **_kwargs):
        return [{"storageDeviceId": "storage-1"}]

    async def fake_login(device_id):
        assert device_id == "storage-1"

    async def fake_logout(device_id):
        raise RuntimeError(f"logout failed password={SENTINEL_PASSWORD}")

    manager._fetch_list = fake_fetch_list
    manager._login = fake_login
    manager._logout = fake_logout

    with caplog.at_level(logging.WARNING, logger=test_logger.name):
        result = await manager.probe()

    assert result.status == AccessProbeStatus.READY
    records = [record for record in caplog.records if "event=hds_vsp_logout_ignored" in record.getMessage()]
    assert len(records) == 1
    message = records[0].getMessage()
    assert records[0].msg == "event=hds_vsp_logout_ignored task_id=%s failed_stage=logout error_type=%s"
    assert records[0].args == ("collect-34", "RuntimeError")
    assert SENTINEL_PASSWORD not in message
