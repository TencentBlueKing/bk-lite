from apps.cmdb.collection.collect_plugin.middleware import MiddlewareCollectMetrics
from apps.cmdb.collection.plugins.base import direct_fields
from apps.cmdb.collection.plugins.community.middleware.base import BaseMiddlewareCollectionPlugin


class TomcatCollectionPlugin(BaseMiddlewareCollectionPlugin):
    supported_model_id = "tomcat"
    metric_names = ("tomcat_info_gauge",)
    field_mapping = {
        "inst_name": MiddlewareCollectMetrics.get_inst_name,
        **direct_fields("ip_addr", "port", "catalina_path", "version", "xms", "xmx", "max_perm_size", "permsize", "log_path", "java_version"),
    }
