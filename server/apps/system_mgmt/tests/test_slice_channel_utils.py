import pydantic.root_model  # noqa
import pytest
import requests

from apps.system_mgmt.models import Channel
from apps.system_mgmt.models.channel import ChannelChoices
from apps.system_mgmt.utils import channel_utils

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _use_public_dns_for_webhook(mocker):
    """通道单测：公网 DNS + 空白名单，官方 IM 域名默认可通。"""
    from apps.core.utils.ssrf_validator import SSRFValidator

    mocker.patch(
        "socket.getaddrinfo",
        return_value=[(2, 1, 6, "", ("93.184.216.34", 443))],
    )
    mocker.patch.object(SSRFValidator, "_get_allowed_networks", return_value=[])
    mocker.patch.object(SSRFValidator, "_get_allowed_domains", return_value=set())


# ----------------------- is_valid_webhook_url (纯函数) -----------------------


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=abc", True),
        ("https://open.feishu.cn/open-apis/bot/v2/hook/xxx", True),
        ("http://oapi.dingtalk.com/robot/send?access_token=t", True),
        ("https://open.larksuite.com/hook", True),
        # 公网任意域名默认通
        ("https://evil.com/hook", True),
        # 协议非法
        ("ftp://qyapi.weixin.qq.com/x", False),
        ("file:///etc/passwd", False),
        # 空
        ("", False),
        (None, False),
        # 含反斜杠绕过
        ("https://qyapi.weixin.qq.com\\@evil.com/x", False),
        # 含 userinfo @
        ("https://user@evil.com/x", False),
    ],
)
def test_is_valid_webhook_url(url, expected):
    assert channel_utils.is_valid_webhook_url(url) is expected


# ----------------------- _replace_placeholder (纯函数) -----------------------


def test_replace_placeholder_嵌套结构():
    template = {"text": "{{content}}", "nested": {"a": ["{{content}}", "static"]}, "num": 5}
    out = channel_utils._replace_placeholder(template, "{{content}}", "你好")
    assert out["text"] == "你好"
    assert out["nested"]["a"] == ["你好", "static"]
    assert out["num"] == 5  # 非字符串原样返回


# ----------------------- send_by_wecom_bot -----------------------


def _make_channel(channel_type, config):
    obj = Channel(name="t", channel_type=channel_type, config=config, description="")
    return obj


