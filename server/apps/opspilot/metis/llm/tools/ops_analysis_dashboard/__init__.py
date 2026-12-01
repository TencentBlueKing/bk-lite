"""运营分析仪表盘工具。

用当前用户身份检索运营分析数据源，并把校验通过的方案应用到当前仪表盘。

说明：本模块 docstring 仅供 parse_tools_yml 入库与界面展示；
给大模型的调用约束写在各 @tool(description=...) 中，运行时从代码加载。
"""

import asyncio
import os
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
    "single 和 gauge 的 valueConfig.selectedFields 必须填写该数据源 fields 里的一个 name，不能为空。"
    "pie 填写 dimensionField 与 valueField，table 的 selectedFields 填写要展示的列。"
    "禁止使用 title、panels、chart_type、data_source_id。"
    "按这个结构改完再调用一次，不要原样重试。"
)
_SEARCH_HINT = (
    "一张盘要混用不同数据源。概览源最多两个 single 或 gauge，其余组件必须改用目录里 pie、topN、line、table 的其他 dataSource，不要把同一个源的每个数字都做成卡片。"
    "dataSource 只能填 candidates[].id，字段只能填 fields[].name，禁止编造数字或字段名。"
    "组件 name 用 fields[].title 的中文，description 用 fields[].description，不要把英文字段名当成标题。"
    "chartType 必须属于该数据源的 chart_type。一张盘要混用目录里实际支持的 single、gauge、line、bar、pie、table、topN，不要全部做成 single。"
    "single 和 gauge 的 selectedFields 必须包含一个字段，不能为空。pie 用 dimensionField 和 valueField。"
    "layout 是扁平数组，禁止 row、children。"
    "画布固定 12 列。同一行 w 之和不得超过 12，且每个组件 x+w 不超过 12。"
    "一行 N 个时 w 为 12//N，不能整除时把余数分给靠前的组件。用户说几列就按几列排。"
    "没有特别要求时，single 和 gauge 的 h 用 3，line、bar、pie、topN、table 的 h 用 4。用户指定某个组件高度时，按该数字写 h。"
    "按这份目录调用一次 prepare_dashboard_proposal，页面会写入画布。"
    "不要反复检索，不要只写文字，不要让用户手工添加。"
)
_OPTION_SOURCE_HINT = (
    "参数要不要从列表里选，由你根据参数别名、说明和 optionSources 的名称、说明决定。"
    "需要下拉时，在该参数 inputConfig 写 control=select，optionsSource 为 "
    "{type:dynamic, sourceId:optionSources 里的 id, valueField, labelField}，"
    "两个字段必须是该选项源 fields[].name。自由文本不要写 optionsSource。服务端不会替你选列表。"
    "选项查询要带上游参数时，在 optionsSource.queryParams 写 {参数名: {ref: 其它参数name}}，整值引用，禁止把 $name$ 和字面量拼成一个字符串。"
)
_DATASOURCE_MISS_HINT = (
    "这些 dataSource 不存在。不要改试 1、2、10、20、100、200 或其他未列出的数字。"
    "只能使用 sources 里的 id，selectedFields 只能填该条 fields 里的名字。"
    "layout 必须是扁平组件数组，禁止 row 和 children。按 sources 改完再调用一次。"
)
_PROPOSAL_APPLIED_HINT = "方案已校验通过，已返回当前画布的应用动作。不要再次调用 prepare_dashboard_proposal。" "本轮搭盘步骤已完成，用组件和数据源名称简短说明结果，不要写数据源数字 id；画布草稿由用户点击保存后持久化。"
_CATALOG_HINT = (
    "这是数据源目录咨询。根据 candidates 的 name、desc、chart_type、fields、params 直接回答。"
    "回答和推荐都只用名称，禁止写 id=数字。推荐要写成「优先用受控监控指标趋势」，不要写「优先用 id=54」。"
    "上文出现过的数字 id 也不要再写。chart_type 为空表示该源只提供选项、不出图。"
    "不要调用 prepare_dashboard_proposal，不要改当前画布。"
)
_CATALOG_EMPTY_HINT = "目录里没有符合这个问题的数据源。直接告诉用户没有，不要调用 prepare_dashboard_proposal，也不要改画布。"
_PROPOSAL_PENDING_HINT = (
    "方案未应用。根据 pending 中的 index 定位 layout 组件并修正，禁止原样重试。"
    "datasource_not_found：使用本轮检索候选的数字 id；已有候选时不要让用户提供数据源。"
    "required_param：在 valueConfig.dataSourceParams 中补齐对应 name 的 value；"
    "只能使用已知值或声明的默认值，确实缺少业务参数时再向用户询问该参数。"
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
        }
        if param.get("default") not in (None, ""):
            public["default"] = param.get("default")
        params.append(public)
    if params:
        item["params"] = params
    return item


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
    slim = {key: result[key] for key in ("ok", "reason", "pending", "sources") if key in result}
    return slim or result


