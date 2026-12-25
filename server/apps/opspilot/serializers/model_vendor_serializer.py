from rest_framework import serializers
from rest_framework.fields import empty

from apps.core.utils.serializers import AuthSerializer, TeamSerializer
from apps.opspilot.models.model_provider_mgmt import ModelVendor


class CustomProviderSerializer(TeamSerializer):
    vendor_name = serializers.SerializerMethodField()
    vendor_type = serializers.SerializerMethodField()

    def __init__(self, instance=None, data=empty, **kwargs):
        super().__init__(instance=instance, data=data, **kwargs)
        vendor_list = ModelVendor.objects.all().values("id", "name", "vendor_type", "enabled")
        self.vendor_map = {item["id"]: {"name": item["name"], "vendor_type": item["vendor_type"], "enabled": item["enabled"]} for item in vendor_list}

    def get_vendor_name(self, instance):
        if getattr(instance, "vendor_id", None):
            return self.vendor_map.get(instance.vendor_id, {}).get("name", "")
        return ""

    def get_vendor_type(self, instance):
        if getattr(instance, "vendor_id", None):
            return self.vendor_map.get(instance.vendor_id, {}).get("vendor_type", "")
        return ""

    def get_vendor_enabled(self, instance):
        if getattr(instance, "vendor_id", None):
            return bool(self.vendor_map.get(instance.vendor_id, {}).get("enabled", False))
        return False


class ModelProviderSerializer(AuthSerializer, CustomProviderSerializer):
    """模型供应商绑定与派生字段。OCR 单独处理 Azure 的模型名规则。"""

    class Meta:
        fields = [
            "id",
            "name",
            "enabled",
            "team",
            "is_build_in",
            "vendor",
            "model",
            "permissions",
            "team_name",
            "vendor_name",
            "vendor_type",
        ]

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if not attrs.get("vendor") and not getattr(self.instance, "vendor_id", None):
            raise serializers.ValidationError({"vendor": "供应商不能为空"})
        self._validate_model_binding(attrs)
        return attrs

    def _validate_model_binding(self, attrs):
        if not attrs.get("model") and not getattr(self.instance, "model", None):
            raise serializers.ValidationError({"model": "模型不能为空"})


class ModelVendorSerializer(serializers.ModelSerializer):
    # 读取时返回脱敏值
    api_key = serializers.CharField(write_only=True, required=False, allow_blank=True, allow_null=True)
    # PATCH 请求时这些字段应该是可选的
    name = serializers.CharField(required=False)
    vendor_type = serializers.CharField(required=False)

    class Meta:
        model = ModelVendor
        fields = [
            "id",
            "name",
            "vendor_type",
            "protocol_type",
            "api_base",
            "skip_ssl_verify",
            "api_key",
            "enabled",
            "team",
            "description",
            "is_build_in",
        ]

    def get_api_key_display(self, instance):
        # 返回脱敏值，避免被抓包泄露
        return "******" if instance.api_key else ""

    def update(self, instance, validated_data):
        # 前端更新时可能不传 api_key，此时跳过更新，保留原值
        api_key = validated_data.get("api_key")
        if not api_key:
            validated_data.pop("api_key", None)
        return super().update(instance, validated_data)


class ModelVendorTestConnectionSerializer(serializers.Serializer):
    original_id = serializers.IntegerField(required=False, allow_null=True)
    api_base = serializers.CharField(required=True, allow_blank=False)
    api_key = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    skip_ssl_verify = serializers.BooleanField(required=False)
    password_changed = serializers.BooleanField(required=False, default=True)
    protocol_type = serializers.ChoiceField(choices=["openai", "anthropic"], required=False, default="openai")
    vendor_type = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs):
        password_changed = attrs.get("password_changed", True)
        api_key = attrs.get("api_key") or ""
        original_id = attrs.get("original_id")

        if password_changed:
            if not api_key:
                raise serializers.ValidationError({"api_key": "API Key 不能为空"})
            attrs["resolved_api_key"] = api_key
            return attrs

        if not original_id:
            raise serializers.ValidationError({"original_id": "未修改密码时，原供应商ID不能为空"})

        view = self.context["view"]
        vendors = view.get_queryset_by_permission(self.context["request"], view.get_queryset())
        vendor = vendors.filter(id=original_id).first()
        if not vendor:
            raise serializers.ValidationError({"original_id": "原供应商不存在"})

        attrs.setdefault("skip_ssl_verify", vendor.skip_ssl_verify)
        attrs["resolved_api_key"] = vendor.decrypted_api_key
        return attrs
