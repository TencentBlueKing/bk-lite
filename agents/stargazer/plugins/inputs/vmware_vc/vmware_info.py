# -- coding: utf-8 --
# @File: vmware_info.py
# @Time: 2025/2/26 11:08
# @Author: windyzhao
import asyncio
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from core.decorator import timer
from core.logger import safe_log_value
from pyVim.connect import Disconnect, SmartConnect
from pyVmomi import vim
from sanic.log import logger


def _exception_chain_text(error: BaseException) -> str:
    parts = []
    current: BaseException | None = error
    seen = set()
    while current is not None and id(current) not in seen and len(parts) < 4:
        seen.add(id(current))
        parts.append(str(current))
        current = current.__cause__ or current.__context__
    return " ".join(parts).lower()


class VmwareManage(object):
    def __init__(self, params: dict):
        self.params = params
        self.password = params.get("password")
        self.user = params.get("username")
        self.host = params.get("host") or params.get("hostname")
        self.port = params.get("port", 443)
        """
        启用证书校验
        vCenter 必须：
        证书没过期
        主机名匹配
        CA 可信（或已导入）
        否则直接连接失败
        """
        self.ssl_verify = params.get("ssl", "false") == "true"  # 要不要严格检查 vCenter 的 HTTPS 证书是不是合法的
        self.si = None
        self.content = None

        # disk detail enabled by default (issue #1104)
        self.collect_disk_detail = str(params.get("collect_disk_detail", "true")).lower() == "true"
        # NB custom fields (can be overridden by params)
        self.nb_last_backup_field = params.get("nb_last_backup_field", "NB_LAST_BACKUP")
        self.nb_backup_policy_field = params.get("nb_backup_policy_field", "NB_BACKUP_POLICY")
        self.collection_task_id = params.get("collection_task_id")

    def test_connection(self):
        """
        Test connection to vcenter
        :return:
        """
        try:
            self.connect_vc()
            return True
        except Exception as err:
            logger.error(f"test_connection error! {err}")
            return False

    async def probe(self):
        return await asyncio.to_thread(self._probe_sync)

    def _probe_sync(self):
        """最小连接探测：建立 vCenter 会话后立即断开。"""
        from core.collection.contracts import AccessProbeResult, AccessProbeStatus

        try:
            self.connect_vc()
            return AccessProbeResult(status=AccessProbeStatus.READY)
        except Exception as err:  # noqa: BLE001 - 收敛为稳定领域结果
            text = _exception_chain_text(err)
            if "permission" in text and not any(token in text for token in ("password", "login", "incorrect user")):
                return AccessProbeResult(
                    status=AccessProbeStatus.CAPABILITY_DENIED,
                    error_code="capability_denied",
                )
            if any(token in text for token in ("password", "credential", "login", "auth", "unauthorized", "incorrect user")):
                if not str(self.user or "").strip():
                    detail = "credential_user"
                elif not self.password:
                    detail = "credential_password"
                else:
                    detail = "credential_user_or_password"
                return AccessProbeResult(status=AccessProbeStatus.AUTH_FAILED, error_code=detail)
            if "connection refused" in text:
                detail = "tcp_connection_refused"
            elif "timed out" in text or "timeout" in text:
                detail = "tcp_connect_timeout"
            elif "no route" in text:
                detail = "tcp_no_route"
            elif "name or service not known" in text or "nodename nor servname" in text:
                detail = "dns_resolution_failed"
            elif "unreachable" in text:
                detail = "tcp_connect_failed"
            else:
                raise
            return AccessProbeResult(status=AccessProbeStatus.TARGET_UNREACHABLE, error_code=detail)
        finally:
            self.disconnect_vc()

    def get_all_objs(self, obj_type, folder=None):
        if folder is None:
            container = self.content.viewManager.CreateContainerView(self.content.rootFolder, obj_type, True)
        else:
            container = self.content.viewManager.CreateContainerView(folder, obj_type, True)
        return container.view

    def connect_vc(self):
        try:
            params = dict(
                host=self.host,
                port=int(self.port),
                user=self.user,
                pwd=self.password,
                httpConnectionTimeout=10,
                connectionPoolTimeout=10,
            )
            if not self.ssl_verify:
                params["disableSslCertValidation"] = True
            import time

            stage_started_at = time.monotonic()
            si = SmartConnect(**params)
            self.si = si
            logger.debug(
                "event=vmware_vc_connect_timing host=%s stage=%s duration_ms=%s",
                safe_log_value(self.host),
                "smart_connect",
                round((time.monotonic() - stage_started_at) * 1000, 2),
            )
            if not si:
                raise RuntimeError("Unable to establish a pyVmomi connection. Could you please double-check the address, username, or password?")
            stage_started_at = time.monotonic()
            self.content = si.RetrieveContent()
            logger.debug(
                "event=vmware_vc_connect_timing host=%s stage=%s duration_ms=%s",
                safe_log_value(self.host),
                "retrieve_content",
                round((time.monotonic() - stage_started_at) * 1000, 2),
            )
        except Exception as err:
            logger.warning(
                "event=vmware_vc_connect_failed host=%s failed_stage=%s error_type=%s",
                safe_log_value(self.host),
                "connect_vc",
                type(err).__name__,
            )
            raise RuntimeError("Connect vcenter error!") from err

    def get_hosts(self):
        result = []
        cluster_list = self.get_all_objs(obj_type=[vim.ComputeResource])
        for cluster in cluster_list:
            for host in cluster.host:
                ip_addr = ""
                try:
                    ip_addr = self._host_management_ip(host)
                    if not ip_addr:
                        logger.warning("Host management IP is missing or not unique")
                except Exception as err:
                    logger.error(f"get_hosts host ip_add error! {err}")

                esxi_version = ""
                try:
                    esxi_version = host.config.product.version
                except Exception as err:
                    logger.error(f"get_hosts host.config.product.version host esxi_version error! {err}")

                if not esxi_version:
                    try:
                        esxi_version = host.summary.config.product.version
                    except Exception as err:
                        logger.error(f"get_hosts host.summary.config.product host esxi_version error! {err}")

                boot_time = ""
                try:
                    boot_time = self._dt_to_iso(host.runtime.bootTime)
                except Exception as err:
                    logger.error(f"get_hosts host.runtime.bootTime host boot_time error! {err}")
                    boot_time = ""

                memory_total = host.hardware.memorySize // 1024 // 1024

                result.append(
                    {
                        "ip_addr": ip_addr,
                        # "inst_name": host.name,
                        "inst_name": f"{host.name}[{host._moId}]",
                        "resource_id": host._moId,
                        "memory": memory_total,
                        "cpu_model": host.summary.hardware.cpuModel,
                        "cpu_cores": host.summary.hardware.numCpuCores,
                        "vcpus": host.summary.hardware.numCpuThreads,
                        "esxi_version": esxi_version,
                        "boot_time": boot_time,
                        "vmware_ds": ",".join(i._moId for i in host.datastore),
                    }
                )

        return result

    @staticmethod
    def _as_list(value):
        if isinstance(value, (list, tuple)):
            return list(value)
        return []

    @staticmethod
    def _valid_host_ip(value) -> str:
        ip = str(value or "").strip()
        if not ip or ip in {"0.0.0.0", "::", "::1"}:
            return ""
        if ip.startswith("127.") or ip.startswith("169.254.") or ip.lower().startswith("fe80:"):
            return ""
        return ip

    @classmethod
    def _vnic_ip(cls, nic) -> str:
        spec = getattr(nic, "spec", None)
        ip_spec = getattr(spec, "ip", None) if spec is not None else None
        return cls._valid_host_ip(getattr(ip_spec, "ipAddress", None) if ip_spec is not None else None)

    @staticmethod
    def _vnic_text(nic, *names) -> str:
        parts = []
        for name in names:
            value = getattr(nic, name, None)
            if value not in (None, ""):
                parts.append(str(value))
        spec = getattr(nic, "spec", None)
        if spec is not None:
            for name in names:
                value = getattr(spec, name, None)
                if value not in (None, ""):
                    parts.append(str(value))
        return " ".join(parts).lower()

    @classmethod
    def _is_iscsi_vnic(cls, nic) -> bool:
        haystack = cls._vnic_text(nic, "portgroup", "device")
        return "iscsi" in haystack

    @classmethod
    def _is_management_network_vnic(cls, nic) -> bool:
        haystack = cls._vnic_text(nic, "portgroup")
        return "management network" in haystack

    @classmethod
    def _management_selected_vnics(cls, host) -> set[str]:
        config = getattr(host, "config", None)
        info = getattr(config, "virtualNicManagerInfo", None) if config is not None else None
        selected = set()
        for net_config in cls._as_list(getattr(info, "netConfig", None) if info is not None else None):
            nic_type = str(getattr(net_config, "nicType", "") or "").strip().lower()
            if nic_type != "management":
                continue
            for item in cls._as_list(getattr(net_config, "selectedVnic", None)):
                text = str(item or "").strip()
                if text:
                    selected.add(text)
                    selected.add(text.rsplit("-", 1)[-1])
        return selected

    @classmethod
    def _vnic_matches_selection(cls, nic, selected: set[str]) -> bool:
        if not selected:
            return False
        candidates = {
            str(getattr(nic, "key", "") or "").strip(),
            str(getattr(nic, "device", "") or "").strip(),
        }
        return any(item and item in selected for item in candidates)

    @classmethod
    def _unique_ip(cls, nics) -> str:
        ips = []
        seen = set()
        for nic in nics:
            ip = cls._vnic_ip(nic)
            if ip and ip not in seen:
                seen.add(ip)
                ips.append(ip)
        if len(ips) == 1:
            return ips[0]
        return ""

    @classmethod
    def _host_management_ip(cls, host) -> str:
        config = getattr(host, "config", None)
        network = getattr(config, "network", None) if config is not None else None
        vnics = cls._as_list(getattr(network, "vnic", None) if network is not None else None)
        usable = [nic for nic in vnics if cls._vnic_ip(nic) and not cls._is_iscsi_vnic(nic)]

        selected = cls._management_selected_vnics(host)
        bound = [nic for nic in usable if cls._vnic_matches_selection(nic, selected)]
        bound_ip = cls._unique_ip(bound)
        if bound_ip:
            return bound_ip

        management = [nic for nic in usable if cls._is_management_network_vnic(nic)]
        management_ip = cls._unique_ip(management)
        if management_ip:
            return management_ip
        if management:
            return ""

        unique_ip = cls._unique_ip(usable)
        if unique_ip:
            return unique_ip
        if usable:
            return ""

        summary = getattr(host, "summary", None)
        return cls._valid_host_ip(getattr(summary, "managementServerIp", None) if summary is not None else None)

    @staticmethod
    def _get_vm_prop(vm, attributes):
        result = vm
        for attribute in attributes:
            try:
                result = getattr(result, attribute)
            except (AttributeError, IndexError):
                return None
        return result

    @staticmethod
    def _safe_str(value: Any) -> str:
        if value is None:
            return ""
        try:
            return str(value)
        except Exception:
            return ""

    @staticmethod
    def _dt_to_iso(value: Any) -> str:
        if not value:
            return ""
        if isinstance(value, datetime):
            try:
                return value.isoformat()
            except Exception:
                return ""
        return ""

    @staticmethod
    def _bytes_to_gb(value: Any) -> float:
        try:
            return round(float(value) / (1024**3), 2)
        except Exception:
            return 0.0

    @staticmethod
    def _get_disk_type(backing: Any) -> str:
        try:
            raw_type_1 = getattr(vim.vm.device.VirtualDisk, "RawDiskMappingVer1BackingInfo", None)
            raw_type_2 = getattr(vim.vm.device.VirtualDisk, "RawDiskMappingVer2BackingInfo", None)
            raw_types = tuple(t for t in (raw_type_1, raw_type_2) if t is not None)
            if raw_types and isinstance(backing, raw_types):
                return "raw"

            se_sparse = getattr(vim.vm.device.VirtualDisk, "SeSparseBackingInfo", None)
            if se_sparse and isinstance(backing, se_sparse):
                return "sparse"

            thin = getattr(backing, "thinProvisioned", None)
            if thin is True:
                return "thin"
            if thin is False:
                return "thick"
        except Exception:
            pass
        return ""

    @staticmethod
    def _get_custom_field_values(vm) -> Dict[str, str]:
        try:
            fields = getattr(vm, "availableField", None) or []
            values = getattr(vm, "value", None) or []
        except Exception:
            return {}

        key_to_name: Dict[int, str] = {}
        for f in fields:
            try:
                key_to_name[int(f.key)] = str(f.name)
            except Exception:
                continue

        result: Dict[str, str] = {}
        for v in values:
            try:
                name = key_to_name.get(int(v.key))
                if not name:
                    continue
                result[name] = "" if v.value is None else str(v.value)
            except Exception:
                continue
        return result

    def _get_vm_disks(self, vm) -> List[Dict[str, Any]]:  # noqa: C901
        if not self.collect_disk_detail:
            return []

        used_bytes_by_disk_key: Dict[int, int] = {}
        try:
            layout = getattr(vm, "layoutEx", None)
            if layout and getattr(layout, "file", None) and getattr(layout, "disk", None):
                file_size_by_key: Dict[int, int] = {}
                for f in layout.file:
                    try:
                        file_size_by_key[int(f.key)] = int(f.size or 0)
                    except Exception:
                        continue

                for d in layout.disk:
                    try:
                        file_keys: List[int] = []
                        for chain in getattr(d, "chain", None) or []:
                            for fk in getattr(chain, "fileKey", None) or []:
                                file_keys.append(int(fk))
                        used_bytes_by_disk_key[int(d.key)] = sum(file_size_by_key.get(k, 0) for k in file_keys)
                    except Exception:
                        continue
        except Exception:
            used_bytes_by_disk_key = {}

        try:
            devices = (
                getattr(
                    getattr(getattr(vm, "config", None), "hardware", None),
                    "device",
                    None,
                )
                or []
            )
        except Exception:
            devices = []

        disks: List[Dict[str, Any]] = []
        for dev in devices:
            if not isinstance(dev, vim.vm.device.VirtualDisk):
                continue

            backing = getattr(dev, "backing", None)
            provisioned_bytes = 0
            try:
                if getattr(dev, "capacityInBytes", None) is not None:
                    provisioned_bytes = int(dev.capacityInBytes)
                elif getattr(dev, "capacityInKB", None) is not None:
                    provisioned_bytes = int(dev.capacityInKB) * 1024
            except Exception:
                provisioned_bytes = 0

            disk_key = None
            try:
                disk_key = int(getattr(dev, "key", 0))
            except Exception:
                disk_key = None

            used_bytes: Optional[int] = None
            if disk_key is not None and disk_key in used_bytes_by_disk_key:
                used_bytes = used_bytes_by_disk_key[disk_key]
                if provisioned_bytes:
                    try:
                        if used_bytes > provisioned_bytes * 1.1:
                            used_bytes = provisioned_bytes
                    except Exception:
                        pass

            datastore_name = ""
            try:
                datastore = getattr(backing, "datastore", None)
                datastore_name = getattr(datastore, "name", "") or ""
            except Exception:
                datastore_name = ""

            disks.append(
                {
                    "disk_id": disk_key,
                    "provisioned_gb": self._bytes_to_gb(provisioned_bytes),
                    "used_gb": None if used_bytes is None else self._bytes_to_gb(used_bytes),
                    "disk_type": self._get_disk_type(backing),
                    "datastore": datastore_name,
                }
            )

        return disks

    def get_vms(self):
        result = []
        try:
            vm_list = self.get_all_objs(obj_type=[vim.VirtualMachine])
            total_vms = len(vm_list)
            skipped_templates = 0
            failed_vms = 0

            for vm in vm_list:
                vm_name = self._safe_str(getattr(vm, "name", "")) or "<unknown-vm>"
                vm_moid = self._safe_str(getattr(vm, "_moId", "")) or "<unknown-moid>"

                try:
                    is_template = bool(self._get_vm_prop(vm, ("config", "template")))
                    if is_template:
                        skipped_templates += 1
                        logger.info(f"get_vms skip template vm: {vm_name}[{vm_moid}]")
                        continue

                    vm_dict = {
                        "resource_id": vm_moid,
                        "inst_name": f"{vm_name}[{vm_moid}]",
                        "ip_addr": "",
                        "vmware_esxi": "",
                        "vmware_ds": "",
                        "cluster": "",
                        "os_name": "",
                        "vcpus": "",
                        "memory": "",
                        "annotation": "",
                        "uptime_seconds": "0",
                        "tools_version": "",
                        "tools_status": "",
                        "tools_running_status": "",
                        "last_boot": "",
                        "creation_date": "",
                        "last_backup": "",
                        "backup_policy": "",
                        "data_disks": "[]",
                        "power_state": self._safe_str(self._get_vm_prop(vm, ("summary", "runtime", "powerState"))),
                        "connection_state": self._safe_str(self._get_vm_prop(vm, ("runtime", "connectionState"))),
                        "is_template": "false",
                    }

                    vmnet = self._get_vm_prop(vm, ("guest", "net"))
                    if vmnet:
                        net_dict = {}
                        for device in vmnet:
                            mac_address = self._safe_str(getattr(device, "macAddress", "")) or "unknown"
                            net_dict[mac_address] = {"ipv4": [], "ipv6": []}
                            for ip_addr in getattr(device, "ipAddress", None) or []:
                                if "::" in ip_addr:
                                    net_dict[mac_address]["ipv6"].append(ip_addr)
                                else:
                                    net_dict[mac_address]["ipv4"].append(ip_addr)

                        for _vmnet in net_dict.values():
                            if _vmnet["ipv4"]:
                                vm_dict["ip_addr"] = _vmnet["ipv4"][0]
                                break

                        if not vm_dict["ip_addr"]:
                            for _vmnet in net_dict.values():
                                if _vmnet["ipv6"]:
                                    vm_dict["ip_addr"] = _vmnet["ipv6"][0]
                                    break

                    host = self._get_vm_prop(vm, ("summary", "runtime", "host"))
                    if host:
                        vm_dict["vmware_esxi"] = self._safe_str(getattr(host, "_moId", ""))
                        host_parent = getattr(host, "parent", None)
                        if isinstance(host_parent, vim.ClusterComputeResource):
                            vm_dict["cluster"] = self._safe_str(getattr(host_parent, "name", ""))

                    vm_dict["vmware_ds"] = ",".join(
                        self._safe_str(getattr(datastore, "_moId", ""))
                        for datastore in (getattr(vm, "datastore", None) or [])
                        if getattr(datastore, "_moId", None)
                    )
                    vm_dict["vcpus"] = self._get_vm_prop(vm, ("summary", "config", "numCpu")) or ""
                    vm_dict["os_name"] = self._safe_str(self._get_vm_prop(vm, ("summary", "config", "guestFullName")))
                    vm_dict["memory"] = self._get_vm_prop(vm, ("summary", "config", "memorySizeMB")) or ""

                    vm_dict["annotation"] = self._safe_str(self._get_vm_prop(vm, ("summary", "config", "annotation")))

                    uptime = self._get_vm_prop(vm, ("summary", "quickStats", "uptimeSeconds"))
                    # TODO(cardinality): uptime_seconds 是正式 CMDB 字段但每轮变化，当前作为
                    # vmware_vm_info 标签会产生新时序；待 VMware 配置采集迁出指标标签后治理。
                    try:
                        vm_dict["uptime_seconds"] = "0" if uptime in (None, "") else str(int(uptime))
                    except Exception:
                        vm_dict["uptime_seconds"] = "0"

                    vm_dict["tools_version"] = self._safe_str(self._get_vm_prop(vm, ("guest", "toolsVersion")))
                    vm_dict["tools_status"] = self._safe_str(self._get_vm_prop(vm, ("guest", "toolsStatus")))
                    vm_dict["tools_running_status"] = self._safe_str(self._get_vm_prop(vm, ("guest", "toolsRunningStatus")))
                    vm_dict["last_boot"] = self._dt_to_iso(self._get_vm_prop(vm, ("runtime", "bootTime")))
                    vm_dict["creation_date"] = self._dt_to_iso(self._get_vm_prop(vm, ("config", "createDate")))

                    custom_fields = self._get_custom_field_values(vm)
                    vm_dict["last_backup"] = self._safe_str(custom_fields.get(self.nb_last_backup_field, ""))
                    vm_dict["backup_policy"] = self._safe_str(custom_fields.get(self.nb_backup_policy_field, ""))

                    try:
                        disks = self._get_vm_disks(vm)
                        vm_dict["data_disks"] = json.dumps(disks, ensure_ascii=False, separators=(",", ":"))
                    except Exception as err:
                        logger.error(f"get_vms build disk detail error for {vm_name}[{vm_moid}]! {err}")

                    result.append(vm_dict)
                except Exception as err:
                    failed_vms += 1
                    logger.exception(f"get_vms skip vm due to error: {vm_name}[{vm_moid}] err={err}")

            logger.info(
                f"get_vms summary: total={total_vms}, collected={len(result)}, " f"skipped_templates={skipped_templates}, failed={failed_vms}"
            )

        except Exception as err:
            logger.error(f"get_vms error! {err}")

        return result

    def get_datastore(self):
        result = []
        cluster_list = self.content.viewManager.CreateContainerView(self.content.rootFolder, [vim.ComputeResource], True).view
        for cluster in cluster_list:
            result.append({"name": cluster.name, "moid": cluster._moId})
        return result

    def get_datacenters_and_datastore(self):
        datastore_list = []
        datacenters_list = []
        try:
            container = self.get_all_objs(obj_type=[vim.Datacenter])
            for datacenter in container:
                datacenter_dict = {
                    "moid": datacenter._moId,
                    "name": datacenter.name,
                    "vc": {
                        "name": self.content.about.name,
                        "version": self.content.about.version,
                    },
                }
                for datastore in datacenter.datastore:
                    datastore_list.append(
                        {
                            "resource_id": datastore._moId,
                            "ds_url": datastore.summary.url,
                            # "inst_name": datastore.summary.name,
                            "inst_name": f"{datastore.summary.name}[{datastore._moId}]",
                            "system_type": datastore.summary.type,
                            "storage": datastore.summary.capacity // 1024 // 1024 // 1024,
                            "vmware_esxi": ",".join(host.key._moId for host in datastore.summary.datastore.host),
                        }
                    )
                datacenters_list.append(datacenter_dict)
        except Exception as err:
            logger.error(f"get_datacenters_and_datastore error! {err}")

        return datacenters_list, datastore_list

    def service(self):
        vc_name = self.content.about.name
        vc_version = self.content.about.version
        datacenters, datastore = self.get_datacenters_and_datastore()
        vm_list = self.get_vms()
        esxi = self.get_hosts()

        result = {
            "vmware_vc": [{"vc_version": vc_version, "inst_name": vc_name}],
            "vmware_ds": datastore,
            "vmware_vm": vm_list,
            "vmware_esxi": esxi,
        }

        return result

    def disconnect_vc(self):
        try:
            if self.si:
                Disconnect(self.si)
        except Exception:
            logger.error(f"disconnect_vc error! {self.si}")
            pass

    @timer(logger=logger)
    async def list_all_resources(self):
        return await asyncio.to_thread(self._list_all_resources_sync)

    def _list_all_resources_sync(self):
        try:
            self.connect_vc()
            result = self.service()
            inst_data = {"result": result, "success": True}
        except Exception as err:
            logger.exception(
                "event=vmware_collect_failed host=%s task_id=%s failed_stage=%s error_type=%s",
                self.host,
                self.collection_task_id,
                "list_all_resources",
                type(err).__name__,
            )
            error = str(err)
            error = error.replace("=", "-").replace("\n", " ")
            inst_data = {"result": {"cmdb_collect_error": error}, "success": False}
        finally:
            self.disconnect_vc()

        return inst_data
