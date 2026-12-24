"""手动采集的阶段进度。只在这次 --once 带了 progress_subject 时发送。"""

from __future__ import annotations

import re
from typing import Any, Mapping

from core.logger import logger, safe_exception_info

PROGRESS_SUBJECT = "receive_collection_progress"
_ERROR_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_TIMEOUT_DETAIL_RE = re.compile(r"^(?:\S{1,64} 的)?(?:远程脚本|采集调用)在[1-9][0-9]{0,4}秒内没有返回$")
_SCRIPT_DETAIL_RE = re.compile(r"^(?:\S{1,64} 的)?(?:脚本输出不符合解析条件，无法解析(?:。脚本输出：\S.{0,100})?" r"|脚本退出码为 [1-9][0-9]{0,4}(?:。脚本输出：\S.{0,100})?)$")


def _collect_error_code(summary: Mapping[str, Any], collect_failed: bool) -> str:
    if not collect_failed:
        return ""
    code = str(summary.get("collection_error_code") or "").strip()
    if _ERROR_CODE_RE.fullmatch(code):
        return code
    return "collect_failed"


def build_progress_messages(*, params: Mapping[str, Any], round_key: str, summary: Mapping[str, Any], status: str) -> list[dict]:
    if str(params.get("progress_subject") or "") != PROGRESS_SUBJECT:
        return []
    if not str(round_key or "").strip():
        return []
    tags = params.get("tags") if isinstance(params.get("tags"), Mapping) else {}
    instance_id = str(tags.get("instance_id") or params.get("instance_id") or "")
    channel = "topology" if instance_id.endswith("_topology") else "device"
    total = int(summary.get("total") or 0)
    done = int(summary.get("collection_succeeded") or 0)
    failed = int(summary.get("collection_failed") or 0) + int(summary.get("unreachable") or 0)
    base = {
        "collect_task_id": params.get("collect_task_id"),
        "round_key": str(round_key),
        "channel": channel,
        "done": done,
        "total": total,
    }
    collect_failed = status == "failed" or (total > 0 and done == 0 and failed > 0)
    messages = [
        {
            **base,
            "stage": "collect",
            "result": "failed" if collect_failed else "succeeded",
            "error_code": _collect_error_code(summary, collect_failed or failed > 0),
            "failed": failed,
        }
    ]
    detail = str(summary.get("collection_error_detail") or "").strip()
    if _TIMEOUT_DETAIL_RE.fullmatch(detail):
        messages[0]["detail"] = detail[:80]
    elif _SCRIPT_DETAIL_RE.fullmatch(detail):
        messages[0]["detail"] = detail[:160]
    failures = str(summary.get("failure_samples") or "").strip()
    if failures and failures != "-":
        messages[0]["failures"] = failures[:400]
    if collect_failed or str(params.get("callback_subject") or "").strip():
        return messages
    marker_published = int(summary.get("round_complete_marker_published") or 0) == 1
    messages.append(
        {
            **base,
            "stage": "upload",
            "result": "succeeded" if marker_published else "failed",
            "error_code": "" if marker_published else "marker_not_published",
        }
    )
    return messages


async def publish_manual_progress(*, request, round_key: str, summary: Mapping[str, Any], status: str) -> None:
    messages = build_progress_messages(params=request.params, round_key=round_key, summary=summary, status=status)
    if not messages:
        return
    from core.infra.control_transport import get_control_transport

    transport = get_control_transport()
    for message in messages:
        try:
            await transport.publish_collection_callback(PROGRESS_SUBJECT, message)
        except Exception as error:  # noqa: BLE001 - 单条进度失败不阻断下一条
            logger.error(
                "event=collection_progress_publish_failed collect_task_id=%s stage=%s error_type=%s",
                message.get("collect_task_id") or "-",
                message.get("stage"),
                type(error).__name__,
                exc_info=safe_exception_info(error),
            )
