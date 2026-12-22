"""华为 OceanStor 存储采集映射基类（多对象，复用云家族机制，对齐 SmartX）。

主对象 storage；子对象 storage_pool / storage_disk / storage_volume /
storage_eth_port / storage_fc_port。
- 池/磁盘/卷 inst_name 拼接所属存储名 `{storage}/{原生名}` 防冲突；
- 以太口 / FC 口 inst_name 用归一化 MAC / WWPN（与 nic 同一约定）；
- 容量扇区数 ×SECTORSIZE 归一化为 GB(int)；
- HEALTHSTATUS/RUNNINGSTATUS 数字码归一化到公共库 opera_status；
- 关联：池/磁盘/卷 belong storage；卷 belong 所属池；
  口对象写 storage_contains_storage_*_port（storage → 口）。
"""
from typing import ClassVar

from apps.cmdb.collection.collect_plugin.storage import StorageCollectMetrics
from apps.cmdb.collection.storage_port_inventory import eth_port_identity, fc_port_identity, optional_ipv4, optional_speed, port_display_name


class OceanStorCollectMetrics(StorageCollectMetrics):
    vendor = "oceanstor"
    parent_pool_field = "PARENTNAME"

    @staticmethod
    def sectors_to_gb(sectors, sectorsize="512"):
        """扇区数 × 扇区大小(字节) → GB(int)。空值/异常 → 0。"""
        try:
            total_bytes = int(float(sectors)) * int(float(sectorsize))
            return int(total_bytes / (1024**3))
        except (TypeError, ValueError):
            return 0

    # OceanStor RUNNINGSTATUS 常见码 → 公共库 opera_status
    _RUNNING_MAP: ClassVar[dict[str, str]] = {"27": "running", "28": "stopped", "47": "stopped"}

    @staticmethod
    def norm_status(running_code, *args, **kwargs):
        return OceanStorCollectMetrics._RUNNING_MAP.get(str(running_code).strip(), "stopped")

    def running_status(self, data, *args, **kwargs):
        return self.norm_status(data.get("RUNNINGSTATUS"))

    def set_child_inst_name(self, data, *args, **kwargs):
        native = data.get("NAME") or data.get("name") or ""
        return f"{self.inst_name}/{native}"

    def set_disk_inst_name(self, data, *args, **kwargs):
        loc = data.get("LOCATION", "")
        model = data.get("MODEL", "")
        return f"{self.inst_name}/{loc}|{model}"

    def pool_total_gb(self, data, *args, **kwargs):
        return self.sectors_to_gb(data.get("USERTOTALCAPACITY"), data.get("SECTORSIZE", "512"))

    def pool_used_gb(self, data, *args, **kwargs):
        return self.sectors_to_gb(data.get("USERCONSUMEDCAPACITY"), data.get("SECTORSIZE", "512"))

    def pool_free_gb(self, data, *args, **kwargs):
        return self.sectors_to_gb(data.get("USERFREECAPACITY"), data.get("SECTORSIZE", "512"))

    def disk_capacity_gb(self, data, *args, **kwargs):
        return self.sectors_to_gb(data.get("SECTORS"), data.get("SECTORSIZE", "512"))

    def volume_capacity_gb(self, data, *args, **kwargs):
        return self.sectors_to_gb(data.get("CAPACITY"), data.get("SECTORSIZE", "512"))

    def volume_alloc_gb(self, data, *args, **kwargs):
        return self.sectors_to_gb(data.get("ALLOCCAPACITY"), data.get("SECTORSIZE", "512"))

    def set_eth_mac(self, data, *args, **kwargs):
        return eth_port_identity(data)

    def set_eth_inst_name(self, data, *args, **kwargs):
        return eth_port_identity(data)

    def set_eth_ip(self, data, *args, **kwargs):
        return optional_ipv4(data.get("IPV4ADDR"))

    def set_port_name(self, data, *args, **kwargs):
        return port_display_name(data)

    def set_fc_wwpn(self, data, *args, **kwargs):
        return fc_port_identity(data)

    def set_fc_inst_name(self, data, *args, **kwargs):
        return fc_port_identity(data)

    def set_fc_speed(self, data, *args, **kwargs):
        return optional_speed(data)

    def _child_has_identity(self, model_id, data):
        if model_id == "storage_disk":
            return bool(data.get("LOCATION") or data.get("MODEL"))
        if model_id == "storage_eth_port":
            return bool(eth_port_identity(data))
        if model_id == "storage_fc_port":
            return bool(fc_port_identity(data))
        return bool(data.get("NAME") or data.get("name"))
