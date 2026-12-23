from apps.cmdb.collection.collect_plugin.middleware import MiddlewareCollectMetrics
from apps.cmdb.collection.plugins.base import direct_fields
from apps.cmdb.collection.plugins.community.middleware.base import BaseMiddlewareCollectionPlugin


class RabbitmqCollectionPlugin(BaseMiddlewareCollectionPlugin):
    supported_model_id = "rabbitmq"
    metric_names = ("rabbitmq_info_gauge",)
    field_mapping = {
        "inst_name": MiddlewareCollectMetrics.get_inst_name,
        **direct_fields("ip_addr", "port", "allport", "node_name", "log_path", "conf_path", "version", "enabled_plugin_file", "erlang_version"),
    }
