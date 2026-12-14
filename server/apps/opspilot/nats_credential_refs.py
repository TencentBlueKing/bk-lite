"""统计 OpsPilot 工具槽引用的凭据编号。"""

import json

import nats_client
from apps.opspilot.models import LLMSkill, SkillTools

_SLOT_KEYS = frozenset({"credential_id", "tls_credential_id"})


@nats_client.register
def opspilot_count_credential_refs(credential_ids):
    """统计 LLMSkill.tools 与 SkillTools.params 里的账号槽和证书槽。"""
    if not isinstance(credential_ids, list) or len(credential_ids) > 100:
        return {"result": False, "message": "invalid"}
    if any(not isinstance(item, str) or not item for item in credential_ids):
        return {"result": False, "message": "invalid"}
    counts = dict.fromkeys(credential_ids, 0)
    if counts:
        for tools in LLMSkill.objects.values_list("tools", flat=True):
            _add_slots(tools, counts)
        for params in SkillTools.objects.values_list("params", flat=True):
            _add_slots(params, counts)
    return {"result": True, "data": {"counts": counts}}


def _add_slots(node, counts):
    if isinstance(node, dict):
        for key, value in node.items():
            if key in _SLOT_KEYS:
                _add_one_slot(value, counts)
            else:
                _add_slots(value, counts)
        return
    if isinstance(node, list):
        for item in node:
            _add_slots(item, counts)
        return
    parsed = _json_list(node)
    if parsed is not None:
        _add_slots(parsed, counts)


def _add_one_slot(value, counts):
    if isinstance(value, str):
        credential_id = value.strip()
        if credential_id and credential_id in counts:
            counts[credential_id] += 1
        return
    _add_slots(value, counts)


def _json_list(node):
    if not isinstance(node, str) or not node.lstrip().startswith("["):
        return None
    try:
        parsed = json.loads(node)
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, list):
        return parsed
    return None
