from __future__ import annotations

import socket

from django.db import transaction

from apps.alerts.models.notification_template import NotificationTemplate, NotificationTemplateContent
from apps.alerts.utils.permission_scope import apply_team_scope_with_group_ids
from apps.core.models.maintainer_info import maintainer_kwargs
from apps.system_mgmt.models.channel import Channel, ChannelChoices

OPERATION_TEMPLATE_KEY_PREFIX = "alert_operation:"
MANAGED_NATS_SOURCES = {"opspilot", "workflow"}
ALERT_DETAIL_PATH = "/alarm/alarms?alert_id="
ALERT_DETAIL_GUIDE = "该链接由站点前缀加上告警 ID 拼接而成，主要变量是 {{ alert.alert_id }}。访问地址变化时只修改前缀。"
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "[::1]"}


def is_managed_nats_channel(channel: Channel) -> bool:
    return channel.channel_type == ChannelChoices.NATS and (channel.config or {}).get("source") in MANAGED_NATS_SOURCES


def is_supported_operation_channel(channel: Channel) -> bool:
    from apps.alerts.notification_templates.channel_format import DEDICATED_BODY, GENERIC_BODY, TEMPLATE_PARAMS, classify_channel

    return classify_channel(channel) in {DEDICATED_BODY, GENERIC_BODY, TEMPLATE_PARAMS}


def _legacy_default_content(channel_type: str) -> tuple[str, str]:
    subject = "【{{ notification.scene_name }}】【{{ alert.level }}】{{ alert.title }}"
    if channel_type == ChannelChoices.EMAIL:
        return subject, (
            "<h2>{{ notification.scene_name }}｜{{ alert.title }}</h2>\n"
            '<table style="width:100%;border-collapse:collapse">\n'
            "  <tr>\n"
            "    <td>告警级别</td>\n"
            "    <td><strong>{{ alert.level }}</strong></td>\n"
            "  </tr>\n"
            "  <tr>\n"
            "    <td>告警资源</td>\n"
            "    <td>{{ alert.resource_name }}（{{ alert.resource_type }}）</td>\n"
            "  </tr>\n"
            "  <tr>\n"
            "    <td>监控来源</td>\n"
            "    <td>{{ alert.source_name }} / {{ alert.item }}</td>\n"
            "  </tr>\n"
            "  <tr>\n"
            "    <td>发生时间</td>\n"
            "    <td>{{ alert.created_at }}</td>\n"
            "  </tr>\n"
            "  <tr>\n"
            "    <td>本次接收人</td>\n"
            "    <td>{{ notification.receiver_names }}</td>\n"
            "  </tr>\n"
            "</table>\n"
            "<p>\n"
            "  <strong>告警内容</strong><br>\n"
            "  {{ alert.content }}\n"
            "</p>\n"
            "<p>告警 ID：{{ alert.alert_id }}</p>"
        )
    if channel_type in {
        ChannelChoices.ENTERPRISE_WECHAT_BOT,
        ChannelChoices.DINGTALK_BOT,
        ChannelChoices.FEISHU_BOT,
    }:
        channel_subject = subject if channel_type != ChannelChoices.ENTERPRISE_WECHAT_BOT else ""
        return channel_subject, (
            "### {{ notification.scene_name }}｜{{ alert.title }}\n"
            "> **告警级别**：{{ alert.level }}\n"
            "> **告警资源**：{{ alert.resource_name }}（{{ alert.resource_type }}）\n"
            "> **监控来源**：{{ alert.source_name }} / {{ alert.item }}\n"
            "> **发生时间**：{{ alert.created_at }}\n\n"
            "**告警内容**\n{{ alert.content }}\n\n"
            "告警 ID：{{ alert.alert_id }}  \n"
            "本次接收人：{{ notification.receiver_names }}"
        )
    return "", (
        "[{{ notification.scene_name }}][{{ alert.level }}] {{ alert.title }}\n"
        "资源：{{ alert.resource_name }}（{{ alert.resource_type }}）\n"
        "来源：{{ alert.source_name }} / {{ alert.item }}\n"
        "内容：{{ alert.content }}\n"
        "时间：{{ alert.created_at }}\n"
        "告警 ID：{{ alert.alert_id }}\n"
        "接收人：{{ notification.receiver_names }}"
    )


def _usable_detail_host(host: str) -> bool:
    if not host or host.lower() in _LOOPBACK_HOSTS:
        return False
    return not any(char in host for char in " \t\r\n/\\@{}<>\"'")


