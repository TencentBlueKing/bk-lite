import json
import os
import uuid
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from apps.opspilot.enum import SkillChannelChoices
from apps.opspilot.models import LLMSkill, SkillChannel, SkillChannelToolOrganization, SkillConversation, SkillConversationMessage
from apps.opspilot.services.skill_channel_aibot_long_connection import WecomAibotConnection
from apps.opspilot.services.skill_channel_aibot_long_connection_agent import _run
from apps.opspilot.services.skill_channel_chat_service import append_message, execute_skill_channel_im_sync
from apps.opspilot.services.skill_channel_feishu_long_connection import FeishuConnection, FeishuInbound
from apps.opspilot.services.skill_channel_tool_organization import TOOL_ACTOR_KEY, OrganizationChoiceRequired
from apps.system_mgmt.models import Group, IMAccountAssociation, IMNotificationUserMapping, IntegrationInstance, User

pytestmark = pytest.mark.django_db

MODEL_TEXT = "模型回答"
SENDER = "ou_lanyu"
WECOM_USER = "zhangsan"
SESSION = "desk"
ROOM = "room-1"


class Probe:
    """假对话。只有工具真正会问的那个解析器被调用，下游 RPC 在它返回身份之后才计一次。"""

    def __init__(self):
        self.probe = True
        self.model = 0
        self.rpc = 0
        self.identity = None
        self.stamp = None
        self.prompts = []
        self.histories = []
        self.text_choice = False
        self.forged = {"username": "forged", "domain": "evil.test", "team_id": 99999, "include_children": True}
        from django.db import connections

        # 事件循环里 Django 会另开一份连接。解析要用这场测试已经打开的那份，内存库才看得见未提交的数据。
        self._db = connections["default"]

    def chat(self, params):
        self._enter(params)
        if self.probe:
            identity = self._resolve(params.get(TOOL_ACTOR_KEY))
            if identity is not None:
                self.rpc += 1
                self.identity = identity
        return {"content": MODEL_TEXT}

    async def stream(self, params, *_args, **_kwargs):
        self._enter(params)
        if self.probe:
            identity = self._resolve(params.get(TOOL_ACTOR_KEY))
            if identity is not None:
                self.rpc += 1
                self.identity = identity
        payload = json.dumps({"type": "TEXT_MESSAGE_CONTENT", "delta": MODEL_TEXT}, ensure_ascii=False)
        yield f"data: {payload}\n\n"
        yield 'data: {"type":"RUN_FINISHED"}\n\n'

    def _enter(self, params):
        self.model += 1
        self.stamp = params.get(TOOL_ACTOR_KEY)
        self.text_choice = params.get("feishu_text_choice") is True
        self.prompts.append(params.get("user_message"))
        self.histories.append(list(params.get("chat_history") or []))

    def _resolve(self, stamp):
        from apps.opspilot.services.skill_channel_tool_organization import resolve_skill_channel_tool_caller

        if not stamp:
            return None
        import asyncio

        from django.db import connections

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            if connections["default"] is not self._db:
                connections["default"] = self._db
        previous = os.environ.get("DJANGO_ALLOW_ASYNC_UNSAFE")
        os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = "true"
        try:
            return resolve_skill_channel_tool_caller({"configurable": {TOOL_ACTOR_KEY: stamp, "caller_identity": self.forged}})
        finally:
            if previous is None:
                os.environ.pop("DJANGO_ALLOW_ASYNC_UNSAFE", None)
            else:
                os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = previous


@contextmanager
def executing(probe):
    with (
        patch("apps.opspilot.services.skill_channel_chat_service.inject_skill_memory_prompt"),
        patch("apps.opspilot.services.skill_memory_service.inject_skill_memory_prompt"),
        patch("apps.opspilot.services.skill_channel_chat_service.maybe_schedule_skill_memory_write"),
        patch("apps.opspilot.services.skill_memory_service.maybe_schedule_skill_memory_write"),
        patch("apps.opspilot.services.python_sandbox.attachments.issue_attachment_grant", return_value="grant"),
        patch("apps.opspilot.services.chat_service.chat_service.chat", side_effect=probe.chat),
        patch("apps.opspilot.utils.agui_chat._generate_agui_stream", side_effect=probe.stream),
        patch(
            "apps.opspilot.services.skill_channel_aibot_long_connection_agent._files_for_execution",
            return_value=[],
        ),
    ):
        yield


def _instance(name, provider_key, **config):
    return IntegrationInstance.objects.create(
        name=name,
        provider_key=provider_key,
        enabled=True,
        status="ready",
        capability_status={"im_notification": "ready"},
        config=config,
    )


def _user(groups):
    return User.objects.create(
        user_id=str(uuid.uuid4()),
        username=f"user-{uuid.uuid4().hex[:8]}",
        display_name="蓝羽",
        email=f"{uuid.uuid4().hex[:8]}@example.com",
        password="",
        domain="domain.com",
        disabled=False,
        group_list=[{"id": group.id, "name": group.name} for group in groups],
    )


def _group(name, parent_id=0):
    return Group.objects.create(name=name, parent_id=parent_id)


