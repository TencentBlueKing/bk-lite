import pytest


def _payload(name="生产故障通知", revision=None):
    payload = {
        "name": name,
        "description": "生产环境告警通知",
        "team": [1],
        "scope": "single_alert",
        "contents": [
            {
                "channel_type": "email",
                "subject_template": "【告警】{{ alert.title }}",
                "body_template": "<h2>{{ alert.title }}</h2><p>{{ alert.content }}</p>",
            },
            {
                "channel_type": "enterprise_wechat_bot",
                "subject_template": "",
                "body_template": "## {{ alert.title }}\n> {{ alert.content }}",
            },
        ],
    }
    if revision is not None:
        payload["revision"] = revision
    return payload


@pytest.fixture
def template_client(authenticated_user):
    from rest_framework.test import APIClient

    authenticated_user.is_superuser = True
    authenticated_user.save(update_fields=["is_superuser"])
    client = APIClient()
    client.force_authenticate(authenticated_user)
    client.cookies["current_team"] = "1"
    return client


@pytest.mark.django_db
def test_create_and_read_multichannel_template(template_client):
    response = template_client.post("/api/v1/alerts/api/notification_templates/", _payload(), format="json")

    assert response.status_code == 201, response.content
    assert response.data["revision"] == 1
    assert {item["channel_type"] for item in response.data["contents"]} == {"email", "enterprise_wechat_bot"}

    detail = template_client.get(f"/api/v1/alerts/api/notification_templates/{response.data['id']}/")
    assert detail.status_code == 200
    assert detail.data["contents"][0]["body_template"]


@pytest.mark.django_db
def test_team_scope_is_normalized_and_name_is_unique(template_client):
    payload = _payload()
    payload["team"] = [2, 1, 2]
    created = template_client.post("/api/v1/alerts/api/notification_templates/", payload, format="json")
    duplicate_payload = _payload()
    duplicate_payload["team"] = [1, 2]
    duplicate = template_client.post("/api/v1/alerts/api/notification_templates/", duplicate_payload, format="json")

    assert created.status_code == 201, created.content
    assert created.data["team"] == [1, 2]
    assert duplicate.status_code == 400
    assert "name" in duplicate.data


@pytest.mark.django_db
def test_update_requires_current_revision(template_client):
    created = template_client.post("/api/v1/alerts/api/notification_templates/", _payload(), format="json").data
    url = f"/api/v1/alerts/api/notification_templates/{created['id']}/"

    success = template_client.put(url, _payload(name="新名称", revision=1), format="json")
    conflict = template_client.put(url, _payload(name="过期覆盖", revision=1), format="json")

    assert success.status_code == 200
    assert success.data["revision"] == 2
    assert conflict.status_code == 409
    assert "revision" in conflict.data


@pytest.mark.django_db
def test_locked_queryset_keeps_distinct_out_of_select_for_update(template_client):
    from apps.alerts.models.notification_template import NotificationTemplate
    from apps.alerts.views.notification_template import NotificationTemplateViewSet

    template = NotificationTemplate.objects.create(name="待锁定模板", team=[1])
    view = NotificationTemplateViewSet()
    view.kwargs = {"pk": template.pk}
    view.get_queryset = lambda: NotificationTemplate.objects.filter(team=[1]).distinct()

    locked_queryset = view._locked_queryset()

    assert locked_queryset.query.select_for_update is True
    assert locked_queryset.query.distinct is False
    assert locked_queryset.get() == template


@pytest.mark.django_db
def test_partial_update_preserves_contents_and_checks_revision(template_client):
    created = template_client.post("/api/v1/alerts/api/notification_templates/", _payload(), format="json").data
    url = f"/api/v1/alerts/api/notification_templates/{created['id']}/"

    response = template_client.patch(url, {"description": "仅更新说明", "revision": 1}, format="json")

    assert response.status_code == 200, response.content
    assert response.data["description"] == "仅更新说明"
    assert len(response.data["contents"]) == 2
    assert response.data["revision"] == 2


@pytest.mark.django_db
@pytest.mark.parametrize("method", ["patch", "put", "delete"])
@pytest.mark.parametrize("target", ["deleted", "other_team"])
def test_write_unavailable_template_returns_not_found(api_client, authenticated_user, method, target):
    from apps.alerts.models.notification_template import NotificationTemplate

    authenticated_user.permission = {"alarm": {"notification_templates-Edit", "notification_templates-Delete"}}
    api_client.cookies["current_team"] = "1"
    template = NotificationTemplate.objects.create(name="不可访问模板", team=[2] if target == "other_team" else [1])
    url = f"/api/v1/alerts/api/notification_templates/{template.pk}/"
    if target == "deleted":
        template.delete()

    response = getattr(api_client, method)(url, {"revision": 1, "name": "不应修改"}, format="json")

    assert response.status_code == 404
    if target == "other_team":
        template.refresh_from_db()
        assert template.name == "不可访问模板"
        assert template.revision == 1


@pytest.mark.django_db
@pytest.mark.parametrize("body", ["<script>alert(1)</script>", "<a {{ alert.title }}>open</a>", '<img src="https://example.test/pixel">'])
def test_create_rejects_mismatched_channel_format(template_client, body):
    payload = _payload()
    payload["contents"][0]["body_template"] = body

    response = template_client.post("/api/v1/alerts/api/notification_templates/", payload, format="json")

    assert response.status_code == 400
    assert "contents" in response.data


@pytest.mark.django_db
def test_list_is_scoped_and_global_templates_are_visible(template_client):
    from apps.alerts.models.notification_template import NotificationTemplate

    NotificationTemplate.objects.create(name="team-1", team=[1])
    NotificationTemplate.objects.create(name="team-2", team=[2])
    NotificationTemplate.objects.create(name="global", team=[], is_global=True)

    response = template_client.get("/api/v1/alerts/api/notification_templates/")
    items = response.data.get("items", response.data) if isinstance(response.data, dict) else response.data

    assert response.status_code == 200
    assert {item["name"] for item in items} == {"team-1", "global", "告警操作通知"}


@pytest.mark.django_db
@pytest.mark.parametrize("existing", [False, True])
def test_unauthorized_team_list_does_not_create_or_upgrade_templates(api_client, authenticated_user, existing):
    from apps.alerts.models.notification_template import NotificationTemplate, NotificationTemplateContent
    from apps.alerts.notification_templates.operation import _legacy_default_content

    authenticated_user.permission = {"alarm": {"notification_templates-View"}}
    api_client.cookies["current_team"] = "2"
    if existing:
        template = NotificationTemplate.objects.create(name="告警操作通知", team=[2], scope="alert_operation", builtin_key="alert_operation:2")
        subject, body = _legacy_default_content("email")
        NotificationTemplateContent.objects.create(template=template, channel_type="email", subject_template=subject, body_template=body)
    before_templates = list(NotificationTemplate.objects.values())
    before_contents = list(NotificationTemplateContent.objects.values())

    response = api_client.get("/api/v1/alerts/api/notification_templates/")

    assert response.status_code == 403
    assert list(NotificationTemplate.objects.values()) == before_templates
    assert list(NotificationTemplateContent.objects.values()) == before_contents


