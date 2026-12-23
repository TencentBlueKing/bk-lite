from apps.cmdb.collection.collect_plugin.middleware import MiddlewareCollectMetrics
from apps.cmdb.collection.plugins.base import direct_fields
from apps.cmdb.collection.plugins.community.middleware.base import BaseMiddlewareCollectionPlugin


class ConsulCollectionPlugin(BaseMiddlewareCollectionPlugin):
    supported_model_id = "consul"
    metric_names = ("consul_info_gauge",)
    field_mapping = {
        "inst_name": MiddlewareCollectMetrics.get_inst_name,
        **direct_fields("ip_addr", "port", "install_path", "version", "data_dir", "conf_path", "role"),
    }