def _leaf(suffix, root_name, leaf_name):
    root = _group(f"{root_name}{suffix}")
    leaf = _group(leaf_name, root.id)
    return leaf, f"{root.name} / {leaf_name}"


def _scene(channel_type, groups, *, linked=True, sender=SENDER, provider="feishu"):
    association = None
    if linked:
        association = IMAccountAssociation.objects.create(
            name=f"assoc-{uuid.uuid4().hex[:8]}",
            integration_instance=_instance(f"inst-{uuid.uuid4().hex[:8]}", provider, app_id="cli_1", corp_id="ww1", agent_id="1001"),
            platform_match_field="email",
            external_match_field="email",
            external_receive_field="user_id",
            status="ready",
        )
    user = _user(groups)
    if association is not None:
        snapshot = {"email": user.email, "open_id": sender, "userid": sender}
        IMNotificationUserMapping.objects.create(
            account_association=association,
            user=user,
            external_identity_key="userid" if provider == "wecom" else "email",
            external_identity_value=sender if provider == "wecom" else user.email,
            external_receive_key="user_id",
            external_snapshot=snapshot,
        )
    skill = LLMSkill.objects.create(name=f"skill-{uuid.uuid4().hex[:8]}", team=[groups[0].id], usage_team=[group.id for group in groups])
    channel = SkillChannel.objects.create(
        skill=skill,
        name=f"channel-{uuid.uuid4().hex[:8]}",
        channel_type=channel_type,
        account_association=association,
        channel_config={"app_id": "cli_1"} if provider == "feishu" else {},
        usage_team=[group.id for group in groups],
        enabled=True,
    )
    return SimpleNamespace(channel=channel, user=user, sender=sender)


def _ask(scene, text, probe, session_id=SESSION):
    with executing(probe):
        return execute_skill_channel_im_sync(
            channel=scene.channel,
            user_message=text,
            external_user_id=scene.sender,
            session_id=session_id,
        )


def _user_lines(channel, external_user_id=None):
    query = SkillConversationMessage.objects.filter(conversation__channel=channel, role=SkillConversationMessage.ROLE_USER)
    if external_user_id is not None:
        query = query.filter(conversation__external_user_id=external_user_id)
    return list(query.order_by("id").values_list("content", flat=True))


def _binding(channel, user):
    return SkillChannelToolOrganization.objects.filter(channel=channel, user=user).first()


def _list_reply(paths):
    lines = ["请选择组织，回复序号或完整路径。"]
    for index, path in enumerate(paths, start=1):
        lines.append(f"{index}. {path}")
    lines.append(f"例如回复 1 或 {paths[0]}。")
    lines.append("要重新选择请发送 /切换组织，要退出请发送 /取消。")
    return "\n".join(lines)


def _notice(path):
    return f"当前组织是 {path}。要换组织请发送 /切换组织。"


def _ordered(pairs):
    return sorted(pairs, key=lambda item: (item[0], item[1]))


class SentTransport:
    def __init__(self):
        self.sent = []

    def send_json(self, payload):
        self.sent.append(payload)


class Lane:
    def __init__(self, scene, probe):
        self.scene = scene
        self.probe = probe
        self.transport = SentTransport()
        self.connection = WecomAibotConnection(scene.channel, self.transport, _run)
        self.count = 0

    def say(self, content):
        self.count += 1
        start = len(self.transport.sent)
        self.connection.handle_frame(
            {
                "cmd": "aibot_msg_callback",
                "headers": {"req_id": f"req-{self.count}"},
                "body": {
                    "msgid": f"msg-{self.count}",
                    "chattype": "single",
                    "chatid": ROOM,
                    "from": {"userid": self.scene.sender},
                    "msgtype": "text",
                    "text": {"content": content},
                },
            }
        )
        finished = []
        for item in self.transport.sent[start:]:
            stream = (item.get("body") or {}).get("stream") or {}
            if stream.get("finish"):
                finished.append(stream.get("content"))
        [reply] = finished
        return reply


def test_one_group_continues_and_announces_once():
    suffix = uuid.uuid4().hex[:6]
    leaf, path = _leaf(suffix, "总部", "一线")
    scene = _scene(SkillChannelChoices.FEISHU, [leaf])
    probe = Probe()

    first = _ask(scene, "查告警", probe)
    assert first == f"{MODEL_TEXT}\n{_notice(path)}"
    assert probe.model == 1
    assert probe.rpc == 1
    assert probe.identity == {
        "username": scene.user.username,
        "domain": "domain.com",
        "team_id": leaf.id,
        "include_children": False,
    }
    from apps.opspilot.metis.llm.tools.rpc_identity import resolve_rpc_user_info
    from apps.opspilot.services.caller_identity import CALLER_IDENTITY_CONFIG_KEY

    info = resolve_rpc_user_info(
        {"configurable": {TOOL_ACTOR_KEY: probe.stamp, CALLER_IDENTITY_CONFIG_KEY: probe.forged}},
        "CMDB",
    )
    assert info == {"user": scene.user.username, "domain": "domain.com", "team": leaf.id, "include_children": False}

    second = _ask(scene, "再查一次", probe)
    assert second == MODEL_TEXT
    assert probe.model == 2
    assert probe.rpc == 2
    assert probe.identity["team_id"] == leaf.id
    assert _binding(scene.channel, scene.user).team_id == leaf.id
    assert _binding(scene.channel, scene.user).waiting is None


