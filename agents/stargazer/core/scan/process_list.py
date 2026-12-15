from __future__ import annotations

import asyncio
import json
from typing import Any, Mapping, Sequence

from core.logger import logger

_LINUX_PS = "ps -eo args --no-headers"
_WINDOWS_PS = "wmic process get CommandLine"
_AGENT_CREDENTIAL_ID = "agent"
# 与 NodeService.NODE_LIST_PAGE_SIZE_MAX 的默认值一致。超过这个数，get_nodes_by_ips 会直接拒绝。
NODE_LOOKUP_BATCH_SIZE = 500


class ScanNodeLookupError(Exception):
    """按 IP 查询已纳管节点失败。不能当成「网段里没有 Agent」。"""


def _ssh_item(host_login: Mapping[str, Any] | None) -> dict[str, Any] | None:
    pool = (host_login or {}).get("pool") if isinstance(host_login, Mapping) else None
    for item in pool or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("credential_id") or "").strip() == _AGENT_CREDENTIAL_ID:
            continue
        if item.get("credential_source") == "agent":
            continue
        if item.get("password") or item.get("private_key") or item.get("key") or item.get("key_filename"):
            return dict(item)
    return None


def _cloud_region_id(host_login: Mapping[str, Any] | None) -> Any:
    cloud_region = (host_login or {}).get("cloud_region") if isinstance(host_login, Mapping) else None
    if isinstance(cloud_region, dict):
        return cloud_region.get("id")
    return cloud_region


def _execution_id(host_login: Mapping[str, Any] | None) -> Any:
    if not isinstance(host_login, Mapping):
        return None
    value = host_login.get("execution_id")
    if value in (None, ""):
        value = host_login.get("collect_task_id")
    return value


def _access_point_id(access_point: Sequence[Any] | None) -> str:
    for item in access_point or []:
        if not isinstance(item, dict):
            continue
        value = str(item.get("id") or item.get("node_id") or "").strip()
        if value:
            return value
    return ""


def _lines_from_output(raw: Any) -> list[str]:
    if isinstance(raw, dict):
        raw = raw.get("stdout") or raw.get("output") or raw.get("result") or ""
    return [line.strip() for line in str(raw or "").splitlines() if line.strip()]


def _ssh_exec_params(host: str, item: dict[str, Any], command: str) -> dict[str, Any]:
    try:
        port = int(item.get("port") or 22)
    except (TypeError, ValueError):
        port = 22
    username = str(item.get("username") or item.get("user") or "root")
    params: dict[str, Any] = {
        "command": command,
        "execute_timeout": 15,
        "host": host,
        "user": username,
        "username": username,
        "port": port if port > 0 else 22,
        "connection_test": True,
    }
    if item.get("password"):
        params["password"] = item.get("password")
    private_key = item.get("private_key") or item.get("key")
    if private_key:
        params["private_key"] = private_key
    if item.get("passphrase"):
        params["passphrase"] = item.get("passphrase")
    return params


def _ordered_hosts(hosts: Sequence[str] | None) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for host in hosts or []:
        value = str(host or "").strip()
        if not value or value in seen:
            continue
        seen.add(value)
        ordered.append(value)
    return ordered


async def load_agent_nodes(
    hosts: Sequence[str],
    host_login: Mapping[str, Any] | None = None,
) -> dict[str, Mapping[str, Any]]:
    """按 IP + 云区域查出已纳管 Agent，返回 IP 到节点的映射。

    单次查询不超过 NODE_LOOKUP_BATCH_SIZE。任一批失败都抛出 ScanNodeLookupError。
    纯 SSH、没有节点目录的地址不在这里扩。
    """
    ordered = _ordered_hosts(hosts)
    execution_id = _execution_id(host_login)
    if not ordered or execution_id in (None, ""):
        return {}
    from service.node_info_loader import load_node_infos

    cloud_region_id = _cloud_region_id(host_login)
    matched: dict[str, Mapping[str, Any]] = {}
    wanted = set(ordered)
    for start in range(0, len(ordered), NODE_LOOKUP_BATCH_SIZE):
        chunk = ordered[start : start + NODE_LOOKUP_BATCH_SIZE]
        try:
            nodes = await load_node_infos(
                chunk,
                collect_task_id=execution_id,
                cloud_region_id=cloud_region_id,
            )
        except Exception as exc:
            logger.warning(
                "event=scan_login_hosts_lookup_failed execution_id=%s failed_stage=node_lookup error_type=%s host_count=%s",
                execution_id,
                type(exc).__name__,
                len(ordered),
            )
            raise ScanNodeLookupError(type(exc).__name__) from exc
        for node in nodes or []:
            if not isinstance(node, Mapping):
                continue
            ip = str(node.get("ip") or "").strip()
            if ip in wanted and str(node.get("id") or "").strip():
                matched[ip] = node
    return {host: matched[host] for host in ordered if host in matched}


