"""关联同一步骤的工具调用和实际回执。"""

import hashlib
import json

from langchain_core.messages import AIMessage, ToolMessage

from apps.opspilot.metis.llm.common.tool_failure import is_missing_tool_params_failure, is_non_replanable_tool_failure, is_tool_result_failure


def _canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def latest_tool_receipts(messages) -> list[tuple[str, ToolMessage]]:
    calls = {call["id"]: call["args"] for message in messages if isinstance(message, AIMessage) for call in message.tool_calls if call.get("id")}
    latest = {}
    missing_inputs = {}
    for receipt in messages:
        if isinstance(receipt, ToolMessage):
            arguments = calls.get(receipt.tool_call_id)
            encoded = _canonical(arguments) if arguments is not None else ""
            # 缺少调用记录时，不能用同名工具的另一份回执覆盖它。
            identity = (receipt.name, arguments is None, encoded or receipt.tool_call_id)
            latest[identity] = (encoded, receipt)
            if arguments is None:
                continue
            pending = missing_inputs.setdefault(receipt.name, {})
            if is_missing_tool_params_failure(receipt.content, receipt.status):
                pending[identity] = arguments
            elif pending and not (
                is_tool_result_failure(receipt.content, receipt.status) or is_non_replanable_tool_failure(receipt.content, receipt.status)
            ):
                # 后续成功调用补齐缺参时，保留原查询范围内的已输入值。
                for previous_key, previous_args in list(pending.items()):
                    if all(key in arguments and arguments[key] == value for key, value in previous_args.items()):
                        pending.pop(previous_key)
                        if previous_key != identity:
                            latest.pop(previous_key)
    return list(latest.values())


def tool_receipt_fingerprint(arguments: str, receipt: ToolMessage, *, failed: bool = False) -> str:
    content = receipt.content
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except ValueError:
            content = content.strip()
    if failed and isinstance(content, dict) and content.get("error"):
        # 服务端请求 ID 等诊断字段可随重试变化，错误码和原因才说明失败是否变化。
        content = {key: content[key] for key in ("error", "code", "message", "detail") if key in content}
    return hashlib.sha256(_canonical((receipt.name, arguments, content)).encode("utf-8", "replace")).hexdigest()