def test_many_groups_list_without_model_text_and_tool_wrappers_reraise():
    suffix = uuid.uuid4().hex[:6]
    first_leaf, first_path = _leaf(suffix, "分部", "二线")
    second_leaf, second_path = _leaf(suffix, "总部", "一线")
    ordered = _ordered([(first_path, first_leaf.id), (second_path, second_leaf.id)])
    paths = [path for path, _team_id in ordered]
    scene = _scene(SkillChannelChoices.FEISHU, [first_leaf, second_leaf])
    probe = Probe()

    reply = _ask(scene, "查告警", probe)
    assert reply == _list_reply(paths)
    assert MODEL_TEXT not in reply
    assert probe.model == 1
    assert probe.rpc == 0
    assert probe.identity is None
    row = _binding(scene.channel, scene.user)
    assert row.team_id is None
    assert row.waiting["resume_conversation_id"]
    assert [item["path"] for item in row.waiting["choices"]] == paths

    from apps.opspilot.metis.llm.tools.cmdb.utils import call_cmdb_params
    from apps.opspilot.metis.llm.tools.monitor.utils import call_monitor_rpc

    config = {"configurable": {TOOL_ACTOR_KEY: probe.stamp, "caller_identity": probe.forged}}
    with pytest.raises(OrganizationChoiceRequired) as cmdb_choice:
        call_cmdb_params("search_inst", config)
    with pytest.raises(OrganizationChoiceRequired) as monitor_choice:
        call_monitor_rpc("query", config)
    assert cmdb_choice.value.reply == reply
    assert monitor_choice.value.reply == reply


def test_bad_reply_resends_the_list_and_selection_resumes_without_a_duplicate_user_line():
    suffix = uuid.uuid4().hex[:6]
    first_leaf, first_path = _leaf(suffix, "分部", "二线")
    second_leaf, second_path = _leaf(suffix, "总部", "一线")
    ordered = _ordered([(first_path, first_leaf.id), (second_path, second_leaf.id)])
    paths = [path for path, _team_id in ordered]
    scene = _scene(SkillChannelChoices.FEISHU, [first_leaf, second_leaf])
    probe = Probe()
    probe.probe = False
    assert _ask(scene, "你好", probe) == MODEL_TEXT
    probe.probe = True

    listed = _ask(scene, "查告警", probe)
    assert listed == _list_reply(paths)
    assert probe.rpc == 0
    entered = probe.model

    bad = _ask(scene, " /切换组织 现在", probe)
    assert bad == listed
    assert probe.model == entered
    assert probe.rpc == 0
    assert _binding(scene.channel, scene.user).waiting["resume_conversation_id"]

    resumed = _ask(scene, " 1 ", probe)
    assert resumed == f"{MODEL_TEXT}\n{_notice(paths[0])}"
    assert probe.prompts[-1] == "查告警"
    assert probe.histories[-1] == [
        {"event": "user", "message": "你好"},
        {"event": "bot", "message": MODEL_TEXT},
    ]
    assert probe.rpc == 1
    assert probe.identity["team_id"] == ordered[0][1]
    assert probe.identity["include_children"] is False
    assert _user_lines(scene.channel) == ["你好", "查告警"]
    assert _binding(scene.channel, scene.user).waiting is None


def test_cancel_clears_the_resume_and_the_next_message_is_new():
    suffix = uuid.uuid4().hex[:6]
    first_leaf, first_path = _leaf(suffix, "分部", "二线")
    second_leaf, second_path = _leaf(suffix, "总部", "一线")
    scene = _scene(SkillChannelChoices.FEISHU, [first_leaf, second_leaf])
    probe = Probe()
    _ask(scene, "查告警", probe)
    entered = probe.model

    assert _ask(scene, "  /取消  ", probe) == "已取消"
    assert probe.model == entered
    row = _binding(scene.channel, scene.user)
    assert row.team_id is None
    assert row.waiting is None

    follow = _ask(scene, "换个问题", probe)
    assert probe.prompts[-1] == "换个问题"
    assert follow.startswith("请选择组织")
    assert _user_lines(scene.channel) == ["查告警", "换个问题"]


def test_switch_while_waiting_resends_the_list_and_keeps_the_resume():
    suffix = uuid.uuid4().hex[:6]
    first_leaf, first_path = _leaf(suffix, "分部", "二线")
    second_leaf, second_path = _leaf(suffix, "总部", "一线")
    ordered = _ordered([(first_path, first_leaf.id), (second_path, second_leaf.id)])
    paths = [path for path, _team_id in ordered]
    scene = _scene(SkillChannelChoices.FEISHU, [first_leaf, second_leaf])
    probe = Probe()
    _ask(scene, "查告警", probe)
    resume_id = _binding(scene.channel, scene.user).waiting["resume_conversation_id"]
    entered = probe.model

    assert _ask(scene, "/切换组织", probe) == _list_reply(paths)
    assert probe.model == entered
    assert _binding(scene.channel, scene.user).waiting["resume_conversation_id"] == resume_id

    resumed = _ask(scene, paths[1], probe)
    assert probe.prompts[-1] == "查告警"
    assert probe.identity["team_id"] == ordered[1][1]
    assert _notice(paths[1]) in resumed
    assert _user_lines(scene.channel) == ["查告警"]


