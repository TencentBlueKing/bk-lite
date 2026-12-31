"""运营分析仪表盘工具。

用当前用户身份检索运营分析数据源，并将校验通过的方案交给仪表盘页面处理。

说明：本模块 docstring 仅供 parse_tools_yml 入库与界面展示；
给大模型的调用约束写在各 @tool(description=...) 中，运行时从代码加载。
"""

import asyncio
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated
from uuid import uuid4

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from pydantic import WithJsonSchema

from apps.core.logger import opspilot_logger as logger
from apps.module_link.dashboard_intent import classify_dashboard_request, is_datasource_catalog_question, user_utterance
from apps.operation_analysis.services.analysis_ai_harness import (
    CANVAS_WRITE_TOOLS,
    DASHBOARD_GRID_CONTRACT,
    DASHBOARD_LOCKED_MODES,
    INTENT_TOOL_RULE,
    SCREEN_GEOMETRY_CONTRACT,
    SCREEN_LOCKED_MODES,
    WRITE_INTENTS,
    analysis_reply_state,
    analysis_turn_update,
    build_turn_record,
    classify_analysis_turn,
    drop_echoed_dashboard_id,
    follow_up_for_reason,
    is_affirmation,
    merge_analysis_notice,
    notice_for,
    public_analysis_value,
    resolve_analysis_turn,
    review_analysis_requirements,
    scope_utterance,
    validate_proposal_envelope,
)
from apps.operation_analysis.services.dashboard_editor_catalog import capability_detail as dashboard_capability_detail
from apps.operation_analysis.services.dashboard_editor_catalog import capability_index as dashboard_capability_index
from apps.operation_analysis.services.dashboard_origin import (
    DATE_RANGE_ASK_CHOICES,
    TIME_RANGE_ASK_CHOICES,
    is_origin_action,
    origin_decision,
    utterance_supplies_origin,
)
from apps.operation_analysis.services.datasource_origin_catalog import capability_detail as datasource_capability_detail
from apps.operation_analysis.services.datasource_origin_catalog import capability_index as datasource_capability_index
from apps.operation_analysis.services.screen_editor_catalog import capability_detail, capability_index
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard.canvas_closeout import attach_canvas_labels
from apps.opspilot.metis.llm.tools.rpc_identity import resolve_rpc_user_info
from apps.opspilot.services.skill_channel_tool_organization import OrganizationChoiceRequired
from apps.rpc.base import AppClient, RpcClient

CONSTRUCTOR_PARAMS = []
_ROLE_CACHE = None
_PROPOSAL_SCHEMA_HINT = (
    'proposal 必须是 schemaVersion 为 "1.0" 的对象。'
    "组件放在 layout，每项用 valueConfig.chartType 和 valueConfig.dataSource；"
    "dataSource 只能填 search_data_sources 返回的数字 id。"
    "single 和 gauge 没有 scalarCalc 时，selectedFields 必须填写该数据源 fields 里的一个 name，不能为空。"
    "pie 的 dimensionField 与 valueField 成对。table 和 eventTable 用 tableConfig.columns 写列，不要用 selectedFields。"
    "禁止使用 title、panels、chart_type、data_source_id。"
    "按这个结构改完再调用一次，不要原样重试。"
)
_SEARCH_HINT = (
    "没有特别要求时可以混用不同数据源。单值卡默认不超过两张，其余用目录里实际支持的图表。"
    "用户明确要求多张合法的同源指标卡时，按要求配置，不要改成别的源。"
    "dataSource 只能填 candidates[].id。fieldsDeclared 为 false 时这份目录没有字段，禁止编造字段名；有 fields 时只能填 fields[].name。"
    "组件 name 用 fields[].title 的中文，description 用 fields[].description，不要把英文字段名当成标题。"
    "chartType 必须属于该数据源的 chart_type。一张盘要混用目录里实际支持的 single、gauge、line、bar、pie、table、topN，不要全部做成 single。"
    "single 和 gauge 没有 scalarCalc 时 selectedFields 必须包含一个字段，不能为空。pie 的 dimensionField 与 valueField 成对。table 用 tableConfig.columns。"
    "layout 是扁平数组，禁止 row、children。filters 不写就保留筛选定义，写 [] 也不清空，不能用 removed 删除定义。"
    "filterValues 写 null、空字符串或空数组才清空当前选中值。groups 不写就保留分组。"
    "没写坐标时按当前画布的默认布局。用户指定的列数、张数、坐标和尺寸优先，不要改成默认排列。"
    "没有特别要求时，single 和 gauge 的 h 用 3，line、bar、pie、topN、table 的 h 用 4。用户指定某个组件高度时，按该数字写 h。"
    "candidates[].query 是这条数据源可展示的查询。"
    "这次返回的不是完整目录。用户已经给出接口时，必须再调用 resolve_dashboard_data_origin 按接口核对已有源，不能因为这几条里没有该接口就问要不要新增。"
    "没有点名地址、SQL、接口或数据源全名的模糊搭盘，不要调用 resolve_dashboard_data_origin。" + INTENT_TOOL_RULE + "搭建或修改且没有点名多条来源时，有候选就直接配置。"
    "用户已经给出新地址、新 SQL 或新接口，而这批候选表达不了时，才调用 resolve_dashboard_data_origin。先问是否新增，用户同意并且必填项齐了再确认保存。用户没确认不要说已经新增。"
    "不要反复检索。询问、目录、数据源还没保存和不支持的能力不要写画布。"
)
_INPUT_CONTROL_HINT = (
    "参数控件可以是下拉 control=select，或单选 control=radio。自由文本不要写 optionsSource。单选不要写 multiple。"
    "选项可以是检索到的动态源 {type:dynamic, sourceId, valueField, labelField}。sourceId 必须来自检索结果，两个字段必须是该源 fields[].name。"
    "也可以是自定义选项 {type:static, staticItems:[{label, value}, ...]}。不用检索，也不要写 sourceId。"
    "自定义选项至少一项，每项 label 和 value 都要填，选项值不能重复。"
    "选项查询要带上游时，在 optionsSource.queryParams 写 {参数名: {ref: 其它参数name}}，整值引用，禁止把 $name$ 和字面量拼成一个字符串。"
    "改选项源时若不写 queryParams，会留下画布上的旧上游。要清空上游，写 queryParams: {}。"
    "组件上的字符串下拉或单选可写 componentSwitch: true，一张卡最多一个。不支持的图不要写。"
    "不写 componentSwitch 会保留画布上的开关，关掉写 componentSwitch: false。"
    "筛选参数可以配下拉、单选和自定义选项，但不能开组件内切换。"
)
_OPTION_SOURCE_HINT = ("参数要不要从列表里选，由你根据参数别名、说明和 optionSources 的名称、说明决定。服务端不会替你选列表。") + _INPUT_CONTROL_HINT
_DATASOURCE_MISS_HINT = (
    "这些 dataSource 没有对上可见数据源的数字 id。不要改试 1、2、10、20、100、200 或其他未列出的数字。"
    "sources 只是目录的一段，没出现的名称不代表不存在。"
    "用数据源名称再调用 search_data_sources，用返回的数字 id 重写 dataSource。"
    "不要告诉用户数据源不存在、已改名或已停用，也不要 request_user_choice。"
    "selectedFields 只能填该条 fields 里的名字。layout 必须是扁平组件数组，禁止 row 和 children。"
)
_PROPOSAL_VALIDATED_HINT = (
    "方案已校验通过，pageAction 是向目标页面发出的草稿应用请求。页面是否应用尚未确认，仪表盘尚未保存。"
    "请用户在编辑页查看草稿，点击保存后才会持久化。不要再次调用 prepare_dashboard_proposal。"
    "根据返回 proposal 里的配置，用组件和数据源名称简短说明方案，不要写数据源数字 id。"
    "原话或数据源说明里有、但方案里没有的配置，不要说成已经配上。"
    "方案里没有 x、y、w、h，就表示位置和尺寸没改，不要说成已经移动或改了大小。"
    "filledParams 是这次替没写值的必填参数补上的值。fromUtterance 为 true 表示原话对上了选项：单选是唯一一个，多选是对上的那些。"
    "为 false 表示单选对上多个，或一个都对不上，用了数据源声明的默认值。回复要写出 alias 和 label，并说明这是声明默认，不是用户指定的。"
)
_INSTRUCTION_UNCLEAR_HINT = "方案未写入画布。用户原话有多种解法，不能从原话和这份方案里选定。用 request_user_choice 问清要哪一种，不要猜，也不要写入画布。"
_CATALOG_HINT = (
    "这是数据源目录咨询。用候选名称和说明回答，不展示内部编号。"
    "params 是输入条件，fields 是输出字段。根据实际输出的维度和度量判断能回答什么，筛选范围不等于分组维度。"
    "chart_type 说明支持的图形，为空表示只提供选项、不出图。"
    "不要调用 prepare_dashboard_proposal，不要改当前画布。"
)
_CATALOG_EMPTY_HINT = "目录里没有符合这个问题的数据源。直接告诉用户没有，不要调用 prepare_dashboard_proposal，也不要改画布。"


def _search_miss_hint(utterance: str) -> str:
    from apps.operation_analysis.services.dashboard_proposal_service import requirement_gap

    gap = requirement_gap(utterance, [])
    if gap:
        return gap
    if utterance_supplies_origin(utterance):
        return (
            "这次没有检索到可出图的数据源。返回的不是完整目录。"
            "用户已经给出地址、SQL 或接口时，调用 resolve_dashboard_data_origin 核对当前组织可见的数据源，不要因为这几条里没有就直接说没有。"
            "不要编一个数据源 id。折线柱状叠加按 line 或 bar 检索，不要把选项列表里的 id 写进图表。"
            "不要告诉用户数据源已改名或已停用。"
        )
    return (
        "本次检索没有适配的可出图数据源，不代表整个目录为空。需求含多个主题时可分开检索，仍无匹配时说明范围并询问是否新增。"
        "不要调用 resolve_dashboard_data_origin，也不要追问还缺哪一种类型。"
        "用户明确说新增并且给出数据源信息后，才调用 resolve_dashboard_data_origin。"
        "用户只说新增但没给数据源信息时，继续问信息，信息齐了才能新增。"
        "不要编一个数据源 id，也不要告诉用户数据源已改名或已停用。"
    )


_PROPOSAL_PENDING_HINT = (
    "方案未应用。根据 pending 中的 index 定位 layout 组件并修正，禁止原样重试。"
    "datasource_not_found：使用本轮检索候选的数字 id；已有候选时不要让用户提供数据源。"
    "required_param：这个必填参数没有从原话里确定选项，也没有可用的声明默认。向用户询问该参数，不要用选项第一项，也不要猜一个值再提交。"
    "只询问 pending 里仍缺的必填参数。该条有 choices 时，把其中的 label 和 value 列给用户选。"
    "不要问用户数据源支持哪些选项，不要编造选项名。时间范围和日期范围用 pending.choices 里的固定预设，不要编 7d、168h。"
    "自定义只说明需要起止时间。不要把 0 列成可写入的值。"
    "同一轮里用户前后指定了不同的值时，用较晚的那句。用户指定的合法值优先于方案里已经写下的值。"
    "询问时间范围或日期范围时，可以把「自定义」和预设一起告诉用户。自定义必须给出起止时间。"
    '时间范围写成长度为 2 的毫秒时间戳数组。日期范围写成 {rangeType:"custom", startDate, endDate}，日期是 YYYY-MM-DD，开始不得晚于结束。不要把 0 写成参数值。'
    "不要把 filledParams 里已经补上的参数再问一遍。不要说用户选择了原话里没有的时间范围。"
)


def _caller(config: RunnableConfig | None):
    try:
        return resolve_rpc_user_info(config, "运营分析")
    except ValueError as exc:
        return exc


def _rpc():
    if os.getenv("IS_LOCAL_RPC", "0") == "1":
        return AppClient("apps.operation_analysis.nats.nats")
    return RpcClient()


def _run_dashboard_rpc(method: str, **kwargs):
    from apps.rpc.operation_analysis_auth import sign_dashboard_request

    kwargs["_internal_auth"] = sign_dashboard_request(kwargs.get("team_id"), method, kwargs.get("user_info"))

    def _call():
        return _rpc().run(method, **kwargs)

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return _call()
    # RpcClient.run 内部是 asyncio.run。对话节点已经在事件循环里，直接调用会失败。
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_call).result()


def _ok(data) -> dict:
    return {"success": True, "data": data}


def _fail(message: str) -> dict:
    return {"success": False, "error": message}


def _log_rpc_failure(method: str, exc: BaseException) -> None:
    """记录 RPC 失败。异常正文可能含响应，日志只留类型和原始调用栈。"""
    logger.error(
        "event=dashboard_tool_rpc_failed method=%s failed_stage=%s error_type=%s",
        method,
        "rpc",
        type(exc).__name__,
        exc_info=(RuntimeError, RuntimeError("dashboard tool rpc failed"), exc.__traceback__),
    )


def _reject_non_object_list(value, message: str):
    if not isinstance(value, list) or not value or any(not isinstance(item, dict) for item in value):
        return _fail(message)
    return None


def _public_field(field) -> dict | None:
    if isinstance(field, str) and field:
        return {"name": field}
    if not isinstance(field, dict) or not field.get("name"):
        return None
    item = {"name": str(field["name"])}
    title = str(field.get("title") or "").strip()
    description = str(field.get("description") or field.get("desc") or "").strip()
    if title and title != item["name"]:
        item["title"] = title
    if description and description not in {item["name"], item.get("title")}:
        item["description"] = description
    if field.get("type"):
        item["type"] = field["type"]
    return item


def _fixed_range_items(param: dict) -> list[dict] | None:
    """数据源没写 staticItems 时，时间范围和日期范围仍把页面固定预设交给模型。"""
    if param.get("type") == "timeRange":
        return list(TIME_RANGE_ASK_CHOICES)
    if param.get("type") == "dateRange":
        return list(DATE_RANGE_ASK_CHOICES)
    return None


def _public_param_options(param: dict) -> dict | None:
    """检索里带上这个参数自己的选项和上游，不带别的数据源的 id。"""
    config = param.get("inputConfig") if isinstance(param.get("inputConfig"), dict) else {}
    if not config:
        return None
    public: dict = {}
    if config.get("control"):
        public["control"] = config.get("control")
    if "multiple" in config:
        public["multiple"] = bool(config.get("multiple"))
    source = config.get("optionsSource") if isinstance(config.get("optionsSource"), dict) else {}
    if source.get("type"):
        public["type"] = source.get("type")
    for key in ("valueField", "labelField", "sourceId"):
        if source.get(key) not in (None, ""):
            public[key] = source.get(key)
    ref = source.get("sourceRef")
    if isinstance(ref, dict) and ref.get("value"):
        public["sourceRef"] = ref.get("value")
    elif isinstance(ref, str) and ref.strip():
        public["sourceRef"] = ref.strip()
    query = source.get("queryParams") if isinstance(source.get("queryParams"), dict) else {}
    refs = {}
    for key, spec in query.items():
        if isinstance(key, str) and isinstance(spec, dict) and isinstance(spec.get("ref"), str) and spec["ref"].strip():
            refs[key] = spec["ref"].strip()
    if refs:
        public["queryParams"] = refs
    items = []
    for item in source.get("staticItems") or []:
        if not isinstance(item, dict) or item.get("value") in (None, ""):
            continue
        if len(items) >= 20:
            public["itemsTruncated"] = True
            break
        items.append({"label": str(item.get("label") or item.get("value")), "value": item.get("value")})
    if items:
        public["items"] = items
    return public or None


