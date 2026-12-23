"""Resolve a queued input under current permissions and drive the existing AG-UI stream."""

from contextlib import aclosing

from asgiref.sync import sync_to_async
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Prefetch
from django.http import HttpRequest

from apps.base.models import User
from apps.core.utils.license_capacity import filter_permission_map
from apps.core.utils.user_group import normalize_user_group_ids
from apps.opspilot.enum import SkillChannelChoices
from apps.opspilot.harness.steering import SteeringInbox, active_inbox
from apps.opspilot.models import LLMModel, LLMSkill, SkillConversation
from apps.opspilot.models.conversation_run import ConversationInstruction, ConversationQueue, ConversationRun
from apps.opspilot.serializers.request_serializers import read_chat_choice_options
from apps.opspilot.services import skill_channel_chat_service as channels
from apps.opspilot.services.caller_identity import capture_caller_identity
from apps.opspilot.utils.prompt_utils import merge_skill_params
from apps.opspilot.utils.skill_execution_params import resolve_request_tools
from apps.opspilot.utils.skill_package_params import merge_package_params, validate_package_params
from apps.opspilot.viewsets.llm_view import LLMModelViewSet, LLMViewSet
from apps.system_mgmt.models import User as SystemUser
from apps.system_mgmt.services.user_access import is_account_expired, is_user_access_disabled


def _current_user(run):
    from apps.system_mgmt.nats.auth import build_user_authorization_context

    user = User.objects.filter(pk=run.owner_id, is_active=True).first()
    account = SystemUser.objects.filter(username=user.username, domain=user.domain).first() if user else None
    if not account or is_user_access_disabled(account) or is_account_expired(account):
        raise PermissionDenied
    account.group_list = normalize_user_group_ids(account.group_list)
    auth = build_user_authorization_context(account)
    for key in (
        "roles",
        "group_list",
        "group_tree",
        "role_ids",
        "module_admin_apps",
        "module_auditor_apps",
        "module_group_tree",
        "module_group_list",
        "timezone",
        "locale",
        "is_superuser",
        "is_auditor",
    ):
        setattr(user, key, auth[key])
    user.permission = filter_permission_map({k: set(v) for k, v in auth["permission"].items()})
    return user


def _request(user, team_id, include_children):
    request = HttpRequest()
    request.method = "POST"
    request.user = user
    request.COOKIES = {"current_team": str(team_id), "include_children": "1" if include_children else "0"}
    return request


def _target(user, team_id, include_children, entry, target_id, session_id):
    if not user.is_authenticated or not user.is_active or team_id not in normalize_user_group_ids(user.group_list):
        raise PermissionDenied
    if entry == "platform":
        try:
            channel = channels.get_enabled_channel(target_id, {SkillChannelChoices.PLATFORM})
            channels.assert_org_access(channel, team_id, user.group_list)
        except channels.SkillChannelChatError as exc:
            raise PermissionDenied from exc
        if (
            session_id
            and SkillConversation.objects.filter(session_id=session_id)
            .exclude(channel_id=target_id, skill_id=channel.skill_id, external_user_id=channels.saas_external_user_id(user), is_active=True)
            .exists()
        ):
            raise PermissionDenied
        if ConversationQueue.objects.filter(entry=entry, session_id=session_id).exclude(owner=user, team_id=team_id, target_id=target_id).exists():
            raise PermissionDenied
        return channel.skill, channel
    if entry != "test":
        raise PermissionDenied
    skill = LLMSkill.objects.filter(pk=target_id).first()
    if not skill:
        raise PermissionDenied
    if not user.is_superuser:
        permissions = getattr(user, "permission", {})
        if isinstance(permissions, dict):
            permissions = permissions.get("opspilot", ())
        if "skill_setting-View" not in permissions or not LLMViewSet().get_has_permission(
            user, skill, team_id, is_check=True, include_children=include_children
        ):
            raise PermissionDenied
    return skill, None


def authorize_run(user, team_id, include_children, entry, target_id, session_id, payload):
    skill, channel = _target(user, team_id, include_children, entry, target_id, session_id)
    if payload:
        _check_snapshot(user, team_id, include_children, skill, channel, payload)
    return skill, channel


