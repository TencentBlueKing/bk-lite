"""采集配置相对插件内容指纹的需更新判定与一键重渲染。

需更新是实例×插件的正交标志，不进入上报正常/失联，也不表示节点二进制可升级。
一键升级只覆盖未手改配置。重新下发会覆盖手改和内容漂移，按当前模板写回节点。失败回滚该条。
"""

from __future__ import annotations

import hashlib
import uuid
from collections import defaultdict
from contextlib import contextmanager
from urllib.parse import urlparse

from django.db import transaction
from django.db.models import F, Q

from apps.core.exceptions.base_app_exception import BaseAppException, UnauthorizedException
from apps.core.logger import monitor_logger as logger
from apps.core.utils.projection import pick_attrs
from apps.monitor.models import CollectConfig, MonitorPlugin, MonitorPluginConfigTemplate
from apps.monitor.utils.config_format import ConfigFormat
from apps.rpc.node_mgmt import NodeMgmt

_MAX_UPDATE_INSTANCES = 200


class HandEditedCollectConfigError(Exception):
    """采集配置已手改（含内容漂移），禁止一键覆盖。"""


def sha256_text(value) -> str:
    return hashlib.sha256((value or "").encode("utf-8")).hexdigest()


def plugin_content_fingerprint(plugin) -> str:
    """当前插件内容指纹。空 pack_version 不是版本；空指纹不视为需更新。"""
    if plugin is None:
        return ""
    return (getattr(plugin, "pack_content_sha256", None) or "").strip()


def is_config_stale(config, plugin=None) -> bool:
    plugin = plugin or getattr(config, "monitor_plugin", None)
    current = plugin_content_fingerprint(plugin)
    if not current:
        return False
    return (getattr(config, "applied_content_sha256", None) or "") != current


def is_config_hand_edited(config, current_content: str | None = None) -> bool:
    if getattr(config, "content_hand_edited", False):
        return True
    applied = (getattr(config, "applied_rendered_sha256", None) or "").strip()
    if not applied or current_content is None:
        return False
    return sha256_text(current_content) != applied


def stamp_applied(
    config,
    *,
    plugin_fp: str,
    rendered_content: str,
    hand_edited: bool = False,
    pack_version: str | None = None,
):
    config.applied_content_sha256 = plugin_fp or ""
    config.applied_rendered_sha256 = sha256_text(rendered_content)
    config.content_hand_edited = bool(hand_edited)
    if pack_version is None:
        plugin = getattr(config, "monitor_plugin", None)
        pack_version = getattr(plugin, "pack_version", None) if plugin is not None else None
    if pack_version is not None:
        config.applied_pack_version = pack_version or ""


def _retain_vault_template_content(config_obj, original, rendered):
    if not config_obj.vault_credential_id or config_obj.file_type != "toml" or not original or not rendered:
        return rendered
    from apps.monitor.services.vault_credential.apply import retain_managed_content
    from apps.monitor.utils.config_format import ConfigFormat

    original_dict = ConfigFormat.toml_to_dict(original)
    rendered_dict = ConfigFormat.toml_to_dict(rendered)
    retain_managed_content(config_obj.id, original_dict, rendered_dict, only_missing=True)
    return ConfigFormat.json_to_toml(rendered_dict)


def _truthy(value) -> bool:
    return value in (True, 1, "1", "true", "True", "yes")


def _unwrap_env_config(env_config, config_id: str) -> dict:
    if not isinstance(env_config, dict):
        return {}
    suffix = f"__{(config_id or '').upper()}"
    result = {}
    for raw_key, value in env_config.items():
        key = str(raw_key)
        if suffix and key.upper().endswith(suffix):
            key = key[: -len(suffix)]
        result[key] = value
        result[f"ENV_{key}"] = value
    return result


def _normalize_duration(value):
    if isinstance(value, str) and value.endswith("s") and value[:-1].replace(".", "", 1).isdigit():
        return value[:-1]
    return value


def _parse_agent_ip_port(agent) -> tuple[str | None, int | None]:
    if not agent:
        return None, None
    parsed = urlparse(str(agent))
    return parsed.hostname, parsed.port


def _flatten_parsed_content(parsed) -> dict:
    if not isinstance(parsed, dict):
        return {}
    context = {}
    config = parsed.get("config") if isinstance(parsed.get("config"), dict) else {}
    context.update(config)
    tags = config.get("tags") if isinstance(config.get("tags"), dict) else parsed.get("tags")
    if isinstance(tags, dict):
        for key in ("instance_id", "instance_type"):
            if tags.get(key) not in (None, "") and not context.get(key):
                context[key] = tags[key]
    agents = config.get("agents") or parsed.get("agents") or []
    if isinstance(agents, list) and agents:
        ip, port = _parse_agent_ip_port(agents[0])
        if ip and not context.get("ip"):
            context["ip"] = ip
        if port and not context.get("port"):
            context["port"] = port
    for key in ("interval", "timeout", "response_timeout"):
        if key in context:
            context[key] = _normalize_duration(context[key])
    return context


