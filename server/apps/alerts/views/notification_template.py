import json
from types import SimpleNamespace

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response

from apps.alerts.constants.constants import LevelType, SessionStatus
from apps.alerts.filters.notification_template import NotificationTemplateFilter
from apps.alerts.models.models import Alert, Level
from apps.alerts.models.notification_template import NotificationTemplate
from apps.alerts.notification_templates.binding import build_runtime_alert_context, load_event_context
from apps.alerts.notification_templates.events import (
    DEFAULT_LIMIT,
    DEFAULT_ORDER,
    EVENT_SCALAR_FIELDS,
    MAX_EVENT_COLUMNS,
    MAX_EVENT_ROWS,
    inspect_event_usage,
)
from apps.alerts.notification_templates.operation import ensure_alert_operation_template, is_managed_nats_channel
from apps.alerts.notification_templates.renderer import (
    TemplateValidationError,
    feishu_level_color,
    normalize_level_color,
    render_source,
    wecom_level_color,
)
from apps.alerts.notification_templates.timefmt import format_template_datetime, resolve_display_timezone
from apps.alerts.serializers.notification_template import NotificationTemplateSerializer
from apps.alerts.utils.i18n import alerts_message, serializer_message
from apps.alerts.utils.permission_scope import (
    apply_team_scope_for_request,
    apply_team_scope_with_group_ids,
    get_current_team_from_request,
    get_query_group_ids,
)
from apps.core.decorators.api_permission import HasPermission
from apps.system_mgmt.models.channel import Channel
from apps.system_mgmt.models.im_notification_channel import IMNotificationChannel
from config.drf.pagination import CustomPageNumberPagination
from config.drf.viewsets import ModelViewSet


def _preview_event(**overrides):
    """预览示例要覆盖目录按钮和事件区块可选列，缺任一字段编辑器就会报缺少字段。"""
    event = {
        "event_id": "EVENT-PREVIEW",
        "external_id": "EXT-PREVIEW",
        "title": "CPU 使用率过高",
        "description": "CPU 使用率持续高于阈值",
        "level": "严重",
        "status": "received",
        "action": "产生",
        "event_type": "告警事件",
        "item": "cpu_usage",
        "value": 95,
        "service": "主机监控",
        "location": "机房 A",
        "start_time": "2026-09-08 10:05:00",
        "end_time": "2026-09-08 10:10:00",
        "received_at": "2026-09-08 10:05:12",
        "resource_id": "host-01",
        "resource_name": "生产主机 01",
        "resource_type": "host",
        "push_source_id": "prometheus",
        "rule_id": "rule-cpu-high",
        "source_name": "Prometheus",
        "samples": ["CPU 使用率 95%，持续 5 分钟"],
        "search_url": "https://log.example.com/search?q=cpu_usage&event=latest",
        "tags": {"alert": "CpuHigh"},
        "labels": {"env": "prod"},
        "enrichment": {"cmdb": {"owner": "张三"}},
    }
    event.update(overrides)
    return event


def _preview_events():
    latest = _preview_event(event_id="EVENT-PREVIEW-2", external_id="EXT-PREVIEW-2")
    first = _preview_event(
        event_id="EVENT-PREVIEW-1",
        external_id="EXT-PREVIEW-1",
        level="警告",
        value=81,
        start_time="2026-09-08 10:00:00",
        end_time="2026-09-08 10:05:00",
        received_at="2026-09-08 10:00:08",
        samples=["CPU 使用率 81%，持续 5 分钟"],
        search_url="https://log.example.com/search?q=cpu_usage&event=first",
    )
    return {"count": 2, "latest": latest, "first": first, "rows": [latest, first]}


def _preview_level_color(level_id):
    try:
        raw_level = int(level_id)
    except (TypeError, ValueError):
        return normalize_level_color(None)
    color = Level.objects.filter(level_type=LevelType.ALERT, level_id=raw_level).values_list("color", flat=True).first()
    return normalize_level_color(color)


