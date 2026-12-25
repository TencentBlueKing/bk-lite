"""OpsPilot 作业工具的会话侧流程。

提交后先记下作业号。脚本输出同时写入展示块和工具返回值，供用户查看与模型分析。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
import unicodedata
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from datetime import datetime, timedelta
from functools import partial
from typing import NamedTuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.core.cache import cache
from django.core.files.base import ContentFile
from django.db import close_old_connections
from django.utils import timezone

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.metis.llm.chain.entity import JOB_SUBMITTED_EVENT
from apps.opspilot.metis.llm.common.job_target_choice import (
    OTHER_JOB_TARGET,
    selected_job_target_args,
    selected_job_target_label,
    selected_job_targets,
    target_display_label,
    target_label,
)
from apps.opspilot.metis.llm.tools.rpc_identity import configurable_from_config, resolve_rpc_user_info
from apps.opspilot.metis.llm.tools.search_terms import user_message_from_config
from apps.opspilot.models import ChatAttachment, SkillConversation, SkillConversationMessage
from apps.opspilot.services.chat_attachment_service import DISTRIBUTE_STAGE_REASON_PREFIX
from apps.opspilot.services.job_probe_redirection import probe_file_redirect_issue
from apps.opspilot.services.job_read_only_validation import validate_read_only_probe
from apps.opspilot.services.job_service_lifecycle import requested_service_restart
from apps.opspilot.services.job_task_title import resolve_job_title
from apps.opspilot.services.tool_events import emit_from_tool
from apps.opspilot.utils.pending_question import deserialize_evidence
from apps.rpc.job_mgmt import JobMgmt
from apps.rpc.job_opspilot import (
    ACTION_DESCRIBE_SCRIPT,
    ACTION_DISTRIBUTE,
    ACTION_EXECUTE,
    ACTION_LIST_EXECUTIONS,
    ACTION_LIST_PLAYBOOK_SCRIPTS,
    ACTION_LIST_SCRIPTS,
    ACTION_LIST_TARGETS,
    ACTION_PREVIEW,
    ACTION_QUERY,
    ACTION_REGISTER_FILES,
    ACTION_SEARCH_TARGETS,
    new_job_file_key,
    sign_opspilot_job_request,
)

STATUS_PENDING = "pending"
STATUS_SUCCESS = "success"
STATUS_FAILED = "failed"
STATUS_TIMEOUT = "timeout"
STATUS_CANCELLED = "cancelled"
TERMINAL_STATUSES = {STATUS_SUCCESS, STATUS_FAILED, STATUS_TIMEOUT, STATUS_CANCELLED}


class JobFollowupOrigin(NamedTuple):
    task_id: int
    status: str
    timeout: int | None
    verified_preparation: bool = False
    post_change_check: bool = False


job_followup_receipt: ContextVar[JobFollowupOrigin | None] = ContextVar("job_followup_receipt", default=None)
RERUN_STATUSES = {STATUS_FAILED, STATUS_TIMEOUT, STATUS_CANCELLED}
KIND_SCRIPT = "script"
KIND_FILE = "file"
JOB_RECORD_NAME = "job_record"
JOB_OUTPUT_NAME = "job_script_output"
JOB_RECORD_MARK = '"name": "job_record"'
# 同一次工具返回后，流式线程从这里取展示块。调试会话没有 SkillConversation 时库里没有这份记录。
_PENDING_DISPLAYS: dict[int, dict] = {}
_JOB_CONFIRMATION_ID = re.compile(r"[0-9a-f]{32}")
STAGED_FILE_DAYS = 7
WATCH_HOURS = 24
DEFAULT_WATCH_MINUTES = 60
CUSTOM_TIMEOUT_SECONDS = 600


class JobToolError(Exception):
    error_code = None

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message

    def as_result(self):
        result = {"result": False, "message": self.message}
        if self.error_code:
            result["error"] = self.error_code
        return result


class _TargetReferenceError(JobToolError):
    """输入的标识无法绑定当前来源中的授权目标。"""

    error_code = "target_resolution_failed"


def distribute_owner_key(username: str, domain: str) -> str:
    """暂存文件和工具查询使用同一把钥匙：调用身份的用户名和域。"""

    return f"{username}@{domain}"


def _owner_key(user_info) -> str:
    return distribute_owner_key(user_info["user"], user_info["domain"])


def _job_user_info(config):
    """没有调用身份时拒绝。组织固定为当前组织，不展开子组织。"""

    try:
        identity = resolve_rpc_user_info(config, "作业管理")
    except ValueError as exc:
        raise JobToolError(str(exc)) from exc
    return {
        "user": identity["user"],
        "domain": identity["domain"],
        "team": identity["team"],
        "include_children": False,
    }


def session_context(config):
    user_info = _job_user_info(config)
    configurable = configurable_from_config(config)
    session_key = str(configurable.get("skill_session_id") or configurable.get("session_id") or configurable.get("conversation_key") or "").strip()
    if not session_key:
        raise JobToolError("当前会话缺失，不能提交作业")
    return user_info, session_key, configurable


def _conversation_for_key(session_key: str):
    key = str(session_key or "").strip()
    candidates = [key] if key else []
    if key.startswith("skill:") and key[6:]:
        candidates.append(key[6:])
    if not candidates:
        return None
    found = {row.session_id: row for row in SkillConversation.objects.filter(session_id__in=candidates)}
    for candidate in candidates:
        row = found.get(candidate)
        if row is not None:
            return row
    return None


def current_user_text(config, session_key: str) -> str:
    text = user_message_from_config(config)
    if isinstance(text, str) and text.strip():
        return text
    conversation = _conversation_for_key(session_key)
    if conversation is None:
        return ""
    message = conversation.messages.filter(role=SkillConversationMessage.ROLE_USER).order_by("-id").first()
    return message.content if message else ""


def _raw_config_user_text(config) -> str:
    configurable = configurable_from_config(config)
    graph_request = configurable.get("graph_request")
    candidates = [
        getattr(graph_request, "graph_user_message", "") if graph_request is not None else "",
        getattr(graph_request, "user_message", "") if graph_request is not None else "",
        configurable.get("graph_user_message") or "",
        configurable.get("user_message") or "",
    ]
    for message in candidates:
        if isinstance(message, str) and message.strip():
            return message
    return ""


def user_statement_texts(config, session_key: str) -> list[str]:
    """本会话里用户说过的话。当前这句放在最前，随后是更早的用户消息。"""

    texts = []
    seen = set()

    def add(value):
        if not isinstance(value, str):
            return
        text = value.strip()
        if not text or text in seen:
            return
        seen.add(text)
        texts.append(text)

    add(_raw_config_user_text(config))
    for content in _chat_history_user_texts(config):
        add(content)
    conversation = _conversation_for_key(session_key)
    if conversation is not None:
        earlier = conversation.messages.filter(role=SkillConversationMessage.ROLE_USER).order_by("-id").values_list("content", flat=True)[:20]
        for content in earlier:
            add(content)
    if not texts:
        add(current_user_text(config, session_key))
    return texts


def _rpc(action, user_info, body, files=None, timeout=30):
    """通过作业 RPC 客户端调用。默认走 NATS，不在这里导入作业应用。"""

    payload = {
        "action": action,
        "_internal_auth": sign_opspilot_job_request(action, user_info),
        "user_info": user_info,
        "body": body,
    }
    if files is not None:
        payload["files"] = files

    def _invoke():
        return JobMgmt().job_opspilot_action(payload, timeout=timeout)

    try:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            result = _invoke()
        else:
            # RpcClient.run 内部是 asyncio.run。对话节点已经在事件循环里，直接调用会失败。
            with ThreadPoolExecutor(max_workers=1) as pool:
                result = pool.submit(_invoke).result()
    except Exception as exc:
        logger.warning(
            "event=opspilot_job_rpc_failed action=%s failed_stage=rpc error_type=%s",
            action,
            type(exc).__name__,
        )
        return _job_rpc_unavailable(action, body)
    if not isinstance(result, dict):
        logger.warning(
            "event=opspilot_job_rpc_failed action=%s failed_stage=rpc error_type=invalid_response",
            action,
        )
        return _job_rpc_unavailable(action, body)
    return result


def _job_rpc_unavailable(action, body):
    if action == ACTION_EXECUTE and body.get("approved_submit_key"):
        return {"result": False, "error": "approved_submission_unknown", "message": "暂未确认提交结果。请查询此次确认对应的作业。"}
    return {"result": False, "message": "作业平台暂时不可用"}


def _call(action, user_info, body):
    return _rpc(action, user_info, body)


def preview_job_request(user_info, body):
    return _call(ACTION_PREVIEW, user_info, body)


def register_job_files(user_info, files):
    return _call(ACTION_REGISTER_FILES, user_info, {"files": files})


def _fingerprint(kind, body, file_ids=None) -> str:
    material = {
        "kind": kind,
        "script_id": body.get("script_id"),
        "script_type": body.get("script_type"),
        "script_content": body.get("script_content"),
        "target_source": body.get("target_source"),
        "target_ids": body.get("target_ids"),
        "params": body.get("params"),
        "target_path": body.get("target_path"),
        "overwrite_strategy": body.get("overwrite_strategy"),
        "file_ids": file_ids,
    }
    raw = json.dumps(material, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _iso(value) -> str:
    return value.isoformat()


def _parse_iso(value):
    parsed = datetime.fromisoformat(str(value))
    if timezone.is_naive(parsed):
        return timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def _parse_note_content(content: str):
    try:
        events = json.loads(content)
    except json.JSONDecodeError:
        return None
    if not isinstance(events, list):
        return None
    record = None
    output = None
    for event in events:
        if not isinstance(event, dict) or event.get("type") != "CUSTOM":
            continue
        if event.get("name") == JOB_RECORD_NAME and isinstance(event.get("value"), dict):
            record = event["value"]
        elif event.get("name") == JOB_OUTPUT_NAME and isinstance(event.get("value"), dict):
            output = event["value"]
    if record is None:
        return None
    return record, output


def _visible_text(content: str) -> str:
    parsed = _parse_note_content(content)
    if parsed is None:
        return ""
    try:
        events = json.loads(content)
    except json.JSONDecodeError:
        return ""
    parts = []
    for event in events:
        if isinstance(event, dict) and event.get("type") == "TEXT_MESSAGE_CONTENT":
            parts.append(str(event.get("delta") or ""))
    return "".join(parts).strip()


class _JobNote:
    """会话消息里的作业记录。没有单独的表。"""

    def __init__(self, message, record, output=None):
        self.message = message
        self.record = record
        self.output = output

    @property
    def task_id(self):
        return self.record["task_id"]

    @property
    def kind(self):
        return self.record["kind"]

    @property
    def status(self):
        return self.record["status"]

    @status.setter
    def status(self, value):
        self.record["status"] = value

    @property
    def submitted_at(self):
        return _parse_iso(self.record["submitted_at"])

    @property
    def session_key(self):
        return self.record["session_key"]

    def save(self, visible=None):
        if self.message is None:
            return
        if visible is None:
            visible = _visible_text(self.message.content)
        events = [{"type": "CUSTOM", "name": JOB_RECORD_NAME, "value": self.record}]
        if self.output is not None:
            events.append({"type": "CUSTOM", "name": JOB_OUTPUT_NAME, "value": self.output})
        events.append({"type": "TEXT_MESSAGE_CONTENT", "delta": visible})
        self.message.content = json.dumps(events, ensure_ascii=False)
        self.message.save(update_fields=["content"])


def _note_matches(record, user_info, session_key) -> bool:
    return (
        record.get("user") == user_info["user"]
        and record.get("domain") == user_info["domain"]
        and record.get("team") == user_info["team"]
        and record.get("session_key") == session_key
    )


def _notes(user_info, session_key):
    conversation = _conversation_for_key(session_key)
    if conversation is None:
        return []
    notes = []
    queryset = conversation.messages.filter(role=SkillConversationMessage.ROLE_ASSISTANT, content__contains=JOB_RECORD_MARK).order_by("-id")
    for message in queryset:
        parsed = _parse_note_content(message.content)
        if parsed is None:
            continue
        record, output = parsed
        if not _note_matches(record, user_info, session_key):
            continue
        notes.append(_JobNote(message, record, output))
    return notes


def _find_note(user_info, session_key, *, task_id=None, kind=None, fingerprint=None, legacy_fingerprint=None):
    for note in _notes(user_info, session_key):
        if task_id is not None and note.task_id != task_id:
            continue
        if kind is not None and note.kind != kind:
            continue
        recorded = note.record.get("fingerprint")
        if fingerprint is not None and recorded not in (fingerprint, legacy_fingerprint or fingerprint):
            continue
        return note
    return None


def script_status_label(data: dict) -> str:
    status = data.get("status")
    if status not in TERMINAL_STATUSES:
        return "仍在执行"
    if status == STATUS_SUCCESS:
        return "成功"
    if status == STATUS_FAILED and data.get("success_count") and data.get("failed_count"):
        return "部分失败"
    return "失败"


def file_status_label(data: dict) -> str:
    if data.get("status") == STATUS_SUCCESS and not data.get("failed_count"):
        return "成功"
    return "失败"


def _unfinished_file_payload(data: dict, elapsed=None) -> dict:
    payload = {
        "task_id": data["task_id"],
        "status": "仍在执行",
        "targets": [],
        "result_url": _job_result_url(data["task_id"]),
        "kind": "file",
    }
    if elapsed is not None:
        payload["waited_seconds"] = int(max(elapsed, 0))
    return payload


def _file_result_when_query_fails(anchor, elapsed=None) -> str:
    """作业已经提交。查询失败时仍返回作业号和记录链接，不说成一次没有作业的失败。"""

    status = anchor.status if anchor.status not in TERMINAL_STATUSES else STATUS_PENDING
    return _file_tool_result(anchor, {"task_id": anchor.task_id, "status": status}, elapsed)


def _file_tool_result(anchor, data: dict, elapsed=None) -> str:
    """查询正常时，未结束的分发给出作业记录链接。终态仍只说成功或失败。"""

    if anchor is not None:
        anchor.status = data.get("status")
    if data.get("status") not in TERMINAL_STATUSES:
        payload = _unfinished_file_payload(data, elapsed)
        _publish_display(payload)
        _store_display(anchor, payload)
        model = {
            "task_id": payload["task_id"],
            "status": payload["status"],
            "result_url": payload["result_url"],
        }
        if "waited_seconds" in payload:
            model["waited_seconds"] = payload["waited_seconds"]
        return json.dumps(model, ensure_ascii=False)
    label = file_status_label(data)
    if anchor is not None:
        anchor.save(visible=label)
    return label


def _job_result_url(task_id) -> str:
    return f"/job/execution/job-record?id={int(task_id)}"


def _receipt_time(value, user_timezone):
    if not user_timezone:
        return value
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if stamp.tzinfo is not None:
            return stamp.astimezone(ZoneInfo(user_timezone)).strftime("%Y-%m-%d %H:%M:%S %Z (%z)")
    except (TypeError, ValueError, ZoneInfoNotFoundError):
        pass
    return value


def _output_excerpt(output, limit, *, keep_last=False):
    # 保留实际输出的独立文本，用缩进防止输出成为 Markdown 链接、图片或其他展示指令。
    lines = [line.strip() for line in output.splitlines() if line.strip() and len(line.strip()) <= 256]
    excerpt = lines[:limit]
    if keep_last and len(lines) > limit:
        excerpt[-1] = lines[-1]
    return "\n".join("    " + line for line in excerpt)


def _verification_evidence(stdout):
    sections = re.split(r"(?m)^\[主操作退出码\] -?\d+\s*$", stdout, maxsplit=1)
    if len(sections) != 2:
        return []
    parts = re.split(r"(?m)^\[必需核验退出码\] -?\d+\s*$", sections[1], maxsplit=1)
    if len(parts) != 2:
        return []
    result = []
    for title, excerpt in (
        ("状态核验", _output_excerpt(parts[0], 5, keep_last=True)),
        ("可选诊断（节选）", _output_excerpt(parts[1], 3)),
    ):
        if excerpt:
            result.append(f"{title}\n\n{excerpt}")
    return result


def confirmed_job_summary(task_id, payload, *, user_timezone=None, verified=False) -> str:
    """终态、时间、逐目标核验事实均取自作业回执。"""
    status = payload.get("status")
    label = status if status in {"成功", "失败", "部分失败", "仍在执行"} else "已提交"
    lines = [f"作业 #{task_id} {label}。"]
    for field, title in (("created_at", "创建时间"), ("started_at", "开始时间"), ("finished_at", "结束时间")):
        if payload.get(field):
            lines.append(f"{title} {_receipt_time(payload[field], user_timezone)}")
    for target in payload.get("targets") or []:
        if isinstance(target, dict) and target.get("exit_code") is not None:
            name = " ".join(str(v) for v in (target.get("name"), target.get("ip")) if v)
            lines.append(f"{name or '目标'} 退出码 {target['exit_code']}")
            if verified:
                lines.extend(_verification_evidence(target.get("stdout") or ""))
            else:
                excerpt = _output_excerpt(target.get("stdout") or target.get("stderr") or "", 3)
                if excerpt:
                    lines.append(f"脚本输出（节选）\n\n{excerpt}")
    lines.append(f"[查看作业记录]({_job_result_url(task_id)})")
    return "\n\n".join(lines)


def _execution_timestamps(data: dict) -> dict:
    return {field: data[field] for field in ("created_at", "started_at", "finished_at") if field in data}


def _display_payload(data: dict) -> dict:
    job_timed_out = data.get("status") == STATUS_TIMEOUT or data.get("terminal_source") == "execution_timeout"
    targets = []
    for item in data.get("results") or []:
        targets.append(
            {
                "name": item.get("name") or "",
                "ip": item.get("ip") or "",
                "stdout": item.get("stdout") or "",
                "stderr": item.get("stderr") or "",
                "exit_code": item.get("exit_code"),
                "timed_out": job_timed_out or item.get("status") == STATUS_TIMEOUT,
            }
        )
    return {"task_id": data["task_id"], "status": script_status_label(data), "targets": targets, **_execution_timestamps(data)}


def _has_script_output(payload: dict) -> bool:
    for item in payload.get("targets") or []:
        if str(item.get("stdout") or "").strip() or str(item.get("stderr") or "").strip() or item.get("timed_out"):
            return True
    return False


def _prepare_display(data: dict, elapsed=None, *, job_name="") -> dict:
    payload = _display_payload(data)
    if job_name:
        payload["job_name"] = job_name
    if _has_script_output(payload):
        return payload
    payload["result_url"] = _job_result_url(data["task_id"])
    if elapsed is not None:
        payload["waited_seconds"] = int(max(elapsed, 0))
    return payload


def _publish_display(payload: dict) -> None:
    try:
        _PENDING_DISPLAYS[int(payload["task_id"])] = dict(payload)
    except (TypeError, ValueError, KeyError):
        return


def _store_display(note, payload: dict) -> None:
    if note is None or note.message is None:
        return
    note.output = payload
    note.save(visible=f"作业 {payload['task_id']}：{payload['status']}")


def _model_script_json(payload: dict, *, execution_status=None, effective_timeout=None, job_name="") -> str:
    body = {
        "task_id": payload["task_id"],
        "status": payload["status"],
        "output_shown": _has_script_output(payload),
        "targets": payload.get("targets") or [],
        **_execution_timestamps(payload),
    }
    if effective_timeout is not None:
        body["effective_timeout"] = effective_timeout
    if execution_status is not None:
        body["execution_status"] = execution_status
    if job_name:
        body["job_name"] = job_name
    if payload.get("result_url"):
        body["result_url"] = payload["result_url"]
        if "waited_seconds" in payload:
            body["waited_seconds"] = payload["waited_seconds"]
    return json.dumps(body, ensure_ascii=False)


def _write_script_display(user_info, session_key, data, note=None):
    note = note or _find_note(user_info, session_key, task_id=data["task_id"])
    payload = _prepare_display(data, job_name=note.record.get("job_name") if note else "")
    if note is not None:
        note.status = data["status"]
    _store_display(note, payload)
    return payload


def _poll(user_info, task_id):
    budget = float(os.getenv("JOB_TOOL_POLL_SECONDS", "300"))
    interval = float(os.getenv("JOB_TOOL_POLL_INTERVAL", "2"))
    started = time.monotonic()
    deadline = started + max(budget, 0)
    while True:
        result = _call(ACTION_QUERY, user_info, {"task_id": task_id})
        elapsed = time.monotonic() - started
        if not result.get("result"):
            return result, elapsed
        if result["data"]["status"] in TERMINAL_STATUSES or time.monotonic() >= deadline:
            return result, elapsed
        time.sleep(interval if interval > 0 else 0.05)


def _remember(user_info, session_key, *, task_id, kind, fingerprint, status, job_name=""):
    """提交后先把作业号写进当前会话，轮询中断后仍能按这个号查询。"""

    record = {
        "task_id": task_id,
        "kind": kind,
        "fingerprint": fingerprint,
        "status": status,
        "submitted_at": _iso(timezone.now()),
        "user": user_info["user"],
        "domain": user_info["domain"],
        "team": user_info["team"],
        "session_key": session_key,
        "watch": None,
    }
    if job_name:
        record["job_name"] = job_name
    conversation = _conversation_for_key(session_key)
    if conversation is None:
        logger.warning(
            "event=opspilot_job_record_skipped failed_stage=persist error_type=missing_conversation task_id=%s",
            task_id,
        )
        return _JobNote(None, record, None)
    # 延迟导入：本模块被会话服务引用，顶层导入 append_message 会成环。
    from apps.opspilot.services.skill_channel_chat_service import append_message

    visible = f"作业 {task_id}：仍在执行"
    message = append_message(
        conversation,
        SkillConversationMessage.ROLE_ASSISTANT,
        json.dumps(
            [
                {"type": "CUSTOM", "name": JOB_RECORD_NAME, "value": record},
                {"type": "TEXT_MESSAGE_CONTENT", "delta": visible},
            ],
            ensure_ascii=False,
        ),
    )
    return _JobNote(message, record, None)


def _existing_anchor(user_info, session_key, fingerprint, confirmed_rerun, user_text, *, legacy_fingerprint=None):
    anchor = _find_note(user_info, session_key, fingerprint=fingerprint, legacy_fingerprint=legacy_fingerprint)
    if anchor is None:
        return None
    if anchor.status not in TERMINAL_STATUSES:
        return {"reuse": anchor}
    if anchor.status in RERUN_STATUSES:
        if not confirmed_rerun or "重新执行" not in user_text and "确认重跑" not in user_text:
            return {
                "ask": True,
                "question": "上次作业已经结束。确认后才会重新提交。",
                "options": ["确认重跑", "不重跑"],
            }
    return None


def _finish_script(user_info, session_key, anchor, *, timeout, job_name=""):
    result, elapsed = _poll(user_info, anchor.task_id)
    if not result.get("result"):
        payload = {
            "task_id": anchor.task_id,
            "status": "仍在执行",
            "targets": [],
            "result_url": _job_result_url(anchor.task_id),
            "waited_seconds": int(max(elapsed, 0)),
        }
    else:
        data = result["data"]
        anchor.status = data["status"]
        payload = _prepare_display(data, elapsed)
    if job_name:
        payload["job_name"] = job_name
    _publish_display(payload)
    _store_display(anchor, payload)
    return _model_script_json(
        payload,
        execution_status=anchor.status if result.get("result") else None,
        effective_timeout=timeout,
        job_name=job_name,
    )


def _submit_script(user_info, session_key, body, user_text, confirmed_rerun, *, post_change_of=None):
    custom = body["mode"] == "custom"
    job_name = body.get("name", "") if custom else ""
    if post_change_of is not None:
        fingerprint = _fingerprint("post-change-check", {**body, "params": {"original_task_id": post_change_of}})
        anchor = _find_note(user_info, session_key, fingerprint=fingerprint)
        existing = {"reuse": anchor} if anchor is not None else None
    else:
        legacy_fingerprint = None
        fingerprint = _fingerprint("script", body)
        if custom:
            # 沿用历史默认名称的执行标识，展示标题的变化不能绕过复用或重跑确认。
            legacy_fingerprint = fingerprint
            fingerprint = _fingerprint("script", {**body, "name": "自定义脚本"})
        existing = _existing_anchor(user_info, session_key, fingerprint, confirmed_rerun, user_text, legacy_fingerprint=legacy_fingerprint)
    if isinstance(existing, dict) and existing.get("ask"):
        return existing
    if isinstance(existing, dict) and existing.get("reuse"):
        anchor = existing["reuse"]
        if custom:
            legacy_name = "自定义脚本" if post_change_of is None and anchor.record.get("fingerprint") == fingerprint else job_name
            job_name = anchor.record.get("job_name") or legacy_name
        return _finish_script(user_info, session_key, anchor, timeout=body.get("timeout"), job_name=job_name)
    result = _call(ACTION_EXECUTE, user_info, body)
    submitted = result.get("result") is True
    if body.get("approved_submit_key") and result.get("error") == "approved_submission_unknown":
        recovered = _call(ACTION_EXECUTE, user_info, {**body, "recover_only": True})
        if recovered.get("result"):
            result = recovered
    if not result.get("result"):
        return result
    return _finish_submitted_script(
        user_info, session_key, result["data"], fingerprint, timeout=body.get("timeout"), job_name=job_name, submitted=submitted
    )


def _publish_job_submitted(task_id):
    if type(task_id) is int and 0 < task_id < 2**53:
        emit_from_tool(JOB_SUBMITTED_EVENT, {"task_id": task_id})


def _finish_submitted_script(user_info, session_key, data, fingerprint, *, timeout, job_name="", submitted=False):
    from apps.opspilot.metis.llm.chain.job_report_delivery import remember_job_report_submission

    task_id = data["task_id"]
    job_name = data.get("job_name") or job_name
    anchor = _find_note(user_info, session_key, task_id=task_id, kind=KIND_SCRIPT)
    if anchor is None:
        anchor = _remember(
            user_info,
            session_key,
            task_id=task_id,
            kind=KIND_SCRIPT,
            fingerprint=fingerprint,
            status=STATUS_PENDING,
            job_name=job_name,
        )
    if submitted and not data.get("idempotent_replay"):
        _publish_job_submitted(task_id)
    remember_job_report_submission(task_id)
    return _finish_script(user_info, session_key, anchor, timeout=timeout, job_name=job_name)


def _approved_submit_key(session_key, approval_id):
    if not isinstance(approval_id, str) or not _JOB_CONFIRMATION_ID.fullmatch(approval_id):
        return None
    return hashlib.sha256(json.dumps([session_key, approval_id], ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _recover_approved_script(user_info, session_key, reply, *, script_type, content, source, target_ids, timeout):
    approved_key = _approved_submit_key(session_key, reply.get("id"))
    if approved_key is None:
        return None
    try:
        timeout = int(timeout)
    except (TypeError, ValueError):
        return None
    if timeout <= 0:
        return None
    body = {
        "mode": "custom",
        "script_type": script_type,
        "script_content": content,
        "target_source": source,
        "target_ids": target_ids,
        "timeout": timeout,
        "approved_submit_key": approved_key,
        "recover_only": True,
    }
    result = _call(ACTION_EXECUTE, user_info, body)
    if result.get("result"):
        fingerprint = _fingerprint("script", body)
        return _finish_submitted_script(user_info, session_key, result["data"], fingerprint, timeout=timeout)
    if result.get("code") == "approval_job_not_found":
        return {"result": False, "error": "approved_submission_unknown", "message": "暂未查到此次确认对应的作业，原提交结果仍未确认。"}
    return result


def list_job_scripts(config, name: str = ""):
    user_info, _session_key, _configurable = session_context(config)
    return _call(ACTION_LIST_SCRIPTS, user_info, {"name": name or ""})


def list_playbook_scripts(config, name: str = "", path: str = ""):
    user_info, _session_key, _configurable = session_context(config)
    return _call(
        ACTION_LIST_PLAYBOOK_SCRIPTS,
        user_info,
        {"name": name or "", "path": path or ""},
    )


def describe_job_script(config, script_id: int):
    user_info, _session_key, _configurable = session_context(config)
    return _call(ACTION_DESCRIBE_SCRIPT, user_info, {"script_id": script_id})


_CHOSEN_TARGET = re.compile(r"\((manual|node_mgmt):([^)\s]+)\)")
_SOURCE_LABEL = {"manual": "作业管理目标", "node_mgmt": "节点管理目标"}
TARGET_SOURCE_ALIASES = {"作业管理目标": "manual", "job_mgmt": "manual", "节点管理目标": "node_mgmt"}


def _lookup_source(configurable):
    if "_opspilot_target_lookup_source" not in configurable:
        return None
    source = configurable["_opspilot_target_lookup_source"]
    if not isinstance(source, str) or source not in _SOURCE_LABEL:
        raise JobToolError("无法核实待查目标的来源。")
    return source


class _JobTargetChoiceRequired(JobToolError):
    def __init__(self, targets):
        super().__init__("请选择本次作业的执行目标。")
        self.targets = targets

    def as_result(self, *, allow_other=False):
        options = [target_label(t) for t in self.targets]
        if allow_other:
            options.append(OTHER_JOB_TARGET)
        return {"ask": True, "question": self.message, "options": [*options, "取消"], "job_target_options": self.targets}


def _script_target_labels(binding, selected):
    targets = selected_job_targets(selected)
    display = binding.get("targets")
    if display:
        raw_ids = binding["ids"]
        ids = raw_ids.split(",") if isinstance(raw_ids, str) else raw_ids
        if len(display) == len(ids):
            targets = [{**target, "id": target_id} for target, target_id in zip(display, ids)]
    return [target_display_label(target) for target in targets]


def _selected_target_scope(configurable, user_info, target_source, target_ids, *, use_explicit_batch=False):
    source = TARGET_SOURCE_ALIASES.get(target_source, target_source)
    selected = configurable.get("_selected_job_target")
    if not selected:
        if configurable.get("_unselected_job_targets"):
            raise _JobTargetChoiceRequired(configurable["_unselected_job_targets"])
        return source, target_ids

    owner = {"username": user_info["user"], "domain": user_info["domain"], "team_id": user_info["team"]}
    if selected.get("owner") != owner:
        raise JobToolError("目标选择已失效，请重新选择本次作业目标。")
    bound = selected_job_target_args(selected)
    if not bound:
        raise JobToolError("无法核实本次作业的已选目标。")
    if use_explicit_batch and selected.get("explicit_batch") is True:
        return bound["target_source"], bound["target_ids"]
    if isinstance(target_ids, str):
        requested = target_ids.split(",")
    else:
        requested = target_ids if isinstance(target_ids, list) else [target_ids]
    expected = bound["target_ids"].split(",")
    if (
        source != bound["target_source"]
        or len(requested) != len(expected)
        or any(type(item) not in (int, str) for item in requested)
        or {str(item).strip() for item in requested} != set(expected)
    ):
        raise JobToolError(f"本次作业的已选目标为 {selected_job_target_label(selected)}。请使用同一来源和全部已选目标主键。")
    # 同一批目标使用卡片上的顺序，避免模型调整输入顺序后改变脚本确认或重放指纹。
    return source, bound["target_ids"] if len(expected) > 1 else target_ids


def _recovery_target_ids(configurable, source, target_ids):
    scope = _lookup_source(configurable)
    if scope and source != scope:
        raise JobToolError("后续脚本的目标来源与本次授权查询不一致。")
    if "_opspilot_target_lookup_id" not in configurable:
        return target_ids
    located_id = configurable["_opspilot_target_lookup_id"]
    if not scope or not isinstance(located_id, str) or not located_id.strip():
        raise JobToolError("无法核实当前查询选定的目标。")
    if target_ids not in ("", [], None, located_id, [located_id]):
        raise JobToolError("后续脚本须使用本次查询确定的目标编号。")
    return located_id


def _stated_target_source(texts: list[str]) -> str:
    for text in texts:
        node = "节点管理" in text
        manual = "作业管理目标" in text
        if node and not manual:
            return "node_mgmt"
        if manual and not node:
            return "manual"
    return ""


def _chosen_target(texts: list[str]) -> dict | None:
    for text in texts[:1]:
        match = _CHOSEN_TARGET.search(text or "")
        if not match:
            continue
        source, target_id = match.group(1), match.group(2)
        return {
            "use": {"source": source, "id": target_id},
            "message": f"用户已经选定目标。target_source 填 {source}，target_ids 填 {target_id}。不要再搜索，不要再问来源。",
        }
    return None


def _use_hit(hit: dict) -> dict:
    return {
        "use": hit,
        "message": f"只有一个目标。target_source 填 {hit.get('source')}，target_ids 填 {hit.get('id')}。不要填 ip 或 name，不要再问来源。",
    }


def _target_options(hits):
    return [f"{item['name']} {item['ip']} ({item['source']}:{item['id']})" for item in hits]


def search_job_targets(config, keyword: str):
    user_info, session_key, configurable = session_context(config)
    stated = _lookup_source(configurable)
    exact = configurable.get("_opspilot_exact_target_search") is True
    query = {"keyword": keyword}
    if exact:
        node_type = configurable.get("_opspilot_target_node_type")
        text = _target_task_text(config, session_key, configurable)
        sources = [stated] if stated else _job_inventory_sources(text, "manual")
        if node_type:
            sources = [source for source in sources if source == "node_mgmt"]
            query["node_type"] = node_type
        if not sources:
            return {"result": False, "message": "本次作业指定的来源中没有适用的主机类型，请核对目标范围。"}
        stated = sources[0] if len(sources) == 1 else ""
        query["exact_keyword"] = True
    elif stated is None:
        texts = user_statement_texts(config, session_key)
        chosen = _chosen_target(texts)
        if chosen:
            return chosen
        stated = _stated_target_source(texts)
    if stated:
        query["source"] = stated
    result = _call(ACTION_SEARCH_TARGETS, user_info, query)
    if not result.get("result"):
        return result
    hits = [hit for hit in result["data"].get("hits") or [] if not stated or hit.get("source") == stated]
    if not hits:
        if stated:
            return {
                "result": False,
                "message": f"在{_SOURCE_LABEL[stated]}中未查到匹配「{keyword}」的主机。请核对目标或查看该来源的主机清单。",
            }
        if exact:
            return {"result": False, "message": f"未在授权目标中查到匹配「{keyword}」的主机，请核对名称或 IP。"}
        return {
            "ask": True,
            "question": f"按名称或 IP 未查到匹配「{keyword}」的主机。要查看哪个来源的主机清单？",
            "options": ["作业管理目标", "节点管理目标"],
        }
    if len(hits) == 1:
        return _use_hit(hits[0])
    return {
        "ask": True,
        "question": "找到多个目标，请选择。执行时 target_ids 只填所选条目的 id，不要填 IP，不要再问来源。",
        "options": _target_options(hits),
        "hits": hits,
    }


_OS_NAME = re.compile(r"(?<![a-z0-9_./-])(linux|windows)(?![a-z0-9_./-])", re.I | re.ASCII)
_TARGET_OS_PREFIX = re.compile(
    r"^(?:请)?(?:在\s*(?:linux|windows)\s*(?:系统|主机|服务器|节点)[上中内]" r"|列出\s*(?:linux|windows)\s*(?:系统|主机|服务器|节点)[。.!！?？]?$)",
    re.I | re.ASCII,
)


_INVENTORY_NAMES = {"作业管理": "manual", "节点管理": "node_mgmt", "manual": "manual", "job_mgmt": "manual", "node_mgmt": "node_mgmt"}
_INVENTORY_NAME = r"作业管理|节点管理|(?<![a-z0-9_./-])(?:manual|job_mgmt|node_mgmt)(?![a-z0-9_./-])"
_INVENTORY_GROUP = re.compile(rf"(?:{_INVENTORY_NAME})(?:\s*(?:和|与|及|、|或|/)\s*(?:{_INVENTORY_NAME}))*", re.I | re.ASCII)
_INVENTORY_TARGET = re.compile(
    r"^[\s中的里上下内]*(?:(?:只有|仅有|有)?(?:一|两|[0-9]+)\s*(?:个|台)\s*)?" r"(?:(?:linux|windows)\s*)?(?:容器)?(?:目标|来源|主机|服务器|节点|机器|清单|IP|\d+\.)",
    re.I | re.ASCII,
)


def _target_task_text(config, session_key, configurable):
    requests = [request for request in (configurable.get("user_requests") or ()) if isinstance(request, str) and request.strip()]
    return "\n".join(requests) if requests else current_user_text(config, session_key).strip()


def _job_inventory_sources(text, first_source):
    # 来源约束只来自当前用户对目标的描述。模块名称也可能修饰脚本等其他资源。
    included, excluded = set(), set()
    for line in text.splitlines():
        for match in _INVENTORY_GROUP.finditer(line):
            names = re.findall(_INVENTORY_NAME, match.group().lower(), flags=re.ASCII)
            before, after = line[: match.start()].rstrip(), line[match.end() :].lstrip()
            source_value = not after.rstrip("。！？.!? ") or before.endswith(("来源为", "来源是", "来源：", "来源="))
            if not (source_value or _INVENTORY_TARGET.match(after)):
                continue
            negative = before.endswith(("排除", "不要", "不用", "不含", "不选", "不在", "不从", "除"))
            (excluded if negative else included).update(_INVENTORY_NAMES[name] for name in names)
    ordered = dict.fromkeys((first_source, *_SOURCE_LABEL))
    return [source for source in ordered if (not included or source in included) and source not in excluded]


_BATCH_TARGET_ISSUES = {
    "ambiguous": "匹配到多个授权目标，请提供更具体的标识或指定来源。",
    "missing_or_unauthorized": "未找到可用目标，请核对名称、IP 或权限。",
    "duplicate": "与本次名单中的另一项重复，请核对是否为同一台主机。",
}


def _raise_batch_target_issues(issues):
    details = "\n".join(f"- `{ref}`：{_BATCH_TARGET_ISSUES[reason]}" for ref, reason in issues.items())
    raise JobToolError(f"有主机需要核对，尚未生成执行确认。\n\n{details}\n\n请更正后重新发送完整作业请求。")


def _lookup_batch_targets(user_info, refs, source, node_type):
    query = {"source": source, "exact_refs": list(refs), "report_issues": True}
    if node_type:
        query["node_type"] = node_type
    response = _call(ACTION_SEARCH_TARGETS, user_info, query)
    data = response.get("data") if response.get("result") else None
    if not isinstance(data, dict):
        raise JobToolError("作业平台暂时无法核对整批目标，请检查名单后重试。")
    ids, display, issues = data.get("ids"), data.get("targets"), data.get("issues")
    if not isinstance(ids, dict) or not isinstance(display, list) or not isinstance(issues, list) or len(ids) != len(display):
        raise JobToolError("作业平台未返回完整的目标核对结果。")
    successful = [ref for ref in refs if ref in ids]
    if len(successful) != len(ids) or not all(isinstance(target, dict) for target in display):
        raise JobToolError("作业平台未返回完整的目标核对结果。")
    targets = {
        ref: {"source": source, "id": ids[ref], "name": str(target.get("name") or ""), "ip": str(target.get("ip") or "")}
        for ref, target in zip(successful, display, strict=True)
    }
    unresolved = {
        issue.get("reference"): issue["reason"] for issue in issues if isinstance(issue, dict) and issue.get("reason") in _BATCH_TARGET_ISSUES
    }
    if (targets.keys() & unresolved.keys()) or (targets.keys() | unresolved.keys()) != set(refs) or len(unresolved) != len(issues):
        raise JobToolError("作业平台未返回完整的目标核对结果。")
    return targets, unresolved


def verify_explicit_job_targets(config, refs, request_text, *, node_type="", previous_source=""):
    """用原话中的引用解析整批授权目标，保留用户输入顺序。"""
    duplicates = {ref: "duplicate" for ref, count in Counter(refs).items() if count > 1}
    if duplicates:
        _raise_batch_target_issues(duplicates)
    user_info = _job_user_info(config)
    sources = [source for source in _job_inventory_sources(request_text, "manual") if not node_type or source == "node_mgmt"]
    if len(sources) > 1 and previous_source in sources:
        sources = [previous_source]
    if not sources:
        raise JobToolError("当前条件排除了适用的目标来源。请核对主机类型或来源后重新发起作业。")
    results = [_lookup_batch_targets(user_info, refs, source, node_type) for source in sources]
    targets, issues = [], {}
    for ref in refs:
        matches = [resolved[ref] for resolved, _ in results if ref in resolved]
        reasons = {unresolved.get(ref) for _, unresolved in results}
        if len(matches) > 1 or "ambiguous" in reasons:
            issues[ref] = "ambiguous"
        elif "duplicate" in reasons:
            issues[ref] = "duplicate"
        elif not matches:
            issues[ref] = "missing_or_unauthorized"
        else:
            targets.append(matches[0])
    if issues:
        _raise_batch_target_issues(issues)
    target_sources = {target["source"] for target in targets}
    if len(target_sources) != 1:
        raise JobToolError("指定的主机分属节点管理和作业管理目标。一次作业只能使用同一来源，请按来源分别发起。")
    owner = {"username": user_info["user"], "domain": user_info["domain"], "team_id": user_info["team"]}
    return {"owner": owner, "source": target_sources.pop(), "node_type": node_type, "targets": targets, "explicit_batch": True}


def _list_selection_targets(user_info, sources, os_type, node_type=""):
    if not sources:
        return {"result": False, "message": "当前条件排除了所有目标来源，请指定本次作业要查询的来源。"}
    items, pages = [], {}
    for source in sources:
        query = {"source": source, "cursor": "", "os_type": os_type}
        if node_type:
            query["node_type"] = node_type
        result = _call(ACTION_LIST_TARGETS, user_info, query)
        if not result.get("result"):
            reason = result.get("message") or "暂时无法读取清单"
            return {**result, "failed_source": source, "message": f"{_SOURCE_LABEL[source]}查询失败：{reason}"}
        page = result["data"]
        items.extend(page["items"])
        pages[source] = {"next_cursor": page["next_cursor"], "has_more": page["has_more"]}
    has_more = any(page["has_more"] for page in pages.values())
    data = {"items": items, "pages": pages, "checked_sources": list(pages), "has_more": has_more}
    if len(sources) == 1:
        data["next_cursor"] = pages[sources[0]]["next_cursor"]
    if not items and not has_more:
        labels = "、".join(_SOURCE_LABEL[source] for source in sources)
        return {"result": True, "data": data, "message": f"已查询{labels}，未找到符合条件的授权主机。可以指定其他主机的名称或 IP。"}
    return {"result": True, "data": data}


def list_job_targets(config, source: str, cursor: str = "", os_type: str = ""):
    user_info, session_key, configurable = session_context(config)
    mapped = TARGET_SOURCE_ALIASES.get(source, source)
    scope = _lookup_source(configurable)
    if scope and cursor and mapped != scope:
        raise JobToolError("分页游标须来自当前目标来源。")
    # 只继承本轮开头明确指定的目标系统。脚本、文件名及历史对话里的系统词不能限定本次清单。
    node_type = configurable.get("_opspilot_target_node_type") or ""
    text = _target_task_text(config, session_key, configurable) if node_type else current_user_text(config, session_key).strip()
    initial_statement = text.split("\n", 1)[0] if node_type else text
    mentioned = set(_OS_NAME.findall(initial_statement.lower()))
    if len(mentioned) == 1 and _TARGET_OS_PREFIX.match(initial_statement):
        os_type = mentioned.pop()
    selection_step = configurable.get("_job_target_selection_step") and mapped in _SOURCE_LABEL
    if selection_step:
        sources = [scope] if scope else _job_inventory_sources(text, mapped)
        if node_type:
            sources = [allowed for allowed in sources if allowed == "node_mgmt"]
            if not sources:
                return {"result": False, "message": "本次作业指定的来源中没有适用的主机类型，请核对目标范围。"}
        if cursor and mapped not in sources:
            raise JobToolError("分页游标须来自当前目标来源。")
    if selection_step and not cursor:
        result = _list_selection_targets(user_info, sources, os_type, node_type)
    else:
        query = {"source": scope or mapped, "cursor": cursor or "", "os_type": os_type}
        if node_type:
            query["node_type"] = node_type
        result = _call(ACTION_LIST_TARGETS, user_info, query)
    if scope and result.get("result"):
        data = result["data"]
        if data.get("items"):
            return {**result, "ask": True, "question": f"请从{_SOURCE_LABEL[scope]}中选择本次作业的目标。", "options": _target_options(data["items"])}
    return result


def _clicked_tool_question(configurable):
    pending = configurable.get("pending_question") or {}
    if configurable.get("selected_choice") and pending.get("tool_input_call_id"):
        return pending
    return None


def _danger_confirmed(flag, user_text, clicked_question):
    return bool(flag) and clicked_question is None and "确认执行" in user_text


_DECLINE_LIBRARY_SCRIPT = "不使用这个脚本"
LIBRARY_SELECTION_OWNER = "job_library_selection_owner"


def is_library_selection_request(request):
    options = request["options"]
    return len(options) == 2 and options[0].startswith("使用脚本 ") and options[1] == _DECLINE_LIBRARY_SCRIPT


def _library_script_for_question(pending):
    call_id = pending.get("tool_input_call_id")
    if not call_id:
        return None, None
    evidence = deserialize_evidence(pending.get("evidence_messages"))
    owner = None
    for message in reversed(evidence):
        if getattr(message, "tool_call_id", None) == call_id and isinstance(getattr(message, "artifact", None), dict):
            owner = message.artifact.get(LIBRARY_SELECTION_OWNER)
        for call in getattr(message, "tool_calls", ()):
            if call["id"] == call_id and call["name"] == "job_mgmt_run_library":
                return call["args"].get("script_id"), owner
    return None, None


def _library_script_name_confirmed(script_name: str, user_text: str) -> bool:
    """脚本名必须在当前这句里，或当前这句选择了「使用脚本 {名称}」。更早的片段不算。"""

    name = str(script_name or "").strip()
    text = user_text or ""
    if not name or not text:
        return False
    if f"使用脚本 {name}" in text:
        return True
    return name in text


def run_library_script(config, *, script_id, target_source, target_ids, params=None, danger_confirmed=False, confirmed_rerun=False, name=""):
    user_info, session_key, configurable = session_context(config)
    user_text = current_user_text(config, session_key)
    if not script_id:
        listed = list_job_scripts(config, name)
        return listed
    clicked = _clicked_tool_question(configurable)
    pending = configurable.get("pending_question") or {}
    offered_id, selection_owner = _library_script_for_question(pending)
    choosing_script = offered_id is not None and any(opt["key"] == _DECLINE_LIBRARY_SCRIPT for opt in pending.get("options", ()))
    feishu_turn = configurable.get("feishu_text_choice") is True
    if clicked and choosing_script and (feishu_turn or selection_owner is not None) and selection_owner != user_info:
        return {"result": False, "message": "脚本选择已失效，请重新发起作业并回答新的确认消息。"}
    source, target_ids = _selected_target_scope(configurable, user_info, target_source, target_ids)
    body = {
        "mode": "library",
        "script_id": script_id,
        "target_source": source,
        "target_ids": target_ids,
        "params": params or [],
        "name": name or "",
        "danger_confirmed": _danger_confirmed(danger_confirmed, user_text, clicked),
    }
    described = _call(ACTION_DESCRIBE_SCRIPT, user_info, {"script_id": script_id, "target_source": body["target_source"], "target_ids": target_ids})
    if not isinstance(described, dict) or not described.get("result"):
        return described if isinstance(described, dict) else {"result": False, "message": "脚本不存在或不属于当前组织"}
    script_name = str(described["data"].get("name") or "")
    script_type = str(described["data"].get("script_type") or "")
    fingerprint = _fingerprint("script", body)
    anchor = _find_note(user_info, session_key, kind=KIND_SCRIPT, fingerprint=fingerprint)
    if clicked is None and not choosing_script:
        selected = anchor is not None or _library_script_name_confirmed(script_name, user_text)
    else:
        # 自由输入可以更改需求；只有确切回答本卡的选项才代表选择。
        option = configurable.get("choice_option") if clicked is not None else None
        offered = str(offered_id) == str(script_id)
        if offered and option in {_DECLINE_LIBRARY_SCRIPT, "不重跑"}:
            return {"result": True, "status": "cancelled", "message": "已取消本次脚本执行。"}
        rerun = offered and option == "确认重跑"
        confirmed_rerun = confirmed_rerun and rerun
        selected = (offered and option == f"使用脚本 {script_name}") or (rerun and anchor is not None)
        user_text = option or ""
    if not selected:
        question = {
            "ask": True,
            "question": f"是否使用脚本「{script_name}」（{script_type}）？",
            "options": [f"使用脚本 {script_name}", _DECLINE_LIBRARY_SCRIPT],
        }
        if feishu_turn:
            question[LIBRARY_SELECTION_OWNER] = user_info
        return question
    return _submit_script(user_info, session_key, body, user_text, confirmed_rerun)


# 整句或同向短句才表达决定。条件、疑问以及改变目标的说明都要再问。
_JOB_CONFIRM = re.compile(
    r"(?:(?:我)?(?:好(?:的|啊|吧)?|是(?:的)?|可以|同意|确认|没问题|行)" r"|(?:那就|请|直接|现在|同意|确认|可以)?(?:按原计划|照原计划)?(?:执行|运行|开始|继续)(?:当前脚本|这个脚本|该脚本)?)(?:吧|啊|了)?"
)
_JOB_CANCEL = re.compile(r"(?:那就)?(?:取消(?:执行)?|算了|不管了|(?:暂时|先)?(?:不要|不用|别|不)(?:再)?(?:执行|运行|跑|继续|重跑|做|管)?(?:了)?|放弃(?:执行)?)(?:吧)?")
_JOB_OPTION = re.compile(r"(?:选(?:择)?|就选)?第?([12一二两])(?:个选项|项|个)?")
_PROBE_CONFIRM_OPTIONS = {"preflight": "确认执行预检", "supplement": "确认执行补查", "postcheck": "确认执行只读复核"}
_JOB_YES_OPTIONS = {"确认执行", "确认执行新脚本", "确认高危执行", "确认重跑", *_PROBE_CONFIRM_OPTIONS.values()}
_JOB_NO_OPTIONS = {"取消", "不重跑"}


def is_job_confirmation_options(labels):
    return len(labels) == 2 and any(label in _JOB_YES_OPTIONS for label in labels) and any(label in _JOB_NO_OPTIONS for label in labels)


def job_confirmation_decision(text, options):
    """只解释当前单选确认卡；带问题、条件或相互冲突的意图交还用户确认。"""
    labels = [option.get("label") if isinstance(option, dict) else option for option in options or []]
    if not is_job_confirmation_options(labels):
        return "unclear"
    text = unicodedata.normalize("NFKC", text or "").strip().rstrip("。.!").strip()
    decisions = set()
    for clause in re.split(r"[,，、]", text):
        phrase = clause.strip()
        if phrase == "谢谢":
            continue
        index = _JOB_OPTION.fullmatch(phrase)
        if index:
            phrase = labels[0 if index[1] in {"1", "一"} else 1]
        if phrase in labels:
            decisions.add("confirm" if phrase in _JOB_YES_OPTIONS else "cancel")
        elif _JOB_CANCEL.fullmatch(phrase):
            decisions.add("cancel")
        elif _JOB_CONFIRM.fullmatch(phrase):
            decisions.add("confirm")
        else:
            return "unclear"
    return decisions.pop() if len(decisions) == 1 else "unclear"


def _custom_target_scope(user_info, body, params, pending, reply, *, primary_only=False):
    source, raw_ids = body["target_source"], body["target_ids"]
    if source not in _SOURCE_LABEL:
        raise _TargetReferenceError("目标来源无效，请使用目标清单返回的 source。")
    legacy_reply = (
        reply and not pending.get("target_binding") and pending.get("fingerprint") == _fingerprint("custom-confirm", {**body, "params": params})
    )
    if legacy_reply:
        return raw_ids, {"source": source, "input": raw_ids, "ids": raw_ids}
    previous = pending.get("target_binding") if reply else None
    if previous and source == previous["source"] and raw_ids in (previous["input"], previous["ids"]):
        bound_body = {**body, "target_ids": previous["ids"], "params": params}
        if pending.get("fingerprint") == _fingerprint("custom-confirm", bound_body):
            return previous["ids"], previous
        raw_ids = previous["ids"]
    else:
        previous = None
    items = raw_ids.split(",") if isinstance(raw_ids, str) else raw_ids
    if not isinstance(items, list) or not items or not all(type(item) in (str, int) for item in items):
        raise _TargetReferenceError("目标不能为空，请使用当前来源的目标名称、IP 或编号。")
    refs = [str(item).strip() for item in items]
    query = {"source": source, "exact_refs": refs}
    if primary_only or previous:
        # 前次授权只绑定主键。新卡复核当前权限，但不能将已失效的主键重解为其他目标的名称或地址。
        query["primary_only"] = True
    result = _call(ACTION_SEARCH_TARGETS, user_info, query)
    if not result.get("result"):
        if result.get("error") == "invalid_target_reference":
            raise _TargetReferenceError(result.get("message") or "无法核对当前组织的目标，请重新查询目标编号。")
        raise JobToolError(result.get("message") or "无法查询作业目标。")
    data = result.get("data")
    mapping = data.get("ids") if isinstance(data, dict) else None
    if not isinstance(mapping, dict) or not all(mapping.get(ref) for ref in refs):
        raise JobToolError("作业平台未返回完整的目标核对结果。")
    ids = [item if isinstance(item, int) and str(item) == mapping[ref] else mapping[ref] for item, ref in zip(items, refs)]
    resolved = ",".join(str(value) for value in ids) if isinstance(raw_ids, str) else ids
    binding = {"source": source, "input": raw_ids, "ids": resolved}
    if data.get("targets"):
        binding["targets"] = data["targets"]
    return resolved, binding


_JOB_HOST_PREFIX = (
    r"(?:在|到|对|从|选择|选中|选用|使用|(?:节点管理|作业管理目标)的|(?:主机|节点|服务器|目标)\s*(?:是|为|[：:=])?|(?i:\b(?:on|host|server|node)\b))"
    r"\s*(?:(?:节点管理|作业管理)的?\s*)?(?:(?:主机|节点|服务器|容器)\s*)?"
)


def _request_names_job_target(requests, target):
    references = [re.escape(f"({target['source']}:{target['id']})")]
    references.extend(_JOB_HOST_PREFIX + re.escape(ref) + r"(?![\w.:-]|系统|服务(?!器))" for ref in (target["ip"], target["name"]) if ref)
    pattern = re.compile("|".join(references), flags=re.ASCII)
    for request in requests:
        if not isinstance(request, str):
            continue
        text = request.strip()
        if text and text in {target["ip"], target["name"]}:
            return True
        for match in pattern.finditer(text):
            if not text[: match.start()].rstrip().endswith(("不要", "不用", "不选", "排除", "不是", "别", "不")):
                return True
    return False


def _inferred_job_target_picker(configurable, binding, user_text):
    # 网关回执的展示字段与已核实的主键按请求顺序对应。
    ids = binding["ids"].split(",") if isinstance(binding["ids"], str) else binding["ids"]
    display = binding.get("targets") or []
    inventory = configurable.get("_job_target_candidates") or []
    source = binding["source"]
    by_identity = {(item["source"], item["id"]): item for item in inventory}
    targets = []
    for index, target_id in enumerate(map(str, ids)):
        known = display[index] if len(display) == len(ids) else by_identity.get((source, target_id), {})
        targets.append({"source": source, "id": target_id, "name": known.get("name") or "", "ip": known.get("ip") or ""})
    requests = configurable.get("user_requests") or (user_text,)
    if all(_request_names_job_target(requests, target) for target in targets):
        return None
    return _JobTargetChoiceRequired(inventory or targets).as_result(allow_other=True)


def _ask_custom_script(
    key,
    fingerprint,
    body,
    question,
    options,
    *,
    target_binding=None,
    target_labels=(),
    phase="operation",
    post_change_of=None,
    stage="script",
    danger_confirmed=False,
    result=None,
):
    confirmation_id = uuid.uuid4().hex
    cache.set(
        key,
        {
            "id": confirmation_id,
            "fingerprint": fingerprint,
            "stage": stage,
            "phase": phase,
            "target_binding": target_binding,
            "danger_confirmed": danger_confirmed,
            "question": question,
            "options": options,
            "name": body["name"],
            "timeout": body["timeout"],
            **({"post_change_of": post_change_of} if post_change_of is not None else {}),
        },
        timeout=1800,
    )
    result = {**(result or {}), "ask": True, "question": question, "options": options, "job_confirmation_id": confirmation_id}
    if target_binding:
        result["job_confirmed_target_ids"] = target_binding["ids"]
        result["job_confirmed_target_source"] = target_binding["source"]
    if len(target_labels) > 1:
        result["job_confirmation_targets"] = target_labels
    if phase == "operation":
        result["job_confirmed_timeout"] = body["timeout"]
    return result


_PS_PARENT_COLUMN = re.compile(
    r"(?:^|[;|&]|\$\()[ \t]*ps[ \t]+(?:[^\n;|&()]*?[ \t]+)?-[a-zA-Z]*o[ \t]+" r"(?:[\w=.%-]+,)*ppid(?=[=,\s;|&)]|$)",
    re.MULTILINE,
)
_SHELL_LITERAL = re.compile(r"""\\[\s\S]|'[^']*'|"(?:\\[\s\S]|[^"\\])*"|\#[^\n]*""")
_PROCESS_LOOKUP = re.compile(r"(?:^|[;&|(\n])\s*(?:[\w./-]*/)?(?:pgrep|pidof)(?=[\s;|&)]|$)")


