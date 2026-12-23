from types import SimpleNamespace

from django.db import transaction
from rest_framework import serializers

from apps.alerts.models.notification_template import NotificationTemplate, NotificationTemplateContent
from apps.alerts.notification_templates.channel_format import (
    DEDICATED_BODY,
    EXCLUDED,
    GENERIC_BODY,
    GENERIC_TEXT,
    TEMPLATE_PARAMS,
    classify_channel,
    parameter_declaration,
    uses_channel_instance,
)
from apps.alerts.notification_templates.operation import is_supported_operation_channel
from apps.alerts.notification_templates.renderer import TemplateValidationError, validate_source
from apps.alerts.utils.i18n import serializer_message
from apps.alerts.utils.permission_scope import get_authorized_group_ids, normalize_team_ids
from apps.core.models.maintainer_info import maintainer_kwargs
from apps.system_mgmt.models.channel import Channel

SUBJECT_CHANNEL_TYPES = {"email", "dingtalk_bot", "feishu_bot", "im_notification"}


def content_delivery(channel_type: str) -> str:
    """内容行的投递种类。nats 正文键保留给托管通道，具体通道在绑定时再排除普通 NATS。"""
    if channel_type in {GENERIC_TEXT, "nats"}:
        return DEDICATED_BODY if channel_type == "nats" else GENERIC_BODY
    return classify_channel(SimpleNamespace(channel_type=channel_type, config={}))


def normalize_parameter_templates(value):
    if value in (None, {}):
        return {}
    if not isinstance(value, dict) or set(value) != {"mode", "values"}:
        return None
    mode = value.get("mode")
    values = value.get("values")
    if mode == "named" and isinstance(values, dict) and all(isinstance(item, str) for item in values.values()):
        return {"mode": "named", "values": values}
    if mode == "ordered" and isinstance(values, list) and all(isinstance(item, str) for item in values):
        return {"mode": "ordered", "values": values}
    return None


class NotificationTemplateContentSerializer(serializers.ModelSerializer):
    channel_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    parameter_templates = serializers.JSONField(required=False)

    def validate_channel_type(self, value):
        if value == GENERIC_TEXT:
            return value
        if value == "nats":
            return value
        if content_delivery(value) == EXCLUDED:
            template = getattr(self.root, "instance", None)
            if template and template.contents.filter(channel_type=value).exists():
                return value
            raise serializers.ValidationError(serializer_message(self, "error.channel_template_unsupported"))
        return value

    def validate_parameter_templates(self, value):
        normalized = normalize_parameter_templates(value)
        if normalized is None:
            raise serializers.ValidationError(serializer_message(self, "error.template_parameters_invalid"))
        return normalized

    class Meta:
        model = NotificationTemplateContent
        fields = ["id", "channel_type", "channel_id", "subject_template", "body_template", "parameter_templates"]
        read_only_fields = ["id"]


