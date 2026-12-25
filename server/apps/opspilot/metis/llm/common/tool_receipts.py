from __future__ import annotations

import json
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool

from apps.opspilot.services.workflow_attachment_service import ATTACHMENT_FILE_TYPE_CONFIG


def tool_receipt_fingerprint(arguments: str, receipt: ToolMessage, *, failed: bool = False) -> str:
    """同一组件、同一字段、同一原因再次失败不算进展。"""
    import hashlib

    def _canonical(value) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)

    content = receipt.content
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except ValueError:
            content = content.strip()
    repair = None
    if failed and isinstance(content, dict):
        data = content.get("data") if isinstance(content.get("data"), dict) else {}
        failure_class = data.get("failureClass") or content.get("failureClass")
        if failure_class == "repairable":
            pending = []
            for item in data.get("pending") or content.get("pending") or []:
                if isinstance(item, dict):
                    pending.append((item.get("i"), item.get("field"), item.get("reason") or data.get("reason") or content.get("reason")))
            repair = {"failureClass": "repairable", "reason": data.get("reason") or content.get("reason"), "pending": pending}
    if repair is not None:
        return hashlib.sha256(_canonical((receipt.name, repair)).encode("utf-8", "replace")).hexdigest()
    if failed and isinstance(content, dict) and content.get("error"):
        content = {key: content[key] for key in ("error", "code", "message", "detail") if key in content}
    return hashlib.sha256(_canonical((receipt.name, arguments, content)).encode("utf-8", "replace")).hexdigest()


_TARGET_COMMAND_ZH = re.compile(
    r"(?:在|到|从|登录|进入|连接)\s*(?:(?!查看|查询|统计|汇总)[^，。！？\n]){0,36}"
    r"(?:节点|主机|机器|服务器|Server|容器|Linux 系统|Windows 系统)(?:上|内|中|里|的|下|\s)|"
    r"(?:在|到|从)\s*(?:\d{1,3}\.){3}\d{1,3}\s*(?:上|内|中|的)|\((?:node_mgmt|manual):[\w.-]+\)",
    re.IGNORECASE,
)
_TARGET_COMMAND_EN = re.compile(
    r"\b(?:on|inside|into|from)\s+(?:[^,.\n]{0,48}\b(?:node|host|machine|server|vm|container)|(?:\d{1,3}\.){3}\d{1,3})\b",
    re.IGNORECASE,
)
_TARGET_READ_ZH = re.compile(
    r"(?:^|[，,。！？；\n])\s*(?:请\s*)?(?:帮我\s*)?(?:获取|采集|收集|读取|查看|检查|查询|盘点)\s*" r"(?:任一|一个|任意一个|目标|指定的?)?\s*(?:容器(?:节点|主机)?|主机(?:节点)?|节点|服务器|机器)\s*的\s*"
)
_TARGET_COMMAND_SUBJECT = re.compile(
    r"[/\\]|文件|目录|脚本|命令|服务|进程|磁盘|配置|" r"\b(?:files?|directories|folders?|scripts?|commands?|services?|process(?:es)?|disks?|configuration)\b",
    re.IGNORECASE,
)
_TARGET_COMMAND_ACTION = re.compile(
    r"执行|运行|创建|读[取回]|查看|写入|修改|查[询看找]|删除|清理|核验|检查|重启|停[止用]|启动|安装|分发|复制|"
    r"\b(?:run|execute|create|read|write|modify|check|verify|list|delete|remove|restart|stop|start|install|copy|distribute)\b",
    re.IGNORECASE,
)


def requests_target_command(text: str, *, explicit_targets: bool = False) -> bool:
    """Recognize explicit requests to act inside a node before tool selection."""
    if explicit_targets:
        return bool(_TARGET_COMMAND_ACTION.search(text))
    location_command = (
        re.search(r"在节点管理的\s*(?:\d{1,3}\.){3}\d{1,3}", text)
        or (_TARGET_COMMAND_ZH.search(text) or _TARGET_COMMAND_EN.search(text))
        and _TARGET_COMMAND_ACTION.search(text)
    )
    return bool(_TARGET_COMMAND_SUBJECT.search(text) and (location_command or _TARGET_READ_ZH.search(text)))


def target_job_tools(tools: Sequence[BaseTool]) -> list[BaseTool]:
    from apps.opspilot.metis.llm.tools.job_mgmt import JOB_TOOL_NAMES

    allowed = JOB_TOOL_NAMES | {"request_user_choice"}
    return [tool for tool in tools if tool.name in allowed]


GENERATE_ATTACHMENT_FILE_TOOL_NAME = "generate_attachment_file"


def attachment_step_produced_file(messages: Sequence[Any] | None) -> bool:
    """本步是否已经成功写出带下载地址的新文件。只说改好了不算。"""
    return next(_published_attachment_payloads(messages), None) is not None


def _published_attachment_payloads(messages: Sequence[Any] | None) -> Iterator[dict]:
    for message in reversed(messages or ()):
        if not isinstance(message, ToolMessage):
            continue
        if str(getattr(message, "name", "") or "") != GENERATE_ATTACHMENT_FILE_TOOL_NAME:
            continue
        if message.status == "error":
            continue
        try:
            payload = json.loads(message.text)
        except ValueError:
            continue
        if isinstance(payload, dict) and not payload.get("skipped") and payload.get("file_url") and payload.get("filename"):
            yield payload


@dataclass(frozen=True)
class AttachmentDeliveryReceipt:
    attachment_asset_id: int
    attachment_id: str
    filename: str
    file_url: str
    mime_type: str


def attachment_delivery_receipt(messages: Sequence[Any] | None, file_type: str | None = None) -> AttachmentDeliveryReceipt | None:
    """从当前步骤的工具回执选择符合任务格式的已发布附件。"""
    for payload in _published_attachment_payloads(messages):
        asset_id, attachment_id = payload.get("attachment_asset_id"), payload.get("attachment_id")
        filename, file_url, mime_type = payload["filename"], payload["file_url"], payload.get("mime_type")
        if type(asset_id) is not int or asset_id <= 0 or not isinstance(attachment_id, str) or not attachment_id.strip():
            continue
        if not isinstance(filename, str) or not isinstance(file_url, str):
            continue
        extension = filename.rpartition(".")[2].lower()
        format_config = ATTACHMENT_FILE_TYPE_CONFIG.get(extension)
        if not format_config or extension != format_config["extension"] or (file_type and file_type != extension):
            continue
        if mime_type != format_config["mime_type"]:
            continue
        if not re.fullmatch(r"/api/proxy/opspilot/bot_mgmt/workflow_attachment/download/[A-Za-z0-9_.:-]+/", file_url):
            continue
        return AttachmentDeliveryReceipt(asset_id, attachment_id, filename, file_url, mime_type)
    return None
