"""运营分析仪表盘工具。

用当前用户身份检索运营分析数据源，并把校验通过的方案应用到当前仪表盘。

说明：本模块 docstring 仅供 parse_tools_yml 入库与界面展示；
给大模型的调用约束写在各 @tool(description=...) 中，运行时从代码加载。
"""

import asyncio
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.metis.llm.tools.rpc_identity import resolve_rpc_user_info
from apps.opspilot.services.skill_channel_tool_organization import OrganizationChoiceRequired
from apps.rpc.base import AppClient, RpcClient

CONSTRUCTOR_PARAMS = []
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
    "一张盘要混用不同数据源。概览源最多两个 single 或 gauge，其余组件必须改用目录里 pie、topN、line、table 的其他 dataSource，不要把同一个源的每个数字都做成卡片。"
    "dataSource 只能填 candidates[].id，字段只能填 fields[].name，禁止编造数字或字段名。"
    "组件 name 用 fields[].title 的中文，description 用 fields[].description，不要把英文字段名当成标题。"
    "chartType 必须属于该数据源的 chart_type。一张盘要混用目录里实际支持的 single、gauge、line、bar、pie、table、topN，不要全部做成 single。"
    "single 和 gauge 没有 scalarCalc 时 selectedFields 必须包含一个字段，不能为空。pie 的 dimensionField 与 valueField 成对。table 用 tableConfig.columns。"
    "layout 是扁平数组，禁止 row、children。filters 不写就保留筛选定义，写 [] 也不清空，不能用 removed 删除定义。"
    "filterValues 写 null、空字符串或空数组才清空当前选中值。groups 不写就保留分组。"
    "画布固定 24 列。同一行 w 之和不得超过 24，且每个组件 x+w 不超过 24。已写好的坐标能放进 24 列就原样保留，不要再乘 2。"
    "一行 N 个时 w 为 24//N，不能整除时把余数分给靠前的组件。没写坐标的新组件按一行三个、每个宽 8 排列。用户说几列就按几列排。"
    "没有特别要求时，single 和 gauge 的 h 用 3，line、bar、pie、topN、table 的 h 用 4。用户指定某个组件高度时，按该数字写 h。"
    "按这份目录调用一次 prepare_dashboard_proposal，页面会写入画布。"
    "不要反复检索，不要只写文字，不要让用户手工添加。"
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
_PROPOSAL_APPLIED_HINT = (
    "方案已校验通过，已返回当前画布的应用动作。不要再次调用 prepare_dashboard_proposal。"
    "本轮搭盘步骤已完成。说明只根据返回 proposal 里实际写上的配置，用组件和数据源名称简短说明，不要写数据源数字 id。"
    "原话或数据源说明里有、但方案里没有的配置，不要说成已经配上。"
    "方案里没有 x、y、w、h，就表示位置和尺寸没改，不要说成已经移动或改了大小。"
    "filledParams 是这次替没写值的必填参数补上的值。fromUtterance 为 true 表示原话对上了选项：单选是唯一一个，多选是对上的那些。"
    "为 false 表示单选对上多个，或一个都对不上，用了数据源声明的默认值。回复要写出 alias 和 label，并说明这是声明默认，不是用户指定的。"
    "画布草稿由用户点击保存后持久化。"
)
_INSTRUCTION_UNCLEAR_HINT = "方案未写入画布。用户原话有多种解法，不能从原话和这份方案里选定。用 request_user_choice 问清要哪一种，不要猜，也不要写入画布。"
_CATALOG_HINT = (
    "这是数据源目录咨询。根据 candidates 的 name、desc、chart_type、fields、params 直接回答。"
    "回答和推荐都只用名称，禁止写 id=数字。推荐要写成「优先用受控监控指标趋势」，不要写「优先用 id=54」。"
    "上文出现过的数字 id 也不要再写。chart_type 为空表示该源只提供选项、不出图。"
    "不要调用 prepare_dashboard_proposal，不要改当前画布。"
)
_CATALOG_EMPTY_HINT = "目录里没有符合这个问题的数据源。直接告诉用户没有，不要调用 prepare_dashboard_proposal，也不要改画布。"
_SEARCH_MISS_HINT = (
    "这次没有检索到可出图的数据源。把用户点名的数据源名称放进 text 再检索一次。" "折线柱状叠加按 line 或 bar 检索，不要把选项列表里的 id 写进图表。" "不要告诉用户数据源不存在、已改名或已停用，也不要 request_user_choice。"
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
    "时间范围写成长度为 2 的毫秒时间戳数组。日期范围写成 {rangeType:\"custom\", startDate, endDate}，日期是 YYYY-MM-DD，开始不得晚于结束。不要把 0 写成参数值。"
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
    from apps.operation_analysis.nats.auth import sign_dashboard_request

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
    from apps.operation_analysis.services.dashboard_proposal_service import DATE_RANGE_ASK_CHOICES, TIME_RANGE_ASK_CHOICES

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
    return item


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


def _public_search_result(result: dict, *, catalog: bool = False) -> dict:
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
        hint = f"调用 prepare_dashboard_proposal 时 dataSource 必须填这些数字 id，不能填名称：{ids}。" + _SEARCH_HINT + "画布写入后，回复用户只用数据源名称。" if ids else _SEARCH_HINT
        if option_sources:
            hint += _OPTION_SOURCE_HINT
    payload["_next_step_hint"] = hint
    return payload


def _flatten_layout(proposal: dict) -> dict:
    layout = proposal.get("layout")
    if not isinstance(layout, list):
        return proposal
    flat: list = []

    def visit(items):
        for item in items:
            if not isinstance(item, dict):
                flat.append(item)
                continue
            children = item.get("children")
            config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
            if isinstance(children, list) and children and not config.get("chartType") and not config.get("sceneWidgetType"):
                visit(children)
                continue
            flat.append(item)

    visit(layout)
    if flat == layout:
        return proposal
    return {**proposal, "layout": flat}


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
    for item in proposal.get("layout") or []:
        if not isinstance(item, dict):
            continue
        config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
        entry = {"valueConfig": {key: value for key, value in config.items() if key != "description"}}
        for key in ("name", "w", "h", "x", "y", "removed", "groupId"):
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
    import json_repair

    try:
        parsed = json_repair.loads(raw or "")
    except (TypeError, ValueError):
        return None
    if not isinstance(parsed, dict):
        return None
    if parsed.get("covered") is True:
        return {"covered": True, "missing": [], "ask_user": False}
    if parsed.get("covered") is not False:
        return None
    folded = _compact_quote(message)
    missing = []
    seen = set()
    for item in parsed.get("missing") or []:
        expected = None
        field = None
        if isinstance(item, dict):
            text = str(item.get("quote") or item.get("text") or "").strip()
            if "expected" in item:
                expected = item.get("expected")
            field = item.get("field") if isinstance(item.get("field"), str) else None
        else:
            text = str(item or "").strip()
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
        return {"covered": True, "missing": [], "ask_user": False}
    return {"covered": False, "missing": missing, "ask_user": parsed.get("ask_user") is True}


def _judge_request(request):
    extra = dict(getattr(request, "extra_config", None) or {})
    extra.pop("response_format", None)
    copy = getattr(request, "model_copy", None)
    if not callable(copy):
        return request
    return copy(update={"temperature": 0, "extra_config": extra})


def _invoke_coverage(request, prompt: str) -> str:
    from apps.opspilot.metis.llm.common.llm_client_factory import LLMClientFactory

    messages = [{"role": "user", "content": prompt}]

    def _call():
        return LLMClientFactory.invoke_isolated(request, messages)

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
    from apps.operation_analysis.services.dashboard_proposal_service import classify_dashboard_request

    for text in reversed(_earlier_user_texts(config)):
        if classify_dashboard_request(text) != "none":
            return text
    return ""


def _answer_context(config: RunnableConfig | None, current: str) -> str:
    """回答刚问的必填参数时，原话带上同一轮搭盘里从最近一条搭盘要求开始的用户句。"""
    from apps.operation_analysis.services.dashboard_proposal_service import classify_dashboard_request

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


def _dashboard_canvas(config: RunnableConfig | None) -> dict | None:
    configurable = config.get("configurable") if isinstance(config, dict) else None
    if not isinstance(configurable, dict):
        return None
    request = configurable.get("graph_request")
    extra = getattr(request, "extra_config", None) if request is not None else None
    if not isinstance(extra, dict):
        extra = configurable.get("extra_config")
    canvas = extra.get("dashboard_canvas") if isinstance(extra, dict) else None
    return canvas if isinstance(canvas, dict) else None


def _dashboard_instruction(config: RunnableConfig | None) -> str:
    from apps.operation_analysis.services.dashboard_proposal_service import classify_dashboard_request
    from apps.opspilot.metis.llm.tools.search_terms import user_message_from_config

    current = user_message_from_config(config)
    if classify_dashboard_request(current) != "none":
        return current
    if not current or _is_bare_choice(current):
        return _prior_dashboard_instruction(config) or current
    return _answer_context(config, current)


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
    from apps.operation_analysis.services.dashboard_proposal_service import _proposal_grid_columns

    columns = _proposal_grid_columns()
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


def _complaint_blocks(item: dict, proposal: dict) -> bool:
    """说不清缺哪个值时不拦截。数字对不上，或点名的值确实不在方案里，才拦截。"""
    quote = str(item.get("quote") or "")
    if _size_quote_status(quote, proposal) == "match" or _full_width_quote_status(quote, proposal) == "match":
        return False
    expected = item.get("expected")
    if expected is not None:
        return not _expected_in_view(expected, item.get("field"), proposal)
    return _size_quote_status(quote, proposal) == "conflict" or _full_width_quote_status(quote, proposal) == "conflict"


def _drop_satisfied_quotes(parsed: dict, proposal: dict) -> dict:
    if parsed.get("covered") is True:
        return parsed
    missing = [item["quote"] for item in parsed.get("missing") or [] if _complaint_blocks(item, proposal)]
    if not missing:
        return {"covered": True, "missing": [], "ask_user": False}
    return {**parsed, "missing": missing}


def _instruction_coverage(message: str, proposal: dict, config: RunnableConfig | None) -> dict | None:
    """原话里的要求有没有写进方案。没有模型时无法对照，返回 None，调用方沿用合法性结果。"""
    text = str(message or "").strip()
    configurable = config.get("configurable") if isinstance(config, dict) else {}
    request = (configurable or {}).get("graph_request")
    if not text or request is None or not getattr(request, "model", None):
        return None
    view = json.dumps(_coverage_view(proposal), ensure_ascii=False, default=str)
    prompt = (
        "判断用户原话里点名的配置是否都已经写进方案。不要限定配置项种类，原话没提到的不要另加要求。\n"
        "认字段和值的含义，不要要求用户原话原样出现在 JSON 里。\n"
        "h、w、x、y 的数字就是高度、宽度和位置，单位是网格。h 为 20 就满足「20个单位」或「高度 20」。\n"
        "removed 为 true 是删除，groupId 为空是移出分组，overlayFields 是叠加的另一组字段，overlayRightAxis 为 true 是右轴。\n"
        "组件 name 只表示标题。说明文字不算已经配上的系列、坐标或筛选。\n"
        "missing 里每一项是对象。quote 必须是用户原话里的连续片段。expected 是方案里应该出现的数字、true/false 或字段名，不要把原话再写进 expected。\n"
        "方案里已经有 expected，就不要放进 missing。说不清方案里缺哪个值时，不要放进 missing。能写进方案的不要问用户，ask_user 为 false。\n"
        "只有原话本身有多种解法、方案和原话都无法选定某一项时，ask_user 才为 true。\n"
        '只输出 JSON：{"covered": true} 或 {"covered": false, "missing": [{"quote": "原话片段", "expected": 40}], "ask_user": false}\n\n'
        f"用户原话：\n{text}\n\n方案：\n{view}"
    )
    try:
        raw = _invoke_coverage(_judge_request(request), prompt)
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
    return _drop_satisfied_quotes(parsed, proposal)


def _instruction_gap_hint(result: dict) -> str:
    pending = result.get("pending") or []
    missing = pending[0].get("missing") if pending and isinstance(pending[0], dict) else []
    quoted = "；".join(f"「{item}」" for item in missing if str(item or "").strip())
    return (
        f"方案未写入画布。用户原话里的这些要求还没有对应的字段值：{quoted}。"
        "改对应字段后再调用 prepare_dashboard_proposal。高度写 h，宽度写 w，不要把原话抄进 name 或 description，也不要问用户。"
        "说明只能描述方案里已经写上的配置。"
    )


@tool(
    description=(
        "检索当前组织可用于搭建运营分析仪表盘的数据源。"
        "返回的 candidates[].id 是唯一合法的 dataSource，fields[].name 是唯一合法字段名，禁止编造。"
        "组件标题用 fields[].title，说明用 fields[].description。"
        "chart_type 是该数据源允许的图表。一张盘要混用目录里实际支持的类型，不要全部做成 single。"
        "概览源最多两个 single 或 gauge，其余改用 pie、topN、line、table 的其他数据源。"
        "用户在问有哪些数据源时，检索后直接用名称和说明回答，不要写出数据源数字 id，也不要调用 prepare_dashboard_proposal。"
        "optionSources 是不出图的列表。参数是否用某条列表做下拉，由你按语义决定，并写入 inputConfig.optionsSource.sourceId。"
        "params[].options 是该参数自己的选项。dataSourceParams 的值必须是 options.items 的 value，或该选项源 labelField 对上的 valueField。"
        "options.queryParams 的值是要先写好的上游参数名。不能用其它接口返回的 id。"
        "params[].required 为 true 或 false，false 也会返回。"
        "candidates[].desc 和 params[].desc 里写明的规则必须遵守。例如「必须同时填写时间字段和时间范围，时间都空表示不按时间过滤」。"
        "type 为 timeRange 或 dateRange 且没有自己的 staticItems 时，options.items 是页面固定预设。"
        "timeRange 的 value 是分钟数。dateRange 的 value 是 {rangeType}。不要编 7d、168h，也不要把 0 当成可写入的值。"
        "询问时可以把「自定义」告诉用户，但必须给出起止时间，不要把 0 写成参数值。"
        "时间范围的自定义存盘是长度为 2 的毫秒时间戳数组。日期范围的自定义存盘是 {rangeType:\"custom\", startDate, endDate}，日期是 YYYY-MM-DD，开始不得晚于结束。"
        "用户要求搭建或修改仪表盘时，检索后的下一步才调用 prepare_dashboard_proposal，不要只回复文字，也不要让用户手工添加。"
    )
)
def search_data_sources(requirements: list[dict], config: RunnableConfig) -> dict:
    caller = _caller(config)
    if isinstance(caller, ValueError):
        return _fail(str(caller))
    from apps.operation_analysis.services.dashboard_proposal_service import is_datasource_catalog_question
    from apps.opspilot.metis.llm.tools.search_terms import user_message_from_config

    utterance = user_message_from_config(config)
    catalog = is_datasource_catalog_question(utterance)
    if catalog:
        requirements = [{"text": utterance, "purpose": "catalog"}]
    else:
        invalid = _reject_non_object_list(requirements, "requirements 必须是非空对象数组")
        if invalid:
            return invalid
    try:
        result = _run_dashboard_rpc(
            "search_dashboard_data_sources",
            requirements=requirements,
            team_id=caller["team"],
            user_info=caller,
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
        payload = _public_search_result(result, catalog=catalog)
        _attach_organization_choices(payload, caller)
        return payload
    if catalog:
        payload = _ok({"candidates": [], "catalog": True})
        payload["_next_step_hint"] = _CATALOG_EMPTY_HINT
        return payload
    payload = _ok({"candidates": []})
    payload["_next_step_hint"] = _SEARCH_MISS_HINT
    return payload


def _applied_with_skips_hint(skipped) -> str:
    reasons = {item.get("reason") for item in skipped if isinstance(item, dict)}
    noted = {
        "dashboard-no-auto-scroll",
        "options-source-invalid",
        "static-options-invalid",
        "component-switch-unsupported",
        "component-switch-extra",
        "component-switch-control",
    }
    parts = []
    if reasons - noted:
        parts.append("部分组件因缺必填没有放进将要应用的方案，原因在 skipped，页面也会提示。" "其余已经返回页面应用动作。不要把被跳过的组件原样再提交。")
    if "dashboard-no-auto-scroll" in reasons:
        parts.append("仪表盘没有自动滚动。autoScroll 和 scrollSeconds 已去掉，组件其余配置已写入。" "用户若点名要自动滚动，告诉他要到大屏画布里使用，不要再写这两项。")
    if "options-source-invalid" in reasons:
        parts.append("选项源不在检索结果里，或 valueField、labelField 不是该源字段。" "这次的 optionsSource 已去掉，control 等其它 inputConfig 仍写入。不要再提交这个无效来源。")
    if "static-options-invalid" in reasons:
        parts.append("自定义选项为空、缺 label 或 value，或选项值重复。" "这次的 optionsSource 已去掉，其它 inputConfig 仍写入。不要再交这份选项。")
    if reasons & {"component-switch-unsupported", "component-switch-extra", "component-switch-control"}:
        parts.append("组件内切换没有写上。这种图不能用、控件不是下拉或单选，或筛选参数不能开。" "其它配置已写入。不写 componentSwitch 会保留画布上的开关，关掉要写 false。")
    return "".join(parts)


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
            "用 pending.choices 里的 value 重写 dataSourceParams，label 只是显示名。"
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
        if result.get("skipped"):
            return _applied_with_skips_hint(result.get("skipped"))
        return _PROPOSAL_APPLIED_HINT
    return None


@tool(
    description=(
        "校验并应用运营分析仪表盘方案。通过后页面直接写入当前画布，不要再次调用。"
        'proposal.schemaVersion 固定为 "1.0"。layout 是扁平组件数组，禁止 row、children。'
        "dataSource 只能填 search_data_sources 返回的数字 id，字段只能填该数据源 fields 里的 name。"
        "dataSourceParams 的值必须来自该参数自己的选项。静态用选项里的 value，动态用选项源 labelField 对上的 valueField。"
        "选项依赖上游时，先把被引用的参数写成它自己的选项值。对不上就按返回的 choices 重写，不要用其它接口的 id，也不要让用户去下拉框里选。"
        "chartType 必须属于该数据源的 chart_type。composedLineBar 例外：它不要求数据源声明这个类型，sources 恰好两路，每路只能是 line 或 bar，并带上该路 dataSource 和完整字段映射，不能嵌套合成图。"
        "方案没写到的已有组件都留下，包括普通数据卡和合成图。拆开合成图时用原组件 i 写成一张折线或柱状，再写另一张。删除任何组件都写 removed:true，不能靠省略来删除。"
        "删改已有组件或分组时，i 和 groupId 必须是当前画布上的编号。名称能对上时会改到那个编号；对不上则方案不写入，用返回的 widgets、groups 重写，不要新编编号。"
        "合成图任一路查询失败或两类目没有交集时，只跳过这一张并提示，其余照常写入。部分重叠和单位不同直接写入，不弹确认。"
        "single、gauge 没有 scalarCalc 时 selectedFields 必须有一个字段。scalarCalc.method 可以是 count、avg、max、min、sum、latest，latest 还要 timeField。"
        "除了 count，scalarCalc.field 用 selectedFields 里的数值字段。必填参数不要写空数组。"
        "没写值的必填参数，用用户原话对这个参数自己的选项名称或值。唯一对上一个就用那个；多选把对上的那些都用上。这两种 fromUtterance 为 true。"
        "单选对上多个，或一个都对不上时，有数据源声明的默认值就用声明默认，fromUtterance 为 false。回复要说明这是声明默认，不是用户指定。静态选项的第一项不是声明默认。"
        "没有声明默认就不要写入，向用户询问该参数，不要用选项第一项。"
        "只询问 pending 里仍缺的必填参数。该条有 choices 时，把其中的 label 和 value 列给用户选。"
        "不要问用户数据源支持哪些选项，不要编造选项名。时间范围和日期范围用 pending.choices 里的固定预设，不要编 7d、168h。"
        "自定义只说明需要起止时间。不要把 0 列成可写入的值。"
        "同一轮里用户前后指定了不同的值时，用较晚的那句。用户指定的合法值优先于方案里已经写下的值。"
        "询问时间范围或日期范围时，可以把「自定义」和预设一起告诉用户。自定义必须给出起止时间。"
        "时间范围写成长度为 2 的毫秒时间戳数组。日期范围写成 {rangeType:\"custom\", startDate, endDate}，日期是 YYYY-MM-DD，开始不得晚于结束。不要把 0 写成参数值。"
        "不要把 filledParams 里已经补上的参数再问一遍。不要说用户选择了原话里没有的时间范围。"
        "非必填没写值时不要填，省略 value，画布上的原值才会留下。有上游就先确定上游。"
        "candidates[].desc 和 params[].desc 里写明的规则必须遵守。例如「必须同时填写时间字段和时间范围，时间都空表示不按时间过滤」。"
        "single 可写 descriptionField 和 valueConfig.singleStyle。showIcon 为 true 才显示图标，iconPosition 为 left 或 right，iconSize 为 small、medium 或 large。"
        "iconKey 必须是图标库 id，例如 cc-host。用户没点名具体图标就写 cc-default。不能编一个库里没有的名字。"
        "showIcon、iconKey、iconPosition、iconSize 写在组件根上也会收进 valueConfig.singleStyle。"
        "interaction 用 kind（title 或 data）、url、openMode（sameTab 或 newTab）。新标签打开写 openMode 为 newTab。"
        "singleStyle、interaction、scalarCalc、filterBindings 以及其它图表配置写在 valueConfig 里。写在组件根上也会收进 valueConfig。"
        "gauge 可写 gaugeMin、gaugeMax、gaugeShape（semicircle 或 circle）。同时写了最小和最大时，最大必须大于最小。"
        "line、bar 写 dimensionField，数值用 valueField 或 valueFields。seriesField 不能和两个及以上 valueFields 同时写。"
        "柱状，以及写了 overlayFields 的折线，可写 displayLimit、sortByValue、stackBars。折线和柱状都可写 referenceLines。"
        "line 或 bar 可在同一次查询叠加另一种形状，这不是新的 chartType，数据源也不必声明叠加类型。"
        "overlayFields 是叠加数值，可与主数值重复，不能是类目列。只有一列时才能写 overlaySeriesField，多列再写系列会冲突。"
        "没有主类目和主数值时不能只写叠加。overlayRightAxis 为 true 才写 overlayUnit、overlayUnitId、overlayConversionFactor、overlayDecimalPlaces。"
        "这 7 个键不写就保留，写了就覆盖。overlayRightAxis 写 false 会关掉已有右轴并去掉右轴单位。清空只写 overlayFields:[]。"
        "改成两列及以上叠加时，必须同时把 overlaySeriesField 写成空字符串来清掉系列。"
        "不写这个键不会删掉画布上的旧系列，合并会被拦住，叠加不会更新。"
        "已叠加的图不要改成 composedLineBar，sources 里不要写 overlay 键。"
        "pie 的 dimensionField 与 valueField 成对，或 pieScalarFields 至少两项。可写 displayLimit、sortByValue，以及 unit、decimalPlaces、conversionFactor。"
        "table、eventTable 用 tableConfig.columns，字段是 key、title、visible、order、width。"
        "table 还可写 cellType、valueMappings、cellThresholdColors。eventTable 不要写单元格样式。"
        "列按 key 更新，没写到的原列保留。新 key 是新增列。删除列写 removed:true。可写 tableConfig.filterFields。不要把 table 的列写成 selectedFields。"
        "topN 写 topNLabelField、topNValueField，可写 displayLimit。不要写 topNScalarFields、barMode、barMax。"
        "这三项写了也会被去掉，不会因此失败，也不单独警告。"
        "仪表盘没有自动滚动，不要写 autoScroll 或 scrollSeconds。"
        "用户点名要自动滚动时，告诉他要到大屏画布里使用。写了会被去掉，其余配置仍写入。"
        "multiValue 写 multiValueLabelField、multiValueValueField。"
        "eventTimeline 的 timeField 和 titleField 必填，description、category、status、link 可选，sortOrder 为 asc 或 desc，缺省 desc。"
        "radar 写 indicators，或同时写 arrayNameField 与 arrayValueField，可写 min、max。"
        "新建雷达必须带上指标或成对的数组字段。缺了就不写入这张，其余照常写入。改已有雷达时省略这些键表示保留。"
        "显式写成空指标则这张保持原样并提示。不要因为一张缺项让整份方案失败。"
        "cardList 的 titleField 必填，可写 leading、descriptionField、badgeField、trailingPrimaryField、trailingSecondaryField、layout。"
        "新建卡片必须写 titleField。前导 type 为 field 时 field 也不能空。缺了就不写入这张。"
        "改已有卡片时省略 titleField 表示保留。显式写成空标题或空前导字段则保持原样并提示。"
        "nodeGraph 的 identityMode 为 ip 或 service。source、target、value 必填，service 还要 targetPort。"
        "topologyMap 只写数据源、查询参数、filterBindings 和标题链接，没有字段角色。"
        "interaction、singleStyle、scalarCalc、filterBindings 写了就覆盖，不写就保留。名称和说明可写，标题可以插入筛选变量。"
        "图表类型和数据源都不变时，没写的键留在画布上，即使改了字段角色或 descriptionField。换图表类型或换数据源才整份替换。"
        "画布 24 列，同一行宽度之和不得超过 24。已有坐标能放进 24 列就原样保留。"
        "只写用户这句话点名的配置。没点名的图表字段、位置、宽高和分组都不要写，省略的键留在画布上。"
        "点名的宽度写 w，高度写 h，分组写 groupId。新组件没写坐标时不要填 0 或 8，页面会排到空位。"
        "filters 不写就保留定义，写 [] 也不清空。可改已有项的 enabled、name、defaultValue、order、inputConfig，没写到的定义留下。"
        "removed 不能删除筛选定义。新增定义的 key 必须是画布组件数据源上真实存在的参数，不能自造对不上的筛选项。"
        "filterValues 是当前选中的值，不写就保留。某条 id 写 null、空字符串或空数组才清空该条当前值，不要靠改 defaultValue 假装清空。"
        "filterBindings 写了就覆盖，不写就保留。组件是否跟随某条全局筛选看 filterBindings。"
        "groups 不写就保留分组和入组关系。新建或改名只写 groups 的 i 和 name，不要写 x、y、w、h。"
        "页面会按标题高度把新分组依次接在现有内容下面。不要把多个新分组都写成同一个 y，尤其不要都写 0。"
        "解散一组写 removed:true。组件 groupId 写了才入组，null 才移出。"
        "refreshInterval 只能是 0、60000、300000、600000，不写则保持原值。"
        "otherConfig.dataVariables 可写数据变量，字段是 id、name、dataSourceId、valueField、params、filterBindings、paramInputs。"
        "写了会替换整份变量列表。不写 otherConfig 则保留已有变量。不要写 timeSelector。"
        "dashboard_id 用 current。用户要求搭建时必须调用本工具，不能只输出文字方案。"
    )
    + _INPUT_CONTROL_HINT
)
def prepare_dashboard_proposal(
    proposal: dict,
    dashboard_id: str = "current",
    config: RunnableConfig = None,
) -> dict:
    caller = _caller(config)
    if isinstance(caller, ValueError):
        return _fail(str(caller))
    from apps.operation_analysis.services.dashboard_proposal_service import is_datasource_catalog_question
    from apps.opspilot.metis.llm.tools.search_terms import user_message_from_config

    if is_datasource_catalog_question(user_message_from_config(config)):
        return _fail("当前问题是在查询数据源目录。根据检索候选直接回答名称、说明、图表和参数，不要生成或应用仪表盘方案。")
    if not isinstance(proposal, dict):
        return _fail("proposal 必须是对象")
    proposal = _flatten_layout(proposal)
    target_dashboard_id = str(dashboard_id or "current")
    try:
        rpc_kwargs = {
            "proposal": proposal,
            "team_id": caller["team"],
            "user_info": caller,
            "utterance": _dashboard_instruction(config),
        }
        canvas = _dashboard_canvas(config)
        if canvas:
            rpc_kwargs["canvas"] = canvas
        result = _run_dashboard_rpc("prepare_dashboard_proposal", **rpc_kwargs)
    except OrganizationChoiceRequired:
        raise
    except Exception as exc:
        _log_rpc_failure("prepare_dashboard_proposal", exc)
        return _fail(str(exc))
    if not isinstance(result, dict):
        return _fail("运营分析返回了无效的校验结果")

    prepared = result.get("proposal")
    if result.get("ok") is True and isinstance(prepared, dict):
        coverage = _instruction_coverage(_dashboard_instruction(config), prepared, config)
        if coverage and coverage.get("covered") is False:
            reason = "instruction_unclear" if coverage.get("ask_user") else "instruction_gap"
            result = {"ok": False, "reason": reason, "pending": [{"missing": coverage["missing"]}]}
            prepared = None
    if result.get("ok") is True and isinstance(prepared, dict):
        value = {"dashboardId": target_dashboard_id, "proposal": prepared}
        if result.get("skipped"):
            value["skips"] = result["skipped"]
        result = {
            **result,
            "pageAction": {"name": "dashboard_config_apply", "value": value},
        }
    hint = _proposal_next_hint(result)
    if result.get("ok") is True and result.get("filledParams") and hint and "fromUtterance" not in hint:
        hint += "filledParams 里 fromUtterance 为 false 的是单选对上多个或完全对不上、用了数据源声明的默认值。回复要写出 alias 和 label，并说明这是声明默认，不是用户指定的。"
    data = result if result.get("ok") is True else _model_failure(result)
    # 成功结果保留完整 pageAction 给页面。失败结果去掉回显的 proposal。
    # 外层 success 仍为 true 时，结束语会把没写入的方案说成已经提交。
    if result.get("ok") is True:
        payload = {"_next_step_hint": hint, **_ok(data)} if hint else _ok(data)
        return payload
    notice = hint or "方案未写入画布。"
    if "方案未写入" not in notice and "方案未应用" not in notice:
        notice = "方案未写入画布。" + notice
    if "不要按这份方案" not in notice:
        notice += "回复只能说明没有写入和原因，不要按这份方案说已经分组、已经提交或已经改好。"
    return {"success": False, "error": notice, "_next_step_hint": notice, "data": data}


__all__ = [
    "CONSTRUCTOR_PARAMS",
    "search_data_sources",
    "prepare_dashboard_proposal",
]