def _reads_process_identity(script):
    # 识别静态进程查询。动态脚本可显式要求采集快照。
    if "<<" in script:
        return False

    def literal(match):
        word = match.group()
        if word.startswith('"$(') and _PS_PARENT_COLUMN.match(word, 1):
            return "$(ps -o ppid)"
        if word[0] in {"'", '"'} and re.fullmatch(r"[\w,=.%-]+", word[1:-1]):
            return word[1:-1]
        return "" if word == "\\\n" else "_"

    commands = _SHELL_LITERAL.sub(literal, script)
    return bool(_PS_PARENT_COLUMN.search(commands) or _PROCESS_LOOKUP.search(commands))


def _compose_shell_script(operation, verification, diagnostics, *, transition_probe=""):
    """确认、危险检查及下发共用同一正文。每段独立执行，诊断不能覆盖必需步骤的退出码。"""
    lines = ["#!/usr/bin/env bash", "set +e"]
    if transition_probe:
        lines.extend(
            [
                "read_transition_value() {",
                "  ( set -eo pipefail",
                transition_probe,
                "  ) | head -c 257",
                "}",
                "set -o pipefail",
                "before=$(read_transition_value)",
                "read_rc=$?",
                'if [[ $read_rc != 0 || -z "$before" || ${#before} -gt 256 || "$before" =~ [[:cntrl:]] ]]; then',
                '  echo "无法取得有效的操作前标识，未执行主操作" >&2',
                "  exit 1",
                "fi",
            ]
        )
    lines.extend(["# 主操作", "(", "set -eo pipefail", operation, ")", "operation_status=$?"])
    lines.append('printf "\\n[主操作退出码] %s\\n" "$operation_status"')
    if verification:
        lines.extend(["", "# 状态核验", "(", "set -eo pipefail", verification, ")", "verification_status=$?"])
        if transition_probe:
            lines.extend(
                [
                    "after=$(read_transition_value)",
                    "read_rc=$?",
                    'if [[ $read_rc != 0 || -z "$after" || ${#after} -gt 256 || "$after" =~ [[:cntrl:]] || "$before" == "$after" ]]; then',
                    '  echo "核验失败：未能证实对象标识发生变化"',
                    "  verification_status=1",
                    "else",
                    """  printf '对象标识变化：%s → %s\\n' "$before" "$after" """.rstrip(),
                    "fi",
                ]
            )
        lines.append('printf "\\n[必需核验退出码] %s\\n" "$verification_status"')
    if diagnostics:
        lines.extend(["", "# 诊断信息", "(", diagnostics, ")"])
    lines.extend(["", 'if [ "$operation_status" -ne 0 ]; then', '    exit "$operation_status"', "fi"])
    lines.append('exit "$verification_status"' if verification else "exit 0")
    return "\n".join(lines)


