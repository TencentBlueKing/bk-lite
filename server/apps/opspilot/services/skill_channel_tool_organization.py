"""技能渠道上，平台用户调用内置工具时使用的组织。

一条记录对应一个渠道和一个平台用户。未绑定、已绑定、等待选择三态互斥。
工具只向本模块要调用方身份。答复文案由 IM 入口发给用户。
"""

from __future__ import annotations

from dataclasses import dataclass

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.enum import SkillChannelChoices
from apps.opspilot.models import SkillChannel, SkillChannelToolOrganization, SkillConversationMessage
from apps.opspilot.services.skill_channel_account_association import SkillChannelSenderDenied, resolve_skill_channel_actor
from apps.system_mgmt.models import Group, User

TOOL_ACTOR_KEY = "skill_channel_tool_actor"
GUEST_GROUP_NAME = "OpsPilotGuest"
SWITCH_COMMAND = "/切换组织"
CANCEL_COMMAND = "/取消"
_FEISHU_SLASH_GAP = " \t\u00a0\u3000"
_SERVER_TOOL_ACTOR_TOKEN = object()
EMPTY_REPLY = "没有可用组织"
CANCEL_REPLY = "已取消"

ORG_CHANNEL_TYPES = frozenset(
    {
        SkillChannelChoices.ENTERPRISE_WECHAT,
        SkillChannelChoices.ENTERPRISE_WECHAT_AIBOT,
        SkillChannelChoices.DINGTALK,
        SkillChannelChoices.FEISHU,
    }
)

BOUND_LOG = "event=skill_channel_tool_org_bound channel_id=%s user_id=%s team_id=%s"
WAITING_LOG = "event=skill_channel_tool_org_waiting channel_id=%s user_id=%s choice_count=%s resume=%s"
CLEARED_LOG = "event=skill_channel_tool_org_cleared channel_id=%s user_id=%s reason=%s"


class OrganizationChoiceRequired(Exception):
    """这次工具调用要先让用户选定组织。reply 是发给用户的全文。"""

    def __init__(self, reply: str):
        super().__init__(reply)
        self.reply = reply


@dataclass(frozen=True)
class ImTurn:
    action: str
    reply: str = ""
    replay_conversation_id: int | None = None


class _ServerToolActor:
    """IM 入口盖上的章。请求 JSON 只能变成 dict，造不出这个对象。"""

    __slots__ = ("channel_id", "user_id", "conversation_id")

    def __init__(self, channel_id: int, user_id: int, conversation_id: int, token: object):
        if token is not _SERVER_TOOL_ACTOR_TOKEN:
            raise TypeError("skill channel tool actor is server-only")
        self.channel_id = channel_id
        self.user_id = user_id
        self.conversation_id = conversation_id

    def as_dict(self) -> dict:
        return {
            "channel_id": self.channel_id,
            "user_id": self.user_id,
            "conversation_id": self.conversation_id,
        }


def discard_client_tool_actor(params) -> None:
    """网页执行入口丢掉客户端传来的工具用户盖章。"""
    if isinstance(params, dict):
        params.pop(TOOL_ACTOR_KEY, None)


def attach_server_tool_actor(params: dict, *, channel_id: int, user_id: int, conversation_id: int) -> None:
    """IM 入口在参数组装完成后盖章。请求里的同名值先丢掉。"""
    discard_client_tool_actor(params)
    stamp = tool_actor_stamp(channel_id, user_id, conversation_id)
    if stamp is None:
        return
    params[TOOL_ACTOR_KEY] = _ServerToolActor(
        stamp["channel_id"],
        stamp["user_id"],
        stamp["conversation_id"],
        _SERVER_TOOL_ACTOR_TOKEN,
    )


def server_tool_actor_payload(value) -> dict | None:
    """只认服务端盖章对象。请求或模型写来的 dict 返回 None。"""
    if not isinstance(value, _ServerToolActor):
        return None
    return value.as_dict()


