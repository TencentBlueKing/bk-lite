"""只供一次性内部任务使用。业务层决定如何处理无效结果。"""

import json
import re

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from apps.opspilot.metis.llm.common.llm_client_factory import _is_unsupported_response_format_error


def strict_format(name: str, properties: dict) -> dict:
    return {
        "type": "json_schema",
        "json_schema": {
            "name": name,
            "strict": True,
            "schema": {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False},
        },
    }


def require_complete(reason: str | None) -> None:
    # 兼容只提供正文的客户端；有终态时只接受正常完成。
    if reason and reason not in ("stop", "end_turn"):
        raise ValueError("incomplete model output")


def completed_text(response) -> str:
    metadata = getattr(response, "response_metadata", None) or {}
    require_complete(metadata.get("finish_reason") or metadata.get("stop_reason"))
    content = getattr(response, "content", response)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") in ("text", "output_text") and isinstance(block.get("text"), str):
                parts.append(block["text"])
        if parts:
            return "\n".join(parts)
    raise ValueError("missing model text")


def invoke_json(client, system: str, data: str, response_format: dict) -> dict:
    """模型支持时携带任务的输出结构。降级后仍由调用方校验字段和业务语义。"""
    messages = [SystemMessage(content=system), HumanMessage(content=data)]
    if isinstance(client, ChatOpenAI):
        try:
            response = client.invoke(messages, response_format=response_format)
        except Exception as exc:
            if not _is_unsupported_response_format_error(exc):
                raise
            response = client.invoke(messages)
    else:
        response = client.invoke(messages)
    json_str = completed_text(response).strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", json_str, re.DOTALL | re.IGNORECASE)
    if fenced:
        json_str = fenced.group(1)
    payload = json.loads(json_str)
    if not isinstance(payload, dict):
        raise json.JSONDecodeError("model output must be an object", json_str, 0)
    return payload
