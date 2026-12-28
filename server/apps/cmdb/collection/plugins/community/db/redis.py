from apps.cmdb.collection.plugins.base import direct_fields
from apps.cmdb.collection.plugins.community.db.base import BaseDBCollectionPlugin


class RedisCollectionPlugin(BaseDBCollectionPlugin):
    supported_model_id = "redis"
    metric_names = ("redis_info_gauge",)
    field_mapping = {
        "inst_name": BaseDBCollectionPlugin.get_inst_name,
        **direct_fields(
            "ip_addr", "port", "version", "install_path", "max_conn", "max_mem", "database_role", "topo_mode", "cluster_uuid",
            "slaves", "master",
        ),
    }
