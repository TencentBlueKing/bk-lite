from apps.cmdb.collection.collect_plugin.middleware import MiddlewareCollectMetrics
from apps.cmdb.collection.plugins.base import direct_fields
from apps.cmdb.collection.plugins.community.middleware.base import BaseMiddlewareCollectionPlugin


class TuxedoCollectionPlugin(BaseMiddlewareCollectionPlugin):
    supported_model_id = "tuxedo"
    metric_names = ("tuxedo_info_gauge",)
    field_mapping = {
        "inst_name": MiddlewareCollectMetrics.get_inst_name,
        "ip_addr": "ip_addr",
        "port": MiddlewareCollectMetrics.get_port,
        **direct_fields(
            "version", "install_path", "bin_path", "conf_file", "domainid", "ipckey", "lmid", "patch_level", "maxdispatchthreads",
            "mindispatchthreads",
        ),
    }
