# flake8: noqa
import html
import re

from apps.core.logger import system_mgmt_logger as logger
from apps.core.utils.internal_event_auth import (
    TRUSTED_INTERNAL_EVENT_CALLERS,
    build_internal_event_payload,
    legacy_internal_event_auth_allowed,
    sign_internal_event,
    verify_internal_event,
)
from apps.system_mgmt.models.im_notification_channel import IMNotificationChannel
from apps.system_mgmt.services.cloud_notify.config import masked_config
from apps.system_mgmt.services.cloud_notify.delivery import send_cloud_notification
from apps.system_mgmt.services.group_channel_mention import mentions_for_group_channel
from apps.system_mgmt.services.im_notification_service import send_im_notification
from apps.system_mgmt.services.notification_channel_pack import public_channel_config, send_loaded_notification_channel
from apps.system_mgmt.utils.channel_utils import send_wecom_workflow_file
from apps.system_mgmt.utils.group_utils import GroupUtils
from apps.system_mgmt.utils.i18n import OPSPILOT_NATS_DESCRIPTION_MARKER, localized_channel_description, system_mgmt_message

from .common import *  # noqa: F401,F403
from .users import _actor_scope_response

try:
    from apps.system_mgmt.enterprise import nats_notifications
except (ImportError, ModuleNotFoundError):
    nats_notifications = None


@nats_client.register
def get_channel_detail(channel_id, locale=None):
    channel_obj = Channel.objects.filter(id=channel_id).first()
    if not channel_obj:
        return {"result": False, "message": system_mgmt_message(locale, "error.channel_id_not_found")}
    return_data = {
        "name": channel_obj.name,
        "description": localized_channel_description(channel_obj.description, locale),
        "config": masked_config(channel_obj)
        if channel_obj.channel_type in {ChannelChoices.SMS, ChannelChoices.VOICE}
        else public_channel_config(channel_obj),
        "team": channel_obj.team,
        "channel_type": channel_obj.channel_type,
    }
    return {"result": True, "data": return_data}


def _supports_notify_person(config):
    return isinstance(config, dict) and config.get("supports_notify_person") is True


@nats_client.register
def search_channel_list(channel_type="", teams=None, include_children=False, channel_method=""):
    """
    :param channel_type: str， 目前只有email、enterprise_wechat_bot
    :param teams: list, [1,2,3]
    :param include_children: bool , True、False
    :param channel_method: 可选，仅返回 config.method_name 匹配的通道
    """
    # 空 teams 直接返回空数据
    if not teams:
        return {"result": True, "data": []}

    if include_children:
        teams = GroupUtils.get_group_with_descendants(teams)
        if not teams:
            return {"result": True, "data": []}

    # 构建 teams 筛选条件：team 字段与 teams 有交集
    channels = Channel.objects.all()
    if channel_type:
        channels = channels.filter(channel_type=channel_type)
    if channel_method:
        channels = channels.filter(config__method_name=channel_method)

    # 使用 Q 对象构建 OR 条件
    if teams:
        team_filter = Q(team__contains=teams[0])
        for team_id in teams[1:]:
            team_filter |= Q(team__contains=team_id)
        channels = channels.filter(team_filter)

    data = []
    for channel in channels:
        item = {
            "id": channel.id,
            "name": channel.name,
            "channel_type": channel.channel_type,
            "description": localized_channel_description(channel.description),
        }
        if channel.channel_type == ChannelChoices.NATS:
            item["supports_notify_person"] = _supports_notify_person(channel.config)
        data.append(item)
    return {"result": True, "data": data}


@nats_client.register
def search_channel_list_scoped(
    actor_context,
    channel_type="",
    teams=None,
    include_children=False,
    channel_method="",
):
    """
    在调用方授权范围内查询通知通道列表。

    :param actor_context: 调用方上下文，包含 username、domain、current_team、is_superuser 等字段
    :param channel_type: 可选，通道类型过滤条件
    :param teams: 可选，待查询的组织 ID 列表；最终会与调用方授权范围取交集
    :param include_children: 是否包含当前组织下的已授权子组织
    :param channel_method: 可选，仅返回 config.method_name 匹配的通道
    :return: 标准 NATS 返回结构，data 为通知通道列表
    """
    user_obj, authorized_groups, error_response = _actor_scope_response(actor_context, include_children=include_children)
    if error_response is not None:
        return error_response
    if not user_obj or not authorized_groups:
        return {"result": True, "data": []}

    if teams:
        normalized_teams = []
        for team in teams:
            try:
                normalized_teams.append(int(team))
            except (TypeError, ValueError):
                continue
        teams = [team for team in normalized_teams if team in authorized_groups]
    else:
        teams = authorized_groups

    return search_channel_list(
        channel_type=channel_type,
        teams=teams,
        include_children=False,
        channel_method=channel_method,
    )


def _resolve_message_receivers(receivers):
    if not receivers:
        return None

    if all(isinstance(r, int) or (isinstance(r, str) and r.isdigit()) for r in receivers):
        return User.objects.filter(id__in=[int(r) for r in receivers])

    if all(isinstance(r, str) and r.strip() and not r.isdigit() for r in receivers):
        return User.objects.filter(username__in=[receiver.strip() for receiver in receivers])

    return None


