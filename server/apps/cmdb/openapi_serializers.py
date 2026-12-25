"""cmdb 对外暴露专用 serializer（schema 即契约，字段只增不删不改名）。"""

from uuid import UUID

from rest_framework import serializers

from apps.cmdb.constants.constants import PERMISSION_INSTANCES
from apps.core.openapi.serializers import OpenAPIRequestSerializer, PaginatedRequestSerializer


class InstUuidField(serializers.CharField):
    """实例 UUID。

    网关 JSON Schema 只暴露普通 string，避免 ITSM 把 format:uuid 当成变量逻辑类型
    把引用变量筛空。运行时仍校验 UUID 形态。
    """

    def __init__(self, **kwargs):
        kwargs.setdefault("min_length", 1)
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        try:
            return str(UUID(str(value)))
        except (ValueError, AttributeError, TypeError) as exc:
            raise serializers.ValidationError("Must be a valid UUID.") from exc


class CmdbInstanceListSerializer(PaginatedRequestSerializer):
    """查询实例列表（原 /api/open/models/{model_id}/instances）。组织身份只允许由网关注入。"""

    published_examples = ({"model_id": "host", "page": 1, "page_size": 20},)

    model_id = serializers.CharField(help_text="模型标识，精确匹配")
    page_size = serializers.IntegerField(required=False, default=20, help_text="每页默认 20，超过 200 按 200 返回")
    order = serializers.CharField(required=False, default="", allow_blank=True, help_text="排序字段，负号表示降序，留空使用默认顺序")
    filters = serializers.CharField(required=False, default="[]", allow_blank=True, help_text="筛选条件的 JSON 数组字符串，空数组表示不额外过滤")

    def validate_page_size(self, value):
        # 内层 InstanceListQuerySerializer 上限 200；越限钳制，避免落到 BUSINESS_REJECTED。
        return min(max(int(value), 1), 200)


class CmdbModuleDataQuerySerializer(PaginatedRequestSerializer):
    # M1 仅暴露带用户权限过滤的实例分支；PERMISSION_MODEL / PERMISSION_TASK
    # 分支在现有实现中不做按用户过滤，不得经网关暴露
    published_examples = ({"module": "instances", "child_module": "host", "group_id": 7, "page": 1, "page_size": 20},)

    module = serializers.ChoiceField(choices=[PERMISSION_INSTANCES], help_text="查询模块，仅允许实例")
    child_module = serializers.CharField(help_text="目标模型标识")
    group_id = serializers.IntegerField(min_value=1, help_text="实例归属组织 ID，仅在授权范围内查询")
    # 组织锚点（锚点式注入）：JWT 凭据由客户端指定且必须为直属组织，
    # 传非直属组织仅得空结果；API 令牌凭据下网关强制覆盖为绑定组织
    team = serializers.IntegerField(required=False, min_value=1, help_text="直属组织锚点，API 令牌强制使用绑定组织")
    include_children = serializers.BooleanField(required=False, default=False, help_text="是否请求下级组织，受凭据与授权范围限制")


class CmdbCatalogSerializer(PaginatedRequestSerializer):
    published_examples = ({"page": 1, "page_size": 20},)

    page = serializers.IntegerField(required=False, min_value=1, help_text="从 1 开始。两个分页参数均省略时保留原响应")
    page_size = serializers.IntegerField(required=False, min_value=1, help_text="分页默认 20，最大 500")


class CmdbModelIdSerializer(OpenAPIRequestSerializer):
    published_examples = ({"model_id": "host"},)

    model_id = serializers.CharField(help_text="模型标识，精确匹配")


class CmdbInstanceKeySerializer(OpenAPIRequestSerializer):
    published_examples = ({"model_id": "host", "inst_uuid": "11111111-1111-4111-8111-111111111111"},)

    model_id = serializers.CharField(help_text="模型标识，精确匹配")
    inst_uuid = InstUuidField(help_text="实例 UUID")


class CmdbInstanceCreateSerializer(OpenAPIRequestSerializer):
    published_examples = ({"model_id": "host", "attrs": {"inst_name": "web-01"}},)

    model_id = serializers.CharField(help_text="模型标识，精确匹配")
    attrs = serializers.DictField(help_text="按模型属性标识提交的属性值，类型和必填项见 model-attributes")


class CmdbInstanceUpdateSerializer(OpenAPIRequestSerializer):
    published_examples = ({"model_id": "host", "inst_uuid": "11111111-1111-4111-8111-111111111111", "attrs": {"inst_name": "web-01"}},)

    model_id = serializers.CharField(help_text="模型标识，精确匹配")
    inst_uuid = InstUuidField(help_text="实例 UUID")
    attrs = serializers.DictField(help_text="按模型属性标识提交的属性值，类型和必填项见 model-attributes")


class CmdbInstanceBatchCreateSerializer(OpenAPIRequestSerializer):
    published_examples = ({"model_id": "host", "items": [{"inst_name": "web-01"}]},)

    model_id = serializers.CharField(help_text="模型标识，精确匹配")
    items = serializers.ListField(child=serializers.DictField(), min_length=1, max_length=100, help_text="待创建的实例属性集合，属性定义见 model-attributes，最多 100 条")