def accepted_tool_actor(value) -> dict | None:
    """运行时三个正整数，或服务端盖章对象。其它形状丢掉。"""
    if isinstance(value, _ServerToolActor):
        value = value.as_dict()
    if not isinstance(value, dict):
        return None
    parsed = {}
    for key in ("channel_id", "user_id", "conversation_id"):
        number = _strict_positive_int(value.get(key))
        if number is None:
            return None
        parsed[key] = number
    return parsed


def tool_actor_stamp(channel_id: int, user_id: int, conversation_id: int) -> dict | None:
    return accepted_tool_actor(
        {
            "channel_id": channel_id,
            "user_id": user_id,
            "conversation_id": conversation_id,
        }
    )


def actor_or_none(channel, external_user_id: str):
    try:
        return resolve_skill_channel_actor(channel, external_user_id or "")
    except SkillChannelSenderDenied:
        return None


def _command_text(channel, user_message: str) -> str:
    """去掉首尾空白。飞书会在斜杠和这两句指令之间插空白，只收这两句。"""
    text = (user_message or "").strip()
    if getattr(channel, "channel_type", "") != SkillChannelChoices.FEISHU or not text.startswith("/"):
        return text
    rest = text[1:].lstrip(_FEISHU_SLASH_GAP)
    if rest == text[1:]:
        return text
    candidate = f"/{rest}"
    if candidate in {SWITCH_COMMAND, CANCEL_COMMAND}:
        return candidate
    return text


def incoming_message_is_org_control(channel, actor, user_message: str) -> bool:
    """这条消息会在模型之前被组织门处理，不能再写进用户消息。"""
    if actor is None or getattr(channel, "channel_type", "") not in ORG_CHANNEL_TYPES:
        return False
    text = _command_text(channel, user_message)
    row = _row(getattr(channel, "id", None), getattr(actor, "id", None))
    if _is_waiting(row):
        return True
    return text == SWITCH_COMMAND


def begin_im_turn(channel, actor, user_message: str) -> ImTurn:
    """模型开始前处理整句指令。会改绑定。"""
    if actor is None or getattr(channel, "channel_type", "") not in ORG_CHANNEL_TYPES:
        return ImTurn("run")
    text = _command_text(channel, user_message)
    row = _row(channel.id, actor.id)
    if _is_waiting(row):
        return _while_waiting(channel, actor, row, text)
    if text == SWITCH_COMMAND:
        return _switch_now(channel, actor)
    return ImTurn("run")


def resolve_skill_channel_tool_caller(config) -> dict | None:
    """工具调用的调用方身份。没有渠道盖章时返回 None，沿用原有身份。

    多个候选或没有可用组织时抛出 OrganizationChoiceRequired，不返回身份。
    """
    stamp = _stamp_from_config(config)
    if stamp is None:
        return None
    channel = SkillChannel.objects.filter(pk=stamp["channel_id"]).first()
    user = User.objects.filter(pk=stamp["user_id"]).first()
    if channel is None or user is None or channel.channel_type not in ORG_CHANNEL_TYPES:
        return None
    candidates = candidate_choices(user, channel)
    valid = {item["team_id"] for item in candidates}
    row = _row(channel.id, user.id)
    if row is not None and row.team_id in valid:
        if _is_waiting(row):
            row.waiting = None
            row.save(update_fields=["waiting"])
        return _identity(user, row.team_id)
    if row is not None and row.team_id:
        _clear_binding(row, "stale")
    elif row is not None and _is_waiting(row):
        raise OrganizationChoiceRequired(format_choice_list(_choices(row)))
    if not candidates:
        raise OrganizationChoiceRequired(EMPTY_REPLY)
    if len(candidates) == 1:
        _bind(channel.id, user.id, candidates[0]["team_id"], announce=True)
        return _identity(user, candidates[0]["team_id"])
    _save_waiting(channel.id, user.id, candidates, stamp["conversation_id"])
    raise OrganizationChoiceRequired(format_choice_list(candidates))


def append_binding_notice(text: str, channel, user) -> str:
    notice = _consume_notice(channel.id, user.id)
    if not notice:
        return text
    body = (text or "").rstrip()
    if not body:
        return notice
    return f"{body}\n{notice}"


