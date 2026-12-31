"""本轮画布写入授权。

授权只根据用户原话和画布对象生成，看不到即将提交的方案。
执行时按 grants、exclude、values 核对字段；明确否定的删除另有独立否决。
"""

from __future__ import annotations

import asyncio
import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from apps.core.logger import operation_analysis_logger as logger
from apps.operation_analysis.services.dashboard_editor_catalog import field_classes as dashboard_field_classes
from apps.operation_analysis.services.dashboard_proposal_service import _VALUE_CONFIG_KEYS, user_utterance
from apps.operation_analysis.services.screen_editor_catalog import CHROME_KINDS, STYLE_OBJECTS, exclusive_chrome_fields
from apps.operation_analysis.services.screen_editor_catalog import field_classes as screen_field_classes
from apps.operation_analysis.services.screen_editor_catalog import kind_fields
from apps.operation_analysis.services.screen_proposal_service import SCROLL_KEYS

_KEEP_RE = re.compile(r"(?:不要删除|别删除|不要删|别删|勿删|不许删|不能删|不要动|别动|保留)")
_KEEP_PRONOUN_RE = re.compile(r"它们|这些|那些|上述|二者|两者")
_OBJECT_SPLIT_RE = re.compile(r"[和与、及]|以及")
_PROPERTY_REMOVE_RE = re.compile(r"(?:去掉|删除|删掉|移除|去除).{0,16}(?:边框|图例|背景|颜色|标题|图例开关)")
_CLAUSE_SPLIT_RE = re.compile(r"[，,；;。\n]")
_JSON_RE = re.compile(r"\{.*\}", re.S)
_VALUE_FIELD_HINTS = frozenset({"h", "w", "x", "y", "name", "title", "limit", "model", "color"})
_LAYOUT_VALUE_FIELDS = frozenset({"h", "w", "x", "y", "name", "title", "color", "chartType", "dataSource"})
_BASE_VALUE_FIELDS = _LAYOUT_VALUE_FIELDS | frozenset({"zIndex", "groupId", "description", "kind", "id", "i"})


def field_classes(surface: str) -> dict[str, frozenset[str]]:
    return screen_field_classes() if surface == "screen" else dashboard_field_classes()


def binding_fields(surface: str) -> frozenset[str]:
    return field_classes(surface)["binding"]


def _ident(item: dict) -> str:
    value = item.get("i") or item.get("id")
    return value if isinstance(value, str) else ""


