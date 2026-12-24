# -- coding: utf-8 --
from copy import deepcopy

from rest_framework import serializers

from apps.alerts.common.notification_target import ORGANIZATION_TARGET, USER_TARGET, VALID_TARGET_TYPES, normalize_notification_target
from apps.alerts.models.alert_operator import AlertAssignment, AlertShield
from apps.alerts.notification_templates.binding import sync_assignment_template_references, validate_assignment_template_bindings
from apps.alerts.utils.i18n import serializer_message
from apps.alerts.utils.rule_catalog import validate_rules_for_serializer
from apps.alerts.utils.shield_runtime import classify_shield_runtime
from apps.alerts.utils.suppression_windows import SuppressionTimeError, normalize_suppression_time_for_storage
from apps.system_mgmt.models import Group, User
from apps.system_mgmt.utils.group_filter_mixin import get_unauthorized_group_ids, get_user_group_ids, normalize_group_id_set
from apps.system_mgmt.utils.group_utils import GroupUtils


class AlertAssignmentModelSerializer(serializers.ModelSerializer):
    """
    Serializer for AlertAssignment model.
    This serializer is used to assign alerts to users or teams.
    """

    def validate_match_rules(self, value):
        return validate_rules_for_serializer(value, "assignment")

    def validate_config(self, value):
        """校验升级链配置块（未启用则跳过）。"""
        from apps.alerts.service.escalation_service import EscalationService

        block = (value or {}).get("escalation")
        if not block or not block.get("enabled"):
            return value
        if EscalationService.parse_escalation_config(value) is None:
            raise serializers.ValidationError(serializer_message(self, "error.escalation_config_invalid"))
        return value

    def _label(self, key, **values):
        return serializer_message(self, key, **values)

    def _validate_user_target(self, usernames, field_label):
        if not usernames:
            raise serializers.ValidationError({"config": serializer_message(self, "error.target_user_required", field_label=field_label)})

        active_users = {
            item["username"]: normalize_group_id_set(item["group_list"])
            for item in User.objects.filter(
                username__in=usernames,
                disabled=False,
            ).values("username", "group_list")
        }
        invalid_usernames = [username for username in usernames if username not in active_users]
        if invalid_usernames:
            raise serializers.ValidationError(
                {"config": serializer_message(self, "error.target_users_invalid", field_label=field_label, usernames=invalid_usernames)}
            )

        request = self.context.get("request")
        if request is None or getattr(request.user, "is_superuser", False):
            return

        accessible_group_ids = get_user_group_ids(request.user) or set()
        include_children = getattr(request, "COOKIES", {}).get("include_children", "0") == "1"
        if include_children and accessible_group_ids:
            accessible_group_ids = set(GroupUtils.get_group_with_descendants(accessible_group_ids))
        unauthorized_usernames = [username for username in usernames if not active_users[username].intersection(accessible_group_ids)]
        if unauthorized_usernames:
            raise serializers.ValidationError(
                {"config": serializer_message(self, "error.target_users_unauthorized", field_label=field_label, usernames=unauthorized_usernames)}
            )

    def _normalize_and_validate_target(self, raw_target, legacy_personnel, field_label):
        if not isinstance(raw_target, dict) or raw_target.get("type") not in VALID_TARGET_TYPES:
            raise serializers.ValidationError({"config": serializer_message(self, "error.target_type_invalid", field_label=field_label)})
        if "include_children" in raw_target and not isinstance(raw_target.get("include_children"), bool):
            raise serializers.ValidationError({"config": serializer_message(self, "error.target_include_children_bool", field_label=field_label)})
        if raw_target["type"] == USER_TARGET and raw_target.get("organization_ids"):
            raise serializers.ValidationError({"config": serializer_message(self, "error.target_user_and_org_exclusive", field_label=field_label)})
        if raw_target["type"] == ORGANIZATION_TARGET and raw_target.get("usernames"):
            raise serializers.ValidationError({"config": serializer_message(self, "error.target_user_and_org_exclusive", field_label=field_label)})

        normalized = normalize_notification_target(
            raw_target,
            legacy_personnel,
        )
        if normalized["type"] == USER_TARGET:
            self._validate_user_target(normalized["usernames"], field_label)
        elif normalized["type"] == ORGANIZATION_TARGET:
            organization_ids = normalized["organization_ids"]
            if not organization_ids:
                raise serializers.ValidationError({"config": serializer_message(self, "error.target_org_required", field_label=field_label)})
            existing_ids = set(Group.objects.filter(id__in=organization_ids).values_list("id", flat=True))
            missing_ids = [group_id for group_id in organization_ids if group_id not in existing_ids]
            if missing_ids:
                raise serializers.ValidationError(
                    {"config": serializer_message(self, "error.target_org_missing", field_label=field_label, missing_ids=missing_ids)}
                )

            request = self.context.get("request")
            if request is not None:
                unauthorized_ids = get_unauthorized_group_ids(request.user, organization_ids)
                if unauthorized_ids:
                    raise serializers.ValidationError(
                        {
                            "config": serializer_message(
                                self,
                                "error.target_org_unauthorized",
                                field_label=field_label,
                                unauthorized_ids=unauthorized_ids,
                            )
                        }
                    )
        return normalized

    def _read_prefer_alert_owner(self, raw_target):
        if not isinstance(raw_target, dict) or "prefer_alert_owner" not in raw_target:
            return False
        value = raw_target.get("prefer_alert_owner")
        if not isinstance(value, bool):
            raise serializers.ValidationError({"config": serializer_message(self, "error.prefer_alert_owner_bool")})
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        config = attrs.get("config")
        if not isinstance(config, dict):
            if attrs.get("personnel") and self.context.get("request") is not None:
                self._validate_user_target(attrs.get("personnel"), self._label("label.assignment_target"))
            validate_assignment_template_bindings(
                attrs.get("notify_channels", getattr(self.instance, "notify_channels", [])),
                attrs.get("config", getattr(self.instance, "config", {})),
                self.context.get("request"),
            )
            return attrs

        normalized_config = deepcopy(config)
        changed = False
        if "notification_target" in normalized_config:
            raw_target = normalized_config.get("notification_target")
            normalized = self._normalize_and_validate_target(
                raw_target,
                attrs.get("personnel"),
                self._label("label.assignment_target"),
            )
            normalized["prefer_alert_owner"] = self._read_prefer_alert_owner(raw_target)
            normalized_config["notification_target"] = normalized
            attrs["personnel"] = normalized["usernames"] if normalized["type"] == USER_TARGET else []
            changed = True
        elif attrs.get("personnel") and self.context.get("request") is not None:
            self._validate_user_target(attrs.get("personnel"), self._label("label.assignment_target"))

        escalation = normalized_config.get("escalation")
        if isinstance(escalation, dict) and isinstance(escalation.get("layers"), list):
            normalized_layers = []
            for index, layer in enumerate(escalation["layers"]):
                if not isinstance(layer, dict):
                    normalized_layers.append(layer)
                    continue
                normalized_layer = deepcopy(layer)
                if "notification_target" in normalized_layer:
                    layer_target = normalized_layer.get("notification_target")
                    if isinstance(layer_target, dict) and "prefer_alert_owner" in layer_target:
                        raise serializers.ValidationError({"config": serializer_message(self, "error.prefer_alert_owner_not_for_escalation")})
                    normalized = self._normalize_and_validate_target(
                        normalized_layer.get("notification_target"),
                        normalized_layer.get("personnel"),
                        self._label("label.escalation_layer_target", index=index + 1),
                    )
                    normalized_layer["notification_target"] = normalized
                    normalized_layer["personnel"] = normalized["usernames"] if normalized["type"] == USER_TARGET else []
                    changed = True
                elif normalized_layer.get("personnel") and self.context.get("request") is not None:
                    self._validate_user_target(
                        normalized_layer.get("personnel"),
                        self._label("label.escalation_layer_target", index=index + 1),
                    )
                normalized_layers.append(normalized_layer)
            if changed:
                normalized_config["escalation"] = {
                    **escalation,
                    "layers": normalized_layers,
                }

        if changed:
            attrs["config"] = normalized_config
        validate_assignment_template_bindings(
            attrs.get("notify_channels", getattr(self.instance, "notify_channels", [])),
            attrs.get("config", getattr(self.instance, "config", {})),
            self.context.get("request"),
        )
        return attrs

    def create(self, validated_data):
        instance = super().create(validated_data)
        sync_assignment_template_references(instance)
        return instance

    def update(self, instance, validated_data):
        instance = super().update(instance, validated_data)
        sync_assignment_template_references(instance)
        return instance

    class Meta:
        model = AlertAssignment
        fields = "__all__"
        extra_kwargs = {
            # 'alert_id': {'read_only': True},
            # 'status': {'required': True},
            # 'operator': {'required': True},
        }


class AlertShieldModelSerializer(serializers.ModelSerializer):
    """
    Serializer for AlertAssignment model.
    This serializer is used to assign alerts to users or teams.
    """

    runtime_status = serializers.SerializerMethodField()

    def validate_match_rules(self, value):
        validate_rules_for_serializer(value, "shield")
        return value

    def validate_suppression_time(self, value):
        try:
            return normalize_suppression_time_for_storage(value)
        except SuppressionTimeError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def get_runtime_status(self, obj):
        return classify_shield_runtime(obj.is_active, obj.suppression_time, obj.created_by)

    class Meta:
        model = AlertShield
        fields = "__all__"
        extra_kwargs = {}
