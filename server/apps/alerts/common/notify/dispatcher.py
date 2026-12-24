# -- coding: utf-8 --
"""通知收口出口(Q1)。

统一三处通知(分派/提醒/升级)的两段机械重复:
1. build_channel_params：把 (接收人, 渠道列表, 告警) 构建为 sync_notify 期望的 list[dict]，一渠道一条；
2. enqueue_notifications：统一投递时机——事务内则 on_commit 后投递，否则立即。

不统一"渠道选择"逻辑（分派用默认渠道、提醒用 assignment 渠道、升级用层级渠道，按场景不同，是合理差异）。
"""
import uuid
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from django.utils import timezone

from apps.alerts.common.notify.base import NotifyParamsFormat
from apps.alerts.constants.constants import NotifyResultStatus
from apps.alerts.models.alert_operator import NotifyResult
from apps.alerts.notification_templates.binding import load_event_context, render_bound_template, select_template_id
from apps.alerts.notification_templates.channel_format import TEMPLATE_PARAMS, classify_channel, uses_channel_instance
from apps.core.logger import alert_logger as logger
from apps.system_mgmt.models.channel import Channel, ChannelChoices


def build_channel_params(
    username_list: List[str],
    channels: List[Dict[str, Any]],
    alerts: List,
    object_id: str,
    notify_action_object: str = "alert",
    title: Optional[str] = None,
    content: Optional[str] = None,
    scene: str = "assignment",
    notification_context: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """构建 sync_notify 入参(list[dict])。username_list 或 channels 为空 → 返回 []。

    托管的 NATS 触发通道需要 dict content，其中 team 是单一组织整数。
    event_id 在通知意图入队前生成，因此同一 outbox 的投递重试会复用同一幂等键。
    （title/receivers 被忽略），其中 team 是单一组织整数：仅当本次为单条告警且其
    归属组织非空时构造；否则跳过该 NATS 通道（聚合多告警/无组织无单一上下文）。
    其余通道沿用纯文本 content。
    """
    if not username_list or not channels:
        return []

    param_format = NotifyParamsFormat(username_list=username_list, alerts=alerts)
    default_values = None

    def get_default_values():
        nonlocal default_values
        if default_values is None:
            default_title = param_format.format_title() if title is None else title
            if title is None and scene == "recovery":
                default_title = f"【恢复】{default_title}"
            default_values = (
                default_title,
                param_format.format_content() if content is None else content,
            )
        return default_values

    # NATS 触发只接受单个组织上下文；单条告警时取其归属组织(告警必定单一组织)
    nats_team = None
    if len(alerts) == 1:
        alert_team = getattr(alerts[0], "team", None) or []
        if alert_team:
            nats_team = alert_team[0]

    params: List[Dict[str, Any]] = []
    event_state: Dict[Any, Dict[str, Any]] = {}

    def record_skip(channel, reason, template_id=None, error_type="TemplateBindingError"):
        logger.warning(
            "[AlertNotify] 模板类渠道未投递: object_id=%s channel_id=%s template_id=%s failed_stage=%s error_type=%s",
            object_id,
            channel.get("id"),
            template_id,
            "render_template",
            error_type,
        )
        if object_id:
            NotifyResult.objects.create(
                notify_people=username_list,
                notify_channel=channel.get("channel_type"),
                notify_channel_name=str(channel.get("name") or channel.get("id") or ""),
                notify_result=NotifyResultStatus.FAILED,
                failure_reason=str(reason)[:500],
                notify_object=str(object_id),
                notify_type=notify_action_object,
            )

    def load_events_once(alert, sources):
        key = getattr(alert, "pk", None) or id(alert)
        state = event_state.setdefault(key, {})
        return load_event_context(alert, sources, state)

    for channel in channels:
        channel_title = None
        channel_content = None
        append_receivers = True
        template_snapshot = None
        template_id = select_template_id(channel, scene)
        template_params = None
        channel_obj = Channel.objects.filter(pk=channel.get("id"), channel_type=channel.get("channel_type")).first()
        if channel_obj is None:
            channel_obj = SimpleNamespace(channel_type=channel.get("channel_type"), config={}, team=[])
        channel_kind = classify_channel(channel_obj)
        if uses_channel_instance(channel_obj) and template_id is None:
            if channel_kind == TEMPLATE_PARAMS:
                record_skip(channel, "短信、语音和模板类渠道必须绑定通知模板", error_type="TemplateUnbound")
            continue
        if channel_kind == TEMPLATE_PARAMS and (len(alerts) != 1 or title is not None or content is not None):
            record_skip(channel, "模板类渠道只支持单条告警的模板变量发送", template_id, "TemplateSendUnsupported")
            continue
        if template_id is not None and len(alerts) == 1 and title is None and content is None:
            try:
                rendered = render_bound_template(
                    template_id,
                    channel["channel_type"],
                    alerts[0],
                    username_list,
                    scene,
                    notification_context=notification_context,
                    event_context_loader=load_events_once,
                    channel=channel_obj,
                )
                channel_title = rendered.title
                channel_content = rendered.content
                template_params = rendered.template_params
                append_receivers = False
                template_snapshot = {
                    "id": rendered.template_id,
                    "revision": rendered.revision,
                    "scene": scene,
                }
                if rendered.missing_fields:
                    template_snapshot["missing_fields"] = rendered.missing_fields
            except Exception as exc:
                error_detail = " ".join(str(exc).split())[:200]
                if channel_kind == TEMPLATE_PARAMS:
                    record_skip(channel, error_detail or "模板变量渲染失败", template_id, type(exc).__name__)
                    continue
                logger.warning(
                    "[AlertNotify] 自定义模板渲染失败，使用默认内容: object_id=%s channel_id=%s template_id=%s error_type=%s error=%s",
                    object_id,
                    channel.get("id"),
                    template_id,
                    type(exc).__name__,
                    error_detail,
                )
                template_snapshot = {
                    "id": template_id,
                    "scene": scene,
                    "fallback": True,
                    "error_type": type(exc).__name__,
                    "error": error_detail,
                }
        if channel_title is None or channel_content is None:
            default_title, default_content = get_default_values()
            channel_title = default_title if channel_title is None else channel_title
            channel_content = default_content if channel_content is None else channel_content
        if channel["channel_type"] == ChannelChoices.NATS:
            if nats_team is None:
                logger.warning(
                    "[AlertNotify] 无单一组织上下文，跳过 OpsPilot NATS 通道 %s (object_id=%s)",
                    channel["id"],
                    object_id,
                )
                continue
            logger.info(
                "[AlertNotify] 构造 OpsPilot NATS 通知参数: object_id=%s, channel_id=%s, team=%s, user_ids=%s",
                object_id,
                channel["id"],
                nats_team,
                username_list,
            )
            item = {
                "username_list": username_list,
                "channel_type": channel["channel_type"],
                "channel_id": channel["id"],
                "title": "",
                "content": {
                    "message": channel_content,
                    "team": nats_team,
                    "user_ids": username_list,
                    "event_id": f"alert-notification:{uuid.uuid4().hex}",
                    "occurred_at": timezone.now().isoformat(),
                    "producer": "alerts",
                    "object_id": object_id,
                    "scene": scene,
                },
                "object_id": object_id,
                "notify_action_object": notify_action_object,
            }
            if template_params is not None:
                item["template_params"] = template_params
            if template_snapshot is not None:
                item["append_receivers"] = append_receivers
                item["template_snapshot"] = template_snapshot
            params.append(item)
            continue
        item = {
            "username_list": username_list,
            "channel_type": channel["channel_type"],
            "channel_id": channel["id"],
            "title": channel_title,
            "content": channel_content,
            "object_id": object_id,
            "notify_action_object": notify_action_object,
        }
        if template_params is not None:
            item["template_params"] = template_params
        if template_snapshot is not None:
            item["append_receivers"] = append_receivers
            item["template_snapshot"] = template_snapshot
        params.append(item)
    return params


def enqueue_notifications(params: List[Dict[str, Any]], idempotency_key: Optional[str] = None) -> bool:
    """把通知意图写入 outbox；空入参不投递。"""
    if not params:
        logger.info("[AlertNotify] enqueue_notifications: 无通知参数，跳过投递")
        return False

    summary = [(p.get("channel_type"), p.get("channel_id")) for p in params]
    from apps.alerts.service.outbox import enqueue_outbox

    key = idempotency_key or f"notification:{uuid.uuid4().hex}"
    record, created = enqueue_outbox("notification", {"params": params}, key)
    logger.info(
        "[AlertNotify] outbox recorded: outbox_id=%s created=%s params=%s channels=%s",
        record.pk,
        created,
        len(params),
        summary,
    )
    return True
