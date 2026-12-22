from apps.cmdb.collection.collect_plugin.hwcloud import HwCloudCollectMetrics
from apps.cmdb.collection.plugins.base import AutoRegisterCollectionPluginMixin, bind_collection_mapping
from apps.cmdb.constants.constants import CollectPluginTypes


def _resource_fields(*fields, associations=HwCloudCollectMetrics.set_asso_instances):
    return {
        "inst_name": HwCloudCollectMetrics.set_instance_inst_name,
        "assos": associations,
        "resource_name": "resource_name",
        "resource_id": "resource_id",
        **{field: field for field in fields},
    }


class HwCloudCollectionPlugin(AutoRegisterCollectionPluginMixin, HwCloudCollectMetrics):
    supported_task_type = CollectPluginTypes.CLOUD
    supported_model_id = "hwcloud"
    plugin_source = "community"
    priority = 10

    metric_names = [
        "hwcloud_info_gauge",
        "hwcloud_ecs_info_gauge",
        "hwcloud_evs_info_gauge",
        "hwcloud_obs_info_gauge",
        "hwcloud_vpc_info_gauge",
        "hwcloud_subnet_info_gauge",
        "hwcloud_eip_info_gauge",
        "hwcloud_sg_info_gauge",
        "hwcloud_elb_info_gauge",
        "hwcloud_rds_info_gauge",
        "hwcloud_dcs_info_gauge",
    ]

    field_mappings = {
        "hwcloud": {"endpoint": "endpoint"},
        "hwcloud_ecs": {
            **_resource_fields("ip_addr", "public_ip", "region", "zone", "vpc", "status", "instance_type", "os_name"),
            "vcpus": (int, "vcpus"),
            "memory_mb": (int, "memory_mb"),
            "charge_type": "charge_type",
            "create_time": "create_time",
            "expired_time": "expired_time",
        },
        "hwcloud_evs": {
            **_resource_fields(associations=HwCloudCollectMetrics.asso_evs),
            "disk_size": (int, "disk_size"),
            "disk_type": "disk_type",
            "category": "category",
            "status": "status",
            "charge_type": "charge_type",
            "zone": "zone",
            "region": "region",
            "create_time": "create_time",
        },
        "hwcloud_obs": _resource_fields("bucket_type", "region", "create_time"),
        "hwcloud_vpc": _resource_fields("status", "cidr", "is_default", "region"),
        "hwcloud_subnet": _resource_fields("status", "cidr", "gateway", "zone", "region", associations=HwCloudCollectMetrics.asso_subnet),
        "hwcloud_eip": {
            **_resource_fields("ip_addr", "status"),
            "bandwidth": (int, "bandwidth"),
            "charge_type": "charge_type",
            "region": "region",
            "create_time": "create_time",
        },
        "hwcloud_sg": _resource_fields("is_default", "region"),
        "hwcloud_elb": _resource_fields("status", "ip_version", "ipv6_addr", "charge_type", "region", "create_time"),
        "hwcloud_rds": {
            **_resource_fields("ip_addr", "public_ip", "status", "db_type", "engine", "engine_version", "volume_type"),
            "volume_size": (int, "volume_size"),
            "vcpus": (int, "vcpus"),
            "memory_gb": (int, "memory_gb"),
            "port": (int, "port"),
            "region": "region",
            "charge_type": "charge_type",
            "create_time": "create_time",
        },
        "hwcloud_dcs": {
            **_resource_fields("ip_addr"),
            "port": (int, "port"),
            "status": "status",
            "engine": "engine",
            "engine_version": "engine_version",
            "capacity_gb": (int, "capacity_gb"),
            "cache_mode": "cache_mode",
            "charge_type": "charge_type",
            "region": "region",
            "create_time": "create_time",
        },
    }

    @property
    def _metrics(self):
        return list(self.metric_names)

    @property
    def model_field_mapping(self):
        return {model_id: bind_collection_mapping(self, mapping) for model_id, mapping in self.field_mappings.items()}