def _request_detail_host(request) -> tuple[str, str]:
    raw = str(request.get_host() or "").strip()
    scheme = "https" if request.is_secure() else "http"
    if raw.startswith("["):
        end = raw.find("]")
        host = raw[: end + 1] if end > 0 else ""
    else:
        host = raw.split(":")[0]
    return host, scheme


def _detect_server_ip() -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.settimeout(0.2)
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return ""
    finally:
        sock.close()


def resolve_alert_detail_prefix(request=None) -> str:
    """内置模板里的详情链接前缀，只到站点根，路径在写入模板时再拼。"""
    host, scheme = _request_detail_host(request) if request is not None else ("", "http")
    if not _usable_detail_host(host):
        host = _detect_server_ip()
        scheme = "http"
    if not _usable_detail_host(host):
        host = "127.0.0.1"
    return f"{scheme}://{host}"


def _detail_example_block(prefix: str, *, html: bool) -> str:
    link = prefix + "{{ alert.alert_id }}"
    if html:
        return (
            '<p style="margin-top:12px;">告警详情：' + link + "</p>\n"
            '<p style="margin-top:4px;color:#6b7280;font-size:12px;">' + ALERT_DETAIL_GUIDE + "</p>"
        )
    return "告警详情：" + link + "\n" + ALERT_DETAIL_GUIDE


def _insert_detail_example(body: str, prefix: str, *, html: bool) -> str:
    block = _detail_example_block(prefix, html=html)
    marker = "请进入告警中心认领并处理该告警"
    index = body.find(marker)
    if index < 0:
        return body.rstrip() + "\n" + block + "\n"
    line_start = body.rfind("\n", 0, index)
    if line_start < 0:
        return block + "\n" + body
    return body[:line_start] + "\n" + block + body[line_start:]


