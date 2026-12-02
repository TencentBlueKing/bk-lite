#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""社区监控插件采集探测契约门禁。

只使用 Python 标准库，不导入 Django、PyYAML，也不连接数据库或 Redis。
供 CI 与单测直接导入 ``check_collect_detect``。

事实来源是 ``server/apps/monitor/support-files/plugins/**/metrics.json``。
``support_collect_detect`` 的判定与 C0 ``resolve_support_collect_detect`` 对齐：
字段缺失视为未开启（门禁没有数据库回退值）；字段存在时只接受 JSON 布尔值，
``true`` 为开启。

已开启插件的 ``*.child.toml.j2`` 里，每个 ``${...}`` 必须落在 C0 能注入的集合：

- ``${STARGAZER_URL}``：探测锁定的云区域变量（``LOCKED_REGION_ENV_KEY``）。
- ``${node.<field>}`` / ``${node__<field>}``：``substitute_sidecar_node_variables``
  实际替换的节点字段。``node.name_b64`` / ``node.ip_b64`` 不在该路径上。
- ``${<KEY>__{{ config_id }}}``：``_build_preflight_env`` 注入的形式。
  ``KEY`` 须为大写，且要么命中敏感字段片段（``SENSITIVE_KEYS`` 子串），
  要么对应该插件 ``UI.json`` 里的表单字段 ``ENV_<KEY>``。
- ``${LISTEN_PORT}`` / ``${LISTEN_PORT_...}`` / ``${LISTEN_PORT__{{ config_id }}}``
  一律拒绝。它是 exporter 独立进程变量；即使 UI 声明了 ``ENV_LISTEN_PORT``，
  C0 探测也不会启动该进程。

未开启插件必须出现在 ``collect_detect_exemptions.json``，路径与 ``plugin`` 名精确匹配。
名单里多出来的路径、已开启却仍被豁免的插件，都会失败。

另外校验内置插件 ``UI.json`` 的 ``table_columns``。豁免只覆盖 k8s / k3s / netflow /
sflow 这 10 条永久排除路径（``UI_TABLE_EXEMPT_PATHS``）。Windows win_perf_counters
与 Phase 2 独立进程仍要校验。每个非豁免插件必须存在 ``UI.json``、内容为合法 JSON
对象，且 ``table_columns`` 是长度大于 0 的对象数组，每一项都有非空字符串 ``name``。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

# 仓库根目录的 /scripts/ 被 gitignore 排除，校验脚本放在已跟踪的 server/scripts/。
REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PLUGINS_ROOT = REPO_ROOT / "server" / "apps" / "monitor" / "support-files" / "plugins"
DEFAULT_EXEMPTIONS_PATH = Path(__file__).resolve().parent / "collect_detect_exemptions.json"

EXEMPTION_VERSION = 1
CATEGORY_WINDOWS_WIN_PERF = "windows_win_perf_counters"
CATEGORY_PHASE2_PROCESS = "phase2_standalone_process"
CATEGORY_PERMANENT = "permanent_exclusion"
ALLOWED_CATEGORIES = frozenset(
    {
        CATEGORY_WINDOWS_WIN_PERF,
        CATEGORY_PHASE2_PROCESS,
        CATEGORY_PERMANENT,
    }
)

# UI.json table_columns 门禁的永久豁免。路径与 collect_detect_exemptions.json 里
# k8s / k3s / netflow / sflow 的 10 条 permanent_exclusion 精确一致。
# Windows 三项与 Phase 2 三项不在此集合，必须校验 UI.json。
UI_TABLE_EXEMPT_PATHS = frozenset(
    {
        "Telegraf/netflow/firewall",
        "Telegraf/netflow/loadbalance",
        "Telegraf/netflow/router",
        "Telegraf/netflow/switch",
        "Telegraf/sflow/firewall",
        "Telegraf/sflow/loadbalance",
        "Telegraf/sflow/router",
        "Telegraf/sflow/switch",
        "unknown/k8s/k8s",
        "unknown/k3s/k3s",
    }
)