def _preview_context(sample):
    sample = sample if isinstance(sample, dict) else {}
    receivers = sample.get("receivers", ["zhangsan"])
    receiver_names = "、".join(str(receiver) for receiver in receivers) if isinstance(receivers, list) else str(receivers or "")
    alert = {
        "alert_id": "ALERT-PREVIEW",
        "title": "CPU 使用率过高",
        "content": "CPU 使用率已达到 95%",
        "level": "警告",
        "level_id": "2",
        "status": "unassigned",
        "source_name": "Prometheus",
        "resource_id": "host-01",
        "resource_name": "生产主机 01",
        "resource_type": "host",
        "item": "cpu_usage",
        "created_at": "2026-09-08 10:00:00",
        "first_event_time": "2026-09-08 10:00:00",
        "last_event_time": "2026-09-08 10:05:00",
        "operators": ["zhangsan"],
        "owners": ["zhangsan"],
        "team": [1],
        **(sample.get("alert") if isinstance(sample.get("alert"), dict) else {}),
    }
    sample_alert = sample.get("alert") if isinstance(sample.get("alert"), dict) else {}
    if "level_color" in sample_alert:
        alert["level_color"] = normalize_level_color(alert.get("level_color"))
    else:
        alert["level_color"] = _preview_level_color(alert.get("level_id"))
    alert["wecom_color"] = wecom_level_color(alert.get("level_id"))
    alert["feishu_color"] = feishu_level_color(alert.get("level_id"))
    return {
        "alert": alert,
        "labels": {
            "env": "prod",
            "ip": "10.0.0.8",
            "probe": {"target": "https://10.0.0.8/health"},
            "collector": {"nodes": "北京节点"},
            **(sample.get("labels") if isinstance(sample.get("labels"), dict) else {}),
        },
        "dimensions": {"instance": "10.0.0.8", **(sample.get("dimensions") if isinstance(sample.get("dimensions"), dict) else {})},
        "enrichment": {"cmdb": {"owner": "张三"}, **(sample.get("enrichment") if isinstance(sample.get("enrichment"), dict) else {})},
        "notification": {
            "scene": "test",
            "scene_name": "测试发送",
            "receivers": receivers,
            "receiver_names": receiver_names,
            "generated_at": "2026-09-08 10:06:00",
            "action_summary": "该告警已由 admin 分派给 zhangsan，请及时认领并处理。",
            "actor_name": "admin",
            "previous_receiver_names": "lisi",
            "action_time": "2026-09-08 10:06:00",
        },
        "summary": sample.get("summary", {"total": 2, "displayed": 2, "omitted": 0, "alerts": []}),
        "events": sample.get("events") if isinstance(sample.get("events"), dict) else _preview_events(),
    }


class NotificationTemplateTestSendSerializer(serializers.Serializer):
    channel_id = serializers.IntegerField(min_value=1)
    alert_id = serializers.IntegerField(min_value=1, required=False)
    receivers = serializers.ListField(
        child=serializers.CharField(max_length=150),
        min_length=1,
        max_length=50,
        required=False,
    )
    sample = serializers.JSONField(required=False)

    def validate_sample(self, value):
        if len(json.dumps(value, ensure_ascii=False).encode("utf-8")) > 64 * 1024:
            raise serializers.ValidationError(serializer_message(self, "error.sample_payload_too_large"))
        return value


class NotificationTemplateDraftTestSendSerializer(serializers.Serializer):
    template_id = serializers.IntegerField(min_value=1, required=False)
    channel_id = serializers.IntegerField(min_value=1)
    alert_id = serializers.IntegerField(min_value=1)
    receivers = serializers.ListField(
        child=serializers.CharField(max_length=150),
        min_length=1,
        max_length=50,
    )
    scope = serializers.ChoiceField(choices=NotificationTemplate.SCOPE_CHOICES)
    channel_type = serializers.CharField(max_length=30)
    subject_template = serializers.CharField(allow_blank=True, required=False, default="")
    body_template = serializers.CharField(allow_blank=True, required=False, default="")
    parameter_templates = serializers.JSONField(required=False)

    def validate_parameter_templates(self, value):
        from apps.alerts.serializers.notification_template import normalize_parameter_templates

        normalized = normalize_parameter_templates(value)
        if value not in (None, {}) and normalized is None:
            raise serializers.ValidationError(serializer_message(self, "error.template_parameters_invalid"))
        return normalized or {}