def _operation_base_content(channel_type: str) -> tuple[str, str]:
    subject = "【{{ notification.scene_name }}】【待认领】【{{ alert.level }}】{{ alert.title }}"
    if channel_type == ChannelChoices.EMAIL:
        return (
            subject,
            """<div style="font-family:Arial,sans-serif;color:#1f2937;line-height:1.6;">
  <div style="padding:16px;background:#f5f7fa;border-radius:6px;">
    <div style="font-size:13px;color:#6b7280;">{{ notification.scene_name }} · 待认领</div>
    <h2 style="margin:4px 0 0;font-size:20px;">{{ alert.title }}</h2>
  </div>
  <p style="margin:16px 0;padding:12px;background:#fff7e6;border-left:4px solid #faad14;">
    {{ notification.action_summary }}
  </p>
  <h3 style="margin:16px 0 8px;">操作信息</h3>
  <table style="width:100%;border-collapse:collapse;">
    <tr>
      <td style="width:96px;padding:8px;border:1px solid #e5e7eb;">操作类型</td>
      <td style="padding:8px;border:1px solid #e5e7eb;">{{ notification.scene_name }}</td>
    </tr>
    <tr>
      <td style="padding:8px;border:1px solid #e5e7eb;">操作人</td>
      <td style="padding:8px;border:1px solid #e5e7eb;">{{ notification.actor_name }}</td>
    </tr>
    <tr>
      <td style="padding:8px;border:1px solid #e5e7eb;">当前处理人</td>
      <td style="padding:8px;border:1px solid #e5e7eb;">{{ notification.receiver_names }}</td>
    </tr>
    <tr>
      <td style="padding:8px;border:1px solid #e5e7eb;">操作时间</td>
      <td style="padding:8px;border:1px solid #e5e7eb;">{{ notification.action_time }}</td>
    </tr>
    <tr>
      <td style="padding:8px;border:1px solid #e5e7eb;">当前状态</td>
      <td style="padding:8px;border:1px solid #e5e7eb;"><strong>待响应</strong></td>
    </tr>
  </table>
  <h3 style="margin:16px 0 8px;">告警信息</h3>
  <table style="width:100%;border-collapse:collapse;">
    <tr>
      <td style="width:96px;padding:8px;border:1px solid #e5e7eb;">告警级别</td>
      <td style="padding:8px;border:1px solid #e5e7eb;"><strong style="color:{{ alert.level_color }};">{{ alert.level }}</strong></td>
    </tr>
    <tr>
      <td style="padding:8px;border:1px solid #e5e7eb;">告警资源</td>
      <td style="padding:8px;border:1px solid #e5e7eb;">{{ alert.resource_name }}（{{ alert.resource_type }}）</td>
    </tr>
    <tr>
      <td style="padding:8px;border:1px solid #e5e7eb;">监控来源</td>
      <td style="padding:8px;border:1px solid #e5e7eb;">{{ alert.source_name }} / {{ alert.item }}</td>
    </tr>
    <tr>
      <td style="padding:8px;border:1px solid #e5e7eb;">发生时间</td>
      <td style="padding:8px;border:1px solid #e5e7eb;">{{ alert.created_at }}</td>
    </tr>
  </table>
  <div style="margin-top:16px;padding:12px;background:#f9fafb;border-left:4px solid #9ca3af;">
    <strong>告警内容</strong><br>
    {{ alert.content }}
  </div>
  <p style="margin-top:12px;color:#6b7280;font-size:12px;">告警 ID：{{ alert.alert_id }}</p>
  <p style="margin-top:16px;"><strong>请进入告警中心认领并处理该告警。</strong></p>
</div>""",
        )
    if channel_type == ChannelChoices.ENTERPRISE_WECHAT_BOT:
        return (
            "",
            """### {{ notification.scene_name }}｜待认领｜<font color="{{ alert.wecom_color }}">{{ alert.level }}</font>

**{{ alert.title }}**

> {{ notification.action_summary }}

#### 操作信息

- **操作类型：** {{ notification.scene_name }}
- **操作人：** {{ notification.actor_name }}
- **当前处理人：** {{ notification.receiver_names }}
- **操作时间：** {{ notification.action_time }}
- **当前状态：** 待响应

#### 告警信息

- **告警资源：** {{ alert.resource_name }}（{{ alert.resource_type }}）
- **监控来源：** {{ alert.source_name }} / {{ alert.item }}
- **发生时间：** {{ alert.created_at }}

**告警内容**

> {{ alert.content }}

告警 ID：{{ alert.alert_id }}

**请进入告警中心认领并处理该告警。**""",
        )
    if channel_type in {ChannelChoices.DINGTALK_BOT, ChannelChoices.FEISHU_BOT}:
        body = """### {{ notification.scene_name }}｜待认领｜{{ alert.level }}

**{{ alert.title }}**

> {{ notification.action_summary }}

#### 操作信息

- **操作类型：** {{ notification.scene_name }}
- **操作人：** {{ notification.actor_name }}
- **当前处理人：** {{ notification.receiver_names }}
- **操作时间：** {{ notification.action_time }}
- **当前状态：** 待响应

#### 告警信息

- **告警资源：** {{ alert.resource_name }}（{{ alert.resource_type }}）
- **监控来源：** {{ alert.source_name }} / {{ alert.item }}
- **发生时间：** {{ alert.created_at }}

**告警内容**

> {{ alert.content }}

告警 ID：{{ alert.alert_id }}

**请进入告警中心认领并处理该告警。**"""
        if channel_type == ChannelChoices.FEISHU_BOT:
            body = body.replace(
                "｜{{ alert.level }}",
                "｜<font color='{{ alert.feishu_color }}'>{{ alert.level }}</font>",
                1,
            )
        return subject, body
    prefix = "[WeOps 告警操作通知]" if channel_type == ChannelChoices.NATS else "[告警操作通知]"
    return (
        "",
        f"""{prefix}
通知场景：{{{{ notification.scene_name }}}}
处理状态：待认领
告警级别：{{{{ alert.level }}}}
告警标题：{{{{ alert.title }}}}

{{{{ notification.action_summary }}}}

操作信息：
- 操作类型：{{{{ notification.scene_name }}}}
- 操作人：{{{{ notification.actor_name }}}}
- 当前处理人：{{{{ notification.receiver_names }}}}
- 操作时间：{{{{ notification.action_time }}}}
- 当前状态：待响应

告警信息：
- 告警资源：{{{{ alert.resource_name }}}}（{{{{ alert.resource_type }}}}）
- 监控来源：{{{{ alert.source_name }}}} / {{{{ alert.item }}}}
- 发生时间：{{{{ alert.created_at }}}}

告警内容：
{{{{ alert.content }}}}

告警 ID：{{{{ alert.alert_id }}}}

请进入告警中心认领并处理该告警。""",
    )


def _default_content(channel_type: str, origin: str = "") -> tuple[str, str]:
    subject, body = _operation_base_content(channel_type)
    if origin:
        body = _insert_detail_example(
            body,
            origin.rstrip("/") + ALERT_DETAIL_PATH,
            html=channel_type == ChannelChoices.EMAIL,
        )
    return subject, body


def _first_team_channel(team_id: int) -> Channel | None:
    queryset = apply_team_scope_with_group_ids(Channel.objects.all(), [team_id]).order_by("id")
    email = queryset.filter(channel_type=ChannelChoices.EMAIL).first()
    if email:
        return email
    for channel in queryset:
        if is_supported_operation_channel(channel):
            return channel
    return None


