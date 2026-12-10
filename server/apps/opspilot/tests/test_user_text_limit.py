"""用户原文超过 4000 个字符时，发送入口拒绝整条消息。"""

import asyncio
import uuid
from contextlib import ExitStack
from unittest.mock import patch

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.http import StreamingHttpResponse
from rest_framework.test import APIRequestFactory

from apps.base.models import User
from apps.opspilot.enum import SkillChannelChoices
from apps.opspilot.models import ChatAttachment, LLMSkill, SkillChannel, SkillChannelToolOrganization, SkillConversationMessage
from apps.opspilot.services.skill_channel_aibot_long_connection import WecomAibotConnection
from apps.opspilot.services.skill_channel_chat_service import SkillChannelChatError, execute_skill_channel_im_sync, stream_skill_channel_chat
from apps.opspilot.services.skill_channel_feishu_long_connection import FeishuConnection, FeishuInbound
from apps.opspilot.views.skill_channel import execute_published_web_skill_chat
from apps.system_mgmt.models import IMAccountAssociation, IMNotificationUserMapping, IntegrationInstance
from apps.system_mgmt.models import User as SystemUser

pytestmark = pytest.mark.django_db

REFUSAL = "文本超过 4000 个字符。请改为上传 txt，或通过日志中心查询后再聚类。"
EXACT = "测" * 4000
OVER = "测" * 4001


def _user(username="text-limit-user"):
    return User.objects.create_user(
        username=username,
        password="x",
        domain="domain.com",
        locale="zh-Hans",
        group_list=[{"id": 1, "name": "T1"}],
        roles=["admin"],
    )


def _skill():
    return LLMSkill.objects.create(name=f"limit-{uuid.uuid4().hex[:8]}", team=[1], usage_team=[1])


def _channel(skill, channel_type=SkillChannelChoices.WEB_CHAT, **extra):
    return SkillChannel.objects.create(
        skill=skill,
        channel_type=channel_type,
        enabled=True,
        usage_team=[1],
        **extra,
    )


def _request(user):
    request = APIRequestFactory().post("/chat")
    request.user = user
    request.COOKIES["current_team"] = "1"
    return request


def _capture_stream(monkeypatch):
    captured = []

    def fake_stream(params, *_args, **_kwargs):
        captured.append(params)
        return StreamingHttpResponse(iter([b"ok"]), content_type="text/event-stream")

    monkeypatch.setattr("apps.opspilot.services.skill_channel_chat_service.stream_agui_chat", fake_stream)
    monkeypatch.setattr(
        "apps.opspilot.services.skill_channel_chat_service.capture_caller_identity",
        lambda request, user: {"username": "text-limit-user", "domain": "domain.com", "team_id": "1"},
    )
    return captured


def test_stream_accepts_4000_characters_and_refuses_4001_without_persisting_or_calling_the_model(monkeypatch):
    skill = _skill()
    channel = _channel(skill)
    user = _user()
    request = _request(user)
    captured = _capture_stream(monkeypatch)

    with pytest.raises(SkillChannelChatError) as refused:
        stream_skill_channel_chat(
            channel=channel,
            user_message=OVER,
            request=request,
            external_user_id="text-limit-user@domain.com",
            session_id="over-stream",
        )

    assert refused.value.message == REFUSAL
    assert captured == []
    assert not SkillConversationMessage.objects.filter(content=OVER).exists()

    response = stream_skill_channel_chat(
        channel=channel,
        user_message=EXACT,
        request=request,
        external_user_id="text-limit-user@domain.com",
        session_id="exact-stream",
    )

    assert response.status_code == 200
    assert captured[0]["cluster_user_text"] == EXACT
    assert captured[0]["cluster_attachment_ids"] == []
    assert SkillConversationMessage.objects.filter(role="user", content=EXACT).exists()


@pytest.fixture
def local_storage(tmp_path, monkeypatch):
    storage = FileSystemStorage(location=tmp_path, base_url="/chat-attachments/")
    monkeypatch.setattr(ChatAttachment._meta.get_field("file"), "storage", storage)
    return storage


def _attachment(storage, *, name, data, parsed, owner):
    attachment = ChatAttachment(
        original_name=name,
        mime_type="text/plain",
        size=len(data),
        status=ChatAttachment.STATUS_READY,
        parsed_text=parsed,
        owner_key=owner,
        team_id="1",
    )
    attachment.file.save(name, ContentFile(data), save=False)
    attachment.save()
    return attachment


