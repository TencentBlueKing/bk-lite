import base64
import json
from typing import Any

JOB_EXECUTE_ATOM = "bklite_job_execute"
PARAM_BINDINGS_FIELD = "execution_param_bindings"
MAX_PARAM_COUNT = 50
MAX_PARAM_LENGTH = 4000
MAX_SCRIPT_LENGTH = 100000


def encode_job_literal(value: Any) -> str:
    """Keep literal data opaque while Conductor resolves workflow references."""
    serialized = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return base64.b64encode(serialized.encode()).decode("ascii")


def decode_job_literal(encoded: Any, max_length: int, error: str) -> Any:
    # JSON can escape a character to six bytes before base64 encoding.
    if not isinstance(encoded, str) or len(encoded) > 8 * max_length + 16:
        raise ValueError(error)
    try:
        return json.loads(base64.b64decode(encoded, validate=True))
    except (ValueError, RecursionError):
        raise ValueError(error) from None


def job_script_content(raw: Any) -> str:
    if isinstance(raw, dict):
        raw = decode_job_literal(raw.get("encoded"), MAX_SCRIPT_LENGTH, "作业脚本内容非法")
    if not isinstance(raw, str) or not raw.strip() or len(raw) > MAX_SCRIPT_LENGTH:
        raise ValueError("作业脚本不能为空或超过长度限制")
    return raw


def _param_text(value: Any, position: int) -> str:
    if value is None:
        raise ValueError(f"执行参数 {position} 缺少上游值")
    try:
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True)
        text.encode()
    except (TypeError, ValueError, RecursionError):
        raise ValueError(f"执行参数 {position} 的值非法") from None
    if "\x00" in text:
        raise ValueError(f"执行参数 {position} 包含空字符")
    return text


def job_bound_params(bindings: Any) -> list[dict[str, str]]:
    if not isinstance(bindings, list) or len(bindings) > MAX_PARAM_COUNT:
        raise ValueError("执行参数绑定非法")
    params = []
    length = 0
    for position, binding in enumerate(bindings, 1):
        if not isinstance(binding, dict):
            raise ValueError(f"执行参数 {position} 的绑定非法")
        kind = binding.get("kind")
        if kind == "literal":
            value = decode_job_literal(binding.get("encoded"), MAX_PARAM_LENGTH, f"执行参数 {position} 的字面量非法")
        elif kind == "reference":
            value = binding.get("value")
        else:
            raise ValueError(f"执行参数 {position} 的绑定非法")
        text = _param_text(value, position)
        length += len(text)
        if length > MAX_PARAM_LENGTH:
            raise ValueError("执行参数超过长度限制")
        params.append({"value": text})
    return params


PLAYBOOK_NODE_TARGET_ERROR = "Playbook 执行仅支持 Ansible 驱动的目标管理主机"
JOB_SOURCE_CONFLICT_ERROR = "临时脚本和作业模板不能同时使用"
JOB_TEMPLATE_EXCLUSIVE_ERROR = "script_id 与 playbook_id 不能同时存在"
JOB_TEMPORARY_SCRIPT_REQUIRED = "临时输入必须提供脚本"
JOB_TEMPLATE_ID_INVALID = "作业模板 ID 非法"


def _positive_template_id(value: Any) -> int | None:
    if value in (None, ""):
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(JOB_TEMPLATE_ID_INVALID)
    return value


def targets_include_node_manager(targets: Any) -> bool:
    if isinstance(targets, str):
        return targets.startswith("node:")
    if not isinstance(targets, list):
        return False
    for item in targets:
        if isinstance(item, str) and item.startswith("node:"):
            return True
        if isinstance(item, dict) and (item.get("source") == "node_mgmt" or str(item.get("id") or "").startswith("node:")):
            return True
    return False


def _script_content_present(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, dict):
        return bool(value.get("encoded"))
    return False


def job_execution_source(inputs: dict[str, Any], *, require_temporary_script: bool) -> tuple[str, int | None, int | None]:
    """返回 temporary、script 或 playbook。模板 ID 与临时脚本互斥。"""
    if not isinstance(inputs, dict):
        raise ValueError(JOB_TEMPLATE_ID_INVALID)
    script_id = _positive_template_id(inputs.get("script_id"))
    playbook_id = _positive_template_id(inputs.get("playbook_id"))
    if script_id and playbook_id:
        raise ValueError(JOB_TEMPLATE_EXCLUSIVE_ERROR)
    if (script_id or playbook_id) and _script_content_present(inputs.get("script_content")):
        raise ValueError(JOB_SOURCE_CONFLICT_ERROR)
    if playbook_id and targets_include_node_manager(inputs.get("targets")):
        raise ValueError(PLAYBOOK_NODE_TARGET_ERROR)
    if script_id:
        return "script", script_id, None
    if playbook_id:
        return "playbook", None, playbook_id
    if require_temporary_script and ("script_type" not in inputs or "script_content" not in inputs):
        raise ValueError(JOB_TEMPORARY_SCRIPT_REQUIRED)
    return "temporary", None, None


def job_template_params(bindings: Any) -> list[dict[str, Any]]:
    """只保留显式改过的模板参数。未改或未带 is_modified 的值留给作业平台当前默认值。"""
    if bindings in (None, []):
        return []
    if not isinstance(bindings, list) or len(bindings) > MAX_PARAM_COUNT:
        raise ValueError("执行参数绑定非法")
    params = []
    length = 0
    for position, binding in enumerate(bindings, 1):
        if not isinstance(binding, dict):
            raise ValueError(f"执行参数 {position} 的绑定非法")
        name = binding.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"执行参数 {position} 缺少参数名")
        name = name.strip()
        if binding.get("is_modified") is not True:
            params.append({"name": name, "value": "", "is_modified": False})
            continue
        kind = binding.get("kind")
        if kind == "literal":
            value = decode_job_literal(binding.get("encoded"), MAX_PARAM_LENGTH, f"执行参数 {position} 的字面量非法")
        elif kind == "reference":
            value = binding.get("value")
        else:
            raise ValueError(f"执行参数 {position} 的绑定非法")
        text = _param_text(value, position)
        length += len(text)
        if length > MAX_PARAM_LENGTH:
            raise ValueError("执行参数超过长度限制")
        params.append({"name": name, "value": text, "is_modified": True})
    return params
