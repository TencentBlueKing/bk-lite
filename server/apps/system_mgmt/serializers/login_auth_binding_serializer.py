from rest_framework import serializers

from apps.core.utils.serializers import UsernameSerializer
from apps.system_mgmt.models import BUILTIN_LOGIN_AUTH_PROVIDER_KEY, Group, LoginAuthBinding, LoginAuthBindingUnmatchedActionChoices
from apps.system_mgmt.providers.pack_i18n import resolve_bound_instance_provider_name
from apps.system_mgmt.services.capability_contract_service import get_integration_capability_availability


class LoginAuthBindingSerializer(UsernameSerializer):
    integration_instance_name = serializers.SerializerMethodField()
    provider_key = serializers.SerializerMethodField()
    provider_name = serializers.SerializerMethodField()
    dependency_status = serializers.SerializerMethodField()
    builtin_provider_key = BUILTIN_LOGIN_AUTH_PROVIDER_KEY

    class Meta:
        model = LoginAuthBinding
        fields = "__all__"

    def get_integration_instance_name(self, obj):
        return obj.integration_instance.name if obj.integration_instance_id else ""

    def get_provider_key(self, obj):
        return obj.integration_instance.provider_key if obj.integration_instance_id else ""

    def get_provider_name(self, obj):
        return resolve_bound_instance_provider_name(obj, self.context.get("request"))

    def get_dependency_status(self, obj):
        if not obj.integration_instance_id:
            return {"available": False, "reason": "instance_not_ready"}
        return get_integration_capability_availability(obj.integration_instance, "login_auth")

    def validate(self, attrs):
        if self.instance and self.instance.integration_instance.provider_key == self.builtin_provider_key:
            next_instance = attrs.get("integration_instance", self.instance.integration_instance)
            if next_instance.id != self.instance.integration_instance_id:
                raise serializers.ValidationError({"integration_instance": "Built-in login auth binding cannot change integration instance"})

            next_enabled = attrs.get("enabled", self.instance.enabled)
            if not next_enabled:
                raise serializers.ValidationError({"enabled": "Built-in login auth binding cannot be disabled"})

            protected_fields = (
                "external_field",
                "platform_field",
                "unmatched_user_action",
                "default_group_name",
                "default_group_id",
            )
            for field_name in protected_fields:
                if field_name in attrs and attrs[field_name] != getattr(self.instance, field_name):
                    raise serializers.ValidationError({field_name: "Built-in login auth binding field cannot be modified"})

        instance = attrs.get("integration_instance") or getattr(self.instance, "integration_instance", None)
        if instance is None:
            raise serializers.ValidationError({"integration_instance": "Integration instance is required"})

        if instance.provider_key == "":
            raise serializers.ValidationError({"integration_instance": "Integration instance provider is invalid"})

        changes_instance = bool(self.instance and "integration_instance" in attrs and instance.id != self.instance.integration_instance_id)
        enables_binding = bool(self.instance and attrs.get("enabled") is True and not self.instance.enabled)
        if (self.instance is None or changes_instance or enables_binding) and not get_integration_capability_availability(instance, "login_auth")[
            "available"
        ]:
            raise serializers.ValidationError({"integration_instance": "Integration instance login_auth capability is not ready"})

        # 用 `in` 区分 "未提交" 与 "显式空字符串",避免 attrs.get(...) or getattr(...)
        # 把显式空字符串误回退为旧值、导致非 WeChat create 在 update 场景绕过校验。
        if "unmatched_user_action" in attrs:
            unmatched_action = attrs["unmatched_user_action"]
        else:
            unmatched_action = getattr(self.instance, "unmatched_user_action", LoginAuthBindingUnmatchedActionChoices.DENY)
        if "default_group_id" in attrs:
            default_group_id = attrs["default_group_id"]
        else:
            default_group_id = getattr(self.instance, "default_group_id", None)

        if unmatched_action == LoginAuthBindingUnmatchedActionChoices.CREATE and instance.provider_key == self.builtin_provider_key:
            raise serializers.ValidationError({"unmatched_user_action": "Built-in login auth cannot create unmatched users"})

        if default_group_id and not Group.objects.filter(id=default_group_id, is_delete=False).exists():
            raise serializers.ValidationError({"default_group_id": "Default organization does not exist"})

        if instance.provider_key == "wecom":
            # WeCom 登录只返回 userid。外部字段限制为 userid，避免填成姓名或邮箱后匹配静默失败。
            external_field = attrs.get("external_field", getattr(self.instance, "external_field", ""))
            if external_field != "userid":
                raise serializers.ValidationError({"external_field": "WeCom login only supports external_field=userid"})

        if instance.provider_key == "blueking":
            errors = {}
            external_field = attrs.get("external_field", getattr(self.instance, "external_field", ""))
            if external_field != "username":
                errors["external_field"] = "BlueKing login only supports external_field=username"
            platform_field = attrs.get("platform_field", getattr(self.instance, "platform_field", ""))
            if platform_field != "username":
                errors["platform_field"] = "BlueKing login only supports platform_field=username"
            if errors:
                raise serializers.ValidationError(errors)

        return attrs

    def create(self, validated_data):
        if validated_data.get("order", 0) == 0:
            max_order = LoginAuthBinding.objects.order_by("-order").values_list("order", flat=True).first() or 0
            validated_data["order"] = max_order + 1
        return super().create(validated_data)
