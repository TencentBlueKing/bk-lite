"""暴露专用 serializer 基类。

契约要求（design.md 3.4.2 / 3.8）：
- 暴露函数必须使用暴露专用 serializer，schema 之外的字段一律拒绝，
  客户端因此没有任何途径把身份字段混入请求；
- 分页统一 page（1-based）/ page_size（默认 20、上限 500），越限钳制而非报错。
"""

from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone
from rest_framework import serializers

DISPLAY_TIMEZONE = ZoneInfo("Asia/Shanghai")


def aware_display_datetime(value):
    """带偏移的时刻保持原瞬间。没有时区时按展示时区解释，不按进程 UTC。"""
    if value is None or timezone.is_aware(value):
        return value
    return timezone.make_aware(value, DISPLAY_TIMEZONE)


class OpenAPIDateTimeField(serializers.DateTimeField):
    """对外时间。Z 和带偏移的值保持原瞬间，不带时区的钟面按展示时区。"""

    def default_timezone(self):
        if not settings.USE_TZ:
            return None
        return DISPLAY_TIMEZONE


class OpenAPIRequestSerializer(serializers.Serializer):
    """未知字段一律拒绝的请求基类。"""

    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = set(data) - set(self.fields)
            if unknown:
                raise serializers.ValidationError({name: ["unknown field"] for name in sorted(unknown)})
        return super().to_internal_value(data)


class PaginatedRequestSerializer(OpenAPIRequestSerializer):
    page = serializers.IntegerField(required=False, default=1, help_text="页码，从 1 开始。")
    page_size = serializers.IntegerField(required=False, default=20, help_text="每页记录数，默认 20，超过 500 按 500 返回。")

    def validate_page(self, value):
        return max(int(value), 1)

    def validate_page_size(self, value):
        return min(max(int(value), 1), 500)


class PageResponseSerializer(serializers.Serializer):
    count = serializers.IntegerField(min_value=0, help_text="符合查询条件且有权查看的记录总数。")
    page = serializers.IntegerField(min_value=1, help_text="当前页码，从 1 开始。")
    page_size = serializers.IntegerField(min_value=1, max_value=500, help_text="本次生效的每页记录数上限。")
