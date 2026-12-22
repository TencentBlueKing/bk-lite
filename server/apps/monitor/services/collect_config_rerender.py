"""重新下发时补齐启动环境变量，并把已落盘的配置键还原成模板变量。

启动命令用 string.Template，只认裸键 ``$NAME``。``get_node_config_env`` 合并主配置和
子配置时不剥 ``NAME__<config_id>`` 后缀，所以只补后缀键时 ``$IS_ASM`` 仍会原样传给进程。
新建任务把裸键写在主配置、后缀键写在子配置。重新下发按同样的形状补缺失键。
"""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import parse_qs, unquote, urlsplit

from apps.core.logger import monitor_logger as logger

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
_UNQUOTED_JINJA = re.compile(r"(?<!['\"])(\{\{.*?\}\})(?!['\"])")
_YAML_KEY_LINE = re.compile(r"(?m)^(?P<indent>[ \t]*)(?P<key>[A-Za-z_][A-Za-z0-9_]*)\s*:.*$")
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
    """返回要补进已存 env 的键。已有非空值的裸键或后缀键不覆盖。

    主配置补裸键时，同实例子配置上的 ``NAME__<子配置id>`` 也算已有值。
    子配置没有这个键时，才用 UI 新建默认。值是 None 的键按缺失处理：节点会把它转成字符串 ``None``。
    敏感参数只拷已存的明确值，不用 UI 默认编一个。
    """
    stored = stored_env if isinstance(stored_env, dict) else {}
    additions = {}
    for name in placeholders or []:
        sensitive = _sensitive_name(name)
        bare_found, bare_value, suffix_found, suffix_value = _lookup_env(stored, name, config_id)
        bare_found = bare_found and bare_value is not None
        suffix_found = suffix_found and suffix_value is not None
        if is_child:
            if suffix_found:
                continue
            if bare_found:
                value = bare_value
            else:
                value = None if sensitive else _safe_create_value(_field_for(fields, name))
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
            if sibling_value is not _MISSING:
                value = sibling_value
            else:
                value = None if sensitive else _safe_create_value(_field_for(fields, name))
        if value is None:
            continue
        additions[name] = value
    return additions


def missing_launch_placeholders(placeholders, env) -> list[str]:
    """启动参数里还没有取值的占位符。节点替换启动参数时，这些会原样传给进程。云区域注入的变量不算。"""
    from apps.node_mgmt.constants.node import NodeConstants

    injected = set(NodeConstants.CLOUD_REGION_NATS_SECRET_KEYS)
    stored = env if isinstance(env, dict) else {}
    missing = []
    for name in placeholders or []:
        if name in injected:
            continue
        if stored.get(name) is None:
            missing.append(name)
    return missing


def assert_launch_env_complete(placeholders, env) -> None:
    """写进进程配置的 env 必须覆盖全部启动占位符。缺了就记失败，不当成已经下发好。"""
    missing = missing_launch_placeholders(placeholders, env)
    if not missing:
        return
    from apps.core.exceptions.base_app_exception import BaseAppException

    raise BaseAppException(f"采集器启动参数缺少取值: {','.join(sorted(missing))}")


def merge_missing_env(stored_env, additions) -> dict | None:
    """带上完整已存 env 再加缺失键。只传缺失键时，合并会按新字典的键丢掉旧键。

    已存 env 不是字典时按空字典处理，有可补的键就写回完整字典。
    """
    if not additions:
        return None
    stored = stored_env if isinstance(stored_env, dict) else {}
    merged = dict(stored)
    merged.update(additions)
    return merged


def creation_env_from_counterpart(source_env, source_id, *, to_child: bool, new_id) -> dict:
    """按新建任务的形状，从同类型另一半的 env 推出新行的 env。

    新建任务时主配置存裸键 ``NAME``，子配置存 ``NAME__<子配置id>``。补主配置时剥掉来源子配置的后缀；
    补子配置时给主配置的裸键加上新行自己的后缀。别的配置 id 的后缀不拷。
    """
    env = source_env if isinstance(source_env, dict) else {}
    own_suffix = f"__{str(source_id or '').upper()}"
    new_suffix = f"__{str(new_id or '').upper()}"
    result = {}
    for key, value in env.items():
        text = str(key)
        if "__" in text:
            if not text.upper().endswith(own_suffix) or own_suffix == "__":
                continue
            bare = text[: -len(own_suffix)]
        else:
            bare = text
        if not bare:
            continue
        name = f"{bare.upper()}{new_suffix}" if to_child else bare
        result[name] = value
    return result


