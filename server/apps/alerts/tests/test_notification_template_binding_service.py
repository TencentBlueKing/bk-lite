from types import SimpleNamespace

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate


def _template(channel_type="email", team=None):
    from apps.alerts.models.notification_template import NotificationTemplate, NotificationTemplateContent

    template = NotificationTemplate.objects.create(name=f"tpl-{channel_type}", team=team or [1])
    NotificationTemplateContent.objects.create(
        template=template,
        channel_type=channel_type,
        subject_template="{{ alert.title }}" if channel_type == "email" else "",
        body_template="<b>{{ alert.content }}</b>" if channel_type == "email" else "## {{ alert.title }}",
    )
    return template


def _assignment_payload(template_id, channel_type="email"):
    return {
        "name": "数据库告警分派",
        "match_type": "all",
        "match_rules": [],
        "personnel": ["testuser"],
        "notify_channels": [
            {
                "id": 5,
                "name": "邮件",
                "channel_type": channel_type,
                "notification_templates": {"default": template_id, "reminder": None},
            }
        ],
        "notification_scenario": ["alert"],
        "config": {},
        "notification_frequency": {},
        "is_active": True,
    }


def _channel(channel_type="email", team=None):
    from apps.system_mgmt.models.channel import Channel

    return Channel.objects.create(
        id=5,
        name="通知渠道",
        channel_type=channel_type,
        config={},
        description="test",
        team=team or [1],
    )


@pytest.mark.django_db
def test_assignment_rejects_template_without_matching_channel(authenticated_user):
    from apps.alerts.serializers.assignment_shield import AlertAssignmentModelSerializer
    from apps.system_mgmt.models import User

    authenticated_user.is_superuser = True
    User.objects.create(username="testuser", display_name="Test", email="test@example.com", password="x", group_list=[1])
    template = _template("email")
    _channel("email")
    request = APIRequestFactory().post("/")
    force_authenticate(request, authenticated_user)
    request.user = authenticated_user
    request.COOKIES["current_team"] = "1"

    serializer = AlertAssignmentModelSerializer(data=_assignment_payload(template.id, "enterprise_wechat_bot"), context={"request": request})

    assert not serializer.is_valid()
    assert "notify_channels" in serializer.errors


@pytest.mark.django_db
def test_assignment_save_builds_reference_index(authenticated_user):
    from apps.alerts.models.notification_template import NotificationTemplateReference
    from apps.alerts.serializers.assignment_shield import AlertAssignmentModelSerializer
    from apps.system_mgmt.models import User

    authenticated_user.is_superuser = True
    User.objects.create(username="testuser", display_name="Test", email="test@example.com", password="x", group_list=[1])
    template = _template("email")
    _channel("email")
    request = APIRequestFactory().post("/")
    force_authenticate(request, authenticated_user)
    request.user = authenticated_user
    request.COOKIES["current_team"] = "1"
    serializer = AlertAssignmentModelSerializer(data=_assignment_payload(template.id), context={"request": request})

    assert serializer.is_valid(), serializer.errors
    assignment = serializer.save()
    reference = NotificationTemplateReference.objects.get(source_type="assignment", source_id=str(assignment.id))
    assert reference.template_id == template.id
    assert reference.scene == "default"
    assert reference.channel_id == 5


@pytest.mark.django_db
def test_assignment_rejects_forged_channel_type(authenticated_user):
    from apps.alerts.serializers.assignment_shield import AlertAssignmentModelSerializer
    from apps.system_mgmt.models import User

    authenticated_user.is_superuser = True
    User.objects.create(username="testuser", display_name="Test", email="test@example.com", password="x", group_list=[1])
    template = _template("enterprise_wechat_bot")
    _channel("email")
    request = APIRequestFactory().post("/")
    force_authenticate(request, authenticated_user)
    request.user = authenticated_user
    request.COOKIES["current_team"] = "1"

    serializer = AlertAssignmentModelSerializer(data=_assignment_payload(template.id, "enterprise_wechat_bot"), context={"request": request})

    assert not serializer.is_valid()
    assert "类型与系统配置不一致" in str(serializer.errors["notify_channels"])


