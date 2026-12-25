"""趋势分析由调用方完成。网关请求中仅传授权实例筛选和固定的采样窗口。"""

import math
from datetime import UTC, datetime, timedelta

from rest_framework import serializers

from apps.monitor.services.metric_trend_summary import summarize_trend_rows
from apps.monitor.services.metrics import Metrics

HISTORY_PATH = "monitor/metrics/history"
_PAGE_SIZE = 100


class _AnalysisOptions(serializers.Serializer):
    lookback_days = serializers.IntegerField(default=14, min_value=1, max_value=30)
    horizon_days = serializers.IntegerField(default=7, min_value=1, max_value=90)
    threshold = serializers.FloatField(default=100, min_value=0, max_value=1_000_000)


def _history_pages(fetch, query):
    page = 1
    total = None
    seen = set()
    while total is None or len(seen) < total:
        data = fetch({**query, "page": page, "page_size": _PAGE_SIZE})
        count = data["count"]
        if count > Metrics.RANGE_QUERY_MAX_SERIES:
            raise ValueError("授权实例数超过查询预算，请缩小查询范围")
        if total is None:
            total = count
        expected = min(total - len(seen), _PAGE_SIZE)
        items = data["items"]
        identifiers = {item["instance_id"] for item in items}
        if (
            count != total
            or data["page"] != page
            or data["page_size"] != _PAGE_SIZE
            or len(items) != expected
            or len(identifiers) != expected
            or not identifiers.isdisjoint(seen)
        ):
            raise ValueError("查询期间实例范围发生变化，请重新查询。")
        seen.update(identifiers)
        yield data
        page += 1


def analyze_history(params, fetch, *, overview=False):
    options = _AnalysisOptions(data=params)
    if not options.is_valid() or not math.isfinite(options.validated_data["threshold"]):
        raise ValueError("回看天数须为 1 到 30，预测天数须为 1 到 90，阈值须为 0 到 1000000。")
    lookback = options.validated_data["lookback_days"]
    end = datetime.now(UTC).replace(microsecond=0)
    start = end - timedelta(days=lookback)
    points = min(Metrics.RANGE_QUERY_MAX_POINTS_PER_SERIES, Metrics.RANGE_QUERY_MAX_TOTAL_POINTS // Metrics.RANGE_QUERY_MAX_SERIES)
    if points < 2:
        raise ValueError("时序查询预算不足以分析趋势。")
    step = f"{max(1, math.ceil(lookback * 24 / (points - 1)))}h"
    query = {key: value for key, value in params.items() if key not in options.fields}
    query.update(start=start.isoformat(), end=end.isoformat(), step=step)
    ids = []
    rows = []
    skipped = []
    remaining = Metrics.RANGE_QUERY_MAX_TOTAL_POINTS
    for page in _history_pages(fetch, query):
        skipped = page["skipped_instance_ids"]
        for item in page["items"]:
            ids.append(item["instance_id"])
            for series in item["series"]:
                remaining -= len(series["points"])
                if len(rows) >= Metrics.RANGE_QUERY_MAX_SERIES or remaining < 0:
                    raise ValueError("指标序列或采样点数超过分析预算，请缩小查询范围。")
                labels = {**series["labels"], "instance_id": item["instance_id"]}
                rows.append({"metric": labels, "values": [(p["timestamp"], p["value"]) for p in series["points"]]})
    data = summarize_trend_rows(
        rows,
        threshold=options.validated_data["threshold"],
        horizon_days=options.validated_data["horizon_days"],
        report_ids=ids,
        include_non_hits=overview,
    )
    data.update(lookback_days=lookback, sample_step=step, as_of=int(end.timestamp()))
    if skipped:
        data.update(partial=True, skipped_instance_ids=skipped)
    return data