def plaintext_secrets_for_create(env_config) -> dict:
    """节点新建配置时会把敏感键再加密一次。已是密文的先解开，避免套成两层。"""
    from apps.node_mgmt.constants.database import EnvVariableConstants

    keyword = EnvVariableConstants.SENSITIVE_FIELD_KEYWORD
    env = env_config if isinstance(env_config, dict) else {}
    result = {}
    for key, value in env.items():
        if keyword in str(key).lower() and value:
            plain = _plaintext_from_ciphertext(value)
            result[key] = plain if plain else value
            continue
        result[key] = value
    return result


def quote_unquoted_jinja(raw_content: str) -> str:
    """未加引号的 ``{{ var }}`` 会让 YAML 解析失败。先收成字符串，占位符本身保留。"""
    if not isinstance(raw_content, str) or "{{" not in raw_content:
        return raw_content or ""
    return _UNQUOTED_JINJA.sub(lambda match: f'"{match.group(1)}"', raw_content)


def restore_disk_template_variables(template: str, context: dict, raw_content: str, instance, env=None, sibling_envs=None) -> set:
    """把 flatten 对不上的落盘键填回 Jinja 变量。已是 ``{{ ... }}`` 的值不再代入。

    返回已经从正文或解密后的 env 恢复的敏感变量名。没恢复到的，调用方保留原正文那一行。
    """
    if not isinstance(context, dict):
        return set()
    template = template or ""
    document = _load_toml_document(raw_content)
    recovered = _restore_yaml_scalars(template, context, raw_content, env, sibling_envs)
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
    return recovered


def merged_env_for_redispatch(config_obj, stored_env, sibling_envs=None, *, bare_on_child: bool = False) -> dict | None:
    """按当前采集器启动参数和插件 UI 默认值，算出要写回的完整 env。没有可补的键时返回 None。

    已存 env 不是字典时按空字典处理。父配置行不存在时，子配置同时写入裸键，
    因为 ``get_node_config_env`` 合并子 env 且不剥后缀。
    """
    stored = stored_env if isinstance(stored_env, dict) else {}
    placeholders = _placeholders_for_config(config_obj)
    if not placeholders:
        return None
    fields = _ui_fields(config_obj)
    is_child = bool(getattr(config_obj, "is_child", False))
    additions = plan_missing_env(
        placeholders,
        stored,
        getattr(config_obj, "id", ""),
        fields,
        is_child=is_child,
        sibling_envs=sibling_envs,
    )
    if bare_on_child and is_child:
        bare = plan_missing_env(
            placeholders,
            stored,
            getattr(config_obj, "id", ""),
            fields,
            is_child=False,
            sibling_envs=sibling_envs,
        )
        additions = {**(additions or {}), **(bare or {})}
    return merge_missing_env(stored, additions)


def sibling_child_envs(node_mgmt, config_obj) -> list:
    """同一实例、同一插件的子配置 ``(id, env_config)``。主配置和父配置补裸键时都读这些后缀。"""
    return _task_env_rows(node_mgmt, config_obj, children_only=True)


def task_secret_envs(node_mgmt, config_obj) -> list:
    """同一任务其他主配置和子配置的 env。密码可以在任一行上，不限于子配置。"""
    return _task_env_rows(node_mgmt, config_obj, children_only=False)


def _task_env_rows(node_mgmt, config_obj, *, children_only: bool) -> list:
    if node_mgmt is None:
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
    own_id = str(getattr(config_obj, "id", "") or "")
    query = CollectConfig.objects.filter(monitor_instance_id=instance_id, monitor_plugin_id=plugin_id)
    if children_only:
        query = query.filter(is_child=True)
    rows_out = []
    child_ids = []
    base_ids = []
    for config_id, is_child in query.values_list("id", "is_child"):
        if str(config_id) == own_id:
            continue
        if is_child:
            child_ids.append(config_id)
        else:
            base_ids.append(config_id)
    if child_ids:
        for row in node_mgmt.get_child_configs_by_ids(child_ids) or []:
            if isinstance(row, dict):
                rows_out.append((row.get("id"), row.get("env_config")))
    if base_ids and not children_only:
        for row in node_mgmt.get_configs_by_ids(base_ids) or []:
            if isinstance(row, dict):
                rows_out.append((row.get("id"), row.get("env_config")))
    return rows_out