class CollectConfigUpdateService:
    @staticmethod
    def stale_config_qs(plugin: MonitorPlugin):
        current = plugin_content_fingerprint(plugin)
        if not current:
            return CollectConfig.objects.none()
        return CollectConfig.objects.filter(monitor_plugin=plugin).exclude(applied_content_sha256=current)

    @staticmethod
    def authorized_instance_ids(plugin: MonitorPlugin, actor_context, require_operate=False) -> set[str]:
        from apps.monitor.services.node_mgmt import InstanceConfigService

        if not actor_context:
            return set()
        object_ids = list(plugin.monitor_object.values_list("id", flat=True))
        if not object_ids:
            return set()
        ids: set[str] = set()
        for object_id in object_ids:
            ids.update(
                InstanceConfigService._get_authorized_monitor_instances(
                    actor_context,
                    object_id,
                    require_operate=require_operate,
                ).values_list("id", flat=True)
            )
        return ids

    @staticmethod
    def count_stale_instances(plugin: MonitorPlugin, actor_context) -> int:
        current = plugin_content_fingerprint(plugin)
        if not current:
            return 0
        authorized_ids = CollectConfigUpdateService.authorized_instance_ids(plugin, actor_context)
        if not authorized_ids:
            return 0
        return (
            CollectConfig.objects.filter(
                monitor_plugin=plugin,
                monitor_instance_id__in=authorized_ids,
            )
            .exclude(applied_content_sha256=current)
            .values("monitor_instance_id")
            .distinct()
            .count()
        )

    @staticmethod
    def count_stale_instances_for_plugins(plugins, actor_context) -> dict[int, int]:
        counts = {plugin.id: 0 for plugin in plugins or [] if getattr(plugin, "id", None) is not None}
        if not counts or not actor_context:
            return counts
        from apps.monitor.services.node_mgmt import InstanceConfigService

        plugin_fps: dict[int, str] = {}
        for plugin in plugins or []:
            plugin_id = getattr(plugin, "id", None)
            if plugin_id is None:
                continue
            fingerprint = plugin_content_fingerprint(plugin)
            if not fingerprint:
                continue
            plugin_fps[plugin_id] = fingerprint
        if not plugin_fps:
            return counts

        field = MonitorPlugin._meta.get_field("monitor_object")
        # fmt: off
        object_ids = set(
            field.remote_field.through.objects.filter(
                **{f"{field.m2m_column_name()}__in": plugin_fps}
            ).values_list(field.m2m_reverse_name(), flat=True)
        )
        # fmt: on

        authorized_ids: set[str] = set()
        for object_id in object_ids:
            try:
                authorized_ids.update(
                    InstanceConfigService._get_authorized_monitor_instances(
                        actor_context,
                        object_id,
                        require_operate=False,
                    ).values_list("id", flat=True)
                )
            except (UnauthorizedException, BaseAppException):
                logger.warning(
                    "event=collect_config_stale_count_skipped object_id=%s failed_stage=authorize error_type=auth_error",
                    object_id,
                )
            except Exception:
                logger.exception(
                    "event=collect_config_stale_count_failed object_id=%s failed_stage=authorize error_type=count_error",
                    object_id,
                )
        if not authorized_ids:
            return counts

        stale_q = Q()
        for plugin_id, fingerprint in plugin_fps.items():
            stale_q |= Q(monitor_plugin_id=plugin_id) & ~Q(applied_content_sha256=fingerprint)
        try:
            rows = (
                CollectConfig.objects.filter(stale_q, monitor_instance_id__in=authorized_ids)
                .values_list("monitor_plugin_id", "monitor_instance_id")
                .distinct()
            )
            grouped: dict[int, set] = defaultdict(set)
            for plugin_id, instance_id in rows:
                grouped[plugin_id].add(instance_id)
            for plugin_id in counts:
                counts[plugin_id] = len(grouped.get(plugin_id, ()))
        except Exception:
            logger.exception(
                "event=collect_config_stale_count_failed plugin_count=%s failed_stage=count error_type=count_error",
                len(plugin_fps),
            )
        return counts

    @staticmethod
    def annotate_plugin_stale_counts(plugins, results: list[dict], actor_context) -> None:
        try:
            counts = CollectConfigUpdateService.count_stale_instances_for_plugins(plugins, actor_context)
        except Exception:
            logger.exception(
                "event=collect_config_stale_count_failed plugin_count=%s failed_stage=annotate error_type=count_error",
                len(plugins or []),
            )
            counts = {}
        for result in results or []:
            plugin_id = result.get("id")
            result["stale_instance_count"] = int(counts.get(plugin_id, 0) or 0)

    @staticmethod
    def stale_summary(plugin: MonitorPlugin | None, actor_context, *, previous_fingerprint: str = "") -> dict:
        if plugin is None:
            return {
                "stale_instance_count": 0,
                "plugin_id": None,
                "monitor_object_id": None,
                "first_fingerprint": False,
            }
        from apps.monitor.services.collector_release_plugin import CollectorReleasePluginService

        current = plugin_content_fingerprint(plugin)
        previous = (previous_fingerprint or "").strip()
        first_fingerprint = bool(current) and not previous
        try:
            count = CollectConfigUpdateService.count_stale_instances(plugin, actor_context)
        except (UnauthorizedException, BaseAppException):
            logger.warning(
                "event=collect_config_stale_count_skipped plugin_id=%s failed_stage=authorize error_type=auth_error",
                plugin.id,
            )
            count = 0
        except Exception:
            logger.exception(
                "event=collect_config_stale_count_failed plugin_id=%s failed_stage=count error_type=count_error",
                plugin.id,
            )
            count = 0
        return {
            "stale_instance_count": count,
            "plugin_id": plugin.id,
            "monitor_object_id": CollectorReleasePluginService.resolve_entry_monitor_object_id(
                plugin_name=plugin.name,
                collector=plugin.collector,
            ),
            "first_fingerprint": first_fingerprint,
        }

    @staticmethod
    def filter_instance_qs(qs, query_data):
        if not _truthy((query_data or {}).get("need_update")):
            return qs
        plugin_id = (query_data or {}).get("monitor_plugin_id")
        configs = CollectConfig.objects.filter(
            monitor_plugin__isnull=False,
            monitor_plugin__pack_content_sha256__gt="",
        ).exclude(applied_content_sha256=F("monitor_plugin__pack_content_sha256"))
        if plugin_id not in (None, ""):
            configs = configs.filter(monitor_plugin_id=plugin_id)
        return qs.filter(id__in=configs.values("monitor_instance_id"))

    @staticmethod
    def annotate_instance_plugins(results: list[dict]) -> None:
        if not results:
            return
        instance_ids = [item.get("instance_id") for item in results if item.get("instance_id")]
        configs = list(
            CollectConfig.objects.filter(
                monitor_instance_id__in=instance_ids,
                monitor_plugin__isnull=False,
            ).select_related("monitor_plugin")
        )
        stale_by_instance_plugin: dict[tuple, dict] = {}
        applied_version_by_instance_plugin: dict[tuple, set[str]] = {}
        for config in configs:
            plugin = config.monitor_plugin
            key = (config.monitor_instance_id, plugin.id)
            applied_version = (getattr(config, "applied_pack_version", None) or "").strip()
            if applied_version:
                applied_version_by_instance_plugin.setdefault(key, set()).add(applied_version)
            elif not is_config_stale(config, plugin):
                # 已对齐但未落版本号：可安全回退到当前插件包版本
                current_version = (getattr(plugin, "pack_version", None) or "").strip()
                if current_version:
                    applied_version_by_instance_plugin.setdefault(key, set()).add(current_version)
            if not is_config_stale(config, plugin):
                continue
            bucket = stale_by_instance_plugin.setdefault(key, {"need_update": True, "unedited": False, "edited": False})
            if is_config_hand_edited(config):
                bucket["edited"] = True
            else:
                bucket["unedited"] = True

        for item in results:
            instance_id = item.get("instance_id")
            instance_need_update = False
            instance_can_update = False
            for plugin_info in item.get("plugins") or []:
                plugin_id = plugin_info.get("plugin_id")
                key = (instance_id, plugin_id)
                bucket = stale_by_instance_plugin.get(key)
                need_update = bool(bucket)
                can_update = bool(bucket and bucket["unedited"])
                hand_edited = bool(bucket and bucket["edited"] and not bucket["unedited"])
                applied_versions = sorted(applied_version_by_instance_plugin.get(key) or [])
                plugin_info["need_update"] = need_update
                plugin_info["hand_edited"] = hand_edited
                plugin_info["can_update"] = can_update
                plugin_info["applied_pack_version"] = " / ".join(applied_versions)
                plugin_info["latest_pack_version"] = plugin_info.get("pack_version") or ""
                instance_need_update = instance_need_update or need_update
                instance_can_update = instance_can_update or can_update
            item["need_update"] = instance_need_update
            item["can_update"] = instance_can_update

    @staticmethod
    def _resolve_template(config_obj: CollectConfig) -> MonitorPluginConfigTemplate:
        plugin = config_obj.monitor_plugin
        if plugin is None:
            raise BaseAppException("采集配置未绑定监控插件")
        qs = MonitorPluginConfigTemplate.objects.filter(
            plugin=plugin,
            type=config_obj.config_type,
            file_type=config_obj.file_type,
        )
        qs = qs.filter(config_type="child") if config_obj.is_child else qs.exclude(config_type="child")
        template = qs.order_by("id").first()
        if template is None:
            raise BaseAppException("未找到可用于重渲染的采集模板")
        return template

    @staticmethod
    def _load_node_payload(node_mgmt: NodeMgmt, config_obj: CollectConfig) -> dict:
        if config_obj.is_child:
            rows = node_mgmt.get_child_configs_by_ids([config_obj.id]) or []
        else:
            rows = node_mgmt.get_configs_by_ids([config_obj.id]) or []
        if not rows:
            raise BaseAppException("未找到已下发的采集配置内容")
        return rows[0]

    @staticmethod
    def _raw_content(config_obj: CollectConfig, payload: dict) -> str:
        if config_obj.is_child:
            return payload.get("content") or ""
        return payload.get("content") or payload.get("config_template") or ""

    @staticmethod
    def _build_render_context(config_obj: CollectConfig, payload: dict) -> dict:
        instance = config_obj.monitor_instance
        plugin = config_obj.monitor_plugin
        raw_content = CollectConfigUpdateService._raw_content(config_obj, payload)
        parsed = {}
        if config_obj.file_type == "toml" and raw_content:
            try:
                parsed = ConfigFormat.toml_to_dict(raw_content)
            except Exception as exc:
                raise BaseAppException("采集配置内容无法解析，无法按新模板重渲染") from exc
        elif config_obj.file_type == "yaml" and raw_content:
            from apps.monitor.services.collect_config_rerender import quote_unquoted_jinja

            try:
                parsed = ConfigFormat.yaml_to_dict(quote_unquoted_jinja(raw_content)) or {}
            except Exception:
                # 占位符收成字符串后仍解析不了时，继续用 env 和实例上下文重渲染，不整条跳过。
                parsed = {}

        context = _flatten_parsed_content(parsed)
        if config_obj.file_type == "toml" and parsed:
            from apps.monitor.utils.snmp_interface_filters import interface_filter_template_vars

            for key, value in interface_filter_template_vars(parsed).items():
                if not context.get(key):
                    context[key] = value
        context.update(_unwrap_env_config(payload.get("env_config") or {}, config_obj.id))
        context["type"] = config_obj.config_type
        context["config_id"] = config_obj.id.upper()
        context["collect_type"] = config_obj.collect_type
        context["collector"] = config_obj.collector
        context["plugin_id"] = plugin.template_id or plugin.id
        context["monitor_plugin_id"] = plugin.id
        context["instance_id"] = instance.id
        if instance.interval not in (None, "") and not context.get("interval"):
            context["interval"] = instance.interval
        if instance.ip not in (None, "") and not context.get("ip"):
            context["ip"] = instance.ip
        if not context.get("instance_type"):
            context["instance_type"] = getattr(instance.monitor_object, "name", "") or ""
        if not context.get("node_id"):
            context["node_id"] = getattr(instance, "node_id", None) or payload.get("node_id") or ""
        if not str(context.get("operating_system") or "").strip():
            from apps.monitor.utils.plugin_controller import resolve_operating_system

            resolved_os = resolve_operating_system(context)
            if resolved_os:
                context["operating_system"] = resolved_os
        try:
            from apps.monitor.utils.snmp_ifmib_capability import is_ifmib_capable_plugin
            from apps.monitor.utils.snmp_interface_template import has_interface_collection

            context["ifmib_capable"] = is_ifmib_capable_plugin(plugin)
            if context["ifmib_capable"]:
                context.setdefault("enable_ifmib", has_interface_collection(raw_content))
        except Exception:
            context.setdefault("ifmib_capable", False)
        return context

    @staticmethod
    def _write_content(node_mgmt: NodeMgmt, config_obj: CollectConfig, content: str, env_config=None):
        if config_obj.is_child:
            node_mgmt.update_child_config_content(config_obj.id, content, env_config)
        else:
            node_mgmt.update_config_content(config_obj.id, content, env_config)

    @staticmethod
    def _ensure_missing_rows(node_mgmt, plugin, configs):
        """实例已有某类型的一半、缺另一半时，按当前模板补建并挂到已有父配置。

        接入时没选的类型两半都没有，不补，避免重新下发多出用户没开的采集。
        """
        if not configs:
            return []
        templates = list(MonitorPluginConfigTemplate.objects.filter(plugin=plugin))
        created = []
        present_base = {row.config_type for row in configs if not row.is_child}
        present_child = {row.config_type for row in configs if row.is_child}
        for template in templates:
            is_child = template.config_type == "child"
            present = present_child if is_child else present_base
            if template.type in present:
                continue
            counterpart = [row for row in configs if row.config_type == template.type and bool(row.is_child) != is_child]
            if not counterpart:
                continue
            row = CollectConfigUpdateService._create_missing_row(node_mgmt, plugin, counterpart + configs, template, is_child)
            if row is None:
                continue
            current = next((item for item in configs if item.id == row.id), None)
            if current is not None:
                current.config_type = row.config_type
                current.file_type = row.file_type
                current.is_child = row.is_child
                current.collector = row.collector
                current.applied_content_sha256 = ""
                current.applied_rendered_sha256 = ""
            else:
                created.append(row)
            present.add(template.type)
        return created

    @staticmethod
    def _resolve_missing_config_id(node_mgmt, source, plugin, template, is_child, node_id, collector_name):
        """先定新行自己的 id。对上的进程配置不另造一份；对不上也不给节点再加同名进程。"""
        if is_child:
            return CollectConfigUpdateService._resolve_missing_child_id(source, template, node_id)
        from apps.monitor.services.collect_config_rerender import child_env_sources, match_process_configurations
        from apps.node_mgmt.models.sidecar import CollectorConfiguration

        instance = source.monitor_instance
        matched = match_process_configurations(
            source,
            [node_id],
            [collector_name],
            child_env_sources(node_mgmt, source),
        )
        if len(matched) == 1:
            target = matched[0]
            existing = CollectConfig.objects.filter(id=target["id"]).first()
            if existing is None:
                return target["id"], "create"
            same_instance = str(existing.monitor_instance_id) == str(getattr(instance, "id", ""))
            same_plugin = existing.monitor_plugin_id == plugin.id
            same_type = existing.config_type == template.type and bool(existing.is_child) == bool(is_child)
            if existing.is_child:
                return None, "blocked"
            if same_instance and same_plugin and same_type:
                return None, "present"
            if same_instance and same_plugin:
                return target["id"], "retarget"
            return None, "blocked"
        if CollectorConfiguration.objects.filter(nodes__id=node_id, collector__name=collector_name).distinct().exists():
            return None, "blocked"
        return uuid.uuid4().hex, "create"

    @staticmethod
    def _resolve_missing_child_id(source, template, node_id):
        """子配置的监控行丢了时，先挂回节点上已有的那一份，不再另建一份。"""
        from apps.module_link.collect_config_bindings import node_child_sources
        from apps.monitor.services.collect_config_rerender import _recover_endpoint, _recover_host, choose_missing_child

        if not node_id:
            return None, "blocked"
        instance = getattr(source, "monitor_instance", None)
        instance_id = getattr(source, "monitor_instance_id", None) or getattr(instance, "id", None)
        rows = list(node_child_sources([node_id], [template.type], collect_type=getattr(source, "collect_type", None)))
        owner_rows = CollectConfig.objects.filter(id__in=[key for key, _, _ in rows]).values_list("id", "monitor_instance_id", "monitor_plugin_id")
        other_plugin_ids = {config_id for config_id, _owner, plugin_id in owner_rows if plugin_id != source.monitor_plugin_id}
        owners = {config_id: owner for config_id, owner, _plugin_id in owner_rows}
        # 已归别的插件的子配置不能挂回，也不能当成本插件已有。
        candidates = [(key, content, env, owners.get(key)) for key, content, env in rows if key not in other_plugin_ids]
        host = _recover_host(instance)
        _host, port = _recover_endpoint(instance)
        config_id, action = choose_missing_child(candidates, instance_id, host=host, port=port)
        if action == "create":
            return uuid.uuid4().hex, "create"
        return config_id, action

    @staticmethod
    def _monitor_row_for_existing_node_config(config_id, plugin, source, template, collector_name, is_child):
        """节点配置还在，只把监控行挂回去，不新建第二份节点配置。"""
        if is_child:
            from apps.node_mgmt.models.sidecar import ChildConfig

            parent_name = ChildConfig.objects.filter(id=config_id).values_list("collector_config__collector__name", flat=True).first()
            if parent_name:
                collector_name = parent_name
        if CollectConfig.objects.filter(id=config_id).exists():
            return None
        CollectConfig.objects.create(
            id=config_id,
            collector=collector_name,
            monitor_instance=source.monitor_instance,
            monitor_plugin=plugin,
            collect_type=source.collect_type,
            config_type=template.type,
            file_type=template.file_type,
            is_child=is_child,
            content_hand_edited=False,
        )
        return CollectConfig.objects.select_related("monitor_instance__monitor_object", "monitor_plugin").filter(id=config_id).first()

    @staticmethod
    def _retarget_base_row(config_id, plugin, source, template, collector_name):
        """进程配置已经挂在本实例的另一条类型上。改成当前主模板，不再造第二份进程。"""
        from django.db import IntegrityError

        row = CollectConfig.objects.filter(id=config_id, monitor_instance_id=source.monitor_instance_id).first()
        if row is None or row.monitor_plugin_id != plugin.id:
            return None
        row.collector = collector_name
        row.collect_type = source.collect_type
        row.config_type = template.type
        row.file_type = template.file_type
        row.is_child = False
        row.content_hand_edited = False
        row.applied_content_sha256 = ""
        row.applied_rendered_sha256 = ""
        try:
            row.save(
                update_fields=[
                    "collector",
                    "collect_type",
                    "config_type",
                    "file_type",
                    "is_child",
                    "content_hand_edited",
                    "applied_content_sha256",
                    "applied_rendered_sha256",
                    "updated_at",
                ]
            )
        except IntegrityError as exc:
            raise BaseAppException("采集主配置类型冲突") from exc
        return CollectConfig.objects.select_related("monitor_instance__monitor_object", "monitor_plugin").filter(id=config_id).first()

    @staticmethod
    def _create_missing_row(node_mgmt, plugin, configs, template, is_child):
        from apps.monitor.services.collect_config_rerender import (
            _placeholders_for_names,
            _ui_fields,
            assert_launch_env_complete,
            child_env_sources,
            creation_env_from_counterpart,
            merged_env_for_redispatch,
            plaintext_secrets_for_create,
            rendered_blocks_missing_row,
            restore_disk_template_variables,
            task_secret_envs,
        )
        from apps.monitor.utils.plugin_controller import Controller, drop_blank_oracle_restart_interval
        from apps.node_mgmt.models.sidecar import CollectorConfiguration

        source = configs[0]
        instance = source.monitor_instance
        node_id = CollectConfigUpdateService._node_id_for_configs(configs)
        collector_name = "Telegraf" if is_child else str(plugin.collector or plugin.name or "").strip()
        if not node_id or not collector_name:
            raise BaseAppException("采集主配置未定位" if not is_child else "采集子配置未定位")
        config_id, action = CollectConfigUpdateService._resolve_missing_config_id(
            node_mgmt,
            source,
            plugin,
            template,
            is_child,
            node_id,
            collector_name,
        )
        if action == "retarget":
            row = CollectConfigUpdateService._retarget_base_row(config_id, plugin, source, template, collector_name)
            if row is None:
                raise BaseAppException("采集主配置未定位")
            return row
        if action == "blocked":
            raise BaseAppException("采集主配置未定位" if not is_child else "采集子配置未定位")
        if action == "adopt":
            return CollectConfigUpdateService._monitor_row_for_existing_node_config(config_id, plugin, source, template, collector_name, is_child)
        if action != "create" or not config_id:
            return None
        try:
            payload = CollectConfigUpdateService._load_node_payload(node_mgmt, source)
            original = CollectConfigUpdateService._raw_content(source, payload)
            context = CollectConfigUpdateService._build_render_context(source, payload)
            stored_env = payload.get("env_config") if isinstance(payload.get("env_config"), dict) else {}
            restore_disk_template_variables(
                template.content,
                context,
                original,
                instance,
                env=stored_env,
                sibling_envs=task_secret_envs(node_mgmt, source),
            )
            # 新建行的正文要使用自己的 id。源行若是主配置，子模板里的 ${NAME__{{ config_id }}} 不能写成主配置 id。
            context["config_id"] = str(config_id).upper()
            rendered = Controller(
                {
                    "collector": collector_name,
                    "collect_type": source.collect_type,
                    "monitor_plugin_id": plugin.id,
                }
            ).render_template(template.content, context, escape_toml_strings=template.file_type == "toml")
        except Exception as exc:
            logger.warning(
                "event=collect_config_missing_row_skipped plugin_id=%s template_type=%s failed_stage=render error_type=%s",
                plugin.id,
                template.type,
                type(exc).__name__,
            )
            raise BaseAppException("采集配置未补齐") from exc
        if rendered_blocks_missing_row(rendered, _ui_fields(source)):
            raise BaseAppException("采集配置未补齐")
        placeholder = type("MissingDispatch", (), {})()
        placeholder.id = config_id
        placeholder.is_child = is_child
        placeholder.collector = collector_name
        placeholder.monitor_plugin = plugin
        placeholder.monitor_plugin_id = plugin.id
        placeholder.monitor_instance_id = instance.id
        placeholder.monitor_instance = instance
        # 进程还要读不在启动参数里的键（账号、密码、服务名），只补占位符会让进程连不上。
        base_env = creation_env_from_counterpart(stored_env, source.id, to_child=is_child, new_id=config_id)
        env_config = (
            merged_env_for_redispatch(
                placeholder,
                base_env,
                sibling_envs=child_env_sources(node_mgmt, source),
            )
            or base_env
        )
        env_config = drop_blank_oracle_restart_interval(env_config, collector=plugin.collector, config_type=template.type)
        if not is_child:
            assert_launch_env_complete(_placeholders_for_names([collector_name]), env_config)
        env_config = plaintext_secrets_for_create(env_config)
        try:
            if not is_child and not CollectorConfiguration.objects.filter(id=config_id).exists():
                node_mgmt.batch_create_configs_and_child_configs(
                    [
                        {
                            "id": config_id,
                            "name": f"{collector_name}-{config_id}",
                            "content": rendered,
                            "node_id": node_id,
                            "collector_name": collector_name,
                            "env_config": env_config,
                        }
                    ],
                    [],
                )
            elif is_child:
                node_mgmt.batch_create_configs_and_child_configs(
                    [],
                    [
                        {
                            "id": config_id,
                            "collect_type": source.collect_type,
                            "type": template.type,
                            "content": rendered,
                            "node_id": node_id,
                            "collector_name": collector_name,
                            "env_config": env_config,
                        }
                    ],
                )
        except BaseAppException:
            raise
        except Exception as exc:
            logger.warning(
                "event=collect_config_missing_row_skipped plugin_id=%s template_type=%s failed_stage=create error_type=%s",
                plugin.id,
                template.type,
                type(exc).__name__,
            )
            raise BaseAppException("采集配置未补齐") from exc
        existing = CollectConfig.objects.filter(id=config_id).first()
        if existing is not None:
            if str(existing.monitor_instance_id) != str(instance.id):
                raise BaseAppException("采集配置未补齐")
            return CollectConfig.objects.select_related("monitor_instance__monitor_object", "monitor_plugin").filter(id=config_id).first()
        CollectConfig.objects.create(
            id=config_id,
            collector=collector_name,
            monitor_instance=instance,
            monitor_plugin=plugin,
            collect_type=source.collect_type,
            config_type=template.type,
            file_type=template.file_type,
            is_child=is_child,
            content_hand_edited=False,
        )
        return CollectConfig.objects.select_related("monitor_instance__monitor_object", "monitor_plugin").filter(id=config_id).first()

    @staticmethod
    def _node_id_for_configs(configs):
        instance = getattr(configs[0], "monitor_instance", None)
        node_id = getattr(instance, "node_id", None) or ""
        if node_id:
            return node_id
        from apps.module_link.collect_config_bindings import first_bound_node

        return first_bound_node([(config.id, config.is_child) for config in configs])

    @staticmethod
    def _interface_filters_from_content(file_type, content):
        if file_type != "toml" or not content:
            return {}
        parsed = ConfigFormat.toml_to_dict(content)
        from apps.monitor.utils.snmp_interface_filters import interface_filter_template_vars

        return interface_filter_template_vars(parsed)

    @staticmethod
    def _render_collect_config(
        node_mgmt: NodeMgmt,
        config_obj: CollectConfig,
        *,
        discard_hand_edited: bool = False,
        apply_process_env: bool = True,
    ) -> dict:
        from apps.monitor.utils.plugin_controller import Controller

        payload = CollectConfigUpdateService._load_node_payload(node_mgmt, config_obj)
        original = CollectConfigUpdateService._raw_content(config_obj, payload)
        if not discard_hand_edited and is_config_hand_edited(config_obj, original):
            raise HandEditedCollectConfigError("采集配置已手改，禁止一键覆盖")
        template = CollectConfigUpdateService._resolve_template(config_obj)
        context = CollectConfigUpdateService._build_render_context(config_obj, payload)
        from apps.monitor.services.collect_config_rerender import (
            _placeholders_for_names,
            assert_launch_env_complete,
            merged_env_for_redispatch,
            place_process_bare_env,
            restore_disk_template_variables,
            retain_unrecovered_yaml_secrets,
            sibling_child_envs,
            task_secret_envs,
        )

        stored_env = payload.get("env_config") if isinstance(payload.get("env_config"), dict) else {}
        sibling_envs = sibling_child_envs(node_mgmt, config_obj)
        recovered_secrets = restore_disk_template_variables(
            template.content,
            context,
            original,
            config_obj.monitor_instance,
            env=stored_env,
            sibling_envs=task_secret_envs(node_mgmt, config_obj),
        )
        if apply_process_env:
            place_process_bare_env(node_mgmt, config_obj, sibling_envs)
        # 子 env 只合并进它挂上的父配置。父行不存在时不能把裸键写进这份子配置。
        env_to_write = merged_env_for_redispatch(
            config_obj,
            stored_env,
            sibling_envs=sibling_envs,
            bare_on_child=False,
        )
        if not config_obj.is_child:
            assert_launch_env_complete(
                _placeholders_for_names([config_obj.collector]),
                env_to_write if env_to_write is not None else stored_env,
            )
        controller = Controller(pick_attrs(config_obj, "collector", "collect_type", "monitor_plugin_id"))
        try:
            rendered = controller.render_template(
                template.content,
                context,
                escape_toml_strings=config_obj.file_type == "toml",
            )
            rendered = retain_unrecovered_yaml_secrets(template.content, original, rendered, recovered_secrets)
        except Exception as exc:
            raise BaseAppException("采集配置重渲染失败") from exc
        if config_obj.vault_credential_id:
            rendered = _retain_vault_template_content(config_obj, original, rendered)
        return {
            "original": original,
            "rendered": rendered,
            "stored_env": stored_env,
            "env_to_write": env_to_write,
        }

    @staticmethod
    def _rerender_one(
        node_mgmt: NodeMgmt,
        config_obj: CollectConfig,
        plugin_fp: str,
        *,
        discard_hand_edited: bool = False,
    ) -> None:
        prepared = CollectConfigUpdateService._render_collect_config(
            node_mgmt,
            config_obj,
            discard_hand_edited=discard_hand_edited,
            apply_process_env=True,
        )
        original = prepared["original"]
        rendered = prepared["rendered"]
        stored_env = prepared["stored_env"]
        env_to_write = prepared["env_to_write"]
        try:
            CollectConfigUpdateService._write_content(node_mgmt, config_obj, rendered, env_to_write)
        except Exception as exc:
            try:
                CollectConfigUpdateService._write_content(node_mgmt, config_obj, original, stored_env if env_to_write is not None else None)
            except Exception:
                logger.exception(
                    "event=collect_config_update_rollback_failed config_id=%s failed_stage=rollback error_type=rollback_error",
                    config_obj.id,
                )
            raise BaseAppException("采集配置写入失败，已尝试回滚") from exc
        stamp_applied(config_obj, plugin_fp=plugin_fp, rendered_content=rendered, hand_edited=False)
        config_obj.save(
            update_fields=[
                "applied_content_sha256",
                "applied_rendered_sha256",
                "applied_pack_version",
                "content_hand_edited",
                "updated_at",
            ]
        )

    @staticmethod
    def _tagged_child_config_facts(instance_id):
        from apps.module_link.collect_config_bindings import child_template_candidates
        from apps.monitor.services.collect_config_rerender import content_tags_instance

        for row in child_template_candidates(instance_id):
            if content_tags_instance(row.content, instance_id):
                yield row.config_type, row.collect_type, row.collector_config_id

    @staticmethod
    def _plugins_tagged_on_instances(instance_ids):
        """从节点正文标签或本实例节点上的进程 env 找回还没有 CollectConfig 的插件。对不上就不猜。"""
        from apps.monitor.models import MonitorInstance
        from apps.monitor.services.collect_config_rerender import matching_process_rows

        found = {}
        for instance_id in instance_ids or []:
            present = set(CollectConfig.objects.filter(monitor_instance_id=instance_id).values_list("monitor_plugin_id", flat=True))
            tagged_parent_ids = []
            for config_type, collect_type, parent_id in CollectConfigUpdateService._tagged_child_config_facts(instance_id):
                if parent_id:
                    tagged_parent_ids.append(parent_id)
                plugin = CollectConfigUpdateService._plugin_for_tags(config_type, collect_type)
                if plugin is not None and plugin.id not in present:
                    found[plugin.id] = plugin
            instance = MonitorInstance.objects.filter(id=instance_id).first()
            node_ids = CollectConfigUpdateService._instance_node_ids(instance_id, instance, tagged_parent_ids=tagged_parent_ids)
            for row in matching_process_rows(instance, node_ids=node_ids):
                if not row.collector_id:
                    continue
                plugin = CollectConfigUpdateService._plugin_for_collector(row.collector.name)
                if plugin is not None and plugin.id not in present:
                    found[plugin.id] = plugin
        return list(found.values())

    @staticmethod
    def _instance_node_ids(instance_id, instance=None, *, tagged_parent_ids=None):
        """实例行、已有采集配置和带本实例标签的子配置所在节点。没有这些关联就不扩大到别的节点。"""
        from apps.module_link.collect_config_bindings import bound_node_ids

        node_ids = set()
        if getattr(instance, "node_id", None):
            node_ids.add(instance.node_id)
        config_rows = list(CollectConfig.objects.filter(monitor_instance_id=instance_id).values_list("id", "is_child"))
        child_ids = [config_id for config_id, is_child in config_rows if is_child]
        base_ids = [config_id for config_id, is_child in config_rows if not is_child]
        if tagged_parent_ids is None:
            tagged_parent_ids = [parent_id for _, _, parent_id in CollectConfigUpdateService._tagged_child_config_facts(instance_id) if parent_id]
        base_ids.extend(tagged_parent_ids)
        node_ids.update(bound_node_ids(base_ids, child_ids))
        return [node_id for node_id in node_ids if node_id]

    @staticmethod
    def _plugin_for_tags(config_type, collect_type):
        if not config_type:
            return None
        plugins = {}
        templates = MonitorPluginConfigTemplate.objects.filter(type=config_type).select_related("plugin")
        for template in templates:
            plugin = template.plugin
            if collect_type and getattr(plugin, "collect_type", "") and plugin.collect_type != collect_type:
                continue
            plugins[plugin.id] = plugin
        if len(plugins) != 1:
            return None
        return next(iter(plugins.values()))

    @staticmethod
    def _plugin_for_collector(collector_name):
        from django.db.models import Q

        name = str(collector_name or "").strip()
        if not name:
            return None
        plugins = list(MonitorPlugin.objects.filter(Q(collector=name) | Q(name=name)).distinct())
        if len(plugins) != 1:
            return None
        return plugins[0]

    @staticmethod
    def _single_base_template(plugin):
        templates = list(MonitorPluginConfigTemplate.objects.filter(plugin=plugin).exclude(config_type="child"))
        if len({template.type for template in templates}) != 1:
            return None
        return templates[0]

    @staticmethod
    def _adopt_tagged_rows(instance_id, plugin):
        """把已经打着本实例标签、但监控侧丢了行的节点配置挂回来。不新建节点配置，也不编连接信息。"""
        from apps.module_link.collect_config_bindings import base_template_candidates, child_template_candidates
        from apps.monitor.models import MonitorInstance
        from apps.monitor.services.collect_config_rerender import content_tags_instance, matching_process_rows

        if CollectConfig.objects.filter(monitor_instance_id=instance_id, monitor_plugin=plugin).exists():
            return []
        instance = MonitorInstance.objects.select_related("monitor_object").filter(id=instance_id).first()
        if instance is None:
            return []
        created = []

        def attach(config_id, collector, *, config_type, file_type, is_child, collect_type=""):
            CollectConfig.objects.create(
                id=config_id,
                collector=collector,
                monitor_instance=instance,
                monitor_plugin=plugin,
                collect_type=collect_type or plugin.collect_type or "",
                config_type=config_type,
                file_type=file_type,
                is_child=is_child,
                content_hand_edited=False,
            )
            created.append(CollectConfig.objects.select_related("monitor_instance__monitor_object", "monitor_plugin").get(id=config_id))

        for row in child_template_candidates(instance_id, with_collector=True):
            if not content_tags_instance(row.content, instance_id):
                continue
            tagged = CollectConfigUpdateService._plugin_for_tags(row.config_type, row.collect_type)
            if tagged is None or tagged.id != plugin.id:
                continue
            if CollectConfig.objects.filter(id=row.id).exists():
                continue
            template = MonitorPluginConfigTemplate.objects.filter(plugin=plugin, type=row.config_type, config_type="child").order_by("id").first()
            collector_name = str(row.collector_name or "").strip()
            if collector_name:
                attach(
                    row.id,
                    collector_name,
                    collect_type=row.collect_type,
                    config_type=row.config_type,
                    file_type=template.file_type if template is not None else "toml",
                    is_child=True,
                )

        collector_names = {name for name in (plugin.collector, plugin.name) if name}
        node_ids = CollectConfigUpdateService._instance_node_ids(instance_id, instance)
        base_template = CollectConfigUpdateService._single_base_template(plugin)

        def attach_base(config_id, name):
            if name not in collector_names or CollectConfig.objects.filter(id=config_id).exists():
                return
            if base_template is not None:
                attach(config_id, name, config_type=base_template.type, file_type=base_template.file_type, is_child=False)

        # 先处理已定位的进程，再读正文。双重命中由监控行去重，不覆盖其他实例。
        for row in matching_process_rows(instance, collector_names, node_ids):
            if row.collector_id:
                attach_base(row.id, row.collector.name)
        for config_id, name, content in base_template_candidates(instance_id):
            if content_tags_instance(content or "", instance_id):
                attach_base(config_id, name)
        return created

    @staticmethod
    def preview_instances(instance_ids, plugin_id, actor_context) -> dict:
        raw_ids = [str(item) for item in (instance_ids or []) if item not in (None, "")]
        if not raw_ids:
            raise BaseAppException("instance_ids 不能为空")
        truncated = len(raw_ids) > _MAX_UPDATE_INSTANCES
        if truncated:
            raw_ids = raw_ids[:_MAX_UPDATE_INSTANCES]
        if plugin_id in (None, ""):
            plugins = list(
                MonitorPlugin.objects.filter(
                    id__in=CollectConfig.objects.filter(
                        monitor_instance_id__in=raw_ids,
                        monitor_plugin__isnull=False,
                    ).values("monitor_plugin_id")
                )
            )
            by_plugin = {plugin.id: plugin for plugin in plugins}
            for plugin in CollectConfigUpdateService._plugins_tagged_on_instances(raw_ids):
                by_plugin.setdefault(plugin.id, plugin)
            plugins = list(by_plugin.values())
        else:
            plugin = MonitorPlugin.objects.filter(id=plugin_id).first()
            if plugin is None:
                raise BaseAppException("监控插件不存在")
            plugins = [plugin]

        instances = []
        node_mgmt = NodeMgmt(is_local_client=True)
        for plugin in plugins:
            authorized_ids = CollectConfigUpdateService.authorized_instance_ids(
                plugin,
                actor_context,
                require_operate=True,
            )
            configs = list(
                CollectConfig.objects.filter(
                    monitor_instance_id__in=raw_ids,
                    monitor_plugin=plugin,
                ).select_related("monitor_instance__monitor_object", "monitor_plugin")
            )
            by_instance = defaultdict(list)
            for config_obj in configs:
                by_instance[config_obj.monitor_instance_id].append(config_obj)
            for instance_id in raw_ids:
                instance_configs = by_instance.get(instance_id) or []
                item = {
                    "instance_id": instance_id,
                    "plugin_id": plugin.id,
                    "plugin_name": plugin.name,
                    "configs": [],
                }
                if instance_id not in authorized_ids:
                    item["reason"] = "unauthorized"
                    instances.append(item)
                    continue
                if not instance_configs:
                    item["reason"] = "not_stale"
                    instances.append(item)
                    continue
                for config_obj in instance_configs:
                    config_item = {
                        "config_id": config_obj.id,
                        "config_type": config_obj.config_type,
                        "hand_edited": bool(config_obj.content_hand_edited),
                    }
                    try:
                        prepared = CollectConfigUpdateService._render_collect_config(
                            node_mgmt,
                            config_obj,
                            discard_hand_edited=True,
                            apply_process_env=False,
                        )
                    except Exception as exc:
                        logger.warning(
                            "event=collect_config_preview_item_failed config_id=%s instance_id=%s failed_stage=preview error_type=%s",
                            config_obj.id,
                            instance_id,
                            type(exc).__name__,
                        )
                        config_item["error_type"] = type(exc).__name__
                        item["configs"].append(config_item)
                        continue
                    original = prepared["original"]
                    rendered = prepared["rendered"]
                    current_filters = CollectConfigUpdateService._interface_filters_from_content(
                        config_obj.file_type,
                        original,
                    )
                    next_filters = CollectConfigUpdateService._interface_filters_from_content(
                        config_obj.file_type,
                        rendered,
                    )
                    config_item.update(
                        {
                            "hand_edited": is_config_hand_edited(config_obj, original),
                            "content_changed": original != rendered,
                            "interface_filters": {
                                "current": current_filters,
                                "next": next_filters,
                                "changed": current_filters != next_filters,
                            },
                        }
                    )
                    item["configs"].append(config_item)
                instances.append(item)
        return {
            "instances": instances,
            "truncated": truncated,
            "max_instances": _MAX_UPDATE_INSTANCES,
        }

    @staticmethod
    def update_instances(
        instance_ids,
        plugin_id,
        actor_context,
        discard_hand_edited=False,
        force_redispatch=False,
    ) -> dict:
        raw_ids = [str(item) for item in (instance_ids or []) if item not in (None, "")]
        if not raw_ids:
            raise BaseAppException("instance_ids 不能为空")
        truncated = len(raw_ids) > _MAX_UPDATE_INSTANCES
        if truncated:
            raw_ids = raw_ids[:_MAX_UPDATE_INSTANCES]
        if plugin_id in (None, ""):
            plugins = list(
                MonitorPlugin.objects.filter(
                    id__in=CollectConfig.objects.filter(
                        monitor_instance_id__in=raw_ids,
                        monitor_plugin__isnull=False,
                    ).values("monitor_plugin_id")
                )
            )
            by_plugin = {plugin.id: plugin for plugin in plugins}
            for plugin in CollectConfigUpdateService._plugins_tagged_on_instances(raw_ids):
                by_plugin.setdefault(plugin.id, plugin)
            plugins = list(by_plugin.values())
        else:
            plugin = MonitorPlugin.objects.filter(id=plugin_id).first()
            if plugin is None:
                raise BaseAppException("监控插件不存在")
            plugins = [plugin]
        if not plugins:
            return {
                "updated": [],
                "skipped": [{"instance_id": item, "reason": "not_stale"} for item in raw_ids],
                "failed": [],
                "truncated": truncated,
                "max_instances": _MAX_UPDATE_INSTANCES,
            }

        merged = {"updated": [], "skipped": [], "failed": []}
        for plugin in plugins:
            result = CollectConfigUpdateService._update_instances_for_plugin(
                raw_ids,
                plugin,
                actor_context,
                discard_hand_edited=bool(discard_hand_edited),
                force_redispatch=bool(force_redispatch),
            )
            merged["updated"].extend(result["updated"])
            merged["skipped"].extend(result["skipped"])
            merged["failed"].extend(result["failed"])
        # 同一实例多插件合并：任一失败则不算成功；跳过保留未成功也未失败的记录。
        failed_ids = {item.get("instance_id") for item in merged["failed"] if item.get("instance_id")}
        merged["updated"] = [item for item in dict.fromkeys(merged["updated"]) if item not in failed_ids]
        skipped_by_id = {}
        for item in merged["skipped"]:
            instance_id = item.get("instance_id")
            if not instance_id or instance_id in failed_ids or instance_id in merged["updated"]:
                continue
            skipped_by_id.setdefault(instance_id, item)
        merged["skipped"] = list(skipped_by_id.values())
        merged["truncated"] = truncated
        merged["max_instances"] = _MAX_UPDATE_INSTANCES
        return merged

    @staticmethod
    def _update_instances_for_plugin(
        raw_ids,
        plugin: MonitorPlugin,
        actor_context,
        discard_hand_edited=False,
        force_redispatch=False,
    ) -> dict:
        plugin_fp = plugin_content_fingerprint(plugin)
        # 重新下发不看版本和内容指纹，并覆盖手改与内容漂移，让节点配置回到当前模板。
        overwrite_edits = bool(discard_hand_edited or force_redispatch)
        if not plugin_fp and not force_redispatch:
            return {
                "updated": [],
                "skipped": [{"instance_id": item, "reason": "not_stale"} for item in raw_ids],
                "failed": [],
            }

        authorized_ids = CollectConfigUpdateService.authorized_instance_ids(
            plugin,
            actor_context,
            require_operate=True,
        )
        requested = set(raw_ids)
        configs = list(
            CollectConfig.objects.filter(
                monitor_instance_id__in=requested,
                monitor_plugin=plugin,
            ).select_related("monitor_instance__monitor_object", "monitor_plugin")
        )
        by_instance = defaultdict(list)
        for config_obj in configs:
            by_instance[config_obj.monitor_instance_id].append(config_obj)

        node_mgmt = NodeMgmt(is_local_client=True)
        updated = []
        skipped = []
        failed = []

        for instance_id in raw_ids:
            CollectConfigUpdateService._apply_plugin_update_to_instance(
                instance_id,
                by_instance.get(instance_id) or [],
                plugin,
                authorized_ids,
                node_mgmt,
                plugin_fp,
                discard_hand_edited=discard_hand_edited,
                force_redispatch=force_redispatch,
                overwrite_edits=overwrite_edits,
                updated=updated,
                skipped=skipped,
                failed=failed,
            )

        logger.info(
            "event=collect_config_update_finished plugin_id=%s updated=%s skipped=%s failed=%s",
            plugin.id,
            len(updated),
            len(skipped),
            len(failed),
        )
        return {"updated": updated, "skipped": skipped, "failed": failed}

    @staticmethod
    def _apply_plugin_update_to_instance(
        instance_id,
        instance_configs,
        plugin,
        authorized_ids,
        node_mgmt,
        plugin_fp,
        *,
        discard_hand_edited,
        force_redispatch,
        overwrite_edits,
        updated,
        skipped,
        failed,
    ):
        if not instance_configs:
            instance_configs = CollectConfigUpdateService._adopt_tagged_rows(instance_id, plugin)
        if not instance_configs:
            skipped.append({"instance_id": instance_id, "reason": "not_stale"})
            return
        if instance_id not in authorized_ids:
            # 无权限的请求实例按条跳过，避免整批失败。
            skipped.append({"instance_id": instance_id, "reason": "unauthorized"})
            return
        should_fill_rows = bool(force_redispatch or discard_hand_edited or any(is_config_stale(row, plugin) for row in instance_configs))
        instance_updated = False
        instance_edited = False
        instance_failed = False
        if should_fill_rows:
            try:
                instance_configs = list(instance_configs) + CollectConfigUpdateService._ensure_missing_rows(
                    node_mgmt,
                    plugin,
                    instance_configs,
                )
            except Exception as exc:
                # 缺的那行补不上要记失败，但已有的行照常重渲，进程缺的启动参数仍要补上。
                instance_failed = True
                logger.warning(
                    "event=collect_config_update_item_failed instance_id=%s failed_stage=ensure_rows error_type=%s",
                    instance_id,
                    type(exc).__name__,
                )
                failed.append({"instance_id": instance_id, "error_type": type(exc).__name__})
        vault_rows = [config_obj for config_obj in instance_configs if config_obj.vault_credential_id]
        plain_rows = [config_obj for config_obj in instance_configs if not config_obj.vault_credential_id]

        def should_render(config_obj):
            nonlocal instance_edited
            if not force_redispatch and not discard_hand_edited and not is_config_stale(config_obj, plugin):
                return False
            if is_config_hand_edited(config_obj) and not overwrite_edits:
                instance_edited = True
                return False
            return True

        def render(config_obj):
            nonlocal instance_updated
            CollectConfigUpdateService._rerender_one(node_mgmt, config_obj, plugin_fp, discard_hand_edited=overwrite_edits)
            instance_updated = True

        @contextmanager
        def record_failures(instance_id, config_obj):
            nonlocal instance_edited, instance_failed
            try:
                yield
            except HandEditedCollectConfigError:
                # 内容漂移等运行时手改检测：按跳过处理，勿计入失败回滚文案。
                instance_edited = True
            except Exception as exc:
                instance_failed = True
                logger.warning(
                    "event=collect_config_update_item_failed config_id=%s instance_id=%s failed_stage=rerender error_type=%s",
                    config_obj.id,
                    instance_id,
                    type(exc).__name__,
                )
                failed.append(
                    {
                        "instance_id": instance_id,
                        "config_id": config_obj.id,
                        "error_type": type(exc).__name__,
                    }
                )

        if vault_rows:
            with transaction.atomic():
                from apps.monitor.services.vault_credential.apply import lock_config_group

                locked = lock_config_group(instance_id, plugin.id) or []
                locked_by_id = {row.id: row for row in locked}
                for config_obj in vault_rows:
                    current = locked_by_id.get(config_obj.id)
                    if current is None or not current.vault_credential_id:
                        continue
                    # 托管行在锁内复查，逐行回滚后再记录失败。
                    with record_failures(instance_id, current), transaction.atomic():
                        if should_render(current):
                            render(current)
        for config_obj in plain_rows:
            # 普通行的预检异常由外层处理，只把写入异常记为单行失败。
            if should_render(config_obj):
                with record_failures(instance_id, config_obj):
                    render(config_obj)
        if instance_updated:
            CollectConfigUpdateService._restart_failed_process(instance_id, plugin)
        if instance_failed:
            # 同实例部分配置写入失败：不记入 updated，避免前端显示「已升级」
            return
        if instance_updated:
            updated.append(instance_id)
        elif instance_edited:
            skipped.append({"instance_id": instance_id, "reason": "hand_edited"})
        else:
            skipped.append({"instance_id": instance_id, "reason": "not_stale"})

    @staticmethod
    def _restart_failed_process(instance_id, plugin):
        """配置写好后，实例所在节点上这个插件的采集器仍是失败就立即 restart。下发失败不影响已写入的配置。"""
        from apps.node_mgmt.tasks.collector_auto_restart import restart_failed_collector_on_nodes

        collector_name = str(plugin.collector or plugin.name or "").strip()
        try:
            node_ids = CollectConfigUpdateService._instance_node_ids(instance_id)
            restart_failed_collector_on_nodes(node_ids, collector_name)
        except Exception as exc:
            logger.warning(
                "event=collect_config_restart_skipped instance_id=%s plugin_id=%s failed_stage=restart error_type=%s",
                instance_id,
                plugin.id,
                type(exc).__name__,
            )

    @staticmethod
    def restart_failed_postgres_telegraf(*, config_obj=None, node_ids=None, instance_id=None):
        """PostgreSQL 子配置写好或删掉后，节点上失败的 Telegraf 立即 restart。下发失败不影响已写入的配置。"""
        if config_obj is not None:
            if str(getattr(config_obj, "config_type", "") or "").lower() != "postgres":
                return
            instance_id = getattr(config_obj, "monitor_instance_id", instance_id)
        try:
            from apps.node_mgmt.tasks.collector_auto_restart import restart_failed_collector_on_nodes

            ids = [node_id for node_id in (node_ids or []) if node_id]
            if not ids and instance_id:
                ids = CollectConfigUpdateService._instance_node_ids(instance_id)
            restart_failed_collector_on_nodes(ids, "Telegraf")
        except Exception as exc:
            logger.warning(
                "event=postgres_telegraf_restart_skipped instance_id=%s failed_stage=restart error_type=%s",
                instance_id or "-",
                type(exc).__name__,
            )

    @staticmethod
    def mark_hand_edited(config_obj: CollectConfig, rendered_content: str, acknowledge_plugin: bool = False):
        """标记手改。默认不 acknowledge 新包指纹，避免「去编辑保存」误清 need_update。"""
        applied_rendered = (getattr(config_obj, "applied_rendered_sha256", None) or "").strip()
        content_changed = (not applied_rendered) or sha256_text(rendered_content) != applied_rendered
        update_fields = ["content_hand_edited", "updated_at"]
        if acknowledge_plugin:
            plugin_fp = plugin_content_fingerprint(config_obj.monitor_plugin)
            if plugin_fp:
                config_obj.applied_content_sha256 = plugin_fp
                plugin = config_obj.monitor_plugin
                config_obj.applied_pack_version = (getattr(plugin, "pack_version", None) or "") if plugin else ""
                update_fields.extend(["applied_content_sha256", "applied_pack_version"])
        if content_changed:
            config_obj.content_hand_edited = True
        config_obj.save(update_fields=update_fields)
