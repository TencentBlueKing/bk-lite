"""重新下发时补齐启动环境变量，并把已落盘的配置键还原成模板变量。

启动命令用 string.Template，只认裸键 ``$NAME``。``get_node_config_env`` 合并主配置和
子配置时不剥 ``NAME__<config_id>`` 后缀，所以只补后缀键时 ``$IS_ASM`` 仍会原样传给进程。
新建任务把裸键写在主配置、后缀键写在子配置。重新下发按同样的形状补缺失键。
"""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import parse_qs, unquote, urlsplit

_EXECUTE_PLACEHOLDER = re.compile(
    r"\$(?:(?P<escaped>\$)|(?P<named>[_A-Za-z][_A-Za-z0-9]*)|\{(?P<braced>[_A-Za-z][_A-Za-z0-9]*)\})"
)
_JINJA_PLACEHOLDER = re.compile(r"\{\{.*?\}\}")
_LIST_ASSIGNMENT = re.compile(
    r'(?P<key>urls|servers)\s*=\s*\[\s*"(?P<expr>\{\{\s*[^{}]+?\}\})"\s*,?\s*\]',
    re.S,
)
_SCALAR_ASSIGNMENT = re.compile(
    r'(?P<key>address)\s*=\s*"(?P<expr>\{\{\s*[A-Za-z_][A-Za-z0-9_]*\s*\}\})"'
)
_VAR_EXPR = re.compile(r"^\{\{\s*(?P<var>[A-Za-z_][A-Za-z0-9_]*)\s*(?:\|(?P<filters>.*?))?\}\}$", re.S)
_DEFAULT_VAR = re.compile(r"default\(\s*(?P<var>[A-Za-z_][A-Za-z0-9_]*)")
_PROCESS_COMMENT = re.compile(r"No ports configured for process (.+?);")
_YAML_SCALAR = re.compile(
    r"(?m)^(?P<key>[A-Za-z_][A-Za-z0-9_]*)\s*:\s*"
    r"(?:'\{\{\s*(?P<quoted>[A-Za-z_][A-Za-z0-9_]*)\b.*?\}\}'"
    r"|\{\{\s*(?P<bare>[A-Za-z_][A-Za-z0-9_]*)\b.*?\}\})"
)
_MYSQL_DSN = re.compile(
    r"^(?P<user>[^:@]*):(?P<password>[^@]*)@tcp\((?P<host>.+):(?P<port>\d+)\)"
)
_SENSITIVE_NAME_PARTS = ("password", "token", "secret", "private_key")


def parse_execute_placeholders(execute_parameters) -> list[str]:
    """按 string.Template 的规则取出 ``$NAME`` / ``${NAME}``。``$$`` 是转义，不是变量。"""
    names: list[str] = []
    seen: set[str] = set()
    for match in _EXECUTE_PLACEHOLDER.finditer(execute_parameters or ""):
        name = match.group("named") or match.group("braced")
        if not name or name in seen:
            continue
        seen.add(name)
        names.append(name)
    return names


def plan_missing_env(placeholders, stored_env, config_id, fields, *, is_child: bool, sibling_envs=None) -> dict:
    """返回要补进已存 env 的键。已有裸键或后缀键时不覆盖；敏感空默认不写入。

    主配置补裸键时，同实例子配置上的 ``NAME__<子配置id>`` 也算已有值。
    子配置没有这个键时，才用 UI 新建默认。
    """
    stored = stored_env if isinstance(stored_env, dict) else {}
    additions = {}
    for name in placeholders or []:
        if _sensitive_name(name):
            continue
        bare_found, bare_value, suffix_found, suffix_value = _lookup_env(stored, name, config_id)
        if is_child:
            if suffix_found:
                continue
            value = bare_value if bare_found else _safe_create_value(_field_for(fields, name))
            if value is None:
                continue
            additions[_suffix_key(name, config_id)] = value
            continue
        if bare_found:
            continue
        if suffix_found:
            value = suffix_value
        else:
            sibling_value = _explicit_sibling_suffix(name, sibling_envs)
            value = sibling_value if sibling_value is not _MISSING else _safe_create_value(_field_for(fields, name))
        if value is None:
            continue
        additions[name] = value
    return additions


def merge_missing_env(stored_env, additions) -> dict | None:
    """带上完整已存 env 再加缺失键。只传缺失键时，合并会按新字典的键丢掉旧键。"""
    if not additions:
        return None
    if not isinstance(stored_env, dict):
        return None
    merged = dict(stored_env)
    merged.update(additions)
    return merged


