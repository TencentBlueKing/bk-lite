import json

import pytest

from apps.node_mgmt.services.collector_release.errors import PLUGIN_NAME_MISMATCH
from apps.node_mgmt.services.collector_release.export import load_builtin_plugin_files
from apps.node_mgmt.services.collector_release.pack import _load_plugin_jsons

pytestmark = pytest.mark.unit


def _load(plugin, collector="Telegraf", collect_type="host"):
    body = {} if plugin is None else {"plugin": plugin}
    issues = []
    metrics, *_ = _load_plugin_jsons(
        {"plugin/metrics.json": json.dumps(body).encode(), "plugin/ui.json": b"{}"},
        "plugin/metrics.json",
        "",
        "plugin/ui.json",
        "",
        collector,
        collect_type,
        issues,
    )
    return metrics, issues


def test_multi_plugin_collector_accepts_host():
    metrics, issues = _load("Host")
    assert metrics["plugin"] == "Host"
    assert metrics["collector"] == "Telegraf"
    assert not any(item.code == PLUGIN_NAME_MISMATCH for item in issues)


def test_blank_plugin_is_rejected_without_collector_fallback():
    for plugin in (None, "", "  "):
        metrics, issues = _load(plugin)
        assert str(metrics.get("plugin") or "").strip() != "Telegraf"
        assert any(item.code == PLUGIN_NAME_MISMATCH for item in issues)


def test_single_plugin_collector_stays_compatible():
    metrics, issues = _load("Oracle-Exporter", collector="Oracle-Exporter", collect_type="exporter")
    assert metrics["plugin"] == "Oracle-Exporter"
    assert not any(item.code == PLUGIN_NAME_MISMATCH for item in issues)


def test_export_selects_telegraf_host_and_keeps_single_plugin():
    host = load_builtin_plugin_files("Telegraf", plugin="Host", collect_type="host")
    assert host["metrics"]["plugin"] == "Host"
    assert (host["dir"].parent.name, host["dir"].name) == ("host", "os")
    single = load_builtin_plugin_files("Oracle-Exporter")
    assert single["metrics"]["plugin"] == "Oracle-Exporter"
    assert not load_builtin_plugin_files("Telegraf")


def test_catalog_preserves_first_match_for_flags_and_requires_unique_export(tmp_path, settings):
    from apps.monitor.constants.plugin import PluginConstants
    from apps.node_mgmt.services.collector_release import allowlist

    settings.BASE_DIR = tmp_path
    collector = "catalog-test"
    for root, label in [(PluginConstants.DIRECTORY, "base"), (PluginConstants.ENTERPRISE_DIRECTORY, "extra")]:
        path = tmp_path / root / collector / "host" / "cpu"
        path.mkdir(parents=True)
        (path / "metrics.json").write_text(json.dumps({"plugin": "CPU", "collector": collector}))
        (path / "UI.json").write_text(json.dumps({"form_fields": [{"name": label}]}))

    allowlist.load_builtin_plugin_files.cache_clear()
    try:
        builtin = allowlist.builtin_allowlist(collector)
        assert builtin["ui"]["form_fields"] == [{"name": "base"}]
        assert builtin["form_fields"] == {"base", "extra"}
        assert not load_builtin_plugin_files(collector, plugin="CPU", collect_type="host")
    finally:
        allowlist.load_builtin_plugin_files.cache_clear()


def test_missing_monitor_source_does_not_hide_a_broken_dependency(monkeypatch):
    import builtins

    original = builtins.__import__
    missing = "apps.monitor"

    def load(name, *args, **kwargs):
        if name == "apps.monitor.constants.plugin":
            raise ModuleNotFoundError(name=missing)
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", load)
    assert not load_builtin_plugin_files("Telegraf")
    missing = "other_dependency"
    with pytest.raises(ModuleNotFoundError) as exc:
        load_builtin_plugin_files("Telegraf")
    assert exc.value.name == missing
