import json

from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_POST

from apps.core.logger import opspilot_logger as logger
from apps.core.logger import safe_log_value
from apps.core.utils.exempt import api_exempt
from apps.core.utils.loader import LanguageLoader
from apps.core.utils.team_utils import get_current_team
from apps.opspilot.enum import SkillChannelChoices
from apps.opspilot.memory.identity import resolve_system_user_uuid
from apps.opspilot.models import SkillChannel, SkillConversationMessage, UserWebchatPreference
from apps.opspilot.serializers.request_serializers import read_chat_choice_options
from apps.opspilot.services.caller_identity import CALLER_IDENTITY_CONFIG_KEY, CallerIdentityError, capture_caller_identity, mark_api_secret_identity
from apps.opspilot.services.job_tool_service import skill_has_job_mgmt
from apps.opspilot.services.session_context_usage import summarize_skill_session_usage
from apps.opspilot.services.skill_channel_chat_service import (
    EMBEDDED,
    PLATFORM_OR_WEB,
    SkillChannelChatError,
    assert_org_access,
    authenticate_embedded,
    build_skill_chat_params,
    delete_skill_session,
    get_enabled_channel,
    get_skill_session_history,
    list_skill_conversations_for_user,
    normalize_client_chat_history,
    persistable_user_message_text,
    saas_external_user_id,
    split_user_message_and_history,
    stream_skill_channel_chat,
    truncate_chat_history,
)
from apps.opspilot.services.skill_channel_service import (
    platform_channels_for_team,
    published_web_channel_for_skill,
    published_web_skills_for_team,
    web_chat_channels_for_team,
)
from apps.opspilot.services.user_text_limit import refusal_for_user_text
from apps.opspilot.utils.agui_chat import stream_agui_chat
from apps.opspilot.utils.returned_messages import localize_returned_text
from apps.opspilot.utils.sse_chat import create_error_stream_response
from apps.opspilot.views.chat_flow import parse_json_body

SKILL_CHANNEL_IM_ACCEPTED_TEMPLATE = "event=skill_channel_im_accepted channel_id=%s channel_type=%s method=%s"


def _bind_channel_locale(request):
    """页面语言优先，其次账号 locale。与 LanguageViewSet 一致。"""
    header = request.headers.get("X-BK-Locale") if hasattr(request, "headers") else None
    if header:
        locale = header
    else:
        user = getattr(request, "user", None)
        locale = (getattr(user, "locale", None) or "en") if user else "en"
    request.opspilot_language_loader = LanguageLoader(app="opspilot", default_lang=locale)
    return request.opspilot_language_loader


def _shown(request, text):
    return localize_returned_text(text, getattr(request, "opspilot_language_loader", None))


def _serialize_saas_skill_channels(qs, *, include_guide=False):
    return [
        {
            "id": ch.id,
            "skill_id": ch.skill_id,
            "skill_name": ch.skill.name if ch.skill_id else "",
            "name": ch.name or (ch.skill.name if ch.skill_id else ""),
            "channel_type": ch.channel_type,
            "introduction": getattr(ch.skill, "introduction", "") or "",
            **({"guide": ch.skill.guide or ""} if include_guide else {}),
            "app_name": ch.name or (ch.skill.name if ch.skill_id else ""),
            "app_description": getattr(ch.skill, "introduction", "") or "",
            "enable_conversation_history": bool(getattr(ch.skill, "enable_conversation_history", False)),
            "job_mgmt_enabled": skill_has_job_mgmt(ch.skill),
        }
        for ch in qs
    ]


def list_platform_skill_channels(request):
    """当前用户有权限的已启用平台渠道列表（供悬浮壳等消费）。

    webchat_width 为当前用户保存的悬浮栏宽度；没有记录时返回默认值，不写库。
    """
    _bind_channel_locale(request)
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return JsonResponse({"result": False, "message": "未登录"}, status=401)
    current_team = request.COOKIES.get("current_team") or get_current_team(request) or "0"
    group_list = getattr(request.user, "group_list", None) or []
    qs = platform_channels_for_team(current_team, group_list)
    user_id = resolve_system_user_uuid(request.user, assign_if_missing=False)
    return JsonResponse(
        {
            "result": True,
            "data": _serialize_saas_skill_channels(qs, include_guide=True),
            "webchat_width": UserWebchatPreference.width_for_user_id(user_id),
        }
    )