def restore_disk_template_variables(template: str, context: dict, raw_content: str, instance) -> None:
    """把 flatten 对不上的落盘键填回 Jinja 变量。已是 ``{{ ... }}`` 的值不再代入。"""
    if not isinstance(context, dict):
        return
    template = template or ""
    document = _load_toml_document(raw_content)
    _restore_yaml_scalars(template, context, raw_content)
    _restore_simple_assignments(template, context, instance)
    _lift_http_headers(context)
    _restore_request_fields(template, context)
    _restore_nginx_vts(template, context, document)
    _restore_conditional_sections(template, context, raw_content or "")
    _restore_process_ports(template, context, document, raw_content or "")
    _restore_minio(template, context)
    _restore_endpoint_parts(template, context, instance)
    _restore_interval(context, instance)
    _drop_unresolved_durations(context)


def merged_env_for_redispatch(config_obj, stored_env, sibling_envs=None) -> dict | None:
    """按当前采集器启动参数和插件 UI 默认值，算出要写回的完整 env。没有可补的键时返回 None。"""
    if not isinstance(stored_env, dict):
        return None
    placeholders = _placeholders_for_config(config_obj)
    if not placeholders:
        return None
    additions = plan_missing_env(
        placeholders,
        stored_env,
        getattr(config_obj, "id", ""),
        _ui_fields(config_obj),
        is_child=bool(getattr(config_obj, "is_child", False)),
        sibling_envs=sibling_envs,
    )
    return merge_missing_env(stored_env, additions)


def sibling_child_envs(node_mgmt, config_obj) -> list:
    """同一实例、同一插件的子配置 ``(id, env_config)``。主配置用它们的后缀键补裸键。"""
    if getattr(config_obj, "is_child", False) or node_mgmt is None:
        return []
    from apps.monitor.models import CollectConfig

    instance_id = getattr(config_obj, "monitor_instance_id", None) or getattr(
        getattr(config_obj, "monitor_instance", None), "id", None
    )
    plugin_id = getattr(config_obj, "monitor_plugin_id", None) or getattr(
        getattr(config_obj, "monitor_plugin", None), "id", None
    )
    if not instance_id or not plugin_id:
        return []
    ids = list(
        CollectConfig.objects.filter(
            monitor_instance_id=instance_id,
            monitor_plugin_id=plugin_id,
            is_child=True,
        ).values_list("id", flat=True)
    )
    if not ids:
        return []
    rows = node_mgmt.get_child_configs_by_ids(list(ids)) or []
    return [(row.get("id"), row.get("env_config")) for row in rows if isinstance(row, dict)]


def _placeholders_for_config(config_obj) -> list[str]:
    from apps.node_mgmt.models.sidecar import Collector

    plugin = getattr(config_obj, "monitor_plugin", None)
    names = []
    for raw in (
        getattr(config_obj, "collector", None),
        getattr(plugin, "collector", None) if plugin is not None else None,
        getattr(plugin, "name", None) if plugin is not None else None,
    ):
        text = str(raw or "").strip()
        if text and text not in names:
            names.append(text)
    if not names:
        return []
    texts = Collector.objects.filter(name__in=names).values_list("execute_parameters", flat=True)
    ordered: list[str] = []
    seen: set[str] = set()
    for text in texts:
        for name in parse_execute_placeholders(text):
            if name in seen:
                continue
            seen.add(name)
            ordered.append(name)
    return ordered


def _ui_fields(config_obj) -> list:
    from apps.monitor.models import MonitorPluginUITemplate

    plugin = getattr(config_obj, "monitor_plugin", None)
    plugin_id = getattr(plugin, "id", None) or getattr(config_obj, "monitor_plugin_id", None)
    if not plugin_id:
        return []
    content = (
        MonitorPluginUITemplate.objects.filter(plugin_id=plugin_id).values_list("content", flat=True).first()
    )
    return list(_iter_fields(content))


def _iter_fields(content):
    if isinstance(content, list):
        fields = content
    elif isinstance(content, dict):
        fields = content.get("form_fields") or content.get("fields") or []
    else:
        return
    for field in fields:
        if not isinstance(field, dict):
            continue
        yield field
        for child in field.get("children") or field.get("fields") or []:
            if isinstance(child, dict):
                yield child


def _field_for(fields, name):
    target = f"ENV_{name}".upper()
    for field in fields or []:
        if str(field.get("name") or "").upper() == target:
            return field
    return None


