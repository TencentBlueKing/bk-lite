"""智能体渠道对话：鉴权、会话持久化、SSE 执行。"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from asgiref.sync import sync_to_async
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Case, CharField, Count, Exists, F, OuterRef, Q, Value, When
from django.http import StreamingHttpResponse
from django.utils import timezone as django_timezone
from django.utils.dateparse import parse_datetime

from apps.base.models import UserAPISecret
from apps.core.logger import opspilot_logger as logger
from apps.core.utils.team_utils import get_current_team
from apps.opspilot.enum import SKILL_CHANNEL_SKIP_ORG_CHECK, SkillChannelChoices
from apps.opspilot.memory.identity import is_system_user_uuid, resolve_owner_identity, split_external_user_id
from apps.opspilot.metis.llm.chain.entity import is_ephemeral_agui_custom_event
from apps.opspilot.metis.llm.chain.token_utils import count_text_tokens
from apps.opspilot.metis.llm.common.llm_client_factory import DEFAULT_CHAT_TEMPERATURE
from apps.opspilot.models import ChatAttachment, LLMSkill, MemorySpace, SkillChannel, SkillConversation, SkillConversationMessage
from apps.opspilot.services.caller_identity import CALLER_IDENTITY_CONFIG_KEY, CallerIdentityError, capture_caller_identity
from apps.opspilot.services.chat_attachment_service import (
    ChatAttachmentError,
    attachment_token_budget,
    bind_attachments,
    compose_user_message,
    history_document_suffixes,
    load_sendable_attachments,
    normalize_attachment_ids,
)
from apps.opspilot.services.conversation_skill_package import AUTHORING_EXTRA_KEY, authoring_context
from apps.opspilot.services.history_service import HistoryService
from apps.opspilot.services.job_output_text import model_visible_text
from apps.opspilot.services.ppt_master_runtime import remove_conversation_workspace
from apps.opspilot.services.skill_channel_aibot import append_short_connection_file_links
from apps.opspilot.services.skill_channel_service import channel_allows_team, resolve_ops_pilot_guest_id
from apps.opspilot.services.skill_channel_tool_organization import (
    OrganizationChoiceRequired,
    append_binding_notice,
    attach_server_tool_actor,
    begin_im_turn,
)
from apps.opspilot.services.skill_memory_service import (
    annotate_pending_memory_rounds,
    inject_skill_memory_prompt,
    maybe_schedule_skill_memory_write,
    pending_rounds_for_conversation,
    resolve_skill_conversation_memory_space,
    resolve_skill_memory_model_id,
    snapshot_pending_messages,
)
from apps.opspilot.services.skill_package.runtime import build_skill_package_prompt, build_skill_package_strategy, hydrate_skill_packages
from apps.opspilot.services.user_text_limit import refusal_for_user_text
from apps.opspilot.services.wiki.chat_material_service import actor_for_platform_user, external_actor
from apps.opspilot.services.wiki.parsed_media_service import (
    _STORED_MEDIA_PROXY_URL_RE,
    history_media_proxy_url,
    locator_from_stored_media_url,
    resign_stored_media_urls,
)
from apps.opspilot.services.workflow_attachment_service import refresh_attachment_download_urls
from apps.opspilot.utils.agui_chat import stream_agui_chat
from apps.opspilot.utils.auto_mode import parse_auto_command
from apps.opspilot.utils.prompt_utils import merge_skill_params
from apps.opspilot.utils.skill_execution_params import resolve_request_tools
from apps.opspilot.utils.sse_chat import create_error_stream_response
from apps.opspilot.utils.stream_common import OpspilotEventStream
from apps.system_mgmt.models import User as SystemUser

PAGE_CONTEXT_TEXT_BUDGET = 8000
PAGE_CONTEXT_MAX_IMAGES = 6
PAGE_CONTEXT_MAX_IMAGE_CHARS = 500 * 1024
PAGE_CONTEXT_GUIDE = (
    "以下是用户当前正在查看的页面快照，仅当问题与页面相关时参考。"
    "快照只说明当前屏幕上的筛选项、对象和可见行，不是工具查询结果，也不能代替全量数据。"
    "问题需要指标、趋势、告警、日志或全部对象时，仍须调用对应工具，禁止因已有快照就跳过工具。"
    "快照里的时间范围和 KPI 只用于对齐用户正在看的图表；数值结论以工具结果为准。"
    "禁止沿用对话历史里过期的时间窗描述。"
    "若缺少查询对象、对象类型、时间范围或要看的指标/告警类型，必须调用 request_user_choice 让用户选择，"
    "禁止编造 uvx、CLI 或其它替代排查方案。"
)
PAGE_CONTEXT_FOCUSED_GUIDE = (
    "本轮用户问题是「{question}」，已定位到图表{names}。"
    "只根据本轮问题回答这一问，不要沿用上一问的结论、表格、图表名或时间范围。"
    "页面快照用来确认图表名、时间筛选和可见标签，不能代替工具查询；需要指标或全量数据时仍须调用工具。"
    "截图上可能没有标题，以这段文字中的图表名、KPI 快照与「时间筛选/横轴」说明为准。"
    "问使用率或容量时，若已调用工具，以工具结果为准；没有工具结果时才用 KPI 快照里的「指标名: 数值」，"
    "不要把吞吐、流量或错误速率图当成占用百分比。"
    "禁止回答、复述或续写历史对话里已经分析过的其它图表。"
)
PAGE_CONTEXT_RANKING_GUIDE = (
    "本轮用户问题是「{question}」，已定位到图表{names}。"
    "只根据本轮问题回答这一问，不要沿用上一问的结论、表格、图表名或时间范围。"
    "页面快照用来确认图表名和可见标签，不能代替工具查询；需要全量排行时仍须调用工具。"
    "截图上可能没有标题，以这段文字中的图表名与「序列」里的排行项为准。"
    "问 Top 或排行时，有工具结果就用工具结果；否则按图表列出各挂载点或设备及其数值，"
    "不要只用 KPI 快照里的单一占用百分比代替排行。"
    "禁止回答、复述或续写历史对话里已经分析过的其它图表。"
)
PAGE_CONTEXT_CREDENTIAL_GUIDE = "用户本轮在询问凭据或密钥。" "禁止回答、复述、猜测或生成密码、SNMP community、token、Access Key 或其它凭据内容。" "只能说明不能讨论凭据，可继续回答非密钥的接入事实。"
PAGE_CONTEXT_METRIC_VALUE_CAP = 24
_CREDENTIAL_QUESTION_RE = re.compile(
    r"password|passwd|secret|token|community|access[_\s-]?key|api[_\s-]?key|密钥|密码|口令|凭据",
    re.I,
)
_NOTICE_PEOPLE_QUESTION_RE = re.compile(
    r"通知人|处理人|发给谁|通知谁|谁收|谁处理|谁通知|assignee|handler|notice.?user",
    re.I,
)
# ~600px 截图按 OpenAI high-detail 估算：ceil(600/512)^2 * 170 + 85
PAGE_CONTEXT_IMAGE_TOKEN_ESTIMATE = 765
# 单轮页面内容（快照+图）估算超限：拒绝问答；会话累计超限：提示新开会话。测试可 patch。
PAGE_CONTEXT_SINGLE_TURN_MAX_TOKENS = 20000
PAGE_CONTEXT_SESSION_MAX_TOKENS = 80000
PAGE_CONTEXT_TOO_LARGE_MESSAGE = "当前页面内容过多，无法进行问答"
PAGE_CONTEXT_SESSION_OVERFLOW_MESSAGE = "上下文过长，请新开会话"
ADMIN_CONVERSATION_PAGE_SIZE_MAX = 100
ADMIN_PERSON_LOOKUP_LIMIT = 200
ADMIN_MESSAGE_FETCH_MAX = 2000


class SkillChannelChatError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def lookup_skill_channel(channel_ref: int | str | uuid.UUID | None) -> SkillChannel:
    """按对外 public_id 或内部主键查找渠道；找不到则 404。"""
    if channel_ref is None or channel_ref == "":
        raise SkillChannelChatError("渠道不存在", status=404)
    if isinstance(channel_ref, uuid.UUID):
        try:
            return SkillChannel.objects.select_related("skill").get(public_id=channel_ref)
        except SkillChannel.DoesNotExist as exc:
            raise SkillChannelChatError("渠道不存在", status=404) from exc
    if isinstance(channel_ref, int) or (isinstance(channel_ref, str) and channel_ref.isdigit()):
        try:
            return SkillChannel.objects.select_related("skill").get(id=int(channel_ref))
        except SkillChannel.DoesNotExist as exc:
            raise SkillChannelChatError("渠道不存在", status=404) from exc
    try:
        public_id = uuid.UUID(str(channel_ref))
    except (ValueError, TypeError, AttributeError) as exc:
        raise SkillChannelChatError("渠道不存在", status=404) from exc
    try:
        return SkillChannel.objects.select_related("skill").get(public_id=public_id)
    except SkillChannel.DoesNotExist as exc:
        raise SkillChannelChatError("渠道不存在", status=404) from exc


def get_enabled_channel(channel_ref: int | str | uuid.UUID, expected_types: set[str] | None = None) -> SkillChannel:
    channel = lookup_skill_channel(channel_ref)
    if not channel.enabled:
        raise SkillChannelChatError("渠道已下线", status=403)
    if expected_types and channel.channel_type not in expected_types:
        raise SkillChannelChatError("渠道类型不匹配", status=400)
    return channel


def assert_org_access(channel: SkillChannel, team_id, group_list=None) -> None:
    if channel.channel_type in SKILL_CHANNEL_SKIP_ORG_CHECK:
        return
    if channel_allows_team(channel, team_id):
        return
    guest_id = resolve_ops_pilot_guest_id(group_list)
    if guest_id is not None and channel_allows_team(channel, guest_id):
        return
    raise SkillChannelChatError("当前组织无权使用该智能体渠道", status=403)


def authenticate_embedded(request) -> tuple[Any, int]:
    """Api-Authorization → UserAPISecret → (user-like, team)."""
    secret = request.META.get("HTTP_API_AUTHORIZATION") or request.headers.get("Api-Authorization")
    if not secret:
        raise SkillChannelChatError("缺少 Api-Authorization", status=401)
    user_secret = UserAPISecret.find_by_api_secret(secret)
    if not user_secret:
        raise SkillChannelChatError("无效的 API Secret", status=401)
    return user_secret, int(user_secret.team)


def saas_external_user_id(user) -> str:
    owner = resolve_owner_identity(user=user)
    if owner.user_id:
        return owner.user_id
    if owner.domain:
        return f"{owner.username}@{owner.domain}"
    return owner.username or ""


def owned_conversation(channel, external_user_id: str, conversation_id: int | None) -> SkillConversation | None:
    """重跑只读同一渠道、同一外部用户的会话。"""
    if type(conversation_id) is not int or conversation_id <= 0:
        return None
    channel_id = getattr(channel, "id", None)
    if not channel_id:
        return None
    return SkillConversation.objects.filter(
        pk=conversation_id,
        channel_id=channel_id,
        external_user_id=external_user_id or "",
    ).first()


def get_or_create_conversation(channel: SkillChannel, external_user_id: str, session_id: str | None = None) -> SkillConversation:
    if session_id:
        conv = SkillConversation.objects.select_related("channel", "skill", "skill__memory_space").filter(session_id=session_id).first()
        if conv:
            if conv.channel_id is None:
                raise SkillChannelChatError("无权使用该会话", status=403)
            if (conv.external_user_id or "") != (external_user_id or ""):
                raise SkillChannelChatError("无权使用该会话", status=403)
            if conv.skill_id != channel.skill_id:
                raise SkillChannelChatError("会话与当前智能体不匹配", status=400)
            return conv
    return SkillConversation.objects.create(
        session_id=session_id or uuid.uuid4().hex,
        skill=channel.skill,
        channel=channel,
        external_user_id=external_user_id or "",
    )


def persistable_user_message_text(user_message) -> str:
    """落库只用用户原文；多模态 list 抽出纯文本，避免把快照/图片写入 TextField。"""
    if isinstance(user_message, str):
        return user_message
    if isinstance(user_message, list):
        text, _images = HistoryService.process_user_message_and_images(user_message)
        return text if isinstance(text, str) else ""
    return str(user_message or "")


def _split_user_content(user_message) -> tuple[str, list[dict]]:
    if isinstance(user_message, list):
        text, image_urls = HistoryService.process_user_message_and_images(user_message)
        images = [{"type": "image_url", "image_url": url} for url in image_urls if url]
        return (text if isinstance(text, str) else ""), images
    return str(user_message or ""), []


def _section_priority(section) -> int:
    if not isinstance(section, dict):
        return 0
    try:
        return int(section.get("priority") or 0)
    except (TypeError, ValueError):
        return 0


def _caption_title(caption: str) -> str:
    return str(caption or "").split("；", 1)[0].strip()


def _normalize_chart_text(value: str) -> str:
    return "".join(str(value or "").split()).lower()


def _is_generic_chart_title(title: str) -> bool:
    text = str(title or "").strip()
    return (not text) or text == "图表" or bool(re.fullmatch(r"(value|series)\d*", text, re.I))


# 标题与问法常共用的主题词；图名级匹配不看图例，避免「CPU 使用时间」命中「资源使用趋势」里的 CPU 使用率。
_CHART_TOPIC_MARKERS = (
    "时间分布",
    "使用时间",
    "iowait",
    "cpu",
    "负载",
    "磁盘",
    "内存",
    "网络",
    "吞吐",
    "错误",
)
# 问法带了更细的度量词时，禁止只靠「磁盘/网络」这种粗主题命中另一类图（使用率 ≠ 吞吐）。
_CHART_QUALIFIERS = (
    "使用率",
    "吞吐",
    "错误",
    "时间分布",
    "使用时间",
    "负载",
)
_QUESTION_TITLE_ALIASES = (
    ("使用时间", "时间分布"),
    ("时间分布", "使用时间"),
)
# 避免 desktop/stop 这类词误伤；「磁盘使用率top」里的 top 仍算排行。
_RANKING_MARKER_RE = re.compile(r"(?:^|[^a-z])top(?:[^a-z]|$)|排行")


def _chart_qualifiers(text: str) -> set[str]:
    found = {item for item in _CHART_QUALIFIERS if item in text}
    if "使用时间" in found:
        found.add("时间分布")
    if "时间分布" in found:
        found.add("使用时间")
    return found


def _qualifiers_conflict(left: str, right: str) -> bool:
    left_quals = _chart_qualifiers(left)
    right_quals = _chart_qualifiers(right)
    return bool(left_quals and right_quals and left_quals.isdisjoint(right_quals))


def _has_ranking_marker(text: str) -> bool:
    return bool(_RANKING_MARKER_RE.search(_normalize_chart_text(text)))


def chart_title_matches_question(title: str, question: str) -> bool:
    t = _normalize_chart_text(title)
    q = _normalize_chart_text(question)
    if not t or _is_generic_chart_title(title) or len(q) < 2:
        return False
    if len(t) >= 2 and t in q:
        return True
    core = t[:-3] if t.endswith("top") else t
    if core.endswith("趋势"):
        core = core[:-2]
    if len(core) >= 2 and core in q:
        return True
    if 2 <= len(q) <= 12 and q in t:
        return True
    if any(alias in q and target in t for alias, target in _QUESTION_TITLE_ALIASES):
        return True
    if _qualifiers_conflict(t, q):
        return False
    question_quals = _chart_qualifiers(q)
    if question_quals and not (question_quals & _chart_qualifiers(t)):
        return False
    return any(marker in t and marker in q for marker in _CHART_TOPIC_MARKERS)


def _caption_series_matches_question(caption: str, question: str) -> bool:
    """序列里出现「磁盘使用率」这类完整度量时，允许命中综合趋势图。"""
    if _has_ranking_marker(question):
        return False
    cap = _normalize_chart_text(caption)
    q = _normalize_chart_text(question)
    if not cap or len(q) < 2:
        return False
    question_quals = _chart_qualifiers(q)
    if not question_quals or not (question_quals & _chart_qualifiers(cap)):
        return False
    if _qualifiers_conflict(cap, q):
        return False
    return any(marker in cap and marker in q for marker in _CHART_TOPIC_MARKERS)


def chart_matches_question(caption: str, question: str) -> bool:
    title = _caption_title(caption)
    if chart_title_matches_question(title, question):
        return True
    return _caption_series_matches_question(caption, question)


def _visible_chart_captions(snapshot: dict) -> list[str]:
    captions: list[str] = []
    for image in snapshot.get("images") or []:
        caption = str(image.get("caption") or "").strip()
        if caption and not _is_generic_chart_title(_caption_title(caption)):
            captions.append(caption)
    for section in snapshot.get("sections") or []:
        if section.get("id") != "visible-charts":
            continue
        for line in str(section.get("content") or "").splitlines():
            text = line.split(".", 1)[-1].strip() if "." in line[:4] else line.strip()
            if text and not _is_generic_chart_title(_caption_title(text)):
                captions.append(text)
    return captions


def _visible_chart_titles(snapshot: dict) -> list[str]:
    return [_caption_title(caption) for caption in _visible_chart_captions(snapshot)]


def _unique_titles(titles: list[str]) -> list[str]:
    seen: set[str] = set()
    kept: list[str] = []
    for title in titles:
        key = _normalize_chart_text(title)
        if not key or key in seen:
            continue
        seen.add(key)
        kept.append(title)
    return kept


def is_credential_question(question: str) -> bool:
    return bool(_CREDENTIAL_QUESTION_RE.search(str(question or "")))


def is_notice_people_question(question: str) -> bool:
    return bool(_NOTICE_PEOPLE_QUESTION_RE.search(str(question or "")))


def _page_context_guide(focused_titles: list[str], question: str = "", credential: bool = False) -> str:
    parts: list[str] = []
    if credential:
        parts.append(PAGE_CONTEXT_CREDENTIAL_GUIDE)
    titles = _unique_titles(focused_titles)
    if not titles:
        parts.append(PAGE_CONTEXT_GUIDE)
        return "\n".join(parts)
    names = "、".join(f"《{title}》" for title in titles)
    question_text = str(question or "").strip()
    if _has_ranking_marker(question_text) and any(_has_ranking_marker(title) for title in titles):
        parts.append(PAGE_CONTEXT_RANKING_GUIDE.format(question=question_text, names=names))
    else:
        parts.append(PAGE_CONTEXT_FOCUSED_GUIDE.format(question=question_text, names=names))
    return "\n".join(parts)


def _focused_titles_from_page_context(question: str, page_context) -> list[str]:
    snapshot = _sanitize_page_context(page_context)
    if not snapshot:
        return []
    snapshot = _focus_page_context(question, snapshot)
    return [str(title) for title in (snapshot.get("_focused_titles") or []) if title]


def _history_for_focused_charts(history: list[dict], focused_titles: list[str]) -> list[dict]:
    """本轮已点名图表时丢掉历史。

     每轮都会重新采集页面截图；保留历史会让模型复述上一问结论
    （含用户切换时间筛选后仍沿用旧时间窗）。未点名图表的追问仍保留历史。
    """
    if not focused_titles or not history:
        return history
    return []


def _parse_metric_series(content: str) -> list[dict] | None:
    text = str(content or "").strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return None
    return [item for item in data if isinstance(item, dict)]


def _metric_item_matches(item: dict, question: str) -> bool:
    name = str(item.get("name") or "").strip()
    metric = str(item.get("metric") or "").strip()
    group = str(item.get("group") or "").strip()
    if name and chart_title_matches_question(name, question):
        return True
    if metric and chart_title_matches_question(metric, question):
        return True
    if group and chart_title_matches_question(group, question):
        if name and _qualifiers_conflict(_normalize_chart_text(name), _normalize_chart_text(question)):
            return False
        return True
    return False


def _without_metric_values(item: dict) -> dict:
    return {key: value for key, value in item.items() if key != "value"}


def _focus_metric_series_sections(question: str, sections: list[dict]) -> tuple[list[dict], list[str]]:
    focused: list[str] = []
    next_sections: list[dict] = []
    for section in sections:
        if section.get("id") != "metric-series":
            next_sections.append(section)
            continue
        items = _parse_metric_series(str(section.get("content") or ""))
        if items is None:
            next_sections.append(section)
            continue
        matched_flags = [_metric_item_matches(item, question) for item in items]
        any_hit = any(matched_flags)
        kept: list[dict] = []
        kept_with_value = 0
        for item, matched in zip(items, matched_flags):
            if not any_hit or not matched:
                kept.append(_without_metric_values(item))
                continue
            if kept_with_value >= PAGE_CONTEXT_METRIC_VALUE_CAP:
                kept.append(_without_metric_values(item))
                continue
            kept.append(item)
            kept_with_value += 1
            name = str(item.get("name") or item.get("metric") or "").strip()
            if name:
                focused.append(name)
        next_sections.append({**section, "content": json.dumps(kept, ensure_ascii=False, separators=(",", ":"))})
    return next_sections, _unique_titles(focused)


def _focus_page_context(question: str, snapshot: dict) -> dict:
    """问题点名了图表或指标时收口截图/曲线；凭据问法加拒绝约束；通知人仅点名保留。"""
    question_text = str(question or "").strip()
    if not question_text:
        return snapshot
    next_snapshot = dict(snapshot)
    sections = [section for section in (snapshot.get("sections") or []) if isinstance(section, dict)]
    if is_credential_question(question_text):
        next_snapshot["_credential_refused"] = True
    if not is_notice_people_question(question_text):
        sections = [section for section in sections if section.get("id") != "notice-people"]
    sections, metric_titles = _focus_metric_series_sections(question_text, sections)
    next_snapshot["sections"] = sections

    captions = _visible_chart_captions(next_snapshot)
    matched: list[str] = []
    if captions:
        matched = _unique_titles([_caption_title(caption) for caption in captions if chart_matches_question(caption, question)])
        if _has_ranking_marker(question_text):
            ranked = [title for title in matched if _has_ranking_marker(title)]
            if ranked:
                matched = ranked
        if matched:
            matched_keys = {_normalize_chart_text(title) for title in matched}
            images = [item for item in (snapshot.get("images") or []) if isinstance(item, dict)]
            kept_images = [image for image in images if _normalize_chart_text(_caption_title(str(image.get("caption") or ""))) in matched_keys]
            kept_captions: list[str] = []
            seen: set[str] = set()
            for image in kept_images:
                caption = str(image.get("caption") or "").strip()
                title_key = _normalize_chart_text(_caption_title(caption))
                if caption and title_key not in seen:
                    kept_captions.append(caption)
                    seen.add(title_key)
            for caption in captions:
                title_key = _normalize_chart_text(_caption_title(caption))
                if title_key in matched_keys and title_key not in seen:
                    kept_captions.append(caption)
                    seen.add(title_key)
            next_snapshot["images"] = kept_images
            rewritten = []
            for section in next_snapshot.get("sections") or []:
                if section.get("id") != "visible-charts":
                    rewritten.append(section)
                    continue
                lines = [f"{idx}. {caption}" for idx, caption in enumerate(kept_captions, start=1)]
                if not lines:
                    continue
                rewritten.append({**section, "content": "\n".join(lines)})
            next_snapshot["sections"] = rewritten

    focused = _unique_titles([*matched, *metric_titles])
    if focused:
        next_snapshot["_focused_titles"] = focused
        next_snapshot["_focus_question"] = question_text
    return next_snapshot


def _sanitize_page_context(page_context) -> dict | None:
    if not isinstance(page_context, dict) or not page_context:
        return None
    sections = [item for item in (page_context.get("sections") or []) if isinstance(item, dict)]
    sections.sort(key=_section_priority, reverse=True)
    kept_sections = []
    used = 0
    for section in sections:
        content = str(section.get("content") or "")
        if not content.strip():
            continue
        remaining = PAGE_CONTEXT_TEXT_BUDGET - used
        if remaining <= 0:
            break
        if len(content) > remaining:
            if used == 0:
                content = content[:remaining]
            else:
                continue
        kept_sections.append(
            {
                "id": section.get("id") or "",
                "label": section.get("label") or "",
                "content": content,
                "priority": _section_priority(section),
            }
        )
        used += len(content)

    images = []
    for item in page_context.get("images") or []:
        if len(images) >= PAGE_CONTEXT_MAX_IMAGES:
            break
        if not isinstance(item, dict):
            continue
        data_url = str(item.get("dataUrl") or item.get("data_url") or "")
        # 只收内联 data:image，拒绝 http(s) 等远程地址，避免经模型侧回源造成 SSRF。
        if not data_url.lower().startswith("data:image/"):
            continue
        if len(data_url) > PAGE_CONTEXT_MAX_IMAGE_CHARS:
            continue
        images.append({"caption": str(item.get("caption") or ""), "dataUrl": data_url})

    if not kept_sections and not images and not (page_context.get("title") or page_context.get("url")):
        return None
    return {
        "url": str(page_context.get("url") or ""),
        "app": str(page_context.get("app") or ""),
        "title": str(page_context.get("title") or ""),
        "sections": kept_sections,
        "images": images,
    }


def _render_page_context_block(snapshot: dict, question: str = "") -> str:
    focused = [str(title) for title in (snapshot.get("_focused_titles") or []) if title]
    q = str(question or snapshot.get("_focus_question") or "")
    credential = bool(snapshot.get("_credential_refused"))
    lines = [_page_context_guide(focused, q, credential=credential), "<current_page>"]
    if snapshot.get("url"):
        lines.append(f"url: {snapshot['url']}")
    if snapshot.get("app"):
        lines.append(f"app: {snapshot['app']}")
    if snapshot.get("title"):
        lines.append(f"title: {snapshot['title']}")
    for section in snapshot.get("sections") or []:
        label = section.get("label") or section.get("id") or "section"
        lines.append(f"## {label}")
        lines.append(section.get("content") or "")
    lines.append("</current_page>")
    return "\n".join(lines).strip()


def _count_prompt_tokens(text: str) -> int:
    return count_text_tokens(str(text or ""))


def _injected_user_text(user_message) -> str:
    if isinstance(user_message, list):
        text, _images = HistoryService.process_user_message_and_images(user_message)
        return text if isinstance(text, str) else ""
    return str(user_message or "")


def _history_token_count(history) -> tuple[int, int]:
    parts = []
    for item in history or []:
        if isinstance(item, dict):
            parts.append(str(item.get("message") or ""))
    return len(history or []), _count_prompt_tokens("\n".join(parts))


def build_page_context_ingest_report(
    *,
    persist_text: str,
    injected_user_message,
    page_context,
    skill_prompt: str = "",
    chat_history=None,
) -> dict | None:
    """统计当轮入库 prompt：用户原文、页面快照、系统提示、历史；图片只记估算、不落 base64。"""
    snapshot = _sanitize_page_context(page_context)
    if snapshot:
        snapshot = _focus_page_context(persist_text, snapshot)
    if not snapshot:
        return None
    captions = [item.get("caption") for item in snapshot.get("images") or [] if item.get("caption")]
    snapshot_text = _render_page_context_block(snapshot, persist_text)
    if captions:
        snapshot_text = snapshot_text + "\n图表说明:\n" + "\n".join(f"- {caption}" for caption in captions)
    injected_text = _injected_user_text(injected_user_message)
    sections = []
    for section in snapshot.get("sections") or []:
        content = str(section.get("content") or "")
        sections.append(
            {
                "id": section.get("id") or "",
                "label": section.get("label") or "",
                "chars": len(content),
                "tokens": _count_prompt_tokens(content),
            }
        )
    images = []
    for idx, item in enumerate(snapshot.get("images") or []):
        data_url = str(item.get("dataUrl") or "")
        images.append(
            {
                "idx": idx,
                "caption": str(item.get("caption") or ""),
                "chars": len(data_url),
                "est_tokens": PAGE_CONTEXT_IMAGE_TOKEN_ESTIMATE,
            }
        )
    history_count, history_tokens = _history_token_count(chat_history)
    question_tokens = _count_prompt_tokens(persist_text)
    snapshot_tokens = _count_prompt_tokens(snapshot_text)
    skill_prompt_tokens = _count_prompt_tokens(skill_prompt)
    injected_tokens = _count_prompt_tokens(injected_text)
    image_est_tokens = PAGE_CONTEXT_IMAGE_TOKEN_ESTIMATE * len(images)
    return {
        "url": snapshot.get("url") or "",
        "app": snapshot.get("app") or "",
        "title": snapshot.get("title") or "",
        "user_question": persist_text,
        "user_question_tokens": question_tokens,
        "snapshot_text": snapshot_text,
        "snapshot_tokens": snapshot_tokens,
        "injected_user_text": injected_text,
        "injected_user_tokens": injected_tokens,
        "sections": sections,
        "images": images,
        "image_count": len(images),
        "image_est_tokens": image_est_tokens,
        "skill_prompt_tokens": skill_prompt_tokens,
        "history_messages": history_count,
        "history_tokens": history_tokens,
        "estimated_input_tokens": question_tokens + snapshot_tokens + skill_prompt_tokens + history_tokens + image_est_tokens,
    }


def log_page_context_ingest(report: dict) -> None:
    """页面身份与问答摘要写 INFO；分节、图片与 token 明细写 DEBUG。"""
    logger.info(
        "page_context ingest: title=%s app=%s url=%s images=%s estimated_tokens=%s question=%s",
        report.get("title") or "-",
        report.get("app") or "-",
        report.get("url") or "-",
        report.get("image_count") or 0,
        report.get("estimated_input_tokens") or 0,
        report.get("user_question") or "",
    )
    logger.debug(
        "page_context user_question tokens=%s text=%s",
        report.get("user_question_tokens") or 0,
        report.get("user_question") or "",
    )
    for section in report.get("sections") or []:
        logger.debug(
            "page_context section id=%s label=%s chars=%s tokens=%s",
            section.get("id") or "-",
            section.get("label") or "-",
            section.get("chars") or 0,
            section.get("tokens") or 0,
        )
    for image in report.get("images") or []:
        logger.debug(
            "page_context image idx=%s caption=%s chars=%s est_tokens=%s",
            image.get("idx"),
            image.get("caption") or "-",
            image.get("chars") or 0,
            image.get("est_tokens") or 0,
        )
    logger.debug(
        "page_context ingest_total user_question_tokens=%s snapshot_tokens=%s "
        "image_est_tokens=%s skill_prompt_tokens=%s history_messages=%s history_tokens=%s "
        "estimated_input_tokens=%s (image_est uses %s/image; billed usage is AGUI token usage after stream)",
        report.get("user_question_tokens") or 0,
        report.get("snapshot_tokens") or 0,
        report.get("image_est_tokens") or 0,
        report.get("skill_prompt_tokens") or 0,
        report.get("history_messages") or 0,
        report.get("history_tokens") or 0,
        report.get("estimated_input_tokens") or 0,
        PAGE_CONTEXT_IMAGE_TOKEN_ESTIMATE,
    )


def drop_images_from_user_message(user_message):
    """非多模态模型：去掉全部 image_url，保留文本与图表说明。"""
    if not isinstance(user_message, list):
        return user_message
    kept = []
    dropped = 0
    for item in user_message:
        if isinstance(item, dict) and item.get("type") == "image_url":
            dropped += 1
            continue
        kept.append(item)
    if dropped:
        logger.info("page_context images dropped: count=%s reason=model_not_multimodal", dropped)
    if len(kept) == 1 and isinstance(kept[0], dict) and kept[0].get("type") == "message":
        return kept[0].get("message") or ""
    return kept


def page_context_budget_error(ingest_report: dict | None) -> str | None:
    """单轮页面内容超限 / 会话累计超限时返回错误文案。"""
    if not ingest_report:
        return None
    snapshot_tokens = int(ingest_report.get("snapshot_tokens") or 0)
    image_est = int(ingest_report.get("image_est_tokens") or 0)
    if snapshot_tokens + image_est > PAGE_CONTEXT_SINGLE_TURN_MAX_TOKENS:
        return PAGE_CONTEXT_TOO_LARGE_MESSAGE
    estimated = int(ingest_report.get("estimated_input_tokens") or 0)
    if estimated > PAGE_CONTEXT_SESSION_MAX_TOKENS:
        return PAGE_CONTEXT_SESSION_OVERFLOW_MESSAGE
    return None


def inject_page_context(user_message, page_context, mode: str = "inline"):
    """把当轮 page_context 拼进当前用户消息；不写入会话历史。mode 仅实现 inline。"""
    if not page_context:
        return user_message
    if mode != "inline":
        logger.warning("page_context inject mode=%s not implemented, skip", mode)
        return user_message
    try:
        snapshot = _sanitize_page_context(page_context)
        if not snapshot:
            return user_message
        text, existing_images = _split_user_content(user_message)
        snapshot = _focus_page_context(text, snapshot)
        page_images = [{"type": "image_url", "image_url": item["dataUrl"]} for item in snapshot.get("images") or []]
        captions = [item.get("caption") for item in snapshot.get("images") or [] if item.get("caption")]
        block = _render_page_context_block(snapshot, text)
        if captions:
            block = block + "\n图表说明:\n" + "\n".join(f"- {caption}" for caption in captions)
        focused = [str(title) for title in (snapshot.get("_focused_titles") or []) if title]
        credential = bool(snapshot.get("_credential_refused"))
        constraint = _page_context_guide(focused, text, credential=credential) if (focused or credential) else ""
        head = "\n\n".join(part for part in (constraint, text) if part)
        merged_text = f"{head}\n\n{block}".strip() if head else block
        if not page_images and not existing_images:
            return merged_text
        return [*existing_images, *page_images, {"type": "message", "message": merged_text}]
    except Exception:
        logger.exception("inject_page_context failed, continue without page context")
        return user_message


def append_message(conversation: SkillConversation, role: str, content: str, *, organization_id: int | None = None) -> SkillConversationMessage:
    msg = SkillConversationMessage.objects.create(conversation=conversation, role=role, content=content or "", organization_id=organization_id)
    update_fields = ["updated_at"]
    if role == SkillConversationMessage.ROLE_USER and not (conversation.title or "").strip():
        text = (content or "").strip().replace("\n", " ")
        if text:
            conversation.title = f"{text[:50]}..." if len(text) > 50 else text
            update_fields.append("title")
    conversation.save(update_fields=update_fields)
    return msg


def conversation_display_title(conversation: SkillConversation) -> str:
    if (conversation.title or "").strip():
        return conversation.title.strip()
    first = conversation.messages.filter(role=SkillConversationMessage.ROLE_USER).order_by("created_at", "id").first()
    if not first or not (first.content or "").strip():
        return "新会话"
    text = first.content.strip().replace("\n", " ")
    return f"{text[:50]}..." if len(text) > 50 else text


def _parse_admin_datetime(value: str):
    text = (value or "").strip()
    if not text:
        return None
    parsed = parse_datetime(text)
    if parsed is None:
        raise SkillChannelChatError("时间格式无效", status=400)
    if django_timezone.is_naive(parsed):
        return django_timezone.make_aware(parsed, django_timezone.get_current_timezone())
    return parsed


def _person_display_map(external_ids: list[str]) -> dict[str, str]:
    unique_ids = [item for item in dict.fromkeys(external_ids) if item]
    displays = {item: item for item in unique_ids}
    uuids = [item for item in unique_ids if is_system_user_uuid(item)]
    named = [item for item in unique_ids if item not in uuids]
    if uuids:
        for user in SystemUser.objects.filter(user_id__in=uuids).only("user_id", "display_name", "username"):
            displays[user.user_id] = (user.display_name or user.username or user.user_id).strip()
    named_q = Q()
    for item in named:
        username, domain = split_external_user_id(item)
        if not username:
            continue
        named_q |= Q(username=username, domain=domain)
    if named_q:
        for user in SystemUser.objects.filter(named_q).only("username", "domain", "display_name"):
            key = f"{user.username}@{user.domain}" if user.domain else user.username
            displays[key] = (user.display_name or user.username or key).strip()
    return displays


def _append_person_ids(extras: list[str], user: SystemUser) -> None:
    if user.user_id:
        extras.append(user.user_id)
    if user.username:
        extras.append(user.username)
        if user.domain:
            extras.append(f"{user.username}@{user.domain}")


def filter_conversations_by_person(qs, person: str):
    keyword = (person or "").strip()
    if not keyword:
        return qs
    person_q = Q(external_user_id__icontains=keyword)
    extras: list[str] = []
    username, domain = split_external_user_id(keyword)
    if "@" in keyword and username:
        named_user = SystemUser.objects.filter(username=username, domain=domain).only("user_id", "username", "domain").first()
        if named_user:
            _append_person_ids(extras, named_user)
    users = list(
        SystemUser.objects.filter(Q(display_name__icontains=keyword) | Q(username__icontains=keyword)).only("user_id", "username", "domain")[
            :ADMIN_PERSON_LOOKUP_LIMIT
        ]
    )
    for user in users:
        _append_person_ids(extras, user)
    if extras:
        person_q |= Q(external_user_id__in=extras)
    return qs.filter(person_q)


def history_conversations(skill_id, *, channel_id=None, person="", title=""):
    qs = SkillConversation.objects.filter(skill_id=skill_id).annotate(
        history_channel_type=Case(
            When(channel__isnull=False, then=F("channel__channel_type")),
            When(session_id__startswith="workflow_", then=Value("workflow")),
            default=Value("workbench"),
            output_field=CharField(),
        )
    )
    if channel_id is not None:
        qs = qs.filter(channel_id=channel_id)
    if title:
        qs = qs.filter(title__icontains=title.strip())
    return filter_conversations_by_person(qs, person)


def list_skill_conversations_for_admin(
    *,
    skill_id: int,
    channel_id: int | None = None,
    channel_types: list[str] | None = None,
    person: str = "",
    title: str = "",
    start_time: str = "",
    end_time: str = "",
    page: int = 1,
    page_size: int = 10,
) -> dict:
    qs = history_conversations(skill_id, channel_id=channel_id, title=title, person=person)
    if channel_types is not None:
        questions = SkillConversationMessage.objects.filter(
            conversation_id=OuterRef("pk"), role=SkillConversationMessage.ROLE_USER, created_at__lte=django_timezone.now()
        )
        qs = qs.filter(Exists(questions), history_channel_type__in=channel_types)
    qs = qs.select_related("channel").annotate(message_count=Count("messages"))
    start_at = _parse_admin_datetime(start_time)
    end_at = _parse_admin_datetime(end_time)
    if start_at is not None:
        qs = qs.filter(updated_at__gte=start_at)
    if end_at is not None:
        qs = qs.filter(updated_at__lte=end_at)
    qs = qs.order_by("-updated_at", "-id")
    page = max(int(page or 1), 1)
    page_size = min(max(int(page_size or 10), 1), ADMIN_CONVERSATION_PAGE_SIZE_MAX)
    paginator = Paginator(qs, page_size)
    page_obj = paginator.get_page(page)
    rows = list(page_obj.object_list)
    displays = _person_display_map([row.external_user_id for row in rows])
    items = []
    for conv in rows:
        channel = conv.channel
        external_user_id = conv.external_user_id or ""
        items.append(
            {
                "session_id": conv.session_id,
                "title": (conv.title or "").strip() or "新会话",
                "skill_id": conv.skill_id,
                "channel_id": conv.channel_id,
                "channel_type": conv.history_channel_type,
                "channel_name": (channel.name if channel else conv.flow_name) or "",
                "external_user_id": external_user_id,
                "person_display": displays.get(external_user_id) or external_user_id,
                "count": int(getattr(conv, "message_count", 0) or 0),
                "created_at": conv.created_at.isoformat() if conv.created_at else None,
                "updated_at": conv.updated_at.isoformat() if getattr(conv, "updated_at", None) else None,
            }
        )
    return {"items": items, "count": paginator.count}


def get_skill_conversation_for_admin(*, session_id: str) -> SkillConversation:
    conv = SkillConversation.objects.filter(session_id=session_id).select_related("channel", "skill").first()
    if not conv:
        raise SkillChannelChatError("会话不存在", status=404)
    return conv


def get_skill_session_messages_for_admin(*, session_id: str) -> tuple[list[dict], SkillConversation]:
    conv = get_skill_conversation_for_admin(session_id=session_id)
    return serialize_skill_session_messages(conv), conv


def list_skill_conversations_for_user(*, skill_id: int, external_user_id: str, channel_id: int | None = None) -> list[dict]:
    qs = SkillConversation.objects.filter(skill_id=skill_id, external_user_id=external_user_id, is_active=True, channel__isnull=False)
    if channel_id is not None:
        qs = qs.filter(channel_id=channel_id)
    qs = annotate_pending_memory_rounds(qs.select_related("channel", "skill", "skill__memory_space").order_by("-updated_at", "-id"))
    result = []
    for conv in qs:
        channel = conv.channel
        result.append(
            {
                "session_id": conv.session_id,
                "title": conversation_display_title(conv),
                "skill_id": conv.skill_id,
                "channel_id": conv.channel_id,
                "channel_type": channel.channel_type if channel else "",
                "channel_name": (channel.name if channel else "") or "",
                "created_at": conv.created_at.isoformat() if conv.created_at else None,
                "updated_at": conv.updated_at.isoformat() if getattr(conv, "updated_at", None) else None,
                "pending_memory_rounds": pending_rounds_for_conversation(conv, getattr(conv, "pending_count", None)),
            }
        )
    return result


def _owned_skill_conversation(*, session_id: str, external_user_id: str) -> SkillConversation:
    conv = (
        SkillConversation.objects.filter(session_id=session_id, is_active=True, channel__isnull=False)
        .select_related("channel", "skill", "skill__llm_model")
        .first()
    )
    if not conv:
        raise SkillChannelChatError("会话不存在", status=404)
    if (conv.external_user_id or "") != (external_user_id or ""):
        raise SkillChannelChatError("无权查看该会话", status=403)
    return conv


def _locate_joined_offset(bounds: list[int], offset: int) -> tuple[int, int]:
    for index in range(len(bounds) - 1, -1, -1):
        if offset >= bounds[index]:
            return index, offset - bounds[index]
    return 0, 0


def refresh_history_message_media(content: str) -> str:
    """重签历史正文里的知识库图片。

    流式落库会把同一条图片 URL 拆进多个 TEXT_MESSAGE_CONTENT。
    先按事件顺序拼回正文再重签，并把新链接放回原来的文本片段。
    """
    text = content or ""
    if "wiki_mgmt/media" not in text:
        return text
    if not text.lstrip().startswith("["):
        return resign_stored_media_urls(text)
    try:
        events = json.loads(text)
    except json.JSONDecodeError:
        return resign_stored_media_urls(text)
    if not isinstance(events, list):
        return resign_stored_media_urls(text)

    pieces: list[str] = []
    owners: list[int] = []
    for index, event in enumerate(events):
        if not isinstance(event, dict) or event.get("type") != "TEXT_MESSAGE_CONTENT":
            continue
        pieces.append(str(event.get("delta") or ""))
        owners.append(index)
    if not pieces:
        return text

    joined = "".join(pieces)
    matches = list(_STORED_MEDIA_PROXY_URL_RE.finditer(joined))
    if not matches:
        return text

    bounds: list[int] = []
    cursor = 0
    for piece in pieces:
        bounds.append(cursor)
        cursor += len(piece)

    mutable = list(pieces)
    changed = False
    for match in reversed(matches):
        locator = locator_from_stored_media_url(match.group(0))
        if not locator:
            continue
        fresh = history_media_proxy_url(locator)
        start_index, start_offset = _locate_joined_offset(bounds, match.start())
        end_index, end_offset = _locate_joined_offset(bounds, match.end())
        if start_index == end_index:
            current = mutable[start_index]
            mutable[start_index] = current[:start_offset] + fresh + current[end_offset:]
        else:
            mutable[start_index] = mutable[start_index][:start_offset] + fresh
            for middle in range(start_index + 1, end_index):
                mutable[middle] = ""
            mutable[end_index] = mutable[end_index][end_offset:]
        changed = True
    if not changed:
        return text

    for piece, event_index in zip(mutable, owners):
        events[event_index]["delta"] = piece
    return json.dumps(events, ensure_ascii=False)


_JOB_RECEIPT_REFERENCE = "job_receipt_reference"


def _history_job_receipts(rows: list[SkillConversationMessage]) -> tuple[dict[int, str], set[int]]:
    """同一页内按作业号还原回执，定时检查仍更新原作业记录。"""
    from apps.opspilot.services.job_tool_service import JOB_OUTPUT_NAME, JOB_RECORD_NAME, _parse_note_content

    notes: dict[int, tuple[int, dict]] = {}
    references: dict[int, list] = {}
    for row in rows:
        if row.role != SkillConversationMessage.ROLE_ASSISTANT:
            continue
        content = row.content or ""
        if JOB_RECORD_NAME in content:
            parsed = _parse_note_content(content)
            if parsed:
                record, output = parsed
                task_id = record.get("task_id")
                if type(task_id) is int and output and output.get("task_id") == task_id:
                    notes[task_id] = (row.id, output)
        if _JOB_RECEIPT_REFERENCE in content:
            try:
                events = json.loads(content)
            except json.JSONDecodeError:
                continue
            if isinstance(events, list):
                references[row.id] = events

    rendered: dict[int, str] = {}
    represented_notes: set[int] = set()
    for row_id, events in references.items():
        for index, event in enumerate(events):
            if not isinstance(event, dict) or event.get("type") != "CUSTOM" or event.get("name") != _JOB_RECEIPT_REFERENCE:
                continue
            reference = event.get("value")
            if not isinstance(reference, dict) or type(reference.get("task_id")) is not int:
                continue
            tool_call_id = reference.get("tool_call_id")
            if not isinstance(tool_call_id, str) or not tool_call_id:
                continue
            note = notes.get(reference["task_id"])
            value = reference
            if note is not None:
                note_id, output = note
                value = {**reference, **output, "tool_call_id": tool_call_id}
                represented_notes.add(note_id)
            events[index] = {**event, "name": JOB_OUTPUT_NAME, "value": value}
        rendered[row_id] = json.dumps(events, ensure_ascii=False)
    return rendered, represented_notes


ACTION_EVENTS = (
    "approval_request",
    "approval_result",
    "user_choice_request",
    "user_choice_result",
    "job_record",
    "job_script_output",
    "job_submitted",
    "job_task_outcome",
)


def replayable_events(events):
    """Only complete calls with server-recorded read-only provenance can be replayed."""
    pending = set()
    for event in events:
        if not isinstance(event, dict):
            return False
        kind = str(event.get("type"))
        if kind == "CUSTOM" and event.get("name") in ACTION_EVENTS:
            return False
        if not kind.startswith("TOOL_CALL_"):
            continue
        key = event.get("toolCallId") or event.get("tool_call_id")
        if not isinstance(key, str) or not key:
            return False
        if kind == "TOOL_CALL_START":
            raw = event.get("rawEvent") or event.get("raw_event")
            if key in pending or not isinstance(raw, dict) or raw.get("read_only") is not True:
                return False
            pending.add(key)
        elif key not in pending or kind not in {"TOOL_CALL_ARGS", "TOOL_CALL_END", "TOOL_CALL_RESULT"}:
            return False
        elif kind == "TOOL_CALL_RESULT":
            pending.remove(key)
    return not pending


def protect_historical_questions(rows):
    """Legacy platform sessions may predate run receipts and choice flags."""
    for index, row in enumerate(rows):
        if row.role != "assistant" or not row.content.lstrip().startswith("["):
            continue
        try:
            events = json.loads(row.content)
        except json.JSONDecodeError:
            continue
        if index and not replayable_events(events):
            rows[index - 1].can_replay = False
        if index + 1 < len(rows) and any(
            isinstance(event, dict) and event.get("type") == "CUSTOM" and event.get("name") == "user_choice_request" for event in events
        ):
            rows[index + 1].can_replay = False


def serialize_skill_session_messages(conv: SkillConversation, *, from_message_id: int | None = None) -> list[dict]:
    messages = conv.messages.order_by("created_at", "id")
    if from_message_id is not None:
        anchor = messages.filter(id=from_message_id).values("created_at").first()
        if not anchor:
            raise SkillChannelChatError("引用的消息已删除", status=404)
        created = anchor["created_at"]
        messages = messages.filter(Q(created_at__gt=created) | Q(created_at=created, pk__gte=from_message_id))
    rows = list(messages[:ADMIN_MESSAGE_FETCH_MAX])
    protect_historical_questions(rows)
    receipt_content, represented_notes = _history_job_receipts(rows)
    grouped: dict[int, list[dict]] = {}
    if rows:
        attachments = ChatAttachment.objects.filter(message_id__in=[row.id for row in rows]).order_by("id")
        for attachment in attachments:
            grouped.setdefault(attachment.message_id, []).append(
                {
                    "id": attachment.id,
                    "name": attachment.original_name,
                    "mime": attachment.mime_type,
                    "size": attachment.size,
                    "status": attachment.status,
                }
            )
    messages = []
    for msg in rows:
        if msg.id in represented_notes:
            continue
        messages.append(
            {
                "id": msg.id,
                "conversation_role": msg.role,
                **({"can_replay": False} if msg.role == SkillConversationMessage.ROLE_USER and not msg.can_replay else {}),
                **({"feedback": msg.feedback} if msg.role == SkillConversationMessage.ROLE_ASSISTANT else {}),
                **(
                    {
                        "feedback_detail": {
                            "reasons": msg.feedback_reasons,
                            "reason": msg.feedback_reasons[0] if msg.feedback_reasons else "",
                            "comment": msg.feedback_comment,
                        }
                    }
                    if msg.feedback and (msg.feedback_reasons or msg.feedback_comment)
                    else {}
                ),
                "conversation_content": refresh_attachment_download_urls(
                    refresh_history_message_media(receipt_content.get(msg.id, msg.content or ""))
                ),
                "conversation_time": msg.created_at.isoformat() if msg.created_at else None,
                "session_id": conv.session_id,
                "channel_type": conv.channel.channel_type if conv.channel_id else "",
                "attachments": grouped.get(msg.id, []),
            }
        )
    return messages


def _serialize_session_messages(conv: SkillConversation) -> list[dict]:
    return serialize_skill_session_messages(conv)


def get_skill_session_messages(*, session_id: str, external_user_id: str) -> list[dict]:
    return _serialize_session_messages(_owned_skill_conversation(session_id=session_id, external_user_id=external_user_id))


def get_skill_session_history(*, session_id: str, external_user_id: str) -> tuple[list[dict], SkillConversation]:
    conv = _owned_skill_conversation(session_id=session_id, external_user_id=external_user_id)
    return _serialize_session_messages(conv), conv


def delete_skill_session(*, session_id: str, external_user_id: str, keep_memory: bool = False) -> None:
    conv = SkillConversation.objects.select_related("skill", "skill__memory_space").filter(session_id=session_id, channel__isnull=False).first()
    if not conv:
        raise SkillChannelChatError("会话不存在", status=404)
    if (conv.external_user_id or "") != (external_user_id or ""):
        raise SkillChannelChatError("无权删除该会话", status=403)
    snapshot = snapshot_pending_messages(conv) if keep_memory else []
    space = resolve_skill_conversation_memory_space(conv.skill)
    if snapshot and space is not None:
        from apps.opspilot.tasks.memory import write_skill_conversation_memory

        owner = resolve_owner_identity(external_user_id=conv.external_user_id, assign_if_missing=True)
        write_skill_conversation_memory.delay(
            conv.id,
            True,
            snapshot,
            space.id,
            owner.username,
            owner.domain,
            resolve_skill_memory_model_id(conv.skill, space),
            owner.user_id,
        )
    conv.delete()
    remove_conversation_workspace(session_id)


def _request_user_timezone(request_user) -> str:
    """当前请求用户的 IANA 时区。账号对象上没有时区时，按用户名和域再查一次。"""
    timezone_name = str(getattr(request_user, "timezone", "") or "").strip()
    if timezone_name:
        return timezone_name
    username = str(getattr(request_user, "username", "") or "").strip()
    domain = str(getattr(request_user, "domain", "") or "").strip()
    if not username or not domain:
        return ""
    stored = SystemUser.objects.filter(username=username, domain=domain).values_list("timezone", flat=True).first()
    return str(stored or "").strip()


def build_skill_chat_params(
    skill: LLMSkill,
    user_message: str,
    request_user,
    extra: dict | None = None,
    *,
    wiki_sender_id: str | None = None,
) -> dict:
    tools = resolve_request_tools(None, skill.tools)
    params = {
        "user_message": user_message,
        "skill_id": skill.id,
        "llm_model": skill.llm_model_id,
        "skill_prompt": skill.skill_prompt or "",
        "conversation_window_size": skill.conversation_window_size,
        "show_think": False,
        "enable_suggest": False,
        "enable_query_rewrite": False,
        "skill_type": skill.skill_type,
        "tools": tools,
        "group": (skill.team or [0])[0],
        "wiki_kb_ids": list(skill.wiki_knowledge_bases.values_list("id", flat=True)),
        "force_wiki_grounded": bool(getattr(skill, "force_wiki_grounded", False)),
        "skill_params": merge_skill_params([], skill.skill_params or []),
        "temperature": DEFAULT_CHAT_TEMPERATURE,
        "username": getattr(request_user, "username", "") or "",
        "user_id": getattr(request_user, "id", None),
        "locale": getattr(request_user, "locale", "en") or "en",
        "user_timezone": _request_user_timezone(request_user),
    }
    skill_packages = hydrate_skill_packages(getattr(skill, "skill_packages", []) or [])
    tool_names = []
    for tool in tools or []:
        name = tool.get("name") if isinstance(tool, dict) else None
        if name:
            tool_names.append(name)
    skill_prompt, matched = build_skill_package_prompt(
        base_prompt=params["skill_prompt"],
        skill_packages=skill_packages,
        user_message=user_message,
        available_tool_names=tool_names,
    )
    params["skill_prompt"] = skill_prompt
    params["matched_skill_packages"] = matched
    params["enabled_skill_packages"] = skill_packages
    params.update(build_skill_package_strategy(matched))
    if extra:
        params.update(extra)
    params.pop("wiki_material_actor", None)
    if wiki_sender_id is not None:
        params["wiki_material_actor"] = external_actor(wiki_sender_id)
    else:
        params["wiki_material_actor"] = actor_for_platform_user(request_user)
    return params


def parse_sse_json_payloads(text: str) -> list[dict]:
    """从 SSE 分片中解析 data: JSON 行。"""
    events = []
    for line in text.splitlines():
        if not line.startswith("data: "):
            continue
        payload = line[6:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            events.append(data)
    return events


def assemble_assistant_persist_content(events: list[dict]) -> str:
    """助手落库：有 AG-UI type 时存事件数组，供前端分步回放；否则拼 OpenAI 正文。"""
    typed = []
    for item in events:
        if not item.get("type") or is_ephemeral_agui_custom_event(item):
            continue
        if item.get("type") == "CUSTOM" and item.get("name") in {"job_script_output", "job_record"}:
            value = item.get("value")
            if item.get("name") == "job_script_output" and isinstance(value, dict):
                task_id, tool_call_id = value.get("task_id"), value.get("tool_call_id")
                if type(task_id) is int and task_id > 0 and isinstance(tool_call_id, str) and tool_call_id:
                    fields = ("task_id", "tool_call_id", "status", "result_url", "job_name", "kind", "waited_seconds")
                    reference = {key: value[key] for key in fields if key in value}
                    typed.append({**item, "name": _JOB_RECEIPT_REFERENCE, "value": reference})
            continue
        typed.append(item)
    if typed:
        return json.dumps(typed, ensure_ascii=False)
    parts = []
    for data in events:
        delta = (((data.get("choices") or [{}])[0]).get("delta") or {}).get("content")
        if delta:
            parts.append(str(delta))
        elif data.get("content") and "choices" not in data:
            parts.append(str(data["content"]))
    return "".join(parts).strip()


def _looks_like_planned_execution_delta(delta: str) -> bool:
    """TEXT_MESSAGE_CONTENT 误带规划 JSON 时不当成可见正文。"""
    stripped = (delta or "").strip()
    if not stripped.startswith("{"):
        return False
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        return False
    if not isinstance(payload, dict):
        return False
    phase = payload.get("phase")
    return isinstance(phase, str) and phase in {"planning", "planned", "replanning", "idle", "start", "end"}


_ATTACHMENT_RESULT_FILENAME_RE = re.compile(r"""['"]filename['"]\s*:\s*['"]([^'"]+)['"]""")


def _generated_attachment_filename(content: Any) -> str:
    """从附件工具结果取出文件名。跳过的调用和下载地址不进入下一轮正文。"""
    text = content if isinstance(content, str) else str(content or "")
    payload = None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict):
        if payload.get("skipped") or not payload.get("file_url"):
            return ""
        return str(payload.get("filename") or "").strip()
    if "file_url" not in text or re.search(r"""['"]skipped['"]\s*:\s*true""", text, re.IGNORECASE):
        return ""
    match = _ATTACHMENT_RESULT_FILENAME_RE.search(text)
    return match.group(1).strip() if match else ""