def _normalize_nats_content(content):
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except (json.JSONDecodeError, TypeError):
            return None, {"result": False, "message": "NATS content is not valid JSON"}

    if not isinstance(content, dict):
        return None, {"result": False, "message": "NATS content must be a dict"}

    message = content.get("message")
    if not isinstance(message, str) or not message.strip():
        return None, {"result": False, "message": "NATS content.message must be a non-empty string"}

    team = content.get("team")
    # team 现在只允许单个组织 ID；兼容历史的单元素列表写法
    if isinstance(team, (list, tuple)):
        if len(team) != 1:
            return None, {"result": False, "message": "NATS content.team must be a single team id"}
        team = team[0]
    team_value = str(team).strip()
    if not team_value or not team_value.isdigit():
        return None, {"result": False, "message": "NATS content.team must be a single integer team id"}
    normalized_team = int(team_value)

    user_ids = content.get("user_ids")
    if not isinstance(user_ids, list):
        return None, {"result": False, "message": "NATS content.user_ids must be a list"}

    normalized_user_ids = []
    for user_id in user_ids:
        if user_id is None:
            continue
        normalized_user_id = str(user_id).strip()
        if normalized_user_id:
            normalized_user_ids.append(normalized_user_id)

    normalized = {
        "message": message.strip(),
        "team": normalized_team,
        "user_ids": normalized_user_ids,
    }
    for field in ("event_id", "occurred_at", "producer", "object_id", "scene"):
        value = content.get(field)
        if value is not None:
            normalized[field] = str(value).strip()
    return normalized, None


RAW_PASSTHROUGH_NATS_METHODS = {"receive_alert_events"}

ALERT_EVENT_COPY_METHOD = "receive_alert_events"
SYSTEM_USER_CHANNEL_TYPES = {
    ChannelChoices.EMAIL,
    ChannelChoices.ENTERPRISE_WECHAT,
    ChannelChoices.SMS,
    ChannelChoices.VOICE,
}
# 这些渠道由 webhook 决定投递目标。接收人只用于在正文后追加 @，可以留空。
OPTIONAL_RECIPIENT_CHANNEL_TYPES = {
    ChannelChoices.ENTERPRISE_WECHAT_BOT,
    ChannelChoices.FEISHU_BOT,
    ChannelChoices.DINGTALK_BOT,
    ChannelChoices.TEAMS_BOT,
    ChannelChoices.CUSTOM_WEBHOOK,
}
RICH_TEXT_CHANNEL_TYPES = {
    ChannelChoices.ENTERPRISE_WECHAT_BOT,
    ChannelChoices.FEISHU_BOT,
    ChannelChoices.DINGTALK_BOT,
}
MAX_NOTIFICATION_RECIPIENTS = 100
MAX_NOTIFICATION_RECIPIENT_LENGTH = 150
MAX_NOTIFICATION_TITLE_LENGTH = 512
MAX_NOTIFICATION_BODY_LENGTH = 20_000


def _notification_channel_capabilities(channel):
    is_alert_event_copy = channel.channel_type == ChannelChoices.NATS and (channel.config or {}).get("method_name") == ALERT_EVENT_COPY_METHOD
    if is_alert_event_copy:
        delivery_mode = "alert_event_copy"
        recipient_mode = "none"
    else:
        delivery_mode = "message"
        recipient_mode = "system_user" if channel.channel_type in SYSTEM_USER_CHANNEL_TYPES else "free_text"
    return {
        "id": channel.id,
        "name": channel.name,
        "channel_type": channel.channel_type,
        "description": localized_channel_description(channel.description),
        "delivery_mode": delivery_mode,
        "recipient_mode": recipient_mode,
        "availability": "available",
    }


def _channel_has_organization(channel, organization_ids):
    return _channel_delivery_organization(channel, organization_ids) is not None


def _channel_delivery_organization(channel, organization_ids):
    """返回渠道与事件共同归属的确定性组织，避免多组织事件投递到错误 team。"""
    shared = _channel_delivery_organizations(channel, organization_ids)
    return shared[0] if shared else None


def _channel_delivery_organizations(channel, organization_ids):
    """返回消息声明范围与渠道授权范围的有序交集。"""
    try:
        allowed = {int(value) for value in channel.team or []}
        requested = {int(value) for value in organization_ids or []}
    except (TypeError, ValueError):
        return []
    return sorted(allowed.intersection(requested))


@nats_client.register
def list_notification_channels_scoped(actor_context, teams=None, include_children=False):
    """返回调用方组织范围内可用的公开通知能力，不暴露渠道私有配置。"""
    user_obj, authorized_groups, error_response = _actor_scope_response(actor_context, include_children=include_children)
    if error_response is not None:
        return error_response
    if not user_obj or not authorized_groups:
        return {"result": True, "data": []}
    if teams:
        try:
            requested = {int(value) for value in teams}
        except (TypeError, ValueError):
            requested = set()
        authorized_groups = [group_id for group_id in authorized_groups if group_id in requested]
    if not authorized_groups:
        return {"result": True, "data": []}
    channels = [channel for channel in Channel.objects.order_by("id") if _channel_has_organization(channel, authorized_groups)]
    return {
        "result": True,
        "data": [_notification_channel_capabilities(channel) for channel in channels],
    }