def _safe_create_value(field):
    """按新建任务的 transform_on_create 得到要写入 env 的字符串。没有安全默认时不补。"""
    if not isinstance(field, dict) or "default_value" not in field:
        return None
    value = _apply_create_transform(field.get("default_value"), field.get("transform_on_create") or {})
    if value is None:
        return None
    if field.get("required") and value == "":
        return None
    if _sensitive_name(str(field.get("name") or "")) and value == "":
        return None
    return value


def _apply_create_transform(value, transform: dict):
    transformed = value
    if transform.get("mapping"):
        mapped = _map_create_value(transformed, transform["mapping"])
        if mapped is _MISSING:
            if isinstance(transformed, bool):
                return None
        else:
            transformed = mapped
    elif isinstance(transformed, bool):
        return None
    if transformed is None:
        return None
    kind = transform.get("type")
    if kind == "number":
        transformed = _as_number(transformed)
    elif kind == "string":
        transformed = str(transformed)
    if transform.get("suffix") not in (None, "") and transformed not in (None, ""):
        transformed = f"{transformed}{transform['suffix']}"
    if transform.get("flag"):
        return _format_optional_flag(transformed, transform["flag"])
    if isinstance(transformed, bool):
        return None
    if transformed is None:
        return None
    return transformed if isinstance(transformed, str) else str(transformed)


_MISSING = object()


def _map_create_value(value, mapping):
    for source, target in mapping.items():
        if value == _mapping_source(source):
            return "" if target is None else str(target)
    return _MISSING


def _mapping_source(source):
    text = str(source)
    if text == "true":
        return True
    if text == "false":
        return False
    number = _as_number(text)
    if number is not None and str(number) == text:
        return number
    return source


def _as_number(value):
    if isinstance(value, bool) or value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    if text.isdigit() or (text.startswith("-") and text[1:].isdigit()):
        return int(text)
    try:
        number = float(text)
    except ValueError:
        return None
    return number


def _format_optional_flag(value, flag: str) -> str:
    """与接入页 formatOptionalFlag 一致：空值写成空串，0 仍是有效参数。"""
    if value is None:
        return ""
    text = str(value).strip()
    if text == "":
        return ""
    return f"{flag} {text}"


def _explicit_sibling_suffix(name, sibling_envs):
    """子配置上的同名后缀键。没有键返回 ``_MISSING``；有键则空串也算明确值。

    多个子配置不一致时，优先用非空值，避免把已经打开的开关补成默认关闭。
    """
    if not sibling_envs:
        return _MISSING
    found = []
    for config_id, env in sibling_envs:
        if not isinstance(env, dict):
            continue
        _bare_found, _bare_value, suffix_found, suffix_value = _lookup_env(env, name, config_id)
        if suffix_found and suffix_value is not None:
            found.append((str(config_id or ""), suffix_value))
    if not found:
        return _MISSING
    found.sort(key=lambda item: item[0])
    for _config_id, value in found:
        if value not in ("",):
            return value
    return found[0][1]


def _lookup_env(env: dict, name: str, config_id):
    bare_found = False
    suffix_found = False
    bare_value = None
    suffix_value = None
    suffix = _suffix_key(name, config_id)
    for key, value in env.items():
        normalized = str(key).upper()
        if normalized == name.upper():
            bare_found = True
            bare_value = value
        elif normalized == suffix:
            suffix_found = True
            suffix_value = value
    return bare_found, bare_value, suffix_found, suffix_value


def _suffix_key(name: str, config_id) -> str:
    return f"{name.upper()}__{str(config_id or '').upper()}"


def _sensitive_name(name: str) -> bool:
    lowered = str(name or "").lower()
    return any(part in lowered for part in _SENSITIVE_NAME_PARTS)


def _is_unresolved(value) -> bool:
    return isinstance(value, str) and bool(_JINJA_PLACEHOLDER.search(value))


def _restore_yaml_scalars(template: str, context: dict, raw_content: str):
    """YAML 顶层 ``key: {{ var }}`` 不在 toml flatten 的 config 段里，要从正文填回。

    密码只认正文里的明文。env 里的同名值是密文，不能写进探针要读的正文，也不在这里加密。
    已是 ``{{ ... }}`` 的值不代入，也不另编一个密码。
    """
    assignments = list(_YAML_SCALAR.finditer(template or ""))
    if not assignments:
        return
    document = _load_yaml_document(raw_content)
    if not isinstance(document, dict):
        document = {}
    for match in assignments:
        var = match.group("quoted") or match.group("bare")
        value = document.get(match.group("key"))
        if _sensitive_name(var):
            if isinstance(value, str) and not _is_unresolved(value):
                context[var] = value
            else:
                context.pop(var, None)
            continue
        if not isinstance(value, str) or not value.strip() or _is_unresolved(value):
            continue
        current = context.get(var)
        if current not in (None, "") and not _is_unresolved(current):
            continue
        context[var] = value


