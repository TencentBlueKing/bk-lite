# -- coding: utf-8 --
# @File: physcial_server_info.py.py
# @Time: 2025/12/25 11:14
# @Author: windyzhao
import asyncio
import json
from typing import Any, Dict

from plugins.inputs.physcial_server.redfish_info import PhyscialServerRedfishInfo
from plugins.inputs.physcial_server.server_info_parse import parse_server_info
from plugins.script_executor import SSHPlugin
from sanic.log import logger


class PhyscialServerProtocolInfo:
    """物理服务器带外协议入口；旧任务默认走 IPMI。"""

    def __init__(self, kwargs, *, transport=None):
        protocol = str(kwargs.get("collection_protocol") or "ipmi").strip().lower()
        if protocol == "redfish":
            self.collector = PhyscialServerRedfishInfo(kwargs, transport=transport)
        elif protocol == "ipmi":
            self.collector = PhyscialServerIPMIInfo(kwargs)
        else:
            raise ValueError("physical server protocol must be ipmi or redfish")

    async def list_all_resources(self):
        return await self.collector.list_all_resources()

    async def probe(self):
        probe = getattr(self.collector, "probe", None)
        if probe is None:
            from core.collection.contracts import AccessProbeResult, AccessProbeStatus

            return AccessProbeResult(status=AccessProbeStatus.NOT_SUPPORTED)
        return await probe()


class PhyscialServerInfo(SSHPlugin):
    async def list_all_resources(self, need_raw=False):
        """
        Convert collected data to a standard format.
        """
        model_id = self.model_id or "physcial_server"
        try:
            data = await super().list_all_resources(need_raw=True)
            if "===" in data.get("result", ""):
                parsed_data = parse_server_info(data.get("result", ""))
                self_device = self.host
                disk_info = parsed_data.pop("disk")
                mem_info = parsed_data.pop("memory")
                nic_info = parsed_data.pop("nic")
                gpu_info = parsed_data.pop("gpu")
                return_data = {
                    model_id: [parsed_data],
                    "disk": [{**i, "self_device": self_device} for i in disk_info],
                    "memory": [{**i, "self_device": self_device} for i in mem_info],
                    "nic": [{**i, "self_device": self_device} for i in nic_info],
                    "gpu": [{**i, "self_device": self_device} for i in gpu_info],
                }
                result = {"success": True, "result": return_data}
            else:
                result = {"success": True, "result": {model_id: [{}]}}
        except Exception as err:
            logger.exception(
                "event=physcial_server_collect_failed host=%s model_id=%s task_id=%s failed_stage=%s error_type=%s",
                self.host,
                self.model_id,
                self.collection_task_id,
                "list_all_resources",
                type(err).__name__,
            )
            result = {"result": {"cmdb_collect_error": str(err)}, "success": False}
        return result


_IPMI_PRIVILEGE_LEVELS = {
    "callback": 1,
    "user": 2,
    "operator": 3,
    "administrator": 4,
}


def _normalize_ipmi_privilege(value):
    """CMDB 下发 callback/user/operator/administrator，pyghmi 只接受整数级别。"""
    if value in (None, ""):
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip().lower()
    if text.isdigit():
        return int(text)
    return _IPMI_PRIVILEGE_LEVELS.get(text)


def _open_ipmi_command(host, username, password, port, privilege):
    from pyghmi.ipmi.command import Command

    # pyghmi 默认 keepalive 会把会话留在进程里。长驻 Stargazer 上第二次探测会卡住。
    return Command(
        bmc=host,
        userid=username,
        password=password,
        port=port,
        privlevel=privilege,
        keepalive=False,
    )