def test_proactive_switch_does_not_replay_the_previous_question():
    suffix = uuid.uuid4().hex[:6]
    only, only_path = _leaf(suffix, "总部", "一线")
    scene = _scene(SkillChannelChoices.FEISHU, [only])
    probe = Probe()
    probe.probe = False
    assert _ask(scene, "先记一笔", probe) == MODEL_TEXT
    entered = probe.model

    assert _ask(scene, "/切换组织", probe) == f"当前组织是 {only_path}，没有其他可选组织。"
    assert probe.model == entered
    assert _binding(scene.channel, scene.user).announce_pending is False

    probe.probe = True
    follow = _ask(scene, "现在查", probe)
    assert follow == MODEL_TEXT
    assert probe.prompts[-1] == "现在查"
    assert probe.identity["team_id"] == only.id
    assert _notice(only_path) not in follow


def test_proactive_switch_among_many_confirms_without_replaying():
    suffix = uuid.uuid4().hex[:6]
    first_leaf, first_path = _leaf(suffix, "分部", "二线")
    second_leaf, second_path = _leaf(suffix, "总部", "一线")
    ordered = _ordered([(first_path, first_leaf.id), (second_path, second_leaf.id)])
    paths = [path for path, _team_id in ordered]
    scene = _scene(SkillChannelChoices.FEISHU, [first_leaf, second_leaf])
    probe = Probe()
    probe.probe = False
    assert _ask(scene, "先记一笔", probe) == MODEL_TEXT

    listed = _ask(scene, "/切换组织", probe)
    assert listed == _list_reply(paths)
    assert probe.model == 1
    assert _binding(scene.channel, scene.user).waiting["resume_conversation_id"] is None
    assert _binding(scene.channel, scene.user).team_id is None

    assert _ask(scene, "1", probe) == f"已切换到 {paths[0]}。"
    assert probe.model == 1
    assert _binding(scene.channel, scene.user).announce_pending is False
    assert _user_lines(scene.channel) == ["先记一笔"]

    probe.probe = True
    follow = _ask(scene, "新问题", probe)
    assert follow == MODEL_TEXT
    assert probe.prompts[-1] == "新问题"
    assert probe.identity["team_id"] == ordered[0][1]
    assert _user_lines(scene.channel) == ["先记一笔", "新问题"]


def test_cancel_when_not_waiting_is_an_ordinary_message():
    suffix = uuid.uuid4().hex[:6]
    first_leaf, first_path = _leaf(suffix, "分部", "二线")
    second_leaf, second_path = _leaf(suffix, "总部", "一线")
    scene = _scene(SkillChannelChoices.FEISHU, [first_leaf, second_leaf])
    probe = Probe()

    reply = _ask(scene, "/取消", probe)
    assert probe.prompts[-1] == "/取消"
    assert probe.model == 1
    assert probe.rpc == 0
    assert reply.startswith("请选择组织")


def test_stale_team_is_replaced_by_the_remaining_group():
    suffix = uuid.uuid4().hex[:6]
    gone, _gone_path = _leaf(suffix, "旧部", "旧组")
    kept, kept_path = _leaf(suffix, "总部", "一线")
    scene = _scene(SkillChannelChoices.FEISHU, [gone, kept])
    SkillChannelToolOrganization.objects.create(channel=scene.channel, user=scene.user, team_id=gone.id)
    gone.is_delete = True
    gone.save(update_fields=["is_delete"])
    probe = Probe()

    reply = _ask(scene, "查告警", probe)
    assert reply == f"{MODEL_TEXT}\n{_notice(kept_path)}"
    assert probe.rpc == 1
    assert probe.identity["team_id"] == kept.id
    assert _binding(scene.channel, scene.user).team_id == kept.id


def test_stale_team_with_no_remaining_group_refuses_without_rpc():
    suffix = uuid.uuid4().hex[:6]
    gone = _group(f"旧组{suffix}")
    guest = _group("OpsPilotGuest")
    scene = _scene(SkillChannelChoices.FEISHU, [gone, guest])
    SkillChannelToolOrganization.objects.create(channel=scene.channel, user=scene.user, team_id=gone.id)
    gone.is_delete = True
    gone.save(update_fields=["is_delete"])
    probe = Probe()

    reply = _ask(scene, "查告警", probe)
    assert reply == "没有可用组织"
    assert "请选择组织" not in reply
    assert probe.model == 1
    assert probe.rpc == 0
    row = _binding(scene.channel, scene.user)
    assert row.team_id is None
    assert row.waiting is None