def place_process_bare_env(node_mgmt, config_obj, sibling_envs=None) -> bool:
    """把启动参数里的裸键写进节点按 ``configuration_id`` 读取的 CollectorConfiguration。

    子配置的 env 只会被合并进它挂上的那份父配置。父配置不是插件进程时，裸键必须写到进程那份配置。
    对不上进程配置就抛错，不把裸键写进另一份采集器的子 env，也不当成已经写上。
    """
    if not bool(getattr(config_obj, "is_child", False)):
        return True
    sources = _with_own_child_env(node_mgmt, config_obj, sibling_envs)
    parent = _child_parent_configuration(node_mgmt, config_obj)
    separate_names = _plugin_collector_names(config_obj, parent)
    if parent is None:
        if separate_names and _placeholders_for_names(separate_names):
            from apps.core.exceptions.base_app_exception import BaseAppException

            raise BaseAppException("采集器启动配置未定位")
        return True
    process_targets = _process_configurations(config_obj, parent, sources)
    targets = []
    if _collector_has_placeholders(parent.get("collector_name")):
        targets.append(parent)
    for candidate in process_targets:
        if all(candidate["id"] != target["id"] for target in targets):
            targets.append(candidate)
    if separate_names and _placeholders_for_names(separate_names) and not process_targets:
        from apps.core.exceptions.base_app_exception import BaseAppException

        raise BaseAppException("采集器启动配置未定位")
    for target in targets:
        write_process_target_env(node_mgmt, config_obj, target, sources)
    return True


def child_env_sources(node_mgmt, config_obj):
    """同一任务的子配置 env，包含当前这一行。"""
    return _with_own_child_env(node_mgmt, config_obj, sibling_child_envs(node_mgmt, config_obj))


def _with_own_child_env(node_mgmt, config_obj, sibling_envs):
    """当前子配置自己的 env 也是启动参数来源。只有一份子配置时，排除自己就看不到已存后缀。"""
    sources = list(sibling_envs or [])
    own_id = str(getattr(config_obj, "id", "") or "")
    if not own_id or any(str(config_id) == own_id for config_id, _env in sources):
        return sources
    env = {}
    if node_mgmt is not None:
        rows = node_mgmt.get_child_configs_by_ids([config_obj.id]) or []
        row = next((item for item in rows if isinstance(item, dict)), None)
        if isinstance((row or {}).get("env_config"), dict):
            env = row["env_config"]
    sources.append((own_id, env))
    return sources


def write_process_target_env(node_mgmt, config_obj, target, sibling_envs=None) -> None:
    """把裸启动键写进这份进程配置。没有可补的键则不动。写入失败直接抛出。"""
    placeholders = _placeholders_for_names([target.get("collector_name")])
    if not placeholders:
        return
    env = target.get("env_config") if isinstance(target.get("env_config"), dict) else {}
    additions = plan_missing_env(
        placeholders,
        env,
        target.get("id") or "",
        _ui_fields(config_obj),
        is_child=False,
        sibling_envs=sibling_envs,
    )
    merged = merge_missing_env(env, additions)
    assert_launch_env_complete(placeholders, merged if merged is not None else env)
    if merged is None:
        return
    try:
        node_mgmt.update_config_content(target["id"], "", merged)
    except Exception as exc:
        logger.warning(
            "event=collect_config_process_env_skipped config_id=%s failed_stage=write_env error_type=%s",
            target.get("id"),
            type(exc).__name__,
        )
        from apps.core.exceptions.base_app_exception import BaseAppException

        raise BaseAppException("采集器启动环境变量写入失败") from exc