def _generated_attachment_note(events: list) -> str:
    """本轮成功生成的文件名。下一轮只有可见正文，没有工具结果就无法再出一版。"""
    names_by_call: dict[str, str] = {}
    ordered: list[str] = []
    for event in events:
        if not isinstance(event, dict):
            continue
        if event.get("type") == "TOOL_CALL_START" and event.get("toolCallName") == "generate_attachment_file":
            call_id = str(event.get("toolCallId") or "")
            if call_id:
                names_by_call[call_id] = ""
            continue
        if event.get("type") != "TOOL_CALL_RESULT":
            continue
        call_id = str(event.get("toolCallId") or "")
        if call_id and call_id not in names_by_call:
            continue
        filename = _generated_attachment_filename(event.get("content") or "")
        if not filename or filename in ordered:
            continue
        ordered.append(filename)
    if not ordered:
        return ""
    return "已生成文件：" + "、".join(ordered)


def visible_assistant_text(content: str, *, instructions: list[str] | None = None) -> str:
    """给模型的上下文只用可见正文，丢掉计划/工具等 AG-UI 事件。成功生成的文件名保留。"""
    content = model_visible_text(content)
    if not content:
        return ""
    stripped = content.strip()
    if not stripped.startswith("["):
        return content
    try:
        events = json.loads(stripped)
    except json.JSONDecodeError:
        return content
    if not (isinstance(events, list) and events and isinstance(events[0], dict) and events[0].get("type")):
        return content
    parts = []
    inline_activity = False
    message_id = None
    for event in events:
        if not isinstance(event, dict):
            continue
        if event.get("type") == "RUN_STARTED":
            raw = event.get("rawEvent") or event.get("raw_event")
            inline_activity = isinstance(raw, dict) and raw.get("inline_activity") is True
        if inline_activity and event.get("type") == "TEXT_MESSAGE_START" and event.get("role") != "user":
            next_id = event.get("messageId") or event.get("message_id")
            if isinstance(next_id, str) and next_id.strip():
                if message_id and message_id != next_id:
                    parts.clear()
                message_id = next_id
        if inline_activity and event.get("type") == "CUSTOM" and event.get("name") == "conversation_steer":
            value = event.get("value")
            if isinstance(value, dict) and isinstance(value.get("message"), str) and instructions is not None:
                instructions.append(value["message"])
            parts.clear()
            message_id = None
        if inline_activity and (
            event.get("type") == "TOOL_CALL_START" or (event.get("type") == "CUSTOM" and event.get("name") == "assistant_text_retract")
        ):
            # The transcript keeps the progress text. Only the final answer goes into the next model request.
            parts.clear()
            message_id = None
        if event.get("type") not in ("TEXT_MESSAGE_CONTENT", "TEXT_MESSAGE_CHUNK"):
            continue
        delta = event.get("delta") or ""
        if delta and _looks_like_planned_execution_delta(str(delta)):
            continue
        if delta:
            parts.append(str(delta))
    text = "".join(parts).strip()
    note = _generated_attachment_note(events)
    if note and note.split("：", 1)[-1] not in text:
        text = f"{text}\n{note}".strip() if text else note
    return text


