import hashlib

from apps.node_mgmt.constants.controller import ControllerConstants

HEARTBEAT_INTERVAL_BASE_SECONDS = ControllerConstants.DEFAULT_UPDATE_INTERVAL
HEARTBEAT_INTERVAL_SPREAD_SECONDS = 10


def heartbeat_interval_for(node_id) -> int:
    """由节点 id 得到稳定的心跳间隔，范围是 30 到 39 秒。"""
    digest = hashlib.sha256(str(node_id).encode("utf-8")).digest()
    offset = int.from_bytes(digest[:2], "big") % HEARTBEAT_INTERVAL_SPREAD_SECONDS
    return HEARTBEAT_INTERVAL_BASE_SECONDS + offset
