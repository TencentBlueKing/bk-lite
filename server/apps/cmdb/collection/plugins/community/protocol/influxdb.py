from apps.cmdb.collection.collect_plugin.protocol import ProtocolCollectMetrics
from apps.cmdb.collection.plugins.base import direct_fields
from apps.cmdb.collection.plugins.community.protocol.base import BaseProtocolCollectionPlugin


class InfluxdbCollectionPlugin(BaseProtocolCollectionPlugin):
    """InfluxDB 采集（协议采集，对齐 MySQL）。兼容 1.x/2.x，优先 2.x。"""

    supported_model_id = "influxdb"
    metric_names = ("influxdb_info_gauge",)
    field_mapping = {
        "inst_name": ProtocolCollectMetrics.get_inst_name,
        **direct_fields(
            "ip_addr", "port", "version", "data_dir", "wal_dir", "meta_dir", "engine", "http_bind_address", "auth_enabled",
            "https_enabled", "max_concurrent_queries",
        ),
    }
