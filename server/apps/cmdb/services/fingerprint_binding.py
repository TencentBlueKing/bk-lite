"""自定义模型的扫描字段映射。一个模型一份，端口指纹和进程指纹共用。"""

from __future__ import annotations

import re

from apps.cmdb.models.collect_model import ScanFingerprintBinding
from apps.cmdb.services.process_fingerprint import FINGERPRINT_TARGET_TYPES

SCAN_BINDING_KEYS = ("host", "port", "process")
_TEMPLATE_TOKEN = re.compile(r"\{([a-z_]+)\}")
_ALLOWED_TOKENS = frozenset(SCAN_BINDING_KEYS)


class FingerprintBindingError(ValueError):
    pass


def validate_fingerprint_binding(model_id: str, attr_map: dict, inst_name_template: str = "", *, attribute_ids=None) -> dict:
    model_id = str(model_id or "").strip()
    if not model_id:
        raise FingerprintBindingError("模型不能为空")
    if model_id in FINGERPRINT_TARGET_TYPES:
        raise FingerprintBindingError("内置模型使用系统映射，不能保存自定义映射")
    if not isinstance(attr_map, dict):
        raise FingerprintBindingError("映射必须是对象")
    cleaned = {}
    used = {}
    for key, attr in attr_map.items():
        scan_key = str(key or "").strip()
        if scan_key not in SCAN_BINDING_KEYS:
            raise FingerprintBindingError(f"不支持的扫描字段 {scan_key}")
        attribute_id = str(attr or "").strip()
        if not attribute_id:
            continue
        if attribute_ids is not None and attribute_id not in attribute_ids:
            raise FingerprintBindingError(f"属性 {attribute_id} 不属于该模型")
        if attribute_id in used:
            raise FingerprintBindingError(f"{used[attribute_id]} 和 {scan_key} 写到了同一个属性")
        used[attribute_id] = scan_key
        cleaned[scan_key] = attribute_id
    template = str(inst_name_template or "").strip()
    for token in _TEMPLATE_TOKEN.findall(template):
        if token not in _ALLOWED_TOKENS:
            raise FingerprintBindingError(f"实例名模板不能使用 {{{token}}}")
    return {"model_id": model_id, "attr_map": cleaned, "inst_name_template": template}


def save_fingerprint_binding(model_id: str, attr_map: dict, inst_name_template: str = "", *, attribute_ids=None) -> ScanFingerprintBinding:
    cleaned = validate_fingerprint_binding(model_id, attr_map, inst_name_template, attribute_ids=attribute_ids)
    binding, _created = ScanFingerprintBinding.objects.update_or_create(
        model_id=cleaned["model_id"],
        defaults={
            "attr_map": cleaned["attr_map"],
            "inst_name_template": cleaned["inst_name_template"],
        },
    )
    return binding


def render_scan_inst_name(template: str, *, host: str, port, process: str, model_label: str) -> str:
    port_text = "" if port in (None, "", 0, "0") else str(port)
    text = str(template or "").strip()
    if text:
        rendered = text.replace("{host}", host).replace("{port}", port_text).replace("{process}", process or "")
        return rendered.strip("-") or host
    if port_text:
        return f"{host}-{model_label}-{port_text}"
    return f"{host}-{model_label}"
