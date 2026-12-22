"""存储快照统一排序、实例关系和字段转换。设备协议只由各自的映射类处理。"""
from abc import abstractmethod

from apps.cmdb.collection.collect_plugin.base import CollectBase
from apps.cmdb.collection.collect_util import timestamp_gt_one_day_ago
from apps.cmdb.collection.plugins import get_collection_plugin
from apps.cmdb.constants.constants import CollectPluginTypes
from apps.core.logger import cmdb_logger as logger


class StorageCollectMetrics(CollectBase):
    vendor: str
    parent_pool_field = "parent_pool"
    _MODEL_ID = "storage"
    MODEL_ORDER = (
        "storage",
        "storage_pool",
        "storage_disk",
        "storage_volume",
        "storage_eth_port",
        "storage_fc_port",
    )

    @property
    def _metrics(self):
        plugin_cls = get_collection_plugin(CollectPluginTypes.CLOUD, self.model_id)
        return plugin_cls._metrics.fget(self)

    @property
    def model_field_mapping(self):
        plugin_cls = get_collection_plugin(CollectPluginTypes.CLOUD, self.model_id)
        return plugin_cls.model_field_mapping.fget(self)

    @staticmethod
    def to_int(value):
        return int(float(value))

    @staticmethod
    def bytes_to_gb(value, *args, **kwargs):
        try:
            return int(int(float(value)) / (1024**3))
        except (TypeError, ValueError):
            return 0

    def self_device(self, data, *args, **kwargs):
        return self.inst_name

    def _belong_storage(self, child_model):
        return {
            "model_id": "storage",
            "inst_name": self.inst_name,
            "asst_id": "belong",
            "model_asst_id": f"{child_model}_belong_storage",
        }

    def _contains_storage(self, child_model):
        return {
            "model_id": "storage",
            "inst_name": self.inst_name,
            "asst_id": "contains",
            "model_asst_id": f"storage_contains_{child_model}",
        }

    def asso_pool(self, data, *args, **kwargs):
        return [self._belong_storage("storage_pool")]

    def asso_disk(self, data, *args, **kwargs):
        return [self._belong_storage("storage_disk")]

    def asso_volume(self, data, *args, **kwargs):
        out = [self._belong_storage("storage_volume")]
        parent = data.get(self.parent_pool_field)
        if parent:
            out.append(
                {
                    "model_id": "storage_pool",
                    "inst_name": f"{self.inst_name}/{parent}",
                    "asst_id": "belong",
                    "model_asst_id": "storage_volume_belong_storage_pool",
                }
            )
        return out

    def asso_eth_port(self, data, *args, **kwargs):
        return [self._contains_storage("storage_eth_port")]

    def asso_fc_port(self, data, *args, **kwargs):
        return [self._contains_storage("storage_fc_port")]

    def format_data(self, data):
        for index_data in data["result"]:
            metric_name = index_data["metric"]["__name__"]
            sample = index_data["value"]
            _time, value = sample[0], sample[1]
            if not self.timestamp_gt:
                if timestamp_gt_one_day_ago(_time):
                    break
                self.timestamp_gt = True
            if index_data["metric"].get("collect_status", "failed") == "failed":
                continue
            index_dict = dict(index_key=metric_name, index_value=value, **index_data["metric"])
            self.collection_metrics_dict[metric_name].append(index_dict)

    def _order_index(self, metric_key):
        model_id = metric_key.split("_info_gauge")[0]
        return self.MODEL_ORDER.index(model_id) if model_id in self.MODEL_ORDER else 99

    @abstractmethod
    def _child_has_identity(self, model_id, data):
        raise NotImplementedError

    def format_metrics(self):
        ordered = sorted(self.collection_metrics_dict.items(), key=lambda kv: self._order_index(kv[0]))
        for metric_key, metrics in ordered:
            model_id = metric_key.split("_info_gauge")[0]
            mapping = self.model_field_mapping.get(model_id, {})
            result = []
            for index_data in metrics:
                if index_data.get("cmdb_collect_error"):
                    self.snapshot_complete = False
                    logger.warning("skip %s model=%s due to cmdb_collect_error", self.vendor, model_id)
                    continue
                if model_id != self._MODEL_ID and not self._child_has_identity(model_id, index_data):
                    self.snapshot_complete = False
                    logger.warning("skip %s model=%s: incomplete identity", self.vendor, model_id)
                    continue
                data = {}
                for field, key_or_func in mapping.items():
                    if isinstance(key_or_func, tuple):
                        raw = index_data.get(key_or_func[1])
                        if raw in (None, ""):
                            continue
                        try:
                            data[field] = key_or_func[0](raw)
                        except Exception as e:  # noqa: BLE001
                            self.snapshot_complete = False
                            logger.error(
                                "%s convert failed field=%s task_id=%s failed_stage=convert error_type=%s",
                                self.vendor,
                                field,
                                self.task_id,
                                type(e).__name__,
                            )
                    elif callable(key_or_func):
                        data[field] = key_or_func(index_data, model_id=model_id)
                    else:
                        data[field] = index_data.get(key_or_func, "")
                if data:
                    if model_id == self._MODEL_ID and not data.get("inst_name"):
                        data["inst_name"] = self.inst_name
                    result.append(data)
            self.result[model_id] = result


