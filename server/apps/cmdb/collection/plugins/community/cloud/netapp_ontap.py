from typing import ClassVar

from apps.cmdb.collection.collect_plugin.netapp_ontap import NetAppOntapCollectMetrics
from apps.cmdb.collection.collect_plugin.storage import storage_field_mappings
from apps.cmdb.collection.plugins.base import AutoRegisterCollectionPluginMixin, bind_collection_mapping
from apps.cmdb.constants.constants import CollectPluginTypes


class NetAppOntapCollectionPlugin(AutoRegisterCollectionPluginMixin, NetAppOntapCollectMetrics):
    """NetApp ONTAP 存储采集（多对象：storage + 池/磁盘/卷 + 以太口/FC 口）。"""

    supported_task_type = CollectPluginTypes.CLOUD
    supported_model_id = "netapp_ontap"
    plugin_source = "community"
    priority = 10

    metric_names: ClassVar[list[str]] = [f"{model}_info_gauge" for model in NetAppOntapCollectMetrics.MODEL_ORDER]
    field_mappings = storage_field_mappings(
        NetAppOntapCollectMetrics,
        pool_type="type",
        slot="name",
        disk_vendor="vendor",
        disk_model="model",
        disk_type="type",
        disk_sn="serial_number",
        rotate_speed="rpm",
        wwn="wwn",
        alloc_type="type",
        location="node_name",
        eth_ip=NetAppOntapCollectMetrics.set_eth_ip,
    )

    @property
    def _metrics(self):
        return list(self.metric_names)

    @property
    def model_field_mapping(self):
        return {model_id: bind_collection_mapping(self, mapping) for model_id, mapping in self.field_mappings.items()}
