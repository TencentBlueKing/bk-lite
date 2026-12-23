import re
from datetime import datetime
from typing import Any, Dict, List, Optional

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.opspilot.metis.llm.tools.monitor.utils import _UNIX_MS_MIN, call_monitor_rpc, wrap_error
from apps.opspilot.metis.llm.tools.user_clock import parse_user_wall_time, timezone_name_from_config


def _alert_epoch_seconds(value: Any, tz_name: str) -> int | float:
    """告警片段 RPC 按 Unix 秒解析时间，指标查询另用毫秒。"""
    if isinstance(value, bool):
        raise TypeError("timestamp must not be a boolean")
    if isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value.strip()):
        value = int(value)
    if isinstance(value, (str, datetime)):
        return parse_user_wall_time(value, tz_name).timestamp()
    if not isinstance(value, (int, float)):
        raise TypeError("timestamp must be unix seconds, milliseconds, or ISO datetime")
    try:
        seconds = value / 1000 if abs(value) >= _UNIX_MS_MIN else value
        datetime.fromtimestamp(seconds)
    except (ValueError, OverflowError, OSError) as exc:
        raise ValueError("timestamp out of range, use Unix seconds or milliseconds") from exc
    return seconds


@tool(
    description=(
        "【监控策略告警】查询监控扫描产生的主机/实例活跃告警（MonitorAlert），"
        "对应监控详情页「告警列表」，不是告警中心工单；监控侧告警未必同步到告警中心。"
        "查某台主机是否还在告时，应用本工具并传 instance_ids（监控 instance_id/主机名/IP），"
        "可与 alerts_list_alerts 一起用；不要只查告警中心就下「无告警」结论。"
        "monitor_obj_id 可选，只能是 monitor_list_objects 返回的数字对象类型 id；"
        "禁止把实例标识填进 monitor_obj_id，禁止 CMDB 的 inst_uuid/_id。"
    )
)
def monitor_list_active_alerts(
    config: RunnableConfig = None,
    monitor_obj_id: Optional[str] = None,
    limit: int = 10,
    instance_ids: Optional[List[str]] = None,
    level: Optional[Any] = None,
    alert_type: Optional[Any] = None,
) -> Dict[str, Any]:
    if monitor_obj_id not in (None, ""):
        obj_id = str(monitor_obj_id).strip()
        if not obj_id.isdigit():
            return wrap_error(
                "monitor_obj_id 必须是监控对象类型的数字 id（来自 monitor_list_objects 的 id）；"
                "CMDB 返回的 monitor_id、实例名、IP 或形如 1_IP_端口 的标识请放 instance_ids，不要填 monitor_obj_id。"
            )
    query_data = {
        "monitor_obj_id": monitor_obj_id,
        "limit": limit,
        "instance_ids": instance_ids or [],
        "level": level,
        "alert_type": alert_type,
    }
    return call_monitor_rpc(
        "query_latest_active_alerts",
        config,
        query_data=query_data,
    )


@tool(description=("【监控策略告警历史】按时间窗查询监控扫描告警片段。" "必填 monitor_obj_id、start、end；可筛实例/状态/级别。" "没写时区的时间按当前用户时区理解，不要当成 UTC；写了 Z 或 ±HH:MM 则按该偏移。"))
def monitor_query_alert_segments(
    monitor_obj_id: Optional[str] = None,
    start: Optional[Any] = None,
    end: Optional[Any] = None,
    config: RunnableConfig = None,
    instance_ids: Optional[List[str]] = None,
    status: Optional[Any] = None,
    level: Optional[Any] = None,
    alert_type: Optional[Any] = None,
    page: int = 1,
    page_size: int = 100,
) -> Dict[str, Any]:
    if not monitor_obj_id:
        return wrap_error("monitor_obj_id is required")
    if start in (None, ""):
        return wrap_error("start is required")
    if end in (None, ""):
        return wrap_error("end is required")
    try:
        tz_name = timezone_name_from_config(config)
        start_seconds = _alert_epoch_seconds(start, tz_name)
        end_seconds = _alert_epoch_seconds(end, tz_name)
    except (TypeError, ValueError, OverflowError, OSError) as exc:
        return wrap_error(str(exc))
    query_data = {
        "monitor_obj_id": monitor_obj_id,
        "start": start_seconds,
        "end": end_seconds,
        "instance_ids": instance_ids or [],
        "status": status,
        "level": level,
        "alert_type": alert_type,
        "page": page,
        "page_size": page_size,
    }
    return call_monitor_rpc(
        "query_monitor_alert_segments",
        config,
        query_data=query_data,
    )