class NotificationTemplateSerializer(serializers.ModelSerializer):
    contents = NotificationTemplateContentSerializer(many=True)
    is_builtin = serializers.BooleanField(read_only=True)
    assignment_count = serializers.SerializerMethodField()
    revision = serializers.IntegerField(required=False, min_value=1)
    channel_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)

    def get_assignment_count(self, instance):
        return len(
            {reference.source_id for reference in instance.references.all() if reference.source_type == "assignment" and not reference.is_snapshot}
        )

    def validate_team(self, value):
        try:
            normalized = normalize_team_ids(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc
        if len(normalized) > 100:
            raise serializers.ValidationError(serializer_message(self, "error.template_team_limit"))
        request = self.context.get("request")
        if request and not getattr(request.user, "is_superuser", False):
            authorized = set(get_authorized_group_ids(request))
            if not normalized or not set(normalized).issubset(authorized):
                raise serializers.ValidationError(serializer_message(self, "error.team_outside_authorized_scope"))
        elif not normalized:
            raise serializers.ValidationError(serializer_message(self, "error.template_team_required"))
        return sorted(set(normalized))

    def _load_instance_channel(self, item, team_ids, errors):
        channel_type = item["channel_type"]
        channel_id = item.get("channel_id")
        if not channel_id:
            errors.append({"channel_type": channel_type, "channel_id": serializer_message(self, "error.reference_channel_required")})
            return None
        channel = Channel.objects.filter(pk=channel_id).first()
        if channel is None or channel.channel_type != channel_type or not uses_channel_instance(channel):
            errors.append({"channel_type": channel_type, "channel_id": serializer_message(self, "error.channel_missing_or_unsupported")})
            return None
        channel_teams = {str(team) for team in (channel.team or [])}
        if not channel_teams.intersection(team_ids):
            errors.append({"channel_type": channel_type, "channel_id": serializer_message(self, "error.channel_wrong_team")})
            return None
        return channel

    def _validate_parameter_reference(self, item, parameter_templates, team_ids, scope, errors):
        channel_type = item["channel_type"]
        channel = self._load_instance_channel(item, team_ids, errors)
        if channel is None:
            return
        declaration = parameter_declaration(channel)
        values = parameter_templates["values"]
        matched = declaration["mode"] == parameter_templates["mode"] and (
            (declaration["mode"] == "named" and set(values) == set(declaration["names"]))
            or (declaration["mode"] == "ordered" and len(values) == declaration["count"])
        )
        if not matched:
            errors.append({"channel_type": channel_type, "parameter_templates": serializer_message(self, "error.template_parameters_mismatch")})
            return
        sources = values.values() if isinstance(values, dict) else values
        try:
            for source in sources:
                validate_source(source, channel_type=GENERIC_TEXT, scope=scope)
        except TemplateValidationError as exc:
            errors.append({"channel_type": channel_type, "detail": str(exc)})

    def _collect_content_errors(self, contents, scope, team_ids, contents_in_request):
        errors = []
        for item in contents or []:
            self._collect_one_content_error(item, scope, team_ids, contents_in_request, errors)
        return errors

    def _collect_one_content_error(self, item, scope, team_ids, contents_in_request, errors):
        channel_type = item["channel_type"]
        if channel_type == GENERIC_TEXT:
            if not self.instance or not self.instance.contents.filter(channel_type=GENERIC_TEXT, channel_id__isnull=True).exists():
                errors.append({"channel_type": channel_type, "detail": serializer_message(self, "error.channel_template_unsupported")})
                return
        delivery = content_delivery(channel_type)
        subject = item.get("subject_template", "") or ""
        body = item.get("body_template", "") or ""
        parameter_templates = normalize_parameter_templates(item.get("parameter_templates") or {})
        instance_row = channel_type != GENERIC_TEXT and (
            delivery in {GENERIC_BODY, TEMPLATE_PARAMS} or (delivery == EXCLUDED and bool(item.get("channel_id")))
        )
        retain = bool(self.context.get("retain_missing_instance_channels"))
        if instance_row and self.instance and item.get("channel_id"):
            retain = retain or self.instance.contents.filter(channel_id=item.get("channel_id")).exists()
        if instance_row:
            if not item.get("channel_id"):
                legacy = bool(
                    self.instance
                    and self.instance.contents.filter(channel_type=channel_type, channel_id__isnull=True).exists()
                )
                if not (legacy or retain):
                    errors.append({"channel_type": channel_type, "channel_id": serializer_message(self, "error.reference_channel_required")})
                    return
                item["channel_id"] = None
            elif contents_in_request:
                channel = Channel.objects.filter(pk=item.get("channel_id")).first()
                channel_teams = {str(team) for team in ((channel.team if channel else None) or [])}
                available = (
                    channel is not None
                    and channel.channel_type == channel_type
                    and uses_channel_instance(channel)
                    and bool(channel_teams.intersection(team_ids))
                )
                if not available and not retain:
                    if channel is None or not uses_channel_instance(channel):
                        pack_missing = channel is None or classify_channel(channel) == EXCLUDED
                        detail = "渠道包未加载" if pack_missing else serializer_message(self, "error.channel_missing_or_unsupported")
                        errors.append({"channel_type": channel_type, "channel_id": detail})
                        return
                    if self._load_instance_channel(item, team_ids, errors) is None:
                        return
                if not available and retain:
                    if parameter_templates:
                        delivery = TEMPLATE_PARAMS
                    else:
                        delivery = GENERIC_BODY
        elif item.get("channel_id"):
            errors.append({"channel_type": channel_type, "channel_id": serializer_message(self, "error.channel_template_unsupported")})
            return
        else:
            item["channel_id"] = None
        if delivery == TEMPLATE_PARAMS:
            self._collect_parameter_content_error(item, subject, body, parameter_templates, team_ids, scope, contents_in_request, errors)
            return
        if parameter_templates:
            errors.append({"channel_type": channel_type, "parameter_templates": serializer_message(self, "error.template_parameters_not_allowed")})
            return
        item["parameter_templates"] = {}
        if channel_type in SUBJECT_CHANNEL_TYPES and not subject.strip():
            errors.append({"channel_type": channel_type, "subject_template": serializer_message(self, "error.channel_subject_required")})
        if not body.strip():
            errors.append({"channel_type": channel_type, "body_template": serializer_message(self, "error.body_required")})
            return
        render_type = GENERIC_TEXT if delivery == GENERIC_BODY else channel_type
        try:
            if subject:
                validate_source(subject, channel_type=render_type, is_subject=True, scope=scope)
            validate_source(body, channel_type=render_type, scope=scope)
        except TemplateValidationError as exc:
            errors.append({"channel_type": channel_type, "detail": str(exc)})

    def _collect_parameter_content_error(self, item, subject, body, parameter_templates, team_ids, scope, contents_in_request, errors):
        channel_type = item["channel_type"]
        if subject.strip() or body.strip():
            errors.append({"channel_type": channel_type, "body_template": serializer_message(self, "error.template_parameters_body_forbidden")})
            return
        if parameter_templates is None:
            errors.append({"channel_type": channel_type, "parameter_templates": serializer_message(self, "error.template_parameters_invalid")})
            return
        if not parameter_templates:
            errors.append({"channel_type": channel_type, "parameter_templates": serializer_message(self, "error.template_parameters_required")})
            return
        item["parameter_templates"] = parameter_templates
        if contents_in_request and item.get("channel_id"):
            retain = bool(self.context.get("retain_missing_instance_channels"))
            if self.instance:
                retain = retain or self.instance.contents.filter(channel_id=item.get("channel_id")).exists()
            if retain:
                channel = Channel.objects.filter(pk=item.get("channel_id")).first()
                channel_teams = {str(team) for team in ((channel.team if channel else None) or [])}
                if channel is None or not uses_channel_instance(channel) or not channel_teams.intersection(team_ids):
                    return
            self._validate_parameter_reference(item, parameter_templates, team_ids, scope, errors)

    def validate_contents(self, value):
        if not value:
            raise serializers.ValidationError(serializer_message(self, "error.template_channel_required"))
        dedicated_types = [item["channel_type"] for item in value if not item.get("channel_id")]
        instance_ids = [item.get("channel_id") for item in value if item.get("channel_id")]
        if len(dedicated_types) != len(set(dedicated_types)) or len(instance_ids) != len(set(instance_ids)):
            raise serializers.ValidationError(serializer_message(self, "error.template_channel_unique"))
        return value

    def _validate_channel_binding(self, attrs, scope, contents):
        channel_id = attrs.get("channel_id", getattr(self.instance, "channel_id", None))
        if scope == NotificationTemplate.SCOPE_ALERT_OPERATION:
            self._validate_operation_template(attrs, contents, channel_id)
            return
        if channel_id is not None:
            raise serializers.ValidationError({"channel_id": serializer_message(self, "error.plain_template_no_channel")})

    def _validate_operation_template(self, attrs, contents, channel_id):
        if not self.instance or not self.instance.is_alert_operation:
            raise serializers.ValidationError({"scope": serializer_message(self, "error.operation_template_builtin_only")})
        if len(contents or []) != 1:
            raise serializers.ValidationError({"contents": serializer_message(self, "error.operation_template_single_channel")})
        if not channel_id:
            raise serializers.ValidationError({"channel_id": serializer_message(self, "error.channel_required")})
        channel = Channel.objects.filter(pk=channel_id).first()
        if not channel or not is_supported_operation_channel(channel):
            raise serializers.ValidationError({"channel_id": serializer_message(self, "error.channel_missing_or_unsupported")})
        next_team = attrs.get("team", self.instance.team)
        channel_teams = {str(item) for item in (channel.team or [])}
        if not channel_teams.intersection(str(item) for item in next_team or []):
            raise serializers.ValidationError({"channel_id": serializer_message(self, "error.channel_wrong_team")})
        content = contents[0]
        if content["channel_type"] != channel.channel_type:
            raise serializers.ValidationError({"contents": serializer_message(self, "error.template_channel_mismatch")})
        if uses_channel_instance(channel) and content.get("channel_id") != channel.id:
            raise serializers.ValidationError({"contents": serializer_message(self, "error.template_channel_mismatch")})
        immutable_fields = {
            "name": self.instance.name,
            "description": self.instance.description,
            "team": self.instance.team,
            "scope": self.instance.scope,
        }
        for field, current_value in immutable_fields.items():
            if field in attrs and attrs[field] != current_value:
                raise serializers.ValidationError({field: serializer_message(self, "error.builtin_operation_template_limited")})

    def validate(self, attrs):
        attrs = super().validate(attrs)
        scope = attrs.get("scope", getattr(self.instance, "scope", NotificationTemplate.SCOPE_SINGLE_ALERT))
        contents_in_request = "contents" in attrs
        contents = attrs.get("contents")
        if contents is None and self.instance:
            contents = list(self.instance.contents.values("channel_type", "channel_id", "subject_template", "body_template", "parameter_templates"))
        team_ids = {str(item) for item in attrs.get("team", getattr(self.instance, "team", []) or [])}
        errors = self._collect_content_errors(contents, scope, team_ids, contents_in_request)
        if errors:
            raise serializers.ValidationError({"contents": errors})
        self._validate_channel_binding(attrs, scope, contents)

        if self.instance and self.instance.references.exists():
            if scope != self.instance.scope:
                raise serializers.ValidationError({"scope": serializer_message(self, "error.template_scope_locked")})
            next_team = attrs.get("team", self.instance.team)
            if next_team != self.instance.team:
                raise serializers.ValidationError({"team": serializer_message(self, "error.template_team_locked")})
            next_keys = {(item["channel_type"], item.get("channel_id")) for item in contents or []}
            current_keys = set(self.instance.contents.values_list("channel_type", "channel_id"))
            removed = sorted(f"{channel_type}:{channel_id or ''}" for channel_type, channel_id in (current_keys - next_keys))
            if removed:
                raise serializers.ValidationError(
                    {"contents": serializer_message(self, "error.template_channel_removal_locked", types=", ".join(removed))}
                )

        name = attrs.get("name", getattr(self.instance, "name", ""))
        team = attrs.get("team", getattr(self.instance, "team", []))
        duplicate = NotificationTemplate.objects.filter(name=name, team=team, scope=scope, is_global=False)
        if self.instance:
            duplicate = duplicate.exclude(pk=self.instance.pk)
        if duplicate.exists():
            raise serializers.ValidationError({"name": serializer_message(self, "error.template_name_exists")})
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        contents = validated_data.pop("contents")
        validated_data.pop("revision", None)
        request = self.context.get("request")
        actor = getattr(request, "user", None)
        actor_context = {"username": getattr(actor, "username", ""), "domain": getattr(actor, "domain", "")}
        instance = NotificationTemplate.objects.create(**validated_data, **maintainer_kwargs(actor_context))
        NotificationTemplateContent.objects.bulk_create([NotificationTemplateContent(template=instance, **item) for item in contents])
        return instance

    @transaction.atomic
    def update(self, instance, validated_data):
        contents = validated_data.pop("contents", None)
        validated_data.pop("revision", None)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        request = self.context.get("request")
        actor = getattr(request, "user", None)
        instance.updated_by = getattr(actor, "username", "")
        instance.updated_by_domain = getattr(actor, "domain", "") or "domain.com"
        instance.revision += 1
        instance.save()
        if contents is not None:
            instance.contents.all().delete()
            NotificationTemplateContent.objects.bulk_create([NotificationTemplateContent(template=instance, **item) for item in contents])
        return instance

    class Meta:
        model = NotificationTemplate
        fields = [
            "id",
            "name",
            "description",
            "team",
            "scope",
            "is_global",
            "builtin_key",
            "is_builtin",
            "channel_id",
            "assignment_count",
            "revision",
            "contents",
            "created_at",
            "updated_at",
            "created_by",
            "updated_by",
        ]
        read_only_fields = [
            "id",
            "is_global",
            "builtin_key",
            "is_builtin",
            "assignment_count",
            "created_at",
            "updated_at",
            "created_by",
            "updated_by",
        ]
