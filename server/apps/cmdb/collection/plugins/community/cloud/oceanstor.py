from typing import ClassVar

from apps.cmdb.collection.collect_plugin.oceanstor import OceanStorCollectMetrics
from apps.cmdb.collection.collect_plugin.storage import storage_field_mappings
from apps.cmdb.collection.plugins.base import AutoRegisterCollectionPluginMixin, bind_collection_mapping
from apps.cmdb.constants.constants import CollectPluginTypes


class OceanStorCollectionPlugin(AutoRegisterCollectionPluginMixin, OceanStorCollectMetrics):
    """华为 OceanStor 存储采集（多对象：storage + 池/磁盘/卷 + 以太口/FC 口）。"""

    supported_task_type = CollectPluginTypes.CLOUD
    supported_model_id = "storage"
    plugin_source = "community"
    priority = 10

    metric_names: ClassVar[list[str]] = [f"{model}_info_gauge" for model in OceanStorCollectMetrics.MODEL_ORDER]
    field_mappings = storage_field_mappings(
        OceanStorCollectMetrics,
        pool_type="USAGETYPE",
        slot="LOCATION",
        disk_vendor="MANUFACTURER",
        disk_model="MODEL",
        disk_type="DISKTYPE",
        disk_sn="SERIALNUMBER",
        rotate_speed="SPEEDRPM",
        wwn="WWN",
        alloc_type="ALLOCTYPE",
        location="LOCATION",
        eth_ip=OceanStorCollectMetrics.set_eth_ip,
    )

    @property
    def _metrics(self):
        return list(self.metric_names)

    @property
    def model_field_mapping(self):
        return {model_id: bind_collection_mapping(self, mapping) for model_id, mapping in self.field_mappings.items()}
