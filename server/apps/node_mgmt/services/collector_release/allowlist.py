"""Load builtin execute_parameters and UI field allowlists from support-files."""

from __future__ import annotations

import re
from functools import lru_cache

from apps.module_link.collector_plugins import plugin_definitions, plugin_directories, plugin_json
from apps.node_mgmt.management.services.node_init.collector_init import COMMUNITY_PLUGIN_DIRECTORY, ENTERPRISE_PLUGIN_DIRECTORY
from apps.node_mgmt.management.services.node_init.definition_loader import load_definition_records

FLAG_RE = re.compile(r"(--[A-Za-z0-9][A-Za-z0-9._-]*)")
ENV_RE = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")
LISTEN_RE = re.compile(r"--web\.listen-address(?:\s+|=)(\S+)", re.IGNORECASE)


def load_builtin_collectors(name: str) -> list[dict]:
    records = load_definition_records(COMMUNITY_PLUGIN_DIRECTORY, ENTERPRISE_PLUGIN_DIRECTORY)
    return [item for item in records if item.get("name") == name]


def _form_field_names(ui: dict) -> set[str]:
    return {str(field.get("name") or "") for field in ui.get("form_fields") or [] if field.get("name")}


@lru_cache(maxsize=64)
def load_builtin_plugin_files(collector: str) -> dict:
    """参数白名单优先使用首次匹配的插件。发行包导出要求唯一匹配，两者不能混用。"""
    for directory, metrics in plugin_definitions():
        if collector in (str(metrics.get("plugin") or ""), str(metrics.get("collector") or "")):
            return {"dir": directory, "metrics": metrics, "ui": plugin_json(directory / "UI.json")}
    return {}


def extract_flags(text: str) -> set[str]:
    return set(FLAG_RE.findall(text or ""))


def extract_env_vars(text: str) -> set[str]:
    return set(ENV_RE.findall(text or ""))


def _ui_transform_values(ui: dict) -> set[str]:
    values = set()
    for field in ui.get("form_fields") or []:
        for key in ("transform_on_create", "transform_on_edit"):
            mapping = (field.get(key) or {}).get("mapping") or {}
            if isinstance(mapping, dict):
                for value in mapping.values():
                    if isinstance(value, str):
                        values.add(value)
                        values.update(extract_flags(value))
                    elif isinstance(value, list):
                        for item in value:
                            if isinstance(item, str):
                                values.add(item)
                                values.update(extract_flags(item))
            to_api = ((field.get(key) or {}).get("to_api") or {}).get("mapping") or {}
            if isinstance(to_api, dict):
                for value in to_api.values():
                    if isinstance(value, str):
                        values.add(value)
                        values.update(extract_flags(value))
    return {item for item in values if item}


def builtin_allowlist(collector: str) -> dict:
    collectors = load_builtin_collectors(collector)
    plugin_files = load_builtin_plugin_files(collector)
    ui = plugin_files.get("ui") or {}
    flags = set()
    env_vars = set()
    params_by_slot = {}
    for item in collectors:
        params = item.get("execute_parameters") or ""
        flags.update(extract_flags(params))
        env_vars.update(extract_env_vars(params))
        key = (item.get("node_operating_system"), item.get("cpu_architecture") or "x86_64")
        params_by_slot[key] = params
    flags.update(extract_flags(" ".join(_ui_transform_values(ui))))
    field_names = set()
    for plugin_dir in plugin_directories(collector):
        field_names.update(_form_field_names(plugin_json(plugin_dir / "UI.json")))
    if not field_names:
        field_names = _form_field_names(ui)
    return {
        "flags": flags,
        "env_vars": env_vars,
        "form_fields": field_names,
        "ui": ui,
        "params_by_slot": params_by_slot,
        "plugin_files": plugin_files,
        "collectors": collectors,
    }