def _load_yaml_document(raw_content):
    if not raw_content or not isinstance(raw_content, str):
        return {}
    try:
        import yaml
    except Exception:
        return {}
    try:
        parsed = yaml.safe_load(raw_content)
    except Exception:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _load_toml_document(raw_content):
    if not raw_content or not isinstance(raw_content, str):
        return {}
    try:
        import toml
    except Exception:
        return {}
    try:
        parsed = toml.loads(raw_content)
    except Exception:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _restore_simple_assignments(template: str, context: dict, instance):
    for match in _LIST_ASSIGNMENT.finditer(template):
        expr = _VAR_EXPR.match(match.group("expr").strip())
        if not expr:
            continue
        _assign_from_disk(context, expr.group("var"), _first_value(context.get(match.group("key"))), instance)
        default_var = _DEFAULT_VAR.search(expr.group("filters") or "")
        if default_var:
            _assign_from_disk(context, default_var.group("var"), _first_value(context.get(match.group("key"))), instance)
    for match in _SCALAR_ASSIGNMENT.finditer(template):
        expr = _VAR_EXPR.match(match.group("expr").strip())
        if not expr:
            continue
        _assign_from_disk(context, expr.group("var"), context.get(match.group("key")), instance)


def _assign_from_disk(context, name, value, instance):
    current = context.get(name)
    if current not in (None, "") and not _is_unresolved(current):
        return
    if isinstance(value, str) and not _is_unresolved(value) and value.strip():
        context[name] = value.strip()
        return
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        context[name] = value
        return
    recovered = _recover_target(instance)
    if recovered:
        context[name] = recovered


def _first_value(value):
    if isinstance(value, (list, tuple)):
        return value[0] if value else None
    return value


def _lift_http_headers(context):
    headers = context.get("http_headers")
    if not isinstance(headers, dict):
        return
    for key, value in headers.items():
        if isinstance(value, (dict, list)) or _is_unresolved(value):
            continue
        if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
            continue
        current = context.get(key)
        if current not in (None, "") and not _is_unresolved(current):
            continue
        context[key] = value


def _restore_request_fields(template: str, context: dict):
    if "request_method" in template:
        _copy_alias(context, "request_method", context.get("method"))
    if "request_body" in template:
        _copy_alias(context, "request_body", context.get("body"))
    if "request_headers" not in template or _present(context.get("request_headers")):
        return
    headers = context.get("headers")
    if not isinstance(headers, dict):
        _maybe_mark_basic_auth(template, context)
        return
    items = []
    for key, value in headers.items():
        if _is_unresolved(value):
            continue
        if str(key).lower() == "authorization" and isinstance(value, str) and value.lower().startswith("bearer "):
            context.setdefault("auth_type", "bearer")
            continue
        items.append({"key": key, "value": value})
    if items:
        context["request_headers"] = items
    _maybe_mark_basic_auth(template, context)


def _maybe_mark_basic_auth(template: str, context: dict):
    if "auth_type" not in template or context.get("auth_type"):
        return
    username = context.get("username")
    if username not in (None, "") and not _is_unresolved(username):
        context["auth_type"] = "basic"


def _copy_alias(context, name, value):
    if _present(context.get(name)) or value in (None, "") or _is_unresolved(value):
        return
    context[name] = value


def _present(value) -> bool:
    return value not in (None, "", []) and not _is_unresolved(value)


def _restore_nginx_vts(template: str, context: dict, document: dict):
    if "nginx_vts" not in template:
        return
    rows = ((document.get("inputs") or {}).get("nginx_vts") if isinstance(document, dict) else None) or []
    if not rows or not isinstance(rows[0], dict):
        return
    context["nginx_vts"] = True
    # 模板里 vts 也写成 urls = ["{{ nginx_vts_url }}"]。前面的通用还原会拿第一段
    # inputs.nginx 的 urls 填这个变量，这里用第二段自己的地址盖回去。
    url = _first_value(rows[0].get("urls"))
    if isinstance(url, str) and url.strip():
        context["nginx_vts_url"] = url.strip()


