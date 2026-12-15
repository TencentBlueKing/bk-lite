"""OpsPilot 调用 MLOps 日志聚类。日志行不进工具参数。"""

import time
from dataclasses import dataclass
from typing import Annotated, Optional, Union

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from pydantic import Field

from apps.core.logger import opspilot_logger as logger
from apps.log.constants.victoriametrics import VictoriaLogsConstants
from apps.opspilot.metis.llm.tools.log.queries import _resolve_log_time_range
from apps.opspilot.metis.llm.tools.log.utils import call_log_rpc
from apps.opspilot.metis.llm.tools.mlops.bindings import binding_for, resolve_bound_serving
from apps.opspilot.metis.llm.tools.monitor.utils import format_monitor_caller_identity_required_error, resolve_monitor_user_info
from apps.opspilot.metis.llm.tools.user_clock import timezone_name_from_config
from apps.opspilot.services.python_sandbox.attachments import ATTACHMENT_GRANT_KEY, authorized_upload_texts
from apps.rpc.mlops import MLOps

SAMPLE_CAP = 5
LINE_BYTE_LIMIT = 10240
PREDICT_RPC_TIMEOUT_SECONDS = 70
NO_MATERIAL_MESSAGE = "没有日志可聚类。请把日志贴进对话，或上传 txt。"
NO_CONTENT_MESSAGE = "没有可聚类的内容"
KEYWORD_MESSAGE = "关键字必须出现在用户文本中"
LIMIT_MESSAGE = "limit 必须是正整数"
LOG_CLUSTERING_TOOL = "mlops_predict_log_clustering"

_TOOL_DESCRIPTION = (
    "用已绑定的日志聚类发布记录归纳日志。不要把日志行放进参数，也不要自己阅读整段日志。"
    "本轮有 txt 附件时读取附件全文；没有附件且用户要求使用原文时传 use_user_message=true；"
    "前两种都没有、且技能已选择日志管理工具时，按 keyword、成对的 start 和 end、log_group_ids 和更小的 limit 查询日志中心。"
    "用户点名了日志分组时，先调用 log_list_groups 取得分组 id，再传入 log_group_ids。不要把分组名称当作 id。"
    "有附件或原文时不要再传查询条件。聚类这一轮不要调用 log_search_structured。"
    "用户要阅读日志原文时，改调用 log_search_structured，那次结果不聚类。"
    "只绑定一个发布记录时不要传 serving_id。绑定多个时必须从工具说明里选择 serving_id。"
    "用户要求少于 1000 行时可以传更小的 limit。"
)


@dataclass(frozen=True)
class AttachmentSource:
    attachment_ids: tuple[int, ...]


@dataclass(frozen=True)
class PasteSource:
    text: str


@dataclass(frozen=True)
class LogCenterSource:
    keywords: tuple[str, ...]
    time_range: tuple[str, str]
    group_ids: tuple[str, ...]
    limit: int


@dataclass(frozen=True)
class MissingSource:
    message: str


LogSource = Union[AttachmentSource, PasteSource, LogCenterSource, MissingSource]


