"""NetApp ONTAP 存储采集映射（多对象，复用云家族机制）。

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
from apps.cmdb.collection.storage_port_inventory import normalize_storage_mac, normalize_wwpn, optional_ipv4, optional_speed, port_display_name

_RUNNING_TOKENS = frozenset({"online", "up", "ok", "healthy", "enabled", "present", "ready", "running"})


class NetAppOntapCollectMetrics(StorageCollectMetrics):
    vendor = "netapp_ontap"

    @staticmethod
    def norm_status(raw, *args, **kwargs):
        token = str(raw or "").strip().lower()
        if token in _RUNNING_TOKENS:
            return "running"
        return "stopped"

    def running_status(self, data, *args, **kwargs):
        return self.norm_status(data.get("state") or data.get("RUNNINGSTATUS"))

    def set_child_inst_name(self, data, *args, **kwargs):
        native = str(data.get("name") or data.get("NAME") or "").strip().strip("/")
        return f"{self.inst_name}/{native}"

    def set_disk_inst_name(self, data, *args, **kwargs):
        loc = data.get("name") or data.get("bay") or ""
        model = data.get("model") or ""
        return f"{self.inst_name}/{loc}|{model}"

    def pool_total_gb(self, data, *args, **kwargs):
        return self.bytes_to_gb(data.get("total_bytes"))

    def pool_used_gb(self, data, *args, **kwargs):
        return self.bytes_to_gb(data.get("used_bytes"))

    def pool_free_gb(self, data, *args, **kwargs):
        return self.bytes_to_gb(data.get("available_bytes"))

    def disk_capacity_gb(self, data, *args, **kwargs):
        return self.bytes_to_gb(data.get("usable_size"))

    def volume_capacity_gb(self, data, *args, **kwargs):
        return self.bytes_to_gb(data.get("size"))

    def volume_alloc_gb(self, data, *args, **kwargs):
        return self.bytes_to_gb(data.get("used"))

    def set_eth_mac(self, data, *args, **kwargs):
        return normalize_storage_mac(data.get("mac_address") or data.get("mac"))

    def set_eth_inst_name(self, data, *args, **kwargs):
        return self.set_eth_mac(data)

    def set_eth_ip(self, data, *args, **kwargs):
        return optional_ipv4(data.get("ip_addr"))

    def set_port_name(self, data, *args, **kwargs):
        if data.get("name") or data.get("NAME"):
            return port_display_name({"NAME": data.get("name") or data.get("NAME"), "LOCATION": data.get("node_name")})
        return port_display_name(data)

    def set_fc_wwpn(self, data, *args, **kwargs):
        return normalize_wwpn(data.get("wwpn") or data.get("wwn"))

    def set_fc_inst_name(self, data, *args, **kwargs):
        return self.set_fc_wwpn(data)

    def set_fc_speed(self, data, *args, **kwargs):
        return optional_speed({"SPEED": data.get("speed")})

    def _child_has_identity(self, model_id, data):
        if model_id == "storage_disk":
            return bool(data.get("name") or data.get("model"))
        if model_id == "storage_eth_port":
            return bool(self.set_eth_mac(data))
        if model_id == "storage_fc_port":
            return bool(self.set_fc_wwpn(data))
        return bool(data.get("name") or data.get("NAME"))
