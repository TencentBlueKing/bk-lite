# -*- coding: utf-8 -*-
"""采集探测契约门禁的正负例。标准库 unittest，pytest 也能直接收集。"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from check_plugin_collect_detect import (  # noqa: E402
    DEFAULT_EXEMPTIONS_PATH,
    DEFAULT_PLUGINS_ROOT,
    check_collect_detect,
    load_exemptions,
    main,
)

# 当前社区仓未开启采集探测的 16 项。类别、plugin 名、目录必须与豁免名单一致。
EXPECTED_EXEMPTIONS = (
    ("windows_win_perf_counters", "IIS", "Telegraf/host/iis"),
    ("windows_win_perf_counters", "Exchange", "Telegraf/host/exchange"),
    ("windows_win_perf_counters", "Active Directory", "Telegraf/host/active_directory"),
    ("phase2_standalone_process", "JVM", "JVM-JMX/jmx/jvm"),
    ("phase2_standalone_process", "Kafka-Exporter", "Kafka-Exporter/exporter/kafka"),
    ("phase2_standalone_process", "Oracle-Exporter", "Oracle-Exporter/exporter/oracle"),
    ("permanent_exclusion", "Firewall Flow NetFlow", "Telegraf/netflow/firewall"),
    ("permanent_exclusion", "Loadbalance Flow NetFlow", "Telegraf/netflow/loadbalance"),
    ("permanent_exclusion", "Router Flow NetFlow", "Telegraf/netflow/router"),
    ("permanent_exclusion", "Switch Flow NetFlow", "Telegraf/netflow/switch"),
    ("permanent_exclusion", "Firewall Flow sFlow", "Telegraf/sflow/firewall"),
    ("permanent_exclusion", "Loadbalance Flow sFlow", "Telegraf/sflow/loadbalance"),
    ("permanent_exclusion", "Router Flow sFlow", "Telegraf/sflow/router"),
    ("permanent_exclusion", "Switch Flow sFlow", "Telegraf/sflow/switch"),
    ("permanent_exclusion", "K8S", "unknown/k8s/k8s"),
    ("permanent_exclusion", "K3S", "unknown/k3s/k3s"),
)

COMPLIANT_CHILD = """
url = "${STARGAZER_URL}/metrics"
host = "${node.ip}"
directory = "${node__collector_configuration_directory}"
auth_password = "${AUTH_PASSWORD__{{ config_id }}}"
priv_password = "${PRIV_PASSWORD__{{ config_id }}}"
password = "${PASSWORD__{{ config_id }}}"
private_key_content = "${PRIVATE_KEY_CONTENT__{{ config_id }}}"
private_key_passphrase = "${PRIVATE_KEY_PASSPHRASE__{{ config_id }}}"
token = "${BEARER_TOKEN__{{config_id}}}"
site = "${SITE_CODE__{{ config_id }}}"
"""

COMPLIANT_UI = {"form": [{"name": "ENV_SITE_CODE", "type": "input", "label": "Site"}]}


class CollectDetectGateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.plugins = self.root / "plugins"
        self.plugins.mkdir()
        self.exemptions = self.root / "exemptions.json"

    def tearDown(self):
        self._tmp.cleanup()

    def test_real_repository_passes(self):
        report = check_collect_detect(DEFAULT_PLUGINS_ROOT, DEFAULT_EXEMPTIONS_PATH)
        self.assertEqual(report.errors, [], "\n".join(report.errors))
        self.assertEqual(report.exempt_count, 16)
        self.assertEqual(report.plugin_count, report.enabled_count + report.exempt_count)
        self.assertGreater(report.enabled_count, 0)

    def test_cli_real_repository_exits_zero(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = main([])
        output = buffer.getvalue()
        self.assertEqual(code, 0, output)
        self.assertIn("errors=0", output)
        self.assertIn("\nOK\n", output)

    def test_bundled_exemptions_match_community_baseline(self):
        exemptions, errors = load_exemptions(DEFAULT_EXEMPTIONS_PATH)
        self.assertEqual(errors, [])
        actual = tuple((item.category, item.plugin, item.path) for item in exemptions)
        self.assertEqual(actual, EXPECTED_EXEMPTIONS)
        self.assertTrue(all(item.reason.strip() for item in exemptions))

    def test_constructed_compliant_tree_passes(self):
        self._write_plugin(
            "Telegraf/http/demo",
            "Demo",
            True,
            child=COMPLIANT_CHILD,
            ui=COMPLIANT_UI,
        )
        self._write_plugin("Telegraf/host/iis", "IIS", False)
        self._write_exemptions(
            [
                {
                    "category": "windows_win_perf_counters",
                    "plugin": "IIS",
                    "path": "Telegraf/host/iis",
                    "reason": "Windows 本机 win_perf_counters（IIS）。",
                }
            ]
        )
        report = check_collect_detect(self.plugins, self.exemptions)
        self.assertEqual(report.errors, [], "\n".join(report.errors))
        self.assertEqual((report.plugin_count, report.enabled_count, report.exempt_count), (2, 1, 1))

    def test_invalid_json(self):
        directory = self.plugins / "Telegraf" / "http" / "broken"
        directory.mkdir(parents=True)
        (directory / "metrics.json").write_text("{", encoding="utf-8")
        self._write_exemptions([])
        report = check_collect_detect(self.plugins, self.exemptions)
        self.assertTrue(any(error.startswith("[invalid_json]") for error in report.errors), report.errors)

    def test_missing_plugin_name(self):
        directory = self.plugins / "Telegraf" / "http" / "noname"
        directory.mkdir(parents=True)
        (directory / "metrics.json").write_text(
            json.dumps({"support_collect_detect": True}),
            encoding="utf-8",
        )
        (directory / "demo.child.toml.j2").write_text('url = "${STARGAZER_URL}"\n', encoding="utf-8")
        self._write_exemptions([])
        report = check_collect_detect(self.plugins, self.exemptions)
        self.assertTrue(any(error.startswith("[invalid_plugin_name]") for error in report.errors), report.errors)

    def test_missing_switch_without_exemption(self):
        self._write_plugin("Telegraf/http/off", "Off Switch", False, child='url = "${STARGAZER_URL}"\n')
        self._write_plugin("Telegraf/http/absent", "Absent Switch", None, child='url = "${STARGAZER_URL}"\n')
        self._write_exemptions([])
        report = check_collect_detect(self.plugins, self.exemptions)
        missing = [error for error in report.errors if error.startswith("[missing_exemption]")]
        self.assertEqual(len(missing), 2, report.errors)
        self.assertTrue(any("Off Switch" in error for error in missing))
        self.assertTrue(any("Absent Switch" in error for error in missing))

    def test_exempted_plugin_that_is_enabled(self):
        self._write_plugin("Telegraf/host/iis", "IIS", True, child='url = "${STARGAZER_URL}"\n')
        self._write_exemptions(
            [
                {
                    "category": "windows_win_perf_counters",
                    "plugin": "IIS",
                    "path": "Telegraf/host/iis",
                    "reason": "Windows 本机 win_perf_counters（IIS）。",
                }
            ]
        )
        report = check_collect_detect(self.plugins, self.exemptions)
        self.assertTrue(any(error.startswith("[exemption_enabled]") for error in report.errors), report.errors)
        self.assertFalse(any(error.startswith("[unknown_placeholder]") for error in report.errors), report.errors)

    def test_stale_exemption_entry(self):
        self._write_plugin("Telegraf/http/demo", "Demo", True, child='url = "${STARGAZER_URL}"\n')
        self._write_exemptions(
            [
                {
                    "category": "permanent_exclusion",
                    "plugin": "Gone",
                    "path": "Telegraf/http/gone",
                    "reason": "这条豁免已经没有对应插件。",
                }
            ]
        )
        report = check_collect_detect(self.plugins, self.exemptions)
        self.assertEqual(len(report.errors), 1, report.errors)
        self.assertTrue(report.errors[0].startswith("[exemption_missing_plugin]"))
        self.assertIn("Telegraf/http/gone", report.errors[0])

    def test_exemption_plugin_name_mismatch(self):
        self._write_plugin("Telegraf/host/iis", "IIS-Renamed", False)
        self._write_exemptions(
            [
                {
                    "category": "windows_win_perf_counters",
                    "plugin": "IIS",
                    "path": "Telegraf/host/iis",
                    "reason": "Windows 本机 win_perf_counters（IIS）。",
                }
            ]
        )
        report = check_collect_detect(self.plugins, self.exemptions)
        self.assertTrue(any(error.startswith("[exemption_plugin_mismatch]") for error in report.errors), report.errors)
        self.assertFalse(any(error.startswith("[missing_exemption]") for error in report.errors), report.errors)

    def test_enabled_plugin_missing_child_template(self):
        self._write_plugin("Telegraf/http/demo", "Demo", True)
        self._write_exemptions([])
        report = check_collect_detect(self.plugins, self.exemptions)
        self.assertTrue(any(error.startswith("[missing_child_template]") for error in report.errors), report.errors)

    def test_unknown_placeholder(self):
        self._write_plugin(
            "Telegraf/http/demo",
            "Demo",
            True,
            child='region = "${UNREGISTERED_VAR}"\nhost = "${node.name_b64}"\n',
        )
        self._write_exemptions([])
        report = check_collect_detect(self.plugins, self.exemptions)
        unknown = [error for error in report.errors if error.startswith("[unknown_placeholder]")]
        self.assertEqual(len(unknown), 2, report.errors)
        joined = "\n".join(unknown)
        self.assertIn("${UNREGISTERED_VAR}", joined)
        self.assertIn("${node.name_b64}", joined)

    def test_listen_port_placeholder_is_forbidden(self):
        self._write_plugin(
            "JVM-JMX/jmx/jvm",
            "JVM",
            True,
            child='urls = ["http://127.0.0.1:${LISTEN_PORT__{{ config_id }}}/metrics"]\n'
            'bare = "${LISTEN_PORT}"\n',
            ui={"form": [{"name": "ENV_LISTEN_PORT", "type": "input"}]},
        )
        self._write_exemptions([])
        report = check_collect_detect(self.plugins, self.exemptions)
        forbidden = [error for error in report.errors if error.startswith("[forbidden_listen_port]")]
        self.assertEqual(len(forbidden), 2, report.errors)
        joined = "\n".join(forbidden)
        self.assertIn("${LISTEN_PORT__{{ config_id }}}", joined)
        self.assertIn("${LISTEN_PORT}", joined)
        self.assertFalse(any(error.startswith("[unknown_placeholder]") for error in report.errors))

    def _write_plugin(self, rel, plugin, flag, child=None, ui=None):
        directory = self.plugins / rel
        directory.mkdir(parents=True)
        payload = {"plugin": plugin}
        if flag is not None:
            payload["support_collect_detect"] = flag
        (directory / "metrics.json").write_text(json.dumps(payload), encoding="utf-8")
        if child is not None:
            (directory / "demo.child.toml.j2").write_text(child, encoding="utf-8")
        if ui is not None:
            (directory / "UI.json").write_text(json.dumps(ui), encoding="utf-8")

    def _write_exemptions(self, entries):
        self.exemptions.write_text(
            json.dumps({"version": 1, "exemptions": entries}, ensure_ascii=False),
            encoding="utf-8",
        )


if __name__ == "__main__":
    unittest.main()