def rendered_blocks_missing_row(rendered: str, fields) -> bool:
    """补建缺失行时，必填连接信息仍是模板占位符就不创建，避免编造地址或账号。"""
    holes = set(re.findall(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)", rendered or ""))
    if not holes:
        return False
    required = set()
    for field in fields or []:
        if not isinstance(field, dict) or not field.get("required"):
            continue
        name = str(field.get("name") or "")
        if name.upper().startswith("ENV_"):
            name = name[4:]
        if name:
            required.add(name)
    return bool(holes & required)


def _child_parent_configuration(node_mgmt, config_obj):
    rows = node_mgmt.get_child_configs_by_ids([config_obj.id]) or []
    row = next((item for item in rows if isinstance(item, dict)), None)
    parent_id = (row or {}).get("collector_config_id")
    if not parent_id:
        return None
    parents = node_mgmt.get_configs_by_ids([parent_id]) or []
    parent = next((item for item in parents if isinstance(item, dict)), None)
    if parent is None:
        return None
    env = parent.get("env_config")
    return {
        "id": parent_id,
        "env_config": env if isinstance(env, dict) else {},
        "collector_name": (row or {}).get("collector_name") or "",
    }


def _plugin_collector_names(config_obj, parent):
    plugin = getattr(config_obj, "monitor_plugin", None)
    parent_name = (parent or {}).get("collector_name")
    names = []
    for raw in (
        getattr(plugin, "collector", None) if plugin is not None else None,
        getattr(plugin, "name", None) if plugin is not None else None,
    ):
        text = str(raw or "").strip()
        if text and text not in names and text != parent_name:
            names.append(text)
    return names


def _process_configurations(config_obj, parent, sibling_envs=None):
    """插件采集器（不是子配置挂上的父采集器）在同一节点上的配置。多份且对不上实例时不猜。"""
    from apps.node_mgmt.models.sidecar import NodeCollectorConfiguration

    names = _plugin_collector_names(config_obj, parent)
    if not names:
        return []
    node_ids = list(
        NodeCollectorConfiguration.objects.filter(collector_config_id=(parent or {}).get("id")).values_list("node_id", flat=True)
    )
    return match_process_configurations(config_obj, node_ids, names, sibling_envs)


def match_process_configurations(config_obj, node_ids, collector_names, sibling_envs=None):
    """定位本实例进程真正读的 CollectorConfiguration。

    节点心跳里的 configuration_id 就是这份配置的 id。已有主配置行、正文 instance_id、
    挂在这份进程上且打着本实例标签的子配置，都不需要进程上已经有待补的裸键。
    对上多份时只用非地址的已存值缩小到一份。缩不到一份就不选。主机地址可能多个实例共用，不能单独用来认进程。
    """
    from apps.monitor.models import CollectConfig
    from apps.node_mgmt.models.sidecar import ChildConfig, CollectorConfiguration

    names = [str(name).strip() for name in collector_names or [] if str(name or "").strip()]
    nodes = [node_id for node_id in node_ids or [] if node_id]
    if not names or not nodes:
        return []
    rows = list(
        CollectorConfiguration.objects.filter(
            nodes__id__in=nodes,
            collector__name__in=names,
            collector_id__isnull=False,
        )
        .select_related("collector")
        .distinct()
    )
    if not rows:
        return []
    instance = getattr(config_obj, "monitor_instance", None)
    instance_id = getattr(config_obj, "monitor_instance_id", None) or getattr(instance, "id", None)
    plugin = getattr(config_obj, "monitor_plugin", None)
    plugin_id = getattr(config_obj, "monitor_plugin_id", None) or getattr(plugin, "id", None)
    base_ids = set()
    if instance_id and plugin_id:
        base_ids = set(
            CollectConfig.objects.filter(
                monitor_instance_id=instance_id,
                monitor_plugin_id=plugin_id,
                is_child=False,
            ).values_list("id", flat=True)
        )
    row_ids = [row.id for row in rows]
    owners = {
        config_id: owner
        for config_id, owner in CollectConfig.objects.filter(id__in=row_ids).values_list("id", "monitor_instance_id")
    }
    attached = set()
    if instance_id:
        for config_id, content in (
            ChildConfig.objects.filter(collector_config_id__in=row_ids, content__contains=str(instance_id)).values_list(
                "collector_config_id", "content"
            )
        ):
            if content_tags_instance(content, instance_id):
                attached.add(config_id)
    claimed = _process_ids_claimed_by_others(rows, instance_id, nodes, names, owners, plugin_id)
    chosen = select_process_rows(
        rows,
        instance_id,
        names,
        sibling_envs,
        base_ids=base_ids,
        attached_ids=attached,
        owners=owners,
        claimed_ids=claimed,
    )
    return [_configuration_target(row) for row in chosen]


_ADDRESS_BARE_NAMES = frozenset({"HOST", "IP"})


def select_process_rows(rows, instance_id, collector_names, sibling_envs, *, base_ids, attached_ids, owners, claimed_ids):
    """在已经查出的进程配置里选本实例的那一份。对上多份或只有地址时返回空，不整组写。"""
    rows = list(rows or [])
    if not rows:
        return []
    owned = [row for row in rows if _row_id(row) in set(base_ids or [])]
    if owned:
        return _one_process_row(owned, collector_names, sibling_envs, ())
    linked = [row for row in rows if str(owners.get(_row_id(row)) or "") == str(instance_id or "")]
    if linked:
        return _one_process_row(linked, collector_names, sibling_envs, ())
    attached = [row for row in rows if _row_id(row) in set(attached_ids or [])]
    if attached:
        return _one_process_row(attached, collector_names, sibling_envs, claimed_ids)
    content_hits = [row for row in rows if content_tags_instance(getattr(row, "config_template", "") or "", instance_id)]
    if content_hits:
        return _one_process_row(content_hits, collector_names, sibling_envs, claimed_ids)
    eligible = _usable_process_rows(rows, collector_names, sibling_envs, claimed_ids)
    return rows_matching_placeholder_values(
        eligible,
        collector_names,
        sibling_envs,
        ignore_names=_ADDRESS_BARE_NAMES,
    )


def _one_process_row(candidates, collector_names, sibling_envs, claimed_ids):
    """肯定关联只有一份就用它。多于一份时，只用非地址的已存值缩到一份。缩不到就放弃这一组。"""
    claimed = set(claimed_ids or [])
    pool = [row for row in candidates or [] if _row_id(row) not in claimed]
    if len(pool) == 1:
        return pool
    usable = _usable_process_rows(pool, collector_names, sibling_envs, ())
    if len(usable) == 1:
        return usable
    if len(usable) > 1:
        narrowed = rows_matching_placeholder_values(
            usable,
            collector_names,
            sibling_envs,
            ignore_names=_ADDRESS_BARE_NAMES,
        )
        if len(narrowed) == 1:
            return narrowed
    return []


def _usable_process_rows(candidates, collector_names, sibling_envs, claimed_ids):
    claimed = set(claimed_ids or [])
    usable = []
    for row in candidates or []:
        if _row_id(row) in claimed:
            continue
        if _row_contradicts_sources(row, collector_names, sibling_envs):
            continue
        usable.append(row)
    return usable


def _row_contradicts_sources(row, collector_names, sibling_envs) -> bool:
    """进程上已经有的启动值和子配置里存的不同，就不能把这份进程算给该实例。缺键不算矛盾。"""
    placeholders = {name.upper() for name in _placeholders_for_names(collector_names)}
    env = _row_env(row)
    for _config_id, source in sibling_envs or []:
        if not isinstance(source, dict):
            continue
        for key, value in source.items():
            text = _scalar_text(value)
            bare = _bare_env_name(key)
            if text is None or bare not in placeholders:
                continue
            current = _env_bare_value(env, bare)
            if current is not None and current != text:
                return True
    return False


def _process_ids_claimed_by_others(rows, instance_id, node_ids, collector_names, owners, plugin_id):
    """别的实例已经占用的进程。监控侧没有 CollectConfig 时，正文标签和同插件子配置上的已存值也算占用。"""
    from apps.monitor.models import MonitorPluginConfigTemplate
    from apps.node_mgmt.models.sidecar import ChildConfig

    claimed = set()
    wanted = str(instance_id or "")
    for row in rows:
        owner = owners.get(_row_id(row))
        if owner not in (None, "") and str(owner) != wanted:
            claimed.add(_row_id(row))
        tags = instance_ids_in_content(getattr(row, "config_template", "") or "")
        if tags and wanted not in tags:
            claimed.add(_row_id(row))
    row_ids = [_row_id(row) for row in rows]
    for config_id, content in ChildConfig.objects.filter(collector_config_id__in=row_ids).values_list("collector_config_id", "content"):
        tags = instance_ids_in_content(content or "")
        if tags and wanted not in tags:
            claimed.add(config_id)
    child_types = []
    if plugin_id:
        child_types = list(
            MonitorPluginConfigTemplate.objects.filter(plugin_id=plugin_id, config_type="child").values_list("type", flat=True)
        )
    if not node_ids or not child_types:
        return claimed
    foreign_children = ChildConfig.objects.filter(
        collector_config__nodes__id__in=node_ids,
        config_type__in=child_types,
    ).exclude(collector_config_id__in=row_ids)
    for child_id, content, env in foreign_children.values_list("id", "content", "env_config"):
        tags = instance_ids_in_content(content or "")
        if not tags or wanted in tags:
            continue
        for hit in rows_matching_placeholder_values(rows, collector_names, [(child_id, env if isinstance(env, dict) else {})]):
            claimed.add(_row_id(hit))
    return claimed


_INSTANCE_TAG = re.compile(r'(?m)^\s*instance_id\s*=\s*"(?P<id>[^"]*)"\s*$')


def instance_ids_in_content(content) -> list:
    """正文里逐行写明的 instance_id。子串包含不算。"""
    if not isinstance(content, str) or not content:
        return []
    return [match.group("id") for match in _INSTANCE_TAG.finditer(content) if match.group("id")]


def content_tags_instance(content, instance_id) -> bool:
    """正文里的 instance_id 标签等于这个实例。子串包含不算。"""
    wanted = str(instance_id or "")
    if not wanted:
        return False
    return wanted in instance_ids_in_content(content)


def choose_missing_child(candidates, instance_id, *, host=None, port=None):
    """监控侧子配置丢了时，决定挂回哪一份节点子配置。

    ``candidates`` 是 ``(id, content, env, owner_instance_id)``。
    正文有本实例标签且只有一份时挂回。没有标签时，节点上只剩一份、且已存主机和本实例一致（端口已知也要一致），也挂回。
    有多份对不上，或主机对不上、不知道本实例主机，就返回 blocked，调用方不得再新建一份。
    节点上没有这种子配置时返回 create。
    """
    wanted = str(instance_id or "")
    tagged = []
    tagged_owned_by_other = False
    ambiguous = []
    for config_id, content, env, owner in candidates or []:
        owner_text = "" if owner in (None, "") else str(owner)
        tags = instance_ids_in_content(content or "")
        stored = env if isinstance(env, dict) else {}
        if wanted and wanted in tags:
            if not owner_text:
                tagged.append(config_id)
                continue
            if owner_text == wanted:
                return None, "present"
            tagged_owned_by_other = True
            continue
        if tags:
            continue
        if owner_text and owner_text != wanted:
            continue
        if owner_text == wanted:
            return None, "present"
        ambiguous.append((config_id, stored))
    if len(tagged) == 1:
        return tagged[0], "adopt"
    if tagged or tagged_owned_by_other:
        return None, "blocked"
    if len(ambiguous) == 1 and _stored_endpoint_matches(ambiguous[0][1], host, port):
        return ambiguous[0][0], "adopt"
    if ambiguous:
        return None, "blocked"
    return None, "create"


def _stored_endpoint_matches(env, host, port) -> bool:
    """子配置里已存的主机等于本实例主机；双方都有端口时端口也要相等。没标签时只有这样才能认成本实例的。"""
    wanted_host = str(host or "").strip()
    if not wanted_host:
        return False
    current = _env_bare_value(env, "HOST") or _env_bare_value(env, "IP")
    if current != wanted_host:
        return False
    current_port = _env_bare_value(env, "PORT")
    if port and current_port is not None and current_port != str(port).strip():
        return False
    return True


def env_matches_instance(env, instance) -> bool:
    """启动 env 里的地址和实例上已经存着的目标一致时，才把这份进程配置算到该实例。"""
    if not isinstance(env, dict) or instance is None:
        return False
    candidates = set()
    ip = getattr(instance, "ip", None)
    if isinstance(ip, str) and ip.strip():
        candidates.add(ip.strip())
    facts = getattr(instance, "summary_facts", None)
    if isinstance(facts, dict):
        for key in ("asset.ip", "probe.target"):
            value = facts.get(key)
            if isinstance(value, str) and value.strip() and not _is_unresolved(value):
                candidates.add(value.strip())
    if not candidates:
        return False
    for key, value in env.items():
        if str(key).upper() not in {"HOST", "IP"}:
            continue
        if isinstance(value, str) and value.strip() in candidates:
            return True
    return False


def rows_matching_placeholder_values(rows, collector_names, sibling_envs, *, ignore_names=()):
    """用子配置里已经存着的非空启动参数值对上进程配置。

    数字和字符串都参与。空串不参与：开关默认关闭时存的就是空串，进程上又还没有这个裸键。
    只接受能唯一区分的值。大家都有的同一个值不能用来选中某一份。多个参数指向不同进程时也不猜。
    ``ignore_names`` 里的键不参与选择。地址相同不能用来认进程。
    """
    placeholders = {name.upper() for name in _placeholders_for_names(collector_names)}
    ignored = {str(name).upper() for name in ignore_names or ()}
    if not placeholders:
        return []
    wanted = {}
    for _config_id, env in sibling_envs or []:
        if not isinstance(env, dict):
            continue
        for key, value in env.items():
            text = _scalar_text(value)
            if text is None:
                continue
            bare = _bare_env_name(key)
            if bare not in placeholders or bare in ignored:
                continue
            wanted.setdefault(bare, set()).add(text)
    if not wanted:
        return []
    chosen = None
    for name, values in wanted.items():
        hits = [row for row in rows or [] if _env_bare_value(_row_env(row), name) in values]
        if len(hits) != 1:
            continue
        hit = hits[0]
        if chosen is not None and _row_id(chosen) != _row_id(hit):
            return []
        chosen = hit
    return [chosen] if chosen is not None else []


def _row_env(row):
    if isinstance(row, dict):
        env = row.get("env_config")
    else:
        env = getattr(row, "env_config", None)
    return env if isinstance(env, dict) else {}


def _row_id(row):
    if isinstance(row, dict):
        return row.get("id")
    return getattr(row, "id", None)


def matching_process_rows(instance, collector_names=None, node_ids=None):
    """没有监控行、正文也没有 instance_id 时，用实例上已存的地址对进程 env。对不上就不猜。

    必须落在这个实例已经关联的节点上。没有节点就不做全库地址匹配。
    """
    from apps.node_mgmt.models.sidecar import CollectorConfiguration

    host = _recover_host(instance)
    nodes = [node_id for node_id in node_ids or [] if node_id]
    if not host or not nodes:
        return []
    _host, port = _recover_endpoint(instance)
    query = CollectorConfiguration.objects.select_related("collector").filter(
        nodes__id__in=nodes,
        env_config__icontains=host,
        collector_id__isnull=False,
    )
    names = [str(name).strip() for name in collector_names or [] if str(name or "").strip()]
    if names:
        query = query.filter(collector__name__in=names)
    candidates = [row for row in query.distinct() if env_matches_instance(row.env_config, instance)]
    if port:
        port_hits = [row for row in candidates if _env_bare_value(row.env_config, "PORT") == str(port)]
        if len(port_hits) == 1:
            return port_hits
        if port_hits:
            return []
        unported = [row for row in candidates if not _env_bare_value(row.env_config, "PORT")]
        return unported if len(unported) == 1 else []
    return candidates if len(candidates) == 1 else []


def _bare_env_name(key) -> str:
    bare = str(key or "").upper().split("__", 1)[0]
    if bare.startswith("ENV_"):
        bare = bare[4:]
    return bare


def _scalar_text(value):
    """启动参数里可用来对照的值。空串、布尔和未渲染占位符不能用来认进程。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)
    if isinstance(value, str):
        text = value.strip()
        if text and not _is_unresolved(text):
            return text
    return None


def _env_bare_value(env, name):
    if not isinstance(env, dict):
        return None
    wanted = str(name or "").upper()
    for key, value in env.items():
        if _bare_env_name(key) != wanted:
            continue
        text = _scalar_text(value)
        if text is not None:
            return text
    return None


def _configuration_target(row):
    env = row.env_config if isinstance(row.env_config, dict) else {}
    collector = getattr(row, "collector", None)
    collector_name = collector.name if collector is not None else ""
    return {"id": row.id, "env_config": env, "collector_name": collector_name}


def _collector_has_placeholders(collector_name) -> bool:
    return bool(_placeholders_for_names([collector_name]))


def _placeholders_for_config(config_obj) -> list[str]:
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
    return _placeholders_for_names(names)


def _placeholders_for_names(names) -> list[str]:
    from apps.node_mgmt.models.sidecar import Collector

    wanted = [str(name).strip() for name in names or [] if str(name or "").strip()]
    if not wanted:
        return []
    texts = Collector.objects.filter(name__in=wanted).values_list("execute_parameters", flat=True)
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


def _restore_yaml_scalars(template: str, context: dict, raw_content: str, env=None, sibling_envs=None) -> set:
    """YAML 顶层 ``key: {{ var }}`` 不在 toml flatten 的 config 段里，要从正文填回。

    正文已是明文就用明文。正文是占位符时，若 env 里有密码则解密后放进渲染上下文。
    解密失败的值视为密文，不写进正文。哪里都没有密码时不编一个，调用方保留原行。
    """
    recovered: set[str] = set()
    assignments = list(_YAML_SCALAR.finditer(template or ""))
    if not assignments:
        return recovered
    document = _load_yaml_document(raw_content)
    if not isinstance(document, dict):
        document = {}
    config_id = context.get("config_id") or ""
    for match in assignments:
        var = match.group("quoted") or match.group("bare")
        value = document.get(match.group("key"))
        if _sensitive_name(var):
            if isinstance(value, str) and value != "" and not _is_unresolved(value):
                context[var] = value
                recovered.add(var)
                continue
            secret = (
                _decrypted_secret(env, var, config_id)
                or _decrypted_secret(context, var, config_id)
                or _secret_from_siblings(sibling_envs, var)
            )
            if secret:
                context[var] = secret
                recovered.add(var)
            else:
                context.pop(var, None)
            continue
        if not isinstance(value, str) or not value.strip() or _is_unresolved(value):
            continue
        current = context.get(var)
        if current not in (None, "") and not _is_unresolved(current):
            continue
        context[var] = value
    return recovered


def retain_unrecovered_yaml_secrets(template: str, original: str, rendered: str, recovered) -> str:
    """敏感项没有明文可写时，保留原正文那一行，避免重渲染把密码改成空。"""
    if not template or not original or not rendered:
        return rendered
    recovered = recovered or set()
    for match in _YAML_SCALAR.finditer(template):
        var = match.group("quoted") or match.group("bare")
        if not _sensitive_name(var) or var in recovered:
            continue
        original_line = _yaml_key_line(original, match.group("key"))
        if original_line is None:
            continue
        rendered = _replace_yaml_key_line(rendered, match.group("key"), original_line)
    return rendered


def _yaml_key_line(content: str, key: str):
    for match in _YAML_KEY_LINE.finditer(content or ""):
        if match.group("key") == key:
            return match.group(0)
    return None


def _replace_yaml_key_line(content: str, key: str, line: str) -> str:
    match = next((item for item in _YAML_KEY_LINE.finditer(content or "") if item.group("key") == key), None)
    if match is None:
        return content
    return content[: match.start()] + line + content[match.end() :]


def _decrypted_secret(mapping, var: str, config_id) -> str | None:
    if not isinstance(mapping, dict):
        return None
    upper = str(var or "").upper()
    suffix = _suffix_key(var, config_id)
    targets = {upper, f"ENV_{upper}", suffix, f"ENV_{suffix}"}
    for key, value in mapping.items():
        if str(key).upper() not in targets:
            continue
        plain = _plaintext_from_ciphertext(value)
        if plain:
            return plain
    return None


def _secret_from_siblings(sibling_envs, var: str) -> str | None:
    """同一任务其他配置上的密码后缀。没有可解密的值就返回 None，不编一个密码。"""
    for config_id, env in sibling_envs or []:
        plain = _decrypted_secret(env, var, config_id)
        if plain:
            return plain
    return None


def _plaintext_from_ciphertext(value) -> str | None:
    """库里的密码是密文。解不出明文就返回 None，避免把密文写进探针正文。"""
    if not isinstance(value, str) or not value.strip() or _is_unresolved(value):
        return None
    from apps.core.utils.crypto.aes_crypto import AESCryptor

    cryptor = AESCryptor()
    outer = cryptor.try_decode(value.strip())
    if not outer:
        return None
    inner = cryptor.try_decode(outer)
    return inner or outer


def _load_yaml_document(raw_content):
    if not raw_content or not isinstance(raw_content, str):
        return {}
    try:
        import yaml
    except Exception:
        return {}
    try:
        parsed = yaml.safe_load(quote_unquoted_jinja(raw_content))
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
    ip = getattr(instance, "ip", None)
    if isinstance(ip, str) and _looks_like_target(ip):
        return ip.strip()
    if isinstance(facts, dict):
        asset_ip = facts.get("asset.ip")
        if isinstance(asset_ip, str) and _looks_like_target(asset_ip):
            return asset_ip.strip()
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