def _name(item: dict) -> str:
    for key in ("name", "title", "content"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _component_kind(item: dict | None, surface: str) -> str:
    if not isinstance(item, dict):
        return "widget" if surface != "screen" else ""
    kind = item.get("kind")
    if isinstance(kind, str) and kind:
        return kind
    if surface != "screen" or item.get("chartType") or item.get("valueConfig"):
        return "widget"
    return ""


def _owned_fields(current: dict | None, surface: str) -> frozenset[str]:
    kind = _component_kind(current, surface)
    if surface == "screen" and kind:
        return kind_fields(kind)
    if surface != "screen":
        return kind_fields("widget") | frozenset({"name", "description", "groupId"})
    return frozenset()


def canvas_objects(canvas: dict | None, surface: str) -> list[dict]:
    if not isinstance(canvas, dict):
        return []
    key = "items" if surface == "screen" else "widgets"
    rows = []
    for item in list(canvas.get(key) or []) + list(canvas.get("groups") or []):
        if isinstance(item, dict) and _ident(item):
            rows.append(item)
    return rows


def _index(canvas: dict | None, surface: str) -> dict[str, dict]:
    stored = {}
    for item in canvas_objects(canvas, surface):
        stored[_ident(item)] = item
        name = _name(item)
        if name and name not in stored:
            stored[name] = item
    return stored


def resolve_target(token: str, canvas: dict | None, surface: str) -> str | None:
    text = str(token or "").strip()
    if not text:
        return None
    matches = []
    for item in canvas_objects(canvas, surface):
        ident = _ident(item)
        name = _name(item)
        if text == ident or text.casefold() == ident.casefold():
            matches.append(ident)
        elif name and (text == name or text.casefold() == name.casefold()):
            matches.append(ident)
    unique = list(dict.fromkeys(matches))
    return unique[0] if len(unique) == 1 else None


def _mentioned_ids(text: str, canvas: dict | None, surface: str) -> set[str]:
    found = set()
    for item in canvas_objects(canvas, surface):
        ident = _ident(item)
        name = _name(item)
        if ident and ident in text:
            resolved = resolve_target(ident, canvas, surface)
            if resolved:
                found.add(resolved)
        if name and name in text:
            resolved = resolve_target(name, canvas, surface)
            if resolved:
                found.add(resolved)
    return found


def independent_keep_ids(utterance: str, canvas: dict | None, surface: str) -> set[str]:
    """用户明确要求保留或不要删除的对象。授权漏写 exclude 时仍然生效。"""
    text = user_utterance(utterance)
    kept = set()
    mentioned = _mentioned_ids(text, canvas, surface)
    for clause in _CLAUSE_SPLIT_RE.split(text):
        match = _KEEP_RE.search(clause)
        if not match:
            continue
        tail = clause[match.end() :].strip("的了吧啊呀 「」\"“'")
        tokens = [item.strip("的了吧啊呀 ") for item in _OBJECT_SPLIT_RE.split(tail) if item.strip("的了吧啊呀 ")]
        ambiguous = False
        for token in tokens:
            if not token or _KEEP_PRONOUN_RE.fullmatch(token):
                continue
            resolved = resolve_target(token, canvas, surface)
            if resolved:
                kept.add(resolved)
                continue
            hits = [item for item in canvas_objects(canvas, surface) if _name(item) and _name(item) in token]
            unique = {resolve_target(_name(item), canvas, surface) for item in hits}
            unique.discard(None)
            if len(unique) == 1:
                kept.update(unique)
            elif unique:
                kept.update(unique)
                ambiguous = True
        if _KEEP_PRONOUN_RE.search(tail) and mentioned:
            kept.update(mentioned)
        elif ambiguous:
            kept.update(mentioned)
    return kept


def property_only_removal(utterance: str) -> bool:
    text = user_utterance(utterance)
    if not _PROPERTY_REMOVE_RE.search(text):
        return False
    for clause in _CLAUSE_SPLIT_RE.split(text):
        if re.search(r"(?:删除|删掉|移除)\s*(?:这个|那个|该)?(?:组件|图表|图)", clause) and not _PROPERTY_REMOVE_RE.search(clause):
            return False
    return True


def normalize_grant(raw: Any) -> dict | None:
    if not isinstance(raw, dict):
        return None
    grants = []
    for item in raw.get("grants") or []:
        if not isinstance(item, dict):
            continue
        target = item.get("target")
        if not isinstance(target, str) or not target.strip():
            continue
        fields = [field for field in item.get("fields") or [] if isinstance(field, str) and field]
        grants.append(
            {
                "target": target.strip(),
                "fields": fields,
                "create": item.get("create") is True,
                "delete": item.get("delete") is True or "removed" in fields or "delete" in fields,
            }
        )
    exclude = [item.strip() for item in raw.get("exclude") or [] if isinstance(item, str) and item.strip()]
    keep = [item.strip() for item in raw.get("keep") or [] if isinstance(item, str) and item.strip()]
    values = _normalize_values(raw.get("values") if isinstance(raw.get("values"), dict) else {})
    requirements = []
    for item in raw.get("requirements") or []:
        if isinstance(item, dict) and str(item.get("text") or "").strip():
            requirements.append({"id": str(item.get("id") or f"r{len(requirements) + 1}"), "text": str(item["text"]).strip()})
        elif isinstance(item, str) and item.strip():
            requirements.append({"id": f"r{len(requirements) + 1}", "text": item.strip()})
    if not grants and not exclude and not keep and not requirements:
        return None
    return {"grants": grants, "exclude": exclude, "keep": keep, "values": values, "requirements": requirements}


def _normalize_values(raw: dict) -> dict:
    if not raw:
        return {}
    nested = all(isinstance(value, dict) for value in raw.values())
    flat = any(key in _VALUE_FIELD_HINTS or not isinstance(value, dict) for key, value in raw.items())
    if nested and not flat:
        return raw
    if flat and "*" not in raw:
        return {"*": raw}
    return raw


def _grant_for(grant: dict, ident: str, canvas: dict | None, surface: str, *, existing: bool = False) -> dict | None:
    matched = []
    for item in grant.get("grants") or []:
        target = item["target"]
        if target == ident:
            matched.append(item)
            continue
        if target == "*":
            if existing and item.get("create") is True:
                allowed = [field for field in item["fields"] if field != "*" and field not in binding_fields(surface)]
                if allowed or item.get("delete"):
                    matched.append({**item, "fields": allowed, "create": False})
                continue
            matched.append(item)
            continue
        resolved = resolve_target(target, canvas, surface)
        if resolved == ident:
            matched.append(item)
    if not matched:
        return None
    fields: list[str] = []
    create = False
    delete = False
    for item in matched:
        fields.extend(item["fields"])
        create = create or item["create"]
        delete = delete or item["delete"]
    return {"fields": list(dict.fromkeys(fields)), "create": create, "delete": delete}


def _resolved_ids(tokens, canvas: dict | None, surface: str, ident: str) -> set[str]:
    found = set()
    for token in tokens or []:
        resolved = resolve_target(token, canvas, surface) or (token if token == ident else None)
        if resolved:
            found.add(resolved)
        elif token == ident:
            found.add(ident)
    return found


def _excluded(grant: dict, ident: str, canvas: dict | None, surface: str) -> bool:
    return ident in _resolved_ids(grant.get("exclude") or [], canvas, surface, ident)


def _kept(grant: dict, ident: str, canvas: dict | None, surface: str, utterance: str) -> bool:
    blocked = set(independent_keep_ids(utterance, canvas, surface))
    blocked.update(_resolved_ids(grant.get("keep") or [], canvas, surface, ident))
    return ident in blocked


def _config_fields(surface: str) -> frozenset[str]:
    keys = set(_VALUE_CONFIG_KEYS)
    if surface == "screen":
        keys.update(SCROLL_KEYS)
    classes = field_classes(surface)
    keys.update(classes["presentation"])
    keys.update(classes["binding"])
    keys.difference_update(_BASE_VALUE_FIELDS)
    keys.discard("dataSourceParams")
    keys.discard("filters")
    keys.discard("filterValues")
    return frozenset(keys)


def _split_grant_key(key: str) -> tuple[str, str, bool]:
    text = str(key or "")
    if text.startswith("valueConfig.dataSourceParams."):
        return "param", text.split(".", 2)[2], False
    if text.startswith("dataSourceParams."):
        return "param", text.split(".", 1)[1], False
    if text.startswith("valueConfig."):
        return "config", text.split(".", 1)[1], False
    return "", text, True


def _classify_grant_key(key: str, current: dict | None, surface: str) -> tuple[str, str]:
    kind, name, shorthand = _split_grant_key(key)
    if kind:
        return kind, name
    owned = _owned_fields(current, surface)
    parent = name.split(".", 1)[0]
    component_kind = _component_kind(current, surface)
    if parent in STYLE_OBJECTS:
        if parent in owned:
            return "chrome", name
        if surface == "screen" and component_kind in CHROME_KINDS:
            return "invalid", name
    if parent in owned and parent not in _BASE_VALUE_FIELDS and parent not in {"chartType", "valueConfig"}:
        return "chrome", name
    if name in _BASE_VALUE_FIELDS:
        if name == "title" and owned and "title" not in owned:
            return "invalid", name
        return "base", name
    if name == "dataSourceParams":
        return "param", name
    if surface == "screen" and component_kind in CHROME_KINDS and parent in exclusive_chrome_fields() and parent not in owned:
        return "invalid", name
    if surface == "screen" and component_kind in CHROME_KINDS and shorthand and name not in owned:
        return "invalid", name
    if surface == "screen" and component_kind in {"", "widget"} and parent in exclusive_chrome_fields() and parent not in set(_params_of(current)):
        return "invalid", name
    params = set(_params_of(current))
    is_config = name in _config_fields(surface)
    is_param = name in params
    if shorthand and is_config and is_param:
        return "ambiguous", name
    if is_config:
        return "config", name
    if is_param or shorthand:
        return "param", name
    return "config", name


def _allows(entry: dict | None, field: str, *, current: dict | None = None, surface: str = "dashboard") -> bool:
    if not entry:
        return False
    fields = entry["fields"]
    kind, name = _classify_grant_key(field, current, surface)
    if kind == "invalid":
        return False
    if "*" in fields:
        return True
    aliases = {field, name, f"valueConfig.{name}", f"dataSourceParams.{name}", f"valueConfig.dataSourceParams.{name}"}
    matched = aliases & set(fields)
    if kind in {"ambiguous", "invalid"}:
        return False
    if matched and not any(_classify_grant_key(item, current, surface)[0] in {"ambiguous", "invalid"} for item in matched):
        return True
    if kind == "chrome" and "." in name:
        parent = name.split(".", 1)[0]
        if parent in fields or f"{parent}.*" in fields:
            return True
    if kind == "param" or field == "dataSourceParams" or field.endswith("dataSourceParams"):
        if "dataSourceParams" in fields or "valueConfig.dataSourceParams" in fields:
            return True
        if any(item.startswith("dataSourceParams.") or item.startswith("valueConfig.dataSourceParams.") for item in fields):
            return (
                field == "dataSourceParams"
                or field.endswith("dataSourceParams")
                or name in {_classify_grant_key(item, current, surface)[1] for item in fields}
            )
        for item in fields:
            item_kind, item_name = _classify_grant_key(item, current, surface)
            if item_kind == "param" and (field == "dataSourceParams" or field.endswith("dataSourceParams") or item_name == name):
                return True
    short = field.split(".")[-1]
    return short in fields and _classify_grant_key(short, current, surface)[0] != "ambiguous"


def _param_name(item) -> str:
    return item.get("name") if isinstance(item, dict) and isinstance(item.get("name"), str) else ""


def _allowed_param_names(entry: dict | None, values: dict, current: dict | None = None, surface: str = "dashboard") -> set[str] | None:
    names = set()
    if entry:
        for field in entry["fields"]:
            kind, name = _classify_grant_key(field, current, surface)
            if kind == "param" and name != "dataSourceParams":
                names.add(name)
    for key in values:
        kind, name = _classify_grant_key(key, current, surface)
        if kind == "param" and name != "dataSourceParams":
            names.add(name)
    if names:
        return names
    if entry and ("*" in entry["fields"] or "dataSourceParams" in entry["fields"] or "valueConfig.dataSourceParams" in entry["fields"]):
        return None
    return None


def _params_of(item: dict | None) -> dict:
    if not isinstance(item, dict):
        return {}
    config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
    raw = config.get("dataSourceParams") if "dataSourceParams" in config else item.get("dataSourceParams")
    if raw in (None, []) and isinstance(item.get("params"), list):
        raw = item.get("params")
    found = {}
    for param in raw or []:
        name = _param_name(param)
        if name and isinstance(param, dict) and "value" in param:
            found[name] = param.get("value")
    return found


def _expected_param_value(values: dict, name: str, current: dict | None, surface: str):
    for key in (name, f"dataSourceParams.{name}", f"valueConfig.dataSourceParams.{name}"):
        if key in values and _classify_grant_key(key, current, surface) == ("param", name):
            return values[key]
    return None


def _read_classified_value(item: dict, current: dict, kind: str, name: str):
    if kind == "param":
        written_params = _params_of(item)
        stored_params = _params_of(current)
        if name in written_params:
            return written_params[name]
        return stored_params.get(name)
    before = _current_value(current, name)
    written_config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
    parent = name.split(".", 1)[0]
    if name in item or name in written_config or parent in item:
        return _current_value(item, name)
    return before


def _value_mismatch(written: dict, current: dict, values: dict, surface: str) -> dict | None:
    """明确目标值没达到时，同一组件上的其他改动不能代替这次修改。换源后旧参数值不再核对。"""
    if not values:
        return None
    written_config = written.get("valueConfig") if isinstance(written.get("valueConfig"), dict) else {}
    stored_source = _source_id(None, current)
    written_source = _source_id(written_config, written)
    source_changed = written_source is not None and stored_source is not None and written_source != stored_source
    for key, expected in values.items():
        kind, name = _classify_grant_key(key, current, surface)
        if kind == "ambiguous":
            return {"field": key, "reason": "ambiguous_field"}
        if kind == "invalid":
            return {"field": name, "reason": "invalid_field"}
        if kind == "param":
            if source_changed:
                continue
            before = _params_of(current).get(name)
            after = _read_classified_value(written, current, kind, name)
            path = f"dataSourceParams.{name}"
        else:
            before = _current_value(current, name if kind != "config" else name)
            after = _read_classified_value(written, current, kind, name)
            path = name if kind in {"base", "chrome"} else f"valueConfig.{name}"
        if not _value_ok(expected, before, after):
            return {"field": path, "reason": "value_mismatch"}
    return None


def _source_id(config: dict | None, stored: dict | None = None):
    if isinstance(config, dict) and config.get("dataSource") not in (None, ""):
        return config.get("dataSource")
    if isinstance(stored, dict):
        nested = stored.get("valueConfig") if isinstance(stored.get("valueConfig"), dict) else {}
        value = nested.get("dataSource", stored.get("dataSource"))
        if value not in (None, ""):
            return value
    return None


def _merge_params(
    submitted,
    stored,
    entry: dict | None,
    values: dict,
    *,
    source_changed: bool = False,
    current: dict | None = None,
    surface: str = "dashboard",
) -> list:
    incoming = [dict(item) for item in submitted or [] if isinstance(item, dict)]
    if source_changed:
        kept = []
        for item in incoming:
            name = _param_name(item)
            if not name:
                continue
            kept.append(item)
        return kept
    baseline = [dict(item) for item in stored or [] if isinstance(item, dict)]
    allowed = _allowed_param_names(entry, values, current, surface)
    by_name = {_param_name(item): dict(item) for item in baseline if _param_name(item)}
    order = [_param_name(item) for item in baseline if _param_name(item)]
    for item in incoming:
        name = _param_name(item)
        if not name:
            continue
        if allowed is not None and name not in allowed:
            continue
        expected = _expected_param_value(values, name, current, surface)
        before = by_name.get(name, {}).get("value")
        after = item.get("value") if "value" in item else before
        if expected is not None and not _value_ok(expected, before, after):
            continue
        merged = by_name.get(name, {"name": name})
        merged.update(item)
        by_name[name] = merged
        if name not in order:
            order.append(name)
    return [by_name[name] for name in order if name in by_name]


def _current_value(stored: dict, field: str):
    if "." in field:
        parent, child = field.split(".", 1)
        nested = stored.get(parent)
        if isinstance(nested, dict) and child in nested:
            return nested.get(child)
    if field in stored:
        return stored[field]
    if field == "content" and stored.get("kind") in {"titleFrame", "text"}:
        name = stored.get("name")
        if isinstance(name, str) and name.strip():
            return name
    config = stored.get("valueConfig") if isinstance(stored.get("valueConfig"), dict) else {}
    if field in config:
        return config[field]
    if field.startswith("valueConfig."):
        return config.get(field.split(".", 1)[1])
    return stored.get(field)


def _as_number(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return float(value) if "." in value else int(value)
        except ValueError:
            return None
    return None


def _value_ok(expected, before, after) -> bool:
    if isinstance(expected, dict) and expected.get("compare") in {"gt", "lt"}:
        left = _as_number(before)
        right = _as_number(after)
        if left is None or right is None:
            return False
        return right > left if expected["compare"] == "gt" else right < left
    return after == expected


def _item_values(grant: dict, ident: str) -> dict:
    values = grant.get("values") if isinstance(grant.get("values"), dict) else {}
    found = values.get(ident)
    if isinstance(found, dict):
        return found
    fallback = values.get("*")
    return fallback if isinstance(fallback, dict) else {}


def _strip_config(config: dict, stored: dict, entry: dict | None, values: dict, surface: str) -> dict:
    kept = {}
    stored_config = stored.get("valueConfig") if isinstance(stored.get("valueConfig"), dict) else {}
    stored_source = _source_id(stored_config, stored)
    incoming_source = _source_id(config, None)
    source_changed = incoming_source is not None and stored_source is not None and incoming_source != stored_source
    source_allowed = _allows(entry, "dataSource", current=stored, surface=surface) or _allows(
        entry, "valueConfig.dataSource", current=stored, surface=surface
    )
    for key, value in config.items():
        field = key
        before = stored_config.get(key, stored.get(key))
        if before == value:
            kept[key] = value
            continue
        if (
            _classify_grant_key(key, stored, surface)[0] == "ambiguous"
            or _classify_grant_key(f"valueConfig.{key}", stored, surface)[0] == "ambiguous"
        ):
            continue
        if (
            key != "dataSourceParams"
            and not _allows(entry, field, current=stored, surface=surface)
            and not _allows(entry, f"valueConfig.{field}", current=stored, surface=surface)
        ):
            continue
        if key == "dataSourceParams":
            if source_changed and source_allowed:
                kept[key] = _merge_params(value, [], entry, values, source_changed=True, current=stored, surface=surface)
                continue
            if not _allows(entry, field, current=stored, surface=surface) and not _allows(
                entry, f"valueConfig.{field}", current=stored, surface=surface
            ):
                continue
            kept[key] = _merge_params(
                value,
                stored_config.get("dataSourceParams") or stored.get("dataSourceParams"),
                entry,
                values,
                current=stored,
                surface=surface,
            )
            continue
        expected = None
        for alias in (field, f"valueConfig.{field}"):
            if alias in values and _classify_grant_key(alias, stored, surface)[0] == "config":
                expected = values[alias]
                break
        if expected is not None and not _value_ok(expected, before, value):
            continue
        kept[key] = value
    if source_changed and source_allowed:
        incoming_params = config.get("dataSourceParams") if "dataSourceParams" in config else []
        kept["dataSourceParams"] = _merge_params(incoming_params, [], entry, values, source_changed=True, current=stored, surface=surface)
    return kept


def _grant_removed_item(item, ident, grant, canvas, surface, utterance, next_items, stripped) -> None:
    target = ident or resolve_target(_name(item), canvas, surface)
    entry = _grant_for(grant, target or "", canvas, surface, existing=True) if target else None
    blocked = (
        not target
        or _excluded(grant, target, canvas, surface)
        or _kept(grant, target, canvas, surface, utterance)
        or property_only_removal(utterance)
        or not entry
        or not entry["delete"]
    )
    if blocked:
        stripped.append({"i": target or ident, "field": "removed"})
        return
    next_items.append(item)


def _grant_created_item(item, ident, grant, canvas, surface, next_items, stripped) -> None:
    name = _name(item)
    entry = _grant_for(grant, ident or "*", canvas, surface, existing=False)
    if not entry and name and not ident:
        entry = _grant_for(grant, name, canvas, surface, existing=False)
    if not entry:
        entry = _grant_for(grant, "*", canvas, surface, existing=False)
    if not entry or not entry["create"]:
        stripped.append({"i": ident, "field": "created"})
        return
    values = _item_values(grant, ident or "*")
    created = dict(item)
    if values.get("h") is not None and created.get("h") is not None and not _value_ok(values["h"], None, created.get("h")):
        created.pop("h", None)
        stripped.append({"i": ident, "field": "h"})
    expected_source = values.get("dataSource", values.get("valueConfig.dataSource"))
    actual_source = _source_id(created.get("valueConfig") if isinstance(created.get("valueConfig"), dict) else {}, created)
    if (
        expected_source is not None
        and actual_source is not None
        and not _value_ok(expected_source, None, actual_source)
        and str(expected_source) != str(actual_source)
    ):
        stripped.append({"i": ident, "field": "dataSource"})
        return
    next_items.append(created)


def authorize_open_item_creates(grant: dict, open_items, canvas: dict | None, surface: str, continuation: bool = False) -> dict:
    """续接时只给尚未上屏的未完成组件开放创建，其它编号不能借用这份权限。"""
    stored = {_ident(item) for item in canvas_objects(canvas, surface)}
    pending = []
    for item in open_items or []:
        if not isinstance(item, dict):
            continue
        ident = _ident(item)
        if ident and ident not in stored and item.get("created") is not True and item.get("awaitingApply") is not True:
            pending.append(item)
    if not pending:
        if not continuation:
            return grant
        grants = [{**item, "create": False} if item.get("create") else item for item in grant.get("grants") or []]
        return {**grant, "grants": grants}
    allowed = {_ident(item) for item in pending}
    grants = []
    seen = set()
    for item in grant.get("grants") or []:
        target = item["target"]
        create = item.get("create") is True
        if target == "*":
            fields = list(item.get("fields") or [])
            if create:
                fields = [field for field in fields if field != "*" and field not in binding_fields(surface)]
            grants.append({**item, "fields": fields, "create": False})
        elif create and target not in allowed:
            grants.append({**item, "create": False})
        else:
            grants.append(item)
        seen.add(target)
    for item in pending:
        ident = _ident(item)
        if ident in seen:
            grants = [{**entry, "create": True, "fields": entry["fields"] or ["*"]} if entry["target"] == ident else entry for entry in grants]
            continue
        grants.append({"target": ident, "fields": ["*"], "create": True, "delete": False})
        seen.add(ident)
    values = dict(grant.get("values") or {})
    for item in pending:
        ident = _ident(item)
        decisions = item.get("decisions") if isinstance(item.get("decisions"), dict) else {}
        current = dict(values.get(ident) or {})
        source = decisions.get("dataSource")
        if source not in (None, ""):
            current["dataSource"] = source
        for name, value in decisions.items():
            if name == "dataSource" or value in (None, ""):
                continue
            current[name] = value
        if current:
            values[ident] = current
    return {**grant, "grants": grants, "values": values}


def _allowed_style_keys(entry: dict | None, values: dict, parent: str, current: dict, surface: str) -> set[str] | None:
    names = set()
    whole = False
    sources = list(entry["fields"] if entry else []) + list(values)
    for key in sources:
        kind, name = _classify_grant_key(key, current, surface)
        if kind != "chrome":
            continue
        if name == parent:
            whole = True
        elif name.startswith(f"{parent}."):
            names.add(name.split(".", 1)[1])
    if names:
        return names
    if whole or (entry and "*" in entry["fields"]):
        return None
    return set()


def _merge_style(submitted: dict, stored, entry, values, parent: str, current: dict, surface: str) -> dict:
    baseline = dict(stored) if isinstance(stored, dict) else {}
    allowed = _allowed_style_keys(entry, values, parent, current, surface)
    merged = dict(baseline)
    for key, value in submitted.items():
        if allowed is not None and key not in allowed:
            continue
        expected = values.get(f"{parent}.{key}", values.get(parent) if isinstance(values.get(parent), dict) else None)
        if isinstance(expected, dict):
            expected = expected.get(key)
        before = baseline.get(key)
        if expected is not None and not _value_ok(expected, before, value):
            continue
        merged[key] = value
    return merged


def _grant_existing_item(item, ident, current, grant, canvas, surface, stripped) -> dict | None:
    entry = _grant_for(grant, ident, canvas, surface, existing=True)
    values = _item_values(grant, ident)
    written = {"i": ident} if surface != "screen" else {"id": ident}
    if surface == "screen" and item.get("kind"):
        written["kind"] = item["kind"]
    changed = False
    for field, value in item.items():
        if field in {"i", "id", "kind"}:
            continue
        if field == "valueConfig" and isinstance(value, dict):
            config = _strip_config(value, current, entry, values, surface)
            stored_config = current.get("valueConfig") if isinstance(current.get("valueConfig"), dict) else {}
            delta = {key: inner for key, inner in config.items() if stored_config.get(key) != inner and current.get(key) != inner}
            if delta:
                written["valueConfig"] = delta
                changed = True
            elif value:
                stripped.append({"i": ident, "field": "valueConfig"})
            continue
        if field in STYLE_OBJECTS and isinstance(value, dict):
            merged = _merge_style(value, current.get(field), entry, values, field, current, surface)
            before = current.get(field) if isinstance(current.get(field), dict) else {}
            if merged != before:
                written[field] = merged
                changed = True
            elif value:
                stripped.append({"i": ident, "field": field})
            continue
        before = _current_value(current, field)
        if before == value:
            continue
        if _classify_grant_key(field, current, surface)[0] == "invalid" or not _allows(entry, field, current=current, surface=surface):
            stripped.append({"i": ident, "field": field})
            continue
        expected = values.get(field)
        if expected is None and f"valueConfig.{field}" in values:
            expected = values.get(f"valueConfig.{field}")
        if expected is not None and not _value_ok(expected, before, value):
            stripped.append({"i": ident, "field": field})
            continue
        written[field] = value
        changed = True
    return written if changed else None


def _stored_groups(canvas: dict | None) -> dict[str, dict]:
    found = {}
    if not isinstance(canvas, dict):
        return found
    for item in list(canvas.get("groups") or []):
        if isinstance(item, dict) and _ident(item):
            found[_ident(item)] = item
    for item in list(canvas.get("widgets") or []) + list(canvas.get("items") or []):
        if isinstance(item, dict) and _ident(item) and (item.get("itemType") == "group" or item.get("type") == "group"):
            found.setdefault(_ident(item), item)
    return found


def _canvas_group_ids(canvas: dict | None) -> set[str]:
    return set(_stored_groups(canvas))


def _grant_allows_widget_create(grant: dict | None) -> bool:
    return any(isinstance(item, dict) and item.get("create") is True and item.get("target") == "*" for item in (grant or {}).get("grants") or [])


def _grant_new_group(item, ident, grant, canvas, surface, stripped, allow_build_groups) -> dict:
    written = {"i": ident} if ident else {}
    name = item.get("name")
    if isinstance(name, str) and name.strip():
        written["name"] = name
    current = {"i": ident, "itemType": "group", **written}
    entry = _grant_for(grant, ident or "*", canvas, surface, existing=False)
    if not entry:
        entry = _grant_for(grant, "*", canvas, surface, existing=False)
    for field, value in item.items():
        if field in {"i", "id", "name", "removed"}:
            continue
        if allow_build_groups or _allows(entry, field, current=current, surface=surface):
            written[field] = value
            continue
        stripped.append({"i": ident, "field": field})
    return written


def _grant_groups(groups_in, grant, canvas, surface, utterance, stripped, layout) -> list:
    groups = []
    stored_groups = _stored_groups(canvas)
    stored = set(stored_groups)
    referenced = {
        item.get("groupId") for item in layout or [] if isinstance(item, dict) and isinstance(item.get("groupId"), str) and item.get("groupId")
    }
    allow_build_groups = _grant_allows_widget_create(grant)
    for item in groups_in:
        if not isinstance(item, dict):
            continue
        ident = _ident(item)
        if item.get("removed") is True:
            entry = _grant_for(grant, ident, canvas, surface, existing=True)
            if (
                not ident
                or _excluded(grant, ident, canvas, surface)
                or _kept(grant, ident, canvas, surface, utterance)
                or not entry
                or not entry["delete"]
            ):
                stripped.append({"i": ident, "field": "removed"})
                continue
            groups.append(item)
            continue
        if ident and ident in stored:
            if _excluded(grant, ident, canvas, surface):
                stripped.append({"i": ident, "field": "exclude"})
                continue
            written = _grant_existing_item(item, ident, stored_groups[ident], grant, canvas, surface, stripped)
            if written is not None:
                groups.append(written)
            continue
        if ident and ident not in stored and not allow_build_groups and ident not in referenced:
            stripped.append({"i": ident, "field": "created"})
            continue
        if ident and ident not in stored:
            groups.append(_grant_new_group(item, ident, grant, canvas, surface, stripped, allow_build_groups))
            continue
        groups.append(item)
    return groups


def _drop_dangling_group_ids(layout, groups, canvas, stripped) -> list:
    allowed = _canvas_group_ids(canvas)
    for item in groups or []:
        if isinstance(item, dict) and item.get("removed") is not True and _ident(item):
            allowed.add(_ident(item))
        elif isinstance(item, dict) and item.get("removed") is True and _ident(item):
            allowed.discard(_ident(item))
    next_layout = []
    for item in layout or []:
        if not isinstance(item, dict):
            continue
        group_id = item.get("groupId")
        if isinstance(group_id, str) and group_id and group_id not in allowed:
            written = dict(item)
            written.pop("groupId", None)
            stripped.append({"i": _ident(item), "field": "groupId"})
            if any(key not in {"i", "id"} for key in written):
                next_layout.append(written)
            continue
        next_layout.append(item)
    return next_layout


def _canvas_grant_allows_top(grant, top, canvas, surface) -> bool:
    for item in grant.get("grants") or []:
        if item.get("target") not in {"*", top}:
            continue
        entry = _grant_for(grant, item["target"], canvas, surface, existing=True)
        if _allows(entry, top):
            return True
    return False


def _grant_top_fields(result, proposal, grant, canvas, surface, stripped) -> None:
    for top in ("filters", "filterValues", "refreshInterval", "otherConfig", "viewport", "decorations", "name", "description"):
        if top not in proposal:
            continue
        if not _canvas_grant_allows_top(grant, top, canvas, surface):
            if canvas and canvas.get(top) != proposal.get(top):
                result.pop(top, None)
                stripped.append({"field": top})


def apply_write_grant(
    proposal: dict,
    grant: dict,
    *,
    surface: str,
    canvas: dict | None,
    utterance: str,
    create_ids: set[str] | None = None,
) -> dict:
    """按授权剔除未授权变化。exclude 禁止改属性，keep 只禁止删除。"""
    grant = normalize_grant(grant) or {"grants": [], "exclude": [], "keep": [], "values": {}, "requirements": []}
    key = "items" if surface == "screen" else "layout"
    stored_items = {_ident(item): item for item in canvas_objects(canvas, surface)}
    next_items = []
    stripped = []
    for item in proposal.get(key) or []:
        if not isinstance(item, dict):
            continue
        ident = _ident(item)
        current = stored_items.get(ident)
        if current is None and ident:
            current = stored_items.get(resolve_target(ident, canvas, surface) or "")
        if item.get("removed") is True:
            _grant_removed_item(item, ident, grant, canvas, surface, utterance, next_items, stripped)
            continue
        if current is None:
            if create_ids is not None and ident not in create_ids:
                stripped.append({"i": ident, "field": "created"})
                continue
            _grant_created_item(item, ident, grant, canvas, surface, next_items, stripped)
            continue
        if _excluded(grant, ident, canvas, surface):
            stripped.append({"i": ident, "field": "exclude"})
            continue
        written = _grant_existing_item(item, ident, current, grant, canvas, surface, stripped)
        mismatch = _value_mismatch(written or item, current, _item_values(grant, ident), surface)
        if mismatch:
            stripped.append({"i": ident, **mismatch})
            written = None
        if written is not None:
            next_items.append(written)
    result = dict(proposal)
    result.pop("grants", None)
    result.pop("exclude", None)
    result.pop("values", None)
    result.pop("requirements", None)
    result.pop("grant", None)
    result[key] = next_items
    if surface != "screen" and isinstance(proposal.get("groups"), list):
        result["groups"] = _grant_groups(proposal["groups"], grant, canvas, surface, utterance, stripped, result[key])
        result[key] = _drop_dangling_group_ids(result[key], result["groups"], canvas, stripped)
    elif surface != "screen":
        result[key] = _drop_dangling_group_ids(result[key], [], canvas, stripped)
    _grant_top_fields(result, proposal, grant, canvas, surface, stripped)
    result["_stripped"] = stripped
    return result


def bind_grant_targets(grant: dict, canvas: dict | None, surface: str, utterance: str = "") -> dict:
    """把授权里的组件名收成画布编号，页面只按编号核对。"""
    bound = []
    for item in grant.get("grants") or []:
        target = item["target"]
        if target != "*":
            target = resolve_target(target, canvas, surface) or target
        bound.append({**item, "target": target})
    exclude = [resolve_target(token, canvas, surface) or token for token in grant.get("exclude") or []]
    keep = [resolve_target(token, canvas, surface) or token for token in grant.get("keep") or []]
    for ident in independent_keep_ids(utterance, canvas, surface):
        if ident not in keep:
            keep.append(ident)
    values = {}
    for key, value in (grant.get("values") or {}).items():
        values[resolve_target(str(key), canvas, surface) or key] = value
    return {**grant, "grants": bound, "exclude": exclude, "keep": keep, "values": values}


_NESTED_VALUE_PARENTS = STYLE_OBJECTS | frozenset({"valueConfig", "dataSourceParams"})


def _flatten_expected(expected_map: dict) -> dict:
    flat = {}
    if not isinstance(expected_map, dict):
        return flat
    for key, value in expected_map.items():
        parent = str(key).split(".", 1)[0]
        if isinstance(value, dict) and value.get("compare") not in {"gt", "lt"} and parent in _NESTED_VALUE_PARENTS:
            for child, inner in value.items():
                flat[f"{key}.{child}"] = inner
            continue
        flat[key] = value
    return flat


def _expected_for_field(flat: dict, field: str, current: dict | None, surface: str):
    kind, name = _classify_grant_key(field, current, surface)
    candidates = [field, name, f"valueConfig.{name}", f"dataSourceParams.{name}"]
    if "." in field:
        candidates.append(field.split(".", 1)[1])
    for key in candidates:
        if key in flat:
            return True, flat[key]
    return False, None


def _baseline_value(current: dict, key: str, surface: str):
    kind, name = _classify_grant_key(key, current, surface)
    if kind in {"ambiguous", "invalid"}:
        return False, None
    if kind == "param":
        params = _params_of(current)
        if name not in params:
            return False, None
        return True, params.get(name)
    if "." in name:
        parent, child = name.split(".", 1)
        nested = current.get(parent)
        if not isinstance(nested, dict) or child not in nested:
            return False, None
        return True, nested.get(child)
    if name in current:
        return True, current.get(name)
    if name == "content" and current.get("kind") in {"titleFrame", "text"}:
        if isinstance(current.get("content"), str):
            return True, current.get("content")
        stored_name = current.get("name")
        if isinstance(stored_name, str) and stored_name.strip():
            return True, stored_name
        return False, None
    config = current.get("valueConfig") if isinstance(current.get("valueConfig"), dict) else {}
    if name in config:
        return True, config.get(name)
    if name.startswith("valueConfig."):
        child = name.split(".", 1)[1]
        if child in config:
            return True, config.get(child)
    return False, None


def grant_unmet_pending(grant: dict, canvas: dict | None, surface: str) -> list[dict]:
    """本轮授权里尚未核对或尚未达到的目标。缺基线、创建、删除和比较型目标都算未完成。"""
    grant = normalize_grant(grant) or {}
    pending = []
    objects = canvas_objects(canvas, surface)
    key = "items" if surface == "screen" else "widgets"
    if not objects and (not isinstance(canvas, dict) or canvas.get(key) != []):
        return [{"field": "baseline"}]
    stored = {_ident(item): item for item in objects}
    values = grant.get("values") if isinstance(grant.get("values"), dict) else {}
    grants = grant.get("grants") or []
    if not grants:
        return []
    for item in grants:
        ident = item.get("target")
        if item.get("create"):
            pending.append({"i": ident, "field": "create"})
            continue
        if item.get("delete"):
            pending.append({"i": ident, "field": "removed"})
            continue
        if ident == "*":
            pending.append({"i": "*", "field": "target"})
            continue
        resolved = resolve_target(str(ident), canvas, surface) or ident
        current = stored.get(resolved)
        if not isinstance(current, dict):
            pending.append({"i": ident, "field": "target"})
            continue
        fields = item.get("fields") or []
        if not fields or "*" in fields:
            pending.append({"i": resolved, "field": "*"})
            continue
        expected_map = values.get(resolved) or values.get(ident) or values.get(str(ident)) or {}
        flat = _flatten_expected(expected_map if isinstance(expected_map, dict) else {})
        for field in fields:
            checks = [field]
            if field in {"dataSourceParams", "valueConfig.dataSourceParams"}:
                param_keys = [key for key in flat if _classify_grant_key(key, current, surface)[0] == "param"]
                checks = param_keys or [field]
            for check in checks:
                found, expected = _expected_for_field(flat, check, current, surface)
                if not found:
                    pending.append({"i": resolved, "field": check})
                    continue
                if isinstance(expected, dict) and expected.get("compare") in {"gt", "lt"}:
                    pending.append({"i": resolved, "field": check})
                    continue
                present, before = _baseline_value(current, check, surface)
                if not present or before != expected:
                    pending.append({"i": resolved, "field": check})
    return pending


def grant_values_already_met(grant: dict, canvas: dict | None, surface: str) -> bool:
    """只有本轮授权目标全部核对且基线已达到时，才算已经满足。"""
    grant = normalize_grant(grant) or {}
    if not (grant.get("grants") or []):
        return False
    return not grant_unmet_pending(grant, canvas, surface)


def grant_has_writes(proposal: dict, surface: str) -> bool:
    key = "items" if surface == "screen" else "layout"
    if any(isinstance(item, dict) for item in proposal.get(key) or []):
        return True
    if surface != "screen" and any(isinstance(item, dict) for item in proposal.get("groups") or []):
        return True
    return any(
        field in proposal for field in ("filters", "filterValues", "refreshInterval", "otherConfig", "viewport", "decorations", "name", "description")
    )


def _chart_type(item: dict) -> str:
    chart = item.get("chartType")
    if isinstance(chart, str) and chart:
        return chart
    config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
    chart = config.get("chartType")
    return chart if isinstance(chart, str) and chart else ""


def canvas_brief(canvas: dict | None, surface: str) -> list[dict]:
    selected = ""
    group_ids = set()
    if isinstance(canvas, dict):
        selected = str(canvas.get("selectedId") or canvas.get("selectedItemId") or "")
        group_ids = {_ident(item) for item in canvas.get("groups") or [] if isinstance(item, dict) and _ident(item)}
    rows = []
    for item in canvas_objects(canvas, surface):
        ident = _ident(item)
        row = {"id": ident, "name": _name(item), "selected": ident == selected}
        if ident in group_ids or item.get("itemType") == "group" or item.get("type") == "group":
            row["kind"] = "group"
        else:
            kind = _component_kind(item, surface)
            if kind:
                row["kind"] = kind
            chart = _chart_type(item)
            if kind == "widget" and chart:
                row["chartType"] = chart
        rows.append(row)
    return rows


def _kind_field_prompt(surface: str) -> str:
    if surface != "screen":
        return "仪表盘组件标题写 name，展示配置写 valueConfig 下的字段。\n"
    rows = []
    for kind in ("widget", "titleFrame", "text", "clock", "decoration", "shape"):
        fields = ", ".join(sorted(kind_fields(kind)))
        rows.append(f"{kind}：{fields}")
    return (
        "按组件 kind 授权真实字段，不要把一种组件的字段套到另一种上。"
        "标题框和文本的可见文字写 content，不要写 title。"
        "样式子属性写 textStyle.align、shapeStyle.borderWidth 这类路径，不要因为改一个子属性就授权整个样式对象。\n" + "；".join(rows) + "\n"
    )


def grant_prompt(utterance: str, canvas: dict | None, surface: str, pending: list | None = None) -> str:
    classes = field_classes(surface)
    return (
        "根据用户原话和当前画布对象，给出本轮允许的操作授权。不要假设即将提交的方案，也不要读取方案。\n"
        "只输出 JSON，字段为 grants、exclude、keep、values、requirements。\n"
        'grants 每项含 target（组件编号）、fields（允许改的字段，全部可写时用 ["*"]）、'
        '新建时 create 为 true，删除时 delete 为 true。新建组件时 target 写 "*"。'
        "用户要求给组件分组时，授权这些组件的 groupId。完成归属所需的分组随这次操作一起成立，不要把分组写成组件创建。\n"
        'exclude 是不能改任何属性的对象编号。keep 是不能删除但仍可改已授权属性的对象编号。values 按对象编号书写，例如 {"cpu": {"h": 20}} 或 {"cpu": {"h": {"compare": "gt"}}}。'
        "普通组件配置写 valueConfig.autoScroll、valueConfig.displayLimit 这类路径，查询参数写 dataSourceParams.limit。"
        "简写 autoScroll、limit 仍可核对；同一名称既是组件配置又是查询参数时必须写完整路径。\n"
        f"{_kind_field_prompt(surface)}"
        "requirements 列出用户要完成的业务需求。\n"
        "用户没指定图表或布局时，开放搭建或整理可以授权相应展示字段，不要因为没说字段名就收成空授权。\n"
        "绑定类字段只有用户要求改数据、筛选或口径时才授权。\n"
        f"展示类字段：{sorted(classes['presentation'])}\n"
        f"绑定类字段：{sorted(classes['binding'])}\n"
        f"画布对象：{json.dumps(canvas_brief(canvas, surface), ensure_ascii=False)}\n"
        f"待补字段：{json.dumps(pending or [], ensure_ascii=False)}\n"
        f"用户原话：\n{user_utterance(utterance)}"
    )


def _parse_grant_text(raw: str) -> dict | None:
    text = str(raw or "").strip()
    match = _JSON_RE.search(text)
    if not match:
        return None
    try:
        payload = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return normalize_grant(payload)


def _invoke_grant(request, prompt: str) -> str:
    from apps.opspilot.metis.llm.common.llm_client_factory import LLMClientFactory

    messages = [{"role": "user", "content": prompt}]

    def _call():
        return LLMClientFactory.invoke_isolated(request, messages)

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return _call()
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_call).result()


def obtain_write_grant(
    utterance: str,
    canvas: dict | None,
    *,
    surface: str,
    config: dict | None = None,
    pending: list | None = None,
    prior: dict | None = None,
) -> dict | None:
    configurable = config.get("configurable") if isinstance(config, dict) else {}
    injected = normalize_grant((configurable or {}).get("analysis_write_grant"))
    if injected:
        return injected
    token = (configurable or {}).get("_analysis_request_token")
    cached_slot = (configurable or {}).get("_analysis_write_grant_cache")
    if isinstance(cached_slot, dict) and token and cached_slot.get("token") == token:
        cached = normalize_grant(cached_slot.get("grant"))
        if cached:
            return cached
    if isinstance(prior, dict) and token and prior.get("requestToken") == token:
        cached = normalize_grant(prior.get("grant"))
        if cached:
            return cached
    request = (configurable or {}).get("graph_request")
    if request is None or not getattr(request, "model", None):
        return None
    try:
        raw = _invoke_grant(request, grant_prompt(utterance, canvas, surface, pending))
    except Exception as exc:
        logger.error(
            "event=analysis_write_grant_failed failed_stage=grant error_type=%s",
            type(exc).__name__,
            exc_info=(RuntimeError, RuntimeError("analysis write grant failed"), exc.__traceback__),
        )
        return None
    grant = _parse_grant_text(raw if isinstance(raw, str) else "")
    if grant and token and isinstance(configurable, dict):
        configurable["_analysis_write_grant_cache"] = {"token": token, "grant": grant}
    return grant