def mlops_predict_log_clustering_impl(
    use_user_message: bool = False,
    keyword: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
    log_group_ids: Optional[list] = None,
    limit: Optional[int] = None,
    serving_id: Optional[int] = None,
    config: RunnableConfig = None,
) -> dict:
    started = time.monotonic()
    configurable = _configurable(config)
    serving, serving_error = resolve_bound_serving(configurable, binding_for(LOG_CLUSTERING_TOOL), serving_id)
    if serving_error:
        return {"success": False, "error": serving_error}

    source = _select_log_source(
        _attachment_ids(configurable),
        _cluster_user_text(configurable),
        use_user_message is True,
        configurable.get("log_tool_selected") is True,
        keyword,
        start,
        end,
        log_group_ids,
        limit,
        timezone_name_from_config(config),
    )
    if isinstance(source, str):
        return {"success": False, "error": source}
    if isinstance(source, MissingSource):
        return {"success": False, "error": source.message}

    try:
        identity = resolve_monitor_user_info(config)
    except ValueError as exc:
        return {"success": False, "error": str(exc) or format_monitor_caller_identity_required_error(config)}

    if isinstance(source, LogCenterSource):
        fetched, fetch_error = _center_lines(source, config)
        if fetch_error:
            return {"success": False, "error": fetch_error}
        lines = fetched
    elif isinstance(source, AttachmentSource):
        lines = _text_lines(_attachment_text(source.attachment_ids, configurable.get(ATTACHMENT_GRANT_KEY)))
    else:
        lines = _text_lines(source.text)

    kept, dropped = _drop_oversize_lines(lines)
    if not kept:
        return {"success": False, "error": NO_CONTENT_MESSAGE}

    actor_context = {
        "username": identity["user"],
        "domain": identity["domain"],
        "team_id": identity["team"],
        "locale": configurable.get("locale") or "zh-Hans",
    }
    response = MLOps().predict_log_clustering_serving(
        serving_id=serving["id"],
        data=kept,
        config={"return_details": False, "max_samples": SAMPLE_CAP},
        actor_context=actor_context,
        _timeout=PREDICT_RPC_TIMEOUT_SECONDS,
    )
    if not isinstance(response, dict) or response.get("result") is False:
        logger.warning(
            "event=mlops_log_clustering_rejected serving_id=%s failed_stage=%s error_type=%s lines=%s dropped_lines=%s",
            serving["id"],
            "predict",
            "rejected",
            len(kept),
            dropped,
        )
        message = str(response.get("message") or "") if isinstance(response, dict) else ""
        return {"success": False, "error": message or "预测服务拒绝了这次请求"}
    logger.info(
        "event=mlops_log_clustering_finished serving_id=%s lines=%s dropped_lines=%s duration_ms=%s",
        serving["id"],
        len(kept),
        dropped,
        int((time.monotonic() - started) * 1000),
    )
    payload = response.get("data") if isinstance(response.get("data"), dict) else response
    return _model_cluster_view(payload if isinstance(payload, dict) else {}, dropped)


@tool(description=_TOOL_DESCRIPTION)
def mlops_predict_log_clustering(
    use_user_message: Annotated[bool, Field(description="没有附件时，是否把本轮用户原文当作日志")] = False,
    keyword: Annotated[Optional[str], Field(description="日志中心关键字，必须出现在用户原文中；省略则查询全部")] = None,
    start: Annotated[Optional[str], Field(description="查询开始时间，必须和 end 成对")] = None,
    end: Annotated[Optional[str], Field(description="查询结束时间，必须和 start 成对")] = None,
    log_group_ids: Annotated[Optional[list], Field(description="日志分组 id。用户点名分组时先调用 log_list_groups 取得 id。省略则使用调用者能看到的全部分组")] = None,
    limit: Annotated[Optional[int], Field(description="少于 1000 的返回条数；省略时用默认上限")] = None,
    serving_id: Annotated[Optional[int], Field(description="绑定多个发布记录时必填，值来自工具说明中的 id")] = None,
    config: RunnableConfig = None,
) -> dict:
    return mlops_predict_log_clustering_impl(
        use_user_message=use_user_message,
        keyword=keyword,
        start=start,
        end=end,
        log_group_ids=log_group_ids,
        limit=limit,
        serving_id=serving_id,
        config=config,
    )


def _configurable(config: Optional[RunnableConfig]) -> dict:
    if not isinstance(config, dict):
        return {}
    configurable = config.get("configurable")
    return configurable if isinstance(configurable, dict) else {}


def _cluster_user_text(configurable: dict) -> str:
    text = configurable.get("cluster_user_text")
    return text if isinstance(text, str) else ""


def _attachment_ids(configurable: dict) -> list[int]:
    raw = configurable.get("cluster_attachment_ids")
    if not isinstance(raw, list):
        return []
    parsed = []
    for item in raw:
        if isinstance(item, bool):
            continue
        try:
            parsed.append(int(item))
        except (TypeError, ValueError):
            continue
    return parsed