def _user_supplied_method(user_text: str, operation: str, quote: str) -> bool:
    # 用户可提供整段主操作。部分引用仅适用于普通单条命令，不能凭脚本中的辅助命令证明整段。
    method = str(quote or "").strip() or operation
    if method not in user_text:
        return False
    if re.fullmatch(r"[\w./+-]+", method) and f"`{method}`" not in user_text:
        return False
    literal = re.escape(method)
    if not re.search(r"(?<![A-Za-z0-9_./+-])" + literal + r"(?![A-Za-z0-9_./+-])", user_text):
        return False
    if method == operation:
        return True
    if not re.fullmatch(r"[\w./:@%+=,-]+(?:[ \t]+[\w./:@%+=,-]+)*", operation):
        return False
    return re.match(literal + r"(?:[ \t]|$)", operation) is not None


def _custom_script_content(operation, verification, diagnostics, transition_probe, script_type, prepare_followup, include_process_tree):
    content = operation
    if verification or diagnostics:
        content = _compose_shell_script(content, verification, diagnostics, transition_probe=transition_probe)
    elif (
        prepare_followup
        and script_type == "shell"
        and (include_process_tree or (include_process_tree is None and _reads_process_identity(operation)))
    ):
        # 同时呈现 PID 和父进程，避免从 PID 1 推断托管关系。不采集命令参数，保持预检本身的退出码。
        shebang, _, remaining = operation.partition("\n")
        snapshot = "printf '%s\\n' '[运行环境：最多 64 个进程，列为 PID、PPID、进程名]'\nLC_ALL=C ps -e -o pid,ppid,comm | head -n 65 || :\n"
        content = f"{shebang}\n{snapshot}{remaining}" if shebang.startswith("#!") else snapshot + operation
    return content