def _check_snapshot(user, team_id, include_children, skill, channel, payload):
    if any(package not in (skill.skill_packages or []) for package in payload["skill_packages"]):
        raise PermissionDenied
    model = LLMModel.objects.filter(pk=payload["llm_model"], enabled=True).first()
    if not model or payload["skill_id"] != skill.pk:
        raise PermissionDenied
    if model.pk != skill.llm_model_id and (
        channel
        or not user.is_superuser
        and not LLMModelViewSet().get_has_permission(user, model, team_id, is_check=True, include_children=include_children)
    ):
        raise PermissionDenied
    tools = payload["tools"]
    if tools and len(resolve_request_tools(tools, skill.tools)) != len(tools):
        raise PermissionDenied


def freeze_payload(user, team_id, include_children, entry, target_id, session_id, payload):
    skill, channel = _target(user, team_id, include_children, entry, target_id, session_id)
    read_chat_choice_options(payload)
    keys = ("message", "user_message", "attachment_ids", "distribute_file_ids", "choice_id", "choice_option", "reply_to_choice_id", "choice_options")
    frozen = {key: payload[key] for key in keys if key in payload}
    frozen.update(
        skill_id=skill.pk,
        skill_name=skill.name,
        skill_packages=skill.skill_packages or [],
        skill_type=skill.skill_type,
        skill_params=skill.skill_params or [],
        skill_package_params=skill.skill_package_params or {},
    )
    if channel:
        if payload.get("page_context") is not None and not isinstance(payload["page_context"], dict):
            raise ValueError("页面上下文无效")
        frozen.update(
            skill_prompt=skill.skill_prompt,
            llm_model=skill.llm_model_id,
            tools=skill.tools or [],
            page_context=payload.get("page_context"),
            conversation_window_size=skill.conversation_window_size,
            enable_conversation_history=skill.enable_conversation_history,
        )
    else:
        window = payload.get("conversation_window_size")
        if window is not None and (type(window) is not int or not 1 <= window <= 100):
            raise ValueError("历史轮数无效")
        frozen["conversation_window_size"] = window
        if "skill_params" in payload:
            params = payload["skill_params"]
            if not isinstance(params, list) or any(not isinstance(item, dict) or not isinstance(item.get("key"), str) for item in params):
                raise ValueError("参数无效")
            frozen["skill_params"] = merge_skill_params(params, skill.skill_params) if params else []
        if "skill_package_params" in payload:
            frozen["skill_package_params"] = merge_package_params(
                validate_package_params(payload["skill_package_params"]), skill.skill_package_params or {}
            )
        if "skill_packages" in payload:
            packages = payload["skill_packages"]
            if not isinstance(packages, list) or any(not isinstance(item, dict) for item in packages):
                raise ValueError("技能包无效")
            frozen["skill_packages"] = [
                item
                for item in frozen["skill_packages"]
                if any(
                    item.get("id") is not None
                    and item.get("id") == p.get("id")
                    or item.get("package_id")
                    and item.get("package_id") == p.get("package_id")
                    for p in packages
                )
            ]
        frozen["skill_name"] = payload.get("skill_name", skill.name)
        frozen["group"] = team_id
        selected = payload.get("tools", skill.tools)
        if not isinstance(selected, list) or any(not isinstance(item, dict) for item in selected):
            raise ValueError("工具列表无效")
        frozen.update(
            skill_prompt=payload.get("skill_prompt", skill.skill_prompt),
            llm_model=payload.get("llm_model", skill.llm_model_id),
            tools=resolve_request_tools(selected, skill.tools) if selected else [],
            thread_id=session_id,
        )
    if not frozen["llm_model"]:
        raise ValueError("请选择模型")
    if not isinstance(frozen["llm_model"], (str, int)) or not str(frozen["llm_model"]).isdecimal() or not 0 < int(frozen["llm_model"]) < 2**63:
        raise ValueError("模型无效")
    frozen["llm_model"] = int(frozen["llm_model"])
    _check_snapshot(user, team_id, include_children, skill, channel, frozen)
    return frozen


