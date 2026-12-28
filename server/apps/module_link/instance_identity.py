"""模块联动使用的 CMDB 业务标识与过渡期查找别名。图写入逻辑由 CMDB 维护。"""

from uuid import UUID

from apps.core.exceptions.base_app_exception import BaseAppException


def normalize_inst_uuid(value: object) -> str:
    """校验并规范为小写、带连字符的 UUIDv4 字符串。"""
    try:
        parsed = UUID(str(value))
    except (TypeError, ValueError, AttributeError) as exc:
        raise BaseAppException("inst_uuid 必须是 UUIDv4") from exc
    if parsed.version != 4:
        raise BaseAppException("inst_uuid 必须是 UUIDv4")
    return str(parsed)


def optional_inst_uuid(value: object) -> str | None:
    """合法 UUIDv4 则返回规范字符串，否则 None。"""
    if value in (None, ""):
        return None
    try:
        return normalize_inst_uuid(value)
    except BaseAppException:
        return None


def optional_graph_id(value: object) -> str | None:
    """图内部数字 ID 的字符串形式；非纯数字返回 None。"""
    if value in (None, ""):
        return None
    text = str(value).strip()
    if not text.isdigit():
        return None
    return str(int(text))


def cmdb_link_identity(instance: dict | None) -> tuple[str | None, list[str]]:
    """跨 app 业务键 + 过渡期查找别名（UUID 优先，其次图 _id）。"""
    if not isinstance(instance, dict):
        return None, []
    inst_uuid = optional_inst_uuid(instance.get("inst_uuid"))
    aliases: list[str] = []
    if inst_uuid:
        aliases.append(inst_uuid)
    graph_id = optional_graph_id(instance.get("_id") if instance.get("_id") is not None else instance.get("inst_id"))
    if graph_id and graph_id not in aliases:
        aliases.append(graph_id)
    return inst_uuid, aliases


def collect_cmdb_id_candidates(*values: object) -> list[str]:
    """去重后的 cmdb_id 查找候选（UUID / 旧数字）。"""
    candidates = {}
    for value in values:
        if isinstance(value, (list, tuple, set)):
            candidates.update(dict.fromkeys(collect_cmdb_id_candidates(*value)))
        elif value not in (None, "") and (text := str(value).strip()):
            candidates[text] = None
    return list(candidates)


def expand_cmdb_id_lookup_candidates(cmdb_id: object, extra_aliases: object = None) -> list[str]:
    """把 UUID 与图 _id 互查，便于监控/节点命中尚未回填的行。"""
    candidates = collect_cmdb_id_candidates(cmdb_id, extra_aliases)
    inst_uuid = optional_inst_uuid(cmdb_id)
    graph_id = optional_graph_id(cmdb_id)
    try:
        from apps.cmdb.services.instance import InstanceManage

        entity = None
        if inst_uuid:
            entity = InstanceManage.query_entity_by_uuid(inst_uuid)
        elif graph_id:
            entity = InstanceManage.query_entity_by_id(int(graph_id))
        _, aliases = cmdb_link_identity(entity)
        return list(dict.fromkeys([*candidates, *aliases]))
    except Exception:
        return candidates
