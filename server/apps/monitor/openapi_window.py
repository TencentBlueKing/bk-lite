"""受控指标窗口查询。只从已授权指标读取序列名称。"""

import re
import time

import requests
from rest_framework import serializers

from apps.monitor.openapi_serializers import MonitorMetricNameQuerySerializer
from apps.monitor.openapi_service import _attach_name_fields, _prepare_metric_query_by_name, _project_metric_payload
from apps.monitor.services.authorized_metric_query import _metric_instance_id_keys, _open_dimension_names
from apps.monitor.services.metric_query_contract import (
    QUERY_BYTE_BUDGET,
    AuthorizedMetricQueryError,
    build_instance_matcher_groups,
    escape_metric_label_value,
    join_label_queries,
)
from apps.monitor.services.metrics import Metrics, MetricsQueryBudgetExceeded
from apps.monitor.utils.script_series_isolation import isolate_metric_query
from apps.monitor.utils.victoriametrics_api import VictoriaMetricsAPI

_LABEL = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")
# 整体匹配，禁止丢弃额外选择器、运算或业务过滤条件。
_SELECTOR = r"(?P<name>[a-zA-Z_:][a-zA-Z0-9_:]*)\s*\{\s*__\$labels__\s*\}"
_INCREASE = rf"increase\s*\(\s*{_SELECTOR}\s*\[\d+[smhdw]\]\s*\)"
_SUM_INCREASE = rf"sum\s*(?:by\s*\([\w, ]+\)\s*)?\(\s*{_INCREASE}\s*\)"
_WINDOWS = ("5m", "15m", "30m", "1h", "6h", "24h", "7d", "30d")


class MetricWindowQuerySerializer(MonitorMetricNameQuerySerializer):
    published_examples = (
        {
            "instance_name": "gateway",
            "object_name": "BifrostGateway",
            "metric_name": "bifrost_request_count_by_key",
            "window": "7d",
            "filters": {"virtual_key_name": ["key-a", "key-b"]},
            "aggregation": "sum",
        },
    )
    window = serializers.ChoiceField(choices=_WINDOWS, required=False, help_text="相对查询跨度，与起止时间二选一。")
    query_type = serializers.ChoiceField(choices=("instant", "range"), default="instant", help_text="统计值或趋势。")
    function = serializers.ChoiceField(
        choices=("increase", "rate", "avg_over_time", "histogram_quantile", "template"), default="increase", help_text="已登记指标的计算方式。"
    )
    start = serializers.DateTimeField(required=False, help_text="起始时刻 ISO 8601，精确到秒。")
    end = serializers.DateTimeField(required=False, help_text="结束时刻 ISO 8601，精确到秒。")
    step = serializers.RegexField(r"^[1-9][0-9]{0,6}[smhd]?$", required=False, help_text="趋势步长，如 5m，默认 5m。")
    lookback = serializers.ChoiceField(choices=_WINDOWS, required=False, help_text="趋势每个点的计算窗口，默认等于步长。")
    quantile = serializers.FloatField(required=False, help_text="直方图分位，0 到 1。")
    filters = serializers.DictField(required=False, default=dict, help_text="已声明维度到精确值或值列表的映射，维度间取交集。")
    group_by = serializers.ListField(
        child=serializers.CharField(max_length=64, help_text="已声明的维度名称。"),
        required=False,
        default=list,
        max_length=4,
        help_text="额外分组维度，最多 4 个。",
    )
    aggregation = serializers.ChoiceField(choices=("sum", "avg", "min", "max"), default="sum", help_text="对各序列的窗口统计值执行聚合。")

    def validate(self, attrs):
        start, end = attrs.get("start"), attrs.get("end")
        if (start is None) != (end is None) or ("window" in attrs) == bool(start):
            raise serializers.ValidationError("请提供 window 或一对 start、end")
        if start:
            span = (end - start).total_seconds()
            if start.microsecond or end.microsecond or not 0 < span <= 31 * 86400 or start.timestamp() <= 0:
                raise serializers.ValidationError("起止时间须使用整秒，跨度为正且不超过 31 天")
        else:
            span = Metrics.parse_step_to_seconds(attrs["window"])
        if attrs["query_type"] == "range":
            seconds = Metrics.parse_step_to_seconds(attrs.get("step", "5m"))
            if seconds > 86400 or span // seconds + 1 > 10000:
                raise serializers.ValidationError("步长最多一天，每条曲线最多 10000 个点")
            attrs["step"] = f"{seconds}s"
            attrs.setdefault("lookback", attrs["step"])
        elif "step" in attrs or "lookback" in attrs:
            raise serializers.ValidationError("只有趋势查询支持 step 和 lookback")
        if attrs["function"] == "histogram_quantile":
            if not 0 <= attrs.get("quantile", -1) <= 1 or "le" in [*attrs["group_by"], *attrs["filters"]]:
                raise serializers.ValidationError("分位数必须为 0 到 1，不能指定桶边界 le")
        elif "quantile" in attrs:
            raise serializers.ValidationError("只有直方图查询支持 quantile")
        if attrs["function"] in ("template", "histogram_quantile") and attrs["aggregation"] != "sum":
            raise serializers.ValidationError("复合公式和直方图只支持 sum")
        return attrs

    def validate_filters(self, filters):
        if len(filters) > 8:
            raise serializers.ValidationError("最多筛选 8 个维度")
        normalized = {}
        for label, raw in filters.items():
            values = raw if isinstance(raw, list) else [raw]
            if not 1 <= len(values) <= 50:
                raise serializers.ValidationError("每个维度需要 1 至 50 个值")
            if any(not isinstance(v, str) or not v.strip() or len(v) > 200 or not v.isprintable() for v in values):
                raise serializers.ValidationError("筛选值必须是非空可打印字符串，最多 200 字符")
            normalized[label] = list(dict.fromkeys(values))
        return normalized