def _custom_timeout(requested, origin, reply, pending, user_text):
    if origin and origin.timeout is not None:
        return origin.timeout
    if reply and reply.get("decision") in {"confirm", "cancel"} and pending.get("timeout") is not None:
        return pending["timeout"]
    try:
        value = int(requested or CUSTOM_TIMEOUT_SECONDS)
    except (TypeError, ValueError):
        return CUSTOM_TIMEOUT_SECONDS
    if value == pending.get("timeout") or str(value) in user_text:
        return value
    return CUSTOM_TIMEOUT_SECONDS


def _custom_preflight_issue(script_type, content):
    if script_type != "shell":
        return {"result": False, "error": "preflight_validation_failed", "message": "只读预检需要可校验的 Shell 脚本。"}
    if issue := probe_file_redirect_issue(content):
        return {"result": False, "error": "preflight_file_redirect", "message": issue}
    if issue := validate_read_only_probe(content):
        return {"result": False, "error": "preflight_validation_failed", "message": issue}
    return None


def _recover_or_reject_custom_reply(user_info, session_key, reply, pending, *, script_type, content, source, target_ids, timeout, prepare_followup):
    recovering = isinstance(reply, dict) and reply.get("recovery_only") is True
    if reply is not None and (not isinstance(reply, dict) or not reply.get("id") or reply["id"] != pending.get("id") or recovering):
        if recovering and not prepare_followup and reply.get("decision") == "confirm":
            recovered = _recover_approved_script(
                user_info,
                session_key,
                reply,
                script_type=script_type,
                content=content,
                source=source,
                target_ids=target_ids,
                timeout=timeout,
            )
            if recovered is not None:
                return recovered
        return {"result": False, "message": "确认卡已失效，请重新获取当前脚本的确认卡。"}
    return None