def test_guest_group_is_excluded_from_the_choice():
    suffix = uuid.uuid4().hex[:6]
    guest = _group("OpsPilotGuest")
    leaf, path = _leaf(suffix, "总部", "一线")
    scene = _scene(SkillChannelChoices.FEISHU, [guest, leaf])
    probe = Probe()

    reply = _ask(scene, "查告警", probe)
    assert reply == f"{MODEL_TEXT}\n{_notice(path)}"
    assert "OpsPilotGuest" not in reply
    assert probe.identity["team_id"] == leaf.id
    assert probe.rpc == 1


def test_guest_only_user_gets_no_list():
    guest = _group("OpsPilotGuest")
    scene = _scene(SkillChannelChoices.FEISHU, [guest])
    probe = Probe()

    reply = _ask(scene, "查告警", probe)
    assert reply == "没有可用组织"
    assert "请选择组织" not in reply
    assert probe.rpc == 0


def test_unmapped_user_does_not_get_a_list():
    suffix = uuid.uuid4().hex[:6]
    leaf, path = _leaf(suffix, "总部", "一线")
    scene = _scene(SkillChannelChoices.FEISHU, [leaf], linked=False)
    probe = Probe()

    reply = _ask(scene, "查告警", probe)
    assert reply == MODEL_TEXT
    assert "请选择组织" not in reply
    assert path not in reply
    assert probe.model == 1
    assert probe.rpc == 0
    assert probe.identity is None
    assert probe.stamp is None
    assert _binding(scene.channel, scene.user) is None


@pytest.mark.asyncio
async def test_session_propagates_organization_choice():
    from unittest.mock import AsyncMock

    from langchain_core.tools import tool

    from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
    from apps.opspilot.services.pi_tools import ToolSession

    @tool
    def cmdb_search():
        """Search authorized resources."""
        raise OrganizationChoiceRequired("请选择组织，回复序号或完整路径。")

    session = ToolSession(BasicLLMRequest(user_message="查询资源"), AsyncMock())
    session.business.tools = [cmdb_search]
    async with session:
        with pytest.raises(OrganizationChoiceRequired) as raised:
            await session.call("cmdb_search", {}, "call-1")
    assert raised.value.reply.startswith("请选择组织")


def test_long_connection_one_group_announces_once():
    suffix = uuid.uuid4().hex[:6]
    leaf, path = _leaf(suffix, "总部", "一线")
    scene = _scene(SkillChannelChoices.ENTERPRISE_WECHAT_AIBOT, [leaf], sender=WECOM_USER, provider="wecom")
    probe = Probe()
    lane = Lane(scene, probe)
    with executing(probe):
        first = lane.say("查告警")
        second = lane.say("再查一次")
    assert first == f"{MODEL_TEXT}\n{_notice(path)}"
    assert second == MODEL_TEXT
    assert probe.rpc == 2
    assert probe.identity == {
        "username": scene.user.username,
        "domain": "domain.com",
        "team_id": leaf.id,
        "include_children": False,
    }


def test_long_connection_lists_resends_and_resumes_without_a_duplicate_user_line():
    suffix = uuid.uuid4().hex[:6]
    first_leaf, first_path = _leaf(suffix, "分部", "二线")
    second_leaf, second_path = _leaf(suffix, "总部", "一线")
    ordered = _ordered([(first_path, first_leaf.id), (second_path, second_leaf.id)])
    paths = [path for path, _team_id in ordered]
    scene = _scene(SkillChannelChoices.ENTERPRISE_WECHAT_AIBOT, [first_leaf, second_leaf], sender=WECOM_USER, provider="wecom")
    probe = Probe()
    lane = Lane(scene, probe)
    with executing(probe):
        probe.probe = False
        assert lane.say("你好") == MODEL_TEXT
        probe.probe = True
        listed = lane.say("查告警")
        after_list = (probe.model, probe.rpc)
        bad = lane.say("01")
        after_bad = (probe.model, probe.rpc)
        resumed = lane.say(paths[0])
    assert listed == _list_reply(paths)
    assert MODEL_TEXT not in listed
    assert after_list == (2, 0)
    assert bad == listed
    assert after_bad == after_list
    assert resumed == f"{MODEL_TEXT}\n{_notice(paths[0])}"
    assert probe.prompts[-1] == "查告警"
    assert probe.histories[-1] == [
        {"event": "user", "message": "你好"},
        {"event": "bot", "message": MODEL_TEXT},
    ]
    assert "查告警" not in [item["message"] for item in probe.histories[-1]]
    assert probe.identity["team_id"] == ordered[0][1]
    assert probe.identity["include_children"] is False
    assert _user_lines(scene.channel) == ["你好", "查告警"]


def test_long_connection_cancel_and_switch_while_waiting():
    suffix = uuid.uuid4().hex[:6]
    first_leaf, first_path = _leaf(suffix, "分部", "二线")
    second_leaf, second_path = _leaf(suffix, "总部", "一线")
    paths = [path for path, _team_id in _ordered([(first_path, first_leaf.id), (second_path, second_leaf.id)])]
    scene = _scene(SkillChannelChoices.ENTERPRISE_WECHAT_AIBOT, [first_leaf, second_leaf], sender=WECOM_USER, provider="wecom")
    probe = Probe()
    lane = Lane(scene, probe)
    with executing(probe):
        listed = lane.say("查告警")
        entered = probe.model
        resent = lane.say("/切换组织")
        resume_id = _binding(scene.channel, scene.user).waiting["resume_conversation_id"]
        cancelled = lane.say("/取消")
    assert listed == _list_reply(paths)
    assert resent == listed
    assert probe.model == entered
    assert resume_id
    assert cancelled == "已取消"
    assert _binding(scene.channel, scene.user).waiting is None
    assert _user_lines(scene.channel) == ["查告警"]


