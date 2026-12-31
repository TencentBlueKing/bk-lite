"""受控计数器窗口查询。只从已授权指标读取序列名称。"""

import re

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
    window = serializers.ChoiceField(choices=_WINDOWS, help_text="截至当前的计数器回看时长。")
    filters = serializers.DictField(required=False, default=dict, help_text="已声明维度到精确值或值列表的映射，维度间取交集。")
    group_by = serializers.ListField(
        child=serializers.CharField(max_length=64, help_text="已声明的维度名称。"),
        required=False,
        default=list,
        max_length=4,
        help_text="额外分组维度，最多 4 个。",
    )
    aggregation = serializers.ChoiceField(choices=("sum", "avg", "min", "max"), default="sum", help_text="对各序列的窗口增量执行聚合。")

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


def _window_query(metric, instance_id, window, filters, group_by, aggregation):
    allowed = set(_open_dimension_names(metric))
    for label in [*filters, *group_by]:
        if label not in allowed or not _LABEL.fullmatch(label) or label.startswith("__"):
            raise AuthorizedMetricQueryError("仅支持指标已声明的非实例业务维度", code="invalid_dimension")
    template = (metric.query or "").strip()
    match = re.fullmatch(_INCREASE, template) or re.fullmatch(_SUM_INCREASE, template)
    if not match:
        match = re.fullmatch(_SELECTOR, template)
        if not match or not match["name"].endswith(("_counter", "_total")):
            raise AuthorizedMetricQueryError("仅支持简单计数器或单一 increase 增量指标", code="unsupported_counter")
    keys = _metric_instance_id_keys(metric)
    matchers = build_instance_matcher_groups((instance_id,), keys)[0]
    matchers.extend(_matcher(label, values) for label, values in filters.items())
    selector = isolate_metric_query(match["name"] + "{__$labels__}", metric)
    selector = join_label_queries(selector, [matchers])
    groups = ", ".join(dict.fromkeys([*keys, *group_by]))
    return f"{aggregation} by ({groups}) (increase({selector}[{window}]))"


def query_metric_window(*, team, instance_name, metric_name, object_name, window, filters, group_by, aggregation):
    prepared = _prepare_metric_query_by_name(team, instance_name=instance_name, metric_name=metric_name, object_name=object_name)
    if prepared.get("result") is False:
        return prepared
    metric, instance = prepared["metric"], prepared["instance"]
    try:
        query = _window_query(metric, instance.id, window, filters, group_by, aggregation)
        query, applied = Metrics.apply_card_series_limit(query)
        if len(query.encode()) > QUERY_BYTE_BUDGET:
            return {"result": False, "message": "查询超出长度限制，请减少筛选值"}
        payload = VictoriaMetricsAPI().query_form(query)
        if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
            Metrics.finalize_card_series_budget(payload, applied_limit=applied)
    except (AuthorizedMetricQueryError, MetricsQueryBudgetExceeded) as exc:
        return {"result": False, "message": str(exc)}
    except requests.RequestException:
        return {"result": False, "message": "指标查询失败"}
    result = _project_metric_payload(payload, ranged=False)
    if result.get("result") is False:
        return result
    result.update(metric_id=metric.id, instance_id=instance.id, unit=metric.unit)
    return _attach_name_fields(result, prepared)
