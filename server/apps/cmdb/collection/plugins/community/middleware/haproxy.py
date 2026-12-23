from apps.cmdb.collection.collect_plugin.middleware import MiddlewareCollectMetrics
from apps.cmdb.collection.plugins.base import direct_fields
from apps.cmdb.collection.plugins.community.middleware.base import BaseMiddlewareCollectionPlugin


class HaproxyCollectionPlugin(BaseMiddlewareCollectionPlugin):
    supported_model_id = "haproxy"
    metric_names = ("haproxy_info_gauge",)
    field_mapping = {
        "inst_name": MiddlewareCollectMetrics.get_inst_name,
        "ip_addr": "ip_addr",
        "port": MiddlewareCollectMetrics.get_port,
        **direct_fields(
            "version", "install_path", "conf_file", "defaults_maxconn", "defaults_mode", "defaults_retries", "global_group_name",
            "global_maxconn", "global_pidfile", "global_user_name",
        ),
    }