def _history_from_conversation(
    conversation: SkillConversation,
    window: int,
    *,
    document_budget: int | None = None,
    per_file_cap: int | None = None,
    organization_id: int | None = None,
) -> list[dict]:
    """从落库会话取出上下文，转成 chat_service 使用的 {event, message}。

    当前用户话已作为 user_message 单独传入，最后一条 user 不重复进历史。
    助手 AG-UI 事件数组会先抽成可见正文，避免计划/工具日志进入模型上下文。
    传入 document_budget 时，历史文档附件按剩余预算重新注入，图片不回放。
    """
    qs = conversation.messages.all()
    space = resolve_skill_conversation_memory_space(conversation.skill)
    if space is not None and space.scope == MemorySpace.SCOPE_TEAM:
        qs = qs.filter(organization_id=organization_id)
    qs = qs.order_by("-created_at", "-id")[: max(window, 0) * 2]
    items = list(reversed(list(qs)))
    if items and items[-1].role == SkillConversationMessage.ROLE_USER:
        items = items[:-1]
    suffixes = {}
    if document_budget is not None:
        suffixes = history_document_suffixes(
            [msg.id for msg in items],
            token_budget=document_budget,
            per_file_cap=per_file_cap if per_file_cap is not None else document_budget,
        )
    raw = []
    for msg in items:
        content = msg.content
        if msg.role == SkillConversationMessage.ROLE_ASSISTANT:
            instructions = []
            content = visible_assistant_text(content, instructions=instructions)
            raw.extend({"role": "user", "content": text} for text in instructions)
        suffix = suffixes.get(msg.id)
        if suffix:
            content = f"{content}\n\n{suffix}" if content else suffix
        raw.append({"role": msg.role, "content": content})
    return normalize_client_chat_history(raw)


