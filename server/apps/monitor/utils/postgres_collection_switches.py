"""PostgreSQL Top SQL / 等待事件开关的读写投影。

模板变量 gather_pg_stat_statements / gather_pg_wait_events 只决定是否追加
postgresql_extensible 查询，不是 Telegraf inputs.postgresql 字段。

编辑表单绑定 child.content.config.*，json_to_toml 会把 content.config 整段
写回 inputs.postgresql[0]。若不投影，保存后会把非法字段塞进 inputs.postgresql，
Telegraf 拒载并报 “fields were not used”。
"""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote

import toml
from jinja2 import Environment, FileSystemLoader

from apps.monitor.utils.config_format import ConfigFormat

POSTGRES_COLLECTION_SWITCH_KEYS = (
    "gather_pg_stat_statements",
    "gather_pg_wait_events",
)
_SWITCH_MEASUREMENTS = {
    "gather_pg_stat_statements": "postgresql_statement",
    "gather_pg_wait_events": "postgresql_wait",
}
_TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "support-files/plugins/Telegraf/database/postgres"
_TEMPLATE_NAME = "postgres.child.toml.j2"


def _urlencode(value: Any) -> str:
    return quote(str(value), safe="")


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return False


def _inputs(document: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(document, dict):
        return {}
    inputs = document.get("inputs")
    return inputs if isinstance(inputs, dict) else {}


def _plugin_rows(document: dict[str, Any] | None, name: str) -> list[dict[str, Any]]:
    rows = _inputs(document).get(name)
    if isinstance(rows, list):
        return [item for item in rows if isinstance(item, dict)]
    if isinstance(rows, dict):
        return [rows]
    return []


def _is_postgres_content(content: dict[str, Any]) -> bool:
    plugin = content.get("plugin")
    if isinstance(plugin, (list, tuple)) and len(plugin) == 2 and plugin[1] in {"postgresql", "postgresql_extensible"}:
        return True
    document = content.get("_toml_document")
    inputs = _inputs(document if isinstance(document, dict) else None)
    return "postgresql" in inputs or "postgresql_extensible" in inputs


def _measurements(document: dict[str, Any] | None) -> set[str]:
    found: set[str] = set()
    for row in _plugin_rows(document, "postgresql_extensible"):
        queries = row.get("query")
        if not isinstance(queries, list):
            continue
        for query in queries:
            if isinstance(query, dict) and query.get("measurement"):
                found.add(str(query["measurement"]))
    return found


def _strip_switch_keys(node: dict[str, Any]) -> None:
    for key in POSTGRES_COLLECTION_SWITCH_KEYS:
        node.pop(key, None)


def _strip_switch_keys_from_document(document: dict[str, Any] | None) -> None:
    for name in ("postgresql", "postgresql_extensible"):
        for row in _plugin_rows(document, name):
            _strip_switch_keys(row)


@lru_cache(maxsize=1)
def _rendered_extensible(statements_on: bool, waits_on: bool) -> dict[str, Any]:
    env = Environment(loader=FileSystemLoader(str(_TEMPLATE_DIR)), autoescape=False)
    env.filters["urlencode"] = _urlencode
    rendered = env.get_template(_TEMPLATE_NAME).render(
        username="monitor",
        config_id="switch",
        host="127.0.0.1",
        port="5432",
        dbname="postgres",
        sslmode="disable",
        interval=60,
        instance_id="switch",
        instance_type="postgres",
        gather_pg_stat_statements=statements_on,
        gather_pg_wait_events=waits_on,
    )
    document = toml.loads(rendered)
    rows = _plugin_rows(document, "postgresql_extensible")
    if not rows:
        return {}
    return rows[0]


def _optional_query(measurement: str) -> dict[str, Any] | None:
    row = _rendered_extensible(True, True)
    queries = row.get("query") if isinstance(row, dict) else None
    if not isinstance(queries, list):
        return None
    for query in queries:
        if isinstance(query, dict) and query.get("measurement") == measurement:
            return deepcopy(query)
    return None


def _postgresql_config(content: dict[str, Any]) -> dict[str, Any]:
    config = content.get("config")
    plugin = content.get("plugin")
    if isinstance(config, dict) and isinstance(plugin, (list, tuple)) and tuple(plugin) == ("inputs", "postgresql"):
        return config
    rows = _plugin_rows(content.get("_toml_document"), "postgresql")
    return rows[0] if rows else {}


def _ensure_extensible(content: dict[str, Any]) -> dict[str, Any] | None:
    document = content.get("_toml_document")
    if not isinstance(document, dict):
        return None
    rows = _plugin_rows(document, "postgresql_extensible")
    if rows:
        return rows[0]

    stub = deepcopy(_rendered_extensible(False, False))
    if not stub:
        return None
    pg_config = _postgresql_config(content)
    address = str(pg_config.get("address") or stub.get("address") or "")
    if address and "statement_timeout=" not in address:
        address = f"{address}{'&' if '?' in address else '?'}statement_timeout=10000"
    if address:
        stub["address"] = address
    if pg_config.get("interval"):
        stub["interval"] = pg_config["interval"]
    if isinstance(pg_config.get("tags"), dict):
        stub["tags"] = deepcopy(pg_config["tags"])
    if pg_config.get("startup_error_behavior"):
        stub["startup_error_behavior"] = pg_config["startup_error_behavior"]
    document.setdefault("inputs", {})["postgresql_extensible"] = [stub]
    return stub


def _set_measurement(extensible: dict[str, Any], measurement: str, enabled: bool) -> None:
    queries = extensible.get("query")
    if not isinstance(queries, list):
        queries = []
        extensible["query"] = queries
    extensible["query"] = [
        query
        for query in queries
        if not (isinstance(query, dict) and query.get("measurement") == measurement)
    ]
    if not enabled:
        return
    block = _optional_query(measurement)
    if block is not None:
        extensible["query"].append(block)


def expose_postgres_collection_switches_for_edit(content: dict | None) -> dict | None:
    """按 extensible 查询是否存在，把开关投影到 content.config 供表单回显。"""
    if not isinstance(content, dict) or not _is_postgres_content(content):
        return content
    config = content.get("config")
    if not isinstance(config, dict):
        return content

    projected = deepcopy(config)
    _strip_switch_keys(projected)
    measurements = _measurements(content.get("_toml_document"))
    for key, measurement in _SWITCH_MEASUREMENTS.items():
        projected[key] = measurement in measurements
    content["config"] = projected
    return content


def sync_postgres_collection_switches_on_writeback(content: dict | None) -> dict | None:
    """从表单 content.config 取出开关，按开关增删查询，并清掉 input 上的非法字段。"""
    if not isinstance(content, dict):
        return content
    config = content.get("config")
    if not isinstance(config, dict):
        return content

    pending = {key: _as_bool(config[key]) for key in POSTGRES_COLLECTION_SWITCH_KEYS if key in config}
    _strip_switch_keys(config)
    if not _is_postgres_content(content):
        return content

    document = content.get("_toml_document")
    _strip_switch_keys_from_document(document if isinstance(document, dict) else None)
    if not pending:
        return content

    extensible = _ensure_extensible(content)
    if extensible is None:
        return content
    for key, measurement in _SWITCH_MEASUREMENTS.items():
        if key in pending:
            _set_measurement(extensible, measurement, pending[key])
    return content


def sanitize_postgres_child_toml(raw: str) -> str:
    """合并下发前清掉已落盘的模板开关，并按开关补回对应查询。"""
    if not isinstance(raw, str):
        return raw
    if not any(key in raw for key in POSTGRES_COLLECTION_SWITCH_KEYS):
        return raw
    try:
        content = ConfigFormat.toml_to_dict(raw)
    except Exception:
        return raw
    if not content:
        return raw
    content = sync_postgres_collection_switches_on_writeback(content)
    return ConfigFormat.json_to_toml(content)