async def login_capable_hosts(
    hosts: Sequence[str],
    host_login: Mapping[str, Any] | None = None,
) -> list[str]:
    """网段里不依赖端口命中、也能登录的地址。"""
    return list(await load_agent_nodes(hosts, host_login))


async def list_scan_processes(
    host: str,
    host_login: Mapping[str, Any] | None = None,
    access_point: Sequence[Any] | None = None,
    node: Mapping[str, Any] | None = None,
) -> list[str]:
    """每主机列一次进程。已纳管节点走 Agent local.execute；否则再走接入点 SSH。"""
    if node is not None or _execution_id(host_login) not in (None, ""):
        lines = await _list_processes_agent(host, host_login, node=node)
        if lines:
            return lines
    item = _ssh_item(host_login)
    if item is None:
        return []
    node_id = _access_point_id(access_point)
    if node_id:
        return await _list_processes_ssh_nats(host, item, node_id)
    return await asyncio.to_thread(_list_processes_ssh, host, item)


def _list_processes_ssh(host: str, item: dict[str, Any]) -> list[str]:
    from core.infra.ssh_client import SSHClient

    try:
        port = int(item.get("port") or 22)
    except (TypeError, ValueError):
        port = 22
    client = SSHClient(timeout=int(item.get("timeout") or 15))
    try:
        client.connect(
            host=host,
            username=str(item.get("username") or item.get("user") or "root"),
            password=item.get("password") or None,
            port=port if port > 0 else 22,
            key_filename=item.get("key_filename") or None,
        )
        result = client.execute_command(_LINUX_PS, timeout=15)
        if result.exit_status != 0 or not str(result.stdout or "").strip():
            result = client.execute_command(_WINDOWS_PS, timeout=15)
        return _lines_from_output(result.stdout)
    except Exception as exc:
        logger.debug(
            "event=scan_process_ssh_failed host=%s failed_stage=ssh_ps error_type=%s",
            host,
            type(exc).__name__,
        )
        return []
    finally:
        client.close()


async def _list_processes_ssh_nats(host: str, item: dict[str, Any], node_id: str) -> list[str]:
    from core.infra.nats_utils import nats_request

    for command in (_LINUX_PS, _WINDOWS_PS):
        try:
            payload = json.dumps({"args": [_ssh_exec_params(host, item, command)], "kwargs": {}}).encode()
            response = await nats_request(f"ssh.execute.{node_id}", payload, timeout=20)
        except Exception as exc:
            logger.debug(
                "event=scan_process_ssh_nats_failed host=%s failed_stage=ssh_execute error_type=%s",
                host,
                type(exc).__name__,
            )
            return []
        if not isinstance(response, Mapping) or not response.get("success"):
            continue
        lines = _lines_from_output(response.get("result"))
        if lines:
            return lines
    return []


async def _list_processes_agent(
    host: str,
    host_login: Mapping[str, Any] | None,
    node: Mapping[str, Any] | None = None,
) -> list[str]:
    if node is None:
        collect_task_id = _execution_id(host_login)
        if collect_task_id in (None, ""):
            return []
        try:
            from service.node_info_loader import load_node_infos

            nodes = await load_node_infos(
                [host],
                collect_task_id=collect_task_id,
                cloud_region_id=_cloud_region_id(host_login),
            )
        except Exception as exc:
            logger.debug(
                "event=scan_process_agent_lookup_failed host=%s failed_stage=node_lookup error_type=%s",
                host,
                type(exc).__name__,
            )
            return []
        node = _node_for_host(nodes, host)
    if node is None:
        return []
    os_name = str(node.get("operating_system") or "").lower()
    if "win" in os_name:
        return []
    node_id = str(node.get("id") or "").strip()
    if not node_id:
        return []
    try:
        from core.infra.nats_utils import nats_request

        payload = json.dumps({"args": [{"command": _LINUX_PS, "execute_timeout": 15, "shell": "sh"}], "kwargs": {}}).encode()
        response = await nats_request(f"local.execute.{node_id}", payload, timeout=20)
    except Exception as exc:
        logger.debug(
            "event=scan_process_agent_exec_failed host=%s failed_stage=local_execute error_type=%s",
            host,
            type(exc).__name__,
        )
        return []
    if not isinstance(response, Mapping) or not response.get("success"):
        return []
    return _lines_from_output(response.get("result"))


def _node_for_host(nodes, host: str) -> Mapping[str, Any] | None:
    wanted = str(host or "").strip()
    for node in nodes or []:
        if not isinstance(node, Mapping):
            continue
        if str(node.get("ip") or "").strip() == wanted:
            return node
    for node in nodes or []:
        if isinstance(node, Mapping):
            return node
    return None
