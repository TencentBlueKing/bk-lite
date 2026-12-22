from apps.cmdb.collection.collect_plugin.aliyun import AliyunCollectMetrics
from apps.cmdb.collection.plugins.base import AutoRegisterCollectionPluginMixin, bind_collection_mapping
from apps.cmdb.constants.constants import CollectPluginTypes


def _resource_fields(*fields):
    return {
        "inst_name": AliyunCollectMetrics.set_instance_inst_name,
        "resource_name": "resource_name",
        "resource_id": "resource_id",
        **{field: field for field in fields},
    }


_TAG_AND_ASSOCIATIONS = {"tag": "tag", "assos": AliyunCollectMetrics.set_asso_instances}
_RDS_FIELDS = {
    **_resource_fields(
        "region",
        "zone",
        "zone_slave",
        "engine",
        "version",
        "type",
        "status",
        "class",
        "storage_type",
        "network_type",
        "net_type",
        "connection_mode",
        "lock_mode",
    ),
    "cpu": (int, "cpu"),
    "memory_mb": (int, "memory_mb"),
    "charge_type": "charge_type",
    "expire_time": (AliyunCollectMetrics.convert_datetime_format, "expire_time"),
    **_TAG_AND_ASSOCIATIONS,
}


class AliyunAccountCollectionPlugin(AutoRegisterCollectionPluginMixin, AliyunCollectMetrics):
    supported_task_type = CollectPluginTypes.CLOUD
    supported_model_id = "aliyun_account"
    plugin_source = "community"
    priority = 10

    metric_names = [
        "aliyun_bucket_info_gauge",
        "aliyun_clb_info_gauge",
        "aliyun_ecs_info_gauge",
        "aliyun_kafka_inst_info_gauge",
        "aliyun_mongodb_info_gauge",
        "aliyun_mysql_info_gauge",
        "aliyun_pgsql_info_gauge",
        "aliyun_polardb_info_gauge",
        "aliyun_redis_info_gauge",
    ]

    field_mappings = {
        "aliyun_bucket": {
            **_resource_fields(
                "location", "extranet_endpoint", "intranet_endpoint", "storage_class", "cross_region_replication", "block_public_access"
            ),
            "creation_date": (AliyunCollectMetrics.convert_datetime_format, "creation_date"),
            **_TAG_AND_ASSOCIATIONS,
        },
        "aliyun_clb": {
            **_resource_fields("region", "zone", "zone_slave", "vpc", "ip_addr", "status", "class", "charge_type"),
            "create_time": (AliyunCollectMetrics.convert_datetime_format, "create_time"),
            **_TAG_AND_ASSOCIATIONS,
        },
        "aliyun_ecs": {
            **_resource_fields("ip_addr", "public_ip", "region", "zone", "vpc", "status", "instance_type", "os_name"),
            "vcpus": (int, "vcpus"),
            "memory_mb": (int, "memory"),
            "charge_type": "charge_type",
            "create_time": (AliyunCollectMetrics.convert_datetime_format, "create_time"),
            "expired_time": (AliyunCollectMetrics.convert_datetime_format, "expired_time"),
            **_TAG_AND_ASSOCIATIONS,
        },
        "aliyun_kafka_inst": {
            **_resource_fields("region", "zone", "vpc", "status", "class"),
            "storage_gb": (AliyunCollectMetrics.optional_int, "storage_gb"),
            "storage_type": "storage_type",
            "msg_retain": (AliyunCollectMetrics.optional_int, "msg_retain"),
            "topoc_num": (AliyunCollectMetrics.optional_int, "topoc_num"),
            "io_max_read": (AliyunCollectMetrics.optional_int, "io_max_read"),
            "io_max_write": (AliyunCollectMetrics.optional_int, "io_max_write"),
            "charge_type": "charge_type",
            "create_time": (AliyunCollectMetrics.convert_datetime_format, "create_time"),
            **_TAG_AND_ASSOCIATIONS,
        },
        "aliyun_mongodb": {
            **_resource_fields("region", "zone", "zone_slave", "engine", "version", "type", "status", "class", "storage_type"),
            "storage_gb": (int, "storage_gb"),
            "lock_mode": "lock_mode",
            "charge_type": "charge_type",
            "expire_time": (AliyunCollectMetrics.convert_datetime_format, "expire_time"),
            **_TAG_AND_ASSOCIATIONS,
        },
        "aliyun_mysql": _RDS_FIELDS.copy(),
        "aliyun_pgsql": _RDS_FIELDS.copy(),
        "aliyun_polardb": {
            **_resource_fields("region", "zone", "vpc", "engine", "version", "status", "class"),
            "node_count": (AliyunCollectMetrics.optional_int, "node_count"),
            "cpu": (AliyunCollectMetrics.optional_int, "cpu"),
            "memory_mb": (AliyunCollectMetrics.optional_int, "memory_mb"),
            "storage_type": "storage_type",
            "storage_gb": (AliyunCollectMetrics.optional_int, "storage_gb"),
            "network_type": "network_type",
            "lock_mode": "lock_mode",
            "charge_type": "charge_type",
            "serverless_type": "serverless_type",
            "create_time": (AliyunCollectMetrics.convert_datetime_format, "create_time"),
            "expire_time": (AliyunCollectMetrics.convert_datetime_format, "expire_time"),
            **_TAG_AND_ASSOCIATIONS,
        },
        "aliyun_redis": {
            **_resource_fields("region", "zone", "engine_version", "architecture_type", "capacity", "network_type", "connection_domain"),
            "port": (int, "port"),
            "bandwidth": (int, "bandwidth"),
            "qps": (int, "qps"),
            "shard_count": "shard_count",
            "instance_class": "instance_class",
            "package_type": "package_type",
            "charge_type": "charge_type",
            "end_time": (AliyunCollectMetrics.convert_datetime_format, "end_time"),
            "create_time": (AliyunCollectMetrics.convert_datetime_format, "create_time"),
            **_TAG_AND_ASSOCIATIONS,
        },
    }

    @property
    def _metrics(self):
        return list(self.metric_names)

    @property
    def model_field_mapping(self):
        return {model_id: bind_collection_mapping(self, mapping) for model_id, mapping in self.field_mappings.items()}