def test_send_by_wecom_bot_合法url成功(mocker):
    ch = _make_channel(
        ChannelChoices.ENTERPRISE_WECHAT_BOT,
        {"webhook_url": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=k"},
    )
    fake_resp = mocker.Mock()
    fake_resp.json.return_value = {"errcode": 0, "errmsg": "ok"}
    post = mocker.patch("apps.system_mgmt.utils.channel_utils.requests.post", return_value=fake_resp)

    result = channel_utils.send_by_wecom_bot(ch, "正文", ["张三", "李四"])

    assert result == {"errcode": 0, "errmsg": "ok"}
    # 校验拼装的 payload: markdown 含 @张三 @李四
    _, kwargs = post.call_args
    assert kwargs["json"]["msgtype"] == "markdown"
    assert "@张三" in kwargs["json"]["markdown"]["content"]
    assert "正文" in kwargs["json"]["markdown"]["content"]
    assert post.call_args[0][0].startswith("https://qyapi.weixin.qq.com")


def test_send_by_wecom_bot_bot_key拼出url(mocker):
    ch = _make_channel(ChannelChoices.ENTERPRISE_WECHAT_BOT, {"bot_key": "thekey"})
    fake_resp = mocker.Mock()
    fake_resp.json.return_value = {"errcode": 0}
    post = mocker.patch("apps.system_mgmt.utils.channel_utils.requests.post", return_value=fake_resp)

    channel_utils.send_by_wecom_bot(ch, "hi", [])

    assert "key=thekey" in post.call_args[0][0]


def test_send_by_wecom_bot_内网纯ip被ssrf拦截(mocker):
    # 公网域名默认通；拦截场景改为未白名单的内网纯 IP（与飞书单测一致）
    ch = _make_channel(ChannelChoices.ENTERPRISE_WECHAT_BOT, {"webhook_url": "http://127.0.0.1/x"})
    post = mocker.patch("apps.system_mgmt.utils.channel_utils.requests.post")

    result = channel_utils.send_by_wecom_bot(ch, "hi", [])

    assert result["result"] is False
    assert "allowlist" in result["message"]
    post.assert_not_called()


def test_send_by_wecom_bot_请求异常(mocker):
    ch = _make_channel(ChannelChoices.ENTERPRISE_WECHAT_BOT, {"webhook_url": "https://qyapi.weixin.qq.com/x"})
    mocker.patch("apps.system_mgmt.utils.channel_utils.requests.post", side_effect=RuntimeError("boom"))

    result = channel_utils.send_by_wecom_bot(ch, "hi", [])

    assert result == {"result": False, "message": "failed to send bot message"}


# ----------------------- send_by_feishu_bot -----------------------


def test_send_by_feishu_bot_无url():
    ch = _make_channel(ChannelChoices.FEISHU_BOT, {})
    result = channel_utils.send_by_feishu_bot(ch, "标题", "正文", [])
    assert result["result"] is False
    assert "webhook_url" in result["message"]


def test_send_by_feishu_bot_带签名(mocker):
    ch = _make_channel(
        ChannelChoices.FEISHU_BOT,
        {"webhook_url": "https://open.feishu.cn/hook", "sign_secret": "s3cr3t"},
    )
    fake_resp = mocker.Mock()
    fake_resp.json.return_value = {"code": 0}
    post = mocker.patch("apps.system_mgmt.utils.channel_utils.requests.post", return_value=fake_resp)

    result = channel_utils.send_by_feishu_bot(ch, "标题", "正文", ["王五"])

    assert result == {"code": 0}
    payload = post.call_args[1]["json"]
    assert payload["msg_type"] == "interactive"
    assert payload["card"]["header"]["title"]["content"] == "标题"
    assert "sign" in payload and "timestamp" in payload
    assert "@王五" in payload["card"]["elements"][0]["content"]


def test_send_by_feishu_bot_非法域名(mocker):
    ch = _make_channel(ChannelChoices.FEISHU_BOT, {"webhook_url": "http://127.0.0.1/x"})
    post = mocker.patch("apps.system_mgmt.utils.channel_utils.requests.post")
    result = channel_utils.send_by_feishu_bot(ch, "t", "c", [])
    assert result["result"] is False
    post.assert_not_called()


# ----------------------- send_by_dingtalk_bot -----------------------


def test_send_by_dingtalk_bot_无url():
    ch = _make_channel(ChannelChoices.DINGTALK_BOT, {})
    result = channel_utils.send_by_dingtalk_bot(ch, "t", "c", [])
    assert result["result"] is False


def test_send_by_dingtalk_bot_带签名拼到url(mocker):
    ch = _make_channel(
        ChannelChoices.DINGTALK_BOT,
        {"webhook_url": "https://oapi.dingtalk.com/robot/send?access_token=t", "sign_secret": "ss"},
    )
    fake_resp = mocker.Mock()
    fake_resp.json.return_value = {"errcode": 0}
    post = mocker.patch("apps.system_mgmt.utils.channel_utils.requests.post", return_value=fake_resp)

    result = channel_utils.send_by_dingtalk_bot(ch, "标题", "正文", [])

    assert result == {"errcode": 0}
    called_url = post.call_args[0][0]
    assert "timestamp=" in called_url and "sign=" in called_url
    payload = post.call_args[1]["json"]
    assert payload["msgtype"] == "markdown"
    assert payload["markdown"]["title"] == "标题"


# ----------------------- send_by_teams_bot -----------------------


def test_send_by_teams_bot_无url():
    ch = _make_channel(ChannelChoices.TEAMS_BOT, {})
    result = channel_utils.send_by_teams_bot(ch, "t", "c")
    assert result["result"] is False
    assert "webhook_url" in result["message"]


def test_send_by_teams_bot_adaptive_card全宽且202空正文成功(mocker):
    ch = _make_channel(
        ChannelChoices.TEAMS_BOT,
        {"webhook_url": "https://prod-00.westus.logic.azure.com/workflows/abc/triggers/manual/paths/invoke"},
    )
    fake_resp = mocker.Mock()
    fake_resp.status_code = 202
    fake_resp.json.side_effect = requests.exceptions.JSONDecodeError("Expecting value", "", 0)
    post = mocker.patch("apps.system_mgmt.utils.channel_utils.requests.post", return_value=fake_resp)

    result = channel_utils.send_by_teams_bot(ch, "标题", "正文")

    assert result == {"result": True}
    assert post.call_args.kwargs["timeout"] == 10
    payload = post.call_args.kwargs["json"]
    attachment = payload["attachments"][0]
    card = attachment["content"]
    assert payload["type"] == "message"
    assert attachment["contentType"] == "application/vnd.microsoft.card.adaptive"
    assert card["msteams"] == {"width": "Full"}
    assert card["body"] == [
        {"type": "TextBlock", "text": "标题", "weight": "Bolder", "wrap": True},
        {"type": "TextBlock", "text": "正文", "wrap": True},
    ]


def test_send_by_teams_bot_空标题省略标题块(mocker):
    ch = _make_channel(ChannelChoices.TEAMS_BOT, {"webhook_url": "https://example.com/hook"})
    fake_resp = mocker.Mock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {"ok": True}
    post = mocker.patch("apps.system_mgmt.utils.channel_utils.requests.post", return_value=fake_resp)

    result = channel_utils.send_by_teams_bot(ch, "  ", "正文")

    assert result == {"ok": True}
    assert post.call_args.kwargs["json"]["attachments"][0]["content"]["body"] == [{"type": "TextBlock", "text": "正文", "wrap": True}]


def test_send_by_teams_bot_内网被ssrf拦截(mocker):
    ch = _make_channel(ChannelChoices.TEAMS_BOT, {"webhook_url": "http://127.0.0.1/x"})
    post = mocker.patch("apps.system_mgmt.utils.channel_utils.requests.post")
    result = channel_utils.send_by_teams_bot(ch, "t", "c")
    assert result["result"] is False
    post.assert_not_called()


def test_send_by_teams_bot_非2xx不回传响应密钥(mocker):
    ch = _make_channel(ChannelChoices.TEAMS_BOT, {"webhook_url": "https://example.com/hook"})
    fake_resp = mocker.Mock()
    fake_resp.status_code = 401
    fake_resp.json.return_value = {"error": {"message": "sig-secret"}}
    mocker.patch("apps.system_mgmt.utils.channel_utils.requests.post", return_value=fake_resp)

    result = channel_utils.send_by_teams_bot(ch, "t", "c")

    assert result == {"result": False, "message": "failed to send custom webhook message"}
    assert "sig-secret" not in str(result)


def test_send_by_teams_bot_mentions_merge_into_msteams(mocker):
    ch = _make_channel(ChannelChoices.TEAMS_BOT, {"webhook_url": "https://example.com/hook"})
    fake_resp = mocker.Mock()
    fake_resp.status_code = 202
    fake_resp.json.side_effect = requests.exceptions.JSONDecodeError("Expecting value", "", 0)
    post = mocker.patch("apps.system_mgmt.utils.channel_utils.requests.post", return_value=fake_resp)

    result = channel_utils.send_by_teams_bot(
        ch,
        "标题",
        "hello\n<at>Alice</at>",
        mention_targets=[{"id": "aad-object-id", "name": "Alice", "text": "<at>Alice</at>"}],
    )

    assert result == {"result": True}
    card = post.call_args.kwargs["json"]["attachments"][0]["content"]
    assert card["msteams"]["width"] == "Full"
    assert card["msteams"]["entities"] == [
        {
            "type": "mention",
            "text": "<at>Alice</at>",
            "mentioned": {"id": "aad-object-id", "name": "Alice"},
        }
    ]
    assert card["body"][-1]["text"] == "hello\n<at>Alice</at>"


# ----------------------- send_by_custom_webhook -----------------------


def test_send_by_custom_webhook_无url():
    ch = _make_channel(ChannelChoices.CUSTOM_WEBHOOK, {})
    result = channel_utils.send_by_custom_webhook(ch, "c", [])
    assert result["result"] is False


def test_send_by_custom_webhook_json模板替换(mocker):
    ch = _make_channel(
        ChannelChoices.CUSTOM_WEBHOOK,
        {
            "webhook_url": "https://oapi.dingtalk.com/x",
            "body_template": '{"msg": "{{content}}"}',
            "headers": '{"X-Token": "abc"}',
            "request_method": "post",
        },
    )
    fake_resp = mocker.Mock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {"ok": 1}
    req = mocker.patch("apps.system_mgmt.utils.channel_utils.requests.request", return_value=fake_resp)

    result = channel_utils.send_by_custom_webhook(ch, "告警内容", [])

    assert result == {"ok": 1}
    args, kwargs = req.call_args
    assert args[0] == "POST"  # 大写转换
    assert kwargs["json"] == {"msg": "告警内容"}
    assert kwargs["headers"]["X-Token"] == "abc"


def test_send_by_custom_webhook_非json模板走文本分支(mocker):
    ch = _make_channel(
        ChannelChoices.CUSTOM_WEBHOOK,
        {
            "webhook_url": "https://oapi.dingtalk.com/x",
            "body_template": "raw text {{content}}",
            "headers": "not-json",
        },
    )
    fake_resp = mocker.Mock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {"ok": 1}
    req = mocker.patch("apps.system_mgmt.utils.channel_utils.requests.request", return_value=fake_resp)

    result = channel_utils.send_by_custom_webhook(ch, "X", ["u1"])

    assert result == {"ok": 1}
    args, kwargs = req.call_args
    # body 非 json -> data 字节流, 默认 Content-Type text/plain
    assert "data" in kwargs
    assert kwargs["headers"]["Content-Type"] == "text/plain"
    assert b"raw text X" in kwargs["data"]


def test_send_by_custom_webhook_请求异常(mocker):
    ch = _make_channel(
        ChannelChoices.CUSTOM_WEBHOOK,
        {"webhook_url": "https://oapi.dingtalk.com/x", "body_template": '{"a":"{{content}}"}'},
    )
    mocker.patch("apps.system_mgmt.utils.channel_utils.requests.request", side_effect=RuntimeError("x"))
    result = channel_utils.send_by_custom_webhook(ch, "c", [])
    assert result == {"result": False, "message": "failed to send custom webhook message"}


def test_send_by_custom_webhook_2xx空正文视为成功(mocker):
    ch = _make_channel(
        ChannelChoices.CUSTOM_WEBHOOK,
        {"webhook_url": "https://oapi.dingtalk.com/x", "body_template": '{"text": "{{content}}"}'},
    )
    fake_resp = mocker.Mock()
    fake_resp.status_code = 202
    fake_resp.json.side_effect = requests.exceptions.JSONDecodeError("Expecting value", "", 0)
    log_exc = mocker.patch("apps.system_mgmt.utils.channel_utils.logger.exception")
    mocker.patch("apps.system_mgmt.utils.channel_utils.requests.request", return_value=fake_resp)

    result = channel_utils.send_by_custom_webhook(ch, "告警内容", [])

    assert result == {"result": True}
    log_exc.assert_not_called()


def test_send_by_custom_webhook_非2xx视为失败(mocker):
    ch = _make_channel(
        ChannelChoices.CUSTOM_WEBHOOK,
        {"webhook_url": "https://oapi.dingtalk.com/x", "body_template": '{"text": "{{content}}"}'},
    )
    fake_resp = mocker.Mock()
    fake_resp.status_code = 401
    fake_resp.json.return_value = {"error": {"code": "DirectApiAuthorizationRequired", "message": "sig-secret"}}
    mocker.patch("apps.system_mgmt.utils.channel_utils.requests.request", return_value=fake_resp)

    result = channel_utils.send_by_custom_webhook(ch, "告警内容", [])

    assert result == {"result": False, "message": "failed to send custom webhook message"}
    assert "sig-secret" not in str(result)


# ----------------------- send_email_to_user -----------------------


def test_send_email_to_user_成功(mocker):
    config = {
        "mail_sender": "from@x.com",
        "smtp_server": "smtp.x.com",
        "port": 25,
        "smtp_user": "u",
        "smtp_pwd": "p",
    }
    fake_server = mocker.Mock()
    smtp = mocker.patch("apps.system_mgmt.utils.channel_utils.smtplib.SMTP", return_value=fake_server)

    result = channel_utils.send_email_to_user(config, "<b>hi</b>", ["a@x.com", "b@x.com"], "主题")

    assert result == {"result": True, "message": "Successfully sent email"}
    smtp.assert_called_once_with("smtp.x.com", 25)
    fake_server.login.assert_called_once_with("u", "p")
    fake_server.send_message.assert_called_once()
    fake_server.quit.assert_called_once()


def test_send_email_to_user_关闭认证时跳过login(mocker):
    config = {
        "mail_sender": "from@x.com",
        "smtp_server": "smtp.x.com",
        "port": 25,
        "smtp_auth_enabled": False,
        "smtp_user": "",
        "smtp_pwd": "",
    }
    fake_server = mocker.Mock()
    mocker.patch("apps.system_mgmt.utils.channel_utils.smtplib.SMTP", return_value=fake_server)

    result = channel_utils.send_email_to_user(config, "<b>hi</b>", ["a@x.com"], "主题")

    assert result == {"result": True, "message": "Successfully sent email"}
    fake_server.login.assert_not_called()
    fake_server.send_message.assert_called_once()


def test_send_personalized_email_关闭认证时跳过login(mocker):
    ch = _make_channel(
        ChannelChoices.EMAIL,
        {
            "mail_sender": "from@x.com",
            "smtp_server": "smtp.x.com",
            "port": 25,
            "smtp_auth_enabled": False,
            "smtp_user": "",
            "smtp_pwd": "",
        },
    )
    fake_server = mocker.Mock()
    mocker.patch("apps.system_mgmt.utils.channel_utils.smtplib.SMTP", return_value=fake_server)

    results = channel_utils.send_personalized_email_messages(
        ch,
        [{"key": "u1", "receiver": "a@x.com", "title": "t", "content": "<b>x</b>"}],
    )

    assert results == {"u1": {"result": True}}
    fake_server.login.assert_not_called()
    fake_server.send_message.assert_called_once()


def test_is_smtp_auth_enabled_缺省为启用():
    assert channel_utils.is_smtp_auth_enabled({}) is True
    assert channel_utils.is_smtp_auth_enabled({"smtp_auth_enabled": True}) is True
    assert channel_utils.is_smtp_auth_enabled({"smtp_auth_enabled": False}) is False


def test_send_email_to_user_ssl与tls与附件(mocker):
    config = {
        "mail_sender": "from@x.com",
        "smtp_server": "smtp.x.com",
        "port": 465,
        "smtp_user": "u",
        "smtp_pwd": "p",
        "smtp_usessl": True,
        "smtp_usetls": True,
    }
    fake_server = mocker.Mock()
    ssl = mocker.patch("apps.system_mgmt.utils.channel_utils.smtplib.SMTP_SSL", return_value=fake_server)
    import base64

    attachments = [
        {"filename": "中文.txt", "content": base64.b64encode(b"hello").decode()},
        {"filename": "raw.bin", "data": b"\x00\x01"},
        {"filename": "skip"},  # 无 content/data -> continue
    ]

    result = channel_utils.send_email_to_user(config, "body", ["a@x.com"], "主题", attachments)

    assert result["result"] is True
    ssl.assert_called_once_with("smtp.x.com", 465)
    fake_server.starttls.assert_called_once()


def test_send_email_to_user_异常(mocker):
    config = {"mail_sender": "f", "smtp_server": "s", "port": 25, "smtp_user": "u", "smtp_pwd": "p"}
    mocker.patch("apps.system_mgmt.utils.channel_utils.smtplib.SMTP", side_effect=OSError("conn refused"))
    result = channel_utils.send_email_to_user(config, "b", ["a@x.com"], "t")
    assert result["result"] is False
    assert "conn refused" in result["message"]
    assert result["error_type"] == "OSError"


# ----------------------- send_nats_message -----------------------


def test_send_nats_message_缺配置():
    ch = _make_channel(ChannelChoices.NATS, {"namespace": "", "method_name": ""})
    result = channel_utils.send_nats_message(ch, {"x": 1})
    assert result["result"] is False
    assert "namespace" in result["message"]


def test_send_nats_message_trigger_workflow缺bot(mocker):
    ch = _make_channel(
        ChannelChoices.NATS,
        {"namespace": "ns", "method_name": "trigger_workflow_by_nats", "bot_id": None, "node_id": ""},
    )
    result = channel_utils.send_nats_message(ch, {"x": 1})
    assert result["result"] is False
    assert "bot_id" in result["message"]


def test_send_nats_message_成功透传payload(mocker):
    ch = _make_channel(
        ChannelChoices.NATS,
        {"namespace": "ns", "method_name": "trigger_workflow_by_nats", "bot_id": 7, "node_id": "n1", "timeout": 30},
    )
    req = mocker.patch(
        "apps.system_mgmt.utils.channel_utils.nats_client.request_sync",
        return_value={"result": True, "data": "ok"},
    )

    result = channel_utils.send_nats_message(ch, {"content": "x"})

    assert result == {"result": True, "data": "ok"}
    args, kwargs = req.call_args
    assert args == ("ns", "trigger_workflow_by_nats")
    assert kwargs["_timeout"] == 30
    assert "_raw" not in kwargs
    assert kwargs["bot_id"] == 7 and kwargs["node_id"] == "n1"
    assert kwargs["content"] == "x"


def test_send_nats_message_异常(mocker):
    ch = _make_channel(ChannelChoices.NATS, {"namespace": "ns", "method_name": "do"})
    mocker.patch(
        "apps.system_mgmt.utils.channel_utils.nats_client.request_sync",
        side_effect=RuntimeError("nats down"),
    )
    result = channel_utils.send_nats_message(ch, {})
    assert result["result"] is False
    assert "nats down" in result["message"]


def test_send_wechat_uses_username_as_userid(mocker):
    from apps.system_mgmt.models import User

    user = User.objects.create(username="wx-alice", display_name="Alice", email="a@example.com", password="x")
    ch = _make_channel(
        ChannelChoices.ENTERPRISE_WECHAT,
        {"corp_id": "wwid", "secret": "s", "agent_id": 100},
    )
    client = mocker.Mock()
    mocker.patch("apps.system_mgmt.utils.channel_utils.WeChatClient", return_value=client)

    result = channel_utils.send_wechat(ch, "hello", User.objects.filter(pk=user.pk))

    assert result == {"result": True, "message": "Successfully sent WeChat message"}
    client.message.send_text.assert_called_once_with(agent_id=100, user_ids=["wx-alice"], content="hello")


def test_send_wechat_rejects_empty_recipients():
    ch = _make_channel(ChannelChoices.ENTERPRISE_WECHAT, {"corp_id": "wwid", "secret": "s", "agent_id": 100})
    from apps.system_mgmt.models import User

    result = channel_utils.send_wechat(ch, "hello", User.objects.none())
    assert result == {"result": False, "message": "No valid recipients found"}