def _debug_history(run, window):
    if not window:
        return []
    read = ConversationInstruction.objects.filter(status="read").defer("snapshot").order_by("created_at")
    previous = (
        run.conversation.runs.filter(status="completed")
        .prefetch_related("events", Prefetch("instructions", queryset=read))
        .order_by("-position", "-created_at", "-id")[:window]
    )
    history = []
    for item in reversed(list(previous)):
        history.append({"event": "user", "message": item.message})
        history.extend({"event": "user", "message": instruction.message} for instruction in item.instructions.all())
        content = channels.assemble_assistant_persist_content([row.event for row in sorted(item.events.all(), key=lambda e: e.id)])
        if text := channels.visible_assistant_text(content):
            history.append({"event": "bot", "message": text})
    return history


def _start(run):
    user = _current_user(run)
    params = run.payload
    skill, channel = authorize_run(user, run.team_id, run.include_children, run.entry, run.target_id, run.session_id, params)
    request = _request(user, run.team_id, run.include_children)
    capture_caller_identity(request)
    for key in ("skill_prompt", "tools", "conversation_window_size", "skill_packages", "skill_params", "skill_package_params", "skill_type"):
        setattr(skill, key, params[key])
    skill.name = params["skill_name"]
    if channel:
        skill.enable_conversation_history = params["enable_conversation_history"]
        return channels.stream_skill_channel_chat(
            channel=channel,
            user_message=run.message,
            request=request,
            external_user_id=channels.saas_external_user_id(user),
            session_id=run.session_id,
            page_context=params.get("page_context"),
            attachment_ids=params.get("attachment_ids"),
            distribute_file_ids=params.get("distribute_file_ids"),
            include_message_receipt=True,
            execution_id=str(run.execution_id),
            choice_id=params.get("choice_id"),
            choice_option=params.get("choice_option"),
            choice_options=read_chat_choice_options(params),
            reply_to_choice_id=params.get("reply_to_choice_id"),
        )
    params.update(
        user_message=run.message,
        thread_id=run.session_id,
        execution_id=str(run.execution_id),
        chat_history=_debug_history(run, params.get("conversation_window_size")),
    )
    request.data = params
    view = LLMViewSet()
    view.request = request
    view._bind_language_loader(request)
    return view._execute_agui(request, skill)


async def execute_run(run):
    from apps.opspilot.services.conversation_runs import ack_instruction, pending_instructions

    response = await sync_to_async(_start)(run)
    if not response.streaming:
        raise PermissionDenied
    token = active_inbox.set(SteeringInbox(str(run.execution_id), pending_instructions, ack_instruction))
    try:
        async with aclosing(channels._aiter_stream(response.streaming_content)) as stream:
            async for chunk in stream:
                yield chunk
    finally:
        active_inbox.reset(token)


@transaction.atomic
def submit_run_approval(actor, decision):
    from apps.opspilot.services.approval import submit_approval_decision

    run = ConversationRun.objects.select_for_update().filter(execution_id=decision["execution_id"]).first()
    if not run:
        return False
    user = _current_user(run)
    if (actor.username, actor.domain, int(actor.team)) != (user.username, user.domain, run.team_id) or run.status != ConversationRun.Status.RUNNING:
        raise PermissionDenied
    authorize_run(user, run.team_id, run.include_children, run.entry, run.target_id, run.session_id, run.payload)
    last = (
        run.events.filter(
            event__type="CUSTOM",
            event__name__in=("approval_request", "approval_submitted", "approval_result"),
            event__value__tool_call_id=decision["tool_call_id"],
        )
        .order_by("-id")
        .first()
    )
    if not last or last.event["name"] != "approval_request" or last.event["value"].get("node_id") != decision["node_id"]:
        raise PermissionDenied
    run.events.create(
        event={"type": "CUSTOM", "name": "approval_submitted", "value": {"tool_call_id": decision["tool_call_id"], "decision": decision["decision"]}}
    )
    submit_approval_decision(**decision, decided_by=user.username)
    return True
