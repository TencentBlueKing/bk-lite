"""日志单装仍可查历史设备，发现新设备须有云区域来源。"""

import logging

import pytest
from django.apps.registry import Apps
from django.utils import timezone

from apps.log.services import syslog_source_device as source


@pytest.mark.django_db
def test_history_without_node_management(monkeypatch, mocker, caplog):
    monkeypatch.setattr(source, "apps", Apps(installed_apps=()))
    api = mocker.patch.object(source, "VictoriaMetricsAPI")
    now = timezone.now()
    device = source.SyslogSourceDevice.objects.create(
        cloud_region_id="17", source_ip="192.0.2.1", hostname="PRIVATE_HOST_SENTINEL", first_seen=now, last_seen=now
    )

    with caplog.at_level(logging.INFO, logger=source.logger.name):
        summary = source.discover_syslog_source_devices(now=now)
    assert summary == {"failed": True, "region_count": 0, "written_rows": 0, "truncated_regions": 0}
    api.assert_not_called()
    warnings = [record for record in caplog.records if record.levelno >= logging.WARNING]
    assert len(warnings) == 1 and warnings[0].exc_info is None
    assert warnings[0].msg == "event=syslog_source_device_discover_skipped reason=%s"
    assert warnings[0].args == ("node_mgmt_not_installed",)
    assert warnings[0].getMessage() == "event=syslog_source_device_discover_skipped reason=node_mgmt_not_installed"
    assert device.hostname not in caplog.text

    result = source.list_syslog_source_devices(cloud_region_id="17", now=now)
    assert result["count"] == 1
    assert result["items"][0]["hostname"] == device.hostname
    assert result["items"][0]["cloud_region_name"] == ""
    assert source.list_syslog_source_devices(cloud_region_id="18", now=now)["count"] == 0