@nats_client.register
def search_notification_recipients_scoped(
    actor_context,
    teams=None,
    include_children=False,
    search="",
    limit=100,
    recipient_ids=None,
):
    """返回通知配置可引用的组织内系统用户稳定 ID，不暴露用户敏感字段。"""
    user_obj, authorized_groups, error_response = _actor_scope_response(actor_context, include_children=include_children)
    if error_response is not None:
        return error_response
    if not user_obj or not authorized_groups:
        return {"result": True, "data": []}
    try:
        requested = {int(value) for value in teams} if teams else set(authorized_groups)
        bounded_limit = min(max(int(limit), 1), 100)
        requested_recipient_ids = None
        if recipient_ids is not None:
            if not isinstance(recipient_ids, list) or not 1 <= len(recipient_ids) <= 100:
                raise ValueError
            requested_recipient_ids = {int(value) for value in recipient_ids}
            if len(requested_recipient_ids) != len(recipient_ids) or any(value <= 0 for value in requested_recipient_ids):
                raise ValueError
    except (TypeError, ValueError):
        return _notification_failure("invalid_payload", "接收人查询参数无效。")
    scoped_groups = set(authorized_groups).intersection(requested)
    if not scoped_groups:
        return {"result": True, "data": []}
    needle = str(search or "").strip().casefold()[:100]
    users = User.objects.order_by("id")
    if requested_recipient_ids is not None:
        users = users.filter(id__in=requested_recipient_ids)
    result = []
    for user in users.only("id", "username", "display_name", "group_list"):
        group_ids = set()
        for value in user.group_list or []:
            try:
                group_ids.add(int(value.get("id") if isinstance(value, dict) else value))
            except (TypeError, ValueError):
                continue
        if not group_ids.intersection(scoped_groups):
            continue
        if needle and needle not in user.username.casefold() and needle not in (user.display_name or "").casefold():
            continue
        result.append({"id": user.id, "username": user.username, "display_name": user.display_name})
        if len(result) >= bounded_limit:
            break
    return {"result": True, "data": result}


def _notification_failure(code, message, *, retryable=False):
    return {
        "result": False,
        "code": code,
        "retryable": retryable,
        "message": message,
    }


def _internal_auth_failure():
    return _notification_failure(
        "internal_auth_required",
        "内部告警事件认证失败。",
        retryable=False,
    )


def _accept_internal_request(scope, payload, internal_auth, *, caller):
    if verify_internal_event(scope, payload, internal_auth, caller=caller):
        return True
    if internal_auth is None and legacy_internal_event_auth_allowed():
        logger.warning("内部告警事件使用 legacy 无签名路径: scope=%s", scope)
        return True
    return False


def _alert_event_organizations(content):
    if not isinstance(content, dict):
        return []
    organizations = []
    for event in content.get("events") or []:
        if isinstance(event, dict) and "organizations" in event:
            value = event.get("organizations")
            if not isinstance(value, list):
                return None
            try:
                organizations.extend(int(organization) for organization in value)
            except (TypeError, ValueError):
                return None
    return organizations


@nats_client.register
def probe_notification_channel(channel_id, capability_only=False):
    """探测内部通知 responder；普通外部渠道只校验公开能力是否仍存在。"""
    channel = Channel.objects.filter(id=channel_id).first()
    if channel is None:
        return _notification_failure("channel_not_found", "通知渠道不存在。")
    capability = _notification_channel_capabilities(channel)
    if capability_only:
        return {
            "result": True,
            "code": "available",
            "retryable": False,
            "message": "success",
            "delivery_mode": capability["delivery_mode"],
        }
    if capability["delivery_mode"] != "alert_event_copy":
        return {
            "result": True,
            "code": "available",
            "retryable": False,
            "message": "success",
            "delivery_mode": capability["delivery_mode"],
        }

    response = send_nats_message(channel, {"health_probe": True}, timeout_override=2)
    if isinstance(response, dict) and response.get("result") is True:
        return {
            "result": True,
            "code": "available",
            "retryable": False,
            "message": "success",
            "delivery_mode": capability["delivery_mode"],
        }
    return _notification_failure(
        "responder_unavailable",
        "通知 responder 暂不可用。",
        retryable=True,
    )


def _validate_notification_recipients(recipient_mode, recipients, *, allow_empty=False):
    if not isinstance(recipients, list) or len(recipients) > MAX_NOTIFICATION_RECIPIENTS:
        return None
    normalized = []
    for recipient in recipients:
        value = str(recipient).strip()
        if not value or len(value) > MAX_NOTIFICATION_RECIPIENT_LENGTH:
            return None
        normalized.append(value)
    if recipient_mode == "none":
        return [] if not normalized else None
    if not normalized:
        return [] if allow_empty else None
    if recipient_mode == "system_user" and not all(value.isdigit() for value in normalized):
        return None
    return normalized


def _escape_notification_rich_text(value):
    """把外部命名字段作为纯文本嵌入 HTML/Markdown 渠道。"""
    escaped = html.escape(value, quote=True)
    return re.sub(r"([\\`*{}\[\]()#+\-.!|>~_])", r"\\\1", escaped)


def _workflow_wecom_markdown(value):
    """保留企微排版；正文中的标签、提及和命名链接只作文本，真实提及由渠道追加。"""
    value = re.sub(r"&(?=#|[a-zA-Z][a-zA-Z0-9]*;)", "&amp;", value)
    value = re.sub(r"<(?=[a-zA-Z/!?@])", "&lt;", value)
    return re.sub(r"([\\\[\]])", r"\\\1", value)