# collect_detect.py SENSITIVE_KEYS。_is_sensitive_key 用子串包含，而不是全等。
SENSITIVE_KEY_FRAGMENTS = (
    "password",
    "passwd",
    "token",
    "secret",
    "private_key",
    "private_key_content",
    "passphrase",
    "auth_password",
    "priv_password",
)

# collect_detect_runtime.sidecar_node_render_variables 去掉 node__ 前缀后的字段。
# Sidecar.render_template 会先把 node. 换成 node__，所以两种写法都接受。
NODE_TEMPLATE_FIELDS = frozenset(
    {
        "id",
        "cloud_region",
        "name",
        "ip",
        "ip_filter",
        "operating_system",
        "collector_configuration_directory",
    }
)

LOCKED_REGION_ENV_KEY = "STARGAZER_URL"
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PLACEHOLDER_RE = re.compile(r"\$\{((?:[^{}]|\{\{[^{}]*\}\})*)\}")
_NODE_RE = re.compile(r"^node(?:\.|__)([A-Za-z_][A-Za-z0-9_]*)$")
_CONFIG_ID_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)__\{\{\s*config_id\s*\}\}$")


@dataclass(frozen=True)
class Exemption:
    category: str
    plugin: str
    path: str
    reason: str


@dataclass(frozen=True)
class PluginRecord:
    path: str
    plugin: str
    enabled: bool
    flag_valid: bool
    directory: Path


@dataclass(frozen=True)
class GateReport:
    plugin_count: int
    enabled_count: int
    exempt_count: int
    errors: list[str]
    ui_checked: int = 0

    @property
    def ok(self) -> bool:
        return not self.errors


def is_sensitive_key(key: str) -> bool:
    """与 CollectDetectService._is_sensitive_key 相同的子串判断。"""
    lowered = str(key).lower()
    return any(fragment in lowered for fragment in SENSITIVE_KEY_FRAGMENTS)


def is_forbidden_process_env(name: str) -> bool:
    """独立进程变量。LISTEN_PORT 由 exporter 进程持有，不在 C0 探测注入契约内。"""
    return name == "LISTEN_PORT" or name.startswith("LISTEN_PORT_")


def extract_placeholders(text: str) -> tuple[list[str], list[str]]:
    """返回完整 ``${...}`` 以及未能闭合的片段。"""
    found: list[str] = []
    unclosed: list[str] = []
    cursor = 0
    for match in _PLACEHOLDER_RE.finditer(text):
        unclosed.extend(_unclosed_fragments(text[cursor : match.start()]))
        found.append(match.group(0))
        cursor = match.end()
    unclosed.extend(_unclosed_fragments(text[cursor:]))
    return found, unclosed


def placeholder_violation(token: str, env_names: set[str]) -> str | None:
    """占位符合约。返回错误码；``None`` 表示 C0 可以处理。"""
    body = token[2:-1]
    head = body.split("__", 1)[0].split(".", 1)[0]
    if is_forbidden_process_env(head) or is_forbidden_process_env(body):
        return "forbidden_listen_port"

    node_match = _NODE_RE.fullmatch(body)
    if node_match:
        if node_match.group(1) in NODE_TEMPLATE_FIELDS:
            return None
        return "unknown_placeholder"

    config_match = _CONFIG_ID_RE.fullmatch(body)
    if config_match:
        name = config_match.group(1)
        if name != name.upper() or not _ENV_KEY_RE.fullmatch(name):
            return "unknown_placeholder"
        if is_forbidden_process_env(name):
            return "forbidden_listen_port"
        if is_sensitive_key(name) or name in env_names:
            return None
        return "unknown_placeholder"

    if body == LOCKED_REGION_ENV_KEY:
        return None
    return "unknown_placeholder"


