"""系统 Token 双租户：通知渠道目录与投递 OpenAPI 契约。"""

import json
import uuid
from types import SimpleNamespace

import pytest
from jsonschema import Draft7Validator
from rest_framework.test import APIClient

from apps.core.openapi.testing import acting_headers, create_system_tenant
from apps.system_mgmt.models import Group, Menu, Role
from apps.system_mgmt.models import User as SystemUser
from apps.system_mgmt.models.channel import Channel, ChannelChoices

pytestmark = [pytest.mark.integration, pytest.mark.django_db]

LIST_URL = "/openapi/v1/system-mgmt/notification-channels"
SEND_URL = "/openapi/v1/system-mgmt/notification-channels/send"
DOCS_URL = "/openapi/v1/_docs"
SCOPE = {"mode": "all"}
_SECRET = "secret-smtp-value"
_WEBHOOK = "https://hooks.example.com/secret-token"
_ITEM_FIELDS = {
    "id",
    "name",
    "channel_type",
    "description",
    "delivery_mode",
    "recipient_mode",
    "availability",
    "send_parameters",
    "tag",
}


def _tenant(user, team, token):
    return SimpleNamespace(
        user=user,
        team=team,
        token=token,
        system_user=SystemUser.objects.get(username=user.username, domain=user.domain),
    )


def _acting(tenant):
    return acting_headers(tenant.token, tenant.user, tenant.team.id)


def _grant(system_user, names):
    menu_ids = []
    for name in names:
        menu, _ = Menu.objects.get_or_create(
            name=name,
            app="system-manager",
            defaults={"display_name": name, "url": "", "menu_type": "button"},
        )
        menu_ids.append(menu.id)
    role, _ = Role.objects.update_or_create(
        name=f"openapi-channel-{system_user.username}",
        app="system-manager",
        defaults={"menu_list": menu_ids},
    )
    system_user.role_list = [role.id]
    system_user.save(update_fields=["role_list"])


def _channel(*, name, channel_type, team_id, config=None):
    return Channel.objects.create(
        name=name,
        channel_type=channel_type,
        config=config or {},
        description=f"{name} 说明",
        team=[team_id],
    )


@pytest.fixture
def tenants():
    team_a = Group.objects.create(name=f"ch-a-{uuid.uuid4().hex[:8]}")
    team_b = Group.objects.create(name=f"ch-b-{uuid.uuid4().hex[:8]}")
    user_a, token = create_system_tenant(
        team_a.id,
        username=f"ch-a-{uuid.uuid4().hex[:8]}",
        system_id="itsm",
        scope=SCOPE,
    )
    user_b, reused = create_system_tenant(
        team_b.id,
        username=f"ch-b-{uuid.uuid4().hex[:8]}",
        system_id="itsm",
        scope=SCOPE,
        plaintext_token=token,
    )
    assert reused == token
    a = _tenant(user_a, team_a, token)
    b = _tenant(user_b, team_b, token)
    _grant(a.system_user, ["channel_list-View", "channel_list-Edit"])
    _grant(b.system_user, ["channel_list-View", "channel_list-Edit"])
    a.email = _channel(
        name="邮箱A",
        channel_type=ChannelChoices.EMAIL,
        team_id=team_a.id,
        config={"smtp_pwd": _SECRET},
    )
    a.webhook = _channel(
        name="钩子A",
        channel_type=ChannelChoices.CUSTOM_WEBHOOK,
        team_id=team_a.id,
        config={"webhook_url": _WEBHOOK},
    )
    a.nats = _channel(name="内部A", channel_type=ChannelChoices.NATS, team_id=team_a.id, config={"method_name": "receive_alert_events"})
    b.email = _channel(name="邮箱B", channel_type=ChannelChoices.EMAIL, team_id=team_b.id, config={"smtp_pwd": _SECRET})
    return SimpleNamespace(a=a, b=b, token=token)


@pytest.fixture
def local_docs_catalog(monkeypatch):
    monkeypatch.setattr("apps.core.openapi.renderer.get_external_catalog", lambda: [])


def _service_endpoints(auth):
    response = APIClient().get(DOCS_URL, **auth)
    assert response.status_code == 200, response.json()
    service = next(item for item in response.json()["data"]["services"] if item["name"] == "system-mgmt")
    return service["endpoints"]


def _endpoint(auth, method):
    path = "system-mgmt/notification-channels" if method == "GET" else "system-mgmt/notification-channels/send"
    return next(item for item in _service_endpoints(auth) if item["path"] == path and item["method"] == method)


