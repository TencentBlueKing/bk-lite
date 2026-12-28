from apps.cmdb.collection.collect_plugin.protocol import ProtocolCollectMetrics
from apps.cmdb.collection.plugins.base import direct_fields
from apps.cmdb.collection.plugins.community.protocol.base import BaseProtocolCollectionPlugin


class MysqlCollectionPlugin(BaseProtocolCollectionPlugin):
    supported_model_id = "mysql"
    metric_names = ("mysql_info_gauge",)
    field_mapping = {
        **direct_fields(
            "ip_addr", "port", "version", "enable_binlog", "sync_binlog", "max_conn", "max_mem", "basedir", "datadir", "socket",
            "bind_address", "slow_query_log", "slow_query_log_file", "log_error", "wait_timeout",
        ),
        "inst_name": ProtocolCollectMetrics.get_inst_name,
    }