def test_long_connection_proactive_switch_does_not_replay():
    suffix = uuid.uuid4().hex[:6]
    first_leaf, first_path = _leaf(suffix, "分部", "二线")
    second_leaf, second_path = _leaf(suffix, "总部", "一线")
    ordered = _ordered([(first_path, first_leaf.id), (second_path, second_leaf.id)])
    paths = [path for path, _team_id in ordered]
    scene = _scene(SkillChannelChoices.ENTERPRISE_WECHAT_AIBOT, [first_leaf, second_leaf], sender=WECOM_USER, provider="wecom")
    probe = Probe()
    lane = Lane(scene, probe)
    with executing(probe):
        probe.probe = False
        assert lane.say("先记一笔") == MODEL_TEXT
        listed = lane.say("/切换组织")
        chosen = lane.say("2")
        probe.probe = True
        follow = lane.say("新问题")
    assert listed == _list_reply(paths)
    assert _binding(scene.channel, scene.user).waiting is None
    assert chosen == f"已切换到 {paths[1]}。"
    assert follow == MODEL_TEXT
    assert probe.prompts[-1] == "新问题"
    assert probe.identity["team_id"] == ordered[1][1]
    assert _user_lines(scene.channel) == ["先记一笔", "新问题"]


def _llm_model():
    return SimpleNamespace(
        openai_api_base="http://llm.example/v1",
        openai_api_key="key",
        model_name="gpt-4",
        protocol_type="openai",
        vendor_id=None,
        pk=1,
        context_window_tokens=8000,
    )


def _web_caller(team_id, username="web-caller"):
    return {
        "username": username,
        "domain": "domain.com",
        "team_id": team_id,
        "include_children": False,
    }


def _execute_style(caller, stamp):
    from apps.opspilot.enum import SkillTypeChoices
    from apps.opspilot.services.caller_identity import CALLER_IDENTITY_CONFIG_KEY

    return {
        "user_message": "查告警",
        "chat_history": [],
        "conversation_window_size": 10,
        "skill_prompt": "你是助手",
        "skill_params": [],
        "user_id": 1,
        "skill_type": SkillTypeChoices.KNOWLEDGE_TOOL,
        CALLER_IDENTITY_CONFIG_KEY: caller,
        TOOL_ACTOR_KEY: stamp,
    }


def _tool_users(kwargs):
    from apps.opspilot.metis.llm.tools.monitor.utils import resolve_monitor_user_info
    from apps.opspilot.metis.llm.tools.rpc_identity import resolve_rpc_user_info
    from apps.opspilot.services.chat_service import ChatService

    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(kwargs, _llm_model())
    config = {"configurable": chat_kwargs["extra_config"]}
    return resolve_rpc_user_info(config, "CMDB"), resolve_monitor_user_info(config)


def _forge_resume(scene, conversation_id):
    row = _binding(scene.channel, scene.user)
    waiting = dict(row.waiting)
    waiting["resume_conversation_id"] = conversation_id
    row.waiting = waiting
    row.save(update_fields=["waiting"])


def _other_conversation(channel, external_user_id, content):
    conversation = SkillConversation.objects.create(
        session_id=uuid.uuid4().hex,
        skill=channel.skill,
        channel=channel,
        external_user_id=external_user_id,
    )
    append_message(conversation, SkillConversationMessage.ROLE_USER, content)
    return conversation


class FeishuGateway:
    def __init__(self):
        self.replies = []

    def reply_markdown(self, message_id, text):
        self.replies.append(text)
        return f"om_reply_{len(self.replies)}"

    def reply_file(self, message_id, filename, content):
        return None

    def reply_image(self, message_id, filename, content, content_type):
        return None


class FeishuLane:
    def __init__(self, scene):
        self.scene = scene
        self.gateway = FeishuGateway()
        self.connection = FeishuConnection(scene.channel, self.gateway, _run, sync_agents=True)
        self.count = 0

    def say(self, content):
        self.count += 1
        before = len(self.gateway.replies)
        self.connection.handle(
            FeishuInbound(
                message_id=f"om_user_{self.count}",
                chat_id="oc_room",
                chat_type="p2p",
                message_type="text",
                text=content,
                mentions=[],
                sender_open_id=self.scene.sender,
                sender_type="user",
            )
        )
        [reply] = self.gateway.replies[before:]
        return reply


