import asyncio
import time
from decimal import ROUND_HALF_UP, Decimal
from typing import AsyncIterator

from django.http import StreamingHttpResponse

from apps.core.logger import log_logger as logger
from apps.core.utils.web_utils import WebUtils
from apps.log.constants.victoriametrics import VictoriaLogsConstants
from apps.log.services.log_event_contract import (
    SPECIAL_LOGSQL_FIELDS,
    normalize_user_logsql_query,
    quote_logsql_field,
    to_logical_event,
    to_logical_json_line,
    to_public_logical_field,
    to_storage_field,
    to_storage_query,
)
from apps.log.utils.locale_text import log_text
from apps.log.utils.log_group import LogGroupQueryBuilder
from apps.log.utils.query_log import TAIL_IDLE, LogScanTimeout, LogTimeRangeRejected, VictoriaMetricsAPI


def respond_log_scan(request, load):
    try:
        return WebUtils.response_success(load())
    except LogScanTimeout:
        return _scan_error_response(request, "error.scan_timeout", 504)
    except LogTimeRangeRejected:
        return _scan_error_response(request, "error.time_range_rejected", 400)


def _scan_error_response(request, key: str, status_code: int):
    locale = getattr(getattr(request, "user", None), "locale", None)
    return WebUtils.response_error(error_message=log_text(locale, key), status_code=status_code)