def normalize_client_chat_history(raw) -> list[dict]:
    """把客户端历史统一成 chat_service 使用的 {event, message}。"""
    if raw in (None, ""):
        return []
    if not isinstance(raw, list):
        raise SkillChannelChatError("chat_history 必须是数组", status=400)
    history = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        event = str(item.get("event") or item.get("role") or "").strip().lower()
        if event in {"assistant", "bot"}:
            event = "bot"
        elif event != "user":
            event = "user"
        message = item.get("message", item.get("content", item.get("text", "")))
        history.append({"event": event, "message": message})
    return history


def split_user_message_and_history(user_message, history: list[dict]) -> tuple:
    """当前用户话从独立字段或历史最后一条 user 取出；其余作为上下文。"""
    if isinstance(user_message, str) and user_message.strip():
        return user_message.strip(), history
    if user_message and not isinstance(user_message, str):
        return user_message, history
    for idx in range(len(history) - 1, -1, -1):
        item = history[idx]
        if item.get("event") != "user":
            continue
        message = item.get("message")
        if isinstance(message, str) and not message.strip():
            continue
        if message in (None, ""):
            continue
        return message, history[:idx]
    raise SkillChannelChatError("user_message 或对话历史中的用户消息必填", status=400)


def history_before_last_user_message(conversation: SkillConversation, window: int) -> tuple[str, list[dict]]:
    """被打断那一轮的用户原文，以及它之前的历史。当前这句不再写入一遍。"""
    items = list(conversation.messages.all().order_by("created_at", "id"))
    last_index = None
    for index, message in enumerate(items):
        if message.role == SkillConversationMessage.ROLE_USER and isinstance(message.content, str) and message.content.strip():
            last_index = index
    if last_index is None:
        return "", []
    try:
        size = int(window)
    except (TypeError, ValueError):
        size = 10
    prior = items[:last_index]
    if size > 0:
        prior = prior[-(size * 2) :]
    else:
        prior = []
    raw = []
    for message in prior:
        content = visible_assistant_text(message.content) if message.role == SkillConversationMessage.ROLE_ASSISTANT else message.content
        raw.append({"role": message.role, "content": content})
    return items[last_index].content, normalize_client_chat_history(raw)