@pytest.mark.django_db
def test_list_ensures_one_editable_alert_operation_template_for_current_team(template_client):
    from apps.alerts.models.notification_template import NotificationTemplate, NotificationTemplateContent
    from apps.system_mgmt.models.channel import Channel

    channel = Channel.objects.create(
        name="团队邮件",
        channel_type="email",
        config={},
        description="test",
        team=[1],
    )
    other = NotificationTemplate.objects.create(
        name="告警操作通知",
        team=[2],
        scope="alert_operation",
        builtin_key="alert_operation:2",
    )
    NotificationTemplateContent.objects.create(
        template=other,
        channel_type="email",
        subject_template="{{ alert.title }}",
        body_template="<p>{{ alert.content }}</p>",
    )

    first = template_client.get("/api/v1/alerts/api/notification_templates/")
    second = template_client.get("/api/v1/alerts/api/notification_templates/")
    first_items = first.data.get("items", first.data) if isinstance(first.data, dict) else first.data
    operation_items = [item for item in first_items if item["scope"] == "alert_operation"]

    assert first.status_code == 200
    assert second.status_code == 200
    assert len(operation_items) == 1
    assert operation_items[0]["is_builtin"] is True
    assert operation_items[0]["channel_id"] == channel.id
    assert len(operation_items[0]["contents"]) == 1
    content = operation_items[0]["contents"][0]
    assert content["subject_template"] == "【{{ notification.scene_name }}】【待认领】【{{ alert.level }}】{{ alert.title }}"
    assert "{{ notification.action_summary }}" in content["body_template"]
    assert "操作信息" in content["body_template"]
    assert "请进入告警中心认领并处理该告警" in content["body_template"]
    assert "http://testserver/alarm/alarms?alert_id={{ alert.alert_id }}" in content["body_template"]
    assert "主要变量是 {{ alert.alert_id }}" in content["body_template"]


@pytest.mark.django_db
def test_alert_operation_template_is_editable_but_requires_exactly_one_scoped_channel(template_client):
    from apps.system_mgmt.models.channel import Channel

    email = Channel.objects.create(
        name="团队邮件",
        channel_type="email",
        config={},
        description="test",
        team=[1],
    )
    wecom = Channel.objects.create(
        name="团队企微",
        channel_type="enterprise_wechat_bot",
        config={},
        description="test",
        team=[1],
    )
    other_team = Channel.objects.create(
        name="其他团队邮件",
        channel_type="email",
        config={},
        description="test",
        team=[2],
    )
    template_client.get("/api/v1/alerts/api/notification_templates/")
    from apps.alerts.models.notification_template import NotificationTemplate

    template = NotificationTemplate.objects.get(scope="alert_operation", team=[1])
    payload = {
        "name": template.name,
        "description": template.description,
        "team": [1],
        "scope": "alert_operation",
        "channel_id": wecom.id,
        "revision": template.revision,
        "contents": [
            {
                "channel_type": "enterprise_wechat_bot",
                "subject_template": "",
                "body_template": "### {{ notification.scene_name }}\n{{ alert.title }}",
            }
        ],
    }

    success = template_client.put(
        f"/api/v1/alerts/api/notification_templates/{template.id}/",
        payload,
        format="json",
    )
    wrong_test_channel = template_client.post(
        f"/api/v1/alerts/api/notification_templates/{template.id}/test_send/",
        {"channel_id": email.id},
        format="json",
    )
    payload["revision"] = success.data.get("revision", 1)
    payload["channel_id"] = other_team.id
    other_team_response = template_client.put(
        f"/api/v1/alerts/api/notification_templates/{template.id}/",
        payload,
        format="json",
    )
    payload["channel_id"] = email.id
    payload["contents"].append(
        {
            "channel_type": "email",
            "subject_template": "{{ alert.title }}",
            "body_template": "<p>{{ alert.content }}</p>",
        }
    )
    multiple = template_client.put(
        f"/api/v1/alerts/api/notification_templates/{template.id}/",
        payload,
        format="json",
    )

    assert success.status_code == 200, success.content
    assert success.data["channel_id"] == wecom.id
    assert success.data["contents"][0]["channel_type"] == "enterprise_wechat_bot"
    assert wrong_test_channel.status_code == 400
    assert "channel_id" in wrong_test_channel.data
    assert other_team_response.status_code == 400
    assert "channel_id" in other_team_response.data
    assert multiple.status_code == 400
    assert "contents" in multiple.data

    deleted = template_client.delete(f"/api/v1/alerts/api/notification_templates/{template.id}/")
    assert deleted.status_code == 400


@pytest.mark.django_db
def test_alert_operation_template_upgrades_only_untouched_legacy_content(template_client):
    from apps.alerts.models.notification_template import NotificationTemplate, NotificationTemplateContent
    from apps.system_mgmt.models.channel import Channel

    channel = Channel.objects.create(
        name="团队邮件",
        channel_type="email",
        config={},
        description="test",
        team=[1],
    )
    template = NotificationTemplate.objects.create(
        name="告警操作通知",
        team=[1],
        scope="alert_operation",
        builtin_key="alert_operation:1",
        channel_id=channel.id,
    )
    legacy_body = (
        "<h2>{{ notification.scene_name }}｜{{ alert.title }}</h2>\n"
        '<table style="width:100%;border-collapse:collapse">\n'
        "  <tr>\n    <td>告警级别</td>\n    <td><strong>{{ alert.level }}</strong></td>\n  </tr>\n"
        "  <tr>\n    <td>告警资源</td>\n    <td>{{ alert.resource_name }}（{{ alert.resource_type }}）</td>\n  </tr>\n"
        "  <tr>\n    <td>监控来源</td>\n    <td>{{ alert.source_name }} / {{ alert.item }}</td>\n  </tr>\n"
        "  <tr>\n    <td>发生时间</td>\n    <td>{{ alert.created_at }}</td>\n  </tr>\n"
        "  <tr>\n    <td>本次接收人</td>\n    <td>{{ notification.receiver_names }}</td>\n  </tr>\n"
        "</table>\n<p>\n  <strong>告警内容</strong><br>\n  {{ alert.content }}\n</p>\n"
        "<p>告警 ID：{{ alert.alert_id }}</p>"
    )
    content = NotificationTemplateContent.objects.create(
        template=template,
        channel_type="email",
        subject_template="【{{ notification.scene_name }}】【{{ alert.level }}】{{ alert.title }}",
        body_template=legacy_body,
    )

    response = template_client.get("/api/v1/alerts/api/notification_templates/")

    assert response.status_code == 200
    content.refresh_from_db()
    template.refresh_from_db()
    assert template.revision == 2
    assert content.subject_template == "【{{ notification.scene_name }}】【待认领】【{{ alert.level }}】{{ alert.title }}"
    assert "{{ notification.action_summary }}" in content.body_template
    assert "http://testserver/alarm/alarms?alert_id={{ alert.alert_id }}" in content.body_template

    content.subject_template = "用户自定义标题"
    content.body_template = "<p>用户自定义正文</p>"
    content.save(update_fields=["subject_template", "body_template"])
    template.revision = 3
    template.save(update_fields=["revision"])

    template_client.get("/api/v1/alerts/api/notification_templates/")

    content.refresh_from_db()
    template.refresh_from_db()
    assert template.revision == 3
    assert content.subject_template == "用户自定义标题"
    assert content.body_template == "<p>用户自定义正文</p>"