def _append_workflow_links(content, links, channel_type):
    lines = ["附件下载（24 小时内有效）："]
    for link in links:
        filename = " ".join(link["filename"].splitlines())
        url = link["url"]
        if channel_type == ChannelChoices.EMAIL:
            lines.append(f'<a href="{html.escape(url, quote=True)}">{html.escape(filename)}</a>')
        elif channel_type in RICH_TEXT_CHANNEL_TYPES:
            label = _workflow_wecom_markdown(filename)
            lines.append(f"[{label}]({url})")
        else:
            lines.append(f"{filename}：{url}")
    separator = "<br>\n" if channel_type == ChannelChoices.EMAIL else "\n"
    return separator.join([content, *lines])


def _deliver_wecom_workflow_files(channel, links, execution_id, team):
    from apps.workflow.services.artifacts import NotificationFileSizeError, read_notification_artifact

    results = []
    deadline = time.monotonic() + 120
    for link in links:
        result = {"id": link["id"], "filename": link["filename"]}
        reason = "time_budget_exhausted"
        if time.monotonic() < deadline:
            try:
                filename, data = read_notification_artifact(
                    artifact_id=link["id"], execution_id=execution_id, team=team, min_bytes=6, max_bytes=20 * 1024 * 1024
                )
                if time.monotonic() < deadline:
                    reason = send_wecom_workflow_file(channel, filename, data)
            except NotificationFileSizeError:
                reason = "file_size_unsupported"
            except Exception:
                # 正文及下载链接已送达。记录逐文件结果，继续处理下一件附件。
                reason = "file_unavailable"
        result["status"] = "link_only" if reason else "sent"
        if reason:
            result["reason"] = reason
        results.append(result)
    return results


