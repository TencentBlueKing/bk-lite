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
