from apps.core.constants import CONTAINER_NODE_TYPE
from apps.node_mgmt.models.sidecar import CollectorConfiguration, Node


class CollectorConfigurationService:
    @staticmethod
    def container_telegraf_configs(cloud_region_id):
        return list(
            CollectorConfiguration.objects.filter(
                cloud_region_id=cloud_region_id,
                collector__name="Telegraf",
                is_pre=True,
                nodes__cloud_region_id=cloud_region_id,
                nodes__node_type=CONTAINER_NODE_TYPE,
            )
            .distinct()
            .order_by("id")
        )

    @staticmethod
    def apply_flow_env(config, env_patch, *, cloud_region_id):
        config.env_config = {**(config.env_config or {}), **env_patch}
        config.save(update_fields=["env_config"])

        from apps.core.logger import monitor_logger as logger
        from apps.node_mgmt.services.sidecar import Sidecar
        from apps.node_mgmt.tasks.action_task import converge_collector_action_task_for_node

        nodes = config.nodes.filter(
            cloud_region_id=cloud_region_id,
            node_type=CONTAINER_NODE_TYPE,
        ).order_by("id")
        for node in nodes:
            try:
                Sidecar.create_default_config(node, [CONTAINER_NODE_TYPE])
            except Exception:  # noqa: BLE001 - 重建失败仍需下发收敛任务
                logger.exception("刷新 Flow Telegraf 基础配置后重建预置配置失败: node_id=%s", node.id)
            try:
                converge_collector_action_task_for_node.delay(node.id)
            except Exception:  # noqa: BLE001 - 单节点下发失败不阻断其余节点
                logger.exception("刷新 Flow Telegraf 基础配置后下发收敛任务失败: node_id=%s", node.id)

    @staticmethod
    def apply_to_node(node_id, collector_configuration_id):
        """将采集器配置应用到指定节点"""
        try:
            node = Node.objects.get(id=node_id)
            collector_configuration = CollectorConfiguration.objects.get(id=collector_configuration_id)
            collector = collector_configuration.collector
            if collector is None:
                return False, f"采集器配置{collector_configuration_id}未绑定采集器"

            # 检查节点是否已经有该配置文件对应的采集器关联的配置文件
            existing_configurations = node.collectorconfiguration_set.filter(collector=collector)
            if existing_configurations.exists():
                # 覆盖现有配置文件
                for config in existing_configurations:
                    config.nodes.remove(node)

            # 添加新的配置文件
            collector_configuration.nodes.add(node)
            collector_configuration.save()
        except Node.DoesNotExist:
            return False, f"节点{node_id}不存在"
        except CollectorConfiguration.DoesNotExist:
            return False, f"采集器配置{collector_configuration_id}不存在"
        return True, ""

    @staticmethod
    def calculate_node_count(configurations):
        """补充字段：已经应用了该配置文件的节点数量"""
        node_ids = {node_id for config in configurations for node_id in config['nodes']}
        nodes = Node.objects.filter(id__in=node_ids).values('id', 'status')

        node_status_map = {node['id']: node['status'] for node in nodes}

        for config in configurations:
            apply_node_count = 0
            applied_nodes = []
            for node_id in config['nodes']:
                node_status = node_status_map.get(node_id, {})
                if 'collectors' in node_status:
                    for collector in node_status['collectors']:
                        if config['id'] in collector.get('configuration_id', []):
                            apply_node_count += 1
                            applied_nodes.append(node_id)
            config['node_count'] = apply_node_count
            # 计算未应用的节点
            config['not_applied_nodes'] = list(set(config['nodes']) - set(applied_nodes))
            # 仅保留已经应用的节点
            config['nodes'] = applied_nodes
        return configurations
