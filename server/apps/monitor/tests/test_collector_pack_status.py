"""监控插件采集器包状态：HTTP 契约与 NATS 映射。"""

import pytest

from apps.monitor.models import MonitorPlugin
from apps.monitor.services.collector_pack_status import CollectorPackStatusService

pytestmark = pytest.mark.django_db

BASE = "/api/v1/monitor"


@pytest.fixture(autouse=True)
def disable_license_guard(settings):
    """HTTP 测试绕过企业版许可证守卫，只验证包状态契约。"""
    settings.LICENSE_MGMT_ENABLED = False


def _plugin(**kwargs):
    defaults = {
        "name": kwargs.pop("name", "Oracle"),
        "collect_type": "exporter",
        "collector": "Oracle-Exporter",
    }
    defaults.update(kwargs)
    return MonitorPlugin.objects.create(**defaults)


def _patch_nats(mocker, items=None, side_effect=None):
    node_cls = mocker.patch("apps.monitor.services.collector_pack_status.NodeMgmt")
    rpc = node_cls.return_value.get_collector_pack_status
    if side_effect is not None:
        rpc.side_effect = side_effect
    else:
        rpc.return_value = items
    return node_cls


class TestCollectorPackStatusService:
    def test_non_exporter_skips_nats(self, mocker):
        plugin = _plugin(name="Host", collect_type="host", collector="Telegraf")
        node_cls = _patch_nats(mocker, items=[])

        data = CollectorPackStatusService.get_status(plugin)

        assert data == {
            "applicable": False,
            "status": "not_applicable",
            "collector": "Telegraf",
            "imported_package_version": "",
        }
        node_cls.assert_not_called()

    def test_exporter_collect_type_is_case_insensitive(self, mocker):
        plugin = _plugin(collect_type=" Exporter ")
        _patch_nats(
            mocker,
            items=[
                {
                    "name": "Oracle-Exporter",
                    "found": True,
                    "has_imported_package": True,
                    "imported_package_version": "1.2.3",
                }
            ],
        )

        data = CollectorPackStatusService.get_status(plugin)

        assert data["applicable"] is True
        assert data["status"] == "ready"

    def test_has_imported_package_maps_to_ready(self, mocker):
        plugin = _plugin()
        node_cls = _patch_nats(
            mocker,
            items=[
                {
                    "name": "Oracle-Exporter",
                    "found": True,
                    "has_imported_package": True,
                    "imported_package_version": "9.9.9",
                }
            ],
        )

        data = CollectorPackStatusService.get_status(plugin)

        assert data == {
            "applicable": True,
            "status": "ready",
            "collector": "Oracle-Exporter",
            "imported_package_version": "9.9.9",
        }
        node_cls.assert_called_once_with()
        node_cls.return_value.get_collector_pack_status.assert_called_once_with(["Oracle-Exporter"])

    def test_any_exporter_plugin_uses_its_collector_name(self, mocker):
        plugin = _plugin(
            name="Kafka",
            collect_type="exporter",
            collector="Kafka-Exporter",
        )
        _patch_nats(
            mocker,
            items=[
                {
                    "name": "Kafka-Exporter",
                    "found": True,
                    "has_imported_package": False,
                    "imported_package_version": "",
                }
            ],
        )

        data = CollectorPackStatusService.get_status(plugin)

        assert data == {
            "applicable": True,
            "status": "missing",
            "collector": "Kafka-Exporter",
            "imported_package_version": "",
        }

    def test_found_without_pack_is_missing(self, mocker):
        plugin = _plugin()
        _patch_nats(
            mocker,
            items=[
                {
                    "name": "Oracle-Exporter",
                    "found": True,
                    "has_imported_package": False,
                    "imported_package_version": "",
                }
            ],
        )

        data = CollectorPackStatusService.get_status(plugin)

        assert data["status"] == "missing"
        assert data["applicable"] is True
        assert data["imported_package_version"] == ""

    def test_not_found_is_missing(self, mocker):
        plugin = _plugin()
        _patch_nats(
            mocker,
            items=[
                {
                    "name": "Oracle-Exporter",
                    "found": False,
                    "has_imported_package": False,
                    "imported_package_version": "",
                }
            ],
        )

        assert CollectorPackStatusService.get_status(plugin)["status"] == "missing"

    def test_empty_collector_is_missing_and_skips_nats(self, mocker):
        plugin = _plugin(collector="")
        node_cls = _patch_nats(mocker, items=[])

        data = CollectorPackStatusService.get_status(plugin)

        assert data == {
            "applicable": True,
            "status": "missing",
            "collector": "",
            "imported_package_version": "",
        }
        node_cls.assert_not_called()

    def test_rpc_exception_is_unknown(self, mocker, caplog):
        plugin = _plugin()
        _patch_nats(mocker, side_effect=RuntimeError("nats down"))

        with caplog.at_level("WARNING", logger="monitor"):
            data = CollectorPackStatusService.get_status(plugin)

        assert data == {
            "applicable": True,
            "status": "unknown",
            "collector": "Oracle-Exporter",
            "imported_package_version": "",
        }
        records = [record for record in caplog.records if record.name == "monitor"]
        assert records
        assert records[0].msg == ("event=collector_pack_status_rpc_failed plugin_id=%s collector=%s failed_stage=nats_query error_type=%s")
        assert records[0].args == (plugin.id, "Oracle-Exporter", "RuntimeError")
        assert "nats down" not in records[0].getMessage()


class TestCollectorPackStatusView:
    def test_exporter_missing_pack(self, api_client, mocker):
        plugin = _plugin()
        _patch_nats(
            mocker,
            items=[
                {
                    "name": "Oracle-Exporter",
                    "found": True,
                    "has_imported_package": False,
                    "imported_package_version": "",
                }
            ],
        )

        resp = api_client.get(f"{BASE}/api/monitor_plugin/{plugin.id}/collector_pack_status/")

        assert resp.status_code == 200
        body = resp.json()
        assert body["result"] is True
        assert body["data"] == {
            "applicable": True,
            "status": "missing",
            "collector": "Oracle-Exporter",
            "imported_package_version": "",
        }

    def test_non_exporter_does_not_call_nats(self, api_client, mocker):
        plugin = _plugin(name="LinuxHost", collect_type="host", collector="Telegraf")
        node_cls = _patch_nats(mocker, items=[])

        resp = api_client.get(f"{BASE}/api/monitor_plugin/{plugin.id}/collector_pack_status/")

        assert resp.status_code == 200
        assert resp.json()["data"]["status"] == "not_applicable"
        assert resp.json()["data"]["applicable"] is False
        node_cls.assert_not_called()

    def test_rpc_failure_returns_200_unknown(self, api_client, mocker):
        plugin = _plugin()
        _patch_nats(mocker, side_effect=ConnectionError("rpc timeout"))

        resp = api_client.get(f"{BASE}/api/monitor_plugin/{plugin.id}/collector_pack_status/")

        assert resp.status_code == 200
        assert resp.json()["data"]["status"] == "unknown"
        assert resp.json()["data"]["applicable"] is True
