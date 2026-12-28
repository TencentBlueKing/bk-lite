from apps.cmdb.collection.collect_plugin.middleware import MiddlewareCollectMetrics
from apps.cmdb.collection.plugins.base import direct_fields
from apps.cmdb.collection.plugins.community.middleware.base import BaseMiddlewareCollectionPlugin


class KafkaCollectionPlugin(BaseMiddlewareCollectionPlugin):
    supported_model_id = "kafka"
    metric_names = ("kafka_info_gauge",)
    field_mapping = {
        "inst_name": MiddlewareCollectMetrics.get_inst_name,
        **direct_fields(
            "ip_addr", "port", "version", "install_path", "conf_path", "log_path", "java_path", "java_version", "xms", "xmx",
            "broker_id", "io_threads", "network_threads", "socket_receive_buffer_bytes", "socket_request_max_bytes",
            "socket_send_buffer_bytes",
        ),
    }
