from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

from apps.core.utils.time_util import parse_rfc3339_range_utc, rfc3339_to_timestamp
from apps.operation_analysis.services.datasource_preview.base import BaseConnectorExecutor, ConnectorError, ExecuteResult, PreviewResult
from apps.operation_analysis.services.datasource_preview.prometheus_client import PrometheusHttpClient
from apps.operation_analysis.services.datasource_preview.prometheus_template import substitute_promql
from apps.operation_analysis.services.datasource_preview.prometheus_transform import apply_legend, clamp_max_series
from apps.operation_analysis.services.datasource_preview.schema import infer_fields
from apps.operation_analysis.services.user_messages import oa_message

MAX_RANGE_SPAN = timedelta(days=31)
DEFAULT_STEP = "1m"
QUERY_TYPES = {"range", "instant"}


class PrometheusConnectorExecutor(BaseConnectorExecutor):
    source_type = "prometheus"

    def __init__(self, client=None):
        self.client = client or PrometheusHttpClient()

    def test_connection(self, connection_config: dict[str, Any]) -> None:
        self.client.healthy(connection_config)

    def execute(self, connection_config: dict[str, Any], params: dict[str, Any]) -> ExecuteResult:
        query_type = str(params.get("query_type") or "range").lower()
        if query_type not in QUERY_TYPES:
            raise ConnectorError(
                oa_message("messages.preview_prom_query_type", "Prometheus query_type 仅支持 range 或 instant"),
                code="prometheus_query_type_invalid",
                status_code=400,
            )

        max_series = clamp_max_series(params.get("max_series"))
        window = self._query_window(query_type, params)
        rows = _promql_rows(params.get("query"))
        if not rows:
            raise ConnectorError(
                oa_message("messages.preview_prom_query_required", "Prometheus 查询不能为空"),
                code="prometheus_query_required",
                status_code=400,
            )
        return self._execute_rows(connection_config, params, rows, query_type, window, max_series)

    def _query_window(self, query_type: str, params: dict[str, Any]) -> dict[str, Any]:
        if query_type == "instant":
            return {"time": self._instant_time(params.get("time_range"))}

        time_range = params.get("time_range")
        try:
            start_dt, end_dt = parse_rfc3339_range_utc(time_range)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ConnectorError(
                oa_message("messages.preview_prom_time_range", "Prometheus time_range 必须是包含两个 RFC3339 时间戳的数组"),
                code="prometheus_time_range_invalid",
                status_code=400,
            ) from exc

        if end_dt - start_dt > MAX_RANGE_SPAN:
            raise ConnectorError(
                oa_message("messages.preview_prom_range_too_large", "Prometheus 查询时间范围不能超过 31 天"),
                code="prometheus_range_too_large",
                status_code=400,
            )
        return {
            "start": rfc3339_to_timestamp(start_dt),
            "end": rfc3339_to_timestamp(end_dt),
            "step": str(params.get("step") or "").strip() or DEFAULT_STEP,
        }

    def _fetch_prometheus(self, connection_config, query: str, query_type: str, window: dict[str, Any]) -> dict[str, Any]:
        if query_type == "instant":
            return self.client.query(connection_config, query=query, time=window["time"])
        return self.client.query_range(
            connection_config,
            query=query,
            start=window["start"],
            end=window["end"],
            step=window["step"],
        )

    def _execute_rows(self, connection_config, params, rows, query_type, window, max_series) -> ExecuteResult:
        def run(row):
            try:
                rendered = substitute_promql(row["query"], params)
                if not rendered:
                    raise ConnectorError(
                        oa_message("messages.preview_prom_query_required", "Prometheus 查询不能为空"),
                        code="prometheus_query_required",
                        status_code=400,
                    )
                return {"ok": True, "payload": self._fetch_prometheus(connection_config, rendered, query_type, window)}
            except ConnectorError as exc:
                return {"ok": False, "error": exc}

        with ThreadPoolExecutor(max_workers=min(len(rows), 8)) as pool:
            settled = list(pool.map(run, rows))

        failures = [item for item in settled if not item["ok"]]
        successes = [item for item in settled if item["ok"]]
        if not successes and failures:
            raise failures[0]["error"]

        warnings: list[str] = []
        items: list[dict[str, Any]] = []
        for index, (row, item) in enumerate(zip(rows, settled)):
            name = _series_name(row["legend"], index)
            if not item["ok"]:
                warnings.append(
                    oa_message(
                        "messages.prometheus_query_failed",
                        "{name}：{message}",
                        name=name,
                        message=item["error"].message,
                    )
                )
                continue
            payload = _prometheus_data(item["payload"])
            series_list = [series for series in payload["result"] if isinstance(series, dict)]
            legend = (row.get("legend") or "").strip()
            kept = 0
            truncated = 0
            for series in series_list:
                if kept >= max_series:
                    truncated += 1
                    continue
                metric = series.get("metric") if isinstance(series.get("metric"), dict) else {}
                display = apply_legend(legend, metric, len(series_list))
                items.extend(_series_field_rows(series, display))
                kept += 1
            if truncated:
                warnings.append(
                    oa_message(
                        "messages.prometheus_series_truncated",
                        "{name}：结果共 {total} 条序列，已截断为 {clamped} 条",
                        name=name,
                        total=kept + truncated,
                        clamped=max_series,
                    )
                )
        return ExecuteResult(data=items, warnings=warnings or None)

    def _instant_time(self, time_range):
        if time_range is None:
            return None
        try:
            _, end_dt = parse_rfc3339_range_utc(time_range)
            return rfc3339_to_timestamp(end_dt)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ConnectorError(
                oa_message("messages.preview_prom_time_range", "Prometheus time_range 必须是包含两个 RFC3339 时间戳的数组"),
                code="prometheus_time_range_invalid",
                status_code=400,
            ) from exc

    def preview(
        self,
        connection_config: dict[str, Any],
        query_config: dict[str, Any],
        limit: int = 100,
        **kwargs,
    ) -> PreviewResult:
        result = self.execute(connection_config, query_config)
        items = [item for item in result.data if isinstance(item, dict)] if isinstance(result.data, list) else []
        safe_limit = max(int(limit or 100), 1)
        limited_items = items[:safe_limit]
        return PreviewResult(
            items=limited_items,
            count=len(items),
            fields=infer_fields(limited_items),
            warnings=result.warnings,
        )


