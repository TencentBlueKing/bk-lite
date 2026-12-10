"""Contract tests for the Vyatta/VyOS router SNMP plugin.

Third router-object vendor (after juniper_mx and huawei_ar), validated against the
generic router baseline (Telegraf/snmp/router), NOT the Cisco switch baseline.
Vyatta/VyOS is Linux + net-snmp, so its health comes from the standard
HOST-RESOURCES and UCD-SNMP-MIB rather than a vendor enterprise MIB:

  - device_cpu_usage   = avg(...) by (instance_id)  (percent; HOST-RESOURCES
                         hrProcessorLoad, per-core, averaged to a device headline)
  - device_memory_total = memTotalReal * 1024        (bytes; KB → bytes)
  - device_memory_free  = memAvailReal * 1024        (bytes; KB → bytes)
  - device_memory_used  = (total - free) * 1024       (bytes; derived)
  - device_memory_usage = 100*(total-free)/total      (percent; inline, single series)
  - interface_ifHCInOctets / ifHCOutOctets            (64-bit HC traffic)

Brand `vyatta` is NEW (no prior Vyatta/VyOS object), so the frontend DOES add a
common.tsx /vyatta|vyos/i match + mm-vyatta_vyatta.svg icon. The Router metric
names are shared with juniper_mx/huawei_ar, so the shared router dashboard needs no
change; the three bytes-pool memory metrics are Vyatta-first and required new i18n.
Temperature / fan / PSU / BGP are N/A and must not be modelled. The collectType must
wire into the router object, not the switch.

OID correctness is intentionally NOT tested here (pending on-site SNMP walk).
"""
import json
from pathlib import Path

import pytest
import yaml

from apps.core.utils.loader import LanguageLoader
from apps.monitor.tests.snmp_contract_helpers import same_metric_field

SERVER_ROOT = Path(__file__).resolve().parents[3]
PLUGINS = SERVER_ROOT / "apps" / "monitor" / "support-files" / "plugins" / "Telegraf"
VY_DIR = PLUGINS / "snmp" / "router_vyatta"
BASE_DIR = PLUGINS / "snmp" / "router"
LANGUAGE_DIR = SERVER_ROOT / "apps" / "monitor" / "language"
WEB_ROOT = SERVER_ROOT.parents[0] / "web"

BRAND = "vyatta"
COLLECT_TYPE = "snmp_vyatta"
CONFIG_TYPE = "vyatta"
INSTANCE_TYPE = "router"
PLUGIN_NAME = "Router Vyatta SNMP"
OBJECT_NAME = "Router"

SUPPORTED_SCALAR_UNITS = {
    "byteps", "bytes", "bitps", "counts", "cps", "percent", "celsius",
    "s", "short", "none",
}
MEMORY_BYTES = ("device_memory_total", "device_memory_free", "device_memory_used")
INTERFACE_HC = ("interface_ifHCInOctets", "interface_ifHCOutOctets")
ABSENT_METRICS = (
    "device_temperature_celsius", "device_fan_state", "device_psu_state",
)


def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def metrics():
    return _read_json(VY_DIR / "metrics.json")


@pytest.fixture(scope="module")
def base_metrics():
    return _read_json(BASE_DIR / "metrics.json")


@pytest.fixture(scope="module")
def policy():
    return _read_json(VY_DIR / "policy.json")


@pytest.fixture(scope="module")
def ui():
    return _read_json(VY_DIR / "UI.json")


@pytest.fixture(scope="module")
def toml_text():
    return (VY_DIR / "vyatta.child.toml.j2").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def languages():
    return {
        lang: LanguageLoader("monitor", lang).translations
        for lang in ("zh-Hans", "en")
    }


# --------------------------------------------------------------------------- #
# directory / cross-file identity — router object, NOT switch
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_plugin_lives_under_router_dir(metrics):
    assert metrics["collect_type"] == COLLECT_TYPE  # 身份来自 metrics.json(#3590 解耦)
    assert VY_DIR.parent.name == "snmp"  # 扁平布局


@pytest.mark.unit
def test_toml_filename_follows_convention():
    assert (VY_DIR / f"{CONFIG_TYPE}.child.toml.j2").exists()


@pytest.mark.unit
def test_collect_type_and_object_consistent(metrics, policy, ui, toml_text):
    assert COLLECT_TYPE in metrics["status_query"]
    assert f"instance_type='{INSTANCE_TYPE}'" in metrics["status_query"]
    assert ui["collect_type"] == COLLECT_TYPE
    assert f'collect_type = "{COLLECT_TYPE}"' in toml_text
    assert metrics["plugin"] == PLUGIN_NAME
    assert policy["plugin"] == PLUGIN_NAME
    assert metrics["name"] == OBJECT_NAME
    assert ui["object_name"] == OBJECT_NAME
    assert policy["object"] == OBJECT_NAME


@pytest.mark.unit
def test_object_is_router_not_switch(metrics):
    assert metrics["name"] == "Router"
    assert all("instance_type='switch'" not in m["query"] for m in metrics["metrics"])