def _submit_confirmed_custom_script(
    user_info,
    session_key,
    key,
    body,
    pending,
    *,
    prepare_followup,
    confirmed_rerun,
    post_change_of,
    ask,
    prompt,
):
    body["danger_confirmed"] = pending.get("stage") == "danger" or pending.get("danger_confirmed", False)
    confirmation = pending["options"][0]
    if not prepare_followup and (approved_key := _approved_submit_key(session_key, pending.get("id"))):
        body["approved_submit_key"] = approved_key
    # 先消耗本次确认。已消耗的确认只允许找回原作业。
    cache.delete(key)
    submit_options = {"post_change_of": post_change_of} if post_change_of is not None else {}
    result = _submit_script(user_info, session_key, body, confirmation, confirmed_rerun or pending.get("stage") == "rerun", **submit_options)
    if post_change_of is not None and isinstance(result, dict) and (result.get("code") == "confirm" or result.get("ask")):
        return {"result": False, "message": "只读复核需要额外的作业平台授权，未提交复核作业。"}
    if isinstance(result, dict) and result.get("code") == "confirm":
        rules = "、".join(result.get("rules") or [])
        question = f"当前脚本命中高危规则：{rules}。\n{prompt}"
        return ask(question, ["确认高危执行", "取消"], stage="danger", result=result)
    if isinstance(result, dict) and result.get("ask"):
        return ask(
            f"{result['question']}\n{prompt}",
            result["options"],
            stage="rerun",
            danger_confirmed=body["danger_confirmed"],
            result=result,
        )
    return result


