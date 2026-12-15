from collections import defaultdict

import toml
import yaml
from django.db import transaction

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.logger import log_logger as logger
from apps.log.constants.database import DatabaseConstants
from apps.log.models import CollectConfig, CollectInstance, CollectInstanceOrganization, CollectType
from apps.log.utils.plugin_controller import Controller
from apps.rpc.node_mgmt import NodeMgmt


class CollectTypeService:
    @staticmethod
    def _extract_update_payload(payload: dict, config_type: str):
        content = payload.get("content")

        if content is None:
            raise BaseAppException(f"{config_type}.content is required")
        return content

    @staticmethod
    def get_collect_type(collect_type: str) -> str:
        """
        Get the collect type based on the provided string.

        Args:
            collect_type (str): The type of collection.

        Returns:
            str: The corresponding collect type.
        """
        return collect_type.lower() if collect_type else "unknown"

    @staticmethod
    def batch_create_collect_configs(data: dict):
        """
        批量创建采集配置（包括实例和配置）

        优化点：
        1. 使用单一外层事务保证原子性
        2. 使用 savepoint 隔离 RPC 调用失败的影响
        3. 由事务自动回滚，无需手动删除
        4. 优化错误处理和日志记录

        Args:
            data (dict): 包含 collector, collect_type, configs, instances 的数据
        """
        # 提前校验：过滤已存在的实例
        instance_ids = [instance["instance_id"] for instance in data["instances"]]
        existing_instances = CollectInstance.objects.filter(id__in=instance_ids)
        existing_set = {obj.id for obj in existing_instances}

        for instance in data["instances"]:
            if len(instance.get("node_ids", [])) != 1:
                raise BaseAppException(f"实例 {instance.get('instance_name', '')} 必须关联且仅关联一个节点")

        # 分离新旧实例
        new_instances, old_instances = [], []
        for instance in data["instances"]:
            if instance["instance_id"] in existing_set:
                old_instances.append(instance)
            else:
                new_instances.append(instance)

        # 如果有实例已存在，直接返回错误
        if old_instances:
            old_names = "、".join([inst["instance_name"] for inst in old_instances])
            raise BaseAppException(f"以下实例已存在：{old_names}")

        if not new_instances:
            logger.warning("没有新实例需要创建")
            return

        # 构建实例数据
        instance_map = {
            instance["instance_id"]: {
                "id": instance["instance_id"],
                "name": instance["instance_name"],
                "collect_type_id": data["collect_type_id"],
                "node_id": instance["node_ids"][0],
                "group_ids": instance["group_ids"],
            }
            for instance in new_instances
        }

        creates, assos = [], []
        for instance_id, instance_info in instance_map.items():
            group_ids = instance_info.pop("group_ids")
            for group_id in group_ids:
                assos.append((instance_id, group_id))
            creates.append(CollectInstance(**instance_info))

        # 使用单一外层事务包裹所有操作
        try:
            with transaction.atomic():
                # 步骤1：批量创建实例
                CollectInstance.objects.bulk_create(creates, batch_size=DatabaseConstants.DEFAULT_BATCH_SIZE)
                logger.info(f"创建 CollectInstance 成功，数量={len(creates)}")

                # 步骤2：批量创建组织关联
                if assos:
                    CollectInstanceOrganization.objects.bulk_create(
                        [CollectInstanceOrganization(collect_instance_id=asso[0], organization=asso[1]) for asso in assos],
                        batch_size=DatabaseConstants.DEFAULT_BATCH_SIZE,
                    )
                    logger.info(f"创建 CollectInstanceOrganization 成功，数量={len(assos)}")

                # 步骤3：创建配置（Controller 的 RPC 调用）
                # 注意：Controller.controller() 内部已有完整的事务保护和回滚机制
                # 如果这里失败，外层事务会自动回滚步骤1和步骤2
                data["instances"] = new_instances
                Controller(data).controller()

                logger.info(f"批量创建采集配置完成，共创建 {len(creates)} 个实例")

        except BaseAppException as e:
            # 业务异常直接抛出（事务已自动回滚）
            logger.error(f"创建采集配置失败: {e}")
            raise
        except Exception as e:
            # 其他异常包装后抛出（事务已自动回滚）
            logger.error(f"创建采集配置失败: {e}", exc_info=True)
            raise BaseAppException(f"创建采集配置失败: {e}")

    @staticmethod
    def set_instances_organizations(instance_ids, organizations):
        """设置监控对象实例组织"""
        if not instance_ids or not organizations:
            return

        with transaction.atomic():
            # 删除旧的组织关联
            CollectInstanceOrganization.objects.filter(collect_instance_id__in=instance_ids).delete()

            # 添加新的组织关联
            creates = []
            for instance_id in instance_ids:
                for org in organizations:
                    creates.append(CollectInstanceOrganization(collect_instance_id=instance_id, organization=org))
            CollectInstanceOrganization.objects.bulk_create(creates, ignore_conflicts=True)

    @staticmethod
    def update_instance_config(child_info, base_info):
        child_env = None

        if base_info:
            config_obj = CollectConfig.objects.filter(id=base_info["id"]).first()
            if config_obj:
                content = yaml.dump(base_info["content"], default_flow_style=False)
                env_config = base_info.get("env_config")
                if env_config:
                    child_env = {k: v for k, v in env_config.items()}
                NodeMgmt().update_config_content(base_info["id"], content, env_config)

        if child_info or child_env:
            config_obj = CollectConfig.objects.filter(id=child_info["id"]).first()
            if not config_obj:
                return
            content = toml.dumps(child_info["content"]) if child_info else None
            NodeMgmt().update_child_config_content(child_info["id"], content, child_env)

    @staticmethod
    def update_instance_config_v2(child_info, base_info, instance_id, collect_type_id):
        """更新对象实例配置"""
        child_env = None
        collect_type_obj = CollectType.objects.filter(id=collect_type_id).first()
        if not collect_type_obj:
            raise BaseAppException("collect_type does not exist")

        col_obj = Controller(
            {
                "collector": collect_type_obj.collector,
                "collect_type": collect_type_obj.name,
                "collect_type_id": collect_type_id,
                "instances": [{"instance_id": instance_id}],
            }
        )

        instance_obj = CollectInstance.objects.filter(id=instance_id).first()
        node_id = instance_obj.node_id if instance_obj else None

        def build_content(config_obj, config_type, raw_content):
            """构造最终配置内容，兼容模板变量(dict)与最终内容(list/dict)。"""
            has_template = col_obj.has_template_for_config_type(config_type)

            if has_template:
                if not isinstance(raw_content, dict):
                    raise BaseAppException(f"{config_type} content must be mapping when template rendering is enabled")
                return col_obj.render_config_template_content(config_type, raw_content, instance_id, node_id=node_id)

            if config_obj.file_type == "yaml":
                return yaml.safe_dump(
                    raw_content,
                    default_flow_style=False,
                    sort_keys=False,
                    allow_unicode=True,
                )

            if config_obj.file_type == "toml":
                if not isinstance(raw_content, dict):
                    raise BaseAppException("toml content must be a mapping")
                return toml.dumps(raw_content)

            raise BaseAppException(f"unsupported config file type: {config_obj.file_type}")

        if base_info:
            config_obj = CollectConfig.objects.filter(id=base_info["id"]).first()
            if config_obj:
                base_content = CollectTypeService._extract_update_payload(base_info, "base")
                content = build_content(config_obj, "base", base_content)
                env_config = base_info.get("env_config")
                if env_config:
                    child_env = {k: v for k, v in env_config.items()}
                NodeMgmt().update_config_content(base_info["id"], content, env_config)

        if child_info or child_env:
            config_obj = CollectConfig.objects.filter(id=child_info["id"]).first()
            if not config_obj:
                return
            child_content = CollectTypeService._extract_update_payload(child_info, "child")
            content = build_content(config_obj, "child", child_content)
            child_config_env = child_info.get("env_config") if child_info else None
            if child_config_env:
                child_env = {**(child_env or {}), **child_config_env}
            if collect_type_obj.collector == "Packetbeat" and collect_type_obj.name == "flows" and isinstance(child_content, dict):
                operating_system = "linux"
                if node_id:
                    nodes_info = NodeMgmt().get_nodes_by_ids([node_id])
                    if nodes_info:
                        operating_system = nodes_info[0].get("operating_system", "linux")
                raw_device = child_content.get("device")
                if raw_device is None:
                    raw_device = (child_env or {}).get("PACKETBEAT_DEVICE_INPUT")
                if raw_device is None:
                    raw_device = (child_env or {}).get("PACKETBEAT_DEVICE")
                # 留空表示按节点系统取默认值；不能兜成 any，Windows 没有这个伪设备。
                raw_device = str(raw_device or "").strip()
                Controller.validate_packetbeat_device(
                    {
                        "collector": collect_type_obj.collector,
                        "collect_type": collect_type_obj.name,
                        "device": raw_device,
                        "operating_system": operating_system,
                    }
                )
                child_env = {
                    **(child_env or {}),
                    "PACKETBEAT_DEVICE_INPUT": raw_device,
                    "PACKETBEAT_DEVICE": Controller.normalize_packetbeat_device(raw_device, operating_system),
                }
            NodeMgmt().update_child_config_content(child_info["id"], content, child_env)

    @staticmethod
    def update_instance(instance_id, name, organizations):
        """更新监控对象实例"""
        instance = CollectInstance.objects.filter(id=instance_id).first()
        if not instance:
            raise BaseAppException("collect instance does not exist")

        with transaction.atomic():
            if name:
                instance.name = name
                instance.save()
            if organizations is not None:
                if not organizations:
                    raise BaseAppException("至少保留一个组织")
                instance.collectinstanceorganization_set.all().delete()
                creates = [CollectInstanceOrganization(collect_instance_id=instance_id, organization=org) for org in organizations]
                CollectInstanceOrganization.objects.bulk_create(creates, batch_size=DatabaseConstants.DEFAULT_BATCH_SIZE)

    @staticmethod
    def search_instance_with_permission(
        collect_type_id,
        name,
        page,
        page_size,
        queryset,
        visible_organization_ids,
    ):
        """
        使用权限过滤后的查询集查询采集实例列表（参考监控模块实现）
        支持单采集类型查询和全部采集类型查询

        Args:
            collect_type_id: 采集类型ID，可选。如果不传则查询所有类型
            name: 实例名称，可选，支持模糊查询
            page: 页码
            page_size: 每页数量
            queryset: 已经权限过滤的查询集（已包含组织过滤）
        """
        # 应用业务过滤条件
        if collect_type_id:
            # 单采集类型查询
            queryset = queryset.filter(collect_type_id=collect_type_id)

        if name:
            queryset = queryset.filter(name__icontains=name)

        # 去重并按创建时间倒序，避免无 ORDER BY 时分页顺序漂移。
        queryset = queryset.distinct().select_related("collect_type").order_by("-created_at", "id")

        # 计算总数
        total_count = queryset.count()

        # page_size=-1 means return the full result set for option-loading scenes.
        if page_size == -1:
            page_data = queryset
        else:
            start = (page - 1) * page_size
            end = start + page_size
            page_data = queryset[start:end]

        # 获取实例ID列表用于补充额外信息
        instance_ids = [instance.id for instance in page_data]

        # 补充组织与配置信息
        org_map = defaultdict(list)
        org_objs = CollectInstanceOrganization.objects.filter(
            collect_instance_id__in=instance_ids,
            organization__in=list(visible_organization_ids),
        ).values_list("collect_instance_id", "organization")
        for instance_id, organization in org_objs:
            org_map[instance_id].append(organization)

        conf_map = defaultdict(list)
        conf_objs = CollectConfig.objects.filter(collect_instance_id__in=instance_ids).values_list("collect_instance", "id")
        for instance_id, config_id in conf_objs:
            conf_map[instance_id].append(config_id)

        # 只补充当前页实例关联的节点名称，避免每次实例列表查询都拉取全量节点。
        page_node_ids = [instance.node_id for instance in page_data if instance.node_id]
        nodes = NodeMgmt().get_node_names_by_ids(page_node_ids) if page_node_ids else []
        node_map = {node["id"]: node["name"] for node in nodes}

        # 构建结果（与监控模块格式保持一致，使用 results 字段）
        items = []
        for instance in page_data:
            item = {
                "id": instance.id,
                "instance_id": instance.id,  # 添加 instance_id 字段以兼容权限映射
                "name": instance.name,
                "node_id": instance.node_id,
                "collect_type_id": instance.collect_type_id,
                "collect_type__name": instance.collect_type.name,
                "collect_type__collector": instance.collect_type.collector,
                "organization": org_map.get(instance.id, []),
                "config_id": conf_map.get(instance.id, []),
                "collector_node_removed": bool(instance.collector_node_removed),
                "removed_collector_node_id": instance.removed_collector_node_id,
                "removed_collector_node_name": instance.removed_collector_node_name,
                "node_name": (
                    instance.removed_collector_node_name or instance.removed_collector_node_id
                    if instance.collector_node_removed
                    else node_map.get(instance.node_id, "")
                ),
            }
            items.append(item)

        return {"count": total_count, "items": items}