@pytest.mark.django_db
def test_alert_operation_template_upgrades_untouched_default_and_keeps_edits(template_client):
    from apps.alerts.models.notification_template import NotificationTemplate, NotificationTemplateContent
    from apps.alerts.notification_templates.operation import _default_content
    from apps.system_mgmt.models.channel import Channel

    channel = Channel.objects.create(
        name="团队邮件",
        channel_type="email",
        config={},
        description="test",
        team=[1],
    )
    template = NotificationTemplate.objects.create(
        name="告警操作通知",
        team=[1],
        scope="alert_operation",
        builtin_key="alert_operation:1",
        channel_id=channel.id,
        revision=1,
    )
    subject, body = _default_content("email")
    content = NotificationTemplateContent.objects.create(
        template=template,
        channel_type="email",
        subject_template=subject,
        body_template=body,
    )

    template_client.get("/api/v1/alerts/api/notification_templates/")

    content.refresh_from_db()
    template.refresh_from_db()
    assert template.revision == 2
    assert "http://testserver/alarm/alarms?alert_id={{ alert.alert_id }}" in content.body_template
    assert "主要变量是 {{ alert.alert_id }}" in content.body_template

    template_client.get("/api/v1/alerts/api/notification_templates/")
    template.refresh_from_db()
    assert template.revision == 2

    content.body_template = content.body_template.replace("http://testserver", "https://custom.example.com")
    content.save(update_fields=["body_template"])
    template_client.get("/api/v1/alerts/api/notification_templates/")
    content.refresh_from_db()
    template.refresh_from_db()
    assert template.revision == 2
    assert "https://custom.example.com/alarm/alarms?alert_id={{ alert.alert_id }}" in content.body_template


@pytest.mark.django_db
def test_assignment_template_options_exclude_alert_operation_template(template_client):
    template_client.get("/api/v1/alerts/api/notification_templates/")

    response = template_client.get("/api/v1/alerts/api/notification_templates/options/")

    assert response.status_code == 200
    assert all(item["scope"] != "alert_operation" for item in response.data)


@pytest.mark.django_db
def test_list_counts_distinct_assignment_references(template_client):
    from apps.alerts.models.notification_template import NotificationTemplateReference

    created = template_client.post("/api/v1/alerts/api/notification_templates/", _payload(), format="json").data
    NotificationTemplateReference.objects.bulk_create(
        [
            NotificationTemplateReference(
                template_id=created["id"],
                source_type="assignment",
                source_id="7",
                scene="default",
                channel_id=3,
                locator="notify_channels.0",
            ),
            NotificationTemplateReference(
                template_id=created["id"],
                source_type="assignment",
                source_id="7",
                scene="recovery",
                channel_id=3,
                locator="notify_channels.0",
            ),
            NotificationTemplateReference(
                template_id=created["id"],
                source_type="assignment",
                source_id="8",
                scene="default",
                channel_id=4,
                locator="notify_channels.1",
            ),
            NotificationTemplateReference(
                template_id=created["id"],
                source_type="escalation_task",
                source_id="ALERT-1",
                scene="escalation",
                channel_id=3,
                locator="layers.0.notify_channels.0",
                is_snapshot=True,
            ),
        ]
    )

    response = template_client.get("/api/v1/alerts/api/notification_templates/")
    items = response.data.get("items", response.data) if isinstance(response.data, dict) else response.data
    item = next(row for row in items if row["id"] == created["id"])

    assert response.status_code == 200
    assert item["assignment_count"] == 2


@pytest.mark.django_db
def test_preview_uses_server_renderer_without_sending(template_client):
    payload = {
        "scope": "single_alert",
        "channel_type": "email",
        "subject_template": "{{ alert.title }}",
        "body_template": "<b>{{ enrichment.cmdb.owner }}</b>",
        "sample": {
            "alert": {"title": "CPU 高"},
            "enrichment": {"cmdb": {"owner": "王五"}},
        },
    }

    response = template_client.post("/api/v1/alerts/api/notification_templates/preview/", payload, format="json")

    assert response.status_code == 200, response.content
    assert response.data["subject"] == "CPU 高"
    assert response.data["body"] == "<b>王五</b>"
    assert response.data["missing_fields"] == []


@pytest.mark.django_db
def test_preview_sample_covers_catalog_alert_and_event_fields(template_client):
    from types import SimpleNamespace

    from apps.alerts.notification_templates.events import EVENT_SCALAR_FIELDS
    from apps.alerts.notification_templates.renderer import ALERT_FIELDS, NOTIFICATION_FIELDS, SUMMARY_FIELDS
    from apps.alerts.views.notification_template import NotificationTemplateViewSet

    catalog = NotificationTemplateViewSet().catalog(SimpleNamespace(user=SimpleNamespace(locale="zh-Hans", is_superuser=True)))
    paths = [item["path"] for item in catalog.data["variables"]]
    paths.extend(f"alert.{field}" for field in sorted(ALERT_FIELDS))
    paths.extend(f"notification.{field}" for field in sorted(NOTIFICATION_FIELDS))
    paths.extend(f"events.{which}.{field}" for which in ("latest", "first") for field in EVENT_SCALAR_FIELDS)
    paths.extend(
        [
            "events.latest.labels.env",
            "events.latest.enrichment.cmdb.owner",
            "events.first.tags.alert",
            "events.first.labels.env",
            "events.first.enrichment.cmdb.owner",
        ]
    )
    body = "\n".join(f"{{{{ {path} }}}}" for path in dict.fromkeys(paths))
    body += (
        "\n{{@ events limit=2 order=-start_time columns="
        "samples as 日志样本, search_url as 检索链接, description as 事件描述, external_id as 外部事件 ID, "
        "action as 事件动作, event_type as 事件类型, service as 所属服务, location as 发生位置, "
        "end_time as 结束时间, resource_id as 资源 ID @}}"
        "\n{{@ events limit=2 order=-start_time columns=push_source_id as 推送来源, rule_id as 规则 ID @}}"
    )

    response = template_client.post(
        "/api/v1/alerts/api/notification_templates/preview/",
        {"scope": "alert_operation", "channel_type": "nats", "subject_template": "", "body_template": body},
        format="json",
    )

    assert response.status_code == 200, response.content
    assert response.data["missing_fields"] == []
    rendered = response.data["body"]
    assert "—" not in rendered
    assert "CPU 使用率 95%，持续 5 分钟" in rendered
    assert "CPU 使用率 81%，持续 5 分钟" in rendered
    assert "https://log.example.com/search?q=cpu_usage&event=latest" in rendered
    assert "https://log.example.com/search?q=cpu_usage&event=first" in rendered
    assert "https://10.0.0.8/health" in rendered
    assert "北京节点" in rendered
    assert "CpuHigh" in rendered

    summary = template_client.post(
        "/api/v1/alerts/api/notification_templates/preview/",
        {
            "scope": "unassigned_summary",
            "channel_type": "nats",
            "subject_template": "",
            "body_template": " ".join(f"{{{{ summary.{field} }}}}" for field in sorted(SUMMARY_FIELDS)),
        },
        format="json",
    )
    assert summary.status_code == 200, summary.content
    assert summary.data["missing_fields"] == []