@nats_client.register
def dispatch_notification(
    delivery_key,
    channel_id,
    organization_ids,
    recipients,
    title,
    body,
    event_payload,
    required_delivery_mode="",
    producer="lite-apm",
    ack_mode="",
    ack_token="",
    internal_auth=None,
):
    """按公开渠道能力投递一次通知，并返回稳定、可判定重试的结果。"""
    if not isinstance(delivery_key, str) or not delivery_key.strip() or len(delivery_key) > 384:
        return _notification_failure("invalid_payload", "投递键无效。")
    channel = Channel.objects.filter(id=channel_id).first()
    if channel is None:
        return _notification_failure("channel_not_found", "通知渠道不存在。")
    delivery_organization = _channel_delivery_organization(channel, organization_ids)
    if delivery_organization is None:
        return _notification_failure("channel_forbidden", "通知渠道不属于事件组织范围。")
    capability = _notification_channel_capabilities(channel)
    request_payload = build_internal_event_payload("system_mgmt.dispatch_notification", locals())
    if capability["delivery_mode"] == "alert_event_copy" and not _accept_internal_request(
        "system_mgmt.dispatch_notification",
        request_payload,
        internal_auth,
        caller=producer,
    ):
        return _internal_auth_failure()
    if required_delivery_mode and capability["delivery_mode"] != required_delivery_mode:
        return {
            "result": True,
            "code": "not_applicable",
            "retryable": False,
            "message": "channel delivery mode does not match",
        }
    normalized_recipients = _validate_notification_recipients(
        capability["recipient_mode"],
        recipients,
        allow_empty=channel.channel_type in OPTIONAL_RECIPIENT_CHANNEL_TYPES,
    )
    if normalized_recipients is None:
        return _notification_failure("invalid_recipients", "通知接收人不符合渠道能力。")
    if capability["recipient_mode"] == "system_user":
        requested_user_ids = {int(value) for value in normalized_recipients}
        if User.objects.filter(id__in=requested_user_ids).count() != len(requested_user_ids):
            return _notification_failure("invalid_recipients", "通知接收人不存在或已失效。")
    if (
        not isinstance(title, str)
        or len(title) > MAX_NOTIFICATION_TITLE_LENGTH
        or not isinstance(body, str)
        or not body.strip()
        or len(body) > MAX_NOTIFICATION_BODY_LENGTH
        or not isinstance(event_payload, dict)
    ):
        return _notification_failure("invalid_payload", "通知内容无效。")

    workflow_signed = producer == "workflow" and verify_internal_event(
        "system_mgmt.dispatch_notification", request_payload, internal_auth, caller="workflow"
    )
    links = event_payload.get("artifact_links", []) if producer == "workflow" else []
    if links:
        if not workflow_signed:
            return _internal_auth_failure()
        if channel.channel_type not in (RICH_TEXT_CHANNEL_TYPES | {ChannelChoices.EMAIL, ChannelChoices.CUSTOM_WEBHOOK, ChannelChoices.TEAMS_BOT}):
            return _notification_failure("invalid_payload", "该渠道不支持附件下载链接。")

    if capability["delivery_mode"] == "alert_event_copy":
        producer = producer if producer in TRUSTED_INTERNAL_EVENT_CALLERS else "lite-apm"
        bounded_event_payload = dict(event_payload)
        # 不能把调用方消息体中的 organizations 原样提升为 receiver 的可信归属；
        # 仅透传渠道自身授权范围内的交集，兼容合法多组织渠道。
        bounded_event_payload["organizations"] = _channel_delivery_organizations(channel, organization_ids)
        content = {
            "source_id": "nats",
            "pusher": producer,
            "events": [bounded_event_payload],
        }
        if ack_mode == "per_event_v1":
            content["ack_mode"] = ack_mode
            content["ack_token"] = ack_token
        send_title = ""
        send_recipients = []
    elif channel.channel_type == ChannelChoices.NATS:
        content = {
            "message": body.strip(),
            "team": delivery_organization,
            "user_ids": normalized_recipients,
        }
        send_title = title
        send_recipients = normalized_recipients
    elif channel.channel_type == ChannelChoices.EMAIL:
        # 邮件 MIME 为 HTML：只做 HTML 转义，不用 Markdown 反斜杠转义（否则会破坏 URL 中的 _）。
        content = html.escape(body.strip(), quote=False).replace("\n", "<br>\n")
        report_link = event_payload.get("report_link") if isinstance(event_payload, dict) else None
        if isinstance(report_link, str) and report_link.startswith(("http://", "https://")):
            href = html.escape(report_link, quote=True)
            content = f'{content}<br>报告下载（24 小时内有效）：<a href="{href}">下载报告</a>'
        send_title = html.escape(title, quote=False)
        send_recipients = normalized_recipients
    elif channel.channel_type in RICH_TEXT_CHANNEL_TYPES:
        if channel.channel_type == ChannelChoices.ENTERPRISE_WECHAT_BOT and workflow_signed:
            content = _workflow_wecom_markdown(body.strip())
        else:
            content = _escape_notification_rich_text(body.strip())
        send_title = _escape_notification_rich_text(title)
        send_recipients = normalized_recipients
    else:
        content = body.strip()
        send_title = title
        send_recipients = normalized_recipients

    if links:
        content = _append_workflow_links(content, links, channel.channel_type)
        if len(content) > MAX_NOTIFICATION_BODY_LENGTH:
            return _notification_failure("invalid_payload", "通知标题或正文超出限额")

    try:
        send_kwargs = {}
        if capability["delivery_mode"] == "alert_event_copy":
            send_request_payload = build_internal_event_payload(
                "system_mgmt.send_msg_with_channel",
                {
                    "channel_id": channel.id,
                    "title": send_title,
                    "content": content,
                    "receivers": send_recipients,
                    "attachments": None,
                },
            )
            send_kwargs["internal_auth"] = sign_internal_event(
                "system_mgmt.send_msg_with_channel",
                send_request_payload,
                caller=producer,
            )
        response = send_msg_with_channel(
            channel.id,
            send_title,
            content,
            send_recipients,
            **send_kwargs,
        )
    except Exception:
        logger.exception("Public notification dispatch failed")
        return _notification_failure(
            "provider_unavailable",
            system_mgmt_message(None, "error.notification_provider_unavailable"),
            retryable=True,
        )
    if not isinstance(response, dict):
        return _notification_failure(
            "invalid_provider_response",
            system_mgmt_message(None, "error.notification_invalid_provider_response"),
            retryable=True,
        )
    if links and channel.channel_type == ChannelChoices.ENTERPRISE_WECHAT_BOT and response.get("result") is not False:
        if response.get("errcode") != 0 and response.get("result") is not True:
            return _notification_failure("delivery_failed", "企微机器人未接受通知正文。")
    if response.get("result") is False:
        if capability["delivery_mode"] == "alert_event_copy" and ack_mode == "per_event_v1":
            event_results = (response.get("data") or {}).get("event_results") or []
            if event_results:
                return {
                    "result": False,
                    "code": str(response.get("code") or "alert_copy_partial"),
                    "retryable": any(bool(item.get("retryable", True)) for item in event_results if isinstance(item, dict)),
                    "message": str(response.get("message") or system_mgmt_message(None, "error.alert_copy_partial_accepted"))[:512],
                    "data": {"event_results": event_results},
                }
        return _notification_failure(
            str(response.get("code") or "delivery_failed"),
            str(response.get("message") or system_mgmt_message(None, "error.notification_delivery_failed"))[:512],
            retryable=bool(response.get("retryable", True)),
        )
    if capability["delivery_mode"] == "alert_event_copy":
        ingestion = (response.get("data") or {}).get("ingestion") or {}
        if ingestion and (
            int(ingestion.get("errored", 0) or 0) > 0 or int(ingestion.get("accepted", 0) or 0) + int(ingestion.get("skipped", 0) or 0) < 1
        ):
            return _notification_failure(
                "alert_copy_rejected",
                system_mgmt_message(None, "error.alert_copy_rejected"),
                retryable=True,
            )
    result = {"result": True, "code": "delivered", "retryable": False, "message": "success"}
    if links and channel.channel_type == ChannelChoices.ENTERPRISE_WECHAT_BOT:
        files = _deliver_wecom_workflow_files(channel, links, event_payload["execution_id"], delivery_organization)
        sent_count = sum(file["status"] == "sent" for file in files)
        result["data"] = {"files": files, "files_sent": sent_count, "files_link_only": len(files) - sent_count}
        if sent_count < len(files):
            result.update(code="delivered_with_file_fallback", message="正文与下载链接已投递，部分附件仅可通过链接下载。")
    if capability["delivery_mode"] == "alert_event_copy":
        event_results = (response.get("data") or {}).get("event_results") or []
        if event_results:
            result["data"] = {"event_results": event_results}
    return result


def _with_group_mention(content, mention_text, separator):
    if not mention_text or not isinstance(content, str):
        return content
    return f"{content}{separator}{mention_text}"


