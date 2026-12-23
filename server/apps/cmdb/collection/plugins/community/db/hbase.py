from apps.cmdb.collection.plugins.base import direct_fields
from apps.cmdb.collection.plugins.community.db.base import BaseDBCollectionPlugin


class HBaseCollectionPlugin(BaseDBCollectionPlugin):
    supported_model_id = "hbase"
    metric_names = ("hbase_info_gauge",)

    field_mapping = {
        "inst_name": BaseDBCollectionPlugin.get_inst_name,
        **direct_fields(
            "ip_addr", "port", "version", "install_path", "log_path", "config_file", "tmp_dir", "cluster_distributed", "java_path",
            "java_version",
        ),
    }