def candidate_choices(user, channel) -> list[dict]:
    ids = _int_set(getattr(user, "group_list", None)) & _int_set(getattr(channel, "usage_team", None))
    paths = _paths_for(ids)
    choices = [{"team_id": team_id, "path": path} for team_id, path in paths.items()]
    choices.sort(key=lambda item: (item["path"], item["team_id"]))
    return choices


def format_choice_list(choices: list[dict]) -> str:
    lines = ["请选择组织，回复序号或完整路径。"]
    for index, choice in enumerate(choices, start=1):
        lines.append(f"{index}. {choice['path']}")
    lines.append(f"例如回复 1 或 {choices[0]['path']}。")
    lines.append("要重新选择请发送 /切换组织，要退出请发送 /取消。")
    return "\n".join(lines)


def _while_waiting(channel, actor, row, text: str) -> ImTurn:
    choices = _choices(row)
    if text == CANCEL_COMMAND:
        _clear_waiting(row)
        return ImTurn("reply", CANCEL_REPLY)
    if text == SWITCH_COMMAND:
        return ImTurn("reply", format_choice_list(choices))
    picked = _match(text, choices)
    if picked is None:
        return ImTurn("reply", format_choice_list(choices))
    resume_id = _resume_id(row)
    if resume_id and _conversation_has_user_text(resume_id):
        _bind(channel.id, actor.id, picked["team_id"], announce=True)
        return ImTurn("replay", reply=_switched_reply(picked["path"]), replay_conversation_id=resume_id)
    _bind(channel.id, actor.id, picked["team_id"], announce=False)
    return ImTurn("reply", _switched_reply(picked["path"]))


def _switch_now(channel, actor) -> ImTurn:
    choices = candidate_choices(actor, channel)
    if not choices:
        row = _row(channel.id, actor.id)
        if row is not None and (row.team_id or _is_waiting(row)):
            _clear_binding(row, "empty")
        return ImTurn("reply", EMPTY_REPLY)
    if len(choices) == 1:
        _bind(channel.id, actor.id, choices[0]["team_id"], announce=False)
        return ImTurn("reply", f"当前组织是 {choices[0]['path']}，没有其他可选组织。")
    _save_waiting(channel.id, actor.id, choices, None)
    return ImTurn("reply", format_choice_list(choices))


def _bind(channel_id: int, user_id: int, team_id: int, *, announce: bool) -> None:
    row, _created = SkillChannelToolOrganization.objects.get_or_create(channel_id=channel_id, user_id=user_id)
    row.team_id = team_id
    row.waiting = None
    row.announce_pending = announce
    row.save(update_fields=["team_id", "waiting", "announce_pending"])
    logger.info(BOUND_LOG, channel_id, user_id, team_id)


def _save_waiting(channel_id: int, user_id: int, choices: list[dict], resume_conversation_id: int | None) -> None:
    row, _created = SkillChannelToolOrganization.objects.get_or_create(channel_id=channel_id, user_id=user_id)
    row.team_id = None
    row.announce_pending = False
    row.waiting = {
        "choices": [{"team_id": item["team_id"], "path": item["path"]} for item in choices],
        "resume_conversation_id": resume_conversation_id,
    }
    row.save(update_fields=["team_id", "announce_pending", "waiting"])
    logger.info(WAITING_LOG, channel_id, user_id, len(choices), 1 if resume_conversation_id else 0)


def _clear_waiting(row) -> None:
    row.team_id = None
    row.waiting = None
    row.announce_pending = False
    row.save(update_fields=["team_id", "waiting", "announce_pending"])
    logger.info(CLEARED_LOG, row.channel_id, row.user_id, "cancel")


def _clear_binding(row, reason: str) -> None:
    row.team_id = None
    row.waiting = None
    row.announce_pending = False
    row.save(update_fields=["team_id", "waiting", "announce_pending"])
    logger.info(CLEARED_LOG, row.channel_id, row.user_id, reason)