class NotificationTemplateViewSet(ModelViewSet):
    queryset = NotificationTemplate.objects.prefetch_related("contents", "references").all()
    serializer_class = NotificationTemplateSerializer
    filterset_class = NotificationTemplateFilter
    pagination_class = CustomPageNumberPagination
    ordering_fields = ["created_at", "updated_at", "name"]
    ordering = ["-updated_at"]

    def get_queryset(self):
        base = super().get_queryset()
        scoped = apply_team_scope_for_request(base, self.request)
        current_team = get_current_team_from_request(self.request, required=False)
        if current_team:
            return base.filter(
                ((Q(pk__in=scoped.values("pk")) | Q(is_global=True)) & ~Q(scope=NotificationTemplate.SCOPE_ALERT_OPERATION))
                | Q(builtin_key=f"alert_operation:{current_team}")
            ).distinct()
        return base.filter(Q(pk__in=scoped.values("pk")) | Q(is_global=True)).exclude(scope=NotificationTemplate.SCOPE_ALERT_OPERATION).distinct()

    @HasPermission("notification_templates-View")
    def list(self, request, *args, **kwargs):
        # 内置模板初始化会写库，必须在任何写入前校验当前团队归属。
        get_query_group_ids(request)
        current_team = get_current_team_from_request(request, required=True)
        if current_team:
            ensure_alert_operation_template(current_team, request.user, request)
        return super().list(request, *args, **kwargs)

    @HasPermission("notification_templates-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("notification_templates-Add")
    @transaction.atomic
    def create(self, request, *args, **kwargs):
        payload = request.data.copy()
        if "team" not in payload:
            current_team = get_current_team_from_request(request, required=True)
            if not current_team:
                raise ValidationError({"team": alerts_message(request, "error.team_missing")})
            payload["team"] = [current_team]
        serializer = self.get_serializer(data=payload)
        serializer.is_valid(raise_exception=True)
        try:
            serializer.save()
        except IntegrityError as exc:
            raise ValidationError({"name": alerts_message(request, "error.template_name_exists")}) from exc
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def _locked_queryset(self):
        visible_ids = self.get_queryset().filter(pk=self.kwargs["pk"]).values("pk")
        return NotificationTemplate.objects.prefetch_related("contents", "references").filter(pk__in=visible_ids).select_for_update()

    def _locked_object(self):
        return get_object_or_404(self._locked_queryset())

    @staticmethod
    def _get_test_channel(request, channel_id, channel_type=None):
        if channel_type == IMNotificationChannel.CHANNEL_TYPE:
            channel = (
                apply_team_scope_with_group_ids(
                    IMNotificationChannel.objects.filter(enabled=True),
                    get_query_group_ids(request),
                )
                .filter(pk=channel_id)
                .first()
            )
            if not channel:
                raise ValidationError({"channel_id": alerts_message(request, "error.channel_unusable")})
            return SimpleNamespace(id=channel.id, channel_type=IMNotificationChannel.CHANNEL_TYPE, team=channel.team, name=channel.name)
        channel = apply_team_scope_with_group_ids(Channel.objects.all(), get_query_group_ids(request)).filter(pk=channel_id).first()
        if not channel:
            raise ValidationError({"channel_id": alerts_message(request, "error.channel_unusable")})
        if channel_type and channel.channel_type != channel_type:
            raise ValidationError({"channel_id": alerts_message(request, "error.channel_unusable")})
        if channel.channel_type == "nats" and not is_managed_nats_channel(channel):
            raise ValidationError({"channel_id": alerts_message(request, "error.template_test_nats_only")})
        return channel

    @staticmethod
    def _get_test_alert(request, alert_id):
        alert = (
            apply_team_scope_with_group_ids(
                Alert.objects.exclude(session_status__in=SessionStatus.NO_CONFIRMED),
                get_query_group_ids(request),
            )
            .filter(pk=alert_id)
            .first()
        )
        if not alert:
            raise ValidationError({"alert_id": alerts_message(request, "error.alert_unusable_for_test")})
        return alert

    @staticmethod
    def _build_test_context(request, alert, scope, receivers, sources=()):
        notification_context = None
        display_timezone = resolve_display_timezone(receivers)
        if scope == NotificationTemplate.SCOPE_ALERT_OPERATION:
            action_time = format_template_datetime(timezone.now(), display_timezone)
            notification_context = {
                "action_summary": (f"这是由 {request.user.username} 使用告警 {alert.alert_id} 发起的测试发送，" "请勿作为真实分派处理。"),
                "actor_name": request.user.username,
                "previous_receiver_names": "",
                "action_time": action_time,
            }
        context = build_runtime_alert_context(
            alert,
            receivers,
            "test",
            notification_context,
            display_timezone=display_timezone,
        )
        if inspect_event_usage(sources).used:
            context["events"] = load_event_context(alert, sources)
        return context

    @staticmethod
    def _render_test_content(channel, scope, subject_template, body_template, context):
        try:
            subject = render_source(
                subject_template,
                context,
                channel_type=channel.channel_type,
                is_subject=True,
                scope=scope,
            ).value
            body = render_source(
                body_template,
                context,
                channel_type=channel.channel_type,
                scope=scope,
            ).value
        except TemplateValidationError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        return subject, body

    @staticmethod
    def _send_test_content(request, channel, receivers, subject, body, template_params=None):
        from apps.alerts.common.notify.notify import Notify

        send_content = body
        if channel.channel_type == "nats":
            send_content = {
                "message": body,
                "team": get_current_team_from_request(request, required=True),
                "user_ids": receivers,
            }
            subject = ""
        notifier = Notify(
            receivers,
            channel.id,
            subject,
            send_content,
            append_receivers=False,
            channel_type=channel.channel_type,
            template_params=template_params,
        )
        resolved_usernames = {item.get("username") for item in notifier.user_list}
        missing_receivers = [username for username in receivers if username not in resolved_usernames]
        if missing_receivers:
            raise ValidationError({"receivers": alerts_message(request, "error.receivers_missing", receivers="、".join(missing_receivers))})
        result = notifier.notify()
        if isinstance(result, dict) and result.get("result") is False:
            return Response(
                {"detail": result.get("message") or alerts_message(request, "error.test_send_failed")},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response({"result": result, "subject": subject, "body": body})

    @HasPermission("notification_templates-Edit")
    @transaction.atomic
    def update(self, request, *args, **kwargs):
        instance = self._locked_object()
        if (instance.is_builtin and not instance.is_alert_operation) or instance.is_global:
            raise ValidationError({"detail": alerts_message(request, "error.global_template_readonly")})
        expected_revision = request.data.get("revision")
        try:
            revision_matches = expected_revision is not None and int(expected_revision) == instance.revision
        except (TypeError, ValueError):
            revision_matches = False
        if not revision_matches:
            return Response(
                {"revision": alerts_message(request, "error.template_revision_conflict"), "current_revision": instance.revision},
                status=status.HTTP_409_CONFLICT,
            )
        serializer = self.get_serializer(instance, data=request.data, partial=kwargs.pop("partial", False))
        serializer.is_valid(raise_exception=True)
        try:
            serializer.save()
        except IntegrityError as exc:
            raise ValidationError({"name": alerts_message(request, "error.template_name_exists")}) from exc
        return Response(serializer.data)

    @HasPermission("notification_templates-Edit")
    def partial_update(self, request, *args, **kwargs):
        kwargs["partial"] = True
        return self.update(request, *args, **kwargs)

    @HasPermission("notification_templates-Delete")
    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        instance = self._locked_object()
        if instance.is_builtin or instance.is_global:
            raise ValidationError({"detail": alerts_message(request, "error.builtin_or_global_template_undeletable")})
        references = list(instance.references.values("source_type", "source_id", "scene", "channel_id", "locator", "is_snapshot")[:100])
        if references:
            return Response(
                {"detail": alerts_message(request, "error.template_in_use"), "references": references},
                status=status.HTTP_409_CONFLICT,
            )
        instance.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=["post"])
    @HasPermission("notification_templates-View")
    def preview(self, request):
        from apps.alerts.notification_templates.channel_format import GENERIC_BODY, GENERIC_TEXT, TEMPLATE_PARAMS
        from apps.alerts.serializers.notification_template import content_delivery, normalize_parameter_templates

        channel_type = request.data.get("channel_type", "")
        scope = request.data.get("scope", NotificationTemplate.SCOPE_SINGLE_ALERT)
        context = _preview_context(request.data.get("sample"))
        try:
            delivery = content_delivery(channel_type)
            if delivery == TEMPLATE_PARAMS:
                from apps.alerts.notification_templates.binding import TemplateBindingError, render_parameter_templates

                parameter_templates = normalize_parameter_templates(request.data.get("parameter_templates") or {})
                if not parameter_templates:
                    raise ValidationError({"parameter_templates": alerts_message(request, "error.template_parameters_required")})
                try:
                    template_params, missing_fields = render_parameter_templates(parameter_templates, context, scope)
                except TemplateBindingError as exc:
                    raise ValidationError({"parameter_templates": str(exc)}) from exc
                return Response(
                    {"subject": "", "body": "", "template_params": template_params, "missing_fields": missing_fields}
                )
            render_type = GENERIC_TEXT if delivery == GENERIC_BODY else channel_type
            subject_result = render_source(request.data.get("subject_template", ""), context, channel_type=render_type, is_subject=True, scope=scope)
            body_result = render_source(request.data.get("body_template", ""), context, channel_type=render_type, scope=scope)
        except TemplateValidationError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        return Response(
            {
                "subject": subject_result.value,
                "body": body_result.value,
                "missing_fields": list(dict.fromkeys(subject_result.missing_fields + body_result.missing_fields)),
            }
        )

    @action(detail=False, methods=["get"])
    @HasPermission("notification_templates-View,alert_assign-View")
    def options(self, request):
        from apps.alerts.notification_templates.channel_format import GENERIC_BODY, TEMPLATE_PARAMS
        from apps.alerts.serializers.notification_template import content_delivery

        channel_type = request.query_params.get("channel_type")
        channel_id = request.query_params.get("channel_id")
        queryset = self.get_queryset().filter(scope=NotificationTemplate.SCOPE_SINGLE_ALERT)
        if channel_id:
            try:
                channel_id = int(channel_id)
            except (TypeError, ValueError) as exc:
                raise ValidationError({"channel_id": alerts_message(request, "error.channel_unusable")}) from exc
            queryset = queryset.filter(contents__channel_id=channel_id)
        elif channel_type:
            delivery = content_delivery(channel_type)
            if delivery in {GENERIC_BODY, TEMPLATE_PARAMS}:
                return Response([])
            queryset = queryset.filter(contents__channel_type=channel_type, contents__channel_id__isnull=True)
        return Response(list(queryset.values("id", "name", "scope", "is_global", "revision").distinct().order_by("name")[:200]))

    @action(detail=False, methods=["get"])
    @HasPermission("notification_templates-View")
    def catalog(self, request):
        return Response(
            {
                "variables": [
                    {"path": "alert.title", "label": alerts_message(request, "catalog.alert_title")},
                    {"path": "alert.content", "label": alerts_message(request, "catalog.alert_content")},
                    {"path": "alert.level", "label": alerts_message(request, "catalog.alert_level")},
                    {"path": "alert.level_id", "label": alerts_message(request, "catalog.alert_level_id")},
                    {"path": "alert.level_color", "label": alerts_message(request, "catalog.alert_level_color")},
                    {"path": "alert.wecom_color", "label": alerts_message(request, "catalog.alert_wecom_color")},
                    {"path": "alert.feishu_color", "label": alerts_message(request, "catalog.alert_feishu_color")},
                    {"path": "alert.alert_id", "label": alerts_message(request, "catalog.alert_id")},
                    {"path": "alert.created_at", "label": alerts_message(request, "catalog.alert_created_at")},
                    {"path": "alert.resource_name", "label": alerts_message(request, "catalog.alert_resource_name")},
                    {"path": "alert.resource_type", "label": alerts_message(request, "catalog.alert_resource_type")},
                    {"path": "alert.source_name", "label": alerts_message(request, "catalog.alert_source_name")},
                    {"path": "alert.item", "label": alerts_message(request, "catalog.alert_item")},
                    {"path": "alert.owners", "label": alerts_message(request, "catalog.alert_owners")},
                    {"path": "notification.scene_name", "label": alerts_message(request, "catalog.scene_name")},
                    {"path": "notification.receiver_names", "label": alerts_message(request, "catalog.receiver_names")},
                    {"path": "notification.receivers", "label": alerts_message(request, "catalog.receivers")},
                    {
                        "path": "notification.action_summary",
                        "label": alerts_message(request, "catalog.action_summary"),
                        "scopes": [NotificationTemplate.SCOPE_ALERT_OPERATION],
                    },
                    {
                        "path": "notification.actor_name",
                        "label": alerts_message(request, "catalog.actor_name"),
                        "scopes": [NotificationTemplate.SCOPE_ALERT_OPERATION],
                    },
                    {
                        "path": "notification.previous_receiver_names",
                        "label": alerts_message(request, "catalog.previous_receiver_names"),
                        "scopes": [NotificationTemplate.SCOPE_ALERT_OPERATION],
                    },
                    {
                        "path": "notification.action_time",
                        "label": alerts_message(request, "catalog.action_time"),
                        "scopes": [NotificationTemplate.SCOPE_ALERT_OPERATION],
                    },
                    {"path": "labels.env", "label": alerts_message(request, "catalog.label_example")},
                    {"path": "labels.ip", "label": alerts_message(request, "catalog.label_ip")},
                    {"path": "labels.probe.target", "label": alerts_message(request, "catalog.label_probe_target")},
                    {"path": "labels.collector.nodes", "label": alerts_message(request, "catalog.label_probe_nodes")},
                    {"path": "dimensions.instance", "label": alerts_message(request, "catalog.dimension_example")},
                    {"path": "enrichment.cmdb.owner", "label": alerts_message(request, "catalog.enrichment_example")},
                    {"path": "events.count", "label": alerts_message(request, "catalog.event_count")},
                    {"path": "events.latest.title", "label": alerts_message(request, "catalog.latest_event_title")},
                    {"path": "events.latest.value", "label": alerts_message(request, "catalog.latest_event_value")},
                    {"path": "events.latest.samples", "label": alerts_message(request, "catalog.latest_event_samples")},
                    {"path": "events.latest.search_url", "label": alerts_message(request, "catalog.latest_event_search_url")},
                    {"path": "events.latest.tags.alert", "label": alerts_message(request, "catalog.latest_event_tag_example")},
                ],
                "event_block": {
                    "max_rows": MAX_EVENT_ROWS,
                    "max_columns": MAX_EVENT_COLUMNS,
                    "default_limit": DEFAULT_LIMIT,
                    "default_order": DEFAULT_ORDER,
                    "orders": [
                        {"value": "-start_time", "label": alerts_message(request, "catalog.order_start_time_desc")},
                        {"value": "start_time", "label": alerts_message(request, "catalog.order_start_time_asc")},
                        {"value": "-received_at", "label": alerts_message(request, "catalog.order_received_at_desc")},
                        {"value": "received_at", "label": alerts_message(request, "catalog.order_received_at_asc")},
                    ],
                    "limits": [5, 10, 20, 50, "all"],
                    "fields": [{"path": path, "label": alerts_message(request, f"catalog.event_field.{path}")} for path in EVENT_SCALAR_FIELDS],
                    "json_roots": [
                        {"root": "tags", "label": alerts_message(request, "catalog.root_tags")},
                        {"root": "labels", "label": alerts_message(request, "catalog.root_labels")},
                        {"root": "enrichment", "label": alerts_message(request, "catalog.root_enrichment")},
                    ],
                },
            }
        )

    @action(detail=True, methods=["get"])
    @HasPermission("notification_templates-View")
    def references(self, request, pk=None):
        template = self.get_object()
        queryset = template.references.order_by("id")
        if template.is_global and not request.user.is_superuser:
            return Response({"count": queryset.count(), "items": [], "restricted": True})
        try:
            page = max(int(request.query_params.get("page", 1)), 1)
            page_size = min(max(int(request.query_params.get("page_size", 20)), 1), 100)
        except (TypeError, ValueError):
            raise ValidationError({"detail": alerts_message(request, "error.page_params_positive")})
        start = (page - 1) * page_size
        return Response(
            {
                "count": queryset.count(),
                "items": list(
                    queryset.values("source_type", "source_id", "scene", "channel_id", "locator", "is_snapshot")[start : start + page_size]
                ),
            }
        )

    @action(detail=True, methods=["post"])
    @HasPermission("notification_templates-Add")
    @transaction.atomic
    def copy(self, request, pk=None):
        source = self.get_object()
        if source.is_alert_operation:
            raise ValidationError({"detail": alerts_message(request, "error.builtin_operation_template_uncopyable")})
        current_team = get_current_team_from_request(request, required=True)
        if not current_team:
            raise ValidationError({"team": alerts_message(request, "error.team_missing")})
        payload = {
            "name": request.data.get("name") or f"{source.name} - 副本",
            "description": source.description,
            "team": [current_team],
            "scope": source.scope,
            "contents": list(source.contents.values("channel_type", "channel_id", "subject_template", "body_template", "parameter_templates")),
        }
        serializer = self.get_serializer(data=payload)
        serializer.context["retain_missing_instance_channels"] = True
        serializer.is_valid(raise_exception=True)
        try:
            serializer.save()
        except IntegrityError as exc:
            raise ValidationError({"name": alerts_message(request, "error.template_name_exists")}) from exc
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="test_send")
    @HasPermission("notification_templates-Test")
    @HasPermission("notification_templates-View")
    @HasPermission("Alarms-View")
    def test_send(self, request, pk=None):
        template = self.get_object()
        request_serializer = NotificationTemplateTestSendSerializer(data=request.data)
        request_serializer.is_valid(raise_exception=True)
        channel_id = request_serializer.validated_data["channel_id"]
        if template.is_alert_operation and template.channel_id != channel_id:
            raise ValidationError({"channel_id": alerts_message(request, "error.operation_template_selected_channel_only")})
        channel = self._get_test_channel(request, channel_id)
        from apps.alerts.notification_templates.binding import TemplateBindingError, content_for_channel

        try:
            content, _kind = content_for_channel(template, channel)
        except TemplateBindingError as exc:
            raise ValidationError({"channel_id": str(exc)}) from exc
        alert_id = request_serializer.validated_data.get("alert_id")
        receivers = request_serializer.validated_data.get("receivers") or [request.user.username]
        if alert_id:
            alert = self._get_test_alert(request, alert_id)
            context = self._build_test_context(
                request,
                alert,
                template.scope,
                receivers,
                (content.subject_template, content.body_template),
            )
        else:
            # 兼容第一版 API 调用；新版页面始终要求选择一条真实告警。
            context = _preview_context(request_serializer.validated_data.get("sample"))
        from apps.alerts.notification_templates.channel_format import GENERIC_BODY, GENERIC_TEXT, TEMPLATE_PARAMS, classify_channel
        from apps.alerts.serializers.notification_template import normalize_parameter_templates

        kind = classify_channel(channel)
        if kind == TEMPLATE_PARAMS:
            from apps.alerts.notification_templates.binding import render_parameter_templates

            parameter_templates = normalize_parameter_templates(content.parameter_templates or {})
            if not parameter_templates:
                raise ValidationError({"parameter_templates": alerts_message(request, "error.template_parameters_required")})
            try:
                template_params, _missing_fields = render_parameter_templates(parameter_templates, context, template.scope)
            except TemplateBindingError as exc:
                raise ValidationError({"parameter_templates": str(exc)}) from exc
            return self._send_test_content(request, channel, receivers, "", "", template_params)
        render_channel = SimpleNamespace(channel_type=GENERIC_TEXT if kind == GENERIC_BODY else channel.channel_type)
        subject, body = self._render_test_content(
            render_channel,
            template.scope,
            content.subject_template,
            content.body_template,
            context,
        )
        return self._send_test_content(request, channel, receivers, subject, body)

    @action(detail=False, methods=["post"], url_path="test_send")
    @HasPermission("notification_templates-Test")
    @HasPermission("notification_templates-View")
    @HasPermission("Alarms-View")
    def test_send_draft(self, request):
        request_serializer = NotificationTemplateDraftTestSendSerializer(data=request.data)
        request_serializer.is_valid(raise_exception=True)
        data = request_serializer.validated_data
        channel = self._get_test_channel(request, data["channel_id"], data.get("channel_type"))
        if data["channel_type"] != channel.channel_type:
            raise ValidationError({"channel_type": alerts_message(request, "error.template_channel_mismatch")})
        scope = data["scope"]
        if scope not in {
            NotificationTemplate.SCOPE_SINGLE_ALERT,
            NotificationTemplate.SCOPE_ALERT_OPERATION,
        }:
            raise ValidationError({"scope": alerts_message(request, "error.test_send_scope_limited")})
        if scope == NotificationTemplate.SCOPE_ALERT_OPERATION:
            template_id = data.get("template_id")
            template = self.get_queryset().filter(pk=template_id).first() if template_id else None
            if not template or not template.is_alert_operation:
                raise ValidationError({"template_id": alerts_message(request, "error.operation_template_must_be_builtin")})
        alert = self._get_test_alert(request, data["alert_id"])
        receivers = list(dict.fromkeys(data["receivers"]))
        context = self._build_test_context(
            request,
            alert,
            scope,
            receivers,
            (data["subject_template"], data["body_template"]),
        )
        from apps.alerts.notification_templates.channel_format import GENERIC_BODY, GENERIC_TEXT, TEMPLATE_PARAMS, classify_channel
        from apps.alerts.serializers.notification_template import normalize_parameter_templates

        kind = classify_channel(channel)
        if kind == TEMPLATE_PARAMS:
            from apps.alerts.notification_templates.binding import (
                TemplateBindingError,
                parameter_templates_match_channel,
                render_parameter_templates,
            )

            parameter_templates = normalize_parameter_templates(data.get("parameter_templates") or {})
            if not parameter_templates:
                raise ValidationError({"parameter_templates": alerts_message(request, "error.template_parameters_required")})
            if not parameter_templates_match_channel(parameter_templates, channel):
                raise ValidationError({"parameter_templates": alerts_message(request, "error.template_parameters_mismatch")})
            try:
                template_params, _missing_fields = render_parameter_templates(parameter_templates, context, scope)
            except TemplateBindingError as exc:
                raise ValidationError({"parameter_templates": str(exc)}) from exc
            return self._send_test_content(request, channel, receivers, "", "", template_params)
        render_channel = SimpleNamespace(channel_type=GENERIC_TEXT if kind == GENERIC_BODY else channel.channel_type)
        subject, body = self._render_test_content(
            render_channel,
            scope,
            data["subject_template"],
            data["body_template"],
            context,
        )
        return self._send_test_content(request, channel, receivers, subject, body)
