from apps.opspilot.models import EmbedProvider
from apps.opspilot.serializers.embed_serializer import EmbedProviderSerializer
from apps.opspilot.viewsets.model_provider_view import ModelProviderViewSet


class EmbedProviderViewSet(ModelProviderViewSet):
    serializer_class = EmbedProviderSerializer
    queryset = EmbedProvider.objects.all()
    permission_key = serializer_class.permission_key
