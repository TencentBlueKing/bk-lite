from apps.cmdb.collection.collect_plugin.protocol import ProtocolCollectMetrics
from apps.cmdb.collection.plugins.base import direct_fields
from apps.cmdb.collection.plugins.community.protocol.base import BaseProtocolCollectionPlugin


class MssqlCollectionPlugin(BaseProtocolCollectionPlugin):
    supported_model_id = "mssql"
    metric_names = ("mssql_info_gauge",)
    field_mapping = {
        "inst_name": ProtocolCollectMetrics.get_inst_name,
        **direct_fields("ip_addr", "port", "version", "db_name", "max_conn", "max_mem", "order_rule", "fill_factor", "boot_account"),
    }