def _custom_script_input_issue(script_type, operation, verification, diagnostics, transition_probe, prepare_followup):
    if script_type not in {"shell", "python", "powershell", "bat"} or not operation:
        return {"result": False, "message": "请提供有效的脚本类型和非空脚本内容。"}
    if transition_probe and (not verification or prepare_followup):
        return {"result": False, "message": "前后标识比对需要独立的状态核验段，并且只能用于操作脚本。"}
    if (verification or diagnostics) and script_type != "shell":
        return {"result": False, "message": "只有生成的 Shell 作业支持分段核验和诊断，其他脚本类型请提供完整脚本。"}
    if prepare_followup and (verification or diagnostics):
        return {"result": False, "error": "preflight_validation_failed", "message": "只读预检只填写主脚本，核验和诊断应在正式作业中提供。"}
    return None


def run_custom_script(
    config,
    *,
    script_type,
    script_content,
    target_source,
    target_ids,
    danger_confirmed=False,
    confirmed_rerun=False,
    name="",
    timeout=CUSTOM_TIMEOUT_SECONDS,
    transition_probe="",
    verification_script="",
    diagnostic_script="",
    prepare_followup=False,
    execution_method_quote="",
    requires_execution_evidence=False,
    include_process_tree=None,
):
    user_info, session_key, configurable = session_context(config)
    source, target_ids = _selected_target_scope(configurable, user_info, target_source, target_ids, use_explicit_batch=True)
    target_ids = _recovery_target_ids(configurable, source, target_ids)
    user_text = current_user_text(config, session_key).strip()
    operation = str(script_content or "").strip()
    verification = verification_script.strip()
    diagnostics = diagnostic_script.strip()
    transition_probe = transition_probe.strip()
    if issue := _custom_script_input_issue(script_type, operation, verification, diagnostics, transition_probe, prepare_followup):
        return issue
    content = _custom_script_content(operation, verification, diagnostics, transition_probe, script_type, prepare_followup, include_process_tree)
    key_material = json.dumps([user_info, session_key], ensure_ascii=False, sort_keys=True)
    key = "opspilot:job-custom-confirm:" + hashlib.sha256(key_material.encode()).hexdigest()
    lock_key = key + ":submitting"
    if not cache.add(lock_key, True, timeout=360):
        return {"result": False, "message": "该脚本正在提交或等待结果，请勿重复执行。"}
    try:
        pending = cache.get(key) or {}
        origin = job_followup_receipt.get()
        reply = None if origin else configurable.get("job_confirmation_reply")
        reply_issue = _recover_or_reject_custom_reply(
            user_info,
            session_key,
            reply,
            pending,
            script_type=script_type,
            content=content,
            source=source,
            target_ids=target_ids,
            timeout=timeout,
            prepare_followup=prepare_followup,
        )
        if reply_issue is not None:
            return reply_issue
        timeout_value = _custom_timeout(timeout, origin, reply, pending, user_text)
        post_change_of = origin.task_id if origin and origin.post_change_check else pending.get("post_change_of") if reply else None
        if post_change_of is not None and (not prepare_followup or verification or diagnostics):
            return {"result": False, "message": "变更后复核只允许执行确认卡上的单段只读查询。"}
        phase = "postcheck" if post_change_of is not None else (("supplement" if origin else "preflight") if prepare_followup else "operation")
        requests = configurable.get("user_requests")
        task_requests = requests if isinstance(requests, (list, tuple)) and requests else (user_text,)
        job_name = resolve_job_title(
            name,
            user_text=user_text,
            pending_title=pending.get("name", "") if reply else "",
            phase=phase,
            script=content,
            task_requests=task_requests,
        )
        body = {
            "mode": "custom",
            "script_type": script_type,
            "script_content": content,
            "target_source": source,
            "target_ids": target_ids,
            "name": job_name,
            "timeout": timeout_value,
            "danger_confirmed": False,
        }
        params = {"timeout": timeout_value}
        if prepare_followup:
            params["prepare_followup"] = True
        if post_change_of is not None:
            params["post_change_of"] = post_change_of
        try:
            primary_only = bool(origin or configurable.get("_selected_job_target")) or "_opspilot_target_lookup_id" in configurable
            target_ids, binding = _custom_target_scope(user_info, body, params, pending, reply, primary_only=primary_only)
        except JobToolError as exc:
            return exc.as_result()
        if configurable.get("_opspilot_require_job_target_choice") and not (origin or reply or configurable.get("_selected_job_target")):
            picker = _inferred_job_target_picker(configurable, binding, user_text)
            if picker:
                return picker
        body["target_ids"] = target_ids
        fingerprint = _fingerprint("custom-confirm", {**body, "params": params})
        same_proposal = bool(pending and fingerprint == pending.get("fingerprint"))
        if reply and same_proposal:
            phase = pending.get("phase", phase)
        elif reply and post_change_of is not None:
            return {"result": False, "message": "该只读复核的脚本或目标已变化，原确认卡无法授权。"}
        elif reply:
            job_name = resolve_job_title(name, user_text=user_text, pending_title="", phase=phase, script=content, task_requests=task_requests)
            body["name"] = job_name
            fingerprint = _fingerprint("custom-confirm", {**body, "params": params})
        target_labels = _script_target_labels(binding, configurable.get("_selected_job_target"))
        ask = partial(
            _ask_custom_script,
            key,
            fingerprint,
            body,
            target_binding=binding,
            target_labels=target_labels,
            phase=phase,
            post_change_of=post_change_of,
        )
        decision = reply.get("decision") if reply else "unclear"
        if same_proposal and decision == "cancel":
            cache.delete(key)
            message = "已取消本次只读复核。原作业的核验结论仍以原回执为准。" if post_change_of is not None else "已取消本次脚本执行。"
            return {"result": True, "status": "cancelled", "message": message}
        if prepare_followup and (issue := _custom_preflight_issue(script_type, content)):
            return issue
        requires_evidence = requires_execution_evidence or transition_probe or requested_service_restart(task_requests[:1])
        if requires_evidence and not (prepare_followup or same_proposal):
            preparation_verified = origin and (origin.status == STATUS_SUCCESS or origin.verified_preparation)
            if not (preparation_verified or _user_supplied_method(user_text, operation, execution_method_quote)):
                return {
                    "result": False,
                    "error": "preflight_required",
                    "message": (
                        "本次操作依赖尚未核实的执行前提。请对同一目标使用精简的只读脚本，只核实会影响下一步操作的事实。"
                        "设置 prepare_followup=true，留空 verification_script 和 diagnostic_script，再根据实际回执起草正式作业。"
                    ),
                    "next_arguments": {"target_source": target_source, "target_ids": target_ids, "prepare_followup": True},
                }
        if (verification or diagnostics) and not origin:
            from apps.opspilot.services.job_followup_validation import check_shell_syntax

            syntax_issue = check_shell_syntax(
                {
                    "script_type": script_type,
                    "script_content": operation,
                    "verification_script": verification,
                    "diagnostic_script": diagnostics,
                    "transition_probe": transition_probe,
                }
            )
            if syntax_issue:
                return {"result": False, "error": "script_validation_failed", "message": syntax_issue.reason}
        target_description = f"已选目标：{'、'.join(target_labels)}\n" if target_labels else f"作业目标编号：{target_ids}\n"
        shown_name = re.sub(r"([\\`*_{}\[\]<>()])", r"\\\1", job_name)
        prompt = f"待确认作业：{shown_name}\n{target_description}{script_type} 脚本（超时 {timeout_value} 秒）\n```{script_type}\n{content}\n```"
        execution_option = _PROBE_CONFIRM_OPTIONS.get(phase, "确认执行")
        if origin:
            outcome = "执行失败" if origin.status == STATUS_FAILED else "探测完成"
            if pending:
                return {"result": False, "message": "会话中已有新的待确认脚本，请查看最新的确认卡。"}
            return ask(f"作业 #{origin.task_id} {outcome}。\n{prompt}", [execution_option, "取消"])
        if not same_proposal or decision != "confirm":
            if same_proposal and pending.get("question"):
                return ask(
                    pending["question"],
                    pending["options"],
                    stage=pending["stage"],
                    danger_confirmed=pending.get("danger_confirmed", False),
                )
            confirmation = "确认执行新脚本" if pending and not same_proposal else execution_option
            return ask(prompt, [confirmation, "取消"])

        return _submit_confirmed_custom_script(
            user_info,
            session_key,
            key,
            body,
            pending,
            prepare_followup=prepare_followup,
            confirmed_rerun=confirmed_rerun,
            post_change_of=post_change_of,
            ask=ask,
            prompt=prompt,
        )
    finally:
        cache.delete(lock_key)