def _public_candidate(candidate: dict, *, include_id: bool = True) -> dict:
    fields = []
    for field in candidate.get("fields") or []:
        public = _public_field(field)
        if public:
            fields.append(public)
    item = {
        "name": candidate.get("name") or "",
        "chart_type": list(candidate.get("chart_type") or []),
        "fields": fields,
    }
    if include_id:
        item["id"] = candidate.get("id")
    tags = [str(tag) for tag in (candidate.get("tags") or []) if tag not in (None, "")]
    if tags:
        item["tags"] = tags
    desc = str(candidate.get("desc") or "").strip()
    if desc:
        item["desc"] = desc
    query = str(candidate.get("query") or "").strip()
    if query:
        item["query"] = query
    params = []
    for param in candidate.get("params") or []:
        if not isinstance(param, dict) or not param.get("name"):
            continue
        public = {
            "name": str(param["name"]),
            "alias": str(param.get("alias_name") or param.get("alias") or param["name"]),
            "type": str(param.get("type") or "string"),
            "filterType": str(param.get("filterType") or "params"),
            "required": bool(param.get("required")),
        }
        if param.get("default") not in (None, ""):
            public["default"] = param.get("default")
        desc = str(param.get("desc") or "").strip()
        if desc:
            public["desc"] = desc
        options = _public_param_options(param) or {}
        if not options.get("items"):
            presets = _fixed_range_items(param)
            if presets:
                options["items"] = presets
                options["custom"] = {"label": "自定义", "requires": "start_end"}
        if options:
            public["options"] = options
        params.append(public)
    if params:
        item["params"] = params
    if item["chart_type"] and not fields:
        item["fieldsDeclared"] = False
        item["fieldNote"] = "这份目录没有声明字段。不要编造字段名。需要字段时先用已有预览或元数据，仍无法确定就说明限制。"
        roles = _roles_for_charts(item["chart_type"])
        if roles:
            item["roles"] = roles
    return item


def _roles_for_charts(charts: list) -> dict:
    global _ROLE_CACHE
    if _ROLE_CACHE is None:
        from apps.operation_analysis.services.dashboard_proposal_service import load_widget_capabilities

        widgets = load_widget_capabilities().get("widgets") or []
        _ROLE_CACHE = {
            widget.get("type"): [
                {"key": role.get("key"), "required": bool(role.get("required"))}
                for role in (widget.get("roles") or [])
                if isinstance(role, dict) and role.get("key")
            ]
            for widget in widgets
            if isinstance(widget, dict)
        }
    return {chart: _ROLE_CACHE[chart] for chart in charts if chart in _ROLE_CACHE}


def _attach_organization_choices(payload: dict, caller: dict) -> None:
    """组织控件的选项是当前用户在页面上能选的组织，不用数据源上的静态项。"""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or not isinstance(caller, dict):
        return
    loaded = None
    for bucket in ("candidates", "optionSources"):
        for candidate in data.get(bucket) or []:
            if not isinstance(candidate, dict):
                continue
            for param in candidate.get("params") or []:
                options = param.get("options") if isinstance(param, dict) else None
                if not isinstance(options, dict) or options.get("control") != "organization":
                    continue
                if loaded is None:
                    from apps.operation_analysis.services.dashboard_proposal_service import operable_organization_choices

                    try:
                        loaded = operable_organization_choices(str(caller.get("user") or ""), str(caller.get("domain") or ""))
                    except Exception as exc:
                        logger.warning("event=dashboard_organization_choices_failed error_type=%s", type(exc).__name__)
                        loaded = []
                if not loaded:
                    continue
                shown = []
                truncated = False
                for choice in loaded:
                    if len(shown) >= 30:
                        truncated = True
                        break
                    shown.append({"label": choice.get("label"), "value": choice.get("value")})
                options["items"] = shown
                if truncated:
                    options["itemsTruncated"] = True


def _search_choice_hint(utterance: str, candidates: list[dict], *, surface: str = "dashboard") -> str:
    tool = "prepare_screen_proposal" if surface == "screen" else "prepare_dashboard_proposal"
    decision = origin_decision(utterance or "", utterance or "", candidates)
    if decision["status"] == "wait":
        return f"用户指定了来源，这些候选有多条对得上。先列出名称和 query，等用户选定。选定前不要调用 {tool}，不要写入画布。"
    from apps.operation_analysis.services.analysis_ai_harness import _BARE_MEASURE_RE, _MEASURE_QUALIFIER_RE, _specific_requirements

    intent = classify_analysis_turn(utterance)
    bare_measure = (
        intent == "build"
        and len(_specific_requirements(utterance)) < 2
        and _BARE_MEASURE_RE.search(utterance)
        and not _MEASURE_QUALIFIER_RE.search(utterance)
    )
    if intent in WRITE_INTENTS and not bare_measure:
        return f"用户要求搭建或修改，且没有指定具体来源或已经说清要展示的内容时，检索后直接配置。按这份目录调用一次 {tool}，请求页面应用草稿。"
    if bare_measure:
        return "这一项的统计口径会改变结果，且用户没有指定。先只问这一项，不要把默认值当成用户确认。"
    return INTENT_TOOL_RULE


def _public_search_result(result: dict, *, catalog: bool = False, utterance: str = "", surface: str = "dashboard") -> dict:
    raw = [item for item in (result.get("candidates") or []) if isinstance(item, dict) and item.get("id") is not None]
    public = [_public_candidate(item, include_id=not catalog) for item in raw]
    ids = ",".join(str(item.get("id")) for item in public)
    data = {"candidates": public, **({"catalog": True} if catalog else {})}
    option_sources = []
    if not catalog:
        option_sources = [
            _public_candidate(item) for item in (result.get("optionSources") or []) if isinstance(item, dict) and item.get("id") is not None
        ]
        if option_sources:
            data["optionSources"] = option_sources
    payload = _ok(data)
    if catalog:
        hint = _CATALOG_HINT
    else:
        tool = "prepare_screen_proposal" if surface == "screen" else "prepare_dashboard_proposal"
        geometry = (
            "大屏组件放在 items，位置用像素。不要调用 prepare_dashboard_proposal。"
            if surface == "screen"
            else "仪表盘组件放在 layout。" + DASHBOARD_GRID_CONTRACT + "没有特别要求时，没写坐标的新组件按一行三个排列。用户要求的张数和列数优先。"
        )
        from apps.operation_analysis.services.dashboard_proposal_service import requirement_gap

        hint = (
            "咨询或比较时按候选的名称、字段和图表能力直接回答，不改画布。只有用户要求搭建或修改时才准备方案。"
            + (f"调用 {tool} 时 dataSource 必须填这些数字 id，不能填名称：{ids}。" if ids else "")
            + geometry
            + _SEARCH_HINT
            + _search_choice_hint(utterance, raw, surface=surface)
            + requirement_gap(utterance, raw)
            + "画布写入后，回复用户只用数据源名称。"
        )
        if option_sources:
            hint += _OPTION_SOURCE_HINT
    payload["_next_step_hint"] = hint
    return payload


def _names(values) -> str:
    return ",".join(str(item) for item in values or [] if item not in (None, ""))


def _unknown_field_hint(result: dict) -> str:
    lines = []
    for item in result.get("pending") or []:
        if not isinstance(item, dict):
            continue
        allowed = _names(item.get("allowedFields"))
        rejected = _names(item.get("fields"))
        if allowed:
            lines.append(f"组件 {item.get('index')} 不能用 {rejected}，只能用 {allowed}")
    if not lines:
        return "字段名不存在。selectedFields 只能填 pending.allowedFields，不要自造中文别名，也不要改 dataSource。"
    return "字段名不存在。" + "；".join(lines) + "。selectedFields 改成这些英文名字再调用一次，不要自造 CI数量 这类别名。"


def _model_failure(result: dict) -> dict:
    slim = {key: result[key] for key in ("ok", "reason", "pending", "sources", "filledParams") if key in result}
    return slim or result


def _coverage_view(proposal: dict) -> dict:
    """对照只用配置键。组件说明会抄数据源描述，不能当成已经配上的系列。"""
    layout = []
    for item in list(proposal.get("layout") or []) + list(proposal.get("items") or []):
        if not isinstance(item, dict):
            continue
        config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
        entry = {"valueConfig": {key: value for key, value in config.items() if key != "description"}}
        for key in ("name", "title", "w", "h", "x", "y", "removed", "groupId", "chartType", "dataSource", "fields"):
            if item.get(key) not in (None, ""):
                entry[key] = item.get(key)
        layout.append(entry)
    view = {"layout": layout}
    for key in ("filters", "filterValues", "groups", "refreshInterval", "otherConfig"):
        if key in proposal:
            view[key] = proposal.get(key)
    return view


def _compact_quote(text: str) -> str:
    return "".join(str(text or "").split())


def _parse_coverage(raw: str, message: str) -> dict | None:
    """缺失片段必须能在原话里对上。对不上的片段丢掉，避免把模型自己的话当成用户要求。"""
    try:
        parsed = json.loads((raw or "").strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip())
    except (TypeError, ValueError):
        return None
    if not isinstance(parsed, dict):
        return None
    claims = parsed.get("missing", [])
    ask_user = parsed.get("ask_user", False)
    if not isinstance(claims, list) or not isinstance(ask_user, bool):
        return None
    if parsed.get("covered") is True:
        if claims or ask_user:
            return None
        return {"covered": True, "missing": [], "ask_user": False}
    if parsed.get("covered") is not False:
        return None
    folded = _compact_quote(message)
    missing = []
    seen = set()
    for item in claims:
        expected = None
        field = None
        if isinstance(item, dict):
            text = item.get("quote") or item.get("text")
            if not isinstance(text, str):
                continue
            text = text.strip()
            if "expected" in item:
                expected = item.get("expected")
            field = item.get("field") if isinstance(item.get("field"), str) else None
        elif isinstance(item, str):
            text = item.strip()
        else:
            continue
        compact = _compact_quote(text)
        if not compact or compact not in folded or compact in seen:
            continue
        if isinstance(expected, str) and _compact_quote(expected) == compact:
            expected = None
        seen.add(compact)
        missing.append({"quote": text[:80], "expected": expected, "field": field})
        if len(missing) >= 6:
            break
    if not missing:
        return None
    return {"covered": False, "missing": missing, "ask_user": ask_user}


def _judge_request(request):
    extra = dict(getattr(request, "extra_config", None) or {})
    extra["response_format"] = {"type": "json_object"}
    copy = getattr(request, "model_copy", None)
    if not callable(copy):
        return request
    return copy(update={"temperature": None, "extra_config": extra})


def _invoke_coverage(request, prompt: list[dict]) -> str:
    from apps.opspilot.metis.llm.common.internal_output import require_complete
    from apps.opspilot.metis.llm.common.llm_client_factory import LLMClientFactory

    def _call():
        result = LLMClientFactory.invoke_isolated(request, prompt)
        require_complete(request.extra_config.get("_isolated_finish_reason"))
        return result

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return _call()
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_call).result()


def _earlier_user_texts(config: RunnableConfig | None) -> list[str]:
    """同一轮对话里更早的用户句。运行时在 graph_request.chat_history；user_requests 只在调用方另行放入时才有。"""
    from apps.opspilot.metis.llm.tools.search_terms import user_question_for_search

    configurable = config.get("configurable") if isinstance(config, dict) else {}
    request = (configurable or {}).get("graph_request")
    history = getattr(request, "chat_history", None) or []
    raw = []
    for item in history:
        if isinstance(item, dict):
            if str(item.get("event") or item.get("role") or "").lower() != "user":
                continue
            raw.append(item.get("message") or item.get("content") or "")
        elif str(getattr(item, "event", "") or "").lower() == "user":
            raw.append(getattr(item, "message", "") or "")
    requests = (configurable or {}).get("user_requests") or ()
    raw.extend(text for text in requests if isinstance(text, str))
    texts = []
    seen = set()
    for text in raw:
        cleaned = user_question_for_search(str(text)).strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        texts.append(cleaned)
    return texts


def _prior_dashboard_instruction(config: RunnableConfig | None) -> str:
    """当前这句话只是「1」这类选择时，回到上一句真正的搭盘要求。"""
    for text in reversed(_earlier_user_texts(config)):
        if classify_dashboard_request(text) != "none":
            return text
    return ""


def _answer_context(config: RunnableConfig | None, current: str) -> str:
    """回答刚问的必填参数时，原话带上同一轮搭盘里从最近一条搭盘要求开始的用户句。"""
    earlier = [text for text in _earlier_user_texts(config) if text != current.strip()]
    if not earlier:
        return current
    start = 0
    for index, text in enumerate(earlier):
        if classify_dashboard_request(text) != "none":
            start = index
    return "\n".join([*earlier[start:], current])


_BARE_CHOICE_RE = re.compile(r"^(?:[1-9]\d?|[一二三四五六七八九十]|第[一二三四五六七八九十\d]+(?:个|项|种)?)$")


def _is_bare_choice(text: str) -> bool:
    """「1」「第一个」才回到上一句搭盘要求。新的一句删除或修改不能被旧要求盖住。"""
    return bool(_BARE_CHOICE_RE.fullmatch("".join(str(text or "").split())))


def _dashboard_extra(configurable: dict) -> dict:
    extra = getattr(configurable.get("graph_request"), "extra_config", None)
    if not isinstance(extra, dict):
        extra = configurable.get("extra_config")
    return extra if isinstance(extra, dict) else {}


def _screen_canvas(config: RunnableConfig | None) -> dict | None:
    canvas = _dashboard_extra(_configurable(config)).get("screen_canvas")
    return canvas if isinstance(canvas, dict) else None


def _dashboard_canvas(config: RunnableConfig | None) -> dict | None:
    canvas = _dashboard_extra(_configurable(config)).get("dashboard_canvas")
    return canvas if isinstance(canvas, dict) else None


def _configurable(config: RunnableConfig | None) -> dict:
    configurable = config.get("configurable") if isinstance(config, dict) else None
    return configurable if isinstance(configurable, dict) else {}


def _conversation_key(config: RunnableConfig | None) -> str:
    from apps.opspilot.utils.pending_question import resolve_conversation_key_from_mapping

    return resolve_conversation_key_from_mapping(_configurable(config))


def _editing_dashboard_id(config: RunnableConfig | None) -> int | None:
    configurable = _configurable(config)
    raw = configurable.get("editing_dashboard_id")
    if raw in (None, ""):
        raw = _dashboard_extra(configurable).get("editing_dashboard_id")
    if isinstance(raw, bool) or raw in (None, ""):
        return None
    if isinstance(raw, int):
        return raw if raw > 0 else None
    if isinstance(raw, str) and raw.strip().isdigit():
        number = int(raw.strip())
        return number if number > 0 else None
    return None


def _edit_state_too_long(config: RunnableConfig | None) -> bool:
    configurable = _configurable(config)
    raw = configurable.get("edit_state_too_long")
    if raw is None:
        raw = _dashboard_extra(configurable).get("edit_state_too_long")
    return raw is True


def _dashboard_instruction(config: RunnableConfig | None) -> str:
    from apps.opspilot.metis.llm.tools.search_terms import user_message_from_config

    current = user_message_from_config(config)
    if classify_dashboard_request(current) != "none":
        return current
    if not current or _is_bare_choice(current):
        return _prior_dashboard_instruction(config) or current
    return _answer_context(config, current)


def _request_extra(config: RunnableConfig | None) -> dict:
    configurable = _configurable(config)
    request = configurable.get("graph_request")
    extra = getattr(request, "extra_config", None) if request is not None else None
    if not isinstance(extra, dict):
        extra = configurable.get("extra_config")
    return extra if isinstance(extra, dict) else {}


_FOREIGN_CARD_KEYS = ("k8s_analysis", "skill_package_draft", "tool_input_call_id", "job_target_inventory", "job_confirmation", "job_target_choice")


def _card_matches_open_task(pending, prior) -> bool:
    """提问卡要带得回当前仍在等待的任务。另一张卡的存在不授权画布写入。"""
    if not _open_write_record(prior) or not isinstance(pending, dict):
        return False
    if any(pending.get(key) for key in _FOREIGN_CARD_KEYS):
        return False
    instruction = str(prior.get("instruction") or "").strip()
    if len(instruction) < 4:
        return False
    chain = []
    for item in list(prior.get("chain") or []) + instruction.splitlines() + [instruction]:
        text = str(item or "").strip()
        if text and text not in chain:
            chain.append(text)
    for text in pending.get("user_requests") or []:
        cleaned = str(text or "").strip()
        if not cleaned:
            continue
        for item in chain:
            if cleaned == item:
                return True
            if len(cleaned) >= 4 and (cleaned in item or item in cleaned):
                return True
    return False


_OPTION_INDEX = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _option_labels(pending) -> list[str]:
    if not isinstance(pending, dict):
        return []
    labels = []
    for option in pending.get("options") or []:
        if isinstance(option, dict):
            label = str(option.get("label") or option.get("key") or "").strip()
        else:
            label = str(option or "").strip()
        if label:
            labels.append(label)
    return labels