@pytest.mark.django_db
def test_assignment_accepts_im_notification_when_channel_id_collides(authenticated_user):
    from apps.alerts.serializers.assignment_shield import AlertAssignmentModelSerializer
    from apps.system_mgmt.models import User
    from apps.system_mgmt.models.im_notification_channel import IMNotificationChannel
    from apps.system_mgmt.models.integration_instance import IntegrationInstance

    authenticated_user.is_superuser = True
    User.objects.create(username="testuser", display_name="Test", email="test@example.com", password="x", group_list=[1])
    template = _template("im_notification")
    _channel("email")
    instance = IntegrationInstance.objects.create(
        name="feishu-im",
        provider_key="feishu",
        enabled=True,
        status="ready",
        capability_status={"im_notification": "ready"},
        config={},
    )
    IMNotificationChannel.objects.create(
        id=5,
        name="值班飞书",
        integration_instance=instance,
        enabled=True,
        team=[1],
    )
    request = APIRequestFactory().post("/")
    force_authenticate(request, authenticated_user)
    request.user = authenticated_user
    request.COOKIES["current_team"] = "1"

    serializer = AlertAssignmentModelSerializer(data=_assignment_payload(template.id, "im_notification"), context={"request": request})

    assert serializer.is_valid(), serializer.errors


@pytest.mark.django_db
def test_assignment_rejects_alert_operation_builtin_template(authenticated_user):
    from apps.alerts.models.notification_template import NotificationTemplate, NotificationTemplateContent
    from apps.alerts.serializers.assignment_shield import AlertAssignmentModelSerializer
    from apps.system_mgmt.models import User

    authenticated_user.is_superuser = True
    User.objects.create(username="testuser", display_name="Test", email="test@example.com", password="x", group_list=[1])
    channel = _channel("email")
    template = NotificationTemplate.objects.create(
        name="告警操作通知",
        team=[1],
        scope="alert_operation",
        builtin_key="alert_operation:1",
        channel_id=channel.id,
    )
    NotificationTemplateContent.objects.create(
        template=template,
        channel_type="email",
        subject_template="{{ alert.title }}",
        body_template="<p>{{ alert.content }}</p>",
    )
    request = APIRequestFactory().post("/")
    force_authenticate(request, authenticated_user)
    request.user = authenticated_user
    request.COOKIES["current_team"] = "1"

    serializer = AlertAssignmentModelSerializer(
        data=_assignment_payload(template.id),
        context={"request": request},
    )

    assert not serializer.is_valid()
    assert "告警操作内置模板不能绑定" in str(serializer.errors["notify_channels"])


@pytest.mark.django_db
def test_channel_scene_binding_prefers_scene_then_default():
    from apps.alerts.notification_templates.binding import select_template_id

    channel = {"notification_templates": {"default": 10, "reminder": 11, "recovery": None}}

    assert select_template_id(channel, "reminder") == 11
    assert select_template_id(channel, "escalation") == 10
    assert select_template_id(channel, "recovery") is None


@pytest.mark.django_db
def test_runtime_rejects_template_from_other_alert_team():
    from apps.alerts.notification_templates.binding import TemplateBindingError, render_bound_template

    template = _template("email", team=[2])
    alert = SimpleNamespace(
        alert_id="ALERT-1",
        title="CPU 高",
        content="95%",
        level="2",
        status="unassigned",
        source_name="Prometheus",
        resource_id="host-1",
        resource_name="host-1",
        resource_type="host",
        item="cpu",
        labels={},
        dimensions={},
        enrichment={},
        operator=[],
        team=[1],
        created_at=None,
        first_event_time=None,
        last_event_time=None,
    )

    with pytest.raises(TemplateBindingError):
        render_bound_template(template.id, "email", alert, ["admin"], "assignment")


def _alert(team=None):
    return SimpleNamespace(
        alert_id="ALERT-1",
        title="CPU 高",
        content="95%",
        level="2",
        status="unassigned",
        source_name="Prometheus",
        resource_id="host-1",
        resource_name="host-1",
        resource_type="host",
        item="cpu",
        labels={},
        dimensions={},
        enrichment={},
        operator=[],
        team=team or [1],
        created_at=None,
        first_event_time=None,
        last_event_time=None,
    )