@pytest.mark.unit
def test_config_type_consistent(ui, toml_text):
    assert ui["config_type"] == [CONFIG_TYPE]
    assert f'config_type = "{CONFIG_TYPE}"' in toml_text
    assert f'brand = "{BRAND}"' in toml_text


@pytest.mark.unit
def test_ui_is_pure_snmp_form(ui):
    assert not any(f["name"] == "brand" for f in ui["form_fields"])


# --------------------------------------------------------------------------- #
# superset of the router baseline — zero drift on shared metrics
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_is_superset_of_router_baseline(metrics, base_metrics):
    vy = {m["name"] for m in metrics["metrics"]}
    base = {m["name"] for m in base_metrics["metrics"]}
    missing = base - vy
    assert missing == set(), f"vyatta dropped baseline router metrics: {missing}"


@pytest.mark.unit
def test_shared_metrics_byte_identical_to_baseline(metrics, base_metrics):
    base = {m["name"]: m for m in base_metrics["metrics"]}
    drift = []
    for m in metrics["metrics"]:
        b = base.get(m["name"])
        if b is None:
            continue
        for field in ("metric_group", "unit", "query"):
            if not same_metric_field(field, m[field], b[field]):
                drift.append(f'{m["name"]}.{field}')
    assert drift == [], f"shared-metric drift vs router baseline: {drift}"


# --------------------------------------------------------------------------- #
# Vyatta/VyOS health: HOST-RESOURCES CPU + UCD-SNMP memory
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_cpu_is_avg_aggregated_percent(metrics):
    by = {m["name"]: m for m in metrics["metrics"]}
    assert "device_cpu_usage" in by, "device_cpu_usage must be declared"
    cpu = by["device_cpu_usage"]
    assert cpu["unit"] == "percent"
    assert cpu["dimensions"] == []
    q = cpu["query"].replace(" ", "")
    assert q.startswith("avg(") and "by(instance_id)" in q, \
        "device_cpu_usage must be averaged per instance across cores"


@pytest.mark.unit
def test_memory_pool_metrics_are_bytes(metrics):
    by = {m["name"]: m for m in metrics["metrics"]}
    for name in MEMORY_BYTES:
        assert name in by, f"{name} must be declared"
        assert by[name]["unit"] == "bytes", f"{name} must be bytes"
        assert by[name]["dimensions"] == []
        assert "*1024" in by[name]["query"].replace(" ", ""), \
            f"{name} must convert KB to bytes (*1024)"


@pytest.mark.unit
def test_memory_used_is_total_minus_free(metrics):
    by = {m["name"]: m for m in metrics["metrics"]}
    q = by["device_memory_used"]["query"].replace(" ", "")
    assert "device_memory_total" in q and "device_memory_free" in q and "-" in q, \
        "device_memory_used must be derived as (total - free)"


@pytest.mark.unit
def test_memory_usage_is_percent_derived(metrics):
    by = {m["name"]: m for m in metrics["metrics"]}
    usage = by["device_memory_usage"]
    assert usage["unit"] == "percent"
    assert usage["dimensions"] == []
    q = usage["query"].replace(" ", "")
    assert "100" in q and "device_memory_total" in q and "device_memory_free" in q, \
        "device_memory_usage must be 100*(total-free)/total"


@pytest.mark.unit
def test_absent_metrics_not_modelled(metrics):
    names = {m["name"] for m in metrics["metrics"]}
    present = [a for a in ABSENT_METRICS if a in names]
    assert present == [], f"these are N/A and must not be modelled: {present}"


@pytest.mark.unit
def test_interface_hc_metrics_present(metrics):
    by = {m["name"]: m for m in metrics["metrics"]}
    for name in INTERFACE_HC:
        assert name in by, f"{name} must be declared"
        assert by[name]["metric_group"] == "Traffic"
        assert by[name]["unit"] == "byteps"


@pytest.mark.unit
def test_no_enum_processor_in_toml(toml_text):
    assert "[[processors.enum]]" not in toml_text


# --------------------------------------------------------------------------- #
# policy / supplementary / display_fields hygiene
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_policy_templates_reference_existing_metrics(metrics, policy):
    known = {m["name"] for m in metrics["metrics"]}
    bad = [t["metric_name"] for t in policy["templates"] if t["metric_name"] not in known]
    assert bad == [], f"policy references unknown metrics: {bad}"


@pytest.mark.unit
def test_supplementary_indicators_have_no_dangling_refs(metrics):
    names = {m["name"] for m in metrics["metrics"]}
    dangling = [s for s in metrics.get("supplementary_indicators", []) if s not in names]
    assert dangling == [], f"supplementary_indicators reference absent metrics: {dangling}"


@pytest.mark.unit
def test_display_fields_have_no_dangling_refs(metrics):
    names = {m["name"] for m in metrics["metrics"]}
    dangling = [
        f["metric"]
        for d in metrics.get("display_fields", [])
        for f in d.get("metrics", [])
        if f["metric"] not in names
    ]
    assert dangling == [], f"display_fields reference absent metrics: {dangling}"


