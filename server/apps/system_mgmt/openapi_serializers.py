"""system_mgmt 对外暴露专用 serializer（schema 即契约，字段只增不删不改名）。"""

from rest_framework import serializers

from apps.core.openapi.serializers import OpenAPIRequestSerializer, PageResponseSerializer, PaginatedRequestSerializer
from apps.system_mgmt.services.notification_tag import parse_tag_tokens

_USER_SELECTORS = ("user_id", "username", "usernames", "search")
_DIRECTORY_PAGE_SIZE_DEFAULT = 200
_DIRECTORY_PAGE_SIZE_MAX = 500
_USERNAMES_MAX = 100


class StrictBooleanField(serializers.BooleanField):
    """只接受 JSON 布尔或字面 true/false，拒绝 1/True/yes 等宽松值。"""

    def to_internal_value(self, data):
        if data is True or data is False:
            return data
        if data in ("true", "false"):
            return data == "true"
        self.fail("invalid", input=data)


class DirectoryPageSerializer(OpenAPIRequestSerializer):
    page = serializers.IntegerField(required=False, default=1, min_value=1, help_text="页码，从 1 开始")
    page_size = serializers.IntegerField(required=False, default=_DIRECTORY_PAGE_SIZE_DEFAULT, min_value=1, help_text="每页数量，兼容默认 200，最多 500")
    group_id = serializers.IntegerField(required=False, allow_null=True, min_value=1, help_text="授权范围内的组织 ID，留空时按调用身份确定范围")
    include_children = StrictBooleanField(required=False, default=False, help_text="是否包含有权访问的下级组织，默认不包含")

    def validate_page_size(self, value):
        return min(int(value), _DIRECTORY_PAGE_SIZE_MAX)


class SystemMgmtGroupsQuerySerializer(DirectoryPageSerializer):
    """组织目录查询。组织身份只允许由网关注入。"""

    published_examples = [{"page": 1, "page_size": 20}]


class SystemMgmtNotificationChannelQuerySerializer(DirectoryPageSerializer):
    """当前组织可外部投递的通知渠道。组织身份只允许由网关注入。"""

    published_examples = [{"page": 1, "page_size": 20}]

    tag = serializers.CharField(required=False, allow_blank=True, default="", help_text="多个标签用逗号分隔，命中任意一项即返回")

    def validate_tag(self, value):
        text = str(value or "").strip()
        if not text:
            return []
        return parse_tag_tokens([part.strip() for part in text.split(",") if part.strip()])


class _PublishedJSONField(serializers.JSONField):
    """校验仍接受任意 JSON。published_schema 只写进对外文档。"""

    def __init__(self, *args, published_schema=None, **kwargs):
        self.published_schema = published_schema
        super().__init__(*args, **kwargs)


_EMAIL_ATTACHMENT_PUBLISHED_SCHEMA = {
    "type": "array",
    "maxItems": 1,
    "items": {
        "type": "object",
        "properties": {
            "filename": {"description": "附件文件名，不含目录路径", "type": "string", "minLength": 1, "maxLength": 200},
            "content": {"description": "裸 Base64 编码的附件内容，不含 data: 前缀", "type": "string", "maxLength": 2621440},
        },
        "required": ["filename", "content"],
        "additionalProperties": False,
    },
}


class SystemMgmtNotificationSendSerializer(OpenAPIRequestSerializer):
    """向目录中的渠道投递一条消息。附件只在邮件渠道由处理函数检查，不暴露渠道配置。"""

    published_examples = [{"channel_id": 1, "channel_type": "email", "receivers": ["7"], "content": "通知示例"}]

    channel_id = serializers.IntegerField(min_value=1, help_text="通知渠道 ID，需与 channel_type 对应")
    channel_type = serializers.CharField(max_length=30, help_text="通知渠道类型，使用渠道目录返回值")
    title = serializers.CharField(required=False, allow_blank=True, default="", max_length=512, help_text="消息标题，未填写时为空")
    content = serializers.CharField(max_length=20000, help_text="投递消息的正文，不可为空白")
    receivers = serializers.ListField(
        child=serializers.CharField(allow_blank=False, max_length=150),
        min_length=1,
        max_length=100,
        help_text="接收人列表，system_user 提交用户 ID 字符串，free_text 提交文本，不能重复",
    )
    template_params = serializers.JSONField(required=False, allow_null=True, help_text="按渠道 send_parameters 提交模板参数，腾讯云为字符串数组，阿里云为键值对象，无变量时可省略")
    attachments = _PublishedJSONField(
        required=False, allow_null=True, published_schema=_EMAIL_ATTACHMENT_PUBLISHED_SCHEMA, help_text="仅邮件渠道支持一个附件，其他渠道忽略"
    )
    group_id = serializers.IntegerField(required=False, allow_null=True, min_value=1, help_text="授权范围内的组织 ID，留空时按调用身份确定范围")
    include_children = StrictBooleanField(required=False, default=False, help_text="是否包含有权访问的下级组织，默认不包含")

    def validate_content(self, value):
        if not str(value).strip():
            raise serializers.ValidationError("content must not be blank")
        return value

    def validate_receivers(self, value):
        if len(set(value)) != len(value):
            raise serializers.ValidationError("receivers must be unique")
        return value


class NotificationSendParameterSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=32, help_text="发送参数名")
    type = serializers.CharField(max_length=16, help_text="发送参数的值类型")
    required = serializers.BooleanField(help_text="是否必填")
    description = serializers.CharField(help_text="发送参数说明")


class NotificationChannelItemSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1, help_text="渠道 ID，需结合 channel_type 定位渠道")
    name = serializers.CharField(max_length=100, help_text="渠道名称")
    channel_type = serializers.CharField(max_length=30, help_text="通知渠道类型，使用渠道目录返回值")
    description = serializers.CharField(allow_blank=True, help_text="渠道说明，空字符串表示无说明")
    delivery_mode = serializers.CharField(max_length=32, help_text="投递方式，按渠道能力确定")
    recipient_mode = serializers.CharField(max_length=32, help_text="接收人类型，system_user 表示平台账号")
    availability = serializers.CharField(max_length=32, help_text="渠道可用状态，available 可用，unavailable 不可用")
    send_parameters = NotificationSendParameterSerializer(many=True, help_text="当前渠道投递时可用的参数定义")
    tag = serializers.ListField(child=serializers.CharField(), allow_empty=True, help_text="渠道的标签列表，无标签时为空数组")


def _directory_example(row):
    return {"page": 1, "page_size": 20, "count": 1, "items": [row], "results": [row]}


class NotificationChannelPageResponseSerializer(PageResponseSerializer):
    published_examples = [{"count": 0, "page": 1, "page_size": 20, "items": [], "results": []}]

    items = NotificationChannelItemSerializer(many=True, help_text="当前页渠道，按渠道 ID 和类型升序")
    results = NotificationChannelItemSerializer(many=True, help_text="本页渠道列表，兼容原有调用")


class NotificationSendResponseSerializer(serializers.Serializer):
    published_examples = [{"channel_id": 1, "channel_type": "email", "delivery_code": "delivered"}]

    channel_id = serializers.IntegerField(min_value=1, help_text="通知渠道 ID，需与 channel_type 对应")
    channel_type = serializers.CharField(max_length=30, help_text="通知渠道类型，使用渠道目录返回值")
    delivery_code = serializers.CharField(max_length=64, help_text="delivered 表示渠道已接受投递")


class SystemMgmtUsersQuerySerializer(DirectoryPageSerializer):
    """用户目录查询。组织身份只允许由网关注入。"""

    published_examples = [{"page": 1, "page_size": 20, "search": "demo"}]

    user_id = serializers.RegexField(regex=r"^[1-9][0-9]*$", required=False, help_text="精确匹配用户 ID，与 username、usernames、search 互斥")
    username = serializers.CharField(required=False, allow_blank=False, max_length=100, help_text="精确匹配用户名，与 user_id、usernames、search 互斥")
    usernames = serializers.CharField(required=False, allow_blank=False, max_length=4096, help_text="逗号分隔的用户名，精确匹配，去重后最多 100 个，与其他检索条件互斥")
    search = serializers.CharField(required=False, allow_blank=False, max_length=128, help_text="模糊匹配用户名、显示名或邮箱，不与 ID 或用户名选择器同时使用")
    disabled = StrictBooleanField(required=False, help_text="是否已禁用，省略时包含两种状态")

    def validate_usernames(self, value):
        names = []
        seen = set()
        for item in str(value).split(","):
            name = item.strip()
            if not name or name in seen:
                continue
            seen.add(name)
            names.append(name)
        if not names:
            raise serializers.ValidationError("usernames must contain at least one username")
        if len(names) > _USERNAMES_MAX:
            raise serializers.ValidationError(f"usernames at most {_USERNAMES_MAX}")
        return names

    def validate(self, attrs):
        present = [name for name in _USER_SELECTORS if name in attrs]
        if len(present) > 1:
            raise serializers.ValidationError("at most one of user_id, username, usernames, search")
        return attrs