def _capture_send(monkeypatch):
    calls = []

    def fake_send(*args, **kwargs):
        calls.append((args, kwargs))
        return {"result": True}

    monkeypatch.setattr("apps.system_mgmt.nats.channels.send_msg_with_channel", fake_send)
    return calls


def test_system_tenant_lists_own_external_channels_only(tenants, local_docs_catalog):
    response = APIClient().get(LIST_URL, **_acting(tenants.a))

    assert response.status_code == 200, response.json()
    body = response.json()
    Draft7Validator(_endpoint(_acting(tenants.a), "GET")["response_schema"]).validate(body)
    items = body["data"]["results"]
    assert [item["id"] for item in items] == [tenants.a.email.id, tenants.a.webhook.id]
    assert items[0]["channel_type"] == "email"
    assert items[0]["recipient_mode"] == "system_user"
    assert items[1]["channel_type"] == "custom_webhook"
    assert items[1]["recipient_mode"] == "free_text"
    email_parameters = {item["name"]: item for item in items[0]["send_parameters"]}
    webhook_parameters = {item["name"]: item for item in items[1]["send_parameters"]}
    assert list(email_parameters) == ["channel_id", "channel_type", "title", "content", "receivers", "attachments"]
    assert email_parameters["attachments"]["required"] is False
    assert email_parameters["attachments"]["description"] == ("仅邮件渠道使用。最多 1 个对象的数组，每项只有 filename 和 content。content 为标准 base64，不超过 2.5 MiB。")
    assert "attachments" not in webhook_parameters
    assert email_parameters["channel_type"]["required"] is True
    assert email_parameters["channel_type"]["description"] == "固定填写 email。"
    assert email_parameters["channel_id"]["description"].startswith(f"固定填写 {tenants.a.email.id}")
    assert "用户 ID" in email_parameters["receivers"]["description"]
    assert "邮件主题" in email_parameters["title"]["description"]
    assert email_parameters["content"]["description"] == "邮件正文。按 HTML 发送，不会转义标签，换行也不会改成换行标签。"
    assert "渠道侧接收人名" in webhook_parameters["receivers"]["description"]
    assert "不使用标题" in webhook_parameters["title"]["description"]
    assert webhook_parameters["content"]["description"] == "通知正文，会替换该渠道模板中的 {{content}}。接收人名会追加在正文后面。"
    assert all(set(item) == _ITEM_FIELDS for item in items)
    assert items[0]["tag"] == []
    assert items[1]["tag"] == []
    rendered = json.dumps(body, ensure_ascii=False)
    assert _SECRET not in rendered
    assert _WEBHOOK not in rendered
    assert "config" not in rendered

    endpoints = _service_endpoints(_acting(tenants.a))
    notification_paths = sorted(item["path"] for item in endpoints if "notification" in item["path"])
    assert notification_paths == [
        "system-mgmt/notification-channels",
        "system-mgmt/notification-channels/send",
    ]
    catalog = _endpoint(_acting(tenants.a), "GET")
    item_properties = catalog["response_schema"]["properties"]["data"]["properties"]["results"]["items"]["properties"]
    channel_type = item_properties["channel_type"]
    assert channel_type["type"] == "string"
    assert "enum" not in channel_type
    assert item_properties["tag"]["type"] == "array"
    tag_query = catalog["request_schema"]["properties"]["tag"]
    assert tag_query["default"] == ""
    assert "examples" not in tag_query
    assert "实时返回" in catalog["summary"]


