"""仪表盘组件定义与画布栅格，按调用读取当前配置。"""

import json
from pathlib import Path

_CAPABILITY_PATH = Path(__file__).with_name("dashboard_widget_capabilities.json")


def load_widget_capabilities() -> dict:
    with _CAPABILITY_PATH.open(encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("dashboard widget capabilities must be an object")
    return payload


def grid_columns() -> int:
    raw = load_widget_capabilities().get("gridColumns")
    if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
        return raw
    return 24


def widget_specs() -> dict[str, dict]:
    specs = {}
    for item in load_widget_capabilities().get("widgets") or []:
        if isinstance(item, dict) and item.get("type"):
            specs[str(item["type"])] = item
    return specs