def test_stream_does_not_count_attachment_text_or_page_context(local_storage, monkeypatch):
    skill = _skill()
    channel = _channel(skill)
    user = _user("text-limit-context")
    request = _request(user)
    owner = "text-limit-context@domain.com"
    captured = _capture_stream(monkeypatch)
    parsed = "PARSED-NOT-COUNTED\n" + ("日" * 4500)
    attachment = _attachment(local_storage, name="logs.txt", data=b"logs", parsed=parsed, owner=owner)
    page_context = {"title": "日志页", "sections": [{"id": "body", "label": "正文", "content": "行" * 500, "priority": 1}]}

    response = stream_skill_channel_chat(
        channel=channel,
        user_message="看一下",
        request=request,
        external_user_id=owner,
        session_id="attachment-only-text",
        attachment_ids=[attachment.id],
    )
    assert response.status_code == 200
    sent = captured[-1]
    assert sent["cluster_user_text"] == "看一下"
    assert sent["cluster_attachment_ids"] == [attachment.id]
    assert "PARSED-NOT-COUNTED" in str(sent["user_message"])
    assert len(str(sent["user_message"])) > 4000
    stored = SkillConversationMessage.objects.get(role="user", conversation__session_id="attachment-only-text")
    assert stored.content == "看一下"

    empty = stream_skill_channel_chat(
        channel=channel,
        user_message="",
        request=request,
        external_user_id=owner,
        session_id="attachment-empty",
        attachment_ids=[attachment.id],
    )
    assert empty.status_code == 200
    assert captured[-1]["cluster_user_text"] == ""
    assert captured[-1]["cluster_attachment_ids"] == [attachment.id]

    pasted = "测" * 3900
    with_page = stream_skill_channel_chat(
        channel=channel,
        user_message=pasted,
        request=request,
        external_user_id=owner,
        session_id="page-context",
        page_context=page_context,
    )
    assert with_page.status_code == 200
    assert captured[-1]["cluster_user_text"] == pasted
    assert len(str(captured[-1]["user_message"])) > 4000
    assert "行" * 500 in str(captured[-1]["user_message"])
    page_row = SkillConversationMessage.objects.get(role="user", conversation__session_id="page-context")
    assert page_row.content == pasted

    image_url = "data:image/png;base64," + ("A" * 5000)
    multimodal = stream_skill_channel_chat(
        channel=channel,
        user_message=[{"type": "image_url", "image_url": image_url}, {"type": "message", "message": "看图"}],
        request=request,
        external_user_id=owner,
        session_id="multimodal",
    )
    assert multimodal.status_code == 200
    assert captured[-1]["cluster_user_text"] == "看图"
    picture_row = SkillConversationMessage.objects.get(role="user", conversation__session_id="multimodal")
    assert picture_row.content == "看图"

    with pytest.raises(SkillChannelChatError) as refused:
        stream_skill_channel_chat(
            channel=channel,
            user_message=[{"type": "message", "message": OVER}],
            request=request,
            external_user_id=owner,
            session_id="multimodal-over",
        )
    assert refused.value.message == REFUSAL
    assert not SkillConversationMessage.objects.filter(conversation__session_id="multimodal-over").exists()


def _published_request(user, body):
    request = APIRequestFactory().post("/skill_channel/skill/1/chat/", body, format="json")
    request.user = user
    request.COOKIES["current_team"] = "1"
    return request


def _read_stream_text(response):
    try:
        pieces = list(response.streaming_content)
    except TypeError:

        async def consume():
            return [frame async for frame in response.streaming_content]

        pieces = asyncio.run(consume())
    chunks = []
    for piece in pieces:
        chunks.append(piece if isinstance(piece, (bytes, bytearray)) else str(piece).encode())
    return b"".join(chunks).decode()


def test_published_web_chat_accepts_4000_characters_and_refuses_4001_without_calling_the_model():
    skill = _skill()
    _channel(skill)
    user = _user("published-limit")
    caller = {"username": user.username, "domain": user.domain, "team_id": "1"}

    with (
        patch("apps.opspilot.views.skill_channel.stream_agui_chat") as mock_stream,
        patch("apps.opspilot.views.skill_channel.capture_caller_identity", return_value=caller),
    ):
        mock_stream.return_value = StreamingHttpResponse(iter([b"ok"]), content_type="text/event-stream")
        refused = execute_published_web_skill_chat(_published_request(user, {"user_message": OVER, "chat_history": []}), skill.id)
        assert REFUSAL in _read_stream_text(refused)
        mock_stream.assert_not_called()
        assert not SkillConversationMessage.objects.filter(content=OVER).exists()

        from_history = execute_published_web_skill_chat(
            _published_request(user, {"chat_history": [{"event": "user", "message": OVER}]}),
            skill.id,
        )
        assert REFUSAL in _read_stream_text(from_history)
        mock_stream.assert_not_called()

        accepted = execute_published_web_skill_chat(
            _published_request(user, {"user_message": EXACT, "chat_history": []}),
            skill.id,
        )
        assert accepted.status_code == 200
        mock_stream.assert_called_once()
        assert mock_stream.call_args.args[0]["user_message"] == EXACT