@pytest.mark.django_db
def test_preview_uses_level_display_name_and_keeps_raw_level_id(template_client):
    payload = {
        "scope": "single_alert",
        "channel_type": "email",
        "subject_template": "{{ alert.level }}",
        "body_template": "<p>{{ alert.level }}（{{ alert.level_id }}）</p>",
    }

    response = template_client.post("/api/v1/alerts/api/notification_templates/preview/", payload, format="json")

    assert response.status_code == 200, response.content
    assert response.data["subject"] == "警告"
    assert response.data["body"] == "<p>警告（2）</p>"


@pytest.mark.django_db
def test_preview_uses_level_color_as_default_and_keeps_user_color(template_client):
    from apps.alerts.constants.constants import LevelType
    from apps.alerts.models.models import Level

    Level.objects.create(
        level_id=2,
        level_type=LevelType.ALERT,
        level_name="Warning",
        level_display_name="警告",
        color="#112233",
    )
    default_response = template_client.post(
        "/api/v1/alerts/api/notification_templates/preview/",
        {
            "scope": "single_alert",
            "channel_type": "email",
            "subject_template": "{{ alert.level }}",
            "body_template": '<p><strong style="color:{{ alert.level_color }};">{{ alert.level }}</strong></p>',
        },
        format="json",
    )
    custom_response = template_client.post(
        "/api/v1/alerts/api/notification_templates/preview/",
        {
            "scope": "single_alert",
            "channel_type": "email",
            "subject_template": "{{ alert.level }}",
            "body_template": '<p><strong style="color:#ff0000;">{{ alert.level }}</strong></p>',
        },
        format="json",
    )
    unsafe = Level.objects.get(level_id=2, level_type=LevelType.ALERT)
    unsafe.color = "red;url(x)"
    unsafe.save(update_fields=["color"])
    unsafe_response = template_client.post(
        "/api/v1/alerts/api/notification_templates/preview/",
        {
            "scope": "single_alert",
            "channel_type": "email",
            "subject_template": "{{ alert.level }}",
            "body_template": '<p style="color:{{ alert.level_color }};">{{ alert.level }}</p>',
        },
        format="json",
    )

    assert default_response.status_code == 200, default_response.content
    assert default_response.data["body"] == '<p><strong style="color:#112233;">警告</strong></p>'
    assert custom_response.status_code == 200, custom_response.content
    assert custom_response.data["body"] == '<p><strong style="color:#ff0000;">警告</strong></p>'
    assert unsafe_response.status_code == 200, unsafe_response.content
    assert unsafe_response.data["body"] == '<p style="color:#FFAD42;">警告</p>'
    assert "url(" not in unsafe_response.data["body"]


@pytest.mark.django_db
def test_preview_wecom_markdown_uses_fixed_level_color(template_client):
    body = '<font color="{{ alert.wecom_color }}">{{ alert.level }}</font>'
    warning = template_client.post(
        "/api/v1/alerts/api/notification_templates/preview/",
        {"scope": "single_alert", "channel_type": "enterprise_wechat_bot", "subject_template": "", "body_template": body},
        format="json",
    )
    critical = template_client.post(
        "/api/v1/alerts/api/notification_templates/preview/",
        {
            "scope": "single_alert",
            "channel_type": "enterprise_wechat_bot",
            "subject_template": "",
            "body_template": body,
            "sample": {"alert": {"level": "严重", "level_id": "0"}},
        },
        format="json",
    )

    assert warning.status_code == 200, warning.content
    assert warning.data["body"] == '<font color="comment">警告</font>'
    assert critical.status_code == 200, critical.content
    assert critical.data["body"] == '<font color="warning">严重</font>'


@pytest.mark.django_db
def test_preview_feishu_markdown_uses_fixed_level_color(template_client):
    body = "<font color='{{ alert.feishu_color }}'>{{ alert.level }}</font>"
    warning = template_client.post(
        "/api/v1/alerts/api/notification_templates/preview/",
        {"scope": "single_alert", "channel_type": "feishu_bot", "subject_template": "", "body_template": body},
        format="json",
    )
    critical = template_client.post(
        "/api/v1/alerts/api/notification_templates/preview/",
        {
            "scope": "single_alert",
            "channel_type": "feishu_bot",
            "subject_template": "",
            "body_template": body,
            "sample": {"alert": {"level": "严重", "level_id": "0", "feishu_color": "green"}},
        },
        format="json",
    )

    assert warning.status_code == 200, warning.content
    assert warning.data["body"] == "<font color='yellow'>警告</font>"
    assert critical.status_code == 200, critical.content
    assert critical.data["body"] == "<font color='red'>严重</font>"


@pytest.mark.django_db
def test_alert_operation_default_email_content_can_be_previewed(template_client):
    from apps.system_mgmt.models.channel import Channel

    Channel.objects.create(
        name="团队邮件",
        channel_type="email",
        config={},
        description="test",
        team=[1],
    )
    listed = template_client.get("/api/v1/alerts/api/notification_templates/")
    items = listed.data.get("items", listed.data) if isinstance(listed.data, dict) else listed.data
    operation = next(item for item in items if item["scope"] == "alert_operation")
    content = operation["contents"][0]
    response = template_client.post(
        "/api/v1/alerts/api/notification_templates/preview/",
        {
            "scope": "alert_operation",
            "channel_type": "email",
            "subject_template": content["subject_template"],
            "body_template": content["body_template"],
        },
        format="json",
    )

    assert response.status_code == 200, response.content
    assert response.data["subject"] == "【测试发送】【待认领】【警告】CPU 使用率过高"
    assert "该告警已由 admin 分派给 zhangsan，请及时认领并处理。" in response.data["body"]
    assert "<strong>待响应</strong>" in response.data["body"]
    assert "http://testserver/alarm/alarms?alert_id=ALERT-PREVIEW" in response.data["body"]
    assert response.data["missing_fields"] == []