def truncate_chat_history(history: list[dict], window_size: int) -> list[dict]:
    """只保留最近 window_size 条，超出的不进入后续对话服务。"""
    try:
        window = int(window_size)
    except (TypeError, ValueError):
        window = 10
    if window <= 0:
        return []
    return list(history[-window:])


def _store_im_assistant(conversation: SkillConversation, content: str) -> str:
    append_message(conversation, SkillConversationMessage.ROLE_ASSISTANT, content)
    maybe_schedule_skill_memory_write(conversation)
    return content


# 这些渠道只回纯文本。序号选择沿用 feishu_text_choice，飞书 webhook 仍由调用方按会话决定。
PLAIN_TEXT_CHOICE_CHANNEL_TYPES = frozenset(
    {
        SkillChannelChoices.ENTERPRISE_WECHAT,
        SkillChannelChoices.ENTERPRISE_WECHAT_AIBOT,
        SkillChannelChoices.DINGTALK,
    }
)


def execute_skill_channel_im_sync(
    *,
    channel: SkillChannel,
    user_message: str,
    external_user_id: str,
    session_id: str | None = None,
    download_origin: str = "",
    feishu_text_choice: bool = False,
) -> str:
    """IM 异步任务内同步执行单 Agent，落库后返回纯文本回复。"""
    from apps.opspilot.services.chat_service import chat_service
    from apps.opspilot.services.skill_channel_account_association import (
        SkillChannelSenderDenied,
        log_sender_denied,
        resolve_skill_channel_actor,
        sender_denied_text,
    )

    try:
        actor = resolve_skill_channel_actor(channel, external_user_id)
    except SkillChannelSenderDenied as exc:
        log_sender_denied(channel, exc)
        return sender_denied_text(exc.reason)

    skill = channel.skill
    conversation = get_or_create_conversation(channel, external_user_id, session_id)
    decision = begin_im_turn(channel, actor, user_message)
    if decision.action == "reply":
        return _store_im_assistant(conversation, decision.reply)

    refusal = refusal_for_user_text(user_message)
    if refusal:
        return refusal

    prompt = user_message
    history = None
    target = conversation
    if decision.action == "replay":
        found = owned_conversation(channel, external_user_id, decision.replay_conversation_id)
        if found is not None:
            target = found
        prompt, history = history_before_last_user_message(target, skill.conversation_window_size or 10)
        if not str(prompt).strip():
            return _store_im_assistant(conversation, decision.reply)
    else:
        append_message(conversation, SkillConversationMessage.ROLE_USER, user_message)

    request_user = actor or type("IMUser", (), {"username": external_user_id or "", "id": None, "locale": "en"})()
    params = build_skill_chat_params(skill, prompt, request_user, wiki_sender_id=external_user_id or "")
    execution_id = ""
    if getattr(channel, "channel_type", "") == "enterprise_wechat_aibot":
        params["reply_language"] = "match_user"
        execution_id = str(uuid.uuid4())
        params["execution_id"] = execution_id
    inject_skill_memory_prompt(params, skill, external_user_id, prompt)
    if history is None:
        history = _history_from_conversation(target, skill.conversation_window_size or 10)
    params["chat_history"] = history
    params["skill_session_id"] = target.session_id
    if feishu_text_choice or getattr(channel, "channel_type", "") in PLAIN_TEXT_CHOICE_CHANNEL_TYPES:
        params["feishu_text_choice"] = True
    if actor is not None:
        attach_server_tool_actor(params, channel_id=channel.id, user_id=actor.id, conversation_id=target.id)
    from apps.opspilot.services.python_sandbox.attachments import ATTACHMENT_GRANT_KEY, issue_attachment_grant

    params[ATTACHMENT_GRANT_KEY] = issue_attachment_grant(owner_key=external_user_id, team_id="", conversation=target)

    try:
        result = chat_service.chat(params)
    except OrganizationChoiceRequired as exc:
        return _store_im_assistant(target, exc.reply)
    content = ""
    if isinstance(result, dict):
        content = str(result.get("content") or result.get("message") or "").strip()
    elif result is not None:
        content = str(result).strip()
    if not content:
        content = "处理完成，但未产生可展示内容"
    if execution_id:
        content = append_short_connection_file_links(content, execution_id, channel.id, origin=download_origin)
    if actor is not None:
        content = append_binding_notice(content, channel, actor)
    return _store_im_assistant(target, content)