def test_execute_kwargs_keep_the_web_caller_and_do_not_touch_another_users_org():
    suffix = uuid.uuid4().hex[:6]
    caller_group = _group(f"网页组{suffix}")
    caller = _web_caller(caller_group.id)
    expected = {
        "user": "web-caller",
        "domain": "domain.com",
        "team": caller_group.id,
        "include_children": False,
    }

    fresh_leaf, _fresh_path = _leaf(suffix, "总部", "一线")
    fresh = _scene(SkillChannelChoices.FEISHU, [fresh_leaf])
    forged = {"channel_id": fresh.channel.id, "user_id": fresh.user.id, "conversation_id": 1}
    rpc, monitor = _tool_users(_execute_style(caller, forged))
    assert rpc == expected
    assert monitor == expected
    assert _binding(fresh.channel, fresh.user) is None

    kept, _kept_path = _leaf(suffix, "分部", "二线")
    stale_group = _group(f"旧组{suffix}")
    bound = _scene(SkillChannelChoices.FEISHU, [kept])
    row = SkillChannelToolOrganization.objects.create(
        channel=bound.channel,
        user=bound.user,
        team_id=stale_group.id,
        waiting={"choices": [{"team_id": stale_group.id, "path": "旧"}], "resume_conversation_id": 4},
        announce_pending=True,
    )
    before = (row.team_id, row.waiting, row.announce_pending)
    forged = {"channel_id": bound.channel.id, "user_id": bound.user.id, "conversation_id": 2}
    rpc, monitor = _tool_users(_execute_style(caller, forged))
    row.refresh_from_db()
    assert (row.team_id, row.waiting, row.announce_pending) == before
    assert rpc == expected
    assert monitor == expected


def test_im_short_and_long_connection_stamps_still_select_the_mapped_user():
    suffix = uuid.uuid4().hex[:6]
    leaf, path = _leaf(suffix, "总部", "一线")
    intruder_group = _group(f"闯入组{suffix}")
    intruder = _web_caller(intruder_group.id, username="web-intruder")
    intruder["include_children"] = True
    expected = {
        "user": None,
        "domain": "domain.com",
        "team": leaf.id,
        "include_children": False,
    }

    short = _scene(SkillChannelChoices.FEISHU, [leaf])
    probe = Probe()
    reply = _ask(short, "查告警", probe)
    assert reply == f"{MODEL_TEXT}\n{_notice(path)}"
    expected["user"] = short.user.username
    rpc, monitor = _tool_users(_execute_style(intruder, probe.stamp))
    assert rpc == expected
    assert monitor == expected

    long_scene = _scene(SkillChannelChoices.ENTERPRISE_WECHAT_AIBOT, [leaf], sender=WECOM_USER, provider="wecom")
    long_probe = Probe()
    lane = Lane(long_scene, long_probe)
    with executing(long_probe):
        assert lane.say("查告警") == f"{MODEL_TEXT}\n{_notice(path)}"
    expected["user"] = long_scene.user.username
    rpc, monitor = _tool_users(_execute_style(intruder, long_probe.stamp))
    assert rpc == expected
    assert monitor == expected


def test_feishu_long_connection_selection_resumes_the_original_question():
    suffix = uuid.uuid4().hex[:6]
    first_leaf, first_path = _leaf(suffix, "分部", "二线")
    second_leaf, second_path = _leaf(suffix, "总部", "一线")
    ordered = _ordered([(first_path, first_leaf.id), (second_path, second_leaf.id)])
    paths = [path for path, _team_id in ordered]
    scene = _scene(SkillChannelChoices.FEISHU, [first_leaf, second_leaf])
    probe = Probe()
    lane = FeishuLane(scene)
    with executing(probe):
        listed = lane.say("查告警")
        resumed = lane.say("1")
    assert listed == _list_reply(paths)
    assert resumed == f"{MODEL_TEXT}\n{_notice(paths[0])}"
    assert probe.prompts[-1] == "查告警"
    assert _user_lines(scene.channel) == ["查告警"]
    assert probe.identity["team_id"] == ordered[0][1]
    assert probe.identity["include_children"] is False


def test_feishu_long_connection_does_not_store_cancel_or_switch():
    suffix = uuid.uuid4().hex[:6]
    first_leaf, first_path = _leaf(suffix, "分部", "二线")
    second_leaf, second_path = _leaf(suffix, "总部", "一线")
    paths = [path for path, _team_id in _ordered([(first_path, first_leaf.id), (second_path, second_leaf.id)])]
    scene = _scene(SkillChannelChoices.FEISHU, [first_leaf, second_leaf])
    probe = Probe()
    lane = FeishuLane(scene)
    with executing(probe):
        listed = lane.say("查告警")
        entered = probe.model
        resent = lane.say("/切换组织")
        cancelled = lane.say("/取消")
    assert listed == _list_reply(paths)
    assert resent == listed
    assert cancelled == "已取消"
    assert probe.model == entered
    assert _user_lines(scene.channel) == ["查告警"]


