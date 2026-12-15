# -- coding: utf-8 --
"""应用拓扑展示带配置服务（按组织 team 维护）。

首次访问某组织时惰性生成内置默认带（service/host/appService/infrastructure），
之后可改名/改色/调序/新增自定义带；内置带不可删除。system 根与 none 由代码固定。
"""

from django.db import transaction
from nanoid import generate

from apps.cmdb.models.app_topo_layer import CmdbAppTopoLayer
from apps.cmdb.services.app_topo_layer import APP_TOPO_LAYER_SYSTEM
from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.logger import cmdb_logger as logger

DEFAULT_BANDS = [
    {"layer_id": "service", "name": "服务层", "color": "#1677ff"},
    {"layer_id": "host", "name": "主机层", "color": "#52c41a"},
    {"layer_id": "appService", "name": "应用服务层", "color": "#faad14"},
    {"layer_id": "infrastructure", "name": "基础设施层", "color": "#8c8c8c"},
]

RESERVED_LAYER_IDS = frozenset({APP_TOPO_LAYER_SYSTEM, "none"})


def _serialize(row: CmdbAppTopoLayer) -> dict:
    return {
        "layer_id": row.layer_id,
        "name": row.name,
        "color": row.color,
        "order": row.order,
        "is_builtin": row.is_builtin,
    }


def _team_rows(team_id: int) -> list[CmdbAppTopoLayer]:
    rows = CmdbAppTopoLayer.objects.all()
    return [row for row in rows if any(str(team_id) == str(t) for t in (row.team or []))]


def ensure_team_layers(team_id: int, operator: str = "system") -> list[CmdbAppTopoLayer]:
    """惰性生成组织默认带（幂等）。"""
    if team_id in (None, ""):
        raise BaseAppException("缺少 current_team 参数")
    rows = _team_rows(team_id)
    if rows:
        return sorted(rows, key=lambda r: (r.order, r.id))
    with transaction.atomic():
        # 双检，避免并发重复生成
        if _team_rows(team_id):
            return sorted(_team_rows(team_id), key=lambda r: (r.order, r.id))
        created = []
        for idx, band in enumerate(DEFAULT_BANDS):
            created.append(
                CmdbAppTopoLayer(
                    layer_id=band["layer_id"],
                    team=[team_id],
                    name=band["name"],
                    color=band["color"],
                    order=idx,
                    is_builtin=True,
                    created_by=operator,
                    updated_by=operator,
                )
            )
        CmdbAppTopoLayer.objects.bulk_create(created)
    logger.info(f"[AppTopoLayer] ensure_team_layers team={team_id} created={len(DEFAULT_BANDS)}")
    return sorted(_team_rows(team_id), key=lambda r: (r.order, r.id))


def list_layers(team_id: int) -> list[dict]:
    return [_serialize(row) for row in ensure_team_layers(team_id)]


def _find(team_id: int, layer_id: str) -> CmdbAppTopoLayer | None:
    for row in _team_rows(team_id):
        if row.layer_id == layer_id:
            return row
    return None


def _next_order(team_id: int) -> int:
    rows = _team_rows(team_id)
    return (max((r.order for r in rows), default=-1)) + 1


def create_layer(team_id: int, payload: dict, operator: str) -> dict:
    name = (payload.get("name") or "").strip()
    if not name:
        raise BaseAppException("层名称不能为空")
    color = (payload.get("color") or "").strip()
    rows = _team_rows(team_id)
    layer_id = f"layer_{generate(size=10)}"
    while any(r.layer_id == layer_id for r in rows):
        layer_id = f"layer_{generate(size=10)}"
    row = CmdbAppTopoLayer.objects.create(
        layer_id=layer_id,
        team=[team_id],
        name=name,
        color=color,
        order=_next_order(team_id),
        is_builtin=False,
        created_by=operator,
        updated_by=operator,
    )
    logger.info(f"[AppTopoLayer] create team={team_id} layer_id={layer_id} operator={operator}")
    return _serialize(row)


def update_layer(team_id: int, layer_id: str, payload: dict, operator: str) -> dict:
    row = _find(team_id, layer_id)
    if not row:
        raise BaseAppException("拓扑层不存在")
    update_fields = ["updated_at", "updated_by"]
    row.updated_by = operator
    if "name" in payload:
        name = (payload["name"] or "").strip()
        if not name:
            raise BaseAppException("层名称不能为空")
        row.name = name
        update_fields.append("name")
    if "color" in payload:
        row.color = (payload["color"] or "").strip()
        update_fields.append("color")
    if "order" in payload:
        row.order = int(payload["order"])
        update_fields.append("order")
    row.save(update_fields=update_fields)
    logger.info(f"[AppTopoLayer] update team={team_id} layer_id={layer_id} operator={operator}")
    return _serialize(row)


def delete_layer(team_id: int, layer_id: str, operator: str) -> None:
    row = _find(team_id, layer_id)
    if not row:
        raise BaseAppException("拓扑层不存在")
    if row.is_builtin:
        raise BaseAppException("内置默认层不可删除，可改名或调整顺序")
    row.delete()
    logger.info(f"[AppTopoLayer] delete team={team_id} layer_id={layer_id} operator={operator}")


def reorder_layers(team_id: int, ordered_ids: list, operator: str) -> list[dict]:
    if not isinstance(ordered_ids, list) or not ordered_ids:
        raise BaseAppException("ordered_ids 必须是非空数组")
    rows = {row.layer_id: row for row in _team_rows(team_id)}
    unknown = [lid for lid in ordered_ids if lid not in rows]
    if unknown:
        raise BaseAppException(f"存在未知的层: {unknown}")
    with transaction.atomic():
        for idx, layer_id in enumerate(ordered_ids):
            row = rows[layer_id]
            if row.order != idx:
                row.order = idx
                row.updated_by = operator
                row.save(update_fields=["order", "updated_by", "updated_at"])
    logger.info(f"[AppTopoLayer] reorder team={team_id} operator={operator}")
    return list_layers(team_id)


def known_layer_ids(team_id: int) -> set[str]:
    return {row.layer_id for row in ensure_team_layers(team_id)} | set(RESERVED_LAYER_IDS)
