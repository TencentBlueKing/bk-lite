"""CMDB 公共属性。模型自定义属性由 model-attributes 提供字典。"""

from rest_framework import serializers

from apps.core.openapi.serializers import PageResponseSerializer


class ModuleItem(serializers.Serializer):
    id = serializers.CharField(help_text="实例 UUID")
    name = serializers.CharField(allow_blank=True, help_text="实例显示名称，未命名时为空")
    ip = serializers.CharField(required=False, help_text="实例 IP，未配置时省略")


class ModulePage(PageResponseSerializer):
    published_examples = ({"count": 1, "items": [{"id": "11111111-1111-4111-8111-111111111111", "name": "web-01"}], "page": 1, "page_size": 20},)

    items = ModuleItem(many=True, help_text="可选实例")


class CatalogPage(PageResponseSerializer):
    legacy_array = True


class Classification(serializers.Serializer):
    classification_id = serializers.CharField(help_text="分类标识")
    classification_name = serializers.CharField(help_text="分类显示名")
    order = serializers.IntegerField(required=False, help_text="分类展示顺序")
    is_visible = serializers.BooleanField(required=False, help_text="是否可见")
    exist_model = serializers.BooleanField(required=False, help_text="该分类是否含模型")
    _id = serializers.IntegerField(required=False, help_text="内部分类节点 ID，不作为业务标识")


class Classifications(CatalogPage):
    published_examples = ({"count": 1, "items": [{"classification_id": "compute", "classification_name": "计算"}], "page": 1, "page_size": 20},)

    items = Classification(many=True, help_text="至少有一个可见模型的分类")


class Model(serializers.Serializer):
    published_examples = ({"model_id": "host", "model_name": "主机", "classification_id": "compute"},)

    model_id = serializers.CharField(help_text="模型唯一标识")
    model_name = serializers.CharField(required=False, help_text="模型显示名")
    classification_id = serializers.CharField(required=False, help_text="所属分类标识")
    is_visible = serializers.BooleanField(required=False, help_text="是否在业务目录展示")
    order = serializers.IntegerField(required=False, help_text="模型展示顺序")
    group = serializers.ListField(child=serializers.IntegerField(), required=False, help_text="模型所属权限组 ID")
    attrs = serializers.CharField(required=False, allow_blank=True, help_text="原始属性定义 JSON，属性字典请使用 model-attributes")


class Models(CatalogPage):
    published_examples = (
        {"count": 1, "items": [{"model_id": "host", "model_name": "主机", "classification_id": "compute"}], "page": 1, "page_size": 20},
    )

    items = Model(many=True, help_text="可见模型列表")


class Attribute(serializers.Serializer):
    attr_id = serializers.CharField(help_text="属性标识，作为 attrs 中的键")
    attr_name = serializers.CharField(required=False, help_text="属性显示名")
    attr_type = serializers.CharField(help_text="属性类型标识，决定实例属性值格式")
    editable = serializers.BooleanField(required=False, help_text="是否允许修改")
    is_required = serializers.BooleanField(required=False, help_text="原始必填标记")
    required = serializers.BooleanField(help_text="创建实例时是否必填")
    is_display_field = serializers.BooleanField(required=False, help_text="是否只读的展示计算字段")
    is_unique = serializers.BooleanField(required=False, help_text="是否有唯一性约束")
    option = serializers.JSONField(required=False, allow_null=True, help_text="枚举或选项定义，按属性类型返回数组或对象")
    default = serializers.JSONField(required=False, allow_null=True, help_text="默认值，格式由属性类型决定")


class Attributes(CatalogPage):
    published_examples = ({"count": 1, "items": [{"attr_id": "inst_name", "attr_type": "str", "required": True}], "page": 1, "page_size": 20},)

    items = Attribute(many=True, help_text="模型属性定义")


class ModelAssociation(serializers.Serializer):
    model_asst_id = serializers.CharField(help_text="模型关联标识")
    src_model_id = serializers.CharField(help_text="源模型标识")
    dst_model_id = serializers.CharField(help_text="目标模型标识")
    asst_id = serializers.CharField(required=False, help_text="关联类型 ID")
    mapping = serializers.CharField(required=False, help_text="关联基数或映射类型")
    _id = serializers.IntegerField(required=False, help_text="内部关联定义 ID，不作为业务标识")


class ModelAssociations(CatalogPage):
    published_examples = (
        {"count": 1, "items": [{"model_asst_id": "host_run_host", "src_model_id": "host", "dst_model_id": "host"}], "page": 1, "page_size": 20},
    )

    items = ModelAssociation(many=True, help_text="模型关联定义")


class Instance(serializers.Serializer):
    published_examples = ({"model_id": "host", "inst_uuid": "11111111-1111-4111-8111-111111111111", "inst_name": "web-01", "organization": [7]},)

    inst_uuid = serializers.CharField(help_text="实例 UUID")
    model_id = serializers.CharField(help_text="所属模型标识，其他业务属性按该模型的 model-attributes 解释")
    inst_name = serializers.CharField(required=False, allow_blank=True, help_text="实例名称")
    organization = serializers.ListField(child=serializers.IntegerField(), required=False, help_text="归属组织 ID 列表")
    monitor_id = serializers.CharField(required=False, help_text="关联监控实例标识，无关联时省略")
    creator = serializers.CharField(required=False, allow_blank=True, help_text="创建人用户名")
    created_at = serializers.CharField(required=False, allow_blank=True, help_text="创建时间，保留源记录的时间文本和时区")
    updated_at = serializers.CharField(required=False, allow_blank=True, help_text="最后更新时间，保留源记录的时间文本和时区")