def load_exemptions(path: Path) -> tuple[list[Exemption], list[str]]:
    """读取豁免名单。结构不合法时不返回部分条目，避免半份名单放行。"""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], [f"[exemption_invalid] 找不到豁免名单 {path}"]
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return [], [f"[exemption_invalid] {path} {exc.__class__.__name__}: {exc}"]

    if not isinstance(payload, dict) or payload.get("version") != EXEMPTION_VERSION:
        return [], [f"[exemption_invalid] {path} 需要 version={EXEMPTION_VERSION} 的对象"]
    entries = payload.get("exemptions")
    if not isinstance(entries, list):
        return [], [f"[exemption_invalid] {path} 缺少 exemptions 数组"]

    exemptions: list[Exemption] = []
    errors: list[str] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        label = f"exemptions[{index}]"
        if not isinstance(entry, dict):
            errors.append(f"[exemption_invalid] {label} 必须是对象")
            continue
        category = entry.get("category")
        plugin = entry.get("plugin")
        raw_path = entry.get("path")
        reason = entry.get("reason")
        rel = _normalize_rel_path(raw_path) if isinstance(raw_path, str) else None
        entry_errors: list[str] = []
        if not isinstance(category, str) or category not in ALLOWED_CATEGORIES:
            entry_errors.append(f"[exemption_category] {label} 未知类别 {category!r}")
        if not isinstance(plugin, str) or not plugin.strip():
            entry_errors.append(f"[exemption_invalid] {label} 缺少 plugin 名")
        if rel is None:
            entry_errors.append(f"[exemption_invalid] {label} 路径不合法 {raw_path!r}")
        elif rel in seen:
            entry_errors.append(f"[exemption_duplicate] {rel}")
        else:
            seen.add(rel)
        if not isinstance(reason, str) or not reason.strip():
            entry_errors.append(f"[exemption_reason] {label} 缺少豁免原因")
        if entry_errors:
            errors.extend(entry_errors)
            continue
        exemptions.append(Exemption(category=category, plugin=plugin, path=rel, reason=reason.strip()))
    if errors:
        return [], errors
    return exemptions, []