def test_send_parameter_descriptions_follow_acting_user_locale(tenants):
    from apps.system_mgmt.models import IMNotificationChannel

    actor = tenants.a.system_user
    actor.locale = "en"
    actor.save(update_fields=["locale"])
    im = IMNotificationChannel.objects.create(
        name="飞书EN",
        integration_instance=_im_instance("feishu-en"),
        enabled=True,
        description="飞书EN 说明",
        team=[tenants.a.team.id],
    )

    response = APIClient().get(LIST_URL, **_acting(tenants.a))

    assert response.status_code == 200, response.json()
    items = response.json()["data"]["results"]
    email = next(item for item in items if item["channel_type"] == "email" and item["id"] == tenants.a.email.id)
    webhook = next(item for item in items if item["id"] == tenants.a.webhook.id)
    im_item = next(item for item in items if item["channel_type"] == "im_notification" and item["id"] == im.id)
    email_parameters = {item["name"]: item["description"] for item in email["send_parameters"]}
    webhook_parameters = {item["name"]: item["description"] for item in webhook["send_parameters"]}
    im_parameters = {item["name"]: item["description"] for item in im_item["send_parameters"]}

    assert email_parameters["channel_id"] == f'Always set this to {tenants.a.email.id}, for the "{tenants.a.email.name}" channel.'
    assert email_parameters["channel_type"] == "Always set this to email."
    assert email_parameters["title"] == "Email subject. Can be left empty."
    assert email_parameters["content"] == ("Email body, sent as HTML. Tags are not escaped, and line breaks are not converted to line-break tags.")
    assert email_parameters["receivers"].startswith("Platform user ID strings")
    assert email_parameters["attachments"] == (
        "Email channels only. An array of at most one object with filename and content. " "content is standard base64 and must not exceed 2.5 MiB."
    )
    assert "attachments" not in webhook_parameters
    assert "attachments" not in im_parameters
    assert webhook_parameters["channel_id"] == f'Always set this to {tenants.a.webhook.id}, for the "{tenants.a.webhook.name}" channel.'
    assert webhook_parameters["channel_type"] == "Always set this to custom_webhook."
    assert webhook_parameters["title"] == "Custom webhooks do not use a title; pass an empty string."
    assert webhook_parameters["content"] == (
        "Notification body; it replaces {{content}} in the channel template. Recipient names are appended to the body."
    )
    assert "{{content}}" in webhook_parameters["content"]
    assert webhook_parameters["receivers"].startswith("Channel-side recipient names")
    assert im_parameters["channel_id"] == f'Always set this to {im.id}, for the "{im.name}" channel.'
    assert im_parameters["channel_type"] == "Always set this to im_notification, to distinguish it from a regular channel with the same ID."
    assert im_parameters["title"] == "IM app notification title. Can be left empty. Maximum 512 characters."
    assert im_parameters["content"] == "IM app notification body. Required. Maximum 20,000 characters."
    assert im_parameters["receivers"].startswith("Platform user ID strings")


def test_list_page_is_limited_in_the_database(tenants):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as captured:
        listed = APIClient().get(LIST_URL, {"page": 1, "page_size": 1}, **_acting(tenants.a))
    assert listed.status_code == 200, listed.json()
    body = listed.json()["data"]
    assert body["count"] >= 2
    assert body["page_size"] == 1
    assert len(body["results"]) == 1
    assert any("LIMIT" in query["sql"].upper() for query in captured.captured_queries)

    second = APIClient().get(LIST_URL, {"page": 2, "page_size": 1}, **_acting(tenants.a))
    assert second.status_code == 200
    assert second.json()["data"]["results"][0]["id"] != body["results"][0]["id"] or (
        second.json()["data"]["results"][0]["channel_type"] != body["results"][0]["channel_type"]
    )


def test_list_returns_selected_tags_and_filters_by_any_match(tenants):
    from apps.system_mgmt.models import NotificationTag

    itsm, _ = NotificationTag.objects.get_or_create(key="用途", value="ITSM")
    staging = NotificationTag.objects.create(key="用途", value="测试环境")
    tenants.a.email.tags.add(itsm)
    tenants.a.webhook.tags.add(staging)
    tenants.b.email.tags.add(itsm)
    untagged = _channel(name="无标签A", channel_type=ChannelChoices.EMAIL, team_id=tenants.a.team.id)

    listed = APIClient().get(LIST_URL, **_acting(tenants.a))
    assert listed.status_code == 200, listed.json()
    by_id = {item["id"]: item for item in listed.json()["data"]["results"]}
    assert by_id[tenants.a.email.id]["tag"] == ["用途:ITSM"]
    assert by_id[tenants.a.webhook.id]["tag"] == ["用途:测试环境"]
    assert by_id[untagged.id]["tag"] == []
    assert tenants.b.email.id not in by_id

    matched = APIClient().get(LIST_URL, {"tag": "用途:ITSM,用途:不存在"}, **_acting(tenants.a))
    assert matched.status_code == 200, matched.json()
    assert [item["id"] for item in matched.json()["data"]["results"]] == [tenants.a.email.id]

    either = APIClient().get(LIST_URL, {"tag": "用途:ITSM,用途:测试环境"}, **_acting(tenants.a))
    assert [item["id"] for item in either.json()["data"]["results"]] == [tenants.a.email.id, tenants.a.webhook.id]

    rejected = APIClient().get(LIST_URL, {"tag": "用途,测试"}, **_acting(tenants.a))
    assert rejected.status_code == 400
    assert rejected.json()["code"] == "SCHEMA_INVALID"

    send = APIClient().post(
        SEND_URL,
        {
            "channel_id": tenants.a.email.id,
            "channel_type": "email",
            "content": "仍按渠道",
            "receivers": [str(tenants.a.system_user.id)],
            "tag": ["用途:ITSM"],
        },
        format="json",
        **_acting(tenants.a),
    )
    assert send.status_code == 400
    assert send.json()["code"] == "SCHEMA_INVALID"


