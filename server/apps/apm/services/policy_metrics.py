"""APM 策略指标的原始字段和单位。比率和 Apdex 由各消费方按所需精度计算。"""

from apps.apm.models import ApmPolicy

RED_FIELDS = {
    ApmPolicy.MetricType.ERROR_RATE: "error_rate",
    ApmPolicy.MetricType.P50: "p50_ms",
    ApmPolicy.MetricType.P75: "p75_ms",
    ApmPolicy.MetricType.P90: "p90_ms",
    ApmPolicy.MetricType.P95: "p95_ms",
    ApmPolicy.MetricType.P99: "p99_ms",
    ApmPolicy.MetricType.LATENCY_AVG: "avg_ms",
    ApmPolicy.MetricType.LATENCY_MAX: "max_ms",
    ApmPolicy.MetricType.ERROR_COUNT: "error_count",
    ApmPolicy.MetricType.SLOW_REQUEST_COUNT: "slow_count",
    ApmPolicy.MetricType.THROUGHPUT: "request_rate",
    ApmPolicy.MetricType.NO_TRAFFIC: "request_rate",
}


def metric_unit(metric_type: str) -> str:
    if metric_type in ApmPolicy.RATIO_METRIC_TYPES:
        return "ratio"
    if metric_type in ApmPolicy.COUNT_METRIC_TYPES:
        return "count"
    if metric_type in ApmPolicy.LATENCY_METRIC_TYPES:
        return "ms"
    return {
        ApmPolicy.MetricType.THROUGHPUT: "req/s",
        ApmPolicy.MetricType.NO_TRAFFIC: "req/s",
        ApmPolicy.MetricType.SLO_BURN_RATE: "x",
    }[metric_type]


def resolve_result_unit(policy: ApmPolicy) -> str:
    """percent 用结果单位；delta 与 absolute 沿用指标单位。"""
    if (
        getattr(policy, "compare_mode", ApmPolicy.CompareMode.ABSOLUTE) != ApmPolicy.CompareMode.ABSOLUTE
        and getattr(policy, "compare_value_kind", "") == ApmPolicy.CompareValueKind.PERCENT
    ):
        return "percent"
    return metric_unit(policy.metric_type)