def save_platform_webchat_width(request):
    """保存当前用户的悬浮对话栏宽度。"""
    _bind_channel_locale(request)
    if request.method != "POST":
        return JsonResponse({"result": False, "message": "method not allowed"}, status=405)
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return JsonResponse({"result": False, "message": "未登录"}, status=401)
    user_id = resolve_system_user_uuid(request.user, assign_if_missing=True)
    if not user_id:
        return JsonResponse({"result": False, "message": "用户标识缺失"}, status=400)
    payload, error = parse_json_body(request)
    if error:
        return JsonResponse({"result": False, "message": error}, status=400)
    if "width" not in payload:
        return JsonResponse({"result": False, "message": "width 必填"}, status=400)
    width = UserWebchatPreference.save_width_for_user_id(user_id, payload.get("width"))
    return JsonResponse({"result": True, "webchat_width": width})


def list_web_chat_skill_channels(request):
    """当前用户有权限的已启用 Web 对话渠道列表（供独立对话页消费）。"""
    _bind_channel_locale(request)
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return JsonResponse({"result": False, "message": "未登录"}, status=401)
    current_team = request.COOKIES.get("current_team") or get_current_team(request) or "0"
    group_list = getattr(request.user, "group_list", None) or []
    qs = web_chat_channels_for_team(current_team, group_list)
    return JsonResponse({"result": True, "data": _serialize_saas_skill_channels(qs)})


def _serialize_published_web_skills(skills):
    return [
        {
            "id": skill.id,
            "name": skill.name,
            "introduction": getattr(skill, "introduction", "") or "",
            "conversation_window_size": skill.conversation_window_size,
            "enable_conversation_history": bool(getattr(skill, "enable_conversation_history", False)),
            "job_mgmt_enabled": skill_has_job_mgmt(skill),
        }
        for skill in skills
    ]


def list_published_web_skills(request):
    """当前组可用的已发布 Web 智能体列表（按 skill_id，使用组包含当前组）。"""
    _bind_channel_locale(request)
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return JsonResponse({"result": False, "message": "未登录"}, status=401)
    current_team = request.COOKIES.get("current_team") or get_current_team(request) or "0"
    group_list = getattr(request.user, "group_list", None) or []
    skills = published_web_skills_for_team(current_team, group_list)
    return JsonResponse({"result": True, "data": _serialize_published_web_skills(skills)})


def execute_published_web_skill_chat(request, skill_id):
    _bind_channel_locale(request)
    """已发布 Web 智能体 AGUI 流式对话：只传 skill_id 与对话历史，参数与窗口由服务端读取并截断。"""
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return create_error_stream_response(_shown(request, "未登录"))
    kwargs, parse_error = parse_json_body(request)
    if parse_error:
        return create_error_stream_response(_shown(request, parse_error))
    current_team = request.COOKIES.get("current_team") or get_current_team(request) or "0"
    group_list = getattr(request.user, "group_list", None) or []
    try:
        channel = published_web_channel_for_skill(skill_id, current_team, group_list)
        if not channel:
            raise SkillChannelChatError("当前组织无权使用该智能体或未发布 Web 渠道", status=403)
        skill = channel.skill
        history = normalize_client_chat_history((kwargs or {}).get("chat_history"))
        user_message, history = split_user_message_and_history(
            (kwargs or {}).get("user_message") or (kwargs or {}).get("message"),
            history,
        )
        counted = user_message if isinstance(user_message, str) else persistable_user_message_text(user_message)
        refusal = refusal_for_user_text(counted)
        if refusal:
            return create_error_stream_response(_shown(request, refusal))
        window = skill.conversation_window_size or 10
        history = truncate_chat_history(history, window)
        params = build_skill_chat_params(skill, user_message, request.user)
        params["chat_history"] = history
        params["conversation_window_size"] = window
        params["browser_use_force_task"] = True
        params[CALLER_IDENTITY_CONFIG_KEY] = capture_caller_identity(request, request.user)
    except SkillChannelChatError as e:
        return create_error_stream_response(_shown(request, e.message))
    except CallerIdentityError as e:
        return create_error_stream_response(_shown(request, str(e)))

    current_ip = request.META.get("HTTP_X_FORWARDED_FOR")
    if current_ip:
        current_ip = current_ip.split(",")[0].strip()
    else:
        current_ip = request.META.get("REMOTE_ADDR", "")
    return stream_agui_chat(params, skill.name, {}, current_ip, user_message, skill_id=skill.id)