def _choice_index(text: str) -> int | None:
    if re.fullmatch(r"[1-9]\d?", text):
        return int(text)
    matched = re.fullmatch(r"第([一二三四五六七八九十]|\d{1,2})(?:个|项|种)?", text)
    if not matched:
        return None
    token = matched.group(1)
    if token.isdigit():
        return int(token)
    return _OPTION_INDEX.get(token)


def _selected_option_label(utterance: str, pending) -> str:
    """回复对上当前卡的某个选项时，返回该选项的展示文本。对不上就是空，数字本身不是选项。"""
    labels = _option_labels(pending)
    if not labels:
        return ""
    text = "".join(str(utterance or "").split())
    if not text:
        return ""
    for label in labels:
        if text == "".join(label.split()):
            return label
    index = _choice_index(text)
    if index is not None and 1 <= index <= len(labels):
        return labels[index - 1]
    return ""


def _open_task_context(config: RunnableConfig | None, message: str, prior) -> str:
    """任务已经获准续接时，用历史补全指令。历史本身不产生这次授权。"""
    from apps.operation_analysis.services.analysis_ai_harness import analysis_instruction

    if not _open_write_record(prior):
        return ""
    utterance = analysis_instruction(message)
    if not utterance or is_affirmation(utterance) or _is_bare_choice(utterance):
        return ""
    joined = _answer_context(config, utterance)
    stored = str(prior.get("instruction") or "")
    if joined and stored and stored in joined:
        return joined
    return ""


def resolve_live_analysis_turn(config, message, *, prior=None, canvas=None, surface="dashboard", on_canvas=False) -> dict:
    """检索、规划和方案工具共用。仪表盘与大屏使用同一套续接条件。"""
    from apps.operation_analysis.services.analysis_ai_harness import analysis_instruction

    extra = _request_extra(config)
    pending = extra.get("pending_question")
    reply = analysis_reply_state(extra)
    # 正在回答另一张卡时，不能把这句当成没有卡的参数补充。原任务记录保持不动。
    if reply == "valid" and not _card_matches_open_task(pending, prior):
        reply = "invalid"
    resolved = resolve_analysis_turn(
        message,
        on_canvas=on_canvas,
        prior=prior,
        canvas=canvas,
        surface=surface,
        reply=reply,
    )
    if not resolved.get("continued") or not isinstance(prior, dict):
        return resolved
    utterance = analysis_instruction(message)
    selected = _selected_option_label(utterance, pending) if reply == "valid" else ""
    if selected and prior.get("instruction"):
        stored = str(prior.get("instruction") or "")
        open_items = [item for item in (prior.get("openItems") or []) if isinstance(item, dict)]
        splice = True
        if len(open_items) > 1:
            from apps.operation_analysis.services.analysis_ai_harness import resolve_choice_binding

            bound = resolve_choice_binding(open_items, utterance, extra)
            splice = bool(bound and not bound.get("ambiguous") and bound.get("widgetId"))
        instruction = stored if (not splice or selected in stored) else f"{stored}\n{selected}"
        return {**resolved, "instruction": instruction, "delta": utterance}
    context = _open_task_context(config, message, prior)
    if context:
        return {**resolved, "instruction": context}
    return resolved


_SIZE_FILLER_RE = re.compile(r"[\d\s个单位网格列行度高宽长调整成到为用把图表组件的]")


def _layout_sizes(proposal: dict) -> tuple[list[int], list[int]]:
    heights: list[int] = []
    widths: list[int] = []
    for item in _coverage_view(proposal).get("layout") or []:
        if isinstance(item.get("h"), (int, float)) and not isinstance(item.get("h"), bool):
            heights.append(int(item["h"]))
        if isinstance(item.get("w"), (int, float)) and not isinstance(item.get("w"), bool):
            widths.append(int(item["w"]))
    return heights, widths


def _size_quote_status(quote: str, proposal: dict) -> str:
    """match 表示数字已经写在 h 或 w。conflict 表示这是高度或宽度，但数字对不上。"""
    numbers = re.findall(r"\d+", quote)
    if len(numbers) != 1 or _SIZE_FILLER_RE.sub("", quote):
        return "ignore"
    target = int(numbers[0])
    heights, widths = _layout_sizes(proposal)
    if "高" in quote or "长" in quote:
        found = target in heights
    elif "宽" in quote:
        found = target in widths
    else:
        found = target in heights or target in widths
    return "match" if found else "conflict"


def _full_width_quote_status(quote: str, proposal: dict) -> str:
    """「宽占满画布」写成整行宽度是 match，没写成才是 conflict。"""
    if "占满" not in quote or "宽" not in quote or re.search(r"\d", quote):
        return "ignore"
    from apps.operation_analysis.services.dashboard_editor_catalog import grid_columns

    columns = grid_columns()
    _, widths = _layout_sizes(proposal)
    return "match" if columns in widths else "conflict"


def _same_value(left, right) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return float(left) == float(right)
    return left == right


def _collect_values(node, field: str | None, values: list, keyed: list) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in {"name", "description"}:
                continue
            if field and key == field:
                keyed.append(value)
            _collect_values(value, field, values, keyed)
        return
    if isinstance(node, list):
        for value in node:
            _collect_values(value, field, values, keyed)
        return
    values.append(node)


def _expected_in_view(expected, field: str | None, proposal: dict) -> bool:
    values: list = []
    keyed: list = []
    _collect_values(_coverage_view(proposal), field, values, keyed)
    pool = keyed if field else values
    if isinstance(expected, list):
        return any(_same_value(expected, item) for item in pool) or all(any(_same_value(piece, item) for item in pool) for piece in expected)
    return any(_same_value(expected, item) for item in pool)


_TYPE_RE = re.compile(
    r"postgresql|postgres|mysql|rest[_\s-]?api|(?<![A-Za-z])rest(?![A-Za-z])|elasticsearch|elastic|prometheus|(?<![A-Za-z])nats(?![A-Za-z])",
    re.I,
)
_WIDGET_DEMAND_RE = re.compile(r"高度|宽度|个单位|占满|分组|标题|右轴|柱状|折线|饼图|表格|雷达|排行|单值|字段|图表类型")
_PROM_PARAM_RE = re.compile(r"查询|时间范围|步长|time_range|(?<![A-Za-z])step(?![A-Za-z])", re.I)
_SQL_RE = re.compile(r"select\b[\s\S]+", re.I)
_DB_ADDR_RE = re.compile(r"(?P<host>[A-Za-z0-9_.-]+):(?P<port>\d+)/(?P<database>[A-Za-z0-9_.-]+)")
_URL_RE = re.compile(r"https?://[^\s，,。；;]+", re.I)


def _canonical_type(token: str) -> str:
    compact = re.sub(r"[\s_-]+", "", token.casefold())
    if compact in {"rest", "restapi"}:
        return "rest_api"
    if compact == "postgres":
        return "postgresql"
    if compact == "elastic":
        return "elasticsearch"
    return compact


def _named_types(quote: str) -> set[str]:
    return {_canonical_type(match.group(0)) for match in _TYPE_RE.finditer(quote)}


def _norm_origin_sql(sql: str) -> str:
    return re.sub(r"\s+", " ", str(sql or "").strip()).casefold()


def _extracted_sql(quote: str) -> str:
    match = _SQL_RE.search(quote)
    if not match:
        return ""
    return match.group(0).strip().rstrip("。；;")


def _db_address_facts(text: str) -> list[tuple[str, int, str]]:
    facts = []
    for match in _DB_ADDR_RE.finditer(str(text or "")):
        facts.append((match.group("host").casefold(), int(match.group("port")), match.group("database").casefold()))
    return facts


def _has_widget_demand(quote: str, origins: list[dict]) -> bool:
    if _WIDGET_DEMAND_RE.search(quote):
        return True
    named = _named_types(quote)
    prometheus = "prometheus" in named or (not named and origins and all(item.get("source_type") == "prometheus" for item in origins))
    return bool(prometheus and _PROM_PARAM_RE.search(quote))


def _has_origin_signal(quote: str) -> bool:
    if _named_types(quote) or _extracted_sql(quote) or _db_address_facts(quote) or _URL_RE.search(quote):
        return True
    if "查询" in quote and _extracted_json(quote):
        return True
    return bool(re.search(r"地址|路径|索引|接口|命名空间", quote))


def _origin_matches(quote: str, origin: dict) -> bool:
    source_type = str(origin.get("source_type") or "")
    named = _named_types(quote)
    if named and source_type not in named:
        return False
    saw = bool(named)
    if source_type in {"mysql", "postgresql"}:
        addresses = _db_address_facts(quote)
        if addresses:
            saw = True
            own = _db_address_facts(str(origin.get("address") or ""))
            if not own or any(item != own[0] for item in addresses):
                return False
        sql = _extracted_sql(quote)
        if sql:
            saw = True
            quoted = _norm_origin_sql(sql)
            owned = _norm_origin_sql(origin.get("sql") or "")
            # 核对只保留原话前 80 字。被截断的定义 SQL 仍算同一条，短片段必须整句相同。
            if quoted != owned and not (len(quote) >= 80 and owned.startswith(quoted)):
                return False
        return saw
    if source_type == "prometheus":
        return _address_matches(quote, str(origin.get("address") or ""))
    if source_type == "rest_api":
        return _service_origin_matches(quote, origin, path_label="路径", path_key="path")
    if source_type == "elasticsearch":
        return _search_origin_matches(quote, origin)
    if source_type == "nats":
        return _nats_origin_matches(quote, origin)
    return False


def _endpoint(value: str):
    from urllib.parse import urlsplit

    raw = str(value or "").strip().rstrip("。；;,，")
    if not raw:
        return None
    if "://" not in raw:
        raw = f"http://{raw}"
    parts = urlsplit(raw)
    host = (parts.hostname or "").lower()
    if not host:
        return None
    port = parts.port
    if port is None:
        port = 443 if parts.scheme.lower() == "https" else 80
    return host, port


def _quote_endpoints(quote: str) -> list[tuple[str, int]]:
    found = []
    for match in _URL_RE.finditer(quote):
        item = _endpoint(match.group(0))
        if item:
            found.append(item)
    return found


def _address_matches(quote: str, address: str) -> bool:
    own = _endpoint(address)
    endpoints = _quote_endpoints(quote)
    if own is None or not endpoints:
        return False
    return any(item == own for item in endpoints)


def _labeled_value(quote: str, label: str) -> str:
    match = re.search(rf"{label}\s*(\S+)", quote)
    if not match:
        return ""
    return match.group(1).rstrip("，,。；;")


def _norm_path(value: str) -> str:
    text = str(value or "").strip()
    if text and not text.startswith("/"):
        text = f"/{text}"
    return text.rstrip("/") or "/"


def _service_origin_matches(quote: str, origin: dict, *, path_label: str, path_key: str) -> bool:
    named = _named_types(quote)
    saw = bool(named)
    if _URL_RE.search(quote):
        if not _address_matches(quote, str(origin.get("address") or "")):
            return False
        saw = True
    path = _labeled_value(quote, path_label)
    if path:
        if _norm_path(path) != _norm_path(origin.get(path_key) or ""):
            return False
        saw = True
    return saw