@pytest.mark.unit
def test_no_dangling_descr_in_alert_names(policy):
    for t in policy["templates"]:
        assert "${metric_descr}" not in t["alert_name"], f"{t['metric_name']} dangling descr"


@pytest.mark.unit
def test_all_scalar_metric_units_supported(metrics):
    bad = [
        f'{m["name"]}:{m["unit"]}'
        for m in metrics["metrics"]
        if m["data_type"] != "Enum" and m["unit"] not in SUPPORTED_SCALAR_UNITS
    ]
    assert bad == [], f"unsupported units: {bad}"


@pytest.mark.unit
def test_dimensions_well_formed(metrics):
    bad = [
        m["name"]
        for m in metrics["metrics"]
        for d in m.get("dimensions", [])
        if not d.get("name") or not d.get("description")
    ]
    assert bad == [], f"malformed dimensions: {bad}"


# --------------------------------------------------------------------------- #
# i18n completeness — three bytes-pool memory metrics are Vyatta-first
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_plugin_has_bilingual_name_and_desc(languages):
    for lang, data in languages.items():
        entry = (data.get("monitor_object_plugin") or {}).get(PLUGIN_NAME) or {}
        assert entry.get("name"), f"{lang}: plugin name missing"
        assert entry.get("desc"), f"{lang}: plugin desc missing"


@pytest.mark.unit
def test_every_metric_has_bilingual_translation(metrics, languages):
    missing = []
    for lang, data in languages.items():
        group = (data.get("monitor_object_metric") or {}).get(OBJECT_NAME) or {}
        for m in metrics["metrics"]:
            entry = group.get(m["name"]) or {}
            if not entry.get("name") or not entry.get("desc"):
                missing.append(f'{lang}:{m["name"]}')
    assert missing == [], f"metrics missing translation: {missing}"


@pytest.mark.unit
def test_memory_pool_metrics_have_translation(metrics, languages):
    """Guard the Vyatta-first bytes-pool memory metrics specifically."""
    missing = []
    for lang, data in languages.items():
        group = (data.get("monitor_object_metric") or {}).get(OBJECT_NAME) or {}
        for name in MEMORY_BYTES:
            entry = group.get(name) or {}
            if not entry.get("name") or not entry.get("desc"):
                missing.append(f"{lang}:{name}")
    assert missing == [], f"bytes-pool memory metrics missing translation: {missing}"


@pytest.mark.unit
def test_every_metric_group_has_bilingual_translation(metrics, languages):
    groups = {m["metric_group"] for m in metrics["metrics"]}
    missing = []
    for lang, data in languages.items():
        trans = (data.get("monitor_object_metric_group") or {}).get(OBJECT_NAME) or {}
        missing += [f"{lang}:{g}" for g in groups if not trans.get(g)]
    assert missing == [], f"metric groups missing translation: {missing}"


@pytest.mark.unit
def test_object_has_bilingual_translation(languages):
    for lang, data in languages.items():
        obj = (data.get("monitor_object") or {}).get(OBJECT_NAME)
        assert obj, f"{lang}: object {OBJECT_NAME} missing translation"


# --------------------------------------------------------------------------- #
# frontend wiring: collectType maps into the router object, not switch;
# new brand match added to common.tsx + icon present
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_frontend_collecttype_wired_to_router_object():
    router_tsx = (
        WEB_ROOT / "src" / "app" / "monitor" / "hooks" / "integration"
        / "objects" / "networkDevice" / "router.tsx"
    )
    text = router_tsx.read_text(encoding="utf-8")
    assert f"'{PLUGIN_NAME}': '{COLLECT_TYPE}'" in text


@pytest.mark.unit
def test_frontend_collecttype_not_wired_to_switch_object():
    switch_tsx = (
        WEB_ROOT / "src" / "app" / "monitor" / "hooks" / "integration"
        / "objects" / "networkDevice" / "switch.tsx"
    )
    text = switch_tsx.read_text(encoding="utf-8")
    assert COLLECT_TYPE not in text, "vyatta router must not be wired into the switch object"


@pytest.mark.unit
def test_frontend_brand_match_registered():
    common = WEB_ROOT / "src" / "app" / "monitor" / "utils" / "common.tsx"
    text = common.read_text(encoding="utf-8")
    assert "vyatta" in text.lower(), "common.tsx must register a Vyatta brand match"


@pytest.mark.unit
def test_brand_icon_asset_present():
    icon = WEB_ROOT / "public" / "assets" / "icons" / "mm-vyatta_vyatta.svg"
    assert icon.exists(), "Vyatta brand icon mm-vyatta_vyatta.svg must exist"


# --------------------------------------------------------------------------- #
# secrets never inlined as plaintext
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_passwords_use_template_vars_not_plaintext(toml_text):
    assert 'auth_password = "${AUTH_PASSWORD__{{ config_id }}}"' in toml_text
    assert 'priv_password = "${PRIV_PASSWORD__{{ config_id }}}"' in toml_text
    assert '{{ auth_password }}' not in toml_text
    assert '{{ priv_password }}' not in toml_text
