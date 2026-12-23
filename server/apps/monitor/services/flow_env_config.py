import json

from apps.core.logger import monitor_logger as logger
from apps.monitor.models import MonitorInstance
from apps.monitor.utils.dimension import parse_instance_id


class FlowEnvConfigService:
    ENV_KEY = "FLOW_ASSET_MAP_JSON"
    SUPPORTED_MONITOR_OBJECT_NAMES = ("Switch", "Router", "Firewall", "Loadbalance")

    @classmethod
    def build_asset_map(cls, *, cloud_region_id):
        queryset = (
            MonitorInstance.objects.filter(
                cloud_region_id=cloud_region_id,
                is_deleted=False,
                monitor_object__name__in=cls.SUPPORTED_MONITOR_OBJECT_NAMES,
            )
            .select_related("monitor_object")
            .order_by("created_at", "id")
        )
        payload = {}
        for item in queryset:
            if not item.ip or not item.enabled_protocols:
                continue
            payload[f"{item.cloud_region_id}:{item.ip}"] = {
                "instance_id": parse_instance_id(item.id)[0],
                "instance_type": item.monitor_object.name.lower(),
                "fallback_sampling_rate": item.fallback_sampling_rate,
                "protocols": item.enabled_protocols,
            }
        return payload

    @classmethod
    def refresh_collect_configs(cls, *, cloud_region_id):
        from apps.node_mgmt.services.collector_configuration import CollectorConfigurationService

        asset_map = cls.build_asset_map(cloud_region_id=cloud_region_id)
        env_patch = {cls.ENV_KEY: json.dumps(asset_map, sort_keys=True)}
        configs = CollectorConfigurationService.container_telegraf_configs(cloud_region_id)
        if not configs:
            logger.info("未找到可刷新的 Flow Telegraf 基础配置: cloud_region_id=%s", cloud_region_id)
            return 0

        for config in configs:
            try:
                CollectorConfigurationService.apply_flow_env(config, env_patch, cloud_region_id=cloud_region_id)
            except Exception:  # noqa: BLE001 - 单个配置失败不阻断区域内其余配置
                logger.exception("刷新 Flow Telegraf 基础配置 env_config 失败: config_id=%s", config.id)

        return len(configs)
