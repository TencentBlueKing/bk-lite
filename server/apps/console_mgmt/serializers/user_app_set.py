from rest_framework import serializers

from apps.console_mgmt.models import UserAppSet


class AppConfigItemSerializer(serializers.Serializer):
    """保存边界：每项必须是对象且带可解析的整数 id。"""

    id = serializers.IntegerField()


class UserAppSetSerializer(serializers.ModelSerializer):
    """用户应用配置集序列化器。库中 app_config_list 为有序整数 ID。"""

    app_config_list = serializers.ListField(child=serializers.IntegerField())

    class Meta:
        model = UserAppSet
        fields = ["id", "username", "domain", "app_config_list"]
        read_only_fields = ["id"]