def _require_login_and_web_channel(request):
    _bind_channel_locale(request)
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return None, JsonResponse({"result": False, "message": "未登录"}, status=401)
    channel_id = request.GET.get("channel_id")
    if not channel_id:
        return None, JsonResponse({"result": False, "message": "channel_id 必填"}, status=400)
    try:
        channel = get_enabled_channel(int(channel_id), PLATFORM_OR_WEB)
        current_team = request.COOKIES.get("current_team") or get_current_team(request) or "0"
        assert_org_access(channel, current_team, getattr(request.user, "group_list", None))
    except (TypeError, ValueError):
        return None, JsonResponse({"result": False, "message": "channel_id 无效"}, status=400)
    except SkillChannelChatError as e:
        return None, JsonResponse({"result": False, "message": e.message}, status=e.status)
    return channel, None


def list_skill_channel_conversations(request):
    """当前用户在当前渠道下的会话列表。Web 对话不混入 Web 发布等其它渠道。"""
    _bind_channel_locale(request)
    channel, error = _require_login_and_web_channel(request)
    if error:
        return error
    data = list_skill_conversations_for_user(
        skill_id=channel.skill_id,
        external_user_id=saas_external_user_id(request.user),
        channel_id=channel.id,
    )
    return JsonResponse({"result": True, "data": data})


@require_POST
def set_platform_answer_feedback(request, message_id):
    channel, error = _require_login_and_web_channel(request)
    if error:
        return error
    if channel.channel_type != SkillChannelChoices.PLATFORM:
        return JsonResponse({"result": False, "message": "渠道类型不匹配"}, status=400)
    body, error = parse_json_body(request)
    if error or not isinstance(body, dict) or not isinstance(body.get("session_id"), str) or not body["session_id"]:
        return JsonResponse({"result": False, "message": "session_id 必填"}, status=400)
    feedback = body.get("feedback")
    if "feedback" not in body or (feedback is not None and feedback not in SkillConversationMessage.Feedback.values):
        return JsonResponse({"result": False, "message": "评价无效"}, status=400)
    answers = SkillConversationMessage.objects.filter(
        pk=message_id,
        role=SkillConversationMessage.ROLE_ASSISTANT,
        conversation__session_id=body["session_id"],
        conversation__is_active=True,
        conversation__channel=channel,
        conversation__external_user_id=saas_external_user_id(request.user),
    )
    result = {"feedback": feedback}
    if "feedback_detail" in body:
        detail = body["feedback_detail"]
        if feedback is None or not isinstance(detail, dict):
            return JsonResponse({"result": False, "message": "请先评价回复"}, status=400)
        # 0095 版窗口只发送单个 reason。
        reasons = detail.get("reasons", [detail["reason"]] if detail.get("reason") else [])
        allowed = SkillConversationMessage.FEEDBACK_REASONS[feedback]
        comment = detail.get("comment", "")
        if (
            not isinstance(reasons, list)
            or len(reasons) > len(allowed)
            or any(reason not in allowed for reason in reasons)
            or len(set(reasons)) != len(reasons)
            or not isinstance(comment, str)
            or len(comment) > 500
        ):
            return JsonResponse({"result": False, "message": "评价标签或说明无效"}, status=400)
        comment = comment.strip()
        if not answers.filter(feedback=feedback).update(feedback_reasons=reasons, feedback_comment=comment):
            return JsonResponse({"result": False, "message": "回复不存在或评价已更改"}, status=404)
        result["feedback_detail"] = {"reasons": reasons, "reason": reasons[0] if reasons else "", "comment": comment}
    else:
        with transaction.atomic():
            answer = answers.select_for_update().only("feedback").first()
            if answer is None:
                return JsonResponse({"result": False, "message": "回答不存在"}, status=404)
            if answer.feedback != feedback:
                answers.update(feedback=feedback, feedback_reasons=[], feedback_comment="")
    return JsonResponse({"result": True, "data": result})


def list_skill_channel_session_messages(request):
    """当前用户指定会话的消息列表。"""
    _bind_channel_locale(request)
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return JsonResponse({"result": False, "message": "未登录"}, status=401)
    session_id = request.GET.get("session_id") or ""
    if not session_id:
        return JsonResponse({"result": False, "message": "session_id 必填"}, status=400)
    try:
        messages, conversation = get_skill_session_history(session_id=session_id, external_user_id=saas_external_user_id(request.user))
    except SkillChannelChatError as e:
        return JsonResponse({"result": False, "message": e.message}, status=e.status)
    return JsonResponse(
        {
            "result": True,
            "data": {
                "messages": messages,
                "llm_context_usage": summarize_skill_session_usage(conversation),
            },
        }
    )