def test_feishu_matches_switch_and_cancel_with_a_space_after_the_slash():
    suffix = uuid.uuid4().hex[:6]
    only, only_path = _leaf(suffix, "总部", "一线")
    single = _scene(SkillChannelChoices.FEISHU, [only])
    probe = Probe()
    probe.probe = False
    assert _ask(single, "/ 切换组织", probe) == f"当前组织是 {only_path}，没有其他可选组织。"
    assert probe.model == 0
    assert _user_lines(single.channel) == []

    many_suffix = uuid.uuid4().hex[:6]
    first_leaf, first_path = _leaf(many_suffix, "分部", "二线")
    second_leaf, second_path = _leaf(many_suffix, "总部", "一线")
    many = _scene(SkillChannelChoices.FEISHU, [first_leaf, second_leaf])
    waiting = Probe()
    _ask(many, "查告警", waiting, session_id="desk-many")
    assert _ask(many, "/\u3000取消", waiting, session_id="desk-many") == "已取消"
    assert _user_lines(many.channel) == ["查告警"]

    lane_scene = _scene(SkillChannelChoices.FEISHU, [only])
    lane_probe = Probe()
    lane_probe.probe = False
    lane = FeishuLane(lane_scene)
    with executing(lane_probe):
        switched = lane.say("/ 切换组织")
    assert switched == f"当前组织是 {only_path}，没有其他可选组织。"
    assert lane_probe.model == 0
    assert _user_lines(lane_scene.channel) == []


def test_wecom_and_dingtalk_pass_numeric_card_choice():
    """企微和钉钉的纯文本回复要能按序号选卡片。公众号不走这套选择。"""
    cases = (
        (SkillChannelChoices.ENTERPRISE_WECHAT, WECOM_USER, "wecom", True),
        (SkillChannelChoices.ENTERPRISE_WECHAT_AIBOT, WECOM_USER, "wecom", True),
        (SkillChannelChoices.DINGTALK, WECOM_USER, "dingtalk", True),
        (SkillChannelChoices.WECHAT_OFFICIAL, SENDER, "wechat", False),
    )
    for channel_type, sender, provider, enabled in cases:
        suffix = uuid.uuid4().hex[:6]
        leaf, _path = _leaf(suffix, "总部", "一线")
        scene = _scene(
            channel_type,
            [leaf],
            sender=sender,
            provider=provider,
            linked=channel_type != SkillChannelChoices.WECHAT_OFFICIAL,
        )
        probe = Probe()
        _ask(scene, "跑一下脚本", probe, session_id=f"desk-{channel_type}-{suffix}")
        assert probe.model == 1
        assert probe.text_choice is enabled

    suffix = uuid.uuid4().hex[:6]
    leaf, _path = _leaf(suffix, "总部", "一线")
    long_scene = _scene(SkillChannelChoices.ENTERPRISE_WECHAT_AIBOT, [leaf], sender=WECOM_USER, provider="wecom")
    long_probe = Probe()
    with executing(long_probe):
        assert Lane(long_scene, long_probe).say("跑一下脚本")
    assert long_probe.model == 1
    assert long_probe.text_choice is True


def test_other_channels_do_not_treat_a_spaced_slash_as_switch():
    suffix = uuid.uuid4().hex[:6]
    only, only_path = _leaf(suffix, "总部", "一线")
    scene = _scene(SkillChannelChoices.ENTERPRISE_WECHAT_AIBOT, [only], sender=WECOM_USER, provider="wecom")
    probe = Probe()
    probe.probe = False
    reply = _ask(scene, "/ 切换组织", probe)
    assert probe.prompts[-1] == "/ 切换组织"
    assert probe.model == 1
    assert "没有其他可选组织" not in reply
    assert only_path not in reply


def test_resume_ignores_another_sender_and_another_channel():
    suffix = uuid.uuid4().hex[:6]
    first_leaf, first_path = _leaf(suffix, "分部", "二线")
    second_leaf, second_path = _leaf(suffix, "总部", "一线")
    ordered = _ordered([(first_path, first_leaf.id), (second_path, second_leaf.id)])
    paths = [path for path, _team_id in ordered]
    scene = _scene(SkillChannelChoices.FEISHU, [first_leaf, second_leaf])
    probe = Probe()
    _ask(scene, "查告警", probe)
    foreign = _other_conversation(scene.channel, "other-sender", "别人的告警")
    _forge_resume(scene, foreign.id)
    resumed = _ask(scene, "1", probe)
    assert probe.prompts[-1] == "查告警"
    assert "别人的告警" not in probe.prompts
    assert resumed == f"{MODEL_TEXT}\n{_notice(paths[0])}"
    assert _user_lines(scene.channel, scene.sender) == ["查告警"]
    assert _user_lines(scene.channel, "other-sender") == ["别人的告警"]
    assert _binding(scene.channel, scene.user).team_id == ordered[0][1]

    long_scene = _scene(SkillChannelChoices.ENTERPRISE_WECHAT_AIBOT, [first_leaf, second_leaf], sender=WECOM_USER, provider="wecom")
    other = _scene(SkillChannelChoices.FEISHU, [first_leaf])
    long_probe = Probe()
    lane = Lane(long_scene, long_probe)
    with executing(long_probe):
        assert lane.say("查告警") == _list_reply(paths)
        leaked = _other_conversation(other.channel, long_scene.sender, "另一渠道的问题")
        _forge_resume(long_scene, leaked.id)
        resumed = lane.say("1")
    assert long_probe.prompts[-1] == "查告警"
    assert "另一渠道的问题" not in long_probe.prompts
    assert resumed == f"{MODEL_TEXT}\n{_notice(paths[0])}"
    assert _user_lines(long_scene.channel) == ["查告警"]
