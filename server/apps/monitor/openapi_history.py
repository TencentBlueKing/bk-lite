"""按授权实例分页的指标历史。网关只返回观测值和公开维度。"""

from rest_framework import serializers

from apps.core.openapi.serializers import OpenAPIDateTimeField, OpenAPIRequestSerializer, PaginatedRequestSerializer, aware_display_datetime
from apps.monitor.nats import monitor
from apps.monitor.services.host_dashboard import resolve_instance_storage_ids, unresolved_monitor_instance_message
from apps.monitor.services.metrics import Metrics, MetricsQueryBudgetExceeded


class MetricHistoryQuerySerializer(PaginatedRequestSerializer):
    published_examples = [{"monitor_obj_id": 1, "metric": "cpu_usage", "start": "2026-01-01T00:00:00Z", "end": "2026-01-15T00:00:00Z", "step": "2h"}]
    monitor_obj_id = serializers.IntegerField(min_value=1, help_text="监控对象 ID，取自对象目录")
    metric = serializers.CharField(max_length=200, help_text="该对象下的指标名称，精确匹配所有同名定义")
    instance_ids = serializers.ListField(
        child=serializers.CharField(max_length=200, help_text="实例 ID、名称或 IP"),
        required=False,
        allow_empty=False,
        max_length=100,
        help_text="可选实例列表，逗号分隔。省略时遍历全部可见实例",
    )
    start = OpenAPIDateTimeField(help_text="采样起点（含），ISO 8601，无时区时按北京时间")
    end = OpenAPIDateTimeField(help_text="采样终点（含），ISO 8601，无时区时按北京时间。下一段从最后一个网格点加一步开始")
    step = serializers.CharField(max_length=16, help_text="正整数秒或带单位的间隔，如 5m、2h、1d。按该间隔从起点采样")
    page = serializers.IntegerField(required=False, default=1, min_value=1, max_value=2147483647, help_text="按实例 ID 升序分页，从 1 开始")
    page_size = serializers.IntegerField(required=False, default=20, min_value=1, help_text="每页实例数，超过 500 时按 500 处理")

    def validate_step(self, value):
        try:
            Metrics.parse_step_to_seconds(value)
        except ValueError as exc:
            raise serializers.ValidationError("步长必须为正整数秒或合法时间间隔") from exc
        return value

    def validate(self, attrs):
        if attrs["end"] <= attrs["start"]:
            raise serializers.ValidationError({"end": "结束时间必须晚于开始时间"})
        return attrs


class MetricHistoryPointResponseSerializer(OpenAPIRequestSerializer):
    timestamp = serializers.FloatField(help_text="观测时刻，UTC Unix 时间戳，单位为秒")
    value = serializers.CharField(help_text="指标值原文，单位见指标目录。NaN 和无穷值为无效样本")


class MetricHistorySeriesResponseSerializer(OpenAPIRequestSerializer):
    labels = serializers.DictField(
        child=serializers.CharField(help_text="维度对应的标签值"),
        help_text="公开维度。path 为挂载点，device 为设备，fstype 为文件系统类型，未上报的维度省略",
    )
    points = MetricHistoryPointResponseSerializer(many=True, help_text="按时间升序排列的采样点，缺失点不补零")


class MetricHistoryItemResponseSerializer(OpenAPIRequestSerializer):
    instance_id = serializers.CharField(help_text="授权实例的存储 ID")
    series = MetricHistorySeriesResponseSerializer(many=True, help_text="该实例各维度的序列，无数据时为空列表")


class MetricHistoryResponseSerializer(OpenAPIRequestSerializer):
    published_examples = [
        {
            "count": 1,
            "page": 1,
            "page_size": 20,
            "items": [{"instance_id": "host-a", "series": [{"labels": {}, "points": [{"timestamp": 1767225600, "value": "80"}]}]}],
            "skipped_instance_ids": [],
        }
    ]
    count = serializers.IntegerField(help_text="符合筛选条件的授权实例总数，包含没有采样点的实例")
    page = serializers.IntegerField(help_text="当前页码，从 1 开始")
    page_size = serializers.IntegerField(help_text="本次生效的每页实例数上限")
    items = MetricHistoryItemResponseSerializer(many=True, help_text="本页授权实例及其序列，超出末页时为空列表")
    skipped_instance_ids = serializers.ListField(child=serializers.CharField(help_text="未识别的输入项"), help_text="未识别或无权限的请求项，仅回显输入，不区分原因")


def _page(queryset, requested, page, page_size):
    start = (page - 1) * page_size
    if not requested:
        count = queryset.count()
        return count, list(queryset.values_list("id", flat=True)[start : start + page_size]), []
    candidates = monitor._limit_queryset_to_requested_instances(queryset, requested)[: Metrics.RANGE_QUERY_MAX_SERIES + 1]
    if len(candidates) > Metrics.RANGE_QUERY_MAX_SERIES:
        raise ValueError("匹配实例过多，请缩小筛选范围或分批指定实例 ID")
    ids, skipped = resolve_instance_storage_ids({str(item.id): item for item in candidates}, requested)
    if not ids:
        raise ValueError(unresolved_monitor_instance_message(skipped))
    return len(ids), sorted(ids)[start : start + page_size], skipped


def query_metric_history(*, monitor_obj_id, metric, start, end, step, instance_ids, page, page_size, team, actor):
    queries, authorized, error = monitor.metric_history_scope(monitor_obj_id, metric, actor)
    if error:
        return error
    authorized = authorized.filter(monitorinstanceorganization__organization__in=team).distinct().order_by("id")
    try:
        count, selected, skipped = _page(authorized, instance_ids, page, page_size)
    except ValueError as exc:
        return {"result": False, "message": str(exc)}
    try:
        rows = monitor._query_trend_series(
            queries,
            selected,
            aware_display_datetime(start).timestamp(),
            aware_display_datetime(end).timestamp(),
            step,
            monitor_obj_id=monitor_obj_id,
            report=True,
        )
    except MetricsQueryBudgetExceeded as exc:
        return {"result": False, "message": exc.message}
    except (monitor.MetricTrendQueryError, ValueError):
        return {"result": False, "message": "指标历史查询失败"}
    grouped = {str(instance_id): [] for instance_id in selected}
    total_points = 0
    for row in rows:
        labels = row["metric"]
        series = grouped.get(labels["instance_id"])
        if series is None:
            continue
        values = row.get("values") or ()
        total_points += len(values)
        if len(values) > Metrics.RANGE_QUERY_MAX_POINTS_PER_SERIES or total_points > Metrics.RANGE_QUERY_MAX_TOTAL_POINTS:
            return {"result": False, "message": "指标历史超过服务端预算，请缩短时间范围、减少实例或增大查询步长"}
        series.append(
            {
                "labels": {key: str(labels[key]) for key in ("path", "device", "fstype") if labels.get(key)},
                "points": [{"timestamp": ts, "value": str(value)} for ts, value in values],
            }
        )
    return {
        "count": count,
        "page": page,
        "page_size": page_size,
        "items": [{"instance_id": key, "series": series} for key, series in grouped.items()],
        "skipped_instance_ids": skipped,
    }
