"""补丁管理对外暴露专用 serializer（schema 即契约，字段只增不删不改名）。"""

from rest_framework import serializers

from apps.core.openapi.serializers import PageResponseSerializer, PaginatedRequestSerializer


class ModuleDataQuerySerializer(PaginatedRequestSerializer):
    published_examples = [{"module": "patch_target", "group_id": 1, "page": 1, "page_size": 20}]

    module = serializers.ChoiceField(choices=["patch_target"], help_text="资源类型，patch_target 表示补丁目标")
    child_module = serializers.CharField(required=False, allow_blank=True, default="", help_text="兼容参数，当前无需填写")
    group_id = serializers.IntegerField(min_value=1, help_text="授权范围内的组织 ID，不自动包含子组织")


class PatchTargetItemSerializer(serializers.Serializer):
    id = serializers.IntegerField(help_text="补丁目标 ID")
    name = serializers.CharField(help_text="补丁目标名称")


class ModuleDataResponseSerializer(PageResponseSerializer):
    published_examples = [{"page": 1, "page_size": 20, "count": 1, "items": [{"id": 7, "name": "host-a"}]}]

    items = PatchTargetItemSerializer(many=True, help_text="当前页的目标，按目标 ID 升序")
