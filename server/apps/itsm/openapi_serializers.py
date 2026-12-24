from rest_framework import serializers

from apps.core.openapi.serializers import OpenAPIRequestSerializer


class TicketCreateRequestSerializer(OpenAPIRequestSerializer):
    workflow_key = serializers.CharField(max_length=64)
    title = serializers.CharField(max_length=200)


class TicketOperateRequestSerializer(OpenAPIRequestSerializer):
    ticket_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    action = serializers.CharField(max_length=32)
    task_id = serializers.IntegerField(required=False, min_value=1, max_value=2**63 - 1)


class TicketItemSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    sn = serializers.CharField()
    title = serializers.CharField()


class TicketPageSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    items = TicketItemSerializer(many=True)


class CatalogItemSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    key = serializers.CharField()
    name = serializers.CharField()


class CatalogPageSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    items = CatalogItemSerializer(many=True)


class TicketCreatedSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    sn = serializers.CharField()


class TicketOperatedSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    status = serializers.CharField(allow_blank=True)
