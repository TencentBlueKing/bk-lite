from typing import Any, Dict, Optional

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.monitor.utils.dimension import parse_instance_id
from apps.opspilot.metis.llm.common.tool_failure import attach_coverage
from apps.opspilot.metis.llm.tools.monitor.utils import call_monitor_rpc, wrap_error, wrap_success
from apps.opspilot.metis.llm.tools.search_terms import accepted_model_keyword, user_message_from_config

_INSTANCE_PAGE_SIZE_MAX = 100
_INSTANCE_PAGE_SIZE_DEFAULT = 20

_MONITOR_OBJECT_SUMMARY_KEYS = ("id", "name", "type", "type_info", "level", "parent", "display_name")
_INSTANCE_KEYWORD_KEYS = ("name", "id", "ip", "instance_id", "instance_name", "cmdb_id")
_OBJECT_TYPE_CHOICE_HINT = (
    "用户只给了实例名、未说明对象类型时：禁止根据名称形态猜测 Host、K8s Pod 或中间件。"
    "必须立即调用 request_user_choice（question_type=single_select），"
    "options 必须放入 monitor_list_objects 返回的全部真实对象 name，不要截断、不要改用 text、不要在对话里列出类型。"
    "用户已明确说是主机/Host、Pod 或中间件时，不要 request_user_choice，直接用对应对象 id 列实例。"
)
_EMPTY_INSTANCE_NEXT_HINT = (
    "禁止猜测、递增或改换 monitor_obj_id 重试，禁止截断名称按台循环。" "用户未声明类型时 request_user_choice（single_select）问对象类型；" "用户已声明主机/Pod/中间件时不要再问，把空列表当该类型下无匹配实例。"
)
_UNMATCHED_INSTANCE_KEYWORD_MESSAGE = (
    "该 monitor_obj_id 下未匹配 keyword。"
    "禁止猜测、递增或改换 monitor_obj_id 重试，禁止截断名称按台循环。"
    "用户未声明类型时不要把空列表当成最终结论，request_user_choice（single_select）问对象类型，"
    "options 用 monitor_list_objects 返回的全部对象类型名，禁止纯文本列出。"
    "用户已声明主机/Pod/中间件时不要再问类型，把空列表当该类型下无匹配实例。"
)
_EMPTY_INSTANCE_OBJECT_MESSAGE = (
    "该 monitor_obj_id 下没有实例。禁止猜测其他 ID。"
    "用户未声明类型时不要把空列表当成最终结论，request_user_choice（single_select）问对象类型，"
    "options 用 monitor_list_objects 返回的全部对象类型名。"
    "用户已声明类型时不要再问，把空列表当该类型下无此实例。"
)


def _summarize_monitor_objects(data: Any) -> Any:
    if not isinstance(data, list):
        return data
    summarized = []
    for item in data:
        if not isinstance(item, dict):
            summarized.append(item)
            continue
        summarized.append({key: item[key] for key in _MONITOR_OBJECT_SUMMARY_KEYS if key in item})
    return summarized


def _summarize_monitor_instances(data: Any) -> Any:
    if not isinstance(data, list):
        return data
    summarized = []
    for item in data:
        if not isinstance(item, dict):
            summarized.append(item)
            continue
        source_instance_id = item.get("instance_id")
        logical_id = _logical_instance_id(source_instance_id or item.get("id"))
        row = {"id": logical_id, "name": item.get("name"), "ip": item.get("ip") or None}
        if source_instance_id:
            row["instance_id"] = _logical_instance_id(source_instance_id)
        if item.get("cmdb_id"):
            row["cmdb_id"] = item["cmdb_id"]
        summarized.append(row)
    return summarized


def _instance_matches_keyword(item: Dict[str, Any], needle: str) -> bool:
    parts = [str(item.get(key) or "") for key in _INSTANCE_KEYWORD_KEYS]
    facts = item.get("summary_facts")
    if isinstance(facts, dict):
        parts.append(str(facts.get("asset.ip") or ""))
    return needle in " ".join(parts).lower()


def _instance_rows(data: Any) -> list:
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        for key in ("items", "results", "instances"):
            value = data.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    return []