def _matcher(label, values):
    if len(values) == 1:
        return f'{label}="{escape_metric_label_value(values[0])}"'
    pattern = "|".join(re.escape(value) for value in values)
    return f'{label}=~"{escape_metric_label_value(pattern)}"'


# 每个聚合项都必须有独立的授权选择器，项之间只允许数字、算术符号与 clamp_min。
_TERM = re.compile(_SUM_INCREASE.replace("increase", "(?P<op>rate|increase)"))
_HISTOGRAM = rf"histogram_quantile\(\s*[\d.]+\s*,\s*{_TERM.pattern}\s*\)"
_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")


def _formula(template, selector, groups, duration):
    skeleton, count = _TERM.subn("@", template)
    if not 1 <= count <= 12:
        raise AuthorizedMetricQueryError("复合公式需要 1 至 12 个计数器聚合项", code="invalid_template")
    operators = _NUMBER.sub("", re.sub(r"clamp_min(?=\s*\()", "", skeleton))
    if not re.fullmatch(r"[@\s()+*/,-]+", operators):
        raise AuthorizedMetricQueryError("不支持的复合公式", code="invalid_template")

    def render(term):
        return f"sum by ({groups}) ({term['op']}({selector(term['name'])}[{duration}]))"

    return _TERM.sub(render, template)


