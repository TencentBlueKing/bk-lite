"""Dell Unity 存储采集映射（多对象，复用云家族机制）。

主对象 storage；子对象 storage_pool / storage_disk / storage_volume /
storage_eth_port / storage_fc_port。
- 池/磁盘/卷 inst_name 拼接所属存储名 `{storage}/{原生名}` 防冲突；
- 以太口 / FC 口 inst_name 用归一化 MAC / WWPN（与 nic 同一约定）；
- 容量按字节归一化为 GB(int)；状态字符串归一化到 opera_status；
- 关联：池/磁盘/卷 belong storage；卷 belong 所属池（仅当 parent_pool 存在）；
  口对象写 storage_contains_storage_*_port（storage → 口）。
- 无 MAC / 无 WWPN 跳过，不编造；不写 FDB / interface_connect_*。
"""
from apps.cmdb.collection.collect_plugin.storage import StorageCollectMetrics
from apps.cmdb.collection.storage_port_inventory import normalize_storage_mac, normalize_wwpn, optional_speed, port_display_name

_RUNNING_TOKENS = frozenset({"online", "up", "ok", "healthy", "enabled", "present", "ready", "running", "true"})


class DellUnityCollectMetrics(StorageCollectMetrics):
    vendor = "dell_unity"

    @staticmethod
    def norm_status(raw, *args, **kwargs):
        token = str(raw or "").strip().lower()
        if token in _RUNNING_TOKENS or token == "5":
            return "running"
        return "stopped"

    def running_status(self, data, *args, **kwargs):
        return self.norm_status(data.get("state") or data.get("isLinkUp") or data.get("health_value"))

    def set_child_inst_name(self, data, *args, **kwargs):
        native = str(data.get("name") or data.get("id") or "").strip().strip("/")
        return f"{self.inst_name}/{native}"

    def set_disk_inst_name(self, data, *args, **kwargs):
        loc = data.get("slotNumber") if data.get("slotNumber") not in (None, "") else data.get("name") or ""
        model = data.get("model") or ""
        return f"{self.inst_name}/{loc}|{model}"

    def pool_total_gb(self, data, *args, **kwargs):
        return self.bytes_to_gb(data.get("sizeTotal"))

    def pool_used_gb(self, data, *args, **kwargs):
        return self.bytes_to_gb(data.get("sizeUsed"))

    def pool_free_gb(self, data, *args, **kwargs):
        return self.bytes_to_gb(data.get("sizeFree"))

    def disk_capacity_gb(self, data, *args, **kwargs):
        return self.bytes_to_gb(data.get("rawSize"))

    def volume_capacity_gb(self, data, *args, **kwargs):
        return self.bytes_to_gb(data.get("sizeTotal"))

    def volume_alloc_gb(self, data, *args, **kwargs):
        return self.bytes_to_gb(data.get("sizeAllocated"))

    def set_eth_mac(self, data, *args, **kwargs):
        return normalize_storage_mac(data.get("macAddress") or data.get("mac"))

    def set_eth_inst_name(self, data, *args, **kwargs):
        return self.set_eth_mac(data)

    def set_port_name(self, data, *args, **kwargs):
        if data.get("name"):
            return port_display_name({"NAME": data.get("name"), "LOCATION": data.get("storageProcessor")})
        return port_display_name(data)

    def set_fc_wwpn(self, data, *args, **kwargs):
        return normalize_wwpn(data.get("wwn") or data.get("wwpn"))

    def set_fc_inst_name(self, data, *args, **kwargs):
        return self.set_fc_wwpn(data)

    def set_fc_speed(self, data, *args, **kwargs):
        return optional_speed({"SPEED": data.get("currentSpeed")})

    def _child_has_identity(self, model_id, data):
        if model_id == "storage_disk":
            return bool(data.get("name") or data.get("model") or data.get("id"))
        if model_id == "storage_eth_port":
            return bool(self.set_eth_mac(data))
        if model_id == "storage_fc_port":
            return bool(self.set_fc_wwpn(data))
        return bool(data.get("name") or data.get("id"))
