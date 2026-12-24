"""机柜可上架模型：机柜 contains 该模型，且模型具备起始 U 与占用 U 字段。"""

from apps.cmdb.services.model import ModelManage

RACK_MODEL_ID = "rack"
RACK_CONTAINS_ASST_ID = "contains"
RACK_U_START_ATTR = "rack_u_start"
U_SIZE_ATTR = "u_size"
REQUIRED_U_ATTRS = frozenset({RACK_U_START_ATTR, U_SIZE_ATTR})


def _attr_ids(model: dict | None) -> set[str]:
    if not model:
        return set()
    raw = model.get("attrs") or []
    if isinstance(raw, str):
        raw = ModelManage.parse_attrs(raw)
    ids = set()
    for attr in raw or []:
        if isinstance(attr, dict) and attr.get("attr_id"):
            ids.add(str(attr["attr_id"]))
    return ids


def _contains_target_ids(associations) -> list[str]:
    targets = []
    seen = set()
    for edge in associations or []:
        if not isinstance(edge, dict):
            continue
        if str(edge.get("src_model_id") or "") != RACK_MODEL_ID:
            continue
        if str(edge.get("asst_id") or "") != RACK_CONTAINS_ASST_ID:
            continue
        dst = str(edge.get("dst_model_id") or "").strip()
        if not dst or dst in seen:
            continue
        seen.add(dst)
        targets.append(dst)
    return targets


def list_rack_placeable_models() -> list[dict]:
    associations = ModelManage.model_association_search(RACK_MODEL_ID) or []
    target_ids = _contains_target_ids(associations)
    if not target_ids:
        return []
    models = ModelManage.search_models_by_ids(target_ids) or {}
    items = []
    for model_id in target_ids:
        model = models.get(model_id) or {}
        if not REQUIRED_U_ATTRS.issubset(_attr_ids(model)):
            continue
        items.append(
            {
                "model_id": model_id,
                "model_name": model.get("model_name") or model_id,
            }
        )
    items.sort(key=lambda item: (str(item.get("model_name") or ""), item["model_id"]))
    return items


def rack_placeable_model_ids() -> set[str]:
    return {item["model_id"] for item in list_rack_placeable_models()}


def is_rack_placeable_model(model_id: str) -> bool:
    normalized = str(model_id or "").strip()
    return bool(normalized) and normalized in rack_placeable_model_ids()


def filter_rack_placeable_devices(devices: list[dict] | None) -> list[dict]:
    allowed = rack_placeable_model_ids()
    return [device for device in devices or [] if device.get("model_id") in allowed]


def rack_placeable_model_name_map() -> dict[str, str]:
    return {item["model_id"]: item["model_name"] for item in list_rack_placeable_models()}