@nats_client.register
def send_msg_with_channel(
    channel_id,
    title,
    content,
    receivers,
    attachments=None,
    internal_auth=None,
    append_receivers=True,
    channel_type=None,
    template_params=None,
):
    """
    通过指定通道发送消息
    :param channel_id: 通道ID
    :param title: 邮件主题（企微机器人传空字符串即可）
    :param content: 正文内容
    :param receivers: 用户ID列表 [1, 2, 3, 4] 或用户名列表 ["user1", "user2"]
    :param attachments: 附件列表（仅email通道支持），格式为:
        [{"filename": "文件名.pdf", "content": "base64编码的文件内容"}, ...]
        注意: 附件内容必须是base64编码的字符串，因为NATS使用JSON序列化传输
    :param channel_type: 可选，用于区分 Channel 与 IMNotificationChannel 的同号主键
    """
    if channel_type == IMNotificationChannel.CHANNEL_TYPE:
        return send_im_notification(channel_id, title, content, receivers)
    channel_obj = Channel.objects.select_related("account_association", "account_association__integration_instance").filter(id=channel_id).first()
    if not channel_obj:
        return {"result": False, "message": "Channel not found"}
    if channel_type and channel_obj.channel_type != channel_type:
        return {"result": False, "message": "Channel type mismatch"}
    method_name = (channel_obj.config or {}).get("method_name")
    if channel_obj.channel_type == ChannelChoices.NATS and method_name in RAW_PASSTHROUGH_NATS_METHODS:
        if not isinstance(content, dict) or not isinstance(content.get("pusher"), str) or not content["pusher"]:
            return _notification_failure("invalid_payload", "告警事件内容无效。")
        organizations = _alert_event_organizations(content)
        trusted_caller = content["pusher"] in TRUSTED_INTERNAL_EVENT_CALLERS
        if trusted_caller:
            if organizations is None or (organizations and _channel_delivery_organizations(channel_obj, organizations) != sorted(set(organizations))):
                return _notification_failure("channel_forbidden", "告警事件组织不属于通知渠道范围。")
        request_payload = build_internal_event_payload("system_mgmt.send_msg_with_channel", locals())
        if (
            organizations
            and trusted_caller
            and not _accept_internal_request("system_mgmt.send_msg_with_channel", request_payload, internal_auth, caller=content.get("pusher"))
        ):
            return _internal_auth_failure()
    # 兼容用户ID列表和用户名列表两种情况
    user_list = _resolve_message_receivers(receivers)
    if channel_obj.channel_type == ChannelChoices.EMAIL:
        # 邮件发送需要校验收件人是否存在
        if not user_list or not user_list.exists():
            return {"result": False, "message": "No valid recipients found"}
        return send_email(channel_obj, title, content, user_list, attachments)
    elif channel_obj.channel_type == ChannelChoices.ENTERPRISE_WECHAT:
        if not user_list or not user_list.exists():
            return {"result": False, "message": "No valid recipients found"}
        return send_wechat(channel_obj, content, user_list)
    elif channel_obj.channel_type == ChannelChoices.ENTERPRISE_WECHAT_BOT:
        mention_text, _at_user_ids, _at_mobiles = mentions_for_group_channel(channel_obj, receivers if append_receivers else None)
        return send_by_wecom_bot(channel_obj, _with_group_mention(content, mention_text, "\n"), [])
    elif channel_obj.channel_type == ChannelChoices.FEISHU_BOT:
        mention_text, _at_user_ids, _at_mobiles = mentions_for_group_channel(channel_obj, receivers if append_receivers else None)
        return send_by_feishu_bot(channel_obj, title, _with_group_mention(content, mention_text, "\n"), [])
    elif channel_obj.channel_type == ChannelChoices.DINGTALK_BOT:
        mention_text, at_user_ids, at_mobiles = mentions_for_group_channel(channel_obj, receivers if append_receivers else None)
        return send_by_dingtalk_bot(
            channel_obj,
            title,
            _with_group_mention(content, mention_text, "<br>"),
            [],
            at_user_ids=at_user_ids,
            at_mobiles=at_mobiles,
        )
    elif channel_obj.channel_type in {ChannelChoices.SMS, ChannelChoices.VOICE}:
        return send_cloud_notification(channel_obj, title, content, receivers, template_params=template_params)
    elif channel_obj.channel_type == ChannelChoices.TEAMS_BOT:
        mention_text, mention_targets, _at_mobiles = mentions_for_group_channel(channel_obj, receivers if append_receivers else None)
        return send_by_teams_bot(
            channel_obj,
            title,
            _with_group_mention(content, mention_text, "\n"),
            mention_targets=mention_targets,
        )
    elif channel_obj.channel_type == ChannelChoices.CUSTOM_WEBHOOK:
        return send_by_custom_webhook(channel_obj, content, receivers if append_receivers else [])
    elif channel_obj.channel_type == ChannelChoices.NATS:
        if nats_notifications is not None and nats_notifications.handles_config(channel_obj.config or {}):
            return send_nats_message(channel_obj, content, title=title)
        # NATS 通道：content 作为 kwargs 传递给目标服务
        if method_name in RAW_PASSTHROUGH_NATS_METHODS:
            # 内部直推通道（如告警中心）：原样透传 content，跳过 IM 触发的字段规范化。
            signed_content = dict(content)
            if signed_content.get("pusher") in TRUSTED_INTERNAL_EVENT_CALLERS:
                signed_content["internal_auth"] = sign_internal_event(
                    "alerts.receive_alert_events",
                    signed_content,
                    caller=signed_content["pusher"],
                )
            return send_nats_message(channel_obj, signed_content)
        normalized, error = _normalize_nats_content(content)
        if error:
            return error
        return send_nats_message(channel_obj, normalized)
    return send_loaded_notification_channel(channel_obj, title, content, receivers, template_params=template_params)


