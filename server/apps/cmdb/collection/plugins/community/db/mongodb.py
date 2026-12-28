from apps.cmdb.collection.plugins.base import direct_fields
from apps.cmdb.collection.plugins.community.db.base import BaseDBCollectionPlugin


class MongoDBCollectionPlugin(BaseDBCollectionPlugin):
    supported_model_id = "mongodb"
    metric_names = ("mongodb_info_gauge",)
    field_mapping = {
        "inst_name": BaseDBCollectionPlugin.get_inst_name,
        **direct_fields(
            "ip_addr", "port", "version", "mongo_path", "bin_path", "config", "fork", "system_log", "db_path", "max_incoming_conn",
            "database_role",
        ),
    }