def _promql_rows(query) -> list[dict[str, str]]:
    if not isinstance(query, list):
        text = str(query or "").strip()
        return [{"legend": "", "query": text}] if text else []
    rows = []
    for item in query:
        if isinstance(item, str):
            text = item.strip()
            legend = ""
        elif isinstance(item, dict):
            text = str(item.get("query") or "").strip()
            legend = str(item.get("legend") or "").strip()
        else:
            continue
        if text:
            rows.append({"legend": legend, "query": text})
    return rows


def _prometheus_data(payload: Any) -> dict[str, Any]:
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return {"resultType": "matrix", "result": []}
    result = data.get("result")
    return {
        "resultType": str(data.get("resultType") or "matrix"),
        "result": result if isinstance(result, list) else [],
    }


def _series_name(legend: str, index: int) -> str:
    if legend:
        return legend
    return oa_message("messages.prometheus_query_series", "序列 {index}", index=index + 1)


RESERVED_ROW_KEYS = {"name", "value", "series"}


def _series_field_rows(series: dict, display: str) -> list[dict[str, Any]]:
    metric = series.get("metric") if isinstance(series.get("metric"), dict) else {}
    samples = list(series.get("values") or [])
    if not samples and series.get("value"):
        samples = [series.get("value")]
    rows = []
    for sample in samples:
        if not isinstance(sample, (list, tuple)) or len(sample) < 2:
            continue
        row = {"name": sample[0], "value": sample[1], "series": display}
        for key, value in metric.items():
            name = str(key)
            if name in RESERVED_ROW_KEYS or name == "__name__":
                continue
            row[name] = value
        rows.append(row)
    return rows