def _overwrite_strategy(user_text: str):
    """只认当前这句。更早的「覆盖」或「跳过」不能替这一次分发做选择。"""

    overwrite = "覆盖" in user_text or re.search(r"(?i)(?<![A-Za-z])overwrite(?![A-Za-z])", user_text or "")
    skip = "跳过" in user_text or re.search(r"(?i)(?<![A-Za-z])skip(?![A-Za-z])", user_text or "")
    if overwrite and not skip:
        return "overwrite"
    if skip and not overwrite:
        return "skip"
    return None


# 路径按最长连续片段截取，父目录不能从更长路径里截出来。
_UNIX_PATH_TOKEN = re.compile(r"(?<![A-Za-z0-9./])(/(?:[\w.@+-]+/)*[\w.@+-]+)")
_WIN_PATH_TOKEN = re.compile(r"(?<![A-Za-z0-9\\])([A-Za-z]:\\(?:[^\\/:*?\"<>|\s]+\\)*[^\\/:*?\"<>|\s]*)")
_PATH_EDGE = ".,;:，。、)）]】\"'`"


def _normalize_stated_path(path: str) -> str:
    text = str(path or "").strip().strip("`\"'")
    text = text.rstrip(_PATH_EDGE)
    if len(text) > 1:
        text = text.rstrip("/\\")
    return text


def _path_tokens(text: str) -> list[str]:
    if not text:
        return []
    found = []
    for pattern in (_UNIX_PATH_TOKEN, _WIN_PATH_TOKEN):
        for match in pattern.findall(text):
            token = _normalize_stated_path(match)
            if token and token not in found:
                found.append(token)
    return found


def _earlier_statements(current: str, statements: list[str]) -> list[str]:
    """去掉排在最前的当前这句，剩下的是更早的用户原话。"""

    skipped = False
    current_text = (current or "").strip()
    earlier = []
    for text in statements or []:
        if not isinstance(text, str):
            continue
        if not skipped and text.strip() == current_text:
            skipped = True
            continue
        earlier.append(text)
    return earlier


def _just_confirmed_path_tokens(current: str, statements: list[str]) -> list[str]:
    """当前这句在确认路径时，只接受最近一句里说清的完整路径，不接受更早的路径。"""

    text = current or ""
    if not re.search(r"确认路径|就用这个路径|使用这个路径|目标路径就", text):
        return []
    for statement in _earlier_statements(text, statements):
        tokens = _path_tokens(statement)
        if tokens:
            return tokens
    return []


def _target_path_accepted(path: str, current: str, statements: list[str]) -> bool:
    """目标路径必须是当前这句里的完整路径，或与某一句用户原话整句相同。

    模型传入的更短父目录、以及只在更早长句里出现过的路径，都不能通过。
    """

    wanted = _normalize_stated_path(path)
    if not wanted:
        return False
    current_tokens = _path_tokens(current)
    if wanted in current_tokens:
        return True
    if current_tokens:
        return False
    for text in _earlier_statements(current, statements):
        if _normalize_stated_path(text) == wanted:
            return True
    return wanted in _just_confirmed_path_tokens(current, statements)


def _staged_reason(session_key: str) -> str:
    return f"{DISTRIBUTE_STAGE_REASON_PREFIX}{session_key}"[:255]


def _staged_queryset(owner_key, team_id, session_key):
    return ChatAttachment.objects.filter(
        owner_key=owner_key,
        team_id=str(team_id),
        failure_reason=_staged_reason(session_key),
        created_at__gt=timezone.now() - timedelta(days=STAGED_FILE_DAYS),
    )


def list_staged_distribute_files(*, owner_key, team_id, session_key):
    """只返回当前用户、当前组织、当前会话的文件名。不含正文。"""

    if not session_key:
        return []
    rows = _staged_queryset(owner_key, team_id, session_key).order_by("id")
    return [{"id": row.id, "name": row.original_name, "size": row.size} for row in rows]


_NAMED_FILE = re.compile(r"(?<![\w.])([\w.-]+\.[A-Za-z][A-Za-z0-9]{0,7})(?![\w.])")


def _chat_history_user_texts(config) -> list[str]:
    """技能测试没有会话记录，上一句只留在请求的 chat_history 里。"""

    configurable = configurable_from_config(config)
    graph_request = configurable.get("graph_request")
    history = getattr(graph_request, "chat_history", None) if graph_request is not None else None
    if history is None:
        history = configurable.get("chat_history") or []
    texts = []
    for item in history or []:
        if isinstance(item, dict):
            event = item.get("event") or item.get("role") or ""
            message = item.get("message") or item.get("content") or ""
        else:
            event = getattr(item, "event", "") or getattr(item, "role", "") or ""
            message = getattr(item, "message", "") or getattr(item, "content", "") or ""
        if str(event).strip().lower() in {"user", "human"} and isinstance(message, str):
            texts.append(message)
    return texts


def _mentions_other_filename(texts, staged_name: str) -> bool:
    staged = staged_name.casefold()
    for text in texts:
        for match in _NAMED_FILE.findall(text or ""):
            if match.casefold() != staged:
                return True
    return False


def _parse_file_ids(raw):
    if isinstance(raw, str):
        raw = [item for item in raw.split(",") if item.strip()]
    try:
        return [int(item) for item in raw or []]
    except (TypeError, ValueError):
        return None


def _staged_files(user_info, session_key, file_ids, user_text, statements=None):
    owner = _owner_key(user_info)
    queryset = _staged_queryset(owner, user_info["team"], session_key)
    texts = []
    for item in [user_text, *(statements or [])]:
        if isinstance(item, str) and item.strip() and item not in texts:
            texts.append(item)
    if file_ids:
        rows = list(queryset.filter(id__in=file_ids))
        if len(rows) != len(set(file_ids)):
            return None, {"result": False, "message": "暂存文件不在当前用户的当前会话里"}
    else:
        available = list(queryset.order_by("id"))
        rows = [row for row in available if row.original_name and any(row.original_name in text for text in texts)]
        names = [row.original_name for row in rows]
        if len(names) != len(set(names)):
            return None, {
                "ask": True,
                "question": "有多个同名暂存文件，请选择文件编号。",
                "options": [f"{row.id}:{row.original_name}" for row in rows],
            }
        if not rows and len(available) == 1 and not _mentions_other_filename(texts, available[0].original_name):
            rows = available
        if not rows and len(available) > 1:
            return None, {
                "ask": True,
                "question": "请说明要分发哪个文件。",
                "options": [row.original_name for row in available],
            }
        if not rows:
            return None, {"result": False, "message": "当前会话没有可分发的暂存文件"}
    files = []
    for row in rows:
        with row.file.open("rb") as handle:
            files.append((row.original_name, handle.read()))
    return (rows, files), None


def _publish_job_file(file_key: str, data: bytes, filename: str) -> None:
    """确认分发后才连接对象存储。启动 OpsPilot 不加载作业应用，也不连接这条通道。"""

    from asgiref.sync import async_to_sync

    from apps.rpc.jetstream import JetStreamService

    async def _put():
        service = JetStreamService()
        await service.connect()
        try:
            await service.put(file_key, data, description=filename)
        finally:
            await service.close()

    async_to_sync(_put)()


def _discard_job_file(file_key: str) -> None:
    """提交被拒绝时删掉刚放入的对象。只在这次失败时连接对象存储。"""

    from asgiref.sync import async_to_sync

    from apps.rpc.jetstream import JetStreamService

    async def _delete():
        service = JetStreamService()
        await service.connect()
        try:
            await service.delete(file_key)
        finally:
            await service.close()

    try:
        async_to_sync(_delete)()
    except Exception as exc:
        logger.warning(
            "event=opspilot_job_file_discard_failed failed_stage=distribute error_type=%s",
            type(exc).__name__,
        )


def _commit_distribution(user_info, body, files):
    prepared = _rpc(
        ACTION_DISTRIBUTE,
        user_info,
        {**body, "prepare": True},
        files=[{"name": name, "size": len(data)} for name, data in files],
    )
    if not prepared.get("result") or prepared.get("code") != "ready":
        return prepared
    published = []
    entries = []
    try:
        for name, data in files:
            file_key = new_job_file_key(name)
            _publish_job_file(file_key, data, name)
            published.append(file_key)
            entries.append({"name": name, "file_key": file_key})
    except Exception as exc:
        logger.warning(
            "event=opspilot_job_file_publish_failed failed_stage=distribute error_type=%s",
            type(exc).__name__,
        )
        for file_key in published:
            _discard_job_file(file_key)
        return {"result": False, "message": "文件写入作业平台失败"}
    created = _rpc(ACTION_DISTRIBUTE, user_info, body, files=entries)
    # 调度失败或响应丢失时作业记录可能已经引用这些对象，不能删。
    if not created.get("result") and created.get("code") != "dispatch_failed" and created.get("message") != "作业平台暂时不可用":
        for file_key in published:
            _discard_job_file(file_key)
    return created


