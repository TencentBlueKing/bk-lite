from apps.cmdb.collection.collect_plugin.middleware import MiddlewareCollectMetrics
from apps.cmdb.collection.plugins.base import direct_fields
from apps.cmdb.collection.plugins.community.middleware.base import BaseMiddlewareCollectionPlugin


class ZookeeperCollectionPlugin(BaseMiddlewareCollectionPlugin):
    supported_model_id = "zookeeper"
    metric_names = ("zookeeper_info_gauge",)
    field_mapping = {
        "inst_name": MiddlewareCollectMetrics.get_inst_name,
        **direct_fields(
            "ip_addr", "port", "version", "install_path", "log_path", "conf_path", "java_path", "java_version", "data_dir",
            "tick_time", "init_limit", "sync_limit", "server",
        ),
    }
