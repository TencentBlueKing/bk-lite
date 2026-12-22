from apps.opspilot.models import RerankProvider
from apps.opspilot.serializers.model_vendor_serializer import ModelProviderSerializer


class RerankProviderSerializer(ModelProviderSerializer):
    permission_key = "provider.rerank_model"

    class Meta(ModelProviderSerializer.Meta):
        model = RerankProvider