def _im_channel(*, name, team_id, instance, status="ready", enabled=True, channel_id=None):
    from apps.system_mgmt.models import IMAccountAssociation, IMNotificationChannel

    association = IMAccountAssociation.objects.create(
        name=name,
        integration_instance=instance,
        platform_match_field="email",
        external_match_field="email",
        external_receive_field="user_id",
        status=status,
    )
    return IMNotificationChannel.objects.create(
        id=channel_id,
        name=name,
        integration_instance=instance,
        account_association=association,
        enabled=enabled,
        status=status,
        description=f"{name} 说明",
        team=[team_id],
    )


def _im_instance(name):
    from apps.system_mgmt.models import IntegrationInstance

    return IntegrationInstance.objects.create(
        name=name,
        provider_key="feishu",
        enabled=True,
        status="ready",
        capability_status={"im_notification": "ready"},
        config={"app_id": "cli_xxx", "app_secret": "plain-im-secret"},
    )


def test_list_returns_im_channels_by_default_and_send_uses_channel_type(tenants, monkeypatch):
    from apps.system_mgmt.models import NotificationTag

    instance = _im_instance("feishu-a")
    ready = _im_channel(name="飞书A", team_id=tenants.a.team.id, instance=instance, channel_id=tenants.a.email.id)
    pending = _im_channel(
        name="飞书未同步",
        team_id=tenants.a.team.id,
        instance=instance,
        status="pending_sync",
    )
    other = _im_channel(name="飞书B", team_id=tenants.b.team.id, instance=_im_instance("feishu-b"))
    itsm, _ = NotificationTag.objects.get_or_create(key="用途", value="ITSM")
    ready.tags.add(itsm)

    listed = APIClient().get(LIST_URL, **_acting(tenants.a))
    assert listed.status_code == 200, listed.json()
    rendered = json.dumps(listed.json(), ensure_ascii=False)
    assert "plain-im-secret" not in rendered
    rows = [(item["id"], item["channel_type"], item["availability"]) for item in listed.json()["data"]["results"]]
    assert rows == sorted(rows, key=lambda row: (row[0], row[1]))
    assert set(rows) == {
        (tenants.a.email.id, "email", "available"),
        (ready.id, "im_notification", "available"),
        (tenants.a.webhook.id, "custom_webhook", "available"),
        (pending.id, "im_notification", "unavailable"),
    }
    im_item = next(item for item in listed.json()["data"]["results"] if item["id"] == ready.id and item["channel_type"] == "im_notification")
    assert im_item["recipient_mode"] == "system_user"
    assert im_item["tag"] == ["用途:ITSM"]
    assert [parameter["name"] for parameter in im_item["send_parameters"]] == [
        "channel_id",
        "channel_type",
        "title",
        "content",
        "receivers",
    ]
    assert other.id not in {item["id"] for item in listed.json()["data"]["results"] if item["channel_type"] == "im_notification"}

    filtered = APIClient().get(LIST_URL, {"tag": "用途:ITSM"}, **_acting(tenants.a))
    assert [(item["id"], item["channel_type"]) for item in filtered.json()["data"]["results"]] == [
        (ready.id, "im_notification"),
    ]

    im_calls = []

    def fake_im(channel_id, title, content, receivers):
        im_calls.append((channel_id, title, content, receivers))
        return {"result": True, "message": "sent"}

    monkeypatch.setattr("apps.system_mgmt.openapi_api.send_im_notification", fake_im)
    channel_calls = _capture_send(monkeypatch)
    sent = APIClient().post(
        SEND_URL,
        {
            "channel_id": ready.id,
            "channel_type": "im_notification",
            "title": "工单",
            "content": "请处理",
            "receivers": [str(tenants.a.system_user.id)],
        },
        format="json",
        **_acting(tenants.a),
    )
    assert sent.status_code == 200, sent.json()
    assert sent.json()["data"] == {
        "channel_id": ready.id,
        "channel_type": "im_notification",
        "delivery_code": "delivered",
    }
    assert im_calls == [(ready.id, "工单", "请处理", [str(tenants.a.system_user.id)])]
    assert channel_calls == []

    omitted = APIClient().post(
        SEND_URL,
        {
            "channel_id": tenants.a.email.id,
            "content": "漏了类型",
            "receivers": [str(tenants.a.system_user.id)],
        },
        format="json",
        **_acting(tenants.a),
    )
    assert omitted.status_code == 400
    assert omitted.json()["code"] == "SCHEMA_INVALID"
    assert im_calls == [(ready.id, "工单", "请处理", [str(tenants.a.system_user.id)])]
    assert channel_calls == []

    plain = APIClient().post(
        SEND_URL,
        {
            "channel_id": tenants.a.email.id,
            "channel_type": "email",
            "content": "仍走原渠道",
            "receivers": [str(tenants.a.system_user.id)],
        },
        format="json",
        **_acting(tenants.a),
    )
    assert plain.status_code == 200, plain.json()
    assert plain.json()["data"]["channel_type"] == "email"
    assert im_calls == [(ready.id, "工单", "请处理", [str(tenants.a.system_user.id)])]
    assert channel_calls[0][0][0] == tenants.a.email.id

    foreign = APIClient().post(
        SEND_URL,
        {
            "channel_id": other.id,
            "channel_type": "im_notification",
            "content": "越权",
            "receivers": [str(tenants.a.system_user.id)],
        },
        format="json",
        **_acting(tenants.a),
    )
    assert foreign.status_code == 403
    assert foreign.json()["code"] == "TEAM_OUT_OF_SCOPE"


