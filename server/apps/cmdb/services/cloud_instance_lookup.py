"""在授权组织内唯一匹配云资源。"""

from apps.cmdb.constants.constants import INSTANCE
from apps.cmdb.graph.drivers.graph_client import GraphClient

_LOOKUP_LIMIT = 5


def lookup_cloud_instance(model_id, resource_id, organization_ids):
    """按模型属性 resource_id 在指定组织里找实例。

    返回 (inst_uuid 或 None, outcome)。零条、多条或无法证明唯一时不返回 UUID。
    """
    if not model_id or not resource_id or not organization_ids:
        return None, "empty"
    wanted = {str(item) for item in organization_ids if item is not None and str(item) != ""}
    permission = {item: [] for item in organization_ids if item is not None and str(item) != ""}
    with GraphClient() as client:
        result = client.query_entity(
            INSTANCE,
            [
                {"field": "model_id", "type": "str=", "value": model_id},
                {"field": "resource_id", "type": "str=", "value": resource_id},
            ],
            format_permission_dict=permission,
            page={"skip": 0, "limit": _LOOKUP_LIMIT},
            include_count=True,
            fields=["inst_uuid", "organization", "resource_id"],
        )
    if isinstance(result, tuple):
        rows = result[0] or []
        count = result[1] if len(result) > 1 and isinstance(result[1], int) else len(rows)
    else:
        rows = result or []
        count = len(rows)
    matched = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        organization = row.get("organization")
        if isinstance(organization, (list, tuple, set)):
            orgs = {str(item) for item in organization}
        elif organization is None:
            orgs = set()
        else:
            orgs = {str(organization)}
        if wanted.intersection(orgs) and row.get("inst_uuid"):
            matched.append(str(row["inst_uuid"]))
    if count > len(rows):
        return None, "ambiguous"
    if len(matched) == 1:
        return matched[0], "matched"
    if not matched:
        return None, "empty"
    return None, "ambiguous"
