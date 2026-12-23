"""Decide URL-encoding of encrypted collect secrets from template usage."""

from __future__ import annotations

import json
import re
from pathlib import Path

from apps.monitor.constants.plugin import PluginConstants

_PLACEHOLDER = re.compile(r"\$\{([A-Za-z0-9_]+)(?:__(?:\{\{.*?\}\}|[^}]*))?\}")
_CREDENTIAL_ENCODING_URL = re.compile(
    r"""credential_encoding\s*=\s*["'][^"']*default\(\s*['"]url['"]""",
    re.IGNORECASE,
)
_FILE_TEMPLATE_CACHE: dict[tuple[str, str, str], tuple[float, list[str]]] = {}


def field_secret_names(field):
    """Return env/template names that may carry this form field's secret."""
    field = field if isinstance(field, dict) else {}
    names = []
    raw_name = str(field.get("name") or "")
    if raw_name:
        names.append(raw_name)
        if raw_name.startswith("ENV_"):
            names.append(raw_name[4:])
    transform = field.get("transform_on_edit") if isinstance(field.get("transform_on_edit"), dict) else {}
    origin = str(transform.get("origin_path") or "")
    if ".env_config." in origin:
        env_name = origin.split(".env_config.", 1)[1].split("__{{config_id}}", 1)[0]
        if env_name:
            names.append(env_name)
    elif ".content." in origin:
        path = origin.split(".content.", 1)[1]
        leaf = path.rsplit(".", 1)[-1]
        if leaf:
            names.append(leaf)
    return list(dict.fromkeys(name for name in names if name))


def secret_needs_url_encode(field, template_texts):
    """True when the secret is embedded in a URL/DSN or consumed by a URL-decoding collector.

    Returns None when templates are unavailable so callers can fall back.
    """
    if not isinstance(field, dict) or not field.get("encrypted"):
        return False
    texts = [str(item) for item in (template_texts or []) if item]
    if not texts:
        return None
    names = field_secret_names(field)
    joined = "\n".join(texts)
    if _secret_embedded_in_url_or_dsn(joined, names):
        return True
    if _collector_decodes_url_credentials(joined) and _secret_mentioned(joined, names):
        return True
    return False


def annotate_ui_secret_encoding(ui_content, template_texts, *, fallback=None):
    """Stamp ``url_encode_secret`` onto encrypted form fields and table columns."""
    content = ui_content if isinstance(ui_content, dict) else {}
    collect_type = content.get("collect_type")
    config_types = content.get("config_type")
    for key in ("form_fields", "table_columns"):
        items = content.get(key)
        if not isinstance(items, list):
            continue
        for field in items:
            if not isinstance(field, dict) or not field.get("name"):
                continue
            decided = secret_needs_url_encode(field, template_texts)
            if decided is None and callable(fallback):
                decided = bool(
                    fallback(
                        field.get("name"),
                        collect_type,
                        config_types,
                        bool(field.get("encrypted")),
                    )
                )
            elif decided is None:
                decided = False
            field["url_encode_secret"] = bool(decided)
    return content


def collect_templates_for_plugin(plugin, ui_content=None):
    """Load collect templates from DB, then builtin/enterprise plugin files."""
    texts = _templates_from_db(plugin)
    if texts:
        return texts
    return _templates_from_plugin_files(plugin, ui_content)


def _templates_from_db(plugin):
    plugin_id = getattr(plugin, "id", None)
    if plugin_id in (None, ""):
        return []
    try:
        from apps.monitor.models import MonitorPluginConfigTemplate

        rows = MonitorPluginConfigTemplate.objects.filter(plugin_id=plugin_id).values_list("content", flat=True)
        return [str(item) for item in rows if item]
    except Exception:
        return []


def _templates_from_plugin_files(plugin, ui_content):
    content = ui_content if isinstance(ui_content, dict) else {}
    collector = str(content.get("collector") or getattr(plugin, "collector", None) or "")
    collect_type = str(content.get("collect_type") or getattr(plugin, "collect_type", None) or "")
    config_types = _config_types(content)
    cache_key = (collector, collect_type, ",".join(config_types))
    roots = _plugin_roots()
    stamp = _roots_stamp(roots)
    cached = _FILE_TEMPLATE_CACHE.get(cache_key)
    if cached and cached[0] == stamp:
        return list(cached[1])
    texts = []
    for root in roots:
        if not root.exists():
            continue
        for ui_file in root.rglob("UI.json"):
            try:
                ui = json.loads(ui_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError, TypeError):
                continue
            if not isinstance(ui, dict):
                continue
            if collect_type and str(ui.get("collect_type") or "") != collect_type:
                continue
            if collector and str(ui.get("collector") or "") not in {"", collector}:
                continue
            ui_types = set(_config_types(ui))
            if config_types and ui_types and ui_types.isdisjoint(config_types):
                continue
            for path in ui_file.parent.iterdir():
                if path.suffix in {".j2", ".toml", ".yml", ".yaml"} or path.name.endswith(".toml.j2"):
                    try:
                        texts.append(path.read_text(encoding="utf-8"))
                    except OSError:
                        continue
    _FILE_TEMPLATE_CACHE[cache_key] = (stamp, list(texts))
    return texts


def _plugin_roots():
    base = Path(__file__).resolve().parents[2]
    return [
        base / "support-files" / "plugins",
        base / "enterprise" / "support-files" / "plugins",
        Path(PluginConstants.DIRECTORY),
        Path(PluginConstants.ENTERPRISE_DIRECTORY),
    ]


def _roots_stamp(roots):
    stamp = 0.0
    for root in roots:
        try:
            stamp = max(stamp, root.stat().st_mtime)
        except OSError:
            continue
    return stamp


def _config_types(content):
    raw = (content or {}).get("config_type")
    if isinstance(raw, list):
        return [str(item) for item in raw if item not in (None, "")]
    if raw not in (None, ""):
        return [str(raw)]
    return []


def _secret_mentioned(template_text, names):
    for match in _PLACEHOLDER.finditer(template_text or ""):
        if match.group(1) in names:
            return True
    for name in names:
        if name and name in (template_text or ""):
            return True
    return False


def _collector_decodes_url_credentials(template_text):
    text = template_text or ""
    if _CREDENTIAL_ENCODING_URL.search(text):
        return True
    return "credential_encoding" in text and "default('url'" in text


def _secret_embedded_in_url_or_dsn(template_text, names):
    text = template_text or ""
    for match in _PLACEHOLDER.finditer(text):
        if match.group(1) not in names:
            continue
        if _placeholder_in_url_or_dsn(text, match):
            return True
    return False


def _placeholder_in_url_or_dsn(text, match):
    left = text[max(0, match.start() - 160) : match.start()]
    right = text[match.end() : match.end() + 24]
    if re.match(r"\s*@", right):
        if re.search(r"://[^\s\"']*$", left):
            return True
        if left.rstrip().endswith(":"):
            return True
    if "://" in left and re.search(r"[?&][^=\s\"']+=$", left):
        return True
    return False