def _select_log_source(
    attachment_ids: list[int],
    user_text: str,
    use_user_message: bool,
    log_tool_selected: bool,
    keyword: Optional[str],
    start: Optional[str],
    end: Optional[str],
    log_group_ids: Optional[list],
    limit: Optional[int],
    tz_name: Optional[str],
) -> Union[LogSource, str]:
    if attachment_ids:
        return AttachmentSource(tuple(attachment_ids))
    if use_user_message and user_text:
        return PasteSource(user_text)
    if log_tool_selected:
        return _log_center_source(keyword, start, end, log_group_ids, limit, user_text, tz_name)
    return MissingSource(NO_MATERIAL_MESSAGE)


def _log_center_source(
    keyword: Optional[str],
    start: Optional[str],
    end: Optional[str],
    log_group_ids: Optional[list],
    limit: Optional[int],
    user_text: str,
    tz_name: Optional[str],
) -> Union[LogCenterSource, str]:
    text = keyword.strip() if isinstance(keyword, str) else ""
    if text and text.casefold() not in user_text.casefold():
        return KEYWORD_MESSAGE
    if limit is None:
        legal = min(1000, VictoriaLogsConstants.QUERY_LIMIT_MAX)
    elif isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        return LIMIT_MESSAGE
    else:
        legal = min(limit, VictoriaLogsConstants.QUERY_LIMIT_MAX)
    time_range, error = _resolve_log_time_range(start, end, tz_name)
    if error:
        return error["error"] if isinstance(error, dict) else str(error)
    groups = []
    if isinstance(log_group_ids, list):
        for item in log_group_ids:
            group = str(item or "").strip()
            if group:
                groups.append(group)
    return LogCenterSource(
        keywords=(text,) if text else (),
        time_range=(time_range[0], time_range[1]),
        group_ids=tuple(groups),
        limit=legal,
    )


def _center_lines(source: LogCenterSource, config: RunnableConfig) -> tuple[list[str], str]:
    result = call_log_rpc(
        "search_structured",
        config,
        query_data={
            "keywords": list(source.keywords),
            "time_range": list(source.time_range),
            "limit": source.limit,
            "log_group_ids": list(source.group_ids),
        },
    )
    if not isinstance(result, dict) or not result.get("success"):
        message = result.get("error") if isinstance(result, dict) else ""
        return [], message or "日志查询失败"
    return _message_lines(result.get("data")), ""


def _message_lines(data) -> list[str]:
    rows = data if isinstance(data, list) else []
    lines = []
    for item in rows:
        if isinstance(item, str):
            if item:
                lines.append(item)
            continue
        if isinstance(item, dict):
            message = item.get("message")
            if isinstance(message, str) and message:
                lines.append(message)
    return lines


def _attachment_text(attachment_ids: tuple[int, ...], grant) -> str:
    return "\n".join(authorized_upload_texts(grant, attachment_ids))


def _text_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line != ""]


def _drop_oversize_lines(lines: list[str]) -> tuple[list[str], int]:
    kept = []
    dropped = 0
    for line in lines:
        if len(line.encode("utf-8")) > LINE_BYTE_LIMIT:
            dropped += 1
        else:
            kept.append(line)
    return kept, dropped


def _sample_text(item) -> Optional[str]:
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        log = item.get("log")
        if isinstance(log, str):
            return log
    return None


def _model_cluster_view(payload: dict, dropped_lines: int) -> dict:
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    groups = []
    for group in payload.get("template_groups") or []:
        if not isinstance(group, dict):
            continue
        samples = []
        for item in group.get("sample_logs") or []:
            if isinstance(item, str):
                samples.append(item)
            if len(samples) == SAMPLE_CAP:
                break
        groups.append(
            {
                "cluster_id": group.get("cluster_id"),
                "template": group.get("template"),
                "count": group.get("count"),
                "percentage": group.get("percentage"),
                "sample_logs": samples,
            }
        )
    unknown = []
    for item in payload.get("unknown_logs") or []:
        text = _sample_text(item)
        if text is None:
            continue
        unknown.append(text)
        if len(unknown) == SAMPLE_CAP:
            break
    unknown_count = summary.get("unknown_logs")
    if isinstance(unknown_count, bool) or not isinstance(unknown_count, int):
        unknown_count = 0
    return {
        "success": True,
        "dropped_lines": dropped_lines,
        "summary": summary,
        "template_groups": groups,
        "unknown_count": unknown_count,
        "unknown_samples": unknown,
    }