class SearchService:
    @staticmethod
    def _apply_default_time_window(start_time: str, end_time: str) -> tuple[str, str]:
        return VictoriaLogsConstants.normalize_query_time_window(start_time, end_time)

    @staticmethod
    def _compact_query(query, limit=300):
        text = (query or "").strip()
        if len(text) <= limit:
            return text
        return f"{text[:limit]}..."

    @staticmethod
    def _log_query_context(action, raw_query, final_query, log_groups=None, group_info=None, **extra):
        logger.info(
            f"日志查询上下文: {action}",
            extra={
                "raw_query": SearchService._compact_query(raw_query or "*"),
                "final_query": SearchService._compact_query(final_query or "*"),
                "log_groups": log_groups or [],
                "group_info": group_info or [],
                **extra,
            },
        )

    @staticmethod
    def _append_filter(query, extra_filter):
        base_query = (query or "").strip()
        if not base_query or base_query == "*":
            return extra_filter
        return f"({base_query}) AND {extra_filter}"

    @staticmethod
    def _build_storage_query(query, log_groups=None, resolved_groups=None):
        logical_query, group_info = LogGroupQueryBuilder.build_query_with_groups(
            normalize_user_logsql_query(query),
            log_groups,
            resolved_groups=resolved_groups,
        )
        return to_storage_query(logical_query), group_info

    @staticmethod
    def _normalize_count(value):
        if value in [None, ""]:
            return 0
        try:
            return int(float(str(value)))
        except (TypeError, ValueError):
            logger.warning("日志统计数量转换失败", extra={"value": value})
            return 0

    @staticmethod
    def _build_ratio(count, total):
        if total <= 0:
            return 0.0
        ratio = Decimal(count) / Decimal(total)
        return float(ratio.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))

    @staticmethod
    def field_values(start_time, end_time, field, limit=100, query="*", log_groups=None, resolved_groups=None):
        """获取字段值列表"""
        start_time, end_time = SearchService._apply_default_time_window(start_time, end_time)
        storage_field = to_storage_field(field)
        exists_filter = None
        if storage_field not in SPECIAL_LOGSQL_FIELDS and field not in SPECIAL_LOGSQL_FIELDS:
            exists_filter = f"{quote_logsql_field(field)}:*"
        value_filter_query = SearchService._append_filter(query, exists_filter) if exists_filter else query
        final_query, group_info = SearchService._build_storage_query(value_filter_query, log_groups, resolved_groups)
        SearchService._log_query_context(
            "field_values",
            query,
            final_query,
            log_groups=log_groups,
            group_info=group_info,
            field=field,
            limit=limit,
        )

        # Create an instance of the VictoriaMetricsAPI
        vm_api = VictoriaMetricsAPI()

        # Perform the field values query
        response = vm_api.field_values(start_time, end_time, storage_field, limit, query=final_query)

        return response

    @staticmethod
    def field_names(start_time, end_time, field, limit=100, query="*", log_groups=None):
        """兼容旧命名，内部转发到字段值查询"""
        return SearchService.field_values(start_time, end_time, field, limit, query=query, log_groups=log_groups)

    @staticmethod
    def all_field_names(query, start_time, end_time, log_groups=None, resolved_groups=None):
        """根据当前搜索条件获取字段名列表"""
        start_time, end_time = SearchService._apply_default_time_window(start_time, end_time)
        final_query, group_info = SearchService._build_storage_query(query, log_groups, resolved_groups)
        SearchService._log_query_context(
            "all_field_names",
            query,
            final_query,
            log_groups=log_groups,
            group_info=group_info,
        )

        vm_api = VictoriaMetricsAPI()
        response = vm_api.all_field_names(final_query, start_time, end_time)

        values = response.get("values", []) if isinstance(response, dict) else []
        field_names = []
        for item in values:
            if not isinstance(item, dict):
                continue
            value = item.get("value")
            if not isinstance(value, str) or not value:
                continue
            logical_field = to_public_logical_field(value)
            if logical_field:
                field_names.append(logical_field)

        return sorted(set(field_names))

    @staticmethod
    def search_logs(query, start_time, end_time, limit=10, log_groups=None, resolved_groups=None, *, page_offset=None):
        """搜索日志，支持日志分组过滤

        Args:
            query: 用户查询语句
            start_time: 开始时间
            end_time: 结束时间
            limit: 返回结果限制
            log_groups: 日志分组ID列表
            resolved_groups: 已解析的 LogGroup 对象列表
            page_offset: 网关签名游标解出的偏移量，省略时保持原有检索顺序
        """
        start_time, end_time = SearchService._apply_default_time_window(start_time, end_time)
        # 处理日志分组规则
        final_query, group_info = SearchService._build_storage_query(query, log_groups, resolved_groups)
        SearchService._log_query_context(
            "search_logs",
            query,
            final_query,
            log_groups=log_groups,
            group_info=group_info,
            limit=limit,
        )

        # Create an instance of the VictoriaMetricsAPI
        vm_api = VictoriaMetricsAPI()

        # Perform the query
        if page_offset is not None:
            final_query += f" | sort by (_time desc, _stream_id, _msg) offset {int(page_offset)} limit {int(limit)}"
        response = vm_api.query(final_query, start_time, end_time, limit)

        if isinstance(response, list):
            response = [to_logical_event(item) for item in response]

        # 添加分组信息到响应中（用于调试）
        if isinstance(response, dict) and group_info:
            return {**response, "_log_group_info": group_info}

        return response

    @staticmethod
    def search_hits(query, start_time, end_time, field, fields_limit=5, step="5m", log_groups=None, resolved_groups=None):
        """搜索命中统计，支持日志分组过滤"""
        start_time, end_time = SearchService._apply_default_time_window(start_time, end_time)
        # 处理日志分组规则
        final_query, group_info = SearchService._build_storage_query(query, log_groups, resolved_groups)
        SearchService._log_query_context(
            "search_hits",
            query,
            final_query,
            log_groups=log_groups,
            group_info=group_info,
            field=field,
            fields_limit=fields_limit,
            step=step,
        )

        # Create an instance of the VictoriaMetricsAPI
        vm_api = VictoriaMetricsAPI()

        # Perform the hits query
        response = vm_api.hits(final_query, start_time, end_time, to_storage_field(field), fields_limit, step)

        # 添加分组信息到响应中（用于调试）
        if isinstance(response, dict) and group_info:
            return {**response, "_log_group_info": group_info}

        return response

    @staticmethod
    def top_stats(query, start_time, end_time, attr, top_num=5, log_groups=None, resolved_groups=None):
        """按字段返回 TopN 统计结果，支持日志分组过滤。"""
        start_time, end_time = SearchService._apply_default_time_window(start_time, end_time)
        storage_attr = to_storage_field(attr)
        value_filter_query = SearchService._append_filter(query, f"{attr}:*")
        final_filter_query, group_info = SearchService._build_storage_query(value_filter_query, log_groups, resolved_groups)
        SearchService._log_query_context(
            "top_stats",
            query,
            final_filter_query,
            log_groups=log_groups,
            group_info=group_info,
            attr=attr,
            top_num=top_num,
        )

        vm_api = VictoriaMetricsAPI()

        total_query = f"{final_filter_query} | stats count() as total_count"
        total_response = vm_api.query(total_query, start_time, end_time, 1)
        total = 0
        if total_response:
            total = SearchService._normalize_count(total_response[0].get("total_count"))

        top_query = f"{final_filter_query} | stats by ({storage_attr}) count() as entry_count | sort by (entry_count) desc | limit {top_num}"
        top_response = vm_api.query(top_query, start_time, end_time, top_num)

        items = []
        for row in top_response:
            count = SearchService._normalize_count(row.get("entry_count"))
            items.append(
                {
                    "value": row.get(storage_attr, ""),
                    "count": count,
                    "ratio": SearchService._build_ratio(count, total),
                }
            )

        response = {
            "attr": attr,
            "top_num": top_num,
            "total": total,
            "items": items,
        }
        if group_info:
            response["_log_group_info"] = group_info
        return response

    @staticmethod
    def tail(query, log_groups=None, resolved_groups=None):
        """实时日志流，支持日志分组过滤 - ASGI兼容版本"""
        # 处理日志分组规则
        final_query, group_info = SearchService._build_storage_query(query, log_groups, resolved_groups)
        SearchService._log_query_context(
            "tail",
            query,
            final_query,
            log_groups=log_groups,
            group_info=group_info,
        )

        async def async_event_stream() -> AsyncIterator[str]:
            """异步事件流生成器，与ASGI兼容"""
            api = VictoriaMetricsAPI()
            connection_start_time = time.time()
            max_connection_time = VictoriaLogsConstants.MAX_CONNECTION_TIME
            data_count = 0

            try:
                last_activity_time = time.time()
                keepalive_interval = VictoriaLogsConstants.KEEPALIVE_INTERVAL
                heartbeat_interval = 3.0

                logger.info(
                    "开始异步SSE tail连接",
                    extra={
                        "query": final_query[:100] + "..." if len(final_query) > 100 else final_query,
                        "log_groups": log_groups,
                    },
                )

                # 使用异步版本的tail方法
                async for line in api.tail_async(final_query):
                    current_time = time.time()

                    if line is TAIL_IDLE:
                        if current_time - connection_start_time > max_connection_time:
                            logger.info(
                                "SSE连接达到最大时间限制",
                                extra={
                                    "duration": current_time - connection_start_time,
                                    "data_sent": data_count,
                                },
                            )
                            break
                        try:
                            yield ": heartbeat\n\n"
                            last_activity_time = current_time
                        except Exception as e:
                            logger.info(
                                "检测到客户端断开(心跳)",
                                extra={
                                    "duration": current_time - connection_start_time,
                                    "data_sent": data_count,
                                    "error": str(e),
                                },
                            )
                            break
                        continue

                    # 检查连接时间限制
                    if current_time - connection_start_time > max_connection_time:
                        logger.info(
                            "SSE连接达到最大时间限制",
                            extra={
                                "duration": current_time - connection_start_time,
                                "data_sent": data_count,
                            },
                        )
                        break

                    # 检查是否需要发送心跳或keepalive
                    time_since_activity = current_time - last_activity_time

                    if time_since_activity > heartbeat_interval:
                        # 发送心跳检测（3秒间隔）
                        try:
                            yield ": heartbeat\n\n"
                            last_activity_time = current_time
                        except Exception as e:
                            logger.info(
                                "检测到客户端断开(心跳)",
                                extra={
                                    "duration": current_time - connection_start_time,
                                    "data_sent": data_count,
                                    "error": str(e),
                                },
                            )
                            break

                    elif time_since_activity > keepalive_interval:
                        # 发送keepalive（45秒间隔）
                        try:
                            yield ": keepalive\n\n"
                            last_activity_time = current_time
                        except Exception as e:
                            logger.info(
                                "检测到客户端断开(保活)",
                                extra={
                                    "duration": current_time - connection_start_time,
                                    "data_sent": data_count,
                                    "error": str(e),
                                },
                            )
                            break

                    # 发送实际数据
                    try:
                        yield f"data: {to_logical_json_line(line)}\n\n"
                        data_count += 1
                        last_activity_time = current_time
                        # 读线程的 sleep 只放开 GIL。队列里已有数据时，事件循环仍要按批让出。
                        await asyncio.sleep(0.01 if data_count % 10 == 0 else 0)
                    except Exception as e:
                        logger.info(
                            "检测到客户端断开(数据)",
                            extra={
                                "duration": current_time - connection_start_time,
                                "data_sent": data_count,
                                "error": str(e),
                            },
                        )
                        break

            except Exception as e:
                connection_duration = time.time() - connection_start_time
                logger.error(
                    "异步SSE tail连接异常",
                    extra={
                        "error": str(e),
                        "error_type": type(e).__name__,
                        "duration": connection_duration,
                        "data_sent": data_count,
                    },
                )
            finally:
                connection_duration = time.time() - connection_start_time
                logger.info(
                    "异步SSE tail连接结束",
                    extra={"duration": connection_duration, "data_sent": data_count},
                )

        response = StreamingHttpResponse(async_event_stream(), content_type="text/event-stream")
        # 离开终端时由 ASGI 关掉这个生成器，finally 才会停掉 VictoriaLogs。
        response.stop_on_client_disconnect = True
        # ASGI兼容的响应头设置
        response["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response["Pragma"] = "no-cache"
        response["Expires"] = "0"
        response["X-Accel-Buffering"] = "no"

        return response