class Instances(PageResponseSerializer):
    published_examples = (
        {
            "count": 1,
            "items": [{"model_id": "host", "inst_uuid": "11111111-1111-4111-8111-111111111111", "inst_name": "web-01", "organization": [7]}],
            "page": 1,
            "page_size": 20,
        },
    )

    items = Instance(many=True, help_text="有查看权限的实例")


class SearchResults(Instances):
    legacy_array = True


class ModelResults(Instances):
    published_examples = (
        {
            "model_id": "host",
            "total": 1,
            "data": [{"model_id": "host", "inst_uuid": "11111111-1111-4111-8111-111111111111", "inst_name": "web-01", "organization": [7]}],
            "count": 1,
            "items": [{"model_id": "host", "inst_uuid": "11111111-1111-4111-8111-111111111111", "inst_name": "web-01", "organization": [7]}],
            "page": 1,
            "page_size": 20,
        },
    )

    model_id = serializers.CharField(help_text="本页所属模型标识")
    total = serializers.IntegerField(help_text="命中实例数，兼容字段，同 count")
    data = Instance(many=True, help_text="兼容旧调用的本页实例，同 items")


class ModelCount(serializers.Serializer):
    model_id = serializers.CharField(help_text="模型标识")
    count = serializers.IntegerField(help_text="当前模型命中的可见实例数")


class SearchStats(serializers.Serializer):
    published_examples = (
        {
            "total": 1,
            "model_stats": [{"model_id": "host", "count": 1}],
            "count": 1,
            "items": [{"model_id": "host", "count": 1}],
            "page": 1,
            "page_size": 20,
        },
    )

    total = serializers.IntegerField(help_text="所有可见模型的命中实例总数")
    model_stats = ModelCount(many=True, help_text="按模型分组的命中统计，显式分页时仅含当前页")
    items = ModelCount(many=True, required=False, help_text="显式分页时返回，与 model_stats 一致")
    count = serializers.IntegerField(required=False, help_text="显式分页时返回命中的模型数")
    page = serializers.IntegerField(required=False, help_text="显式分页时返回当前页，从 1 开始")
    page_size = serializers.IntegerField(required=False, help_text="显式分页时返回每页最大模型数")


class Deleted(serializers.Serializer):
    published_examples = ({"deleted": ["11111111-1111-4111-8111-111111111111"]},)

    deleted = serializers.ListField(child=serializers.CharField(), help_text="成功删除的实例 UUID 列表")


class Created(serializers.Serializer):
    published_examples = (
        {"created": [{"model_id": "host", "inst_uuid": "11111111-1111-4111-8111-111111111111", "inst_name": "web-01", "organization": [7]}]},
    )

    created = Instance(many=True, help_text="成功创建的实例")


class Updated(serializers.Serializer):
    published_examples = (
        {"updated": [{"model_id": "host", "inst_uuid": "11111111-1111-4111-8111-111111111111", "inst_name": "web-01", "organization": [7]}]},
    )

    updated = Instance(many=True, help_text="成功更新的实例")


class Association(serializers.Serializer):
    published_examples = (
        {
            "model_asst_id": "host_run_host",
            "src_inst_uuid": "11111111-1111-4111-8111-111111111111",
            "dst_inst_uuid": "22222222-2222-4222-8222-222222222222",
        },
    )

    model_asst_id = serializers.CharField(help_text="模型关联标识")
    src_inst_uuid = serializers.CharField(help_text="源实例 UUID")
    dst_inst_uuid = serializers.CharField(help_text="目标实例 UUID")


class Related(serializers.Serializer):
    model_asst_id = serializers.CharField(help_text="模型关联标识")
    inst_list = Instance(many=True, help_text="该关联下的可见实例")


class RelatedPage(CatalogPage):
    published_examples = (
        {
            "count": 1,
            "items": [
                {
                    "model_asst_id": "host_run_host",
                    "inst_list": [
                        {"model_id": "host", "inst_uuid": "22222222-2222-4222-8222-222222222222", "inst_name": "web-01", "organization": [7]}
                    ],
                }
            ],
            "page": 1,
            "page_size": 20,
        },
    )

    items = Related(many=True, help_text="按模型关联分组的可见实例")


class Node(serializers.Serializer):
    inst_uuid = serializers.CharField(required=False, help_text="拓扑节点实例 UUID")
    inst_name = serializers.CharField(required=False, allow_blank=True, help_text="节点名称")
    model_id = serializers.CharField(required=False, help_text="节点模型标识")
    model_name = serializers.CharField(required=False, allow_blank=True, help_text="模型显示名")
    children = serializers.ListField(child=serializers.DictField(), required=False, help_text="下一层可见节点，字段与当前节点相同，叶节点为空")


class Topology(serializers.Serializer):
    published_examples = (
        {"src_result": {"inst_uuid": "11111111-1111-4111-8111-111111111111", "model_id": "host", "children": []}, "dst_result": {}},
    )

    src_result = Node(help_text="源方向拓扑树，无可见节点时为空对象")
    dst_result = Node(help_text="目标方向拓扑树，无可见节点时为空对象")