def test_other_org_channels_are_not_listed(tenants):
    response = APIClient().get(LIST_URL, **_acting(tenants.b))

    assert response.status_code == 200, response.json()
    assert [item["id"] for item in response.json()["data"]["results"]] == [tenants.b.email.id]


def test_forged_acting_team_is_rejected(tenants):
    response = APIClient().get(LIST_URL, **acting_headers(tenants.token, tenants.a.user, tenants.b.team.id))

    assert response.status_code == 403
    assert response.json()["code"] == "TEAM_OUT_OF_SCOPE"


def test_list_without_channel_permission_is_denied(tenants):
    team = Group.objects.create(name=f"ch-none-{uuid.uuid4().hex[:8]}")
    user, _ = create_system_tenant(
        team.id,
        username=f"ch-none-{uuid.uuid4().hex[:8]}",
        system_id="itsm",
        scope=SCOPE,
        plaintext_token=tenants.token,
    )
    response = APIClient().get(LIST_URL, **acting_headers(tenants.token, user, team.id))

    assert response.status_code == 403
    assert response.json()["code"] == "PERM_MISSING"


def test_system_tenant_sends_through_own_channel(tenants, monkeypatch, local_docs_catalog):
    calls = _capture_send(monkeypatch)
    payload = {
        "channel_id": tenants.a.email.id,
        "channel_type": "email",
        "title": "工单提醒",
        "content": "请处理",
        "receivers": [str(tenants.a.system_user.id)],
    }

    response = APIClient().post(SEND_URL, payload, format="json", **_acting(tenants.a))

    assert response.status_code == 200, response.json()
    body = response.json()
    Draft7Validator(_endpoint(_acting(tenants.a), "POST")["response_schema"]).validate(body)
    assert body["data"] == {
        "channel_id": tenants.a.email.id,
        "channel_type": "email",
        "delivery_code": "delivered",
    }
    assert len(calls) == 1
    assert calls[0][0][0] == tenants.a.email.id
    assert calls[0][0][2] == "请处理"
    assert calls[0][1]["channel_type"] == "email"
    request_schema = _endpoint(_acting(tenants.a), "POST")["request_schema"]
    assert set(request_schema["properties"]) == {
        "channel_id",
        "channel_type",
        "title",
        "content",
        "receivers",
        "attachments",
        "template_params",
        "group_id",
        "include_children",
    }
    assert "channel_type" in request_schema["required"]
    assert "template_params" not in request_schema["required"]
    params = Draft7Validator(request_schema["properties"]["template_params"])
    for value in (None, {}, [], {"ticket": "SN001"}, ["SN001", "待办"]):
        params.validate(value)
    for value in ("SN001", 0, {"ticket": 1}, [1], {"ticket": ""}, ["  "]):
        assert not params.is_valid(value)
    attachments = request_schema["properties"]["attachments"]
    assert attachments["type"] == ["array", "null"]
    assert attachments["maxItems"] == 1
    assert attachments["items"]["required"] == ["filename", "content"]
    assert set(attachments["items"]["properties"]) == {"filename", "content"}


def test_email_html_is_forwarded_without_escaping(tenants, monkeypatch):
    calls = _capture_send(monkeypatch)
    html = "<p>工单</p>\n<table><tr><td>标题</td></tr></table>"
    response = APIClient().post(
        SEND_URL,
        {
            "channel_id": tenants.a.email.id,
            "channel_type": "email",
            "title": "工单创建成功",
            "content": html,
            "receivers": [str(tenants.a.system_user.id)],
        },
        format="json",
        **_acting(tenants.a),
    )

    assert response.status_code == 200, response.json()
    assert response.json()["data"]["delivery_code"] == "delivered"
    assert calls[0][0][1] == "工单创建成功"
    assert calls[0][0][2] == html