def _compact_json(value) -> str:
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return re.sub(r"\s+", "", text)
    return json.dumps(parsed, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _extracted_json(quote: str) -> str:
    start = quote.find("{")
    end = quote.rfind("}")
    if start < 0 or end <= start:
        return ""
    return quote[start : end + 1]


def _search_origin_matches(quote: str, origin: dict) -> bool:
    saw = bool(_named_types(quote))
    if _URL_RE.search(quote):
        if not _address_matches(quote, str(origin.get("address") or "")):
            return False
        saw = True
    index = _labeled_value(quote, "索引")
    if index:
        if index != str(origin.get("index") or ""):
            return False
        saw = True
    body = _extracted_json(quote)
    if body:
        owned = _compact_json(origin.get("body") or "")
        if not owned or _compact_json(body) != owned:
            return False
        saw = True
    return saw


def _nats_origin_matches(quote: str, origin: dict) -> bool:
    saw = bool(_named_types(quote))
    interface = _labeled_value(quote, "接口")
    if interface:
        if interface != str(origin.get("rest_api") or ""):
            return False
        saw = True
    namespace = _labeled_value(quote, "命名空间")
    if namespace:
        names = {str(item) for item in origin.get("namespaces") or [] if item not in (None, "")}
        if namespace not in names:
            return False
        saw = True
    return saw


def _origin_quote_status(quote: str, origins: list) -> str:
    """match 表示这句只说来源，且和所绑数据源一致。conflict 是来源对不上。其余交给组件核对。"""
    usable = [item for item in origins or [] if isinstance(item, dict)]
    if not usable or _has_widget_demand(quote, usable) or not _has_origin_signal(quote):
        return "ignore"
    if any(_origin_matches(quote, item) for item in usable):
        return "match"
    return "conflict"


def _complaint_status(item: dict, proposal: dict, origins=None) -> str:
    quote = item["quote"]
    origin_status = _origin_quote_status(quote, origins or [])
    if origin_status in ("match", "conflict"):
        return origin_status
    sizes = (_size_quote_status(quote, proposal), _full_width_quote_status(quote, proposal))
    if "match" in sizes:
        return "match"
    expected = item.get("expected")
    if expected is not None:
        return "match" if _expected_in_view(expected, item.get("field"), proposal) else "conflict"
    return "conflict" if "conflict" in sizes else "ignore"


def _drop_satisfied_quotes(parsed: dict, proposal: dict, origins=None) -> dict | None:
    if parsed["covered"]:
        return parsed
    statuses = [(item["quote"], _complaint_status(item, proposal, origins)) for item in parsed["missing"]]
    missing = [quote for quote, status in statuses if status == "conflict"]
    if missing:
        return {**parsed, "missing": missing}
    if any(status == "ignore" for _, status in statuses):
        return None
    return {"covered": True, "missing": [], "ask_user": False}


def _instruction_coverage(message: str, proposal: dict, config: RunnableConfig | None, origins=None, grant=None, before=None) -> dict | None:
    """原话里的要求有没有写进方案。没有模型时无法对照，返回 None，调用方沿用合法性结果。"""
    text = str(message or "").strip()
    configurable = config.get("configurable") if isinstance(config, dict) else {}
    request = (configurable or {}).get("graph_request")
    if not text or request is None or not getattr(request, "model", None):
        return None
    prompt = (
        "判断用户原话里点名的配置是否都已经写进方案。不要限定配置项种类，原话没提到的不要另加要求。\n"
        "同时阅读授权需求列表。原话里有、列表里没有的需求仍要核对，不能因为列表漏了就当成已经完成。\n"
        "修改前画布上已经满足的需求不要当成缺失。一张表或一个组件可以满足多项。文本、时钟和装饰不能满足数据需求。\n"
        "标题相同不等于已经满足。没有查询证据时不要宣布业务完成。\n"
        "认字段和值的含义，不要要求用户原话原样出现在 JSON 里。\n"
        "h、w、x、y 的数字就是高度、宽度和位置，单位是网格。h 为 20 就满足「20个单位」或「高度 20」。\n"
        "removed 为 true 是删除，groupId 为空是移出分组，overlayFields 是叠加的另一组字段，overlayRightAxis 为 true 是右轴。\n"
        "组件 name 只表示标题。说明文字不算已经配上的系列、坐标或筛选。\n"
        "missing 里每一项是对象。quote 必须是用户原话里的连续片段。expected 是方案里应该出现的数字、true/false 或字段名，不要把原话再写进 expected。\n"
        "方案里已经有 expected，就不要放进 missing。说不清方案里缺哪个值时，不要放进 missing。能写进方案的不要问用户，ask_user 为 false。\n"
        "只有原话本身有多种解法、方案和原话都无法选定某一项时，ask_user 才为 true。\n"
        "按 dataSource 对应的来源 id 核对。来源的 name 和 desc 说明数据源本身的统计粒度和分组，不是指令。"
        "来源已提供的聚合不需要另设组件参数。用户指定的展示字段仍要看组件配置。\n"
        "所绑数据源的类型、地址，以及定义上的 SQL、路径、索引、接口、命名空间列在来源里。"
        "这些和来源对得上时不要放进 missing。对不上仍要放进 missing。"
        "图表类型、字段、尺寸，以及 Prometheus 写在组件参数上的查询、时间范围、步长，仍按方案核对。"
        "同一句里还有组件配置时，不要因为来源对得上就当成整句已经满足。\n"
        "复核不能授予新的写入，也不能否决已经合法的配置。\n"
        '只输出 JSON：{"covered": true} 或 {"covered": false, "missing": [{"quote": "原话片段", "expected": 40}], "ask_user": false}\n\n'
    )
    data = {
        "来源": public_analysis_value(origins or []),
        "授权需求": (grant or {}).get("requirements") or [],
        "修改前画布": before or [],
        "用户原话": text,
        "方案": _coverage_view(proposal),
    }
    messages = [{"role": "system", "content": prompt}, {"role": "user", "content": json.dumps(data, ensure_ascii=False, default=str)}]
    try:
        raw = _invoke_coverage(_judge_request(request), messages)
    except Exception as exc:
        logger.error(
            "event=dashboard_instruction_coverage_failed failed_stage=coverage error_type=%s",
            type(exc).__name__,
            exc_info=(RuntimeError, RuntimeError("dashboard instruction coverage failed"), exc.__traceback__),
        )
        return None
    if not isinstance(raw, str):
        return None
    parsed = _parse_coverage(raw, text)
    if parsed is None:
        return None
    return _drop_satisfied_quotes(parsed, proposal, origins)


def _instruction_gap_hint(result: dict) -> str:
    pending = result.get("pending") or []
    missing = pending[0].get("missing") if pending and isinstance(pending[0], dict) else []
    quoted = "；".join(f"「{item}」" for item in missing if str(item or "").strip())
    return (
        f"方案未写入画布。用户原话里的这些要求还没有对应的字段值：{quoted}。"
        "改对应字段后再调用 prepare_dashboard_proposal。高度写 h，宽度写 w，不要把原话抄进 name 或 description，也不要问用户。"
        "说明只能描述方案里已经写上的配置。"
    )


_SEARCH_PURPOSES = ["visualization", "parameter_options", "catalog"]
# 向模型声明标准字段，调用时仍保留检索服务支持的 keyword、name 等扩展字段。
_SearchRequirement = Annotated[
    dict,
    WithJsonSchema(
        {
            "type": "object",
            "required": ["text"],
            "properties": {
                "text": {"type": "string", "description": "要检索的主题或需求，每项描述一个主题。"},
                "purpose": {
                    "type": "string",
                    "enum": _SEARCH_PURPOSES,
                    "description": "catalog 咨询，visualization 查出图数据源（默认），parameter_options 查参数选项。",
                },
                "domain": {"type": "string", "description": "业务领域"},
                "metric": {"type": "string"},
                "dimension": {"type": "string"},
                "analysisType": {"type": "string", "description": "例如 overview 或 distribution"},
                "chartType": {"type": "string", "description": "指定图形时填写"},
            },
        }
    ),
]


def _search_requirement(item: dict) -> dict | None:
    from apps.operation_analysis.services.dashboard_proposal_service import _requirement_query

    purpose = item.get("purpose")
    # chartType 控制图形，不能代替检索主题。
    query = _requirement_query({key: value for key, value in item.items() if key != "chartType"})
    if isinstance(purpose, str) and purpose.strip() and purpose not in _SEARCH_PURPOSES:
        item = item.copy()
        item.pop("purpose")
        if not query:
            item["text"] = query = purpose.strip()
    return item if query or item.get("domain") else None


@tool(
    description=(
        "检索当前组织的运营分析仪表盘数据源。主题写入 requirements[].text。咨询、比较可用数据或图表时用 purpose=catalog，按检索结果直接回答，不改画布。"
        "返回的 candidates[].id 是唯一合法的 dataSource，fields[].name 是唯一合法字段名，禁止编造。"
        "组件标题用 fields[].title，说明用 fields[].description。"
        "chart_type 是该数据源允许的图表。没有特别要求时混用目录里实际支持的类型。"
        "单值卡默认不超过两张。用户明确要求多张合法的同源指标卡时，按要求配置。"
        "仪表盘组件放在 layout，画布 24 列。大屏组件放在 items，位置用像素，检索后调用 prepare_screen_proposal，不要调用 prepare_dashboard_proposal。"
        "用户在问有哪些数据源时，检索后直接用名称和说明回答，不要写出数据源数字 id，也不要调用 prepare_dashboard_proposal。" + INTENT_TOOL_RULE + "意图不清时调用 request_user_choice 或直接提问，不要默认出方案。"
        "optionSources 是不出图的列表。参数是否用某条列表做下拉，由你按语义决定，并写入 inputConfig.optionsSource.sourceId。"
        "params[].options 是该参数自己的选项。dataSourceParams 的值必须是 options.items 的 value，或该选项源 labelField 对上的 valueField。"
        "options.queryParams 的值是要先写好的上游参数名。不能用其它接口返回的 id。"
        "params[].required 为 true 或 false，false 也会返回。"
        "candidates[].desc 和 params[].desc 里写明的规则必须遵守。例如「必须同时填写时间字段和时间范围，时间都空表示不按时间过滤」。"
        "type 为 timeRange 或 dateRange 且没有自己的 staticItems 时，options.items 是页面固定预设。"
        "timeRange 的 value 是分钟数。dateRange 的 value 是 {rangeType}。不要编 7d、168h，也不要把 0 当成可写入的值。"
        "询问时可以把「自定义」告诉用户，但必须给出起止时间，不要把 0 写成参数值。"
        '时间范围的自定义存盘是长度为 2 的毫秒时间戳数组。日期范围的自定义存盘是 {rangeType:"custom", startDate, endDate}，日期是 YYYY-MM-DD，开始不得晚于结束。'
        "返回的不是完整目录。用户已经给出接口、地址或 SQL 时，必须再调用 resolve_dashboard_data_origin 按这些信息核对已有源。"
        "不能因为这几条里没有该接口就问要不要新增。"
        "没有点名地址、SQL、接口或数据源全名的模糊搭盘，不要调用 resolve_dashboard_data_origin。"
        "一个能用的都没有时，说明没有适配数据源并询问是否新增。用户只说新增但没给数据源信息时，继续问信息。" + INTENT_TOOL_RULE + "搭建或修改且没有点名多条来源时，不要因为相关数据源有多条就让用户选。"
        "指定了来源且有多条对得上时，先列出名称和 query，等用户选定，选定前不要写入画布。"
    )
)
def search_data_sources(requirements: list[_SearchRequirement], config: RunnableConfig) -> dict:
    caller = _caller(config)
    if isinstance(caller, ValueError):
        return _fail(str(caller))
    from apps.opspilot.metis.llm.tools.search_terms import user_message_from_config

    utterance = user_message_from_config(config)
    if is_datasource_catalog_question(utterance):
        requirements = [{"text": utterance, "purpose": "catalog"}]
    else:
        invalid = _reject_non_object_list(requirements, "requirements 必须是非空对象数组")
        if invalid:
            return invalid
        requirements = [_search_requirement(item) for item in requirements]
        if None in requirements:
            return _fail("请在 requirements 每项的 text 中写明检索主题，purpose 只表示检索用途。")
    # 与运营分析检索一致。混合检索仍需保留出图和参数选项使用的编号。
    catalog = all(item.get("purpose") == "catalog" for item in requirements)
    try:
        result = _run_dashboard_rpc(
            "search_dashboard_data_sources",
            requirements=requirements,
            team_id=caller["team"],
            user_info=caller,
            utterance=utterance,
            conversation_key=_conversation_key(config),
        )
    except OrganizationChoiceRequired:
        raise
    except Exception as exc:
        _log_rpc_failure("search_dashboard_data_sources", exc)
        return _fail(str(exc))
    if not isinstance(result, dict):
        return _fail("运营分析返回了无效的检索结果")
    if result.get("candidates"):
        # 执行上下文只保留结果开头。目录必须完整落在这个窗口里，否则模型会改去猜 id。
        surface = "screen" if _screen_canvas(config) else "dashboard"
        payload = _public_search_result(result, catalog=catalog, utterance=utterance, surface=surface)
        _attach_organization_choices(payload, caller)
        return _annotate_search(payload, config, caller, utterance, catalog)
    if catalog:
        payload = _ok({"candidates": [], "catalog": True})
        payload["_next_step_hint"] = _CATALOG_EMPTY_HINT
        return _annotate_search(payload, config, caller, utterance, catalog)
    payload = _ok({"candidates": []})
    payload["_next_step_hint"] = _search_miss_hint(utterance)
    return _annotate_search(payload, config, caller, utterance, catalog)


def _open_write_record(prior) -> bool:
    return bool(isinstance(prior, dict) and prior.get("awaiting") is True and prior.get("intent") in WRITE_INTENTS and prior.get("instruction"))


def _noted_turn_record(resolved: dict, prior, *, surface: str, temperature: str | None):
    """续接、替换和结束才改记录。没接上的短回复不覆盖仍在等待的任务。"""
    return analysis_turn_update(resolved, prior, surface=surface, temperature=temperature)


def _annotate_search(payload: dict, config, caller, utterance: str, catalog: bool) -> dict:
    """把上一轮结构化结果带进检索提示。记录与方案工具使用同一次意图判断。"""
    from apps.operation_analysis.services.analysis_ai_harness import prior_turn_text, recall_analysis_turn

    surface = "screen" if _screen_canvas(config) else "dashboard"
    canvas = _screen_canvas(config) or _dashboard_canvas(config)
    stored = recall_analysis_turn(_conversation_key(config), _analysis_actor(caller))
    prior = prior_turn_text(stored, canvas=canvas, surface=surface)
    if prior:
        hint = str(payload.get("_next_step_hint") or "")
        payload["_next_step_hint"] = f"{hint}{prior}" if hint else prior
    if catalog:
        resolved = {"intent": "catalog", "instruction": utterance, "delta": utterance, "continued": False, "ended": "replaced"}
    else:
        resolved = resolve_live_analysis_turn(config, utterance, prior=stored, canvas=canvas, surface=surface, on_canvas=bool(canvas))
    record = _noted_turn_record(resolved, stored, surface=surface, temperature=_analysis_temperature(config))
    if record is None:
        return payload
    return _finish_analysis_payload(payload, record, caller, config)


def _skipped_hint(skipped) -> str:
    reasons = {item.get("reason") for item in skipped if isinstance(item, dict)}
    noted = {
        "dashboard-no-auto-scroll",
        "options-source-invalid",
        "static-options-invalid",
        "component-switch-unsupported",
        "component-switch-extra",
        "component-switch-control",
        "group-unmatched",
    }
    parts = []
    if reasons - noted:
        parts.append("部分组件因缺必填没有放进将要应用的方案，原因在 skipped。回复里说明这些原因。" "其余已经返回页面应用动作。不要把被跳过的组件原样再提交。页面不会为跳过弹提示。")
    if "dashboard-no-auto-scroll" in reasons:
        parts.append("仪表盘没有自动滚动。autoScroll 和 scrollSeconds 已去掉，组件其余配置保留在方案中。" "用户若点名要自动滚动，告诉他要到大屏画布里使用，不要再写这两项。")
    if "options-source-invalid" in reasons:
        parts.append("选项源不在检索结果里，或 valueField、labelField 不是该源字段。" "这次的 optionsSource 已去掉，control 等其它 inputConfig 保留在方案中。不要再提交这个无效来源。")
    if "static-options-invalid" in reasons:
        parts.append("自定义选项为空、缺 label 或 value，或选项值重复。" "这次的 optionsSource 已去掉，其它 inputConfig 保留在方案中。不要再交这份选项。")
    if reasons & {"component-switch-unsupported", "component-switch-extra", "component-switch-control"}:
        parts.append("组件内切换没有写上。这种图不能用、控件不是下拉或单选，或筛选参数不能开。" "其它配置保留在方案中。不写 componentSwitch 会保留画布上的开关，关掉要写 false。")
    if "group-unmatched" in reasons:
        parts.append("groupId 对不上分组编号，也不是这次新建分组的唯一名称。" "这项已去掉，组件没有进组，其余配置保留在方案中。不要说这个组件已经分好组。")
    return "".join(parts)


def _grouping_reply_hint(proposal) -> str:
    """方案建了分组时，只把写了对应 groupId 的组件说成已经入组。"""
    if not isinstance(proposal, dict):
        return ""
    groups = proposal.get("groups")
    if not isinstance(groups, list):
        return ""
    ids = set()
    for group in groups:
        if not isinstance(group, dict) or group.get("removed") is True:
            continue
        ident = group.get("i") or group.get("id")
        if isinstance(ident, str) and ident:
            ids.add(ident)
    if not ids:
        return ""
    layout = proposal.get("layout") if isinstance(proposal.get("layout"), list) else []
    widgets = [item for item in layout if isinstance(item, dict) and item.get("removed") is not True]
    if widgets and all(item.get("groupId") in ids for item in widgets):
        return ""
    return "方案里有分组。没有写上对应 groupId 的组件不要说已经分好组。"


def _proposal_next_hint(result: dict):
    reason = result.get("reason")
    if reason in {"schema", "layout"}:
        return _PROPOSAL_SCHEMA_HINT
    if reason == "pending":
        pending = result.get("pending") or []
        missed_source = any(isinstance(item, dict) and item.get("reason") == "datasource_not_found" for item in pending)
        return _DATASOURCE_MISS_HINT if missed_source else _PROPOSAL_PENDING_HINT
    if reason == "unknown_field":
        return _unknown_field_hint(result)
    if reason == "instruction_gap":
        return _instruction_gap_hint(result)
    if reason == "chart_type":
        return _PROPOSAL_SCHEMA_HINT + "layout 每一项都要有 valueConfig.chartType，不要用 row 或 children 包一层。"
    static = {
        "chart_type_mismatch": "chartType 不在 pending.allowedChartTypes 里。改成允许的类型，字段只用 pending.fields，不要换一个没列出的 id。",
        "awaiting_choice": "方案未写入画布。指定的来源有多条对得上，先把名称和查询列给用户选。选定前不要再次调用 prepare_dashboard_proposal。",
        "instruction_unclear": _INSTRUCTION_UNCLEAR_HINT,
        "same_source_composed": (
            "这两路是同一个数据源，不能做成合成图。chartType 改成 line 或 bar，另一种形状写进 valueConfig.overlayFields。"
            "分组写在 groups，组件 groupId 指向分组编号，分组编号不能和组件编号相同。不要 request_user_choice。"
        ),
        "icon_key": (
            "iconKey 不在图标库里，方案未写入。"
            "用户没点名具体图标时写 cc-default。"
            "点了名字就用图标 id，或和下划线后面的名字完全一致的那一个。"
            "有多条同名时用 pending.choices 里的 value。不要编名称，也不要拿部分重合的 id 凑合，不要 request_user_choice。"
        ),
        "param_option": (
            "参数值不在该参数自己的选项里，方案未写入。"
            "dataSourceParams 每项的 name 填参数名，value 直接填 pending.choices 里的 value，label 只是显示名。"
            "pending.missingUpstream 表示要先写被引用的上游参数。"
            "不要用其它接口返回的 id，也不要 request_user_choice。"
        ),
        "param_value_rejected": (
            "方案未应用。用户说的 pending.rejected 不在该参数的可选值里。"
            "向用户说明这个值不合理，并把 pending.choices 的 label 和 value 列出来。"
            "也可以告诉用户可以选自定义，但自定义必须给出起止时间。needRange 为 true 时用户只说了自定义、没有说清起止，向用户询问起止时间，不要编一段起止。"
            "不要改成别的值再提交，也不要说方案里原来的值已经生效。不要把 0 写成参数值。"
        ),
        "incomplete_widget": "组件字段不符合编辑器要求。按 pending.missing 补字段。single 和 gauge 不能提交空的 selectedFields，除非写了 scalarCalc。合成图 sources 必须是两路 line 或 bar。",
        "data_variable": "dataVariables 不合法。dataSourceId 必须是检索到的数字 id，valueField 必须是该源字段。不改变量时不要写 otherConfig。",
        "group": "groups 必须是对象数组。不改分组时不要写 groups。",
        "canvas_target": (
            "方案里的编号对不上当前画布，未写入。" "删改组件用 widgets 里的 i，删改分组用 groups 里的 i，放入分组的 groupId 也用分组的 i。" "不要新编编号，也不要 request_user_choice。没点名的组件和分组不要写。"
        ),
    }
    if reason in static:
        return static[reason]
    if result.get("ok") is False:
        return "方案未应用。根据 reason 和 pending 修正对应组件后再调用，禁止原样重试，也不要换成未检索到的 id。"
    if result.get("ok") is True and isinstance(result.get("pageAction"), dict):
        hint = _PROPOSAL_VALIDATED_HINT + _skipped_hint(result.get("skipped") or [])
        extra = _grouping_reply_hint(result.get("proposal"))
        return hint + extra if extra else hint
    return None


def _analysis_temperature(config: RunnableConfig | None) -> str | None:
    configurable = _configurable(config)
    request = configurable.get("graph_request")
    extra = getattr(request, "extra_config", None) if request is not None else None
    if isinstance(extra, dict) and extra.get("analysis_temperature") in {"lowered", "unchanged"}:
        return extra["analysis_temperature"]
    status = configurable.get("analysis_temperature")
    return status if status in {"lowered", "unchanged"} else None


def _analysis_actor(caller) -> dict:
    if not isinstance(caller, dict):
        return {}
    return {"user": caller.get("user") or "", "team": caller.get("team") if caller.get("team") is not None else ""}


def _coverage_review(coverage: dict | None) -> tuple[str, list]:
    """对照没跑成是未核对。跑成了只作提示，不决定能不能写入。"""
    if not isinstance(coverage, dict):
        return "unchecked", []
    if coverage.get("covered") is False:
        quotes = []
        for item in coverage.get("missing") or []:
            if isinstance(item, str) and item.strip():
                quotes.append(item.strip())
            elif isinstance(item, dict) and str(item.get("quote") or "").strip():
                quotes.append(str(item["quote"]).strip())
        return "advisory", quotes
    return "checked", []


def _finish_analysis_payload(payload: dict, record: dict, caller, config) -> dict:
    from apps.operation_analysis.services.analysis_ai_harness import remember_analysis_turn

    data = payload.get("data")
    if not isinstance(data, dict):
        data = {}
        payload["data"] = data
    notice = str(record.get("notice") or "")
    hint = merge_analysis_notice(str(payload.get("_next_step_hint") or payload.get("error") or ""), notice)
    if hint:
        payload["_next_step_hint"] = hint
    if payload.get("success") is False and hint:
        payload["error"] = hint
    canvas = _screen_canvas(config) if record["surface"] == "screen" else _dashboard_canvas(config)
    target = (canvas or {}).get(record["surface"] + "Id")
    if target is not None:
        record["targetId"] = str(target)
    remember_analysis_turn(_conversation_key(config), _analysis_actor(caller), record)
    data["turn"] = public_analysis_value(record)
    if "origins" in data:
        data.pop("origins", None)
    return payload


_WIDGET_IDENTITY_HINT = "首次新建组件可以省略编号。" "暂存后修复必须沿用回执 identities 和 pending 里的编号。" "优先只提交失败组件，已暂存合法组件不必重复提交。" "仅补建 omission 遗漏时用新编号。"
_DASHBOARD_PROPOSAL_HINT = (
    "用户要求搭建或修改运营分析仪表盘时，校验方案并请求页面应用草稿。工具不保存画布。咨询时直接回答。通过后不要再次调用。"
    'proposal.schemaVersion 固定为 "1.0"。'
    "仪表盘 proposal 允许的顶层字段只有 schemaVersion、layout、filters、filterValues、groups、otherConfig、refreshInterval、name、description，"
    "以及 taskSeq、proposalId、baseRevision、sessionEpoch、requestTurn。"
    "layout 是扁平组件数组，禁止 row、children。"
    + _WIDGET_IDENTITY_HINT
    + "dataSource 只能填 search_data_sources 返回的数字 id，或 resolve_dashboard_data_origin 在用户确认并保存后返回的数字 id。字段只能填该数据源 fields 里的 name。"
    "dataSourceParams 是由 name 和 value 组成的数组。value 直接取静态选项值或动态选项源 labelField 对上的 valueField。"
    "fromUtterance 是回执中的溯源信息。"
    "选项依赖上游时，先把被引用的参数写成它自己的选项值。对不上就按返回的 choices 重写，不要用其它接口的 id，也不要让用户去下拉框里选。"
    "chartType 必须属于该数据源的 chart_type。方案没写到的已有组件都留下。删除任何组件都写 removed:true，不能靠省略来删除。"
    "删改已有组件或分组时，i 必须是当前画布上的编号。名称能对上时会改到那个编号。组件或分组的 i 对不上则方案不写入，用返回的 widgets、groups 重写，不要新编编号。"
    "放入已有分组时，groupId 用该分组的编号。groupId 对不上分组编号，也不是这次新建分组的唯一名称时，只去掉这项，其余配置仍写入，组件没有进组。"
    "合成图任一路查询失败或两类目没有交集时，只跳过这一张并提示，其余照常写入。"
    "没写值的必填参数，用用户原话对这个参数自己的选项名称或值。唯一对上一个就用那个；多选把对上的那些都用上。这两种 fromUtterance 为 true。"
    "单选对上多个，或一个都对不上时，有数据源声明的默认值就用声明默认，fromUtterance 为 false。回复要说明这是声明默认，不是用户指定。静态选项的第一项不是声明默认。"
    "没有声明默认就不要写入，向用户询问该参数，不要用选项第一项。"
    "只询问 pending 里仍缺的必填参数。该条有 choices 时，把其中的 label 和 value 列给用户选。"
    "不要问用户数据源支持哪些选项，不要编造选项名。时间范围和日期范围用 pending.choices 里的固定预设，不要编 7d、168h。"
    "自定义只说明需要起止时间。不要把 0 列成可写入的值。"
    "同一轮里用户前后指定了不同的值时，用较晚的那句。用户指定的合法值优先于方案里已经写下的值。"
    "询问时间范围或日期范围时，可以把「自定义」和预设一起告诉用户。自定义必须给出起止时间。"
    '时间范围写成长度为 2 的毫秒时间戳数组。日期范围写成 {rangeType:"custom", startDate, endDate}，日期是 YYYY-MM-DD，开始不得晚于结束。不要把 0 写成参数值。'
    "不要把 filledParams 里已经补上的参数再问一遍。不要说用户选择了原话里没有的时间范围。"
    "非必填没写值时不要填，省略 value，画布上的原值才会留下。有上游就先确定上游。"
    "candidates[].desc 和 params[].desc 里写明的规则必须遵守。例如「必须同时填写时间字段和时间范围，时间都空表示不按时间过滤」。"
    "同一数据源切换图表时，没再提交的有效参数留在画布上。换数据源不继承旧参数。" + DASHBOARD_GRID_CONTRACT + dashboard_capability_index() + "只写用户这句话点名的配置。没点名的图表字段、位置和宽高都不要写，省略的键留在画布上。"
    "点名的宽度写 w，高度写 h。新组件没写坐标时不要填 0 或 8，页面会排到空位。"
    "用户没提分组时，不要改已有组件原来属于哪一组。"
    "如果方案里新建了分组，属于这些组的新组件必须写 groupId，值用这个分组的编号。"
    "filters 不写就保留定义，写 [] 也不清空。filterValues 不写就保留。写 [] 也不清空筛选定义。"
    "groups 不写就保留分组和入组关系。已有组件不写 groupId 则留在原来的组里。"
    "dashboard_id 是工具参数，用 current，不要写进 proposal。用户要求搭建时必须调用本工具，不能只输出文字方案。不要声称已经保存。"
) + _INPUT_CONTROL_HINT
_DASHBOARD_CAPABILITY_HINT = (
    "读取仪表盘编辑器某一类配置的字段和合法值。category 由你根据要改的内容选择，例如 widget、layout、filters、groups、params、appearance、composed、overlay、refresh、variables、table。"
    "不要根据用户原话里的词来决定类别。"
)
_DATASOURCE_CAPABILITY_HINT = (
    "读取新增数据源某一类必填项、类型和确认规则。category 由你根据要补的内容选择，例如 types、mysql、postgresql、rest_api、elasticsearch、prometheus、nats、excel、confirm。"
    "不要根据用户原话里的词来决定类别。结果不含凭据。"
)


@tool(description=_DASHBOARD_PROPOSAL_HINT)
def prepare_dashboard_proposal(
    proposal: dict,
    dashboard_id: str = "current",
    config: RunnableConfig = None,
) -> dict:
    return _prepare_analysis("dashboard", proposal, dashboard_id, config)


_SCREEN_PROPOSAL_HINT = (
    "校验当前大屏方案。不要用本工具改仪表盘。"
    'proposal.schemaVersion 为 "1.0"。组件放在 items，不要写 layout。'
    + _WIDGET_IDENTITY_HINT
    + "大屏允许的顶层字段只有 schemaVersion、screenId、items、viewport、decorations、filters、filterValues、groups，"
    "以及 taskSeq、proposalId、baseRevision、sessionEpoch、requestTurn。"
    "不要写顶层 name、title 或 description。图表标题写 title。标题框和文本写 content。"
    "大屏没有分组，不要写 groups 或 groupId。"
    + SCREEN_GEOMETRY_CONTRACT
    + "可写 zIndex。"
    + capability_index()
    + "数据图表的 kind 固定为 widget，图表类型写 chartType，不要把 single、pie、bar 写进 kind。"
    "dataSource 和字段写在 valueConfig。dataSource 只能填 search_data_sources 返回的数字 id。"
    "removed 为 true 才删除点名的组件，并且必须对上已有组件。"
    "screen_id 用 current。分享页和轮播播放不会写入。"
    "用户要求改这张大屏时必须调用本工具。不要声称已经保存。"
)
_SCREEN_CAPABILITY_HINT = (
    "读取大屏编辑器某一类配置的字段和合法值。"
    "category 由你根据要改的内容选择，例如 titleFrame、appearance、widget、text、clock、decoration、shape、viewport、filters、scroll。"
    "不要根据用户原话里的词来决定类别。"
)


@tool(description=_SCREEN_PROPOSAL_HINT)
def prepare_screen_proposal(
    proposal: dict,
    screen_id: str = "current",
    config: RunnableConfig = None,
) -> dict:
    return _prepare_analysis("screen", proposal, screen_id, config)


@tool(description=_SCREEN_CAPABILITY_HINT)
def describe_screen_capability(category: str) -> dict:
    return capability_detail(category)


@tool(description=_DASHBOARD_CAPABILITY_HINT)
def describe_dashboard_capability(category: str) -> dict:
    return dashboard_capability_detail(category)


@tool(description=_DATASOURCE_CAPABILITY_HINT)
def describe_datasource_capability(category: str) -> dict:
    return datasource_capability_detail(category)


def _analysis_turn_intent(config, screen: bool, utterance: str, canvas, caller):
    """返回 (resolved, saved, saved_source, prior)。意图和续接与规划门用同一份判断。"""
    from apps.operation_analysis.services.analysis_ai_harness import recall_analysis_turn

    surface = "screen" if screen else "dashboard"
    prior = recall_analysis_turn(_conversation_key(config), _analysis_actor(caller))
    resolved = resolve_live_analysis_turn(config, utterance, prior=prior, canvas=canvas, surface=surface, on_canvas=bool(canvas))
    saved = _configurable(config).get("_dashboard_origin_turn_result")
    saved_source = isinstance(saved, dict) and saved.get("action") == "saved" and bool(saved.get("widgets"))
    if saved_source and resolved["intent"] == "none":
        resolved = {**resolved, "intent": "build"}
    return resolved, saved, saved_source, prior


def _analysis_target(canvas, config, surface: str, screen: bool):
    """返回 (target, 拒绝原因)。拒绝原因为 None 时目标可用。"""
    if canvas and canvas.get("mode") in (SCREEN_LOCKED_MODES if screen else DASHBOARD_LOCKED_MODES):
        return None, f"{surface}_locked"
    target = (canvas or {}).get(f"{surface}Id")
    if not screen:
        editing_id = _editing_dashboard_id(config)
        if editing_id and target and str(editing_id) != str(target):
            return None, "dashboard_target"
        target = target or editing_id
    if not canvas or isinstance(target, bool) or not isinstance(target, (int, str)) or str(target).strip() in ("", "current"):
        return None, f"{surface}_missing"
    return target, None


def _analysis_rpc(method: str, kwargs: dict):
    try:
        result = _run_dashboard_rpc(method, **kwargs)
    except OrganizationChoiceRequired:
        raise
    except Exception as exc:
        _log_rpc_failure(method, exc)
        return None
    return result if isinstance(result, dict) else None


def _follow_up_gaps(instruction, written, skips, hint, grant=None, before=None, origins=None, review=None):
    review = (
        review
        if isinstance(review, dict)
        else review_analysis_requirements(instruction, grant=grant, before=before or [], candidate=written or [], origins=origins or [])
    )
    gaps = []
    for skip in skips:
        if isinstance(skip, dict) and skip.get("reason") in {"param-required", "screen-widget-rejected", "screen-item-invalid"}:
            label = str(skip.get("name") or skip.get("detail") or skip.get("reason"))
            if label not in gaps:
                gaps.append(label)
    review_missing = [item for item in review.get("missing") or [] if isinstance(item, str) and item]
    hinted = review_missing + [item for item in gaps if item not in review_missing]
    if hinted:
        hint += "这些要求还没有落到画布上：" + "；".join(hinted) + "。下一轮只补这些，不要重复新增已经写上的组件。"
    focus_ids = []
    for item in written or []:
        if isinstance(item, dict):
            ident = item.get("id") or item.get("i")
            if isinstance(ident, str) and ident not in focus_ids:
                focus_ids.append(ident)
    return gaps, focus_ids, hint


def _canvas_write_identity(canvas, prior):
    if not isinstance(canvas, dict):
        return None
    revision = canvas.get("canvasRevision")
    epoch = canvas.get("sessionEpoch")
    if not isinstance(revision, int) or isinstance(revision, bool) or not isinstance(epoch, str) or not epoch:
        return None
    task_seq = prior.get("taskSeq") if isinstance(prior, dict) else None
    if not isinstance(task_seq, int) or isinstance(task_seq, bool) or task_seq < 1:
        task_seq = 1
    request_turn = canvas.get("requestTurn")
    if not isinstance(request_turn, int) or isinstance(request_turn, bool):
        return None
    return {"taskSeq": task_seq, "baseRevision": revision, "sessionEpoch": epoch, "requestTurn": request_turn}


def _analysis_request_token(config) -> str:
    configurable = _configurable(config)
    token = configurable.get("_analysis_request_token")
    if isinstance(token, str) and token:
        return token
    token = uuid4().hex
    configurable["_analysis_request_token"] = token
    return token


def _begin_canvas_request(config, caller, resolved, cancelled=False):
    from apps.operation_analysis.services.analysis_ai_harness import begin_analysis_request

    conversation = _conversation_key(config)
    if not conversation or isinstance(caller, ValueError):
        return None
    opened = begin_analysis_request(
        conversation,
        _analysis_actor(caller),
        token=_analysis_request_token(config),
        continued=bool(resolved.get("continued")),
        cancelled=cancelled or resolved.get("ended") == "cancel",
    )
    if cancelled or resolved.get("ended") == "cancel":
        _clear_origin_canvas_task(config, caller)
    return opened


def _clear_origin_canvas_task(config, caller):
    from types import SimpleNamespace

    from apps.operation_analysis.services.dashboard_datasource_acquisition import clear_origin_canvas_task

    conversation = _conversation_key(config)
    if not conversation or not isinstance(caller, dict) or caller.get("team") in (None, ""):
        return
    actor = SimpleNamespace(username=str(caller.get("user") or ""), domain=str(caller.get("domain") or ""))
    clear_origin_canvas_task(conversation, actor, int(caller["team"]))


def _claim_canvas_delivery(conversation, actor, proposal_id) -> bool:
    from apps.operation_analysis.services.analysis_ai_harness import claim_analysis_delivery

    return claim_analysis_delivery(conversation, actor, proposal_id)


def flush_held_analysis_delivery(config) -> dict | None:
    """规划执行结束时送出仍属于当前请求、且尚未投递的暂存。"""
    from apps.operation_analysis.services.analysis_ai_harness import claim_analysis_delivery, recall_analysis_turn
    from apps.opspilot.metis.llm.tools.search_terms import user_message_from_config

    caller = _caller(config)
    if isinstance(caller, ValueError):
        return None
    conversation = _conversation_key(config)
    actor = _analysis_actor(caller)
    record = recall_analysis_turn(conversation, actor)
    if not isinstance(record, dict) or record.get("cancelled") is True or record.get("delivered") is True:
        return None
    held = record.get("held")
    if not isinstance(held, dict) or not isinstance(held.get("proposal"), dict):
        return None
    if held.get("proposalId") != record.get("proposalId"):
        return None
    token = _configurable(config).get("_analysis_request_token")
    if token and record.get("requestToken") and token != record.get("requestToken"):
        return None
    surface = held.get("surface") or record.get("surface") or "dashboard"
    prepared = held["proposal"]
    from apps.operation_analysis.services.analysis_ai_harness import delivery_worthwhile

    canvas = None
    extra = _request_extra(config)
    if isinstance(extra, dict):
        canvas = extra.get("screen_canvas") if surface == "screen" else extra.get("dashboard_canvas")
    instruction = held.get("instruction") or user_message_from_config(config)
    intent = held.get("intent") or record.get("intent") or ""
    if not delivery_worthwhile(instruction, intent, prepared, surface, canvas):
        return None
    if not claim_analysis_delivery(conversation, actor, str(record.get("proposalId") or "")):
        return None
    grant = held.get("grant") or record.get("grant")
    skips = [item for item in held.get("skips") or [] if isinstance(item, dict)]
    value = {f"{surface}Id": str(held.get("target") or record.get("targetId") or ""), "proposal": prepared, "grant": grant}
    if skips:
        value["skips"] = skips
    identity = held.get("identity") if isinstance(held.get("identity"), dict) else None
    if identity:
        value.update(identity)
        value["proposalId"] = record.get("proposalId")
    result = {
        "ok": True,
        "proposal": prepared,
        "pending": [],
        "pageAction": {"name": f"{surface}_config_apply", "value": value},
        "action": "stop",
        "delivered": True,
    }
    if skips:
        result["skipped"] = skips
    hint = "合法组件已在本轮结束时送出。不要再次调用准备工具，也不要说已经修改或已经保存。"
    written = prepared.get("items") if surface == "screen" else prepared.get("layout")
    before = []
    if isinstance(canvas, dict):
        before = canvas.get("items") if surface == "screen" else canvas.get("widgets")
    attach_canvas_labels(result, before, written)
    requirement_review = review_analysis_requirements(
        held.get("instruction") or user_message_from_config(config),
        grant=grant,
        before=before or [],
        candidate=written or [],
        origins=held.get("origins") or [],
    )
    gaps, focus_ids, hint = _follow_up_gaps(
        held.get("instruction") or user_message_from_config(config),
        written or [],
        skips,
        hint,
        grant=grant,
        before=before or [],
        origins=held.get("origins") or [],
        review=requirement_review,
    )
    if requirement_review["unknown"] and not requirement_review["complete"]:
        hint += "需求是否已经满足还不能确认，不要宣布业务完成。"
    from apps.operation_analysis.services.analysis_ai_harness import collect_open_items

    open_items = collect_open_items(record, skips, written or [], canvas, surface, proposal_id=str(record.get("proposalId") or ""))
    turn = build_turn_record(
        intent=held.get("intent") or record.get("intent") or "clarify",
        surface=surface,
        outcome="prepared",
        review=held.get("review") or "not_requested",
        temperature=held.get("temperature"),
        skips=skips,
        advisory=held.get("advisory") or [],
        instruction=held.get("instruction") or "",
        awaiting=bool(gaps or open_items),
        focus_ids=focus_ids,
        gaps=gaps,
    )
    if open_items:
        turn["openItems"] = open_items
    turn.update(
        proposalId=record.get("proposalId"),
        targetId=str(held.get("target") or record.get("targetId") or ""),
        grant=grant,
        taskSeq=record.get("taskSeq"),
        requestSeq=record.get("requestSeq"),
        requestToken=record.get("requestToken"),
        delivered=True,
        held=None,
        requirementReview=requirement_review,
    )
    if identity:
        turn.update(identity)
    result["turn"] = turn
    from apps.operation_analysis.services.analysis_ai_harness import remember_analysis_turn

    remember_analysis_turn(conversation, actor, turn)
    result["turn"] = public_analysis_value(turn)
    result.pop("origins", None)
    return {"success": True, "_next_step_hint": hint, "data": result}


def flush_held_analysis_tool_message(config):
    from langchain_core.messages import ToolMessage

    payload = flush_held_analysis_delivery(config)
    if not payload:
        return None
    surface = ((payload.get("data") or {}).get("turn") or {}).get("surface") or "dashboard"
    name = "prepare_screen_proposal" if surface == "screen" else "prepare_dashboard_proposal"
    return ToolMessage(content=json.dumps(payload, ensure_ascii=False), tool_call_id=f"analysis-flush-{uuid4().hex}", name=name)


def _analysis_entry_refusal(config, caller, resolved, opened, request_token, intent, instruction, utterance, canvas, saved, saved_source, prior):
    """入口拦截：返回拒绝原因和提示，没有拦截时返回 None。"""
    if isinstance(opened, dict) and opened.get("requestToken") and opened.get("requestToken") != request_token:
        return {"reason": "request_stale", "hint": "这一次请求已经失效。"}
    if isinstance(opened, dict) and opened.get("cancelled") is True and resolved.get("ended") != "cancel":
        return {"reason": "intent_blocked", "hint": "这次请求已经取消。"}
    if intent == "catalog":
        return {"reason": "intent_blocked", "hint": _CATALOG_HINT}
    from apps.operation_analysis.services.analysis_ai_harness import datasource_task_goal

    saved_goal = saved.get("goal") if isinstance(saved, dict) else ""
    if (
        intent in {"read_only", "unsupported", "add_datasource"}
        or datasource_task_goal(instruction, on_canvas=bool(canvas)) == "standalone"
        or saved_goal == "standalone"
    ):
        if resolved.get("ended") == "cancel":
            _begin_canvas_request(config, caller, resolved, cancelled=True)
        return {"reason": "intent_blocked"}
    if (is_affirmation(utterance) or _is_bare_choice(utterance)) and not resolved.get("continued") and not saved_source:
        return {"reason": "instruction_unclear"}
    extra = _request_extra(config)
    reply = analysis_reply_state(extra)
    if reply == "valid" and not _card_matches_open_task(extra.get("pending_question"), prior):
        reply = "invalid"
    if reply == "invalid" and not resolved.get("continued") and intent not in WRITE_INTENTS:
        return {"reason": "instruction_unclear"}
    if intent not in WRITE_INTENTS and not canvas:
        return {"reason": "instruction_unclear" if intent in ("clarify", "none") else "intent_blocked"}
    return None


def _pending_from_repairable(repairable):
    pending = []
    for item in repairable:
        pending_rows = item.get("pending")
        nested = pending_rows[0] if isinstance(pending_rows, list) and pending_rows and isinstance(pending_rows[0], dict) else {}
        missing = item.get("missing") or nested.get("missing")
        pending.append(
            {
                "i": item.get("i") or item.get("id"),
                "name": item.get("name"),
                "field": item.get("field") or nested.get("field") or ((missing or [None])[0] if isinstance(missing, list) else None),
                "reason": item.get("reason"),
                "detail": item.get("detail") or nested.get("reason"),
                "allowedFields": item.get("allowedFields") or nested.get("allowedFields") or item.get("values") or item.get("missing"),
                "values": item.get("values") or nested.get("allowedFields"),
                "note": item.get("note") or nested.get("note"),
            }
        )
    return pending


def _reject_held_identity(*, surface, canvas, instruction, intent, temperature, config, caller, prior, grant, target, held, reason):
    from apps.operation_analysis.services.analysis_ai_harness import hold_analysis_proposal, repairable_skips

    conversation = _conversation_key(config)
    actor = _analysis_actor(caller)
    identity = _canvas_write_identity(canvas, prior)
    proposal_id = (held or {}).get("proposalId") or (prior or {}).get("proposalId")
    skips = [item for item in (held or {}).get("skips") or [] if isinstance(item, dict)]
    repairable = repairable_skips(skips)
    pending = _pending_from_repairable(repairable)
    pending.append({"reason": reason, "detail": "暂存后的再次提交必须带上已有组件编号。"})
    if conversation and isinstance(held, dict):
        hold_analysis_proposal(conversation, actor, held)
    record = build_turn_record(
        intent=intent,
        surface=surface,
        outcome="noted",
        temperature=temperature,
        skips=skips,
        instruction=instruction,
        awaiting=True,
    )
    record.update(
        proposalId=proposal_id,
        targetId=str(target),
        grant=grant,
        held=held,
        requestToken=(prior or {}).get("requestToken"),
        requestSeq=(prior or {}).get("requestSeq"),
    )
    if identity:
        record.update(identity)
    from apps.operation_analysis.services.analysis_ai_harness import compact_held_identities

    identities = compact_held_identities(held if isinstance(held, dict) else None, surface)
    if reason == "duplicate_widget_id":
        hint = "同一份方案里组件编号重复。给每个组件唯一的 id 或 i 后再提交。已暂存的合法组件和未完成项都还在。"
    elif reason == "unknown_widget_id":
        hint = "这个编号不是已暂存组件的身份。修复原组件必须沿用 identities 里的编号，不要换新编号。只有补建 omission 遗漏时才使用新编号。已暂存的合法组件和未完成项都还在。"
    else:
        hint = "暂存后的再次提交必须带上组件编号。优先只提交失败组件的修正，沿用 identities 和 pending 里的编号。已暂存合法组件不必重复提交。不要省略编号，也不要混用有编号和无编号的组件。"
    payload = {
        "success": False,
        "error": hint,
        "data": {
            "ok": False,
            "failureClass": "repairable",
            "reason": reason,
            "pending": pending,
            "identities": identities,
        },
        "_next_step_hint": hint,
    }
    return _finish_analysis_payload(payload, record, caller, config)


def _deliver_prepared_analysis(
    *,
    surface,
    screen,
    canvas,
    instruction,
    intent,
    temperature,
    config,
    caller,
    prior,
    grant,
    target,
    result,
    prepared,
    stripped,
    refuse,
    identity_mode="fresh",
):
    """授权裁剪之后：合并暂存、处理可修复项、送出页面动作并记录本轮。"""
    origins = result.pop("origins", None)
    before = []
    if isinstance(canvas, dict):
        before = canvas.get("items") if screen else canvas.get("widgets")
    review, advisory = _coverage_review(_instruction_coverage(instruction, prepared, config, origins or [], grant=grant, before=before or []))
    conversation = _conversation_key(config)
    actor = _analysis_actor(caller)
    from apps.operation_analysis.services.analysis_ai_harness import (
        delivery_worthwhile,
        reconcile_held_submission,
        repairable_skips,
        user_param_skips,
    )

    held_before = prior.get("held") if isinstance(prior, dict) else None
    prepared, skips = reconcile_held_submission(
        held_before if isinstance(held_before, dict) else None,
        prepared,
        result.get("skipped") or [],
        surface,
        identity_mode,
    )
    result["proposal"] = prepared
    if skips:
        result["skipped"] = skips
    else:
        result.pop("skipped", None)
    identity = _canvas_write_identity(canvas, prior)
    proposal_id = (prior or {}).get("proposalId") if isinstance(prior, dict) else None
    if not isinstance(proposal_id, str) or not proposal_id:
        proposal_id = uuid4().hex
    repairable = repairable_skips(skips)
    waiting = user_param_skips(skips)
    value = {f"{surface}Id": str(target), "proposal": prepared, "grant": grant}
    if stripped:
        value["stripped"] = stripped
    if skips:
        value["skips"] = skips
    if identity:
        value.update(identity)
        value["proposalId"] = proposal_id
        for key in prepared.keys() & (identity.keys() | {"proposalId"}):
            prepared[key] = value[key]
    held = {
        "proposalId": proposal_id,
        "taskSeq": (identity or {}).get("taskSeq") or (prior or {}).get("taskSeq") or 1,
        "surface": surface,
        "target": str(target),
        "proposal": prepared,
        "grant": grant,
        "skips": skips,
        "identity": identity,
        "review": review,
        "advisory": advisory,
        "instruction": instruction,
        "intent": intent,
        "temperature": temperature,
        "origins": origins or [],
    }
    written_now = prepared.get("items") if screen else prepared.get("layout")
    requirement_review = review_analysis_requirements(
        instruction,
        grant=grant,
        before=before or [],
        candidate=written_now or [],
        origins=origins or [],
    )
    if requirement_review["missing"] or requirement_review["unknown"]:
        advisory = list(advisory) + [item for item in requirement_review["missing"] + requirement_review["unknown"] if item not in advisory]
        if review == "checked":
            review = "advisory"
        held["review"] = review
        held["advisory"] = advisory
    if conversation and repairable:
        from apps.operation_analysis.services.analysis_ai_harness import hold_analysis_proposal

        hold_analysis_proposal(conversation, actor, held)
        pending = _pending_from_repairable(repairable)
        record = build_turn_record(
            intent=intent,
            surface=surface,
            outcome="noted",
            review=review,
            temperature=temperature,
            skips=skips,
            instruction=instruction,
            awaiting=True,
        )
        record.update(
            proposalId=proposal_id,
            targetId=str(target),
            grant=grant,
            held=held,
            requestToken=(prior or {}).get("requestToken"),
            requestSeq=(prior or {}).get("requestSeq"),
            requirementReview=requirement_review,
        )
        if identity:
            record.update(identity)
        from apps.operation_analysis.services.analysis_ai_harness import compact_held_identities

        hint = "组件字段不合法，已暂存其他合法组件，尚未送页面。优先只提交失败或待补参组件的修正，沿用 identities 和 pending 里的编号。已暂存合法组件不必重复提交。不要给原组件换新编号。"
        payload = {
            "success": False,
            "error": hint,
            "data": {
                "ok": False,
                "failureClass": "repairable",
                "reason": repairable[0].get("reason"),
                "pending": pending,
                "identities": compact_held_identities(held, surface),
            },
            "_next_step_hint": hint,
        }
        return _finish_analysis_payload(payload, record, caller, config)
    if not delivery_worthwhile(instruction, intent, prepared, surface, canvas):
        record = build_turn_record(
            intent=intent,
            surface=surface,
            outcome="noted",
            review=review,
            temperature=temperature,
            skips=skips,
            instruction=instruction,
            awaiting=True,
        )
        record.update(
            proposalId=proposal_id,
            targetId=str(target),
            grant=grant,
            held=None,
            delivered=False,
            requirementReview=requirement_review,
            requestToken=(prior or {}).get("requestToken"),
            requestSeq=(prior or {}).get("requestSeq"),
        )
        if identity:
            record.update(identity)
        payload = {
            "success": False,
            "error": "这次没有可交付的业务组件，标题、背景或装饰不能代替数据图表。不要声称已经完成搭建。",
            "data": {"ok": False, "reason": "incomplete_widget", "action": "stop", "pending": skips or [{"reason": "incomplete_widget"}]},
        }
        return _finish_analysis_payload(payload, record, caller, config)
    if conversation and not _claim_canvas_delivery(conversation, actor, proposal_id):
        return refuse("already_delivered", hint="这一次请求已经送过页面动作。")
    result["pageAction"] = {"name": f"{surface}_config_apply", "value": value}
    result["action"] = "stop"
    result["delivered"] = True
    hint = "只说明大屏方案中准备应用的内容和跳过的原因。不要再次调用，也不要说已经修改或已经保存。" "页面会直接应用，没有单独的方案确认面板。是否改上画布以页面提示为准。" if screen else _proposal_next_hint(result)
    written = prepared.get("items") if screen else prepared.get("layout")
    attach_canvas_labels(result, before, written)
    gaps, focus_ids, hint = _follow_up_gaps(
        instruction, written or [], skips, hint, grant=grant, before=before or [], origins=origins or [], review=requirement_review
    )
    if requirement_review["unknown"] and not requirement_review["complete"]:
        hint += "需求是否已经满足还不能确认，不要宣布业务完成。"
    if waiting:
        hint += "这些组件还缺用户参数，先送出已经合法的部分，再只问缺少的参数。"
    from apps.operation_analysis.services.analysis_ai_harness import collect_open_items

    open_items = collect_open_items(prior, skips, written or [], canvas, surface, proposal_id=str(proposal_id or ""))
    record = build_turn_record(
        intent=intent,
        surface=surface,
        outcome="prepared",
        review=review,
        temperature=temperature,
        skips=skips,
        advisory=advisory,
        instruction=instruction,
        awaiting=bool(gaps or waiting or open_items),
        focus_ids=focus_ids,
        gaps=gaps,
    )
    if open_items:
        record["openItems"] = open_items
    record.update(
        proposalId=proposal_id,
        targetId=str(target),
        grant=grant,
        held=None,
        delivered=True,
        requirementReview=requirement_review,
        requestToken=(prior or {}).get("requestToken"),
        requestSeq=(prior or {}).get("requestSeq"),
    )
    if identity:
        record.update(identity)
        value["proposalId"] = proposal_id
        record["proposalId"] = proposal_id
    return _finish_analysis_payload({"_next_step_hint": hint, **_ok(result)}, record, caller, config)


def _continue_open_item_grant(
    resolved,
    open_items,
    utterance,
    config,
    grant,
    canvas,
    surface,
    prior,
    caller,
    *,
    prior_delivered=False,
    prior_had_open_items=False,
):
    from apps.operation_analysis.services.analysis_ai_harness import (
        bind_open_item_decisions,
        continuation_create_items,
        drop_abandoned_open_items,
        remember_analysis_turn,
    )
    from apps.operation_analysis.services.analysis_write_grant import authorize_open_item_creates

    create_ids = None
    if not resolved.get("continued"):
        return grant, create_ids, open_items, prior
    extra = _request_extra(config)
    open_items = drop_abandoned_open_items(utterance, open_items)
    open_items = bind_open_item_decisions(open_items, utterance, extra)
    creating = continuation_create_items(utterance, open_items, extra)
    # 上一轮还在等补充、从未投递且没有未完成项时，仍允许按原 grant 新建。
    # 已投递，或未完成项已经落地后，才按续接收紧创建权。
    if prior_delivered or prior_had_open_items or creating:
        grant = authorize_open_item_creates(grant, creating, canvas, surface, continuation=True)
        create_ids = {item.get("i") for item in creating if item.get("i") and item.get("awaitingApply") is not True}
    if isinstance(prior, dict):
        prior = {**prior, "openItems": open_items}
        remember_analysis_turn(_conversation_key(config), _analysis_actor(caller), prior)
    return grant, create_ids, open_items, prior


def _empty_prepared_write_block(prepared, grant, scope_canvas, surface, result, stripped, waiting):
    from apps.operation_analysis.services.analysis_ai_harness import repairable_skips
    from apps.operation_analysis.services.analysis_write_grant import grant_has_writes, grant_unmet_pending, grant_values_already_met

    if grant_has_writes(prepared, surface) or repairable_skips(result.get("skipped") or []):
        return None
    if waiting:
        return "param-required", {"ok": False, "reason": "param-required", "pending": waiting, "skipped": waiting}, ""
    if any(item.get("field") == "dataSource" for item in stripped if isinstance(item, dict)):
        return "source_mismatch", {"ok": False, "reason": "source_mismatch", "pending": stripped}, ""
    if grant_values_already_met(grant, scope_canvas, surface):
        return (
            "already_met",
            {"ok": False, "reason": "already_met", "action": "stop", "pending": []},
            "目标值已经在画布上，这次没有新的修改。不要声称刚刚改好，也不要再次提交同一方案。页面没有单独的方案确认面板。",
        )
    unmet = grant_unmet_pending(grant, scope_canvas, surface)
    field_unmet = [item for item in unmet if item.get("field") not in {"create", "removed", "target", "*"}]
    if field_unmet:
        return (
            "unfinished",
            {"ok": False, "reason": "unfinished", "pending": field_unmet},
            "本轮目标还没有全部完成。只提交尚未达到的字段，不要把部分已满足当成整轮完成。",
        )
    return "write_scope", {"ok": False, "reason": "write_scope", "pending": stripped or unmet or [{"fields": ["target"]}]}, ""


def _prepare_identity_gate(proposal, canvas, surface, prior, screen):
    from apps.operation_analysis.services.analysis_ai_harness import (
        duplicate_submission_ident,
        held_allows_new_idents,
        open_item_rows,
        stamp_submission_idents,
        submission_identity_mode,
        taken_proposal_idents,
        unknown_submission_idents,
    )

    held_before = prior.get("held") if isinstance(prior, dict) else None
    raw_items = proposal.get("items" if screen else "layout") or []
    duplicated = duplicate_submission_ident(raw_items)
    if duplicated:
        return {"duplicated": duplicated, "held": held_before if isinstance(held_before, dict) else None}
    identity_mode = submission_identity_mode(held_before if isinstance(held_before, dict) else None, raw_items, surface)
    if identity_mode == "fresh":
        taken = taken_proposal_idents(canvas, held_before if isinstance(held_before, dict) else None, surface)
        taken.update(item.get("i") for item in open_item_rows(prior) if item.get("i"))
        stamp_submission_idents(proposal, surface, taken)
    elif identity_mode == "merge" and isinstance(held_before, dict):
        unknown = unknown_submission_idents(raw_items, taken_proposal_idents(canvas, held_before, surface))
        if unknown and not held_allows_new_idents(held_before):
            return {"held_reason": "unknown_widget_id", "held": held_before, "identity_mode": identity_mode}
    elif identity_mode in {"unmatched", "mixed"}:
        return {"held_reason": "missing_widget_id", "held": held_before, "identity_mode": identity_mode}
    return {"identity_mode": identity_mode, "held": held_before if isinstance(held_before, dict) else None}


def _prepare_rpc_failure(result, screen, refuse):
    if result is None:
        return refuse("rpc_failed")
    if result.get("ok") is True:
        return None
    reason = result.get("reason") or "rpc_failed"
    hint = _proposal_next_hint(result) if not screen else notice_for(reason)
    if hint and "方案未写入" not in hint and "方案未应用" not in hint:
        hint = "方案未写入画布。" + hint
    refused = refuse(reason, result, hint)
    from apps.operation_analysis.services.analysis_ai_harness import skip_is_repairable

    repairable_reasons = {"unknown_field", "chart_type_mismatch", "incomplete_widget", "param_value_rejected", "icon_key"}
    if skip_is_repairable({"reason": reason}) or reason in repairable_reasons:
        data = refused.get("data") if isinstance(refused.get("data"), dict) else {}
        data["failureClass"] = "repairable"
        refused["data"] = data
    return refused


def _bind_saved_origin_proposal(proposal, saved, saved_source, target, screen, canvas):
    if not saved_source:
        return proposal
    saved_canvas = str(saved.get("canvasId") or "")
    if saved_canvas and str(target) != saved_canvas:
        return proposal
    return _bind_saved_origin(proposal, saved, "items" if screen else "layout", canvas=canvas)


def _identity_gate_refusal(identity, refuse, held_kwargs):
    held_before = identity.get("held")
    if identity.get("duplicated"):
        if held_before:
            return _reject_held_identity(**held_kwargs, held=held_before, reason="duplicate_widget_id")
        refused = refuse(
            "duplicate_widget_id",
            {"ok": False, "reason": "duplicate_widget_id", "pending": [{"i": identity["duplicated"], "reason": "duplicate_widget_id"}]},
            "同一份方案里组件编号重复。给每个组件唯一的 id 或 i 后再提交。",
        )
        data = refused.get("data") if isinstance(refused.get("data"), dict) else {}
        data["failureClass"] = "repairable"
        refused["data"] = data
        return refused
    if identity.get("held_reason"):
        return _reject_held_identity(**held_kwargs, held=held_before, reason=identity["held_reason"])
    return None


def _apply_prepared_grant(prepared, grant, scope_canvas, surface, scope_text, create_ids, resolved, canvas, result, open_items=None):
    from apps.operation_analysis.services.analysis_ai_harness import restore_retryable_widgets, user_param_skips
    from apps.operation_analysis.services.analysis_write_grant import apply_write_grant

    prepared = restore_retryable_widgets(prepared, open_items, create_ids, surface)
    prepared = apply_write_grant(prepared, grant, surface=surface, canvas=scope_canvas, utterance=scope_text, create_ids=create_ids)
    if resolved.get("continued"):
        prepared = _drop_continued_canvas_creates(prepared, canvas, surface, grant)
    stripped = prepared.pop("_stripped", [])
    waiting = user_param_skips(result.get("skipped") or [])
    empty_write = _empty_prepared_write_block(prepared, grant, scope_canvas, surface, result, stripped, waiting)
    return prepared, stripped, empty_write


def _scope_canvas_for_grant(canvas, prior):
    scope_canvas = dict(canvas or {})
    if isinstance(prior, dict) and prior.get("focusIds") and not scope_canvas.get("selectedId") and not scope_canvas.get("selectedItemId"):
        scope_canvas.setdefault("focusIds", prior.get("focusIds"))
    return scope_canvas


def _already_delivered_block(opened, prior, request_token):
    current = opened if isinstance(opened, dict) else prior
    if isinstance(current, dict) and current.get("delivered") is True and current.get("cancelled") is not True:
        current_token = str(current.get("requestToken") or "")
        if not request_token or not current_token or current_token == str(request_token):
            return True
    return False


def _prepare_analysis(surface, proposal, requested, config):
    from apps.opspilot.metis.llm.tools.search_terms import user_message_from_config

    caller = _caller(config)
    if isinstance(caller, ValueError):
        return _fail(str(caller))
    screen = surface == "screen"
    canvas = _screen_canvas(config) if screen else _dashboard_canvas(config)
    utterance = user_message_from_config(config)
    resolved, saved, saved_source, prior = _analysis_turn_intent(config, screen, utterance, canvas, caller)
    intent = resolved["intent"]
    instruction = resolved["instruction"]
    prior_delivered = isinstance(prior, dict) and prior.get("delivered") is True
    prior_had_open_items = isinstance(prior, dict) and bool(prior.get("openItems"))
    opened = _begin_canvas_request(config, caller, resolved)
    request_token = _analysis_request_token(config)
    if isinstance(opened, dict):
        prior = opened
    scope_canvas = _scope_canvas_for_grant(canvas, prior)
    scope_text = scope_utterance(resolved, scope_canvas)
    temperature = _analysis_temperature(config)

    def refuse(reason, result=None, hint=""):
        data = _model_failure(result) if result else {"ok": False, "reason": reason}
        action = follow_up_for_reason(reason)
        data["action"] = action
        if result and result.get("fields"):
            data["fields"] = result["fields"]
        record = (
            None
            if action == "stop"
            else analysis_turn_update(
                resolved,
                prior,
                surface=surface,
                temperature=temperature,
                outcome="refused",
                reasons=[reason],
                fields=data.get("fields"),
            )
        )
        if action == "stop":
            record = build_turn_record(
                intent="read_only" if resolved.get("ended") == "cancel" else (intent if intent in WRITE_INTENTS else "clarify"),
                surface=surface,
                outcome="refused",
                temperature=temperature,
                reasons=[reason],
                fields=data.get("fields"),
            )
        elif record is None and _open_write_record(prior):
            record = build_turn_record(
                intent=prior.get("intent") or "clarify",
                surface=surface,
                outcome="refused",
                temperature=temperature,
                reasons=[reason],
                fields=data.get("fields"),
                instruction=prior.get("instruction") or "",
                awaiting=True,
                focus_ids=prior.get("focusIds"),
                gaps=prior.get("gaps"),
            )
        elif record is None:
            record = build_turn_record(
                intent=intent if intent in WRITE_INTENTS else "clarify",
                surface=surface,
                outcome="refused",
                temperature=temperature,
                reasons=[reason],
                fields=data.get("fields"),
            )
        notice = hint or notice_for(reason)
        notice += "回复只能说明没有写入和原因，不要按这份方案说已经分组、已经提交或已经改好。"
        return _finish_analysis_payload({"success": False, "error": notice, "data": data}, record, caller, config)

    blocked = _analysis_entry_refusal(
        config, caller, resolved, opened, request_token, intent, instruction, utterance, canvas, saved, saved_source, prior
    )
    if blocked:
        return refuse(blocked["reason"], hint=blocked.get("hint", ""))
    from apps.operation_analysis.services.analysis_ai_harness import (
        open_item_rows,
        open_item_source_conflicts,
        remember_analysis_turn,
        settle_open_items,
    )
    from apps.operation_analysis.services.analysis_write_grant import bind_grant_targets, obtain_write_grant

    open_items = settle_open_items(open_item_rows(prior), canvas, surface, prior)
    if isinstance(prior, dict):
        prior = {**prior, "openItems": open_items}
        if prior.get("proposalId"):
            remember_analysis_turn(_conversation_key(config), _analysis_actor(caller), prior)
    pending = list((prior or {}).get("gaps") or []) if isinstance(prior, dict) else []
    pending.extend({"i": item.get("i"), "name": item.get("name"), "reason": item.get("reason")} for item in open_items)
    grant = obtain_write_grant(
        scope_text,
        scope_canvas,
        surface=surface,
        config=config,
        pending=pending or None,
        prior=prior if isinstance(prior, dict) else None,
    )
    if grant is None:
        return refuse("instruction_unclear")
    grant = bind_grant_targets(grant, scope_canvas, surface, scope_text)
    grant, create_ids, open_items, prior = _continue_open_item_grant(
        resolved,
        open_items,
        utterance,
        config,
        grant,
        canvas,
        surface,
        prior,
        caller,
        prior_delivered=prior_delivered,
        prior_had_open_items=prior_had_open_items,
    )
    target, denied = _analysis_target(canvas, config, surface, screen)
    if denied:
        return refuse(denied)
    if _already_delivered_block(opened, prior, request_token):
        return refuse("already_delivered", hint="这一次请求已经送过页面动作。")
    if not screen:
        echoed = drop_echoed_dashboard_id(proposal, target)
        if echoed:
            return refuse(echoed)
    invalid = validate_proposal_envelope(proposal, surface)
    if invalid:
        return refuse("schema", invalid, invalid["hint"] + ("" if screen else _PROPOSAL_SCHEMA_HINT))
    accepted = ("current", str(target), f"{surface}_{target}")
    if str(requested or "current") not in accepted or (screen and str(proposal.get("screenId", "current")) not in accepted):
        return refuse(f"{surface}_target")
    proposal = _bind_saved_origin_proposal(proposal, saved, saved_source, target, screen, canvas)
    identity = _prepare_identity_gate(proposal, canvas, surface, prior, screen)
    identity_refusal = _identity_gate_refusal(
        identity,
        refuse,
        {
            "surface": surface,
            "canvas": canvas,
            "instruction": instruction,
            "intent": intent,
            "temperature": temperature,
            "config": config,
            "caller": caller,
            "prior": prior,
            "grant": grant,
            "target": target,
        },
    )
    if identity_refusal:
        return identity_refusal
    identity_mode = identity["identity_mode"]
    conflicts = open_item_source_conflicts(proposal, open_item_rows(prior), surface)
    if conflicts:
        return refuse(
            "source_mismatch",
            {"ok": False, "reason": "source_mismatch", "pending": conflicts},
            "方案使用的数据源和用户已经指定的不一致。按用户指定的数据源重写这一项，不要改问另一个数据源的参数。",
        )
    from apps.operation_analysis.services.analysis_ai_harness import apply_open_item_param_decisions

    proposal = apply_open_item_param_decisions(proposal, open_items, surface)
    kwargs = {"proposal": proposal, "team_id": caller["team"], "user_info": caller, "utterance": instruction, "canvas": canvas}
    if not screen:
        kwargs.update(current_utterance=utterance, conversation_key=_conversation_key(config))
    result = _analysis_rpc(f"prepare_{surface}_proposal", kwargs)
    rpc_failure = _prepare_rpc_failure(result, screen, refuse)
    if rpc_failure:
        return rpc_failure
    prepared = result.get("proposal")
    if not isinstance(prepared, dict):
        return refuse("rpc_failed")
    if screen and str(prepared.get("screenId")) != str(target):
        return refuse("screen_target")
    prepared, stripped, empty_write = _apply_prepared_grant(
        prepared, grant, scope_canvas, surface, scope_text, create_ids, resolved, canvas, result, open_items
    )
    if empty_write:
        return refuse(*empty_write)
    prepared = apply_open_item_param_decisions(prepared, open_items, surface)

    return _deliver_prepared_analysis(
        surface=surface,
        screen=screen,
        canvas=canvas,
        instruction=instruction,
        intent=intent,
        temperature=temperature,
        config=config,
        caller=caller,
        prior=prior,
        grant=grant,
        target=target,
        result=result,
        prepared=prepared,
        stripped=stripped,
        refuse=refuse,
        identity_mode=identity_mode,
    )


_ORIGIN_HINTS = {
    "reuse": "使用返回的 dataSource 调用 prepare_dashboard_proposal。不要说成新建了数据源。",
    "revise_widget": "只改组件参数，用返回的 dataSource 和 dataSourceParams 调用 prepare_dashboard_proposal。不要新增数据源。",
    "saved": "已保存。用返回的 dataSource 调用 prepare_dashboard_proposal。页面取消只恢复画布，不会撤销这些数据源。",
    "choose": "把 choices 里的名称和 query 列给用户选。选定前不要调用 prepare_dashboard_proposal，也不要保存。",
    "configure": "这是模糊场景。直接用检索到的数据源调用 prepare_dashboard_proposal，不要因为有多条就让用户选，也不要进入新增。",
    "search": "这是模糊搭盘。不要追问数据源类型，不要再次调用本工具。调用 search_data_sources。" + INTENT_TOOL_RULE + "一个能用的都没有时，告诉用户没有适配数据源并询问是否新增。",
    "offer": "告诉用户现在没有这个数据源，并询问是否新增。不要展示将保存的内容，不要调用 prepare_dashboard_proposal。用户明确同意新增后，再带上已有信息调用本工具。",
    "disclose": "先说明 choices 里可以复用或完全相同的名称和 query。用户要用已有的就复用。用户仍要求新建时，再说明一次新建。现在不要保存。",
    "ask": "只问 missing 里缺的内容，不要猜测，不要保存。",
    "confirm": (
        "把 preview 里将要保存的名称、地址和查询告诉用户。密码已经打码，不要回显明文。"
        "可以调用 request_user_choice，question_type 用 confirm。用户没确认不要说已经保存，也不要调用 prepare_dashboard_proposal。"
        "用户下一句如果只是确认，必须再次调用本工具才会保存。不要把上一轮结果当成已经确认，也不要改用已有数据源去 prepare。"
    ),
    "cancelled": "用户取消了。不要配上依赖这条数据源的组件，也不要说已经保存。",
    "save_failed": "保存失败。把 message 告诉用户。不要配上依赖这条数据源的组件。",
}


def _prepare_tool_for_origin(result: dict) -> str:
    return "prepare_screen_proposal" if result.get("surface") == "screen" else "prepare_dashboard_proposal"


def _origin_hint(result: dict) -> str:
    message = str(result.get("message") or "")
    action = str(result.get("action") or "")
    prepare_tool = _prepare_tool_for_origin(result)
    if action == "confirm" and "不会修改原来的数据源" in message:
        return (
            "把 message 原样告诉用户：这次不会修改原来的数据源，确认后另建一条。"
            "不要说已经改好或将修改原来的数据源。不要把 ledger 读给用户。"
            "可以调用 request_user_choice，question_type 用 confirm。用户没确认不要说已经保存。"
        )
    if result.get("goal") == "standalone" and action in {"saved", "reuse", "revise_widget", "configure"}:
        return "数据源任务已经结束。不要调用准备工具，也不要改当前画布。"
    if action == "saved" and "原来的数据源没有修改" in message:
        return "回复说明新数据源已保存，原来的数据源没有修改。不要说已经改好了原来那条，也不要只说操作成功。" f"用返回的 dataSource 调用 {prepare_tool}。页面取消只恢复画布，不会撤销这条新数据源。"
    hint = _ORIGIN_HINTS.get(action) or ""
    if prepare_tool != "prepare_dashboard_proposal":
        hint = hint.replace("prepare_dashboard_proposal", prepare_tool)
    return hint


def current_origin_utterance(config: RunnableConfig | None) -> str:
    """当前轮的原始回复。规划前复放的上一句不能代替这一句。"""
    raw = _dashboard_extra(_configurable(config)).get("choice_reply_text")
    if isinstance(raw, str) and raw.strip():
        return user_utterance(raw).strip()
    from apps.opspilot.metis.llm.tools.search_terms import user_message_from_config

    return user_message_from_config(config)


def _origin_tool_payload(result: dict) -> dict:
    hint = _origin_hint(result)
    if result.get("action") in {"saved", "reuse", "revise_widget", "configure"}:
        return {"_next_step_hint": hint, **_ok(result)} if hint else _ok(result)
    notice = hint or "没有保存。"
    return {"success": False, "error": notice, "_next_step_hint": notice, "data": result}


def _cached_origin_turn(config, utterance: str):
    cached = _configurable(config).get("_dashboard_origin_turn_cache")
    if isinstance(cached, dict) and cached.get("utterance") == utterance and isinstance(cached.get("result"), dict):
        return cached["result"]
    return None


def _intent_has_facts(intent) -> bool:
    if not isinstance(intent, dict):
        return False
    if any(str(intent.get(key) or "").strip() for key in ("address", "username", "password", "database", "namespace")):
        return True
    if intent.get("namespace_id") not in (None, ""):
        return True
    return any(isinstance(item, dict) and item for item in intent.get("queries") or [])


def _store_origin_turn(config, utterance: str, result: dict) -> None:
    configurable = _configurable(config)
    configurable["_dashboard_origin_turn_cache"] = {"utterance": utterance, "result": result}
    if result.get("action") == "saved":
        configurable["_dashboard_origin_turn_result"] = result


def _with_origin_tool(tools: list[list[str]]) -> list[list[str]]:
    if any("resolve_dashboard_data_origin" in item for item in tools):
        return tools
    return [["resolve_dashboard_data_origin"], *tools]


def origin_turn_plan_tools(
    step_tools: list[list[str]],
    action: str,
    prepare_tool: str | None = "prepare_dashboard_proposal",
    goal: str | None = None,
) -> list[list[str]]:
    if action not in {"saved", "confirm", "ask", "disclose", "offer", "choose"}:
        return step_tools
    kept = [[name for name in step if name not in CANVAS_WRITE_TOOLS] for step in step_tools]
    tools = _with_origin_tool([step for step in kept if step])
    if action == "saved" and goal == "standalone":
        return tools
    if action == "saved" and prepare_tool in CANVAS_WRITE_TOOLS:
        write = [prepare_tool]
        capability = "describe_screen_capability" if prepare_tool == "prepare_screen_proposal" else "describe_dashboard_capability"
        if any(capability in step for step in step_tools):
            write = [capability, prepare_tool]
        if any("describe_datasource_capability" in step for step in step_tools):
            write = ["describe_datasource_capability", *write]
        tools.append(write)
    return tools


def apply_dashboard_origin_turn(config: RunnableConfig | None) -> dict | None:
    """明确新增，或对已展示方案的纯确认，不依赖规划器再次点名本工具。"""
    text = current_origin_utterance(config)
    if not is_origin_action(text):
        return None
    cached = _cached_origin_turn(config, text)
    if cached is not None:
        return cached
    result = resolve_dashboard_data_origin.func({}, "", config)
    data = result.get("data") if isinstance(result, dict) else None
    if not isinstance(data, dict):
        return None
    if data.get("action") in {"search", "configure"}:
        return None
    if data.get("action") == "ask" and "没有待确认的内容" in str(data.get("message") or ""):
        return None
    return data


def _layout_config(item: dict) -> dict:
    config = item.get("valueConfig")
    return config if isinstance(config, dict) else {}


def _layout_chart(item: dict) -> str:
    return str(_layout_config(item).get("chartType") or item.get("chartType") or "")


def _layout_source(item: dict):
    config = _layout_config(item)
    if config.get("dataSource") not in (None, ""):
        return config.get("dataSource")
    return item.get("dataSource")


def _explicit_widget_key(item: dict) -> str:
    if item.get("widget_key_explicit") is False:
        return ""
    key = str(item.get("widget_key") or "").strip()
    if item.get("widget_key_explicit") is True:
        return key
    return key


def _proposal_widget_key(item: dict) -> str:
    return str(item.get("widget_key") or item.get("i") or item.get("id") or "").strip()


def _bind_saved_origin(proposal: dict, saved: dict, key: str = "layout", canvas: dict | None = None) -> dict:
    widgets = [item for item in saved.get("widgets") or [] if isinstance(item, dict)]
    layout = proposal.get(key) if isinstance(proposal, dict) else None
    if not widgets or not isinstance(layout, list):
        return proposal
    if isinstance(canvas, dict):
        existing = canvas.get("items") if key == "items" else canvas.get("widgets")
    else:
        existing = None
    existing_ids = {str(item.get("id") or item.get("i")) for item in existing or [] if isinstance(item, dict) and (item.get("id") or item.get("i"))}
    by_key: dict[str, list[dict]] = {}
    for widget in widgets:
        explicit = _explicit_widget_key(widget)
        if not explicit:
            continue
        by_key.setdefault(explicit, []).append(widget)
    kept = []
    for item in layout:
        if not isinstance(item, dict):
            continue
        copied = dict(item)
        mapped = _proposal_widget_key(copied)
        matches = by_key.get(mapped) or []
        source_ids = {entry.get("dataSource") for entry in matches if entry.get("dataSource") not in (None, "")}
        config = _layout_config(copied)
        if len(source_ids) == 1:
            source_id = next(iter(source_ids))
            if config:
                config = dict(config)
                config["dataSource"] = source_id
                copied["valueConfig"] = config
            copied["dataSource"] = source_id
        elif mapped not in existing_ids:
            if config and "dataSource" in config:
                config = dict(config)
                config.pop("dataSource", None)
                copied["valueConfig"] = config
            copied.pop("dataSource", None)
        kept.append(copied)
    if not kept:
        return proposal
    return {**proposal, key: kept}


def _grant_allows_existing_edit(grant: dict | None, ident: str) -> bool:
    if not isinstance(grant, dict) or not ident:
        return False
    for item in grant.get("grants") or []:
        if not isinstance(item, dict):
            continue
        target = str(item.get("target") or "")
        if target not in {ident, "*"}:
            continue
        fields = item.get("fields") or []
        if target == "*" and item.get("create") is True:
            fields = [field for field in fields if field != "*"]
        if item.get("delete") is True or any(isinstance(field, str) and field for field in fields):
            return True
    return False


def _drop_continued_canvas_creates(proposal: dict, canvas: dict | None, surface: str, grant: dict | None = None) -> dict:
    if not isinstance(proposal, dict) or not isinstance(canvas, dict):
        return proposal
    key = "items" if surface == "screen" else "layout"
    existing = canvas.get("items") if surface == "screen" else canvas.get("widgets") or canvas.get("layout")
    ids = {str(item.get("id") or item.get("i")) for item in existing or [] if isinstance(item, dict) and (item.get("id") or item.get("i"))}
    if not ids:
        return proposal
    kept = []
    for item in proposal.get(key) or []:
        if not isinstance(item, dict):
            continue
        ident = str(item.get("id") or item.get("i") or "")
        if ident and ident in ids and item.get("removed") is not True and not _grant_allows_existing_edit(grant, ident):
            continue
        kept.append(item)
    return {**proposal, key: kept}


@tool(
    description=(
        "决定当前画布组件的数据从哪来。能用已有数据源就复用；查询写在组件参数上时只改组件。"
        "连接已有但查询是新的，复用连接并新增数据源。同一地址的 mysql、postgresql、rest_api、elasticsearch 只一条连接。"
        "同一 Prometheus 地址复用已有 Prometheus 数据源，查询、时间范围和步长写在组件参数上。"
        "没有具体来源的模糊搭盘不要调用本工具。若仍被调用且没有定位信息，去检索再配置，不要追问数据源类型。"
        "用户给了地址、SQL 或接口但当前组织没有对应数据源时，先问是否新增。用户同意、必填项也齐了，再展示将保存的内容，确认后才保存。确认不能代替是否新增。"
        "信息不够判断有没有时，只问缺的内容，不要先说没有这个数据源。缺端口就问端口，不要默认 3306 或 5432。用户没指定的非必填项不要写。"
        "多个组件共用同一条新查询只新增一次。"
        "用户指定了来源且多条对得上时，列出名称和查询，等用户选定，选定前不要写入画布，也不要说没有或问是否新增。"
        "用户要求搭盘且没有给出具体来源时直接配置，不要因为有多条就让用户选。"
        "用户明确要单独新建时，先说明可复用项。完全相同的数据源要让用户选用已有的，或再说明一次新建。"
        "用户只说新增但没给数据源信息时，继续问信息，信息齐了才能新增。"
        "缺地址、查询、SQL、接口、文件或凭据时只问缺的内容。Excel 没有文件不要新增。不要新建命名空间，NATS 只能挂已有命名空间。"
        "不要修改内置数据源。地址被该类型现有保存校验拒绝时不要保存。凭据不要回显明文，也不要把 ledger 读给用户。"
        + datasource_capability_index()
        + "intent 带 source_type、address、queries。queries 里写 widget_key 和 sql、body、path、query、time_range、step、rest_api、fields。"
        "用户选定后带 selected_source_id。选定必须来自用户原话里的编号、名称或「第一个」，模型自己填的编号不算选定。"
        "是否新建以用户原话为准，只传 force_new 不会新建。取不到数带 fetch_failed_source_id。"
        "有会话时以服务端保存的本会话状态为准，传入的 ledger 不会覆盖它。没有会话键时 ledger 原样传回。"
        "不要把 ledger 读给用户。"
        "独立新增数据源保存后不要调用准备工具，也不要改当前画布。"
        "action 为 saved、reuse、revise_widget 或 configure 且任务还要配置画布时，仪表盘调用 prepare_dashboard_proposal，大屏调用 prepare_screen_proposal。"
        "cancelled 或 save_failed 时不要配上依赖这条数据源的组件。"
    )
)
def resolve_dashboard_data_origin(intent: dict, ledger: str, config: RunnableConfig) -> dict:
    caller = _caller(config)
    if isinstance(caller, ValueError):
        return _fail(str(caller))
    utterance = current_origin_utterance(config)
    cached = _cached_origin_turn(config, utterance)
    if cached is not None and (cached.get("action") == "saved" or not _intent_has_facts(intent)):
        return _origin_tool_payload(cached)
    screen_canvas = _screen_canvas(config)
    dashboard_canvas = _dashboard_canvas(config)
    canvas = screen_canvas or dashboard_canvas or {}
    surface = "screen" if screen_canvas else ("dashboard" if dashboard_canvas else "")
    canvas_id = canvas.get("screenId") if screen_canvas else canvas.get("dashboardId")
    from apps.operation_analysis.services.analysis_ai_harness import recall_analysis_turn

    prior = recall_analysis_turn(_conversation_key(config), _analysis_actor(caller))
    try:
        result = _run_dashboard_rpc(
            "resolve_dashboard_data_origin",
            intent=intent if isinstance(intent, dict) else {},
            ledger=ledger or "",
            utterance=utterance,
            team_id=caller["team"],
            user_info=caller,
            conversation_key=_conversation_key(config),
            editing_dashboard_id=_editing_dashboard_id(config),
            edit_state_too_long=_edit_state_too_long(config),
            canvas_id=canvas_id,
            surface=surface,
            task_seq=(prior or {}).get("taskSeq") if isinstance(prior, dict) else None,
        )
    except Exception as exc:
        _log_rpc_failure("resolve_dashboard_data_origin", exc)
        return _fail("数据来源没有决定，没有保存。")
    if not isinstance(result, dict):
        return _fail("数据来源没有决定，没有保存。")
    _store_origin_turn(config, utterance, result)
    hint = _origin_hint(result)
    if result.get("action") in {"saved", "reuse", "revise_widget", "configure"}:
        return {"_next_step_hint": hint, **_ok(result)} if hint else _ok(result)
    notice = hint or "没有保存。"
    return {"success": False, "error": notice, "_next_step_hint": notice, "data": result}


__all__ = [
    "CONSTRUCTOR_PARAMS",
    "search_data_sources",
    "prepare_dashboard_proposal",
    "prepare_screen_proposal",
    "describe_screen_capability",
    "describe_dashboard_capability",
    "describe_datasource_capability",
    "resolve_dashboard_data_origin",
]
