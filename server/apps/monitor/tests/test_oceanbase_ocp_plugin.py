"""OceanBase OCP Telegraf child 模板渲染回归。

现场：采集周期填 60 后 Confirm，沙箱报 No filter named 'string'。
验收入口与 HKAA 说明一致：Controller.render_template(..., escape_toml_strings=True)。
"""
from pathlib import Path

import pytest
import tomllib

from apps.monitor.utils.plugin_controller import Controller

TEMPLATE = Path(__file__).resolve().parents[1] / "support-files" / "plugins" / "Telegraf" / "http" / "oceanbase" / "oceanbase.child.toml.j2"


def _base_context():
    return {
        "username": "ocp_ro",
        "config_id": "cfg-1",
        "base_url": "https://ocp.example.com:8080",
        "instance_id": "default_oceanbase_ocp_https://ocp.example.com:8080",
        "instance_type": "oceanbase_ocp",
    }


@pytest.mark.parametrize(
    "interval, duration, header_timeout",
    [
        (60, "60s", "60"),
        ("60s", "60s", "60"),
        (None, "60s", "60"),
        ("120s", "120s", "120"),
        (30, "30s", "30"),
    ],
)
def test_oceanbase_ocp_child_template_renders_interval(interval, duration, header_timeout):
    context = _base_context()
    if interval is not None:
        context["interval"] = interval

    rendered = Controller({}).render_template(
        TEMPLATE.read_text(encoding="utf-8"),
        context,
        escape_toml_strings=True,
    )
    prometheus = tomllib.loads(rendered)["inputs"]["prometheus"][0]

    assert prometheus["interval"] == duration
    assert prometheus["timeout"] == duration
    assert prometheus["response_timeout"] == duration
    assert prometheus["http_headers"]["timeout"] == header_timeout