def _turn_material(user_message, attachment_ids, distribute_file_ids, external_user_id, request):
    """收下本轮原文和已授权附件。超长文本或空消息在这里拒绝。"""
    persist_text = persistable_user_message_text(user_message)
    try:
        ids = normalize_attachment_ids(attachment_ids)
        attachments = []
        if ids:
            attachments = load_sendable_attachments(ids, external_user_id, str(get_current_team(request, "0")))
    except ChatAttachmentError as exc:
        raise SkillChannelChatError(exc.message, status=exc.status) from exc
    refusal = refusal_for_user_text(persist_text)
    if refusal:
        raise SkillChannelChatError(refusal)
    if not (persist_text or "").strip() and not attachments and not distribute_file_ids:
        raise SkillChannelChatError("message 必填", status=400)
    if not (persist_text or "").strip() and distribute_file_ids:
        persist_text = "请分发刚才上传的文件"
    return persist_text, attachments


def _remember_dashboard_canvas(params: dict, page_context) -> None:
    from apps.operation_analysis.services.dashboard_proposal_service import (
        dashboard_canvas_targets,
        edit_state_too_long_from_page_context,
        editing_dashboard_id_from_page_context,
    )

    canvas = dashboard_canvas_targets(page_context)
    if canvas:
        params["dashboard_canvas"] = canvas
    dashboard_id = editing_dashboard_id_from_page_context(page_context)
    if dashboard_id:
        params["editing_dashboard_id"] = dashboard_id
    if edit_state_too_long_from_page_context(page_context):
        params["edit_state_too_long"] = True