OPSPILOT_CHANNEL_SOURCE = "opspilot"


OPSPILOT_NATS_NAMESPACE = os.getenv("NATS_NAMESPACE", "bklite")


OPSPILOT_NATS_METHOD = "trigger_workflow_by_nats"


WORKFLOW_CHANNEL_SOURCE = "workflow"


WORKFLOW_NATS_METHOD = "trigger_orchestration_workflow_by_nats"


def _list_opspilot_nats_channels(bot_id):
    """返回某个 bot 名下、由 OpsPilot 托管的 NATS 通道（DB 无关，Python 侧过滤 config）。"""
    channels = Channel.objects.filter(channel_type=ChannelChoices.NATS)
    result = []
    for channel in channels:
        config = channel.config or {}
        if config.get("source") == OPSPILOT_CHANNEL_SOURCE and str(config.get("bot_id")) == str(bot_id):
            result.append(channel)
    return result


@nats_client.register
def sync_opspilot_nats_channels(bot_id, bot_name, team, nodes, timeout=60):
    """对账 OpsPilot 某个 bot 的 NATS 触发节点对应的通道（增/改/删）。

    :param bot_id: Bot ID
    :param bot_name: Bot 名称（用于拼通道名）
    :param team: 通道归属组织 ID 列表
    :param nodes: [{"node_id": "xxx", "name": "节点label"}, ...]
    :param timeout: NATS 请求超时（秒）
    """
    try:
        bot_id = int(bot_id)
    except (TypeError, ValueError):
        return {"result": False, "message": "bot_id must be an integer"}

    team = team or []
    nodes = nodes or []
    description = OPSPILOT_NATS_DESCRIPTION_MARKER

    existing_by_node = {(ch.config or {}).get("node_id"): ch for ch in _list_opspilot_nats_channels(bot_id)}

    incoming_node_ids = set()
    created = updated = 0
    for node in nodes:
        node_id = str((node or {}).get("node_id") or "").strip()
        if not node_id:
            continue
        incoming_node_ids.add(node_id)
        label = str((node or {}).get("name") or node_id).strip()
        # 通道名：BOT名 - 节点名；Channel.name 上限 100
        name = f"{bot_name} - {label}"[:100]
        config = {
            "namespace": OPSPILOT_NATS_NAMESPACE,
            "method_name": OPSPILOT_NATS_METHOD,
            "bot_id": bot_id,
            "node_id": node_id,
            "timeout": timeout,
            "source": OPSPILOT_CHANNEL_SOURCE,
        }
        channel = existing_by_node.get(node_id)
        if channel:
            channel.name = name
            channel.config = config
            channel.team = team
            channel.description = description
            channel.save()
            updated += 1
        else:
            Channel.objects.create(
                name=name,
                channel_type=ChannelChoices.NATS,
                config=config,
                team=team,
                description=description,
            )
            created += 1

    # 对账删除：flow_json 里已不存在的旧节点对应的通道
    deleted = 0
    for node_id, channel in existing_by_node.items():
        if node_id not in incoming_node_ids:
            channel.delete()
            deleted += 1

    return {"result": True, "data": {"created": created, "updated": updated, "deleted": deleted}}


@nats_client.register
def delete_opspilot_nats_channels(bot_id):
    """删除某个 bot 名下所有 OpsPilot 托管的 NATS 通道（bot 删除时清理）。"""
    try:
        bot_id = int(bot_id)
    except (TypeError, ValueError):
        return {"result": False, "message": "bot_id must be an integer"}

    deleted = 0
    for channel in _list_opspilot_nats_channels(bot_id):
        channel.delete()
        deleted += 1
    return {"result": True, "data": {"deleted": deleted}}


def _list_workflow_nats_channels(workflow_id):
    """返回单个编排流程名下的托管 NATS 通道。"""
    result = []
    for channel in Channel.objects.filter(channel_type=ChannelChoices.NATS):
        config = channel.config or {}
        if config.get("source") == WORKFLOW_CHANNEL_SOURCE and str(config.get("workflow_id")) == str(workflow_id):
            result.append(channel)
    return result


@nats_client.register
def sync_workflow_nats_channels(workflow_id, workflow_name, team, nodes, active, timeout=60):
    """对账编排中心某个流程的 NATS 触发通道（增、改、删）。"""
    try:
        workflow_id = int(workflow_id)
    except (TypeError, ValueError):
        return {"result": False, "message": "workflow_id must be an integer"}
    if not isinstance(active, bool):
        return {"result": False, "message": "active must be a boolean"}

    team = team or []
    nodes = nodes or []
    existing_by_node = {(channel.config or {}).get("node_key"): channel for channel in _list_workflow_nats_channels(workflow_id)}
    incoming_node_keys = set()
    created = updated = 0
    for node in nodes:
        node_key = str((node or {}).get("node_key") or "").strip()
        trigger_id = str((node or {}).get("trigger_id") or "").strip()
        subject = str((node or {}).get("subject") or "").strip()
        if not node_key or not trigger_id or not subject:
            continue
        incoming_node_keys.add(node_key)
        label = str((node or {}).get("name") or node_key).strip()
        config = {
            "namespace": OPSPILOT_NATS_NAMESPACE or "bklite",
            "method_name": WORKFLOW_NATS_METHOD,
            "workflow_id": workflow_id,
            "trigger_id": trigger_id,
            "node_key": node_key,
            "subject": subject,
            "timeout": timeout,
            "source": WORKFLOW_CHANNEL_SOURCE,
            "active": active,
        }
        values = {
            "name": f"{workflow_name} - {label}"[:100],
            "config": config,
            "team": team,
            "description": "编排中心流程自动创建的 NATS 触发通道",
        }
        channel = existing_by_node.get(node_key)
        if channel is None:
            Channel.objects.create(channel_type=ChannelChoices.NATS, **values)
            created += 1
        else:
            for field, value in values.items():
                setattr(channel, field, value)
            channel.save()
            updated += 1

    deleted = 0
    for node_key, channel in existing_by_node.items():
        if node_key not in incoming_node_keys:
            channel.delete()
            deleted += 1
    return {"result": True, "data": {"created": created, "updated": updated, "deleted": deleted}}