def _ipmi_text(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return "" if value is None else str(value)


def _logout_ipmi_session(session):
    logout = getattr(session, "logout", None)
    if not callable(logout):
        return
    try:
        logout()
    except Exception as error:  # noqa: BLE001
        logger.debug("event=ipmi_logout_failed error_type=%s", type(error).__name__)
        return


def _close_ipmi_command(command, host, username, password, port):
    session = getattr(command, "ipmi_session", None) if command is not None else None
    if session is not None:
        _logout_ipmi_session(session)
    # pyghmi 登录失败时 Command() 直接抛错，broken session 会留在 initting_sessions。
    # 键里的 userid/password 仍是原始字符串，_mark_broken 用 utf-8 bytes 删不掉。
    try:
        from pyghmi.ipmi.private.session import Session

        for key, leftover in list(Session.initting_sessions.items()):
            bmc, userid, sess_password, sess_port, _kg = key
            same_target = (
                _ipmi_text(bmc) == _ipmi_text(host)
                and _ipmi_text(userid) == _ipmi_text(username)
                and _ipmi_text(sess_password) == _ipmi_text(password)
                and int(sess_port or 623) == int(port or 623)
            )
            if leftover is session or same_target:
                if leftover is not session:
                    _logout_ipmi_session(leftover)
                Session.initting_sessions.pop(key, None)
    except Exception as error:  # noqa: BLE001
        logger.debug("event=ipmi_session_cleanup_failed error_type=%s", type(error).__name__)
        return


class PhyscialServerIPMIInfo:
    def __init__(self, kwargs):
        self.host = kwargs.get("host", "")
        self.port = int(kwargs.get("port", 623))
        self.username = kwargs.get("username", kwargs.get("user", ""))
        self.password = kwargs.get("password", "")
        self.privilege = _normalize_ipmi_privilege(kwargs.get("privilege"))
        self.model_id = kwargs.get("model_id", "physcial_server")

    async def probe(self):
        return await asyncio.to_thread(self._probe_sync)

    def _probe_sync(self):
        from core.collection.contracts import AccessProbeResult, AccessProbeStatus

        command = None
        try:
            command = _open_ipmi_command(self.host, self.username, self.password, self.port, self.privilege)
            command.get_power()
            return AccessProbeResult(status=AccessProbeStatus.READY)
        except ImportError:
            return AccessProbeResult(status=AccessProbeStatus.SERVICE_UNAVAILABLE, error_code="service_unavailable")
        except Exception as error:  # noqa: BLE001
            text = str(error).lower()
            # pyghmi 在管理口无响应时抛出 IpmiException，消息经常是 None。
            if text in {"", "none"} or "timeout" in text or "timed out" in text:
                return AccessProbeResult(status=AccessProbeStatus.NO_RESPONSE, error_code="protocol_probe_no_response")
            if "authentication" in text or "credential" in text or "unauthorized" in text or "password" in text:
                return AccessProbeResult(status=AccessProbeStatus.AUTH_FAILED, error_code="authentication_failed")
            if "privilege" in text or "permission" in text:
                return AccessProbeResult(status=AccessProbeStatus.CAPABILITY_DENIED, error_code="capability_denied")
            if "connection refused" in text or "unreachable" in text or "no route" in text:
                return AccessProbeResult(status=AccessProbeStatus.TARGET_UNREACHABLE, error_code="target_unreachable")
            return AccessProbeResult(status=AccessProbeStatus.SERVICE_UNAVAILABLE, error_code="service_unavailable")
        finally:
            _close_ipmi_command(command, self.host, self.username, self.password, self.port)

    async def list_all_resources(self):
        return await asyncio.to_thread(self._list_all_resources_sync)

    def _list_all_resources_sync(self):
        command = None
        try:
            try:
                command = _open_ipmi_command(self.host, self.username, self.password, self.port, self.privilege)
            except ImportError as exc:
                raise RuntimeError("pyghmi is required for physcial_server IPMI collection") from exc

            # 这里只做带外 identity / FRU 风格数据采集，不尝试补齐 SSH 路径负责的 disk/memory/nic/gpu。
            inventory = dict(command.get_inventory())
            system_info = inventory.get("System", {}) or {}

            result_data = {
                # 返回字段直接对齐 physcial_server IPMI 白名单，便于后续 formatter 做最小映射。
                "ip_addr": self.host,
                "port": self.port,
                "serial_number": first_value(system_info, "Serial Number"),
                "model": first_value(system_info, "Model", "Product name"),
                "brand": first_value(system_info, "Manufacturer"),
                "asset_code": first_value(system_info, "Asset Number"),
                "board_vendor": first_value(system_info, "Board manufacturer"),
                "board_model": first_value(system_info, "Board model", "Board product name"),
                "board_serial": first_value(system_info, "Board serial number"),
                "raw_payload": json.dumps(system_info, ensure_ascii=False),
            }
            return {
                "success": True,
                "result": {
                    self.model_id: [result_data],
                },
            }
        except Exception as err:  # noqa: BLE001
            logger.error(f"{self.__class__.__name__} main error! {err}")
            return {"result": {"cmdb_collect_error": str(err)}, "success": False}
        finally:
            _close_ipmi_command(command, self.host, self.username, self.password, self.port)


def first_value(data: Dict[str, Any], *keys: str):
    """按候选字段顺序取第一个非空值，用于兼容不同厂商 FRU/inventory 返回的字段名差异。"""
    for key in keys:
        value = data.get(key)
        if value not in (None, ""):
            return value
    return ""