def _window_query(metric, instance_id, duration, filters, group_by, aggregation, function, quantile):
    allowed = set(_open_dimension_names(metric))
    for label in [*filters, *group_by]:
        if label not in allowed or not _LABEL.fullmatch(label) or label.startswith("__"):
            raise AuthorizedMetricQueryError("仅支持指标已声明的非实例业务维度", code="invalid_dimension")
    keys = _metric_instance_id_keys(metric)
    matchers = build_instance_matcher_groups((instance_id,), keys)[0]
    matchers.extend(_matcher(label, values) for label, values in filters.items())

    def selector(name):
        isolated = isolate_metric_query(name + "{__$labels__}", metric)
        return join_label_queries(isolated, [matchers])

    groups = ", ".join(dict.fromkeys([*keys, *group_by]))
    template = (metric.query or "").strip()
    if function == "template":
        return _formula(template, selector, groups, duration), metric.unit
    raw = re.fullmatch(_SELECTOR, template)
    unit = metric.unit
    if function == "histogram_quantile":
        bucket = raw or re.fullmatch(_HISTOGRAM, template)
        if not bucket or not bucket["name"].endswith("_bucket"):
            raise AuthorizedMetricQueryError("需要已登记的经典直方图桶", code="invalid_bucket")
        buckets = f"sum by ({groups}, le) (rate({selector(bucket['name'])}[{duration}]))"
        return f"histogram_quantile({quantile}, {buckets})", unit
    if function == "avg_over_time":
        if not raw or raw["name"].endswith(("_counter", "_total", "_bucket")):
            raise AuthorizedMetricQueryError("时间平均需要简单 Gauge 指标", code="invalid_gauge")
        match = raw
    else:
        match = re.fullmatch(_INCREASE, template) or re.fullmatch(_SUM_INCREASE, template)
        if not match and raw and raw["name"].endswith(("_counter", "_total")):
            match = raw
        if not match:
            raise AuthorizedMetricQueryError("仅支持简单计数器或单一 increase 增量指标", code="unsupported_counter")
        if function == "rate":
            unit = f"{unit or '1'}/s"
    return f"{aggregation} by ({groups}) ({function}({selector(match['name'])}[{duration}]))", unit


def query_metric_window(
    *,
    team,
    instance_name,
    metric_name,
    object_name,
    window,
    filters,
    group_by,
    aggregation,
    query_type="instant",
    function="increase",
    start=None,
    end=None,
    step=None,
    lookback=None,
    quantile=None,
):
    prepared = _prepare_metric_query_by_name(team, instance_name=instance_name, metric_name=metric_name, object_name=object_name)
    if prepared.get("result") is False:
        return prepared
    metric, instance = prepared["metric"], prepared["instance"]
    ranged = query_type == "range"
    until = int(end.timestamp()) if end else int(time.time())
    since = int(start.timestamp()) if start else until - Metrics.parse_step_to_seconds(window)
    duration = lookback if ranged else window or f"{until - since}s"
    limit = Metrics.CARD_QUERY_MAX_SERIES
    if ranged:
        points = (until - since) // Metrics.parse_step_to_seconds(step) + 1
        limit = min(limit, Metrics.CARD_QUERY_MAX_POINTS // points)
    try:
        query, unit = _window_query(metric, instance.id, duration, filters, group_by, aggregation, function, quantile)
        query, applied = Metrics.apply_card_series_limit(query, limit=limit)
        if len(query.encode()) > QUERY_BYTE_BUDGET:
            return {"result": False, "message": "查询超出长度限制，请减少筛选值"}
        vm = VictoriaMetricsAPI()
        if ranged:
            payload = vm.query_range(query, since, until, step)
        else:
            payload = vm.query_form(query, time=until) if end else vm.query_form(query)
        if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
            Metrics.finalize_card_series_budget(payload, applied_limit=applied)
            data = payload["data"]
            if len(data.get("result") or []) > limit:
                data["result"] = data["result"][:limit]
                data["series_budget"]["truncated"] = True
    except (AuthorizedMetricQueryError, MetricsQueryBudgetExceeded) as exc:
        return {"result": False, "message": str(exc)}
    except requests.RequestException:
        return {"result": False, "message": "指标查询失败"}
    result = _project_metric_payload(payload, ranged=ranged)
    if result.get("result") is False:
        return result
    if ranged:
        for series in result["series"]:
            series["point"] = series["points"][-1] if series["points"] else None
        result.update(step=step, lookback=lookback)
    result.update(metric_id=metric.id, instance_id=instance.id, unit=unit)
    return _attach_name_fields(result, prepared)
