from apps.cmdb.collection.collect_plugin.middleware import MiddlewareCollectMetrics
from apps.cmdb.collection.plugins.base import direct_fields
from apps.cmdb.collection.plugins.community.middleware.base import BaseMiddlewareCollectionPlugin


class EtcdCollectionPlugin(BaseMiddlewareCollectionPlugin):
    supported_model_id = "etcd"
    metric_names = ("etcd_info_gauge",)
    field_mapping = {
        "inst_name": MiddlewareCollectMetrics.get_inst_name,
        **direct_fields("ip_addr", "port", "version", "data_dir", "conf_file_path", "peer_port", "install_path"),
    }