def distribute_staged_files(
    config,
    *,
    file_ids=None,
    target_source="",
    target_ids=None,
    target_path="",
    danger_confirmed=False,
    name="",
):
    user_info, session_key, configurable = session_context(config)
    user_text = current_user_text(config, session_key)
    source, target_ids = _selected_target_scope(configurable, user_info, target_source, target_ids)
    statements = user_statement_texts(config, session_key)
    server_ids = _parse_file_ids(configurable.get("distribute_file_ids") or [])
    if server_ids:
        selected = server_ids
    else:
        parsed = _parse_file_ids(file_ids or [])
        # 模型编的编号不能挡住按文件名或本会话唯一文件继续找。
        selected = parsed if parsed else []
    loaded, error = _staged_files(user_info, session_key, selected, user_text, statements)
    if error:
        return error
    rows, files = loaded
    path = str(target_path or "").strip()
    if not _target_path_accepted(path, user_text, statements):
        return {"ask": True, "question": "请给出文件要放到的目标路径。", "options": []}
    strategy = _overwrite_strategy(user_text)
    if strategy is None:
        return {
            "ask": True,
            "question": "分发前不会检查目标磁盘。如果目录里已经有同名文件，覆盖还是跳过？",
            "options": ["覆盖", "跳过"],
        }
    body = {
        "target_source": source,
        "target_ids": target_ids,
        "target_path": path,
        "overwrite_strategy": strategy,
        "name": name or rows[0].original_name,
        "danger_confirmed": _danger_confirmed(danger_confirmed, user_text, _clicked_tool_question(configurable)),
    }
    fingerprint = _fingerprint("file", body, file_ids=[row.id for row in rows])
    existing = _existing_anchor(user_info, session_key, fingerprint, False, user_text)
    if isinstance(existing, dict) and existing.get("reuse"):
        result = _call(ACTION_QUERY, user_info, {"task_id": existing["reuse"].task_id})
        if result.get("result"):
            return _file_tool_result(existing["reuse"], result["data"])
        return _file_result_when_query_fails(existing["reuse"])
    created = _commit_distribution(user_info, body, files)
    if not created.get("result"):
        if created.get("code") in {"need_path", "need_overwrite", "confirm", "forbidden"}:
            return created
        return "失败"
    anchor = _remember(
        user_info,
        session_key,
        task_id=created["data"]["task_id"],
        kind=KIND_FILE,
        fingerprint=fingerprint,
        status=STATUS_PENDING,
    )
    _publish_job_submitted(anchor.task_id)
    result, elapsed = _poll(user_info, anchor.task_id)
    if not result.get("result"):
        return _file_result_when_query_fails(anchor, elapsed)
    data = result["data"]
    output = _file_tool_result(anchor, data, elapsed)
    if data.get("status") in TERMINAL_STATUSES:
        emit_from_tool(
            JOB_OUTPUT_NAME,
            {"task_id": anchor.task_id, "status": output, "kind": KIND_FILE, "result_url": _job_result_url(anchor.task_id)},
        )
    return output


def list_job_executions(config, **filters):
    return _call(ACTION_LIST_EXECUTIONS, _job_user_info(config), {key: value for key, value in filters.items() if value is not None})


def query_job(config, task_id=None):
    user_info, session_key, _configurable = session_context(config)
    anchor = _find_note(user_info, session_key, task_id=task_id) if task_id else None
    if task_id is None:
        anchor = _find_note(user_info, session_key)
    if anchor is None and not task_id:
        return {"result": False, "message": "当前会话没有作业"}
    result = _call(ACTION_QUERY, user_info, {"task_id": task_id if task_id else anchor.task_id})
    if anchor is None:
        if not result.get("result"):
            return result
        data = result["data"]
        if data.get("job_type") == "file_distribution":
            return _file_tool_result(None, data)
        payload = _prepare_display(data)
        _publish_display(payload)
        return _model_script_json(payload)
    if anchor.kind == KIND_SCRIPT and not result.get("result"):
        payload = {
            "task_id": anchor.task_id,
            "status": "仍在执行",
            "targets": [],
            "result_url": _job_result_url(anchor.task_id),
        }
        _publish_display(payload)
        _store_display(anchor, payload)
        return _model_script_json(payload)
    if not result.get("result"):
        return {"task_id": anchor.task_id, "status": "仍在执行"}
    data = result["data"]
    anchor.status = data["status"]
    if anchor.kind == KIND_SCRIPT:
        payload = _prepare_display(data, job_name=anchor.record.get("job_name"))
        _publish_display(payload)
        _store_display(anchor, payload)
        return _model_script_json(payload)
    return _file_tool_result(anchor, data)


def schedule_job_watch(config, task_id=None, interval_minutes=DEFAULT_WATCH_MINUTES):
    user_info, session_key, _configurable = session_context(config)
    user_text = current_user_text(config, session_key)
    if "定时检查" not in user_text:
        return {
            "ask": True,
            "question": "作业还没结束。要不要按间隔继续查看同一个作业号？不会重新执行。",
            "options": ["定时检查", "不用检查"],
        }
    try:
        interval = int(interval_minutes or DEFAULT_WATCH_MINUTES)
    except (TypeError, ValueError):
        interval = DEFAULT_WATCH_MINUTES
    if interval != DEFAULT_WATCH_MINUTES and str(interval) not in user_text:
        interval = DEFAULT_WATCH_MINUTES
    interval = min(max(interval, 1), WATCH_HOURS * 60)
    anchor = _find_note(user_info, session_key, task_id=task_id) if task_id else None
    if anchor is None and not task_id:
        anchor = _find_note(user_info, session_key)
    if anchor is None:
        return {"result": False, "message": "当前会话没有可检查的脚本作业"}
    deadline = anchor.submitted_at + timedelta(hours=WATCH_HOURS)
    if timezone.now() >= deadline or anchor.status in TERMINAL_STATUSES:
        return {"result": False, "message": "作业已经结束或超过检查期限"}
    anchor.record["watch"] = {
        "interval_minutes": interval,
        "next_run_at": _iso(timezone.now() + timedelta(minutes=interval)),
        "deadline_at": _iso(deadline),
        "active": True,
    }
    anchor.save()
    return {"task_id": anchor.task_id, "status": "已安排定时检查", "interval_minutes": interval}


def latest_display_payload(task_id, *, memory_only=False):
    """界面回写展示块。刚提交的结果先走内存，没有时再查会话。AGUI 流在异步线程里，同步查库要换到独立线程。"""

    try:
        key = int(task_id)
    except (TypeError, ValueError):
        return None
    pending = _PENDING_DISPLAYS.pop(key, None)
    if pending is not None or memory_only:
        return pending
    try:
        asyncio.get_running_loop()
        in_async = True
    except RuntimeError:
        in_async = False
    if not in_async:
        return _latest_display_payload(task_id)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_latest_display_payload, task_id).result()


def _latest_display_payload(task_id):
    close_old_connections()
    try:
        try:
            task_mark = f'"task_id": {int(task_id)}'
        except (TypeError, ValueError):
            return None
        message = (
            SkillConversationMessage.objects.filter(content__contains=task_mark).filter(content__contains=JOB_OUTPUT_NAME).order_by("-id").first()
        )
        if message is None:
            return None
        parsed = _parse_note_content(message.content)
        if parsed is None:
            return None
        return parsed[1]
    finally:
        close_old_connections()


def _due_notes(now):
    queryset = SkillConversationMessage.objects.filter(
        role=SkillConversationMessage.ROLE_ASSISTANT,
        created_at__gte=now - timedelta(hours=WATCH_HOURS + 1),
        content__contains=JOB_RECORD_MARK,
    ).order_by("id")
    due = []
    for message in queryset:
        parsed = _parse_note_content(message.content)
        if parsed is None:
            continue
        record, output = parsed
        watch = record.get("watch")
        if not isinstance(watch, dict) or watch.get("active") is not True:
            continue
        try:
            next_run_at = _parse_iso(watch.get("next_run_at"))
        except (TypeError, ValueError):
            continue
        if next_run_at <= now:
            due.append(_JobNote(message, record, output))
    return due


def scan_job_watches(now=None):
    """到期后只查询原作业号，把终态写进会话，不调用模型。"""

    now = now or timezone.now()
    checked = 0
    for note in _due_notes(now):
        checked += 1
        watch = note.record["watch"]
        user_info = {
            "user": note.record["user"],
            "domain": note.record["domain"],
            "team": note.record["team"],
            "include_children": False,
        }
        try:
            result = _call(ACTION_QUERY, user_info, {"task_id": note.task_id})
        except Exception as exc:
            logger.warning(
                "event=opspilot_job_watch_failed failed_stage=query task_id=%s error_type=%s",
                note.task_id,
                type(exc).__name__,
            )
            watch["next_run_at"] = _iso(now + timedelta(minutes=int(watch["interval_minutes"])))
            note.save()
            continue
        if not result.get("result"):
            watch["next_run_at"] = _iso(now + timedelta(minutes=int(watch["interval_minutes"])))
            note.save()
            continue
        data = result["data"]
        terminal = data["status"] in TERMINAL_STATUSES
        try:
            deadline_at = _parse_iso(watch["deadline_at"])
        except (TypeError, ValueError):
            deadline_at = note.submitted_at + timedelta(hours=WATCH_HOURS)
        if terminal or now >= deadline_at:
            watch["active"] = False
            _write_script_display(user_info, note.session_key, data, note=note)
        else:
            watch["next_run_at"] = _iso(now + timedelta(minutes=int(watch["interval_minutes"])))
            note.status = data["status"]
            note.save()
    return checked


def _max_upload_bytes() -> int:
    try:
        megabytes = int(os.getenv("JOB_MAX_UPLOAD_FILE_SIZE_MB", "1024"))
    except (TypeError, ValueError):
        megabytes = 1024
    return megabytes * 1024 * 1024


def stage_distribute_file(*, owner_key, team_id, session_key, filename, data: bytes):
    if not session_key:
        raise JobToolError("当前会话缺失，不能暂存文件")
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise JobToolError("文件内容为空")
    if len(data) > _max_upload_bytes():
        raise JobToolError("文件超过作业平台上传上限")
    safe_name = os.path.basename(str(filename or "").replace("\\", "/")).strip() or "file"
    # 不走对话附件的解析入口。状态保持失败，模型读不到正文；失败原因只用来认出这份暂存。
    return ChatAttachment.objects.create(
        file=ContentFile(bytes(data), name=safe_name[:255]),
        original_name=safe_name[:255],
        mime_type="application/octet-stream",
        size=len(data),
        status=ChatAttachment.STATUS_FAILED,
        parsed_text="",
        failure_reason=_staged_reason(session_key),
        owner_key=owner_key,
        team_id=str(team_id),
        conversation=_conversation_for_key(session_key),
    )


def cleanup_staged_files():
    expired = ChatAttachment.objects.filter(
        failure_reason__startswith=DISTRIBUTE_STAGE_REASON_PREFIX,
        created_at__lte=timezone.now() - timedelta(days=STAGED_FILE_DAYS),
    )
    removed = 0
    for row in expired.iterator():
        if row.file:
            row.file.delete(save=False)
        row.delete()
        removed += 1
    return removed


def owned_distribute_ids(raw_ids, *, owner_key, team_id, session_key):
    try:
        ids = [int(item) for item in raw_ids or []]
    except (TypeError, ValueError):
        return []
    if not ids or not session_key:
        return []
    return list(_staged_queryset(owner_key, team_id, session_key).filter(id__in=ids).values_list("id", flat=True))


def skill_has_job_mgmt(skill) -> bool:
    for tool in getattr(skill, "tools", None) or []:
        if not isinstance(tool, dict):
            continue
        params = tool.get("params") if isinstance(tool.get("params"), dict) else {}
        if tool.get("name") in {"job_mgmt", "openapi_http"} or params.get("url") in {"langchain:job_mgmt", "langchain:openapi_http"}:
            return True
        if tool.get("id") in (-12, -14):
            return True
    return False