class CmdbInstanceBatchUpdateSerializer(OpenAPIRequestSerializer):
    published_examples = ({"model_id": "host", "inst_uuids": ["11111111-1111-4111-8111-111111111111"], "update_data": {"inst_name": "web-01"}},)

    model_id = serializers.CharField(help_text="模型标识，精确匹配")
    inst_uuids = serializers.ListField(child=InstUuidField(), min_length=1, max_length=100, help_text="待处理实例的 UUID 列表，最多 100 条")
    update_data = serializers.DictField(help_text="应用于所选实例的属性值，键为模型属性标识")


class CmdbInstanceBatchDeleteSerializer(OpenAPIRequestSerializer):
    published_examples = ({"model_id": "host", "inst_uuids": ["11111111-1111-4111-8111-111111111111"]},)

    model_id = serializers.CharField(help_text="模型标识，精确匹配")
    inst_uuids = serializers.ListField(child=InstUuidField(), min_length=1, max_length=100, help_text="待处理实例的 UUID 列表，最多 100 条")


class CmdbInstanceAssociationCreateSerializer(OpenAPIRequestSerializer):
    published_examples = (
        {
            "model_id": "host",
            "inst_uuid": "11111111-1111-4111-8111-111111111111",
            "model_asst_id": "host_run_host",
            "target_model_id": "host",
            "target_inst_uuid": "22222222-2222-4222-8222-222222222222",
        },
    )

    model_id = serializers.CharField(help_text="模型标识，精确匹配")
    inst_uuid = InstUuidField(help_text="实例 UUID")
    model_asst_id = serializers.CharField(max_length=255, help_text="模型关联标识")
    target_model_id = serializers.CharField(help_text="目标模型标识")
    target_inst_uuid = InstUuidField(help_text="目标实例 UUID")


class CmdbInstanceAssociationDeleteSerializer(OpenAPIRequestSerializer):
    published_examples = (
        {
            "model_id": "host",
            "inst_uuid": "11111111-1111-4111-8111-111111111111",
            "model_asst_id": "host_run_host",
            "dst_inst_uuid": "22222222-2222-4222-8222-222222222222",
        },
    )

    model_id = serializers.CharField(help_text="模型标识，精确匹配")
    inst_uuid = InstUuidField(help_text="实例 UUID")
    dst_inst_uuid = InstUuidField(help_text="要解除关联的目标实例 UUID")
    model_asst_id = serializers.CharField(max_length=255, help_text="模型关联标识")


class CmdbModelPageSerializer(CmdbCatalogSerializer, CmdbModelIdSerializer):
    published_examples = ({"model_id": "host", "page": 1, "page_size": 20},)


class CmdbAssociationPageSerializer(CmdbCatalogSerializer, CmdbInstanceKeySerializer):
    published_examples = ({"model_id": "host", "inst_uuid": "11111111-1111-4111-8111-111111111111", "page": 1, "page_size": 20},)


class CmdbFulltextQuerySerializer(CmdbCatalogSerializer):
    published_examples = ({"search": "web", "page": 1, "page_size": 20},)

    search = serializers.CharField(max_length=200, help_text="全文检索关键词")
    case_sensitive = serializers.BooleanField(required=False, default=False, help_text="是否区分大小写，默认不区分并执行模糊匹配")


class CmdbFulltextByModelQuerySerializer(CmdbFulltextQuerySerializer):
    published_examples = ({"model_id": "host", "search": "web", "page": 1, "page_size": 20},)

    model_id = serializers.CharField(max_length=100, help_text="模型标识，精确匹配")
    page = serializers.IntegerField(required=False, default=1, min_value=1, help_text="从 1 开始的页码")
    page_size = serializers.IntegerField(required=False, default=20, min_value=1, max_value=100, help_text="每页最多 100 条，默认 20")


class CmdbTopoLiteQuerySerializer(OpenAPIRequestSerializer):
    published_examples = ({"inst_uuid": "11111111-1111-4111-8111-111111111111", "depth": 1},)

    inst_uuid = InstUuidField(help_text="实例 UUID")
    depth = serializers.IntegerField(required=False, default=3, min_value=1, max_value=5, help_text="展开的拓扑层数，最多 5 层")


class CmdbTopoExpandQuerySerializer(OpenAPIRequestSerializer):
    published_examples = (
        {"inst_uuid": "11111111-1111-4111-8111-111111111111", "parent_uuids": ["22222222-2222-4222-8222-222222222222"], "depth": 1},
    )

    inst_uuid = InstUuidField(help_text="实例 UUID")
    parent_uuids = serializers.ListField(child=InstUuidField(), required=False, help_text="已展示的父节点 UUID 列表，展开时排除")
    depth = serializers.IntegerField(required=False, default=2, min_value=1, max_value=5, help_text="展开的拓扑层数，最多 5 层")
