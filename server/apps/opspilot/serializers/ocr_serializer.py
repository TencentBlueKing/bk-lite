from rest_framework import serializers

from apps.opspilot.models import OCRProvider
from apps.opspilot.serializers.model_vendor_serializer import ModelProviderSerializer


class OCRProviderSerializer(ModelProviderSerializer):
    permission_key = "provider.ocr_model"

    class Meta(ModelProviderSerializer.Meta):
        model = OCRProvider

    def _validate_model_binding(self, attrs):
        vendor = attrs.get("vendor") or getattr(self.instance, "vendor", None)
        model = attrs.get("model", getattr(self.instance, "model", None))
        if vendor and getattr(vendor, "vendor_type", "") != "azure" and not model:
            raise serializers.ValidationError({"model": "非 Azure OCR 模型不能为空"})

    def create(self, validated_data):
        validated_data["is_build_in"] = False
        return super().create(validated_data)