def _object_type_labels(data: Any, *, limit: int = 12) -> list:
    labels = []
    seen = set()
    if not isinstance(data, list):
        return labels
    for item in data:
        if not isinstance(item, dict):
            continue
        label = str(item.get("name") or item.get("display_name") or "").strip()
        if not label or label in seen:
            continue
        seen.add(label)
        labels.append(label)
        if len(labels) >= limit:
            break
    return labels


def _ask_object_type_hint(data: Any) -> str:
    labels = _object_type_labels(data, limit=200)
    if not labels:
        return _OBJECT_TYPE_CHOICE_HINT
    if len(labels) == 1:
        return f"{_OBJECT_TYPE_CHOICE_HINT}当前只有一类对象：{labels[0]}，可直接使用其 id。"
    count_line = f"本次共 {len(labels)} 类对象。"
    if len(labels) <= 8:
        count_line += f"当前对象类型：{'、'.join(labels)}。"
    return f"{_OBJECT_TYPE_CHOICE_HINT}{count_line}用 single_select，options 必须包含 data 中每一条 name，不要截断，不要用 text。"


def _available_instance_names(items: list, *, limit: int = 20) -> list:
    names = []
    seen = set()
    for item in items:
        label = str(item.get("name") or item.get("ip") or "").strip()
        if not label or label in seen:
            continue
        seen.add(label)
        names.append(label)
        if len(names) >= limit:
            break
    return names


def _instance_ids_for_query(items: list, *, limit: int = 8) -> list:
    ids = []
    seen = set()
    for item in items:
        value = str(item.get("instance_id") or item.get("id") or "").strip()
        if not value or value in seen:
            continue
        seen.add(value)
        ids.append(value)
        if len(ids) >= limit:
            break
    return ids


