from apps.opspilot.models import EmbedProvider
from apps.opspilot.serializers.model_vendor_serializer import ModelProviderSerializer


class EmbedProviderSerializer(ModelProviderSerializer):
    permission_key = "provider.embed_model"

    class Meta(ModelProviderSerializer.Meta):
        model = EmbedProvider