@pytest.mark.django_db
def test_preview_rejects_alert_operation_fields_in_ordinary_template(template_client):
    response = template_client.post(
        "/api/v1/alerts/api/notification_templates/preview/",
        {
            "scope": "single_alert",
            "channel_type": "custom_webhook",
            "subject_template": "",
            "body_template": "{{ notification.actor_name }}",
        },
        format="json",
    )

    assert response.status_code == 400
    assert "告警操作变量只能用于告警操作通知模板" in str(response.data)


@pytest.mark.django_db
def test_referenced_template_cannot_be_deleted(template_client):
    from apps.alerts.models.notification_template import NotificationTemplateReference

    created = template_client.post("/api/v1/alerts/api/notification_templates/", _payload(), format="json").data
    NotificationTemplateReference.objects.create(
        template_id=created["id"], source_type="assignment", source_id="7", scene="default", channel_id=3, locator="notify_channels.0"
    )

    response = template_client.delete(f"/api/v1/alerts/api/notification_templates/{created['id']}/")

    assert response.status_code == 409
    assert response.data["references"][0]["source_type"] == "assignment"


@pytest.mark.django_db
@pytest.mark.parametrize("delete_target", ["assignment", "alert", "task", "rollback"])
def test_deleted_escalation_releases_only_its_template_references(template_client, delete_target):
    from django.utils import timezone

    from apps.alerts.models import Alert, AlertAssignment
    from apps.alerts.models.alert_operator import AlertEscalationTask
    from apps.alerts.notification_templates.binding import sync_escalation_template_references

    templates, tasks = [], []
    for index in range(2):
        created = template_client.post("/api/v1/alerts/api/notification_templates/", _payload(name=f"升级模板-{index}"), format="json")
        assert created.status_code == 201
        templates.append(created.data)
        assignment = AlertAssignment.objects.create(name=f"升级策略-{index}", match_type="all")
        alert = Alert.objects.create(alert_id=f"escalation-{index}", title="升级告警", fingerprint=f"escalation-{index}", team=[1])
        task = AlertEscalationTask.objects.create(
            alert=alert,
            assignment=assignment,
            mode="append",
            layer_started_at=timezone.now(),
            layers=[{"notify_channels": [{"id": 1, "channel_type": "email", "notification_templates": {"default": created.data["id"]}}]}],
        )
        sync_escalation_template_references(task)
        tasks.append(task)

    if delete_target == "assignment":
        response = template_client.delete(f"/api/v1/alerts/api/assignment/{tasks[0].assignment_id}/")
        assert response.status_code == 200
    elif delete_target == "alert":
        tasks[0].alert.delete()
    elif delete_target == "rollback":
        from django.db import transaction

        with pytest.raises(RuntimeError, match="删除事务回滚"):
            with transaction.atomic():
                tasks[0].assignment.delete()
                raise RuntimeError("删除事务回滚")
        assert AlertEscalationTask.objects.filter(pk=tasks[0].pk).exists()
        assert template_client.delete(f"/api/v1/alerts/api/notification_templates/{templates[0]['id']}/").status_code == 409
        tasks[0].delete()
    else:
        AlertEscalationTask.objects.filter(pk=tasks[0].pk).delete()

    deleted = template_client.delete(f"/api/v1/alerts/api/notification_templates/{templates[0]['id']}/")
    protected = template_client.delete(f"/api/v1/alerts/api/notification_templates/{templates[1]['id']}/")

    assert deleted.status_code == 200, deleted.data
    assert template_client.get(f"/api/v1/alerts/api/notification_templates/{templates[0]['id']}/").status_code == 404
    assert protected.status_code == 409
    assert AlertEscalationTask.objects.filter(pk=tasks[1].pk).exists()


@pytest.mark.django_db
def test_test_send_uses_selected_channel_and_disables_receiver_suffix(template_client, monkeypatch):
    from apps.alerts.models.models import Alert
    from apps.system_mgmt.models.channel import Channel, ChannelChoices

    created = template_client.post("/api/v1/alerts/api/notification_templates/", _payload(), format="json").data
    channel = Channel.objects.create(
        name="生产邮件",
        channel_type=ChannelChoices.EMAIL,
        config={},
        description="test",
        team=[1],
    )
    alert = Alert.objects.create(
        alert_id="ALERT-REAL-001",
        level="2",
        title="真实数据库连接数过高",
        content="真实连接数已达到 95%",
        fingerprint="test-send-real-alert",
        resource_id="mysql-01",
        resource_name="生产数据库 01",
        resource_type="mysql",
        source_name="Prometheus",
        item="connections",
        team=[1],
    )
    captured = {}

    def fake_notify(self):
        captured.update(
            channel_id=self.channel_id,
            title=self.title,
            content=self.content,
            append_receivers=self.append_receivers,
        )
        return {"result": True}

    monkeypatch.setattr(
        "apps.alerts.common.notify.notify.Notify.get_user_list",
        lambda _self, users: [{"id": index, "username": username} for index, username in enumerate(users, 1)],
    )
    monkeypatch.setattr("apps.alerts.common.notify.notify.Notify.notify", fake_notify)

    response = template_client.post(
        f"/api/v1/alerts/api/notification_templates/{created['id']}/test_send/",
        {"channel_id": channel.id, "alert_id": alert.id},
        format="json",
    )

    assert response.status_code == 200, response.content
    assert captured["channel_id"] == channel.id
    assert captured["append_receivers"] is False
    assert "真实数据库连接数过高" in captured["title"]
    assert "真实连接数已达到 95%" in captured["content"]


@pytest.mark.django_db
def test_draft_test_send_uses_current_source_and_selected_real_alert(template_client, monkeypatch):
    from apps.alerts.models.models import Alert
    from apps.system_mgmt.models.channel import Channel, ChannelChoices

    channel = Channel.objects.create(
        name="生产邮件",
        channel_type=ChannelChoices.EMAIL,
        config={},
        description="test",
        team=[1],
    )
    alert = Alert.objects.create(
        alert_id="ALERT-DRAFT-001",
        level="2",
        title="真实 CPU 使用率过高",
        content="真实 CPU 使用率已达到 96%",
        fingerprint="draft-test-send-alert",
        resource_name="生产主机 02",
        team=[1],
    )
    captured = {}

    def fake_notify(self):
        captured.update(
            title=self.title,
            content=self.content,
            receivers=[user["username"] for user in self.user_list],
        )
        return {"result": True}

    monkeypatch.setattr(
        "apps.alerts.common.notify.notify.Notify.get_user_list",
        lambda _self, users: [{"id": index, "username": username} for index, username in enumerate(users, 1)],
    )
    monkeypatch.setattr("apps.alerts.common.notify.notify.Notify.notify", fake_notify)

    response = template_client.post(
        "/api/v1/alerts/api/notification_templates/test_send/",
        {
            "scope": "single_alert",
            "channel_type": "email",
            "channel_id": channel.id,
            "alert_id": alert.id,
            "receivers": ["alice", "bob", "alice"],
            "subject_template": "草稿｜{{ alert.title }}",
            "body_template": "<p>草稿正文：{{ alert.content }}｜{{ notification.receiver_names }}</p>",
        },
        format="json",
    )

    assert response.status_code == 200, response.content
    assert captured["title"] == "草稿｜真实 CPU 使用率过高"
    assert captured["content"] == "<p>草稿正文：真实 CPU 使用率已达到 96%｜alice、bob</p>"
    assert captured["receivers"] == ["alice", "bob"]