def delete_skill_channel_session(request):
    """删除当前用户的一条智能体会话（级联消息）。"""
    _bind_channel_locale(request)
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return JsonResponse({"result": False, "message": "未登录"}, status=401)
    session_id = ""
    keep_memory = False
    try:
        body = json.loads(request.body.decode("utf-8") or "{}") if request.body else {}
        session_id = body.get("session_id") or request.POST.get("session_id") or ""
        keep_memory = bool(body.get("keep_memory"))
    except Exception:
        session_id = request.POST.get("session_id") or ""
    if not session_id:
        return JsonResponse({"result": False, "message": "session_id 必填"}, status=400)
    try:
        from apps.opspilot.models.conversation_run import ConversationQueue
        from apps.opspilot.services.conversation_runs import RunConflict, clear_queue

        with transaction.atomic():
            queues = ConversationQueue.objects.select_for_update().filter(entry="platform", session_id=session_id)
            for queue in queues:
                if queue.owner_id != request.user.pk or str(queue.team_id) != str(get_current_team(request)):
                    raise SkillChannelChatError("无权删除该会话", status=403)
                clear_queue(queue.owner_id, queue.team_id, "platform", queue.target_id, session_id)
            delete_skill_session(
                session_id=session_id,
                external_user_id=saas_external_user_id(request.user),
                keep_memory=keep_memory,
            )
    except RunConflict as exc:
        return JsonResponse({"result": False, "message": str(exc)}, status=409)
    except SkillChannelChatError as e:
        return JsonResponse({"result": False, "message": e.message}, status=e.status)
    return JsonResponse({"result": True})


def execute_skill_channel_chat(request, channel_id):
    """平台 / Web 登录态 SSE 对话（channel_type 须为 platform 或 web_chat）。"""
    _bind_channel_locale(request)
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return create_error_stream_response(_shown(request, "未登录"))
    kwargs, parse_error = parse_json_body(request)
    if parse_error:
        return create_error_stream_response(_shown(request, parse_error))
    try:
        choice_options = read_chat_choice_options(kwargs)
    except ValueError as e:
        return create_error_stream_response(_shown(request, str(e)))
    message = kwargs.get("message", "") or kwargs.get("user_message", "")
    attachment_ids = kwargs.get("attachment_ids") or []
    distribute_file_ids = kwargs.get("distribute_file_ids") or []
    if not message and not attachment_ids and not distribute_file_ids:
        return create_error_stream_response(_shown(request, "message 必填"))
    session_id = kwargs.get("session_id") or kwargs.get("sessionId") or ""
    page_context = kwargs.get("page_context")
    try:
        channel = get_enabled_channel(int(channel_id), PLATFORM_OR_WEB)
        current_team = request.COOKIES.get("current_team") or get_current_team(request) or "0"
        assert_org_access(channel, current_team, getattr(request.user, "group_list", None))
        external_user_id = saas_external_user_id(request.user)
        return stream_skill_channel_chat(
            channel=channel,
            user_message=message,
            request=request,
            external_user_id=external_user_id,
            session_id=session_id or None,
            page_context=page_context,
            attachment_ids=attachment_ids,
            distribute_file_ids=distribute_file_ids,
            include_message_receipt=channel.channel_type == SkillChannelChoices.PLATFORM and kwargs.get("include_message_receipt") is True,
            choice_id=str(kwargs.get("choice_id") or "") or None,
            choice_option=str(kwargs.get("choice_option") or "") or None,
            choice_options=choice_options,
            reply_to_choice_id=str(kwargs.get("reply_to_choice_id") or "") if "reply_to_choice_id" in kwargs else None,
        )
    except SkillChannelChatError as e:
        return create_error_stream_response(_shown(request, e.message))