def storage_field_mappings(
    metrics,
    *,
    pool_type: str,
    slot: str,
    disk_vendor: str,
    disk_model: str,
    disk_type: str,
    disk_sn: str,
    rotate_speed: str,
    wwn: str,
    alloc_type: str,
    location: str,
    eth_ip=None,
):
    """每个插件独立创建映射，未采集以太口 IP 的设备不生成该字段。"""
    return {
        "storage": {
            "inst_name": metrics.self_device,
            "device_sn": "device_sn",
            "ip_addr": "ip_addr",
            "model": "model",
            "brand": "brand",
            "storage_type": "storage_type",
            "firmware_version": "firmware_version",
            "sys_desc": "sys_desc",
            "total_capacity": (metrics.to_int, "total_capacity"),
            "used_capacity": (metrics.to_int, "used_capacity"),
            "available_capacity": (metrics.to_int, "available_capacity"),
            "pool_count": (metrics.to_int, "pool_count"),
            "disk_count": (metrics.to_int, "disk_count"),
            "volume_count": (metrics.to_int, "volume_count"),
            "running_status": metrics.running_status,
        },
        "storage_pool": {
            "inst_name": metrics.set_child_inst_name,
            "self_device": metrics.self_device,
            "assos": metrics.asso_pool,
            "pool_type": pool_type,
            "total_capacity": metrics.pool_total_gb,
            "used_capacity": metrics.pool_used_gb,
            "available_capacity": metrics.pool_free_gb,
            "running_status": metrics.running_status,
        },
        "storage_disk": {
            "inst_name": metrics.set_disk_inst_name,
            "self_device": metrics.self_device,
            "assos": metrics.asso_disk,
            "slot": slot,
            "disk_vendor": disk_vendor,
            "disk_model": disk_model,
            "disk_type": disk_type,
            "disk_capacity": metrics.disk_capacity_gb,
            "disk_sn": disk_sn,
            "rotate_speed": (metrics.to_int, rotate_speed),
            "running_status": metrics.running_status,
        },
        "storage_volume": {
            "inst_name": metrics.set_child_inst_name,
            "self_device": metrics.self_device,
            "assos": metrics.asso_volume,
            "parent_pool": metrics.parent_pool_field,
            "wwn": wwn,
            "volume_capacity": metrics.volume_capacity_gb,
            "alloc_capacity": metrics.volume_alloc_gb,
            "alloc_type": alloc_type,
            "running_status": metrics.running_status,
        },
        "storage_eth_port": {
            "inst_name": metrics.set_eth_inst_name,
            "self_device": metrics.self_device,
            "assos": metrics.asso_eth_port,
            "name": metrics.set_port_name,
            "location": location,
            "mac": metrics.set_eth_mac,
            **({"ip_addr": eth_ip} if eth_ip else {}),
            "running_status": metrics.running_status,
        },
        "storage_fc_port": {
            "inst_name": metrics.set_fc_inst_name,
            "self_device": metrics.self_device,
            "assos": metrics.asso_fc_port,
            "name": metrics.set_port_name,
            "location": location,
            "wwpn": metrics.set_fc_wwpn,
            "speed": metrics.set_fc_speed,
            "running_status": metrics.running_status,
        },
    }