@pytest.mark.django_db
def test_draft_test_send_rejects_unknown_receiver(template_client, monkeypatch):
    from apps.alerts.models.models import Alert
    from apps.system_mgmt.models.channel import Channel, ChannelChoices

    channel = Channel.objects.create(
        name="生产邮件",
        channel_type=ChannelChoices.EMAIL,
        config={},
        description="test",
        team=[1],
    )
    alert = Alert.objects.create(
        alert_id="ALERT-UNKNOWN-RECEIVER",
        level="2",
        title="接收人校验",
        content="接收人不存在时不可试发",
        fingerprint="unknown-receiver-test-send-alert",
        team=[1],
    )
    monkeypatch.setattr("apps.alerts.common.notify.notify.Notify.get_user_list", lambda _self, _users: [])

    response = template_client.post(
        "/api/v1/alerts/api/notification_templates/test_send/",
        {
            "scope": "single_alert",
            "channel_type": "email",
            "channel_id": channel.id,
            "alert_id": alert.id,
            "receivers": ["missing-user"],
            "subject_template": "{{ alert.title }}",
            "body_template": "<p>{{ alert.content }}</p>",
        },
        format="json",
    )

    assert response.status_code == 400
    assert "missing-user" in str(response.data["receivers"])


@pytest.mark.django_db
def test_draft_test_send_rejects_alert_outside_current_team(template_client, monkeypatch):
    from apps.alerts.models.models import Alert
    from apps.system_mgmt.models.channel import Channel, ChannelChoices

    channel = Channel.objects.create(
        name="生产邮件",
        channel_type=ChannelChoices.EMAIL,
        config={},
        description="test",
        team=[1],
    )
    alert = Alert.objects.create(
        alert_id="ALERT-OTHER-TEAM",
        level="2",
        title="其他团队告警",
        content="不可用于当前团队试发",
        fingerprint="other-team-test-send-alert",
        team=[2],
    )
    monkeypatch.setattr("apps.alerts.common.notify.notify.Notify.notify", lambda _self: {"result": True})

    response = template_client.post(
        "/api/v1/alerts/api/notification_templates/test_send/",
        {
            "scope": "single_alert",
            "channel_type": "email",
            "channel_id": channel.id,
            "alert_id": alert.id,
            "receivers": ["admin"],
            "subject_template": "{{ alert.title }}",
            "body_template": "<p>{{ alert.content }}</p>",
        },
        format="json",
    )

    assert response.status_code == 400
    assert "alert_id" in response.data


def _body_pack_manifest():
    capability = type("Capability", (), {"delivery": "body", "parameter_mode": None})()

    class Manifest:
        def get_capability(self, key):
            return capability if key == "notification_channel" else None

    return Manifest()


@pytest.mark.django_db
def test_generic_text_content_saves_without_parameter_table(template_client, settings):
    settings.LICENSE_MGMT_ENABLED = False
    payload = _payload(name="通用正文模板")
    payload["contents"] = [
        {
            "channel_type": "generic_text",
            "subject_template": "",
            "body_template": "{{ alert.title }}\n{{ alert.content }}",
        }
    ]

    response = template_client.post("/api/v1/alerts/api/notification_templates/", payload, format="json")

    assert response.status_code == 400


@pytest.mark.django_db
def test_sms_parameter_table_must_match_reference_channel(template_client, settings):
    settings.LICENSE_MGMT_ENABLED = False
    from apps.system_mgmt.models.channel import Channel

    channel = Channel.objects.create(
        name="阿里云短信",
        channel_type="sms",
        config={"provider": "aliyun", "parameters": [{"name": "title"}, {"name": "level"}]},
        description="test",
        team=[1],
    )
    base = {
        "name": "短信变量模板",
        "description": "",
        "team": [1],
        "scope": "single_alert",
    }
    matched = {
        **base,
        "contents": [
            {
                "channel_type": "sms",
                "subject_template": "",
                "body_template": "",
                "channel_id": channel.id,
                "parameter_templates": {
                    "mode": "named",
                    "values": {"title": "{{ alert.title }}", "level": "{{ alert.level }}"},
                },
            }
        ],
    }
    missing_key = {
        **base,
        "name": "短信缺变量",
        "contents": [
            {
                "channel_type": "sms",
                "subject_template": "",
                "body_template": "",
                "channel_id": channel.id,
                "parameter_templates": {"mode": "named", "values": {"title": "{{ alert.title }}"}},
            }
        ],
    }
    with_body = {
        **base,
        "name": "短信带正文",
        "contents": [
            {
                "channel_type": "sms",
                "subject_template": "",
                "body_template": "{{ alert.title }}",
                "channel_id": channel.id,
                "parameter_templates": {
                    "mode": "named",
                    "values": {"title": "{{ alert.title }}", "level": "{{ alert.level }}"},
                },
            }
        ],
    }
    unknown = {
        **base,
        "name": "未知渠道",
        "contents": [
            {
                "channel_type": "not_a_channel",
                "subject_template": "",
                "body_template": "{{ alert.title }}",
            }
        ],
    }

    saved = template_client.post("/api/v1/alerts/api/notification_templates/", matched, format="json")
    short = template_client.post("/api/v1/alerts/api/notification_templates/", missing_key, format="json")
    body = template_client.post("/api/v1/alerts/api/notification_templates/", with_body, format="json")
    rejected = template_client.post("/api/v1/alerts/api/notification_templates/", unknown, format="json")

    assert saved.status_code == 201, saved.content
    assert saved.data["contents"][0]["parameter_templates"]["values"]["title"] == "{{ alert.title }}"
    assert saved.data["contents"][0]["channel_id"] == channel.id
    assert short.status_code == 400
    assert body.status_code == 400
    assert rejected.status_code == 400