def _restore_conditional_sections(template: str, context: dict, raw_content: str):
    if "gather_perf_events_statements" in template and "[[inputs.sql]]" in raw_content:
        context["gather_perf_events_statements"] = True
    if "gather_pg_stat_statements" in template and 'measurement = "postgresql_statement"' in raw_content:
        context["gather_pg_stat_statements"] = True
    if "gather_pg_wait_events" in template and 'measurement = "postgresql_wait"' in raw_content:
        context["gather_pg_wait_events"] = True


def _restore_process_ports(template: str, context: dict, document: dict, raw_content: str):
    if "{% if ports" not in template:
        return
    rows = ((document.get("inputs") or {}).get("net_response") if isinstance(document, dict) else None) or []
    ports = []
    probe = None
    process_name = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        tags = row.get("tags") if isinstance(row.get("tags"), dict) else {}
        port = tags.get("port")
        host = None
        if port in (None, ""):
            host, port = _split_host_port(row.get("address")) or (None, None)
        else:
            host, _port = _split_host_port(row.get("address")) or (None, None)
        if port not in (None, "") and not _is_unresolved(port):
            ports.append(port)
        if process_name in (None, "") and tags.get("process_name") not in (None, "") and not _is_unresolved(tags.get("process_name")):
            process_name = tags.get("process_name")
        if probe in (None, "") and host and not _is_loopback(host):
            probe = host
    if ports and not _present(context.get("ports")):
        context["ports"] = ports
    if process_name and not _present(context.get("process_name")):
        context["process_name"] = process_name
    elif not _present(context.get("process_name")):
        comment = _PROCESS_COMMENT.search(raw_content or "")
        if comment and not _is_unresolved(comment.group(1)):
            context["process_name"] = comment.group(1).strip()
    if probe and not _present(context.get("probe_address")):
        context["probe_address"] = probe


def _restore_endpoint_parts(template: str, context: dict, instance):
    if "{{ host }}" not in template and "{{ port }}" not in template:
        return
    if "':' in host" in template or '":" in host' in template:
        host, port = _split_host_port(context.get("address")) or (None, None)
        if host is None:
            host, port = _recover_endpoint(instance)
        _assign_part(context, "host", host, instance, recover_host=True)
        _assign_part(context, "port", port, instance, recover_host=False)
        return
    for candidate in (
        _first_value(context.get("servers")),
        context.get("address"),
        context.get("dsn"),
    ):
        parsed = _parse_connection(candidate)
        if not parsed:
            continue
        for key, value in parsed.items():
            _assign_part(context, key, value, instance, recover_host=key == "host")
        return
    if not _present(context.get("host")):
        _assign_part(context, "host", None, instance, recover_host=True)


def _restore_minio(template: str, context: dict):
    if "/minio/" not in template:
        return
    urls = context.get("urls")
    if isinstance(urls, str):
        urls = [urls]
    if not isinstance(urls, list):
        return
    parsed = []
    for item in urls:
        if not isinstance(item, str) or _is_unresolved(item) or "/minio/" not in item:
            continue
        parts = urlsplit(item)
        if not parts.hostname or parts.port in (None, ""):
            continue
        parsed.append(parts)
    if not parsed:
        return
    first = parsed[0]
    _copy_alias(context, "scheme", first.scheme)
    _copy_alias(context, "host", first.hostname)
    _copy_alias(context, "port", first.port)
    version = "v3" if any("/minio/metrics/v3/" in item.path for item in parsed) else "v2"
    _copy_alias(context, "metrics_api_version", version)
    extensions = _minio_extensions(parsed, context.get("namepass"))
    if extensions and not _present(context.get("metric_extensions")):
        context["metric_extensions"] = extensions
    if context.get("bearer_token_string") and not context.get("auth_type"):
        context["auth_type"] = "bearer"


def _minio_extensions(parsed, namepass) -> list[str]:
    paths = " ".join(item.path for item in parsed)
    names = " ".join(str(item) for item in namepass) if isinstance(namepass, list) else str(namepass or "")
    found = []
    checks = (
        ("bucket", ("/cluster/usage/buckets", "minio_bucket_")),
        ("replication", ("/replication", "minio_*replication", "minio_replication")),
        ("lifecycle", ("/ilm", "/minio/metrics/v3/scanner")),
        ("integrations", ("/audit", "/notification", "/logger/webhook")),
        ("security", ("/cluster/iam",)),
    )
    for name, markers in checks:
        if any(marker in paths or marker in names for marker in markers):
            found.append(name)
    return found