def _append_turn_message(conversation, role, content, *, organization_id, execution_id):
    if not execution_id:
        return append_message(conversation, role, content, organization_id=organization_id)

    from apps.opspilot.models.conversation_run import ConversationRun

    # Cancellation can close the stream before either receipt reaches the event consumer.
    # Commit the history row and its replay identity together.
    with transaction.atomic():
        run = ConversationRun.objects.select_for_update().get(execution_id=execution_id)
        if run.status not in (ConversationRun.Status.RUNNING, ConversationRun.Status.STOPPING):
            raise SkillChannelChatError("本轮已结束", status=409)
        if role == SkillConversationMessage.ROLE_USER and run.status == ConversationRun.Status.STOPPING:
            raise SkillChannelChatError("本轮已停止", status=409)
        row = append_message(conversation, role, content, organization_id=organization_id)
        field = "user_message_id" if role == SkillConversationMessage.ROLE_USER else "assistant_message_id"
        setattr(run, field, row.pk)
        run.save(update_fields=[field])
        return row


def _remember_screen_canvas(params: dict, page_context) -> None:
    from apps.operation_analysis.services.screen_proposal_service import screen_canvas_from_page_context

    canvas = screen_canvas_from_page_context(page_context)
    if canvas:
        params["screen_canvas"] = canvas