@nats_client.register
def delete_workflow_nats_channels(workflow_id):
    """删除单个编排流程的全部托管 NATS 通道。"""
    try:
        workflow_id = int(workflow_id)
    except (TypeError, ValueError):
        return {"result": False, "message": "workflow_id must be an integer"}
    deleted = 0
    for channel in _list_workflow_nats_channels(workflow_id):
        channel.delete()
        deleted += 1
    return {"result": True, "data": {"deleted": deleted}}


@nats_client.register
def search_workflow_nats_channels(teams=None, workflow_id=None, include_children=False, active_only=True):
    """查询编排中心托管的 NATS 触发通道。"""
    normalized_team_ids = None
    if teams:
        normalized_teams = []
        for team_id in teams:
            try:
                normalized_teams.append(int(team_id))
            except (TypeError, ValueError):
                continue
        if include_children and normalized_teams:
            normalized_teams = GroupUtils.get_group_with_descendants(normalized_teams)
        if not normalized_teams:
            return {"result": True, "data": []}
        normalized_team_ids = {str(team_id) for team_id in normalized_teams}

    data = []
    for channel in Channel.objects.filter(channel_type=ChannelChoices.NATS):
        config = channel.config or {}
        if config.get("source") != WORKFLOW_CHANNEL_SOURCE:
            continue
        if workflow_id is not None and str(config.get("workflow_id")) != str(workflow_id):
            continue
        if active_only and config.get("active") is not True:
            continue
        if normalized_team_ids is not None and not normalized_team_ids.intersection(str(team_id) for team_id in (channel.team or [])):
            continue
        data.append(
            {
                "id": channel.id,
                "name": channel.name,
                "description": channel.description,
                "team": channel.team,
                "workflow_id": config.get("workflow_id"),
                "trigger_id": config.get("trigger_id"),
                "node_key": config.get("node_key"),
                "active": config.get("active") is True,
                "supports_notify_person": _supports_notify_person(config),
            }
        )
    return {"result": True, "data": data}


@nats_client.register
def search_opspilot_nats_channels(teams=None, bot_id=None, include_children=False):
    """查询 OpsPilot 托管的 NATS 触发通道（config.source == "opspilot"）。

    与通用 search_channel_list 不同：本接口专门按 OpsPilot 托管标识过滤，
    支持跨团队/全局列举，并返回路由字段 bot_id / node_id。

    :param teams: 可选，组织 ID 列表；为空/None 则跨团队全局列举
    :param bot_id: 可选，仅返回该 Bot 的通道
    :param include_children: 当传 teams 时，是否一并包含其子组织
    :return: 标准 NATS 返回结构，data 为 [{id, name, description, team, bot_id, node_id}]
    """
    channels = Channel.objects.filter(channel_type=ChannelChoices.NATS)

    # 传了 teams 才按组织过滤；为空表示全局
    if teams:
        normalized_teams = []
        for team_id in teams:
            try:
                normalized_teams.append(int(team_id))
            except (TypeError, ValueError):
                continue

        if include_children and normalized_teams:
            normalized_teams = GroupUtils.get_group_with_descendants(normalized_teams)

        if not normalized_teams:
            return {"result": True, "data": []}

        allowed_team_ids = {str(team_id) for team_id in normalized_teams}
    else:
        allowed_team_ids = None

    # DB 无关：在 Python 侧按 config.source（及可选 bot_id）过滤
    data = []
    for channel in channels:
        if allowed_team_ids is not None and not allowed_team_ids.intersection(str(team_id) for team_id in (channel.team or [])):
            continue
        config = channel.config or {}
        if config.get("source") != OPSPILOT_CHANNEL_SOURCE:
            continue
        if bot_id is not None and str(config.get("bot_id")) != str(bot_id):
            continue
        item = {
            "id": channel.id,
            "name": channel.name,
            "description": localized_channel_description(channel.description),
            "team": channel.team,
            "bot_id": config.get("bot_id"),
            "node_id": config.get("node_id"),
            "supports_notify_person": _supports_notify_person(config),
        }
        data.append(item)
    return {"result": True, "data": data}


@nats_client.register
def send_email_to_receiver(title, content, receiver):
    channel_obj = Channel.objects.filter(channel_type=ChannelChoices.EMAIL).first()
    channel_config = channel_obj.config
    channel_obj.decrypt_field("smtp_pwd", channel_config)
    return send_email_to_user(channel_config, content, [receiver], title)