def test_padded_user_id_reaches_the_channel_as_a_plain_id(tenants, monkeypatch):
    calls = _capture_send(monkeypatch)
    user_id = str(tenants.a.system_user.id)
    response = APIClient().post(
        SEND_URL,
        {
            "channel_id": tenants.a.email.id,
            "channel_type": "email",
            "title": "工单提醒",
            "content": "请处理",
            "receivers": [f" {user_id} "],
        },
        format="json",
        **_acting(tenants.a),
    )

    assert response.status_code == 200, response.json()
    assert response.json()["data"]["delivery_code"] == "delivered"
    assert calls[0][0][3] == [user_id]


def test_provider_results_map_to_delivery_outcome(tenants, monkeypatch):
    outcomes = []

    def fake_send(*args, **kwargs):
        return outcomes.pop(0)

    monkeypatch.setattr("apps.system_mgmt.nats.channels.send_msg_with_channel", fake_send)
    payload = {
        "channel_id": tenants.a.email.id,
        "channel_type": "email",
        "title": "工单提醒",
        "content": "请处理",
        "receivers": [str(tenants.a.system_user.id)],
    }
    cases = [
        ({"result": True}, 200, None),
        ({"errcode": 0, "errmsg": "ok"}, 200, None),
        ({"code": 0, "msg": "success"}, 200, None),
        ({"accepted": True}, 200, None),
        ({"errcode": 1, "errmsg": "boom"}, 200, None),
        ({"code": "accepted", "msg": "sign error"}, 200, None),
        ({"result": False, "message": "No valid recipients found"}, 400, "No valid recipients found"),
        ("ok", 400, "通知渠道投递失败。"),
    ]

    for provider_result, status, message in cases:
        outcomes.append(provider_result)
        response = APIClient().post(SEND_URL, payload, format="json", **_acting(tenants.a))
        assert response.status_code == status, response.json()
        body = response.json()
        if status == 200:
            assert body["data"]["delivery_code"] == "delivered"
        else:
            assert body["message"] == message


def test_send_other_org_channel_is_forbidden(tenants, monkeypatch):
    calls = _capture_send(monkeypatch)
    response = APIClient().post(
        SEND_URL,
        {"channel_id": tenants.b.email.id, "channel_type": "email", "content": "越权", "receivers": [str(tenants.a.system_user.id)]},
        format="json",
        **_acting(tenants.a),
    )

    assert response.status_code == 403
    assert response.json()["code"] == "TEAM_OUT_OF_SCOPE"
    assert calls == []


