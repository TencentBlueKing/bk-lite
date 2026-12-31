"""Node identity: which IP a node is managed by, and (cloud_region_id, ip) uniqueness.

No database unique constraint is added. Historical duplicate rows are left
untouched; a later create for the same cloud region + IP is still blocked.
"""

import ipaddress
from collections import defaultdict

from django.db.models import QuerySet

from apps.core.exceptions.base_app_exception import ValidationAppException
from apps.core.logger import node_logger as logger
from apps.node_mgmt.constants.controller import ControllerConstants
from apps.node_mgmt.constants.database import CloudRegionConstants
from apps.node_mgmt.constants.installer import InstallerConstants
from apps.node_mgmt.models.installer import ControllerManualInstallHost, ControllerTaskNode
from apps.node_mgmt.models.sidecar import Node


def normalize_node_ip(ip) -> str:
    if ip is None:
        return ""
    return str(ip).strip()


def cloud_ip_already_exists_message(ip: str) -> str:
    return f"IP {ip} already exists in this cloud region"


def duplicate_ip_in_batch_message(ip: str) -> str:
    return f"IP {ip} is duplicated in this request"


def default_cloud_region_id(cloud_region_id) -> int:
    if cloud_region_id in (None, ""):
        return CloudRegionConstants.DEFAULT_CLOUD_REGION_ID
    return int(cloud_region_id)


def nodes_for_cloud_ip(cloud_region_id, ip, *, lock: bool = False) -> list[Node]:
    ip_value = normalize_node_ip(ip)
    if not ip_value:
        return []
    qs: QuerySet = Node.objects.filter(
        cloud_region_id=default_cloud_region_id(cloud_region_id),
        ip=ip_value,
    ).order_by("id")
    if lock:
        qs = qs.select_for_update()
    return list(qs)


def first_duplicate_ip(ips) -> str | None:
    seen: set[str] = set()
    for ip in ips:
        value = normalize_node_ip(ip)
        if not value:
            continue
        if value in seen:
            return value
        seen.add(value)
    return None


def assert_unique_ips_in_batch(nodes) -> None:
    duplicate = first_duplicate_ip(node.get("ip") for node in nodes)
    if duplicate:
        raise ValidationAppException(duplicate_ip_in_batch_message(duplicate))


def _nodes_by_ip(cloud_region_id, ips) -> dict[str, list[Node]]:
    normalized = [normalize_node_ip(ip) for ip in ips]
    normalized = [ip for ip in normalized if ip]
    grouped: dict[str, list[Node]] = defaultdict(list)
    if not normalized:
        return grouped
    for node in Node.objects.filter(
        cloud_region_id=default_cloud_region_id(cloud_region_id),
        ip__in=normalized,
    ).order_by("id"):
        grouped[node.ip].append(node)
    return grouped


def assert_cloud_ip_available(cloud_region_id, ip, *, lock: bool = False) -> None:
    matches = nodes_for_cloud_ip(cloud_region_id, ip, lock=lock)
    if matches:
        raise ValidationAppException(cloud_ip_already_exists_message(normalize_node_ip(ip)))


def assert_cloud_ips_available(cloud_region_id, nodes: list[dict]) -> None:
    """Reject batch-duplicate IPs and IPs already occupied in this cloud region."""
    assert_unique_ips_in_batch(nodes)
    grouped = _nodes_by_ip(cloud_region_id, (node.get("ip") for node in nodes))
    for node in nodes:
        ip = normalize_node_ip(node.get("ip"))
        if ip and grouped.get(ip):
            raise ValidationAppException(cloud_ip_already_exists_message(ip))


def resolve_node_ip(node_id: str, reported_ip: str, registered: Node | None) -> str:
    """Return the IP this node must be stored with.

    `registered` is the current Node row, or None when the node has not registered.
    It has no default: omitting it would treat a registered host as new and undo the freeze.

    Reads only. The caller persists the result.
    """
    reported = str(reported_ip or "").strip()

    if registered is None:
        typed_ip = _typed_install_ip(node_id)
        if typed_ip and typed_ip != reported:
            logger.info(
                "Use install target IP for new node %s reported_ip=%s install_ip=%s",
                node_id,
                reported,
                typed_ip,
            )
        return typed_ip or reported

    if registered.node_type == ControllerConstants.NODE_TYPE_CONTAINER:
        return _move_if_free(registered, reported, reported, "container_report")

    typed_ip = _typed_install_ip(node_id)
    if typed_ip:
        return _move_if_free(registered, typed_ip, reported, "install_target")
    return str(registered.ip or "") or reported


def _typed_install_ip(node_id: str) -> str:
    """IP the user typed when installing this node, or "" if no usable record exists.

    The only place that knows which tables hold a typed IP.
    A new install method that does not pre-create its Node must be added here.

    Manual is read first. It is the indexed lookup, and it is also the newer fact:
    a remote install always mints a fresh node id, so a manual record naming an
    existing node was submitted after that node was created.
    """
    manual_ip = ControllerManualInstallHost.objects.filter(node_id=node_id).order_by("-id").values_list("ip", flat=True).first()
    typed_ip = _usable_management_ip(manual_ip)
    if typed_ip:
        return typed_ip

    task_node = (
        ControllerTaskNode.objects.filter(
            **{f"result__{InstallerConstants.INSTALL_NODE_ID_KEY}": node_id},
            task__type="install",
        )
        .exclude(ip="")
        .order_by("-id")
        .first()
    )
    if not task_node:
        return ""
    return _usable_management_ip(task_node.ip)


def _move_if_free(registered: Node, candidate_ip: str, reported_ip: str, reason: str) -> str:
    """Return `candidate_ip`, or the stored IP when candidate is empty, equal, or held by another node."""
    existing_ip = str(registered.ip or "")
    if not candidate_ip or candidate_ip == existing_ip:
        return existing_ip or candidate_ip
    cloud_region_id = registered.cloud_region_id
    if cloud_region_id not in (None, "") and any(match.id != registered.id for match in nodes_for_cloud_ip(cloud_region_id, candidate_ip)):
        logger.warning(
            "Skip %s IP update for node %s because IP is taken",
            reason,
            registered.id,
        )
        return existing_ip
    logger.info(
        "Update node %s IP via %s reported_ip=%s identity_ip=%s",
        registered.id,
        reason,
        reported_ip,
        candidate_ip,
    )
    return candidate_ip


def _usable_management_ip(raw_ip: str) -> str:
    candidate = str(raw_ip or "").strip()
    if not candidate:
        return ""
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError:
        return ""
    if address.is_link_local or address.is_loopback or address.is_unspecified:
        return ""
    return candidate