class SystemMgmtOpenApiCatalogQuerySerializer(PaginatedRequestSerializer):
    """不传分页参数时保留原有完整目录。调用人由网关注入。"""

    published_examples = [{"page": 1, "page_size": 20}, {}]

    page = serializers.IntegerField(required=False, help_text="页码，从 1 开始。两个分页参数都省略时返回完整可见目录")
    page_size = serializers.IntegerField(required=False, help_text="分页时每页数量默认 20，最多 500")


class DirectoryUserResponseSerializer(serializers.Serializer):
    id = serializers.CharField(help_text="用户 ID 字符串")
    username = serializers.CharField(help_text="登录用户名")
    domain = serializers.CharField(allow_blank=True, help_text="账号所属域")
    display_name = serializers.CharField(allow_blank=True, help_text="用户显示名称")
    email = serializers.CharField(allow_blank=True, help_text="电子邮箱，空字符串表示未填写")
    phone = serializers.CharField(allow_blank=True, help_text="电话号码，空字符串表示未填写")
    disabled = serializers.BooleanField(help_text="账号是否已禁用")
    locale = serializers.CharField(allow_blank=True, help_text="用户语言设置")
    timezone = serializers.CharField(allow_blank=True, help_text="用户时区")
    group_list = serializers.ListField(child=serializers.CharField(), help_text="可见组织 ID 字符串列表")
    role_list = serializers.ListField(child=serializers.CharField(), help_text="直接分配的角色 ID 字符串列表")
    job_title = serializers.CharField(allow_blank=True, help_text="职位名称")
    employee_no = serializers.CharField(allow_blank=True, help_text="员工编号")
    manager_id = serializers.CharField(allow_null=True, help_text="直属上级的用户 ID，无上级时为空")
    employment_status = serializers.CharField(allow_blank=True, help_text="任职状态")
    is_superuser = serializers.BooleanField(help_text="是否拥有平台超级管理员权限，含组织继承")


class DirectoryGroupResponseSerializer(serializers.Serializer):
    id = serializers.CharField(help_text="组织 ID 字符串")
    name = serializers.CharField(help_text="组织名称")
    parent_id = serializers.CharField(allow_null=True, help_text="父组织 ID，无父组织或父组织不可见时为空")
    is_virtual = serializers.BooleanField(help_text="是否为虚拟组织")


class UserPageResponseSerializer(PageResponseSerializer):
    published_examples = [
        _directory_example(
            {
                "id": "7",
                "username": "demo",
                "domain": "example.org",
                "display_name": "示例用户",
                "email": "demo@example.org",
                "phone": "",
                "disabled": False,
                "locale": "zh-Hans",
                "timezone": "Asia/Shanghai",
                "group_list": ["1"],
                "role_list": [],
                "job_title": "",
                "employee_no": "",
                "manager_id": None,
                "employment_status": "",
                "is_superuser": False,
            }
        )
    ]

    items = DirectoryUserResponseSerializer(many=True, help_text="本页用户，按 ID 升序")
    results = DirectoryUserResponseSerializer(many=True, help_text="兼容字段，与 items 相同")


class GroupPageResponseSerializer(PageResponseSerializer):
    published_examples = [_directory_example({"id": "1", "name": "运维", "parent_id": None, "is_virtual": False})]

    items = DirectoryGroupResponseSerializer(many=True, help_text="本页组织，按 ID 升序")
    results = DirectoryGroupResponseSerializer(many=True, help_text="兼容字段，与 items 相同")


class BuiltinEndpointResponseSerializer(serializers.Serializer):
    path = serializers.CharField(help_text="相对于 /openapi/v1/ 的接口路径")
    method = serializers.CharField(help_text="请求的 HTTP 方法")
    summary = serializers.CharField(allow_blank=True, help_text="接口用途")
    request_schema = serializers.DictField(help_text="由各接口定义的请求 JSON Schema，properties 为字段定义")


class BuiltinCatalogResponseSerializer(serializers.Serializer):
    published_examples = [{"count": 0, "page": 1, "page_size": 20, "items": [], "endpoints": []}, {"endpoints": []}]

    endpoints = BuiltinEndpointResponseSerializer(many=True, help_text="按内置名单顺序排列的可见接口，指定分页参数时仅返回本页")
    items = BuiltinEndpointResponseSerializer(many=True, required=False, help_text="仅分页时返回，内容与本页 endpoints 一致")
    count = serializers.IntegerField(required=False, min_value=0, help_text="仅分页时返回，当前用户有权调用的内置接口总数")
    page = serializers.IntegerField(required=False, min_value=1, help_text="仅分页时返回，当前页码")
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=500, help_text="仅分页时返回，每页接口数量上限")
