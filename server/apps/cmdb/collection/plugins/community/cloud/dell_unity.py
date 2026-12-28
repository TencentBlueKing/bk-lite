from typing import ClassVar

from apps.cmdb.collection.collect_plugin.dell_unity import DellUnityCollectMetrics
from apps.cmdb.collection.collect_plugin.storage import storage_field_mappings
from apps.cmdb.collection.plugins.base import AutoRegisterCollectionPluginMixin, bind_collection_mapping
from apps.cmdb.constants.constants import CollectPluginTypes


class DellUnityCollectionPlugin(AutoRegisterCollectionPluginMixin, DellUnityCollectMetrics):
    """Dell Unity 存储采集（多对象：storage + 池/磁盘/卷 + 以太口/FC 口）。"""

    supported_task_type = CollectPluginTypes.CLOUD
    supported_model_id = "dell_unity"
    plugin_source = "community"
    priority = 10

    metric_names: ClassVar[list[str]] = [f"{model}_info_gauge" for model in DellUnityCollectMetrics.MODEL_ORDER]
    field_mappings = storage_field_mappings(
        DellUnityCollectMetrics,
        pool_type="type",
        slot="slotNumber",
        disk_vendor="manufacturer",
        disk_model="model",
        disk_type="diskTechnology",
        disk_sn="wwn",
        rotate_speed="rpm",
        wwn="wwn",
        alloc_type="type",
        location="storageProcessor",
    )

    @property
    def _metrics(self):
        return list(self.metric_names)

    @property
    def model_field_mapping(self):
        return {model_id: bind_collection_mapping(self, mapping) for model_id, mapping in self.field_mappings.items()}