def _logical_instance_id(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    parsed = parse_instance_id(text)
    if not parsed:
        return text
    return str(parsed[0])


def _page_bounds(page: int, page_size: int) -> tuple[int, int]:
    try:
        page_no = int(page)
    except (TypeError, ValueError):
        page_no = 1
    try:
        size = int(page_size)
    except (TypeError, ValueError):
        size = _INSTANCE_PAGE_SIZE_DEFAULT
    if page_no < 1:
        page_no = 1
    if size < 1:
        size = _INSTANCE_PAGE_SIZE_DEFAULT
    return page_no, min(size, _INSTANCE_PAGE_SIZE_MAX)


def _instance_page(data: Any) -> tuple[list, int | None, int | None, int | None]:
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        rows = [item for item in data["items"] if isinstance(item, dict)]
        return rows, _as_int(data.get("count")), _as_int(data.get("page")), _as_int(data.get("page_size"))
    return _instance_rows(data), None, None, None


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or value in (None, ""):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def _instance_query_hint(items: list, *, total: int | None = None) -> str:
    ids = _instance_ids_for_query(items)
    if not ids:
        return "后续查时序的 instance_ids 必须原样复制本列表每条记录的 instance_id 字段。" "禁止用 name、IP、id、cmdb_id，禁止用 CMDB 的 inst_id、inst_uuid、_id，禁止传负数。" "列表里没有的值不要编造。"
    shown = "、".join(ids)
    extra = " 等" if len(items) > len(ids) else ""
    if isinstance(total, int) and total > len(items):
        scope = f"本页 {len(items)} 条，共 {total} 条。"
    else:
        scope = f"本列表共 {len(items)} 个实例。"
    return (
        f"{scope}示例 instance_id：{shown}{extra}。"
        "示例不是查询范围。查全部实例的趋势或是否超阈值时调用 monitor_summarize_metric_trend，instance_ids 留空。"
        "若查原始时序，monitor_query_metric_data 的 instance_ids 必须带上本列表全部 instance_id，禁止只抄示例。"
        "禁止用 name、IP、id、cmdb_id，禁止用 CMDB 的 inst_id、inst_uuid、_id，禁止传负数。"
        "列表里没有的值不要编造。"
    )


@tool(
    description=(
        "列出 BK-Lite 已纳管监控对象类型，得到各类型 monitor_obj_id。"
        "查任意对象指标/告警前必须先调；用平台监控，不要 SSH/top/htop。"
        "用户未说明是主机/Pod/中间件时，禁止按名称猜类型；列出后必须 request_user_choice。"
        "用户已声明类型时不要再问，直接用对应 id。"
    )
)
def monitor_list_objects(
    config: RunnableConfig = None,
) -> Dict[str, Any]:
    result = call_monitor_rpc("monitor_objects", config)
    if not result.get("success"):
        return result
    summarized = _summarize_monitor_objects(result.get("data"))
    payload = wrap_success(summarized)
    payload["_next_step_hint"] = _ask_object_type_hint(summarized)
    return payload


@tool(
    description=(
        "按 monitor_obj_id 分页列出实例（含主机名和 IP）。每页最多 100 条，默认 20。"
        "monitor_obj_id 只能来自 list_objects 返回的对象 id，且须用户已明确类型或已选择；"
        "每个 obj_id 只调一次来取当前页，不要改 ID 重试，不要按台循环。"
        "返回的 coverage 写出本页覆盖和下一页参数，是否继续对照用户的原目标。"
        "keyword 用完整主机名/IP 或用户原词，且必须原样出现在用户原话里。禁止截断后按台循环，禁止猜测/递增 ID。"
        "状态、时间和查询口头语不要当 keyword，中英文都一样。服务端不会从整句另拆关键字。"
        "空列表且用户未声明类型时须 request_user_choice 问对象类型；已声明类型则不要再问。"
        "后续 instance_ids 必须原样复制本页每条记录的 instance_id 字段，禁止用 name、IP、id、cmdb_id，"
        "禁止用 CMDB 的 inst_id、inst_uuid、_id，禁止传负数，列表里没有的值不要编造。"
        "查全部实例的趋势时不要逐页抄 instance_id，改用 monitor_summarize_metric_trend 且 instance_ids 留空。"
    )
)
def monitor_list_object_instances(
    monitor_obj_id: str,
    keyword: Optional[str] = None,
    page: int = 1,
    page_size: int = _INSTANCE_PAGE_SIZE_DEFAULT,
    config: RunnableConfig = None,
) -> Dict[str, Any]:
    if not monitor_obj_id:
        return wrap_error("monitor_obj_id is required")
    page_no, size = _page_bounds(page, page_size)
    raw_keyword = accepted_model_keyword(keyword, user_message_from_config(config))
    rpc_kwargs: Dict[str, Any] = {
        "monitor_object_id": monitor_obj_id,
        "analysis_mode": "detail",
        "page": page_no,
        "page_size": size,
    }
    if raw_keyword:
        rpc_kwargs["keyword"] = raw_keyword
    result = call_monitor_rpc("query_monitor_instances", config, **rpc_kwargs)
    if not result.get("success"):
        return result
    items, total, returned_page, returned_size = _instance_page(result.get("data"))
    needle = raw_keyword.lower()
    matched = [item for item in items if _instance_matches_keyword(item, needle)] if needle else items
    payload = wrap_success(_summarize_monitor_instances(matched))
    if not isinstance(payload.get("data"), list):
        payload["data"] = []
    if isinstance(total, int):
        payload["count"] = total
    if isinstance(returned_page, int):
        payload["page"] = returned_page
    if isinstance(returned_size, int):
        payload["page_size"] = returned_size
    payload = attach_coverage(payload)
    if not items:
        if needle:
            payload["keyword"] = raw_keyword
            payload["message"] = _UNMATCHED_INSTANCE_KEYWORD_MESSAGE
            payload["_next_step_hint"] = _EMPTY_INSTANCE_NEXT_HINT
            return payload
        payload["message"] = _EMPTY_INSTANCE_OBJECT_MESSAGE
        payload["_next_step_hint"] = _EMPTY_INSTANCE_NEXT_HINT
        return payload
    if needle and not matched:
        payload["keyword"] = raw_keyword
        payload["message"] = _UNMATCHED_INSTANCE_KEYWORD_MESSAGE
        payload["available_names"] = _available_instance_names(items)
        payload["_next_step_hint"] = _EMPTY_INSTANCE_NEXT_HINT
        return payload
    payload["_next_step_hint"] = _instance_query_hint(payload["data"], total=total)
    return payload