@api_exempt
def execute_skill_embedded_chat(request, skill_id, channel_id=None, public_id=None):
    """嵌入式对话：Api-Authorization + 固定 skill_id + public_id（兼容历史 channel_id）。"""
    _bind_channel_locale(request)
    kwargs, parse_error = parse_json_body(request)
    if parse_error:
        return JsonResponse({"result": False, "message": parse_error}, status=400)
    try:
        choice_options = read_chat_choice_options(kwargs)
    except ValueError as e:
        return JsonResponse({"result": False, "message": str(e)}, status=400)
    message = (kwargs or {}).get("message", "") or (kwargs or {}).get("user_message", "")
    attachment_ids = (kwargs or {}).get("attachment_ids") or []
    if not message and not attachment_ids:
        return create_error_stream_response(_shown(request, "message 必填"))
    session_id = (kwargs or {}).get("session_id") or (kwargs or {}).get("sessionId") or ""
    try:
        user_secret, team_id = authenticate_embedded(request)
        channel = get_enabled_channel(public_id if public_id is not None else channel_id, EMBEDDED)
        if int(channel.skill_id) != int(skill_id):
            raise SkillChannelChatError("skill_id 与渠道不匹配", status=400)
        assert_org_access(channel, team_id)
        mark_api_secret_identity(user_secret)
        request.user = user_secret
        request._api_current_team = team_id
        return stream_skill_channel_chat(
            channel=channel,
            user_message=message,
            request=request,
            external_user_id=f"{user_secret.username}@{user_secret.domain}",
            session_id=session_id or None,
            identity_user=user_secret,
            attachment_ids=attachment_ids,
            choice_id=str(kwargs.get("choice_id") or "") or None,
            choice_option=str(kwargs.get("choice_option") or "") or None,
            choice_options=choice_options,
            reply_to_choice_id=str(kwargs.get("reply_to_choice_id") or "") if "reply_to_choice_id" in kwargs else None,
        )
    except SkillChannelChatError as e:
        return create_error_stream_response(_shown(request, e.message))


def _im_channel_id(channel_id=None, public_id=None, channel_type=None):
    if public_id is None:
        return channel_id
    channel = SkillChannel.objects.filter(public_id=public_id, channel_type=channel_type).first()
    return channel.id if channel else None


@api_exempt
def execute_skill_channel_im(request, channel_id=None, channel_type=None, public_id=None):
    """IM 回调入口：企微 aibot / 企微应用 / 公众号 / 钉钉 / 飞书 HTTP 已接完整协议。

    GET 用于 URL 校验；POST 在渠道未启用时拒绝。企微/钉钉/公众号/飞书不校验组织。
    对外 URL 使用 public_id；整数 channel_id 路径仅兼容已部署回调。
    """
    channel_ref = public_id if public_id is not None else channel_id
    logger.info(
        SKILL_CHANNEL_IM_ACCEPTED_TEMPLATE,
        channel_ref,
        safe_log_value(channel_type),
        safe_log_value(request.method),
    )
    resolved_id = _im_channel_id(channel_id=channel_id, public_id=public_id, channel_type=channel_type)
    if resolved_id is None:
        if request.method == "GET":
            return HttpResponse("fail", status=403)
        return JsonResponse({"result": False, "message": "渠道不存在或已下线"}, status=403)
    channel_id = resolved_id
    if channel_type == SkillChannelChoices.ENTERPRISE_WECHAT_AIBOT:
        from apps.opspilot.services.skill_channel_aibot import SkillChannelAibotUtils

        return SkillChannelAibotUtils(channel_id).handle_request(request)

    if channel_type == SkillChannelChoices.ENTERPRISE_WECHAT:
        from apps.opspilot.services.skill_channel_wechat import SkillChannelWechatUtils

        return SkillChannelWechatUtils(channel_id).handle_request(request)

    if channel_type == SkillChannelChoices.WECHAT_OFFICIAL:
        from apps.opspilot.services.skill_channel_wechat_official import SkillChannelWechatOfficialUtils

        return SkillChannelWechatOfficialUtils(channel_id).handle_request(request)

    if channel_type == SkillChannelChoices.DINGTALK:
        from apps.opspilot.services.skill_channel_dingtalk import SkillChannelDingtalkUtils

        return SkillChannelDingtalkUtils(channel_id).handle_request(request)

    if channel_type == SkillChannelChoices.FEISHU:
        from apps.opspilot.services.skill_channel_feishu import SkillChannelFeishuUtils

        return SkillChannelFeishuUtils(channel_id).handle_request(request)

    channel = SkillChannel.objects.filter(id=channel_id, channel_type=channel_type).first()
    if not channel or not channel.enabled:
        if request.method == "GET":
            return HttpResponse("fail", status=403)
        return JsonResponse({"result": False, "message": "渠道不存在或已下线"}, status=403)

    if request.method == "GET":
        return HttpResponse("success")

    return JsonResponse({"result": False, "message": f"不支持的渠道类型: {channel_type}"}, status=400)