def _restore_interval(context, instance):
    numeric = _numeric_interval(context.get("interval"))
    if numeric is not None:
        context["interval"] = numeric
        return
    fallback = getattr(instance, "interval", None) if instance is not None else None
    fallback_numeric = _numeric_interval(fallback)
    if fallback_numeric is None:
        context.pop("interval", None)
        return
    context["interval"] = fallback_numeric


def _drop_unresolved_durations(context):
    for key in ("timeout", "response_timeout"):
        if _is_unresolved(context.get(key)):
            context.pop(key, None)


def _numeric_interval(value):
    if isinstance(value, bool) or value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return int(value) if float(value).is_integer() else value
    if not isinstance(value, str) or _is_unresolved(value):
        return None
    text = value.strip()
    if text.endswith("s") and _is_number(text[:-1]):
        text = text[:-1]
    if not _is_number(text):
        return None
    if "." in text:
        number = float(text)
        return int(number) if number.is_integer() else number
    return int(text)


def _is_number(text: str) -> bool:
    return text.replace(".", "", 1).isdigit()


def _assign_part(context, key, value, instance, *, recover_host: bool):
    if _present(context.get(key)):
        return
    if value not in (None, "") and not _is_unresolved(value):
        context[key] = value
        return
    if not recover_host:
        return
    host = _recover_host(instance)
    if host:
        context[key] = host


def _parse_connection(value):
    if not isinstance(value, str) or _is_unresolved(value):
        return None
    text = value.strip()
    mysql = _MYSQL_DSN.match(text)
    if mysql and "@tcp(" in text:
        return {"username": unquote(mysql.group("user")), "host": mysql.group("host"), "port": mysql.group("port")}
    if "://" not in text:
        return None
    parts = urlsplit(text)
    scheme = parts.scheme.lower()
    if scheme in {"postgres", "postgresql", "sqlserver", "mongodb", "tcp"}:
        parsed = {}
        if parts.username:
            parsed["username"] = unquote(parts.username)
        if parts.hostname:
            parsed["host"] = parts.hostname
        if parts.port:
            parsed["port"] = parts.port
        if scheme in {"postgres", "postgresql"}:
            dbname = parts.path.lstrip("/")
            if dbname:
                parsed["dbname"] = unquote(dbname)
            sslmode = parse_qs(parts.query).get("sslmode", [None])[0]
            if sslmode:
                parsed["sslmode"] = sslmode
        if scheme == "sqlserver":
            database = parse_qs(parts.query).get("database", [None])[0]
            if database:
                parsed["database"] = database
        return parsed or None
    return None


def _split_host_port(address):
    if not isinstance(address, str) or _is_unresolved(address):
        return None
    text = address.strip()
    bracket = re.fullmatch(r"\[(?P<host>.+)\]:(?P<port>\d+)", text)
    if bracket:
        return bracket.group("host"), bracket.group("port")
    if "://" in text or text.count(":") != 1:
        return None
    host, port = text.rsplit(":", 1)
    if host and port.isdigit():
        return host, port
    return None


def _is_loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def _recover_target(instance):
    if instance is None:
        return None
    facts = getattr(instance, "summary_facts", None)
    if isinstance(facts, dict):
        target = facts.get("probe.target")
        if isinstance(target, str) and _looks_like_target(target):
            return target.strip()
    name = getattr(instance, "name", "") or ""
    if isinstance(name, str) and _looks_like_target(name):
        return name.strip()
    return None


def _recover_endpoint(instance):
    target = _recover_target(instance)
    if not target:
        return None, None
    split = _split_host_port(target)
    if split:
        return split
    if "://" in target:
        return None, None
    return target, None


def _recover_host(instance):
    if instance is None:
        return None
    facts = getattr(instance, "summary_facts", None)
    if isinstance(facts, dict):
        asset_ip = facts.get("asset.ip")
        if isinstance(asset_ip, str) and _looks_like_target(asset_ip):
            return asset_ip.strip()
    target = _recover_target(instance)
    host, _port = _split_host_port(target) or (target, None)
    if isinstance(host, str) and _looks_like_target(host) and "://" not in host:
        return host
    return None


def _looks_like_target(value: str) -> bool:
    text = str(value or "").strip()
    if not text or _is_unresolved(text) or any(char.isspace() for char in text):
        return False
    if text.startswith("${"):
        return False
    if "://" in text:
        return True
    host, _port = _split_host_port(text) or (text, None)
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    if host == "localhost":
        return True
    return "." in host and bool(re.fullmatch(r"[A-Za-z0-9.-]+", host))