@pytest.mark.django_db
def test_operation_template_accepts_body_pack_and_sms(template_client, monkeypatch, settings):
    settings.LICENSE_MGMT_ENABLED = False
    from apps.alerts.models.notification_template import NotificationTemplate
    from apps.system_mgmt.models.channel import Channel

    monkeypatch.setattr(
        "apps.alerts.notification_templates.channel_format.notification_manifest",
        lambda channel_type: _body_pack_manifest() if channel_type == "acme_hook" else None,
    )
    Channel.objects.create(name="团队邮件", channel_type="email", config={}, description="test", team=[1])
    hook = Channel.objects.create(name="自定义正文", channel_type="acme_hook", config={}, description="test", team=[1])
    sms = Channel.objects.create(
        name="短信",
        channel_type="sms",
        config={"provider": "tencent", "parameters": [{}, {}]},
        description="test",
        team=[1],
    )
    template_client.get("/api/v1/alerts/api/notification_templates/")
    template = NotificationTemplate.objects.get(scope="alert_operation", team=[1])
    url = f"/api/v1/alerts/api/notification_templates/{template.id}/"
    hook_payload = {
        "name": template.name,
        "description": template.description,
        "team": [1],
        "scope": "alert_operation",
        "channel_id": hook.id,
        "revision": template.revision,
        "contents": [
            {
                "channel_type": "acme_hook",
                "channel_id": hook.id,
                "subject_template": "",
                "body_template": "{{ alert.title }}",
            }
        ],
    }

    hook_saved = template_client.put(url, hook_payload, format="json")
    sms_payload = {
        **hook_payload,
        "channel_id": sms.id,
        "revision": hook_saved.data.get("revision", template.revision + 1),
        "contents": [
            {
                "channel_type": "sms",
                "subject_template": "",
                "body_template": "",
                "channel_id": sms.id,
                "parameter_templates": {"mode": "ordered", "values": ["{{ alert.title }}", "{{ alert.level }}"]},
            }
        ],
    }
    sms_saved = template_client.put(url, sms_payload, format="json")

    assert hook_saved.status_code == 200, hook_saved.content
    assert hook_saved.data["contents"][0]["channel_type"] == "acme_hook"
    assert sms_saved.status_code == 200, sms_saved.content
    assert sms_saved.data["contents"][0]["parameter_templates"]["mode"] == "ordered"


@pytest.mark.django_db
def test_test_send_rejects_oversized_sample(template_client):
    created = template_client.post("/api/v1/alerts/api/notification_templates/", _payload(), format="json").data

    response = template_client.post(
        f"/api/v1/alerts/api/notification_templates/{created['id']}/test_send/",
        {"channel_id": 1, "sample": {"alert": {"content": "x" * (65 * 1024)}}},
        format="json",
    )

    assert response.status_code == 400
    assert "sample" in response.data


@pytest.mark.django_db
def test_operation_template_init_writes_sms_parameter_table(template_client):
    from apps.alerts.models.notification_template import NotificationTemplate
    from apps.system_mgmt.models.channel import Channel

    sms = Channel.objects.create(
        name="短信",
        channel_type="sms",
        config={"provider": "aliyun", "parameters": [{"name": "title"}]},
        description="test",
        team=[1],
    )
    template_client.get("/api/v1/alerts/api/notification_templates/")
    template = NotificationTemplate.objects.get(scope="alert_operation", team=[1])
    content = template.contents.get()

    assert template.channel_id == sms.id
    assert content.channel_id == sms.id
    assert content.body_template == ""
    assert content.parameter_templates == {"mode": "named", "values": {"title": "{{ alert.title }}"}}


def _sms_channel(name, provider, parameters, team=None):
    from apps.system_mgmt.models.channel import Channel

    return Channel.objects.create(
        name=name,
        channel_type="sms",
        config={"provider": provider, "parameters": parameters, "secret_id": "should-not-leak"},
        description="test",
        team=team or [1],
    )


@pytest.mark.django_db
def test_two_sms_instances_save_independently(template_client, settings):
    settings.LICENSE_MGMT_ENABLED = False
    first = _sms_channel("短信甲", "aliyun", [{"name": "title"}])
    second = _sms_channel("短信乙", "tencent", [{}, {}, {}])
    payload = {
        "name": "双短信模板",
        "description": "",
        "team": [1],
        "scope": "single_alert",
        "contents": [
            {
                "channel_type": "email",
                "subject_template": "【告警】{{ alert.title }}",
                "body_template": "<p>{{ alert.content }}</p>",
            },
            {
                "channel_type": "sms",
                "channel_id": first.id,
                "subject_template": "",
                "body_template": "",
                "parameter_templates": {"mode": "named", "values": {"title": "{{ alert.title }}"}},
            },
            {
                "channel_type": "sms",
                "channel_id": second.id,
                "subject_template": "",
                "body_template": "",
                "parameter_templates": {"mode": "ordered", "values": ["{{ alert.title }}", "{{ alert.level }}", "{{ alert.content }}"]},
            },
        ],
    }

    saved = template_client.post("/api/v1/alerts/api/notification_templates/", payload, format="json")
    other_org = _sms_channel("外组织短信", "aliyun", [{"name": "title"}], team=[2])
    foreign = {
        **payload,
        "name": "外组织渠道",
        "contents": [
            {
                "channel_type": "sms",
                "channel_id": other_org.id,
                "subject_template": "",
                "body_template": "",
                "parameter_templates": {"mode": "named", "values": {"title": "{{ alert.title }}"}},
            }
        ],
    }
    rejected = template_client.post("/api/v1/alerts/api/notification_templates/", foreign, format="json")

    assert saved.status_code == 201, saved.content
    rows = {item["channel_id"]: item for item in saved.data["contents"] if item["channel_type"] == "sms"}
    assert rows[first.id]["parameter_templates"]["values"]["title"] == "{{ alert.title }}"
    assert rows[second.id]["parameter_templates"]["values"] == ["{{ alert.title }}", "{{ alert.level }}", "{{ alert.content }}"]
    assert rejected.status_code == 400

    options_first = template_client.get(f"/api/v1/alerts/api/notification_templates/options/?channel_id={first.id}")
    options_second = template_client.get(f"/api/v1/alerts/api/notification_templates/options/?channel_id={second.id}")
    assert any(item["id"] == saved.data["id"] for item in options_first.data)
    assert any(item["id"] == saved.data["id"] for item in options_second.data)

    preview = template_client.post(
        "/api/v1/alerts/api/notification_templates/preview/",
        {
            "scope": "single_alert",
            "channel_type": "sms",
            "subject_template": "",
            "body_template": "",
            "parameter_templates": {"mode": "named", "values": {"title": "{{ alert.title }}"}},
        },
        format="json",
    )
    assert preview.status_code == 200
    assert preview.data["template_params"]["title"]
    assert preview.data["body"] == ""

    copied = template_client.post(
        f"/api/v1/alerts/api/notification_templates/{saved.data['id']}/copy/",
        {"name": "双短信模板副本"},
        format="json",
    )
    assert copied.status_code == 201, copied.content
    copied_ids = {item["channel_id"] for item in copied.data["contents"] if item["channel_type"] == "sms"}
    assert copied_ids == {first.id, second.id}


