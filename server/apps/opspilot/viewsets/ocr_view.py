from apps.opspilot.models import OCRProvider
from apps.opspilot.serializers.ocr_serializer import OCRProviderSerializer
from apps.opspilot.viewsets.model_provider_view import ModelProviderViewSet


class OCRProviderViewSet(ModelProviderViewSet):
    serializer_class = OCRProviderSerializer
    queryset = OCRProvider.objects.all()
    permission_key = serializer_class.permission_key