@transaction.atomic
def ensure_alert_operation_template(team_id: int, actor=None, request=None) -> NotificationTemplate:
    team_id = int(team_id)
    builtin_key = f"{OPERATION_TEMPLATE_KEY_PREFIX}{team_id}"
    channel = _first_team_channel(team_id)
    channel_type = channel.channel_type if channel else ChannelChoices.EMAIL
    actor_context = {
        "username": getattr(actor, "username", ""),
        "domain": getattr(actor, "domain", ""),
    }
    template, created = NotificationTemplate.objects.get_or_create(
        builtin_key=builtin_key,
        defaults={
            "name": "告警操作通知",
            "description": "用于人工分派和转派告警时通知新的处理人。",
            "team": [team_id],
            "scope": NotificationTemplate.SCOPE_ALERT_OPERATION,
            "channel_id": channel.id if channel else None,
            **maintainer_kwargs(actor_context),
        },
    )
    if created:
        from apps.alerts.notification_templates.channel_format import TEMPLATE_PARAMS, classify_channel, parameter_declaration, uses_channel_instance

        if channel and classify_channel(channel) == TEMPLATE_PARAMS:
            declaration = parameter_declaration(channel)
            if declaration["mode"] == "named":
                values = {name: "{{ alert.title }}" for name in declaration["names"]}
            else:
                values = ["{{ alert.title }}"] * declaration["count"]
            NotificationTemplateContent.objects.create(
                template=template,
                channel_type=channel_type,
                channel_id=channel.id,
                subject_template="",
                body_template="",
                parameter_templates={"mode": declaration["mode"], "values": values},
            )
        else:
            subject, body = _default_content(channel_type, resolve_alert_detail_prefix(request))
            NotificationTemplateContent.objects.create(
                template=template,
                channel_type=channel_type,
                channel_id=channel.id if channel and uses_channel_instance(channel) else None,
                subject_template=subject,
                body_template=body,
            )
        return template

    # 与页面编辑使用同一主表行锁，避免默认内容升级覆盖并发提交的用户内容。
    template = NotificationTemplate.objects.select_for_update().get(pk=template.pk)
    selected_channel = Channel.objects.filter(pk=template.channel_id).first() if template.channel_id else None
    content = template.contents.first()
    existing_channel_type = selected_channel.channel_type if selected_channel else getattr(content, "channel_type", channel_type)
    if content and content.channel_type == existing_channel_type:
        # 只覆盖仍等于系统默认正文的模板。用户改过前缀或正文后不再回写。
        candidates = (
            _legacy_default_content(existing_channel_type),
            _default_content(existing_channel_type),
        )
        desired_subject, desired_body = _default_content(existing_channel_type, resolve_alert_detail_prefix(request))
        for old_subject, old_body in candidates:
            if content.subject_template != old_subject or content.body_template != old_body:
                continue
            updated = NotificationTemplateContent.objects.filter(
                pk=content.pk,
                subject_template=old_subject,
                body_template=old_body,
            ).update(subject_template=desired_subject, body_template=desired_body)
            if updated:
                template.revision += 1
                template.save(update_fields=["revision", "updated_at"])
            break
    return template


def get_alert_operation_channel(alert) -> dict | None:
    for raw_team_id in getattr(alert, "team", None) or []:
        try:
            team_id = int(raw_team_id)
        except (TypeError, ValueError):
            continue
        template = ensure_alert_operation_template(team_id)
        if not template.channel_id:
            continue
        channel = Channel.objects.filter(pk=template.channel_id).first()
        if not channel or not is_supported_operation_channel(channel):
            continue
        channel_teams = {str(item) for item in (channel.team or [])}
        if str(team_id) not in channel_teams:
            continue
        from apps.alerts.notification_templates.binding import TemplateBindingError, content_for_channel

        try:
            content, _kind = content_for_channel(template, channel)
        except TemplateBindingError as exc:
            from apps.core.logger import alert_logger as logger

            logger.warning(
                "[AlertNotify] 操作模板渠道不可用: team_id=%s channel_id=%s template_id=%s failed_stage=%s error_type=%s",
                team_id,
                channel.id,
                template.id,
                "bind_operation_template",
                type(exc).__name__,
            )
            continue
        if not content:
            continue
        return {
            "id": channel.id,
            "name": channel.name,
            "channel_type": channel.channel_type,
            "notification_templates": {"default": template.id},
        }
    return None