@pytest.mark.django_db
def test_generic_body_uses_generic_text_and_email_does_not(monkeypatch):
    from apps.alerts.models.notification_template import NotificationTemplate, NotificationTemplateContent
    from apps.alerts.notification_templates.binding import TemplateBindingError, render_bound_template

    capability = SimpleNamespace(delivery="body", parameter_mode=None)

    class Manifest:
        def get_capability(self, key):
            return capability if key == "notification_channel" else None

    monkeypatch.setattr(
        "apps.alerts.notification_templates.channel_format.notification_manifest",
        lambda channel_type: Manifest() if channel_type == "acme_hook" else None,
    )
    template = NotificationTemplate.objects.create(name="通用", team=[1])
    NotificationTemplateContent.objects.create(
        template=template,
        channel_type="acme_hook",
        channel_id=11,
        subject_template="",
        body_template="正文甲 {{ alert.title }}",
    )
    NotificationTemplateContent.objects.create(
        template=template,
        channel_type="acme_hook",
        channel_id=12,
        subject_template="",
        body_template="正文乙 {{ alert.title }}",
    )
    hook = SimpleNamespace(pk=11, id=11, channel_type="acme_hook", config={})
    rendered = render_bound_template(template.id, "acme_hook", _alert(), ["admin"], "assignment", channel=hook)
    assert rendered.content == "正文甲 CPU 高"
    assert rendered.template_params is None

    other = SimpleNamespace(pk=12, id=12, channel_type="acme_hook", config={})
    assert render_bound_template(template.id, "acme_hook", _alert(), ["admin"], "assignment", channel=other).content == "正文乙 CPU 高"

    with pytest.raises(TemplateBindingError):
        render_bound_template(template.id, "email", _alert(), ["admin"], "assignment")


@pytest.mark.django_db
def test_sms_parameter_table_renders_and_rejects_mismatch():
    from apps.alerts.models.notification_template import NotificationTemplate, NotificationTemplateContent
    from apps.alerts.notification_templates.binding import TemplateBindingError, render_bound_template

    template = NotificationTemplate.objects.create(name="短信", team=[1])
    NotificationTemplateContent.objects.create(
        template=template,
        channel_type="sms",
        channel_id=21,
        subject_template="",
        body_template="",
        parameter_templates={"mode": "named", "values": {"title": "{{ alert.title }}"}},
    )
    matched = SimpleNamespace(pk=21, id=21, channel_type="sms", config={"provider": "aliyun", "parameters": [{"name": "title"}]})
    rendered = render_bound_template(template.id, "sms", _alert(), ["admin"], "assignment", channel=matched)
    assert rendered.template_params == {"title": "CPU 高"}
    assert rendered.content == ""

    mismatched = SimpleNamespace(pk=21, id=21, channel_type="sms", config={"provider": "aliyun", "parameters": [{"name": "title"}, {"name": "level"}]})
    with pytest.raises(TemplateBindingError):
        render_bound_template(template.id, "sms", _alert(), ["admin"], "assignment", channel=mismatched)


@pytest.mark.django_db
def test_voice_parameter_table_renders_and_folds_newlines():
    from apps.alerts.models.notification_template import NotificationTemplate, NotificationTemplateContent
    from apps.alerts.notification_templates.binding import TemplateBindingError, render_bound_template

    template = NotificationTemplate.objects.create(name="语音", team=[1])
    NotificationTemplateContent.objects.create(
        template=template,
        channel_type="voice",
        channel_id=31,
        subject_template="",
        body_template="",
        parameter_templates={"mode": "named", "values": {"title": "{{ alert.title }}\n{{ alert.level }}"}},
    )
    voice = SimpleNamespace(pk=31, id=31, channel_type="voice", config={"provider": "aliyun", "parameters": [{"name": "title"}]})
    rendered = render_bound_template(template.id, "voice", _alert(), ["admin"], "assignment", channel=voice)
    assert rendered.template_params == {"title": "CPU 高 2"}
    assert rendered.content == ""

    empty = NotificationTemplate.objects.create(name="空语音", team=[1])
    NotificationTemplateContent.objects.create(
        template=empty,
        channel_type="voice",
        channel_id=31,
        subject_template="",
        body_template="",
        parameter_templates={"mode": "named", "values": {"title": "   "}},
    )
    with pytest.raises(TemplateBindingError, match="不能为空"):
        render_bound_template(empty.id, "voice", _alert(), ["admin"], "assignment", channel=voice)


