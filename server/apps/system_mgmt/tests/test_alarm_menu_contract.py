import json
from pathlib import Path


def test_alarm_app_lands_on_alarms_before_incidents():
    payload = json.loads(Path("support-files/system_mgmt/menus/alarm.json").read_text(encoding="utf-8"))

    assert payload["url"] == "/alarm/alarms"
    assert [group["name"] for group in payload["menus"][:2]] == ["Alarms", "Incidents"]