def _during_im(chat):
    stack = ExitStack()
    stack.enter_context(patch("apps.opspilot.services.skill_channel_chat_service.inject_skill_memory_prompt"))
    stack.enter_context(patch("apps.opspilot.services.skill_channel_chat_service.maybe_schedule_skill_memory_write"))
    stack.enter_context(patch("apps.opspilot.services.python_sandbox.attachments.issue_attachment_grant", return_value="grant"))
    stack.enter_context(patch("apps.opspilot.services.chat_service.chat_service.chat", side_effect=chat))
    return stack


def test_im_sync_refuses_4001_before_persist_and_model_but_keeps_an_org_control_reply():
    channel = _channel(_skill(), SkillChannelChoices.DINGTALK)
    calls = []

    def chat(params):
        calls.append(params)
        return {"content": "模型回答"}

    with _during_im(chat):
        refused = execute_skill_channel_im_sync(channel=channel, user_message=OVER, external_user_id="ding-user")
    assert refused == REFUSAL
    assert calls == []
    assert not SkillConversationMessage.objects.filter(conversation__channel=channel).exists()

    with _during_im(chat):
        accepted = execute_skill_channel_im_sync(channel=channel, user_message=EXACT, external_user_id="ding-user")
    assert accepted == "模型回答"
    assert calls[0]["user_message"] == EXACT
    assert SkillConversationMessage.objects.filter(conversation__channel=channel, role="user", content=EXACT).exists()

    instance = IntegrationInstance.objects.create(
        name=f"feishu-{uuid.uuid4().hex[:8]}",
        provider_key="feishu",
        enabled=True,
        status="ready",
        capability_status={"im_notification": "ready"},
        config={"app_id": "cli_limit"},
    )
    association = IMAccountAssociation.objects.create(
        name=f"assoc-{uuid.uuid4().hex[:8]}",
        integration_instance=instance,
        platform_match_field="email",
        external_match_field="email",
        external_receive_field="user_id",
        status="ready",
    )
    person = SystemUser.objects.create(
        user_id=str(uuid.uuid4()),
        username=f"user-{uuid.uuid4().hex[:8]}",
        display_name="蓝羽",
        email=f"{uuid.uuid4().hex[:8]}@example.com",
        password="",
        domain="domain.com",
        disabled=False,
        group_list=[{"id": 1, "name": "org"}],
    )
    IMNotificationUserMapping.objects.create(
        account_association=association,
        user=person,
        external_identity_key="email",
        external_identity_value=person.email,
        external_receive_key="user_id",
        external_snapshot={"email": person.email, "open_id": "ou_limit"},
    )
    waiting = _channel(
        _skill(),
        SkillChannelChoices.FEISHU,
        account_association=association,
        channel_config={"app_id": "cli_limit"},
    )
    SkillChannelToolOrganization.objects.create(
        channel=waiting,
        user=person,
        team_id=None,
        waiting={"choices": [{"team_id": 1, "path": "总部 / 运维"}], "resume_conversation_id": None},
    )
    before = len(calls)
    with _during_im(chat):
        reply = execute_skill_channel_im_sync(channel=waiting, user_message=OVER, external_user_id="ou_limit")
    assert "总部 / 运维" in reply
    assert REFUSAL not in reply
    assert len(calls) == before
    assert not SkillConversationMessage.objects.filter(conversation__channel=waiting, role="user").exists()


class _FeishuGateway:
    def __init__(self):
        self.replies = []

    def bot_open_id(self):
        return "ou_bot"

    def reply_markdown(self, message_id, text):
        self.replies.append((message_id, text))
        return "om_reply"


class _RecordingAgent:
    def __init__(self):
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)


def _feishu_text(text, message_id, sender="ou_user"):
    return FeishuInbound(
        message_id=message_id,
        chat_id="oc_chat",
        chat_type="p2p",
        message_type="text",
        text=text,
        mentions=[],
        sender_open_id=sender,
        sender_type="user",
    )