def stream_skill_channel_chat(
    *,
    channel: SkillChannel,
    user_message: str,
    request,
    external_user_id: str,
    session_id: str | None = None,
    identity_user=None,
    page_context=None,
    attachment_ids=None,
    distribute_file_ids=None,
    include_message_receipt: bool = False,
    choice_id: str | None = None,
    choice_option: str | None = None,
    choice_options: list[str] | None = None,
    reply_to_choice_id: str | None = None,
    execution_id: str | None = None,
) -> StreamingHttpResponse:
    skill = channel.skill
    user = identity_user or request.user
    caller = None
    organization_id = None
    space = resolve_skill_conversation_memory_space(skill)
    if space is not None and space.scope == MemorySpace.SCOPE_TEAM:
        try:
            caller = capture_caller_identity(request, user)
        except CallerIdentityError as e:
            return create_error_stream_response(str(e))
        organization_id = caller["team_id"]
    persist_text, attachments = _turn_material(user_message, attachment_ids, distribute_file_ids, external_user_id, request)
    conversation = get_or_create_conversation(channel, external_user_id, session_id)
    user_row = _append_turn_message(
        conversation, SkillConversationMessage.ROLE_USER, persist_text, organization_id=organization_id, execution_id=execution_id
    )
    if attachments:
        bind_attachments(attachments, conversation=conversation, message=user_row)
        if not (conversation.title or "").strip() and not (persist_text or "").strip():
            conversation.title = attachments[0].original_name[:50]
            conversation.save(update_fields=["title", "updated_at"])

    params = build_skill_chat_params(skill, persist_text, user)
    params["choice_reply_text"] = persist_text
    if parse_auto_command(persist_text)[0]:
        params["unattended"] = True
    page_loader = getattr(request, "opspilot_language_loader", None)
    if page_loader is not None:
        params["locale"] = page_loader.default_lang
    inject_skill_memory_prompt(params, skill, external_user_id, persist_text, organization_id=organization_id)
    llm_model = getattr(skill, "llm_model", None)
    token_budget = attachment_token_budget(llm_model)
    include_images = llm_model is None or getattr(llm_model, "is_multimodal", True)
    params["cluster_user_text"] = persist_text
    params["cluster_attachment_ids"] = [attachment.id for attachment in attachments]
    injected_message, remaining_budget = compose_user_message(
        user_message,
        attachments,
        token_budget=token_budget,
        per_file_cap=token_budget,
        include_images=include_images,
    )
    params["chat_history"] = _history_from_conversation(
        conversation,
        skill.conversation_window_size or 10,
        document_budget=remaining_budget,
        per_file_cap=token_budget,
        organization_id=organization_id,
    )
    if execution_id:
        params["execution_id"] = execution_id
        if not skill.enable_conversation_history:
            params["chat_history"] = []
    params["skill_session_id"] = conversation.session_id
    from apps.opspilot.services.python_sandbox.attachments import ATTACHMENT_GRANT_KEY, issue_attachment_grant

    params[ATTACHMENT_GRANT_KEY] = issue_attachment_grant(
        owner_key=external_user_id,
        team_id=str(get_current_team(request, "0")),
        conversation=conversation,
        attachments=attachments,
    )
    focused_titles = _focused_titles_from_page_context(persist_text, page_context)
    params["chat_history"] = _history_for_focused_charts(params["chat_history"], focused_titles)
    params["user_message"] = inject_page_context(injected_message, page_context, mode="inline")
    _remember_dashboard_canvas(params, page_context)
    _remember_screen_canvas(params, page_context)
    report_context = page_context
    if llm_model is not None and not getattr(llm_model, "is_multimodal", True):
        params["user_message"] = drop_images_from_user_message(params["user_message"])
        if isinstance(page_context, dict):
            report_context = {**page_context, "images": []}
    params["browser_use_force_task"] = True
    ingest_kwargs: dict[str, Any] = {}
    ingest_report = build_page_context_ingest_report(
        persist_text=persist_text,
        injected_user_message=params["user_message"],
        page_context=report_context,
        skill_prompt=params.get("skill_prompt") or "",
        chat_history=params.get("chat_history") or [],
    )
    if ingest_report:
        log_page_context_ingest(ingest_report)
        ingest_kwargs["page_context_ingest"] = ingest_report
        budget_error = page_context_budget_error(ingest_report)
        if budget_error:
            logger.info(
                "page_context rejected: error=%s title=%s estimated_tokens=%s snapshot_tokens=%s history_messages=%s",
                budget_error,
                ingest_report.get("title") or "-",
                ingest_report.get("estimated_input_tokens") or 0,
                ingest_report.get("snapshot_tokens") or 0,
                ingest_report.get("history_messages") or 0,
            )
            return create_error_stream_response(budget_error)
    else:
        # 无 page_context 是 skill channel 聊天的常见路径，只作 DEBUG 诊断，不记问句。
        logger.debug("page_context absent: session_id=%s", session_id or "-")
    if caller is None:
        try:
            caller = capture_caller_identity(request, user)
        except CallerIdentityError as e:
            return create_error_stream_response(str(e))
    params[CALLER_IDENTITY_CONFIG_KEY] = caller
    # 延迟导入：作业工具会回写会话消息，顶层互引会成环。
    from apps.opspilot.services.job_tool_service import distribute_owner_key, owned_distribute_ids

    caller = params[CALLER_IDENTITY_CONFIG_KEY]
    params["distribute_file_ids"] = owned_distribute_ids(
        distribute_file_ids,
        owner_key=distribute_owner_key(caller["username"], caller["domain"]),
        team_id=caller["team_id"],
        session_key=conversation.session_id,
    )

    forwarded_ip = request.META.get("HTTP_X_FORWARDED_FOR")
    current_ip = forwarded_ip.split(",")[0].strip() if forwarded_ip else request.META.get("REMOTE_ADDR", "")

    if channel.channel_type in PLATFORM_OR_WEB:
        params[AUTHORING_EXTRA_KEY] = authoring_context(user, channel.channel_type)
    if choice_id:
        params["choice_id"] = str(choice_id)
    if choice_option:
        params["choice_option"] = str(choice_option)
    if choice_options is not None:
        params["choice_options"] = choice_options
    if reply_to_choice_id is not None:
        params["reply_to_choice_id"] = reply_to_choice_id
    base_response = stream_agui_chat(params, skill.name, ingest_kwargs, current_ip, persist_text, skill_id=skill.id)
    return _wrap_stream_persist_assistant(
        base_response,
        conversation.id,
        organization_id=organization_id,
        include_message_receipt=include_message_receipt,
        user_message_id=user_row.pk if execution_id else None,
        execution_id=execution_id,
    )


async def _aiter_stream(iterable):
    """兼容 StreamingHttpResponse 的同步/异步迭代内容。"""
    if hasattr(iterable, "__aiter__"):
        async for item in iterable:
            yield item
        return
    for item in iterable:
        yield item


def _wrap_stream_persist_assistant(
    response: StreamingHttpResponse,
    conversation_id: int,
    *,
    organization_id: int | None = None,
    include_message_receipt: bool = False,
    user_message_id: int | None = None,
    execution_id: str | None = None,
) -> StreamingHttpResponse:
    """包装 SSE：落库 AG-UI 事件数组（或 OpenAI 正文）。失败不影响流式输出。"""

    original = response.streaming_content

    async def generator():
        events: list[dict] = []
        saved_message = None
        terminal_frames = []
        if user_message_id:
            receipt = {"type": "CUSTOM", "name": "user_message_saved", "value": {"message_id": user_message_id}}
            yield f"data: {json.dumps(receipt)}\n\n"
        try:
            async for piece in _aiter_stream(original):
                text = piece.decode("utf-8") if isinstance(piece, (bytes, bytearray)) else str(piece)
                parsed = parse_sse_json_payloads(text)
                events.extend(parsed)
                # 平台收到结束事件就能发起下一轮，先交付本轮回答 ID。
                if include_message_receipt and (
                    text.strip() == "data: [DONE]" or (parsed and all(event.get("type") == "RUN_FINISHED" for event in parsed))
                ):
                    terminal_frames.append(piece)
                    continue
                for frame in terminal_frames:
                    yield frame
                terminal_frames.clear()
                yield piece
        finally:
            content = assemble_assistant_persist_content(events)
            if content:
                try:
                    conversation = await sync_to_async(SkillConversation.objects.select_related("skill").get)(id=conversation_id)
                    saved_message = await sync_to_async(_append_turn_message)(
                        conversation,
                        SkillConversationMessage.ROLE_ASSISTANT,
                        content,
                        organization_id=organization_id,
                        execution_id=execution_id,
                    )
                    await sync_to_async(maybe_schedule_skill_memory_write)(conversation)
                except Exception:
                    logger.exception("persist skill channel assistant message failed: conversation_id=%s", conversation_id)

        if include_message_receipt and saved_message is not None:
            receipt = {"type": "CUSTOM", "name": "assistant_message_saved", "value": {"message_id": saved_message.pk}}
            yield f"data: {json.dumps(receipt)}\n\n"
        for frame in terminal_frames:
            yield frame

    wrapped = OpspilotEventStream(generator(), content_type=response["Content-Type"])
    for key, value in response.items():
        wrapped[key] = value
    return wrapped


PLATFORM_OR_WEB = {SkillChannelChoices.PLATFORM, SkillChannelChoices.WEB_CHAT}
EMBEDDED = {SkillChannelChoices.EMBEDDED_CHAT}