@pytest.mark.django_db
def test_legacy_type_level_sms_and_generic_text_are_not_applied(monkeypatch):
    from apps.alerts.models.notification_template import NotificationTemplate, NotificationTemplateContent
    from apps.alerts.notification_templates.binding import TemplateBindingError, render_bound_template

    capability = SimpleNamespace(delivery="body", parameter_mode=None)

    class Manifest:
        def get_capability(self, key):
            return capability if key == "notification_channel" else None

    monkeypatch.setattr(
        "apps.alerts.notification_templates.channel_format.notification_manifest",
        lambda channel_type: Manifest() if channel_type == "acme_hook" else None,
    )
    template = NotificationTemplate.objects.create(name="旧模板", team=[1])
    NotificationTemplateContent.objects.create(
        template=template,
        channel_type="sms",
        subject_template="",
        body_template="",
        parameter_templates={"mode": "named", "values": {"title": "{{ alert.title }}"}},
    )
    NotificationTemplateContent.objects.create(
        template=template,
        channel_type="generic_text",
        subject_template="",
        body_template="{{ alert.title }}",
    )
    sms = SimpleNamespace(pk=21, id=21, channel_type="sms", config={"provider": "aliyun", "parameters": [{"name": "title"}]})
    hook = SimpleNamespace(pk=11, id=11, channel_type="acme_hook", config={})
    with pytest.raises(TemplateBindingError):
        render_bound_template(template.id, "sms", _alert(), ["admin"], "assignment", channel=sms)
    with pytest.raises(TemplateBindingError):
        render_bound_template(template.id, "acme_hook", _alert(), ["admin"], "assignment", channel=hook)


@pytest.mark.django_db
def test_assignment_requires_matching_sms_instance_rows(authenticated_user):
    from apps.alerts.models.notification_template import NotificationTemplate, NotificationTemplateContent
    from apps.alerts.serializers.assignment_shield import AlertAssignmentModelSerializer
    from apps.system_mgmt.models import User
    from apps.system_mgmt.models.channel import Channel

    authenticated_user.is_superuser = True
    User.objects.create(username="testuser", display_name="Test", email="test@example.com", password="x", group_list=[1])
    first = Channel.objects.create(
        name="短信甲",
        channel_type="sms",
        config={"provider": "aliyun", "parameters": [{"name": "title"}]},
        description="test",
        team=[1],
    )
    second = Channel.objects.create(
        name="短信乙",
        channel_type="sms",
        config={"provider": "tencent", "parameters": [{}, {}, {}]},
        description="test",
        team=[1],
    )
    template = NotificationTemplate.objects.create(name="仅甲", team=[1])
    NotificationTemplateContent.objects.create(
        template=template,
        channel_type="sms",
        channel_id=first.id,
        subject_template="",
        body_template="",
        parameter_templates={"mode": "named", "values": {"title": "{{ alert.title }}"}},
    )
    request = APIRequestFactory().post("/")
    force_authenticate(request, authenticated_user)
    request.user = authenticated_user
    request.COOKIES["current_team"] = "1"

    unbound = AlertAssignmentModelSerializer(
        data={
            **_assignment_payload(template.id, "sms"),
            "notify_channels": [{"id": first.id, "name": "短信甲", "channel_type": "sms"}],
        },
        context={"request": request},
    )
    mismatch = AlertAssignmentModelSerializer(
        data={
            **_assignment_payload(template.id, "sms"),
            "notify_channels": [
                {
                    "id": second.id,
                    "name": "短信乙",
                    "channel_type": "sms",
                    "notification_templates": {"default": template.id},
                }
            ],
        },
        context={"request": request},
    )
    matched = AlertAssignmentModelSerializer(
        data={
            **_assignment_payload(template.id, "sms"),
            "notify_channels": [
                {
                    "id": first.id,
                    "name": "短信甲",
                    "channel_type": "sms",
                    "notification_templates": {"default": template.id},
                }
            ],
        },
        context={"request": request},
    )

    assert not unbound.is_valid()
    assert not mismatch.is_valid()
    assert matched.is_valid(), matched.errors