@pytest.mark.django_db
def test_duplicate_instance_rows_are_rejected(template_client, settings):
    settings.LICENSE_MGMT_ENABLED = False
    channel = _sms_channel("短信甲", "aliyun", [{"name": "title"}])
    payload = {
        "name": "重复实例",
        "description": "",
        "team": [1],
        "scope": "single_alert",
        "contents": [
            {
                "channel_type": "sms",
                "channel_id": channel.id,
                "subject_template": "",
                "body_template": "",
                "parameter_templates": {"mode": "named", "values": {"title": "{{ alert.title }}"}},
            },
            {
                "channel_type": "sms",
                "channel_id": channel.id,
                "subject_template": "",
                "body_template": "",
                "parameter_templates": {"mode": "named", "values": {"title": "{{ alert.level }}"}},
            },
        ],
    }

    response = template_client.post("/api/v1/alerts/api/notification_templates/", payload, format="json")

    assert response.status_code == 400


@pytest.mark.django_db
def test_deleted_instance_content_can_be_kept_on_save(template_client, settings):
    settings.LICENSE_MGMT_ENABLED = False
    from apps.system_mgmt.models.channel import Channel

    channel = Channel.objects.create(
        name="渠道 B",
        channel_type="sms",
        config={"provider": "aliyun", "parameters": [{"name": "title"}]},
        description="test",
        team=[1],
    )
    created = template_client.post(
        "/api/v1/alerts/api/notification_templates/",
        {
            "name": "保留已删渠道",
            "description": "",
            "team": [1],
            "scope": "single_alert",
            "contents": [
                {
                    "channel_type": "email",
                    "subject_template": "【告警】{{ alert.title }}",
                    "body_template": "<p>{{ alert.content }}</p>",
                },
                {
                    "channel_type": "sms",
                    "channel_id": channel.id,
                    "subject_template": "",
                    "body_template": "",
                    "parameter_templates": {"mode": "named", "values": {"title": "{{ alert.title }}"}},
                },
            ],
        },
        format="json",
    )
    assert created.status_code == 201, created.content
    deleted_channel_id = channel.id
    channel.delete()
    saved = template_client.put(
        f"/api/v1/alerts/api/notification_templates/{created.data['id']}/",
        {
            "name": "保留已删渠道",
            "description": "",
            "team": [1],
            "scope": "single_alert",
            "revision": created.data["revision"],
            "contents": created.data["contents"],
        },
        format="json",
    )
    assert saved.status_code == 200, saved.content
    assert any(item.get("channel_id") == deleted_channel_id for item in saved.data["contents"])

    rejected = template_client.put(
        f"/api/v1/alerts/api/notification_templates/{created.data['id']}/",
        {
            "name": "保留已删渠道",
            "description": "",
            "team": [1],
            "scope": "single_alert",
            "revision": saved.data["revision"],
            "contents": created.data["contents"]
            + [
                {
                    "channel_type": "sms",
                    "channel_id": 999999,
                    "subject_template": "",
                    "body_template": "",
                    "parameter_templates": {"mode": "named", "values": {"title": "{{ alert.title }}"}},
                }
            ],
        },
        format="json",
    )
    assert rejected.status_code == 400


@pytest.mark.django_db
def test_sms_test_send_passes_template_params(template_client, monkeypatch, settings):
    settings.LICENSE_MGMT_ENABLED = False
    from apps.alerts.models.models import Alert

    channel = _sms_channel("短信甲", "aliyun", [{"name": "title"}])
    created = template_client.post(
        "/api/v1/alerts/api/notification_templates/",
        {
            "name": "短信试发模板",
            "description": "",
            "team": [1],
            "scope": "single_alert",
            "contents": [
                {
                    "channel_type": "sms",
                    "channel_id": channel.id,
                    "subject_template": "",
                    "body_template": "",
                    "parameter_templates": {"mode": "named", "values": {"title": "{{ alert.title }}"}},
                }
            ],
        },
        format="json",
    )
    assert created.status_code == 201, created.content
    alert = Alert.objects.create(
        alert_id="ALERT-SMS-TEST",
        level="2",
        title="短信试发标题",
        content="正文不应进入短信",
        fingerprint="sms-test-send",
        team=[1],
    )
    captured = {}

    def fake_notify(self):
        captured.update(channel_id=self.channel_id, title=self.title, content=self.content, template_params=self.template_params)
        return {"result": True}

    monkeypatch.setattr(
        "apps.alerts.common.notify.notify.Notify.get_user_list",
        lambda _self, users: [{"id": index, "username": username} for index, username in enumerate(users, 1)],
    )
    monkeypatch.setattr("apps.alerts.common.notify.notify.Notify.notify", fake_notify)
    response = template_client.post(
        f"/api/v1/alerts/api/notification_templates/{created.data['id']}/test_send/",
        {"channel_id": channel.id, "alert_id": alert.id},
        format="json",
    )
    assert response.status_code == 200, response.content
    assert captured["channel_id"] == channel.id
    assert captured["template_params"] == {"title": "短信试发标题"}
    assert captured["title"] == ""
    assert captured["content"] == ""

    bad_options = template_client.get("/api/v1/alerts/api/notification_templates/options/?channel_id=abc")
    assert bad_options.status_code == 400


@pytest.mark.django_db
def test_draft_sms_test_send_rejects_mismatched_parameter_table(template_client, monkeypatch, settings):
    settings.LICENSE_MGMT_ENABLED = False
    from apps.alerts.models.models import Alert

    channel = _sms_channel("短信甲", "aliyun", [{"name": "title"}, {"name": "level"}])
    alert = Alert.objects.create(
        alert_id="ALERT-SMS-DRAFT",
        level="2",
        title="草稿短信标题",
        content="正文不应进入短信",
        fingerprint="sms-draft-test-send",
        team=[1],
    )
    monkeypatch.setattr(
        "apps.alerts.common.notify.notify.Notify.get_user_list",
        lambda _self, users: [{"id": index, "username": username} for index, username in enumerate(users, 1)],
    )
    monkeypatch.setattr(
        "apps.alerts.common.notify.notify.Notify.notify",
        lambda _self: {"result": True},
    )
    response = template_client.post(
        "/api/v1/alerts/api/notification_templates/test_send/",
        {
            "scope": "single_alert",
            "channel_type": "sms",
            "channel_id": channel.id,
            "alert_id": alert.id,
            "receivers": ["admin"],
            "parameter_templates": {"mode": "named", "values": {"title": "{{ alert.title }}"}},
        },
        format="json",
    )
    assert response.status_code == 400
    assert "parameter_templates" in response.data