@tool(
    description=(
        "检索当前组织可用于搭建运营分析仪表盘的数据源。"
        "返回的 candidates[].id 是唯一合法的 dataSource，fields[].name 是唯一合法字段名，禁止编造。"
        "组件标题用 fields[].title，说明用 fields[].description。"
        "chart_type 是该数据源允许的图表。一张盘要混用目录里实际支持的类型，不要全部做成 single。"
        "概览源最多两个 single 或 gauge，其余改用 pie、topN、line、table 的其他数据源。"
        "用户在问有哪些数据源时，检索后直接用名称和说明回答，不要写出数据源数字 id，也不要调用 prepare_dashboard_proposal。"
        "optionSources 是不出图的列表。参数是否用某条列表做下拉，由你按语义决定，并写入 inputConfig.optionsSource.sourceId。"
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
        return _public_search_result(result, catalog=catalog)
    if catalog:
        payload = _ok({"candidates": [], "catalog": True})
        payload["_next_step_hint"] = _CATALOG_EMPTY_HINT
        return payload
    return _ok(result)


@tool(
    description=(
        "校验并应用运营分析仪表盘方案。通过后页面直接写入当前画布，不要再次调用。"
        'proposal.schemaVersion 固定为 "1.0"。layout 是扁平组件数组，禁止 row、children。'
        "dataSource 只能填 search_data_sources 返回的数字 id，字段只能填该数据源 fields 里的 name。"
        "chartType 必须属于该数据源的 chart_type。single 和 gauge 的 selectedFields 必须有一个字段。"
        "pie 填写 dimensionField 与 valueField。画布 12 列，同一行宽度之和不得超过 12。"
        "没有特别要求时，single 和 gauge 的 h 用 3，其余图表 h 用 4。用户指定高度时按该数字写 h。"
        "dashboard_id 用 current。用户要求搭建时必须调用本工具，不能只输出文字方案。"
        "参数下拉只保留你写入的 optionsSource；sourceId 必须是检索到的选项源，valueField 和 labelField 必须是该源字段。"
    )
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
        result = _run_dashboard_rpc(
            "prepare_dashboard_proposal",
            proposal=proposal,
            team_id=caller["team"],
            user_info=caller,
        )
    except OrganizationChoiceRequired:
        raise
    except Exception as exc:
        _log_rpc_failure("prepare_dashboard_proposal", exc)
        return _fail(str(exc))
    if not isinstance(result, dict):
        return _fail("运营分析返回了无效的校验结果")

    prepared = result.get("proposal")
    if result.get("ok") is True and isinstance(prepared, dict):
        result = {
            **result,
            "pageAction": {
                "name": "dashboard_config_apply",
                "value": {
                    "dashboardId": target_dashboard_id,
                    "proposal": prepared,
                },
            },
        }
    hint = None
    if result.get("reason") in {"schema", "layout"}:
        hint = _PROPOSAL_SCHEMA_HINT
    elif result.get("reason") == "pending" and any(
        isinstance(item, dict) and item.get("reason") == "datasource_not_found" for item in (result.get("pending") or [])
    ):
        hint = _DATASOURCE_MISS_HINT
    elif result.get("reason") == "pending":
        hint = _PROPOSAL_PENDING_HINT
    elif result.get("reason") == "chart_type_mismatch":
        hint = "chartType 不在 pending.allowedChartTypes 里。改成允许的类型，字段只用 pending.fields，不要换一个没列出的 id。"
    elif result.get("reason") == "unknown_field":
        hint = _unknown_field_hint(result)
    elif result.get("reason") == "chart_type":
        hint = _PROPOSAL_SCHEMA_HINT + "layout 每一项都要有 valueConfig.chartType，不要用 row 或 children 包一层。"
    elif result.get("ok") is False:
        hint = "方案未应用。根据 reason 和 pending 修正对应组件后再调用，禁止原样重试，也不要换成未检索到的 id。"
    elif result.get("ok") is True and isinstance(result.get("pageAction"), dict):
        hint = _PROPOSAL_APPLIED_HINT
    data = result if result.get("ok") is True else _model_failure(result)
    # 成功结果保留完整 pageAction 给页面。失败结果去掉回显的 proposal，把 sources 留在截断窗口里。
    return {"_next_step_hint": hint, **_ok(data)} if hint else _ok(data)


__all__ = [
    "CONSTRUCTOR_PARAMS",
    "search_data_sources",
    "prepare_dashboard_proposal",
]
