from apps.opspilot.models import RerankProvider
from apps.opspilot.serializers.rerank_serializer import RerankProviderSerializer
from apps.opspilot.viewsets.model_provider_view import ModelProviderViewSet


class RerankProviderViewSet(ModelProviderViewSet):
    serializer_class = RerankProviderSerializer
    queryset = RerankProvider.objects.all()
    permission_key = serializer_class.permission_key