def _discover_plugins(root: Path) -> tuple[list[PluginRecord], list[str]]:
    records: list[PluginRecord] = []
    errors: list[str] = []
    seen: set[str] = set()
    metrics_files = sorted(path for path in root.rglob("metrics.json") if path.is_file())
    for metrics_path in metrics_files:
        rel = metrics_path.parent.relative_to(root).as_posix()
        if rel in seen:
            errors.append(f"[duplicate_plugin_dir] {rel} 存在多份 metrics.json")
            continue
        seen.add(rel)
        try:
            payload = json.loads(metrics_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            errors.append(f"[invalid_json] {rel}/metrics.json {exc.__class__.__name__}: {exc}")
            continue
        if not isinstance(payload, dict):
            errors.append(f"[invalid_json] {rel}/metrics.json 顶层必须是 JSON 对象")
            continue

        plugin_name = payload.get("plugin")
        name_ok = isinstance(plugin_name, str) and bool(plugin_name.strip())
        if not name_ok:
            errors.append(f"[invalid_plugin_name] {rel}/metrics.json 缺少有效 plugin 名")
            plugin_name = plugin_name if isinstance(plugin_name, str) else ""

        flag_valid = True
        if "support_collect_detect" not in payload:
            enabled = False
        elif isinstance(payload.get("support_collect_detect"), bool):
            enabled = bool(payload["support_collect_detect"])
        else:
            flag_valid = False
            enabled = False
            errors.append(f"[invalid_flag] {rel}/metrics.json support_collect_detect 必须是 JSON 布尔值")

        records.append(
            PluginRecord(
                path=rel,
                plugin=plugin_name,
                enabled=enabled,
                flag_valid=flag_valid,
                directory=metrics_path.parent,
            )
        )
    return records, errors


def _check_enabled_templates(root: Path, record: PluginRecord) -> list[str]:
    errors: list[str] = []
    children = sorted(record.directory.glob("*.child.toml.j2"))
    if not children:
        errors.append(f"[missing_child_template] {record.path} plugin={record.plugin!r} 已开启采集探测但缺少 *.child.toml.j2")
        return errors

    env_names, ui_error = _form_env_names(record.directory)
    if ui_error:
        errors.append(f"{ui_error} {record.path}")

    for child in children:
        rel_file = child.relative_to(root).as_posix()
        try:
            text = child.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            errors.append(f"[invalid_template] {rel_file} {exc.__class__.__name__}: {exc}")
            continue
        tokens, unclosed = extract_placeholders(text)
        for fragment in unclosed:
            errors.append(f"[unclosed_placeholder] {rel_file} 含未闭合占位符 {fragment}")
        for token in tokens:
            code = placeholder_violation(token, env_names)
            if code == "forbidden_listen_port":
                errors.append(f"[forbidden_listen_port] {rel_file} 含独立进程占位符 {token}")
            elif code == "unknown_placeholder":
                errors.append(f"[unknown_placeholder] {rel_file} 含未登记占位符 {token}")
    return errors


def _form_env_names(plugin_dir: Path) -> tuple[set[str], str | None]:
    ui_path = None
    for filename in ("UI.json", "ui.json"):
        candidate = plugin_dir / filename
        if candidate.is_file():
            ui_path = candidate
            break
    if ui_path is None:
        return set(), None
    try:
        payload = json.loads(ui_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return set(), f"[invalid_ui] {ui_path.name} {exc.__class__.__name__}: {exc}"
    return _collect_env_names(payload), None


def _collect_env_names(node) -> set[str]:
    names: set[str] = set()

    def walk(value) -> None:
        if isinstance(value, dict):
            field_name = value.get("name")
            if (
                isinstance(field_name, str)
                and field_name.startswith("ENV_")
                and ("type" in value or "encrypted" in value)
            ):
                suffix = field_name[4:]
                if _ENV_KEY_RE.fullmatch(suffix):
                    names.add(suffix.upper())
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(node)
    return names


def _unclosed_fragments(fragment: str) -> list[str]:
    items: list[str] = []
    start = 0
    while True:
        index = fragment.find("${", start)
        if index < 0:
            return items
        snippet = fragment[index:].splitlines()[0][:80]
        items.append(snippet)
        start = index + 2


def _normalize_rel_path(value: str) -> str | None:
    raw = value.strip().replace("\\", "/")
    if not raw or raw.startswith("/"):
        return None
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        return None
    return "/".join(parts)


def _iter_plugin_dirs(root: Path) -> list[tuple[str, Path]]:
    """每个含 metrics.json 的插件目录只计一次。路径相对 plugins 根。"""
    seen: set[str] = set()
    items: list[tuple[str, Path]] = []
    for metrics_path in sorted(path for path in root.rglob("metrics.json") if path.is_file()):
        rel = metrics_path.parent.relative_to(root).as_posix()
        if rel in seen:
            continue
        seen.add(rel)
        items.append((rel, metrics_path.parent))
    return items


def _check_ui_table_columns(rel: str, directory: Path) -> list[str]:
    """非豁免插件的 UI.json 必须带非空 table_columns，且每列有非空 name。"""
    ui_path = directory / "UI.json"
    label = f"{rel}/UI.json"
    if not ui_path.is_file():
        return [f"[missing_ui] {label} 不存在"]
    try:
        payload = json.loads(ui_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return [f"[invalid_ui_json] {label} {exc.__class__.__name__}: {exc}"]
    if not isinstance(payload, dict):
        return [f"[invalid_ui_json] {label} 顶层必须是 JSON 对象"]
    if "table_columns" not in payload:
        return [f"[missing_table_columns] {label} 缺少 table_columns"]
    columns = payload["table_columns"]
    if not isinstance(columns, list):
        return [f"[invalid_table_columns] {label} table_columns 必须是对象数组"]
    if len(columns) == 0:
        return [f"[empty_table_columns] {label} table_columns 不能为空"]

    errors: list[str] = []
    for index, column in enumerate(columns):
        if not isinstance(column, dict):
            errors.append(f"[invalid_table_column] {label} table_columns[{index}] 必须是对象")
            continue
        name = column.get("name")
        if not isinstance(name, str) or not name.strip():
            errors.append(f"[invalid_table_column] {label} table_columns[{index}] 缺少非空字符串 name")
    return errors


def _count_metrics_files(records: list[PluginRecord], errors: list[str]) -> int:
    invalid = sum(
        1 for error in errors if error.startswith("[invalid_json]") or error.startswith("[duplicate_plugin_dir]")
    )
    return len(records) + invalid


def check_collect_detect(plugins_root: Path, exemptions_path: Path | None = None) -> GateReport:
    """校验插件目录。``errors`` 为空即通过。"""
    exemption_file = Path(exemptions_path) if exemptions_path is not None else DEFAULT_EXEMPTIONS_PATH
    exemptions, exemption_errors = load_exemptions(exemption_file)
    if exemption_errors:
        return GateReport(0, 0, 0, exemption_errors)

    root = Path(plugins_root)
    if not root.is_dir():
        return GateReport(0, 0, len(exemptions), [f"[plugins_root_missing] {root}"])

    records, errors = _discover_plugins(root)
    enabled_count = sum(1 for record in records if record.flag_valid and record.enabled)
    by_path = {record.path: record for record in records}
    exempt_by_path = {item.path: item for item in exemptions}

    for record in records:
        if not record.flag_valid:
            continue
        exemption = exempt_by_path.get(record.path)
        if record.enabled:
            if exemption is not None:
                errors.append(
                    f"[exemption_enabled] {record.path} plugin={record.plugin!r} 在豁免名单中但已开启采集探测"
                )
                if exemption.plugin != record.plugin:
                    errors.append(
                        f"[exemption_plugin_mismatch] {record.path} 豁免 plugin={exemption.plugin!r} "
                        f"实际 plugin={record.plugin!r}"
                    )
            errors.extend(_check_enabled_templates(root, record))
            continue
        if exemption is None:
            errors.append(f"[missing_exemption] {record.path} plugin={record.plugin!r} 未开启采集探测且不在豁免名单")
            continue
        if exemption.plugin != record.plugin:
            errors.append(
                f"[exemption_plugin_mismatch] {record.path} 豁免 plugin={exemption.plugin!r} "
                f"实际 plugin={record.plugin!r}"
            )

    for exemption in exemptions:
        if exemption.path not in by_path:
            errors.append(
                f"[exemption_missing_plugin] {exemption.path} plugin={exemption.plugin!r} 豁免条目指向不存在的插件"
            )

    ui_checked = 0
    for rel, directory in _iter_plugin_dirs(root):
        if rel in UI_TABLE_EXEMPT_PATHS:
            continue
        ui_checked += 1
        errors.extend(_check_ui_table_columns(rel, directory))

    return GateReport(
        plugin_count=_count_metrics_files(records, errors),
        enabled_count=enabled_count,
        exempt_count=len(exemptions),
        errors=errors,
        ui_checked=ui_checked,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验社区监控插件的采集探测契约")
    parser.add_argument("--plugins-root", type=Path, default=DEFAULT_PLUGINS_ROOT)
    parser.add_argument("--exemptions", type=Path, default=DEFAULT_EXEMPTIONS_PATH)
    args = parser.parse_args(argv)
    report = check_collect_detect(args.plugins_root, args.exemptions)
    print(
        f"plugins={report.plugin_count} enabled={report.enabled_count} "
        f"exempt={report.exempt_count} ui_checked={report.ui_checked} errors={len(report.errors)}"
    )
    for error in report.errors:
        print(error)
    if report.errors:
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