def _consume_notice(channel_id: int, user_id: int) -> str:
    row = _row(channel_id, user_id)
    if row is None or not row.announce_pending or not row.team_id:
        return ""
    team_id = row.team_id
    row.announce_pending = False
    row.save(update_fields=["announce_pending"])
    path = _paths_for({team_id}).get(team_id)
    if not path:
        return ""
    return f"当前组织是 {path}。要换组织请发送 /切换组织。"


def _identity(user, team_id: int) -> dict:
    return {
        "username": user.username,
        "domain": user.domain or "",
        "team_id": int(team_id),
        "include_children": False,
    }


def _row(channel_id, user_id):
    if not channel_id or not user_id:
        return None
    return SkillChannelToolOrganization.objects.filter(channel_id=channel_id, user_id=user_id).first()


def _is_waiting(row) -> bool:
    return bool(_choices(row)) and not getattr(row, "team_id", None)


def _choices(row) -> list[dict]:
    waiting = getattr(row, "waiting", None)
    if not isinstance(waiting, dict):
        return []
    raw = waiting.get("choices")
    if not isinstance(raw, list):
        return []
    choices = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        team_id = _strict_positive_int(item.get("team_id"))
        path = item.get("path")
        if team_id is None or not isinstance(path, str) or not path:
            continue
        choices.append({"team_id": team_id, "path": path})
    return choices


def _resume_id(row) -> int | None:
    waiting = row.waiting if isinstance(row.waiting, dict) else {}
    return _strict_positive_int(waiting.get("resume_conversation_id"))


def _match(text: str, choices: list[dict]) -> dict | None:
    if text.isdigit() and str(int(text)) == text:
        index = int(text)
        if 1 <= index <= len(choices):
            return choices[index - 1]
        return None
    for choice in choices:
        if choice["path"] == text:
            return choice
    return None


def _conversation_has_user_text(conversation_id: int) -> bool:
    contents = SkillConversationMessage.objects.filter(
        conversation_id=conversation_id,
        role=SkillConversationMessage.ROLE_USER,
    ).values_list("content", flat=True)
    return any(isinstance(item, str) and item.strip() for item in contents)


def _switched_reply(path: str) -> str:
    return f"已切换到 {path}。"


def _stamp_from_config(config) -> dict | None:
    if not isinstance(config, dict):
        return None
    configurable = config.get("configurable")
    if not isinstance(configurable, dict):
        return None
    return accepted_tool_actor(configurable.get(TOOL_ACTOR_KEY))


def _strict_positive_int(value) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value <= 0:
        return None
    return value


def _int_set(values) -> set[int]:
    found = set()
    for value in values or []:
        raw = value.get("id") if isinstance(value, dict) else value
        number = raw if isinstance(raw, int) and not isinstance(raw, bool) else None
        if number is None:
            try:
                if isinstance(raw, str) and raw.strip().isdigit():
                    number = int(raw.strip())
            except (TypeError, ValueError):
                number = None
        if isinstance(number, int) and number > 0:
            found.add(number)
    return found


def _paths_for(group_ids: set[int]) -> dict[int, str]:
    if not group_ids:
        return {}
    found = {row.id: row for row in Group.objects.filter(id__in=group_ids, is_delete=False)}
    pending = {row.parent_id for row in found.values() if row.parent_id and row.parent_id not in found}
    while pending:
        more = {row.id: row for row in Group.objects.filter(id__in=pending, is_delete=False)}
        if not more:
            break
        found.update(more)
        pending = {row.parent_id for row in more.values() if row.parent_id and row.parent_id not in found}
    paths = {}
    for group_id in group_ids:
        path = _path(group_id, found)
        if path:
            paths[group_id] = path
    return paths


def _path(group_id: int, found: dict[int, Group]) -> str | None:
    names = []
    seen = set()
    current = found.get(group_id)
    if current is None or current.name == GUEST_GROUP_NAME:
        return None
    while current is not None and current.id not in seen:
        seen.add(current.id)
        names.append(current.name)
        parent_id = current.parent_id or 0
        if not parent_id:
            break
        current = found.get(parent_id)
    names.reverse()
    return " / ".join(names)