def test_feishu_long_connection_replies_with_the_refusal_and_does_not_persist_or_start_the_agent():
    channel = _channel(_skill(), SkillChannelChoices.FEISHU, channel_config={"connectionMode": "websocket", "app_id": "cli_a"})
    gateway = _FeishuGateway()
    agent = _RecordingAgent()
    session = FeishuConnection(channel, gateway, agent, sync_agents=True)

    session.handle(_feishu_text(OVER, "om_over"))
    assert agent.requests == []
    assert gateway.replies == [("om_over", REFUSAL)]
    assert not SkillConversationMessage.objects.filter(conversation__channel=channel).exists()

    session.handle(_feishu_text(EXACT, "om_exact"))
    assert len(agent.requests) == 1
    assert agent.requests[0].user_message == EXACT
    stored = SkillConversationMessage.objects.get(conversation__channel=channel, role="user")
    assert stored.content == EXACT


def _waiting_feishu_channel():
    instance = IntegrationInstance.objects.create(
        name=f"feishu-{uuid.uuid4().hex[:8]}",
        provider_key="feishu",
        enabled=True,
        status="ready",
        capability_status={"im_notification": "ready"},
        config={"app_id": "cli_wait"},
    )
    association = IMAccountAssociation.objects.create(
        name=f"assoc-{uuid.uuid4().hex[:8]}",
        integration_instance=instance,
        platform_match_field="email",
        external_match_field="email",
        external_receive_field="user_id",
        status="ready",
    )
    person = SystemUser.objects.create(
        user_id=str(uuid.uuid4()),
        username=f"user-{uuid.uuid4().hex[:8]}",
        display_name="蓝羽",
        email=f"{uuid.uuid4().hex[:8]}@example.com",
        password="",
        domain="domain.com",
        disabled=False,
        group_list=[{"id": 1, "name": "org"}],
    )
    IMNotificationUserMapping.objects.create(
        account_association=association,
        user=person,
        external_identity_key="email",
        external_identity_value=person.email,
        external_receive_key="user_id",
        external_snapshot={"email": person.email, "open_id": "ou_wait"},
    )
    channel = _channel(
        _skill(),
        SkillChannelChoices.FEISHU,
        account_association=association,
        channel_config={"connectionMode": "websocket", "app_id": "cli_wait"},
    )
    SkillChannelToolOrganization.objects.create(
        channel=channel,
        user=person,
        team_id=None,
        waiting={"choices": [{"team_id": 1, "path": "总部 / 运维"}], "resume_conversation_id": None},
    )
    return channel


def test_feishu_long_connection_lets_an_org_control_message_reach_the_agent():
    channel = _waiting_feishu_channel()
    gateway = _FeishuGateway()
    agent = _RecordingAgent()
    session = FeishuConnection(channel, gateway, agent, sync_agents=True)
    session.handle(_feishu_text(OVER, "om_org", sender="ou_wait"))
    assert len(agent.requests) == 1
    assert all(text != REFUSAL for _message_id, text in gateway.replies)
    assert not SkillConversationMessage.objects.filter(conversation__channel=channel, role="user").exists()


def test_wecom_aibot_long_connection_replies_with_the_refusal_and_does_not_persist_or_start_the_agent():
    channel = _channel(_skill(), SkillChannelChoices.ENTERPRISE_WECHAT_AIBOT)
    sent = []

    class Transport:
        def send_json(self, payload):
            sent.append(payload)

    agent = _RecordingAgent()
    session = WecomAibotConnection(channel, Transport(), agent)
    over_frame = {
        "cmd": "aibot_msg_callback",
        "headers": {"req_id": "req-over"},
        "body": {"msgid": "msg-over", "chattype": "single", "from": {"userid": "user-1"}, "msgtype": "text", "text": {"content": OVER}},
    }
    session.handle_frame(over_frame)
    assert agent.requests == []
    replies = [item for item in sent if item.get("cmd") == "aibot_respond_msg"]
    assert replies[-1]["body"]["stream"]["content"] == REFUSAL
    assert not SkillConversationMessage.objects.filter(conversation__channel=channel).exists()

    exact_frame = {
        "cmd": "aibot_msg_callback",
        "headers": {"req_id": "req-exact"},
        "body": {"msgid": "msg-exact", "chattype": "single", "from": {"userid": "user-1"}, "msgtype": "text", "text": {"content": EXACT}},
    }
    session.handle_frame(exact_frame)
    assert len(agent.requests) == 1
    assert agent.requests[0].user_message == EXACT
    stored = SkillConversationMessage.objects.get(conversation__channel=channel, role="user")
    assert stored.content == EXACT