def test_send_internal_nats_channel_is_rejected(tenants, monkeypatch):
    calls = _capture_send(monkeypatch)
    response = APIClient().post(
        SEND_URL,
        {"channel_id": tenants.a.nats.id, "channel_type": "nats", "content": "内部", "receivers": ["ops"]},
        format="json",
        **_acting(tenants.a),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "BUSINESS_REJECTED"
    assert response.json()["message"] == "该通知渠道不支持外部投递。"
    assert calls == []


def test_send_recipient_outside_org_is_rejected(tenants, monkeypatch):
    calls = _capture_send(monkeypatch)
    response = APIClient().post(
        SEND_URL,
        {
            "channel_id": tenants.a.email.id,
            "channel_type": "email",
            "content": "越权接收人",
            "receivers": [str(tenants.b.system_user.id)],
        },
        format="json",
        **_acting(tenants.a),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "通知接收人不在授权组织内。"
    assert calls == []


def test_send_without_edit_permission_is_denied(tenants):
    _grant(tenants.a.system_user, ["channel_list-View"])
    response = APIClient().post(
        SEND_URL,
        {"channel_id": tenants.a.email.id, "channel_type": "email", "content": "只读", "receivers": [str(tenants.a.system_user.id)]},
        format="json",
        **_acting(tenants.a),
    )

    assert response.status_code == 403
    assert response.json()["code"] == "PERM_MISSING"


def test_send_outside_token_scope_is_denied(tenants):
    user, token = create_system_tenant(
        tenants.a.team.id,
        username=f"ch-scope-{uuid.uuid4().hex[:8]}",
        system_id="itsm-scope",
        scope={"mode": "allowlist", "endpoints": ["GET system-mgmt/notification-channels"]},
    )
    system_user = SystemUser.objects.get(username=user.username, domain=user.domain)
    _grant(system_user, ["channel_list-View", "channel_list-Edit"])
    auth = acting_headers(token, user, tenants.a.team.id)

    listed = APIClient().get(LIST_URL, **auth)
    denied = APIClient().post(
        SEND_URL,
        {"channel_id": tenants.a.email.id, "channel_type": "email", "content": "无 Scope", "receivers": [str(system_user.id)]},
        format="json",
        **auth,
    )

    assert listed.status_code == 200, listed.json()
    assert denied.status_code == 403
    assert denied.json()["code"] == "SCOPE_DENIED"


def test_unknown_send_field_is_rejected(tenants):
    response = APIClient().post(
        SEND_URL,
        {
            "channel_id": tenants.a.email.id,
            "channel_type": "email",
            "content": "字段",
            "receivers": [str(tenants.a.system_user.id)],
            "config": {"smtp_pwd": _SECRET},
        },
        format="json",
        **_acting(tenants.a),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_sms_channel_catalog_entry_uses_title_body_and_platform_user_ids():
    from apps.core.openapi.registry import default_registry
    from apps.system_mgmt.openapi_api import _EXTERNAL_NOTIFICATION_CHANNEL_TYPES, _openapi_notification_channel

    channel = Channel.objects.create(
        name="短信A",
        channel_type=ChannelChoices.SMS,
        description="告警短信",
        team=[1],
        config={"secret_key": "secret-sentinel", "provider": "tencent"},
    )

    assert ChannelChoices.SMS in _EXTERNAL_NOTIFICATION_CHANNEL_TYPES
    assert ChannelChoices.VOICE in _EXTERNAL_NOTIFICATION_CHANNEL_TYPES
    item = _openapi_notification_channel(channel, "zh-Hans")
    assert item["channel_type"] == "sms"
    assert item["recipient_mode"] == "system_user"
    parameters = {parameter["name"]: parameter for parameter in item["send_parameters"]}
    assert list(parameters) == ["channel_id", "channel_type", "title", "content", "receivers", "template_params"]
    assert parameters["template_params"]["required"] is False
    assert parameters["template_params"]["type"] == "array"
    assert "template_params" in parameters["title"]["description"]
    assert "template_params" in parameters["content"]["description"]
    assert "必须传字符串数组" in parameters["template_params"]["description"]
    assert "没有登记变量时省略或传空" in parameters["template_params"]["description"]
    assert "JSON 对象" not in parameters["template_params"]["description"]

    aliyun = Channel.objects.create(
        name="阿里云短信",
        channel_type=ChannelChoices.SMS,
        description="告警短信",
        team=[1],
        config={"provider": "aliyun", "access_key_secret": "secret-sentinel"},
    )
    aliyun_parameters = {parameter["name"]: parameter for parameter in _openapi_notification_channel(aliyun, "zh-Hans")["send_parameters"]}
    assert aliyun_parameters["template_params"]["type"] == "object"
    assert "必须传 JSON 对象" in aliyun_parameters["template_params"]["description"]
    assert "没有登记变量时省略或传空" in aliyun_parameters["template_params"]["description"]
    assert "字符串数组" not in aliyun_parameters["template_params"]["description"]
    assert "用户 ID" in parameters["receivers"]["description"]
    assert "secret-sentinel" not in json.dumps(item, ensure_ascii=False)
    send = next(
        endpoint
        for endpoint in default_registry.endpoints()
        if endpoint.path == "system-mgmt/notification-channels/send" and endpoint.method == "POST"
    )
    assert "阿里云传 JSON 对象" in send.summary
    assert "腾讯云传字符串数组" in send.summary
    assert "没有登记变量时省略或传空" in send.summary
    assert "邮件等其他渠道可以不传" in send.summary
    assert "最多 1 个对象的数组" in send.summary
    assert "filename" in send.summary
    assert "content" in send.summary


def test_email_catalog_lists_optional_attachment_limit():
    from apps.system_mgmt.openapi_api import _openapi_notification_channel

    email = Channel.objects.create(
        name="邮箱目录",
        channel_type=ChannelChoices.EMAIL,
        team=[1],
        config={"smtp_pwd": "secret-sentinel"},
    )
    webhook = Channel.objects.create(
        name="钩子目录",
        channel_type=ChannelChoices.CUSTOM_WEBHOOK,
        team=[1],
        config={"webhook_url": "https://hooks.example.test/notify"},
    )
    zh = {item["name"]: item for item in _openapi_notification_channel(email, "zh-Hans")["send_parameters"]}
    en = {item["name"]: item for item in _openapi_notification_channel(email, "en")["send_parameters"]}
    webhook_names = [item["name"] for item in _openapi_notification_channel(webhook, "zh-Hans")["send_parameters"]]

    assert list(zh) == ["channel_id", "channel_type", "title", "content", "receivers", "attachments"]
    assert zh["attachments"]["required"] is False
    assert zh["attachments"]["description"] == ("仅邮件渠道使用。最多 1 个对象的数组，每项只有 filename 和 content。content 为标准 base64，不超过 2.5 MiB。")
    assert en["attachments"]["description"] == (
        "Email channels only. An array of at most one object with filename and content. " "content is standard base64 and must not exceed 2.5 MiB."
    )
    assert "attachments" not in webhook_names
    assert "secret-sentinel" not in json.dumps(zh, ensure_ascii=False)


def _email_payload(tenants, **extra):
    payload = {
        "channel_id": tenants.a.email.id,
        "channel_type": "email",
        "title": "报告",
        "content": "请查收",
        "receivers": [str(tenants.a.system_user.id)],
    }
    payload.update(extra)
    return payload


def test_email_send_forwards_one_base64_attachment(tenants, monkeypatch):
    calls = _capture_send(monkeypatch)
    content = "aGVsbG8="
    response = APIClient().post(
        SEND_URL,
        _email_payload(tenants, attachments=[{"filename": " report.PDF ", "content": content}]),
        format="json",
        **_acting(tenants.a),
    )

    assert response.status_code == 200, response.json()
    assert calls[0][1]["attachments"] == [{"filename": "report.PDF", "content": content}]


def test_email_send_without_attachments_does_not_forward_any(tenants, monkeypatch):
    calls = _capture_send(monkeypatch)
    omitted = APIClient().post(SEND_URL, _email_payload(tenants), format="json", **_acting(tenants.a))
    empty = APIClient().post(SEND_URL, _email_payload(tenants, attachments=[]), format="json", **_acting(tenants.a))

    assert omitted.status_code == 200, omitted.json()
    assert empty.status_code == 200, empty.json()
    assert "attachments" not in calls[0][1]
    assert "attachments" not in calls[1][1]


def test_email_send_accepts_empty_base64_attachment(tenants, monkeypatch):
    calls = _capture_send(monkeypatch)
    response = APIClient().post(
        SEND_URL,
        _email_payload(tenants, attachments=[{"filename": "empty.txt", "content": ""}]),
        format="json",
        **_acting(tenants.a),
    )

    assert response.status_code == 200, response.json()
    assert calls[0][1]["attachments"] == [{"filename": "empty.txt", "content": ""}]


@pytest.mark.parametrize(
    "attachments",
    [
        [{"filename": "a.txt", "content": "YQ=="}, {"filename": "b.txt", "content": "Yg=="}],
        [{"filename": "big.txt", "content": "A" * 2_621_444}],
        [{"filename": "dir/report.pdf", "content": "YQ=="}],
        [{"filename": "report", "content": "YQ=="}],
        [{"filename": "report.exe", "content": "YQ=="}],
        [{"filename": "report.txt", "content": "not base64"}],
        [{"filename": "report.txt", "content": "data:text/plain;base64,YQ=="}],
    ],
)
def test_email_send_rejects_invalid_attachment(tenants, monkeypatch, attachments):
    calls = _capture_send(monkeypatch)
    response = APIClient().post(
        SEND_URL,
        _email_payload(tenants, attachments=attachments),
        format="json",
        **_acting(tenants.a),
    )

    assert response.status_code == 400, response.json()
    assert response.json()["code"] == "BUSINESS_REJECTED"
    assert calls == []


def test_non_email_send_ignores_malformed_attachments(tenants, monkeypatch):
    calls = _capture_send(monkeypatch)
    response = APIClient().post(
        SEND_URL,
        {
            "channel_id": tenants.a.webhook.id,
            "channel_type": "custom_webhook",
            "content": "忽略附件",
            "receivers": ["ops"],
            "attachments": "not-a-file",
        },
        format="json",
        **_acting(tenants.a),
    )

    assert response.status_code == 200, response.json()
    assert calls[0][1]["channel_type"] == "custom_webhook"
    assert "attachments" not in calls[0][1]


def test_other_org_email_channel_rejects_attachment_without_sending(tenants, monkeypatch):
    calls = _capture_send(monkeypatch)
    response = APIClient().post(
        SEND_URL,
        {
            "channel_id": tenants.b.email.id,
            "channel_type": "email",
            "content": "越权附件",
            "receivers": [str(tenants.a.system_user.id)],
            "attachments": [{"filename": "report.txt", "content": "YQ=="}],
        },
        format="json",
        **_acting(tenants.a),
    )

    assert response.status_code == 403
    assert response.json()["code"] == "TEAM_OUT_OF_SCOPE"
    assert calls == []
