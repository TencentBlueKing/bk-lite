from django.db import transaction
from django.utils import timezone

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.monitor.constants.database import DatabaseConstants
from apps.monitor.models import MonitorPlugin, MonitorPluginUITemplate
from apps.monitor.models.monitor_metrics import Metric, MetricGroup
from apps.monitor.models.monitor_object import MonitorObject, MonitorObjectType
from apps.monitor.services.instance_facts import InstanceFactResolver
from apps.monitor.utils.display_fields_seed import build_seed_display_fields, merge_display_fields_bindings
from apps.monitor.utils.instance_id_keys import resolve_metric_instance_id_keys, resolve_monitor_object_instance_id_keys
from apps.monitor.utils.node_selector import normalize_node_selector


class MonitorPluginService:
    @staticmethod
    def normalize_metric_dimensions(dimensions):
        if not isinstance(dimensions, list):
            return []

        normalized = []
        seen = set()
        for dimension in dimensions:
            if isinstance(dimension, dict):
                name = str(dimension.get("name") or "").strip()
                if not name or name in seen:
                    continue
                item = dict(dimension)
                item["name"] = name
                normalized.append(item)
                seen.add(name)
                continue

            name = str(dimension or "").strip()
            if name and name not in seen:
                normalized.append({"name": name})
                seen.add(name)

        return normalized

    @staticmethod
    def _extract_monitor_object_names(data: dict) -> list[str]:
        if data.get("is_compound_object"):
            return [item.get("name") for item in data.get("objects", []) if item.get("name")]
        return [data.get("name")] if data.get("name") else []

    @staticmethod
    def _normalize_identity_names(names) -> set[str]:
        normalized = set()
        for name in names or []:
            text = str(name or "").strip()
            if text:
                normalized.add(text)
        return normalized

    @staticmethod
    def _format_identity_names(names: set[str]) -> str:
        if not names:
            return "（无）"
        return "、".join(sorted(names))

    @staticmethod
    def reject_conflicting_pack_plugin(data: dict) -> None:
        """采集包撞上已有插件时，监控对象集合或采集类型冲突则拒绝覆盖。

        同对象、同采集类型的升级仍允许继续写入。冲突在任何 update_or_create / M2M
        替换之前抛出，避免原插件、原关联对象和原指标被静默改掉。
        """
        plugin_name = str(data.get("plugin") or "").strip()
        if not plugin_name:
            return

        # 先取主键再按主键加锁，避免 select_for_update().first() 在不支持
        # LIMIT + FOR UPDATE 的库上失败。
        plugin_id = MonitorPlugin.objects.filter(name=plugin_name).values_list("pk", flat=True).first()
        if plugin_id is None:
            return
        locked_rows = list(MonitorPlugin.objects.select_for_update().filter(pk=plugin_id))
        if not locked_rows:
            return
        existing = locked_rows[0]

        incoming_objects = MonitorPluginService._normalize_identity_names(
            MonitorPluginService._extract_monitor_object_names(data)
        )
        existing_objects = MonitorPluginService._normalize_identity_names(
            existing.monitor_object.values_list("name", flat=True)
        )
        incoming_collect_type = str(data.get("collect_type") or "").strip()
        existing_collect_type = str(existing.collect_type or "").strip()
        object_conflict = incoming_objects != existing_objects
        collect_type_conflict = incoming_collect_type != existing_collect_type
        if not object_conflict and not collect_type_conflict:
            return

        message = f"采集包插件名「{existing.name}」与已有插件撞名，已拒绝覆盖，避免破坏原插件和监控对象。"
        if object_conflict:
            message += (
                f"库中原关联对象：{MonitorPluginService._format_identity_names(existing_objects)}；"
                f"采集包声明对象：{MonitorPluginService._format_identity_names(incoming_objects)}。"
            )
        if collect_type_conflict:
            existing_label = existing_collect_type or "（空）"
            incoming_label = incoming_collect_type or "（空）"
            message += f"库中原采集类型：{existing_label}；采集包声明采集类型：{incoming_label}。"
        raise BaseAppException(message)

    @staticmethod
    def _sync_plugin_monitor_objects(plugin_name: str, monitor_object_names: list[str]):
        if not plugin_name:
            return

        plugin_obj = MonitorPlugin.objects.filter(name=plugin_name).first()
        if not plugin_obj:
            return

        monitor_objects = MonitorObject.objects.filter(name__in=monitor_object_names)
        plugin_obj.monitor_object.set(monitor_objects)

    @staticmethod
    def get_ui_template_by_params(collector, collect_type, monitor_object_id, monitor_plugin_id=None):
        """获取插件的 UI 模板。

        Telegraf/http 下 Host AIX Remote、Host FreeBSD Remote、Host HP-UX Remote、Host Solaris Remote、Host Remote、Windows WMI 共享
        collector+collect_type+对象，必须按 plugin id 取值；多个匹配且未指定
        plugin 时不返回，避免把 WMI 用户名帮助套到 SSH 表单。
        """
        queryset = MonitorPluginUITemplate.objects.filter(
            plugin__monitor_object__id=monitor_object_id,
            plugin__collector=collector,
            plugin__collect_type=collect_type,
            plugin__template_type="builtin",
        ).select_related("plugin")
        if monitor_plugin_id not in (None, ""):
            queryset = queryset.filter(plugin_id=monitor_plugin_id)
            obj = queryset.first()
        else:
            matches = list(queryset[:2])
            obj = matches[0] if len(matches) == 1 else None
        return {
            "ui_template": obj.content if obj else None,
            "node_selector": getattr(obj.plugin, "node_selector", {}) if obj else {},
            "support_collect_detect": getattr(obj.plugin, "support_collect_detect", False) if obj else False,
        }

    @staticmethod
    def import_monitor_plugin(data: dict, *, reject_identity_conflict: bool = False):
        """Import monitor plugin"""
        if reject_identity_conflict:
            MonitorPluginService.reject_conflicting_pack_plugin(data)
        mark_objects_builtin = bool(data.pop("_mark_objects_builtin", False))
        if data.get("is_compound_object"):
            for object_info in data.get("objects", []):
                object_info.pop("is_builtin", None)
                if mark_objects_builtin:
                    object_info["is_builtin"] = True
        else:
            data.pop("is_builtin", None)
            if mark_objects_builtin:
                data["is_builtin"] = True
        plugin_name = data.get("plugin", "")
        monitor_object_names = MonitorPluginService._extract_monitor_object_names(data)

        if data.get("is_compound_object"):
            MonitorPluginService.import_compound_monitor_object(data)
        else:
            MonitorPluginService.import_basic_monitor_object(data)

        MonitorPluginService._sync_plugin_monitor_objects(plugin_name, monitor_object_names)

    @staticmethod
    def import_monitor_plugins(documents: list[dict]) -> None:
        """跨插件批量导入，供内置目录初始化使用。"""
        from apps.monitor.services.plugin_import_bulk import import_monitor_plugins

        import_monitor_plugins(documents)

    @staticmethod
    def _ensure_language_skeleton(plugin_dir, plugin_name: str) -> None:
        """为新 plugin 在 metrics.json 同目录生成 language/{en,zh-Hans}.yaml 空骨架。

        若文件已存在且非空,不覆盖。
        """
        from pathlib import Path

        import yaml

        lang_dir = Path(plugin_dir) / "language"
        lang_dir.mkdir(parents=True, exist_ok=True)
        skeleton = {plugin_name: {"name": "", "desc": ""}}
        for lang in ("en", "zh-Hans"):
            target = lang_dir / f"{lang}.yaml"
            if target.is_file() and target.stat().st_size > 0:
                continue
            with target.open("w", encoding="utf-8") as f:
                yaml.safe_dump(skeleton, f, allow_unicode=True, sort_keys=False, default_flow_style=False)

    @staticmethod
    def import_basic_monitor_object(data: dict):
        """导入基础监控对象"""
        metrics = data.pop("metrics", [])
        display_fields_block = data.pop("display_fields", None)
        instance_summary_columns = data.pop("instance_summary_columns", None)
        instance_fact_bindings = InstanceFactResolver.validate_bindings(data.pop("instance_fact_bindings", []))
        plugin = data.pop("plugin")
        desc = data.pop("plugin_desc", "")
        status_query = data.pop("status_query", "")
        collector = data.pop("collector", "")
        collect_type = data.pop("collect_type", "")
        support_collect_detect = bool(data.pop("support_collect_detect", False))
        node_selector = normalize_node_selector(data.pop("node_selector", {}))

        # 处理type字段：确保MonitorObjectType存在
        type_value = data.get("type")
        if type_value:
            # 如果提供了type，确保对应的MonitorObjectType存在
            obj_type, created = MonitorObjectType.objects.get_or_create(
                id=type_value,
                defaults={"order": 999},  # 新导入的分类默认排序为999
            )
            data["type"] = obj_type

        monitor_obj = MonitorObject.objects.filter(name=data["name"]).first()
        object_level = data.get("level", getattr(monitor_obj, "level", "base"))
        object_name = data.get("name", getattr(monitor_obj, "name", ""))
        object_instance_id_keys = resolve_monitor_object_instance_id_keys(
            data.get("instance_id_keys", getattr(monitor_obj, "instance_id_keys", [])),
            level=object_level,
            object_name=object_name,
        )
        data["instance_id_keys"] = object_instance_id_keys

        if monitor_obj:
            supplementary_indicators = monitor_obj.supplementary_indicators + data.get("supplementary_indicators", [])
            monitor_obj.icon = data.get("icon", monitor_obj.icon)
            monitor_obj.type = data.get("type", monitor_obj.type)
            monitor_obj.description = data.get("description", monitor_obj.description)
            monitor_obj.level = data.get("level", monitor_obj.level)
            monitor_obj.default_metric = data.get("default_metric", monitor_obj.default_metric)
            monitor_obj.instance_id_keys = data.get("instance_id_keys", monitor_obj.instance_id_keys)
            monitor_obj.supplementary_indicators = list(set(supplementary_indicators))
            if data.get("is_builtin"):
                monitor_obj.is_builtin = True
            monitor_obj.save()
        else:
            if data.get("cleanup_policy") == MonitorObject.CLEANUP_POLICY_TIMEOUT:
                data["cleanup_policy_effective_at"] = timezone.now()
            monitor_obj = MonitorObject.objects.create(**data)

        if instance_summary_columns is not None:
            if not isinstance(instance_summary_columns, list):
                raise BaseAppException("instance_summary_columns 必须是列表")
            available_facts = {binding["fact"] for binding in instance_fact_bindings}
            for index, column in enumerate(instance_summary_columns):
                if not isinstance(column, dict) or not str(column.get("fact") or "").strip():
                    raise BaseAppException(f"instance_summary_columns[{index}] 缺少 fact")
                if column["fact"] not in available_facts:
                    raise BaseAppException(f"实例摘要列引用了插件未绑定的事实: {column['fact']}")
            monitor_obj.instance_summary_columns = instance_summary_columns
            monitor_obj.save(update_fields=["instance_summary_columns"])

        # seed 展示列配置：仅当未被用户自定义
        if not monitor_obj.display_fields_customized:
            if display_fields_block:
                seeded = list(display_fields_block)
            else:
                # 从已合并保存的 supplementary_indicators 派生（含其它插件/历史导入贡献的指标）
                seeded = build_seed_display_fields(
                    plugin,
                    monitor_obj.supplementary_indicators,
                    metrics,
                )
            if seeded:
                if monitor_obj.display_fields:
                    seeded = merge_display_fields_bindings(monitor_obj.display_fields, seeded)
                monitor_obj.display_fields = seeded
                monitor_obj.save(update_fields=["display_fields"])

        with transaction.atomic():
            plugin_obj, _ = MonitorPlugin.objects.update_or_create(
                name=plugin,
                defaults=dict(
                    name=plugin,
                    description=desc,
                    status_query=status_query,
                    collector=collector,
                    collect_type=collect_type,
                    support_collect_detect=support_collect_detect,
                    node_selector=node_selector,
                    instance_fact_bindings=instance_fact_bindings,
                ),
            )
            plugin_obj.monitor_object.add(monitor_obj)

        old_groups = MetricGroup.objects.filter(monitor_object=monitor_obj, monitor_plugin=plugin_obj)
        old_groups_name = {i.name for i in old_groups}

        new_groups_name = {i["metric_group"] for i in metrics if i["metric_group"] not in old_groups_name}
        create_metric_group = [
            MetricGroup(
                monitor_object=monitor_obj,
                monitor_plugin=plugin_obj,
                name=name,
            )
            for name in new_groups_name
        ]
        MetricGroup.objects.bulk_create(create_metric_group, batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE)

        groups = MetricGroup.objects.filter(monitor_object=monitor_obj, monitor_plugin=plugin_obj)
        groups_map = {i.name: i.id for i in groups}

        metrics_to_update = []
        metrics_to_create = []
        existing_metrics = {metric.name: metric for metric in Metric.objects.filter(monitor_object=monitor_obj, monitor_plugin=plugin_obj)}

        # 删除is_pre=True但不在新指标列表中的旧指标（按插件删除）
        new_metric_names = {metric["name"] for metric in metrics}
        old_pre_metrics_to_delete = [
            metric_name for metric_name, metric in existing_metrics.items() if metric.is_pre and metric_name not in new_metric_names
        ]
        if old_pre_metrics_to_delete:
            Metric.objects.filter(monitor_object=monitor_obj, monitor_plugin=plugin_obj, name__in=old_pre_metrics_to_delete, is_pre=True).delete()
            # 从existing_metrics中移除已删除的指标
            for metric_name in old_pre_metrics_to_delete:
                existing_metrics.pop(metric_name)

        for metric in metrics:
            metric["dimensions"] = MonitorPluginService.normalize_metric_dimensions(metric.get("dimensions", []))
            metric_instance_id_keys = resolve_metric_instance_id_keys(
                metric.get("instance_id_keys", []),
                monitor_obj.instance_id_keys,
                strict=True,
            )
            if metric["name"] in existing_metrics:
                existing_metric = existing_metrics[metric["name"]]
                existing_metric.metric_group_id = groups_map[metric["metric_group"]]
                existing_metric.monitor_plugin_id = plugin_obj.id
                existing_metric.display_name = metric["display_name"]
                existing_metric.query = metric["query"]
                existing_metric.view_query = metric.get("view_query", "")
                existing_metric.view_config = metric.get("view_config", {})
                existing_metric.unit = metric["unit"]
                existing_metric.data_type = metric["data_type"]
                existing_metric.description = metric["description"]
                existing_metric.dimensions = metric["dimensions"]
                existing_metric.instance_id_keys = metric_instance_id_keys
                existing_metric.is_ifmib = bool(metric.get("is_ifmib", False))
                metrics_to_update.append(existing_metric)
            else:
                metrics_to_create.append(
                    Metric(
                        monitor_object_id=monitor_obj.id,
                        monitor_plugin_id=plugin_obj.id,
                        metric_group_id=groups_map[metric["metric_group"]],
                        name=metric["name"],
                        display_name=metric["display_name"],
                        query=metric["query"],
                        view_query=metric.get("view_query", ""),
                        view_config=metric.get("view_config", {}),
                        unit=metric["unit"],
                        data_type=metric["data_type"],
                        description=metric["description"],
                        dimensions=metric["dimensions"],
                        instance_id_keys=metric_instance_id_keys,
                        is_ifmib=bool(metric.get("is_ifmib", False)),
                    )
                )

        if metrics_to_update:
            Metric.objects.bulk_update(
                metrics_to_update,
                [
                    "metric_group_id",
                    "display_name",
                    "query",
                    "view_query",
                    "view_config",
                    "unit",
                    "data_type",
                    "description",
                    "dimensions",
                    "instance_id_keys",
                    "is_ifmib",
                ],
                batch_size=DatabaseConstants.BULK_UPDATE_BATCH_SIZE,
            )

        if metrics_to_create:
            Metric.objects.bulk_create(metrics_to_create, batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE)

        return monitor_obj

    @staticmethod
    def import_compound_monitor_object(data: dict):
        """导入复合监控对象"""
        base_object = {}
        derivative_objects = []
        collector = data.get("collector", "")
        collect_type = data.get("collect_type", "")
        support_collect_detect = bool(data.get("support_collect_detect", False))
        node_selector = data.get("node_selector", {})
        instance_fact_bindings = data.get("instance_fact_bindings", [])
        base_summary_columns = data.get("instance_summary_columns")

        for object_info in data.get("objects", []):
            if object_info.get("level") == "base" and "instance_summary_columns" not in object_info:
                object_info["instance_summary_columns"] = base_summary_columns
            object_info.update(
                plugin=data["plugin"],
                plugin_desc=data["plugin_desc"],
                status_query=data.get("status_query", ""),
                collector=collector,
                collect_type=collect_type,
                support_collect_detect=support_collect_detect,
                node_selector=node_selector,
                instance_fact_bindings=instance_fact_bindings,
            )
            if object_info.get("level") == "base":
                base_object = object_info
            else:
                derivative_objects.append(object_info)

        base_obj = MonitorPluginService.import_basic_monitor_object(base_object)
        for derivative_object in derivative_objects:
            derivative_object["parent_id"] = base_obj.id
            MonitorPluginService.import_basic_monitor_object(derivative_object)

    @staticmethod
    def export_monitor_plugin(id: int):
        """导出监控对象"""
        plugin_obj = MonitorPlugin.objects.prefetch_related("monitor_object", "metric_set").get(id=id)
        monitor_objs = plugin_obj.monitor_object.all()
        metric_map = {}
        for metric in plugin_obj.metric_set.all():
            if metric.monitor_object_id not in metric_map:
                metric_map[metric.monitor_object_id] = []
            metric_map[metric.monitor_object_id].append(metric)

        if monitor_objs.count() > 1:
            return MonitorPluginService.export_compound_monitor_object(plugin_obj, monitor_objs, metric_map)
        else:
            return MonitorPluginService.export_basic_monitor_object(plugin_obj, monitor_objs[0], metric_map[monitor_objs[0].id])

    @staticmethod
    def export_basic_monitor_object(plugin_obj, monitor_obj, metrics):
        """导出基础监控对象"""
        data = {
            "plugin": plugin_obj.name,
            "plugin_desc": plugin_obj.description,
            "status_query": plugin_obj.status_query or "",
            "collector": plugin_obj.collector,
            "collect_type": plugin_obj.collect_type,
            "support_collect_detect": plugin_obj.support_collect_detect,
            "node_selector": plugin_obj.node_selector or {},
            "instance_fact_bindings": plugin_obj.instance_fact_bindings or [],
            "instance_summary_columns": monitor_obj.instance_summary_columns or [],
            "name": monitor_obj.name,
            "type": monitor_obj.type_id if monitor_obj.type else None,  # 导出type的id值
            "level": monitor_obj.level,
            "description": monitor_obj.description,
            "metrics": [
                {
                    "metric_group": i.metric_group.name,
                    "name": i.name,
                    "display_name": i.display_name,
                    "query": i.query,
                    "unit": i.unit,
                    "data_type": i.data_type,
                    "description": i.description,
                    "dimensions": i.dimensions,
                    "instance_id_keys": resolve_metric_instance_id_keys(i.instance_id_keys, monitor_obj.instance_id_keys),
                }
                for i in metrics
            ],
        }
        return data

    @staticmethod
    def export_compound_monitor_object(plugin_obj, monitor_objs, metrics_map):
        """导出复合监控对象"""
        data = {
            "plugin": plugin_obj.name,
            "plugin_desc": plugin_obj.description,
            "status_query": plugin_obj.status_query or "",
            "collector": plugin_obj.collector,
            "collect_type": plugin_obj.collect_type,
            "support_collect_detect": plugin_obj.support_collect_detect,
            "node_selector": plugin_obj.node_selector or {},
            "instance_fact_bindings": plugin_obj.instance_fact_bindings or [],
            "is_compound_object": True,
            "objects": [],
        }
        for monitor_obj in monitor_objs:
            object_data = MonitorPluginService.export_basic_monitor_object(plugin_obj, monitor_obj, metrics_map[monitor_obj.id])
            object_data.pop("plugin")
            object_data.pop("plugin_desc")
            object_data.pop("collector")
            object_data.pop("collect_type")
            object_data.pop("status_query", None)
            data["objects"].append(object_data)
        return data
