from apps.cmdb.collection.plugins.base import direct_fields
from apps.cmdb.collection.plugins.community.db.base import BaseDBCollectionPlugin


class ESCollectionPlugin(BaseDBCollectionPlugin):
    supported_model_id = "es"
    metric_names = ("es_info_gauge",)

    field_mapping = {
        "inst_name": BaseDBCollectionPlugin.get_inst_name,
        **direct_fields(
            "ip_addr", "port", "version", "log_path", "data_path", "is_master", "node_name", "cluster_name", "java_version",
            "java_path", "conf_path", "install_path",
        ),
    }
