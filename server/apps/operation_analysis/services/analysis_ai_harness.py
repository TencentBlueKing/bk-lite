"""运营分析 AI 的本轮约定。

意图决定允许的工具，方案结构在进入业务逻辑前校验，失败原因映射固定后续动作。
语义对照和采样温度只记在本轮结果里，不单独决定能不能写入。
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any
from uuid import uuid4

from apps.core.logger import operation_analysis_logger as logger
from apps.module_link.dashboard_canvas import DASHBOARD_LOCKED_MODES as DASHBOARD_LOCKED_MODES

TOOL_SAMPLING_TEMPERATURE = 0.2
TURN_CACHE_TTL = 12 * 60 * 60

INTENTS = ("read_only", "clarify", "catalog", "build", "revise", "redesign", "add_datasource", "unsupported")
WRITE_INTENTS = frozenset({"build", "revise", "redesign"})
REVIEW_STATES = ("checked", "unchecked", "advisory", "not_requested")

DASHBOARD_PREPARE_TOOL = "prepare_dashboard_proposal"
SCREEN_PREPARE_TOOL = "prepare_screen_proposal"
SCREEN_CAPABILITY_TOOL = "describe_screen_capability"
DASHBOARD_CAPABILITY_TOOL = "describe_dashboard_capability"
DATASOURCE_CAPABILITY_TOOL = "describe_datasource_capability"
SEARCH_TOOL = "search_data_sources"
ORIGIN_TOOL = "resolve_dashboard_data_origin"
CHOICE_TOOL = "request_user_choice"
CANVAS_WRITE_TOOLS = frozenset({DASHBOARD_PREPARE_TOOL, SCREEN_PREPARE_TOOL})
CAPABILITY_TOOLS = frozenset({SCREEN_CAPABILITY_TOOL, DASHBOARD_CAPABILITY_TOOL, DATASOURCE_CAPABILITY_TOOL})
ANALYSIS_TOOLS = CANVAS_WRITE_TOOLS | {SEARCH_TOOL, ORIGIN_TOOL} | CAPABILITY_TOOLS
_LOOKUP_TOOLS = frozenset({SEARCH_TOOL, ORIGIN_TOOL})

_DASHBOARD_PREPARE_OBJECTIVE = (
    "只改用户这句话点名的配置，调用 prepare_dashboard_proposal。"
    "点名的宽度写 w，高度写 h，其余配置写进对应字段。"
    "没点名的图表配置、位置和宽高都不要写。"
    "用户没提分组时，不要改已有组件原来属于哪一组。"
    "如果方案里新建了分组，属于这些组的新组件必须写 groupId，值用这个分组的编号。"
    "已有组件不写 groupId 则留在原来的组里。"
)
_SCREEN_PREPARE_OBJECTIVE = "只改用户这句话点名的大屏配置，调用 prepare_screen_proposal。位置用像素 x、y、w、h。不要写 groups 或 groupId。没点名的组件、位置、尺寸、背景和筛选都不要写。"
DASHBOARD_GRID_CONTRACT = "画布 24 列，同一行宽度之和不得超过 24。"
SCREEN_GEOMETRY_CONTRACT = "位置和大小是画布像素 x、y、w、h。"
INTENT_TOOL_RULE = (
    "检索之后是否调用方案工具由本轮意图决定：只有搭建、修改或已授权的重新设计才调用当前画布的方案工具；" "询问、否定、取消、只看目录、数据源还没保存，以及不支持的能力都不要调用。" "已经说清要展示的内容时不要把选指标交回用户。只有目标不唯一，或统计口径会改变结果时，才保留提问。"
)

DASHBOARD_TOP_LEVEL = frozenset(
    {
        "schemaVersion",
        "layout",
        "filters",
        "filterValues",
        "groups",
        "otherConfig",
        "refreshInterval",
        "name",
        "description",
        "taskSeq",
        "proposalId",
        "baseRevision",
        "sessionEpoch",
        "requestTurn",
    }
)
SCREEN_TOP_LEVEL = frozenset(
    {
        "schemaVersion",
        "screenId",
        "items",
        "viewport",
        "decorations",
        "filters",
        "filterValues",
        "groups",
        "taskSeq",
        "proposalId",
        "baseRevision",
        "sessionEpoch",
        "requestTurn",
    }
)
FORBIDDEN_TOP_LEVEL = frozenset(
    {
        "title",
        "panels",
        "chart_type",
        "data_source_id",
        "data_source",
        "rows",
        "children",
        "widgets",
        "row",
    }
)
SCREEN_LOCKED_MODES = frozenset({"share", "playback"})

# 失败、跳过、待处理。对照未跑成和采样未改温度另记在 review / temperature，不挡写入。
REASON_ACTIONS = {
    "write_scope": "retry",
    "source_mismatch": "retry",
    "request_stale": "stop",
    "already_delivered": "stop",
    "already_met": "stop",
    "unfinished": "retry",
    "intent_blocked": "stop",
    "rpc_failed": "stop",
    "dashboard_missing": "stop",
    "dashboard_target": "stop",
    "schema": "retry",
    "missing_widget_id": "retry",
    "duplicate_widget_id": "retry",
    "unknown_widget_id": "retry",
    "layout": "retry",
    "items": "retry",
    "filter": "retry",
    "group": "retry",
    "chart_type": "retry",
    "chart_type_mismatch": "retry",
    "unknown_field": "retry",
    "incomplete_widget": "retry",
    "same_source_composed": "retry",
    "icon_key": "retry",
    "param_option": "retry",
    "data_variable": "retry",
    "canvas_target": "retry",
    "screen_target": "stop",
    "pending": "ask_user",
    "awaiting_choice": "ask_user",
    "instruction_unclear": "ask_user",
    "param_value_rejected": "ask_user",
    "dashboard_locked": "stop",
    "screen_locked": "stop",
    "screen_missing": "stop",
    "instruction_gap": "retry",
    "radar-required": "skip",
    "card-title-required": "skip",
    "card-leading-required": "skip",
    "query-failed": "skip",
    "no-overlap": "skip",
    "filter-remove-ignored": "skip",
    "filter-unmatched": "skip",
    "dashboard-no-auto-scroll": "skip",
    "screen-chart-unsupported": "skip",
    "screen-scroll-unsupported": "skip",
    "screen-no-groups": "skip",
    "screen-target-unknown": "skip",
    "screen-item-invalid": "skip",
    "screen-viewport-invalid": "skip",
    "screen-chrome-invalid": "skip",
    "screen-widget-rejected": "skip",
    "overlay-series-conflict": "skip",
    "query-concat": "skip",
    "query-self": "skip",
    "query-missing": "skip",
    "query-type": "skip",
    "query-ambiguous": "skip",
    "query-cycle": "skip",
    "query-depth": "skip",
    "query-invalid": "skip",
    "options-source-invalid": "skip",
    "static-options-invalid": "skip",
    "component-switch-unsupported": "skip",
    "component-switch-extra": "skip",
    "component-switch-control": "skip",
    "group-unmatched": "skip",
    "legend_follows_data": "skip",
    "duplicate-widget": "skip",
    "param-required": "ask_user",
}

_SKIP_NOTICES = {
    "radar-required": "雷达缺少指标或成对的数组字段，这张没有写入。",
    "card-title-required": "卡片缺少标题，这张没有写入。",
    "card-leading-required": "卡片前导字段为空，这一项没有写入。",
    "query-failed": "有一侧没有查到数据，这张合成图没有写入。",
    "no-overlap": "两类目没有交集，这张合成图没有写入。",
    "filter-remove-ignored": "筛选定义不能删除，这一项仍保留。",
    "filter-unmatched": "筛选对不上组件上的参数，没有加上。",
    "dashboard-no-auto-scroll": "仪表盘没有自动滚动，这项已去掉；需要滚动请到大屏。",
    "screen-chart-unsupported": "大屏编辑器没有这种图表，这张没有写入。",
    "screen-scroll-unsupported": "这种图表没有自动滚动，滚动设置没有写入。",
    "screen-no-groups": "大屏没有分组，分组没有写入。",
    "screen-target-unknown": "对不上当前大屏上的组件，没有写入。",
    "screen-item-invalid": (
        "组件结构不合法。按跳过项里的 field、detail 和 values 改正这一项后再提交。" "数据图表的 kind 写 widget，图表类型写 chartType，数据源和字段写在 valueConfig。标题元素的 kind 写 titleFrame。"
    ),
    "screen-viewport-invalid": "画布尺寸、背景或主题不合法，这一项没有写入。",
    "screen-chrome-invalid": "装饰配置不合法，这一项没有写入。",
    "screen-widget-rejected": "组件不符合大屏编辑器的要求，没有写入。",
    "overlay-series-conflict": "叠加改成多列后不能再保留系列字段，叠加没有改上，原配置仍在。",
    "query-concat": "查询入参只能整段引用，不能和字面量拼接，这条上游没有改上。",
    "query-self": "查询入参不能引用自己，这条上游没有改上。",
    "query-missing": "引用的参数不存在，这条上游没有改上。",
    "query-type": "引用的参数不能作为筛选值，这条上游没有改上。",
    "query-ambiguous": "同名筛选有多条，请按来源选定具体一项；这条上游没有改上。",
    "query-cycle": "查询入参存在循环，这条上游没有改上。",
    "query-depth": "查询入参依赖超过 3 级，这条上游没有改上。",
    "query-invalid": "查询入参值无效，这条上游没有改上。",
    "options-source-invalid": "选项来源无效，下拉来源没有写入。",
    "static-options-invalid": "自定义选项不完整或选项值重复，选项没有写入。",
    "component-switch-unsupported": "这种图不能用组件内切换，没有写上。",
    "component-switch-extra": "每个组件最多一个组件内切换，多出来的没有写上。",
    "component-switch-control": "只有下拉或单选才能开启组件内切换，没有写上。",
    "group-unmatched": "分组对不上，组件没有进入该分组。",
}

_NOTICES = {
    "write_scope": "方案超出了本轮授权或与明确要求不符。只提交点名组件和字段，按要求修正后再试。",
    "source_mismatch": "方案使用的数据源和用户已经指定的不一致。按用户指定的数据源重写这一项，不要改问另一个数据源的参数。",
    "request_stale": "这一次请求已经失效，不要再提交旧方案。",
    "already_delivered": "这一次请求已经送过页面动作，不要再次投递。",
    "already_met": "目标值已经在画布上，这次没有新的修改。不要声称刚刚改好，也不要再次提交同一方案。",
    "unfinished": "本轮目标还没有全部完成。只提交尚未达到的字段，不要把部分已满足当成整轮完成。",
    "intent_blocked": "本轮没有授权修改画布。不要调用方案工具。",
    "rpc_failed": "校验服务未返回有效结果。请稍后重新发起操作。",
    "dashboard_missing": "当前没有可定位的仪表盘，请打开目标仪表盘。",
    "dashboard_target": "方案目标与当前仪表盘不一致，未发送。",
    "schema": "方案结构不对。按列出的字段改完再提交，不要原样重试。",
    "layout": "组件要放在 layout 数组里。不要用 row 或 children 包一层。",
    "items": "大屏组件要放在 items 数组里，不要写 layout。",
    "filter": "filters 必须是对象数组。",
    "group": "groups 必须是对象数组。不改分组时不要写 groups。",
    "chart_type": "组件缺少合法的图表类型。补上 valueConfig.chartType，或只改已有组件的标题和尺寸。",
    "chart_type_mismatch": "图表类型不在该数据源允许的类型里。改成允许的类型后再提交。",
    "unknown_field": "字段不在该数据源的 fields 里。改成列出的字段名后再提交。",
    "incomplete_widget": "组件缺必填字段。按提示补上后再提交这一项。",
    "same_source_composed": "这两路是同一个数据源，不能做成合成图。改成折线或柱状，另一种形状写进 overlayFields。",
    "icon_key": "图标不在图标库里。没点名具体图标时写 cc-default，点了名字就用库里的 id。",
    "param_option": "参数值不在该参数自己的选项里。用列出的 value 重写后再提交。",
    "data_variable": "数据变量不合法。dataSourceId 用检索到的数字 id，valueField 用该源字段。",
    "canvas_target": "编号对不上当前画布，没有写入。用画布上的编号重写点名的组件。",
    "screen_target": "这份方案不是当前打开的大屏，没有写入。",
    "pending": "还有必填项没写上，向用户询问缺的那几项。",
    "awaiting_choice": "指定的来源有多条对得上。先列出名称和查询，等用户选定，选定前不要写入画布。",
    "instruction_unclear": "这句话有多种解法。先问清要哪一种，不要猜。",
    "legend_follows_data": "折线图和饼图的图例由数据系列决定，没有单独的开关。不要写 showLegend，也不要说已经关掉图例。",
    "duplicate-widget": "画布上已经有同名组件，没有再新增一份。",
    "param-required": "这一项还缺必填参数，其它已经交给页面的项不要再新增。",
    "param_value_rejected": "用户说的值不在可选项里。向用户说明，并把可选项列出来。",
    "dashboard_locked": "分享页、首页、轮播和订阅渲染不能改这张仪表盘。",
    "screen_locked": "分享页和轮播播放不能改这张大屏。",
    "screen_missing": "当前没有打开的大屏，方案没有写入。",
    "instruction_gap": "方案和原话还有差。按差的字段改完再提交。",
    "unchecked": "这次没有核对方案是否覆盖原话。",
    "advisory": "语义对照仅供参考，请核对可能遗漏的配置。",
    "prepared": "方案已生成，等待页面应用。以页面反馈为准，不要声称已修改或保存。",
    "applied": "页面已将方案应用到编辑态，尚未确认保存。",
    "partial": "页面只应用了部分改动，请根据当前画布检查遗漏。",
    "noop": "页面反馈画布没有发生变化。",
    "refused": "这次没有写入画布。",
    **_SKIP_NOTICES,
}

_DATASOURCE_OBJECT_RE = re.compile(r"(?:新增|新建|添加|另建|单独建|再建|建一条|建一个).{0,24}(?:数据源|连接)")
_UNSUPPORTED_ANALYSIS_RE = re.compile(r"网络拓扑|架构图|导出|另存|(?:做|生成|创建|新建|出).{0,8}(?:一份|一张)?报表|报表(?:配置|生成|搭建)")
_CHART_BUILD_RE = re.compile(r"(?:新建|创建|新增|添加|增加|搭建|加一个|加个|再加|做一张|做个).{0,32}(?:折线图|折线|柱状图|柱形图|饼图|环形图|指标卡|雷达图|表格|图表|组件|卡片)")
_VAGUE_EDIT_RE = re.compile(r"^(?:请|帮我|麻烦)?(?:把)?(?:那个|这个|它|这边|那里)?(?:图表|组件|图)?(?:再)?(?:改一下|调整一下|弄一下|处理一下|改改|看看)(?:吧|啊|呀|就行|就可以了)?$")
_QUESTION_RE = re.compile(r"怎么|如何|多少|几个|哪些|什么|为什么|能否|是否|[?？]|(?:吗|呢)[。！!]*$|只(?:想)?(?:看|问|告诉|解释|查询)|^(?:请)?(?:查看|查询|介绍|解释|告诉我)|(?:解释|说明|介绍)一下")
_NEGATED_RE = re.compile(r"(?:不要|不想|无需|禁止|不用|先别|别|不允许|不[改动删])[^，,。；;！!？?\n]*")
_CANVAS_RE = re.compile(r"仪表盘|大屏|看板|图表|组件|画布|数据源|搭盘")
_CANVAS_EDIT_RE = re.compile(r"图例|叠加|分组|高度|宽度|列宽|背景|滚动|标题|筛选|小数|阈值|单位|换算|颜色|主题|换掉|替换|右轴|大一点|放大|调大|缩小")
_SETTLED_REVISE_RE = re.compile(
    r"(?:标题|名字|名称).{0,8}(?:改成|改为|换成|设为|写成|为)\s*\S|(?:高|宽)度?.{0,8}\d+|(?:改成|改为|换成|设为)\s*(?:柱状图|柱形图|折线图|饼图|环形图|表格|指标卡)|筛选.{0,8}(?:改成|改为|换成|设为|为)\s*\S"
)
_MULTI_SUBJECT_RE = re.compile(r"(?:和|与|、).{0,16}(?:的)?(?:标题|高度|宽度|名字|名称|图)")
_NAMED_CLAUSE_RE = re.compile(r"把\s*.{1,24}?的")
_CANCEL_RE = re.compile(r"^(?:请|帮我|那|先)?(?:停止|取消|算了|停下|不要了|先别动)(?:吧|啊|了)?[。！!]*$")
_OPEN_TASK_ANSWER_RE = re.compile(r"口径|范围|字段|参数|数据源|时间|组件|图表|条数|滚动|筛选|分组|标题|" r"高度|宽度|颜色|图例|小数|阈值|单位|换算|背景|右轴|叠加|间隔|列宽|" r"主题|未恢复|已恢复|启用|停用")
_SHORT_SUPPLEMENT_BLOCK_RE = re.compile(r"帮我|看看|请问|谁|哪|吗|呢|怎么|如何|什么|为什么|[?？]")
# 与规划器承接语里的短确认同一组。只用来拒绝「没有有效提问时默认写画布」，不用来授予写权限。
# 「确认」仍走原有的编号选择和历史拼接，不放进这组。
_AFFIRMATION_RE = re.compile(r"^(?:好的?|继续|是|是的|可以|同意|嗯|对|行)[。！!？?，,\s]*$")
_REPLACEMENT_INTENTS = frozenset({"catalog", "read_only", "unsupported", "add_datasource", "redesign"})
_TASK_END_INTENTS = frozenset({"catalog", "unsupported", "add_datasource"})
_REDESIGN_RE = re.compile(r"重新设计|改版|换一种风格|更适合.{0,12}汇报")
_PRODUCE_RE = re.compile(r"(?:帮我|请|麻烦|给(?:我)?)?(?:做|搭建|配置|制作|新建|创建|添加|增加|加)(?:一)?(?:个|张|份)?")
_DELIVERABLE_RE = re.compile(r"概览|总览|分布|趋势|总数|数量|占比|排行|清单|明细|组件|图表|卡片|指标|大屏|仪表盘|看板")
_BARE_MEASURE_RE = re.compile(r"数量|总数|计数")
_MEASURE_QUALIFIER_RE = re.compile(r"未恢复|已恢复|启用|停用|按[\u4e00-\u9fffA-Za-z0-9]{1,12}(?:分组|统计)|最近|今天|本月|本周|新增|净增|增长")
_CLAUSE_SPLIT_RE = re.compile(r"[、，,]|以及|(?<=[\u4e00-\u9fff])和(?=[\u4e00-\u9fff])")
_REQUIREMENT_MARK_RE = re.compile(r"总数|数量|分布|趋势|占比|排行|清单|明细")
_ENVELOPE_ITEM_RE = ("children", "row", "panels")
_PAGE_RECEIPTS = frozenset({"applied", "partial", "noop", "refused"})


def analysis_instruction(message: str) -> str:
    from apps.operation_analysis.services.dashboard_proposal_service import user_utterance

    return user_utterance(message).partition("## 大屏编辑状态")[0].partition("## 大屏组件编号")[0].strip()


def _positive_clause(utterance: str) -> str:
    return _NEGATED_RE.sub("", utterance).strip("，,。；;！! \n")


def _classify_positive(positive: str, utterance: str) -> str:
    from apps.operation_analysis.services.dashboard_proposal_service import classify_dashboard_request, is_datasource_catalog_question

    if is_datasource_catalog_question(positive):
        return "catalog"
    if _QUESTION_RE.search(positive):
        return "read_only"
    if _UNSUPPORTED_ANALYSIS_RE.search(positive):
        return "unsupported"
    if _DATASOURCE_OBJECT_RE.search(positive):
        if _wants_canvas_delivery(positive):
            return "build"
        return "add_datasource"
    if _CHART_BUILD_RE.search(positive):
        return "build"
    if _VAGUE_EDIT_RE.fullmatch(positive):
        return "clarify"
    kind = classify_dashboard_request(positive)
    if kind in {"build", "extend"}:
        return "build"
    if kind != "none" or _CANVAS_EDIT_RE.search(positive):
        return "revise"
    if _REDESIGN_RE.search(positive):
        return "redesign"
    if _PRODUCE_RE.search(positive) and _DELIVERABLE_RE.search(positive):
        return "build"
    if positive != utterance and _NEGATED_RE.search(utterance):
        return "read_only"
    return "none"


def _wants_canvas_delivery(positive: str) -> bool:
    return bool(_CHART_BUILD_RE.search(positive) or _DELIVERABLE_RE.search(positive) or _CANVAS_EDIT_RE.search(positive))


def datasource_task_goal(message: str, *, on_canvas: bool = False) -> str:
    """按要交付的结果区分独立新增、已有数据源配画布、以及先建源再配画布。"""
    utterance = analysis_instruction(message)
    positive = _positive_clause(utterance)
    if not positive:
        return ""
    wants_source = bool(_DATASOURCE_OBJECT_RE.search(positive))
    wants_canvas = _wants_canvas_delivery(positive)
    if wants_source and wants_canvas:
        return "create_then_canvas"
    if wants_source:
        return "standalone"
    if wants_canvas or on_canvas and classify_analysis_turn(message, on_canvas=on_canvas) in WRITE_INTENTS:
        return "existing"
    return ""


def classify_analysis_turn(message: str, *, on_canvas: bool = False) -> str:
    """只根据用户原话判断本轮允许的操作，页面数据不授予写权限。"""
    utterance = analysis_instruction(message)
    if not utterance:
        return "none"
    if _CANCEL_RE.match(utterance.strip()):
        return "read_only"
    positive = _positive_clause(utterance)
    if not positive:
        return "read_only"
    intent = _classify_positive(positive, utterance)
    if intent == "none" and on_canvas and _REDESIGN_RE.search(positive):
        return "redesign"
    if intent == "none" and on_canvas and _PRODUCE_RE.search(positive) and _DELIVERABLE_RE.search(positive):
        return "build"
    return intent


def _specific_requirements(utterance: str) -> list[str]:
    pieces = [piece.strip() for piece in _CLAUSE_SPLIT_RE.split(analysis_instruction(utterance)) if piece.strip()]
    marked = [piece for piece in pieces if _REQUIREMENT_MARK_RE.search(piece)]
    return marked or [piece for piece in pieces if _DELIVERABLE_RE.search(piece)]


def _drop_unsolicited_choice(intent: str, instruction: str) -> bool:
    """已经授权自主完成，或要求本身写清了口径时，不再保留模型附带的追问。"""
    if intent not in WRITE_INTENTS:
        return False
    if intent == "redesign":
        return True
    text = _positive_clause(instruction)
    specific = _specific_requirements(text)
    if len(specific) >= 2:
        return True
    if _MEASURE_QUALIFIER_RE.search(text):
        return True
    if _PRODUCE_RE.search(text) and re.search(r"概览|总览", text) and not _BARE_MEASURE_RE.search(text):
        return True
    return False


def _canvas_switched(prior: dict, canvas: dict | None, surface: str | None) -> bool:
    if surface and prior.get("surface") and surface != prior.get("surface"):
        return True
    target = prior.get("targetId")
    if target is None or not isinstance(canvas, dict) or not surface:
        return False
    current = canvas.get(f"{surface}Id")
    return current is not None and str(current) != str(target)


def is_affirmation(text: str) -> bool:
    return bool(_AFFIRMATION_RE.match(analysis_instruction(text).strip()))


def analysis_reply_state(extra: dict | None) -> str:
    """用户是否正在回答一张仍有效的通用提问卡。

    valid：本轮消费了运营分析可用的 user_choice。
    invalid：选择已过期或对不上当前卡。
    none：没有这张卡。单独的 choice_reply_text 不算。
    """
    if not isinstance(extra, dict):
        return "none"
    if extra.get("stale_choice"):
        return "invalid"
    pending = extra.get("pending_question")
    if not isinstance(pending, dict) or pending.get("kind") != "user_choice":
        return "none"
    if pending.get("job_confirmation") or pending.get("job_target_choice"):
        return "none"
    return "valid"


def _open_write(prior: dict | None) -> bool:
    return bool(isinstance(prior, dict) and prior.get("awaiting") is True and prior.get("intent") in WRITE_INTENTS and prior.get("instruction"))


def _opens_new_task(utterance: str, intent: str) -> bool:
    if intent in _REPLACEMENT_INTENTS or intent == "build":
        return True
    return bool(_PRODUCE_RE.search(utterance) and _DELIVERABLE_RE.search(utterance))


def _answers_open_write(utterance: str, prior: dict | None, reply: str) -> bool:
    """awaiting 任务上的 none 句，只有在回答追问或补充当前任务时才续接。"""
    if reply == "valid":
        return True
    text = analysis_instruction(utterance)
    if not text:
        return False
    gaps = prior.get("gaps") if isinstance(prior, dict) else None
    if isinstance(gaps, list) and any(isinstance(gap, str) and gap and gap in text for gap in gaps):
        return True
    for item in open_item_rows(prior):
        name = item.get("name")
        ident = item.get("i")
        if (isinstance(name, str) and name and name in text) or (isinstance(ident, str) and ident and ident in text):
            return True
    if _OPEN_TASK_ANSWER_RE.search(text) or _CANVAS_RE.search(text) or _CANVAS_EDIT_RE.search(text):
        return True
    compact = re.sub(r"\s+", "", text)
    return 0 < len(compact) <= 12 and not _SHORT_SUPPLEMENT_BLOCK_RE.search(text)


def resolve_analysis_turn(
    message: str,
    *,
    on_canvas: bool = False,
    prior: dict | None = None,
    canvas: dict | None = None,
    surface: str | None = None,
    reply: str = "none",
    restored_instruction: str = "",
) -> dict:
    """规划、检索和方案工具共用这一份判断。

    只有仍在等待的任务记录可以续接。历史原文不授予写权限，调用方最多把它补进已经续接的指令。
    「是」「好的」还要本轮回复状态是 valid。组件在不在画布上不决定这句是不是原任务。
    """
    utterance = analysis_instruction(message)
    # 历史拼接不能变成写授权，参数只保留给旧调用方。
    del restored_instruction
    original = prior if isinstance(prior, dict) else None
    if _CANCEL_RE.match(utterance.strip()) or (utterance and not _positive_clause(utterance)):
        result = {"intent": "read_only", "instruction": utterance, "delta": utterance, "continued": False}
        if _CANCEL_RE.match(utterance.strip()) and _open_write(original):
            result["ended"] = "cancel"
        return result
    remembered = original
    switched = bool(remembered and _canvas_switched(remembered, canvas, surface) and _open_write(remembered))
    if remembered and _canvas_switched(remembered, canvas, surface):
        remembered = None
    intent = classify_analysis_turn(message, on_canvas=on_canvas)
    affirmation = is_affirmation(utterance)
    stored = str((remembered or {}).get("instruction") or "")
    same_opening = bool(utterance and stored and utterance == stored)
    follow_up = intent in {"clarify", "revise"} or (intent == "none" and _answers_open_write(utterance, remembered, reply))
    can_continue = (
        _open_write(remembered)
        and reply != "invalid"
        and not _opens_new_task(utterance, intent)
        and not same_opening
        and ((not affirmation and follow_up) or (affirmation and reply == "valid" and intent in {"none", "clarify"}))
    )
    if can_continue:
        instruction = f"{remembered['instruction']}\n{utterance}".strip()
        return {"intent": remembered["intent"], "instruction": instruction, "delta": utterance, "continued": True, "prior": remembered}
    ended = None
    if switched:
        ended = "replaced" if intent in WRITE_INTENTS or intent in _TASK_END_INTENTS else "switch"
    elif _open_write(original) and (intent in WRITE_INTENTS or intent in _TASK_END_INTENTS):
        ended = "replaced"
    result = {"intent": intent, "instruction": utterance, "delta": utterance, "continued": False}
    if ended:
        result["ended"] = ended
    return result


def scope_utterance(resolved: dict, canvas: dict | None) -> str:
    """续接时，原目标已经在画布上就只核对新的一句；还没写上时仍按完整任务授权。"""
    if not resolved.get("continued"):
        return str(resolved.get("instruction") or "")
    prior = resolved.get("prior") if isinstance(resolved.get("prior"), dict) else {}
    focus = [item for item in prior.get("focusIds") or [] if isinstance(item, str)]
    stored = set()
    if isinstance(canvas, dict):
        for item in (canvas.get("items") or []) + (canvas.get("widgets") or []):
            if isinstance(item, dict):
                ident = item.get("id") or item.get("i")
                if isinstance(ident, str):
                    stored.add(ident)
    if prior.get("gaps") or open_item_rows(prior):
        return str(resolved.get("instruction") or "")
    if focus and all(item in stored for item in focus):
        return str(resolved.get("delta") or "")
    if stored and not focus:
        return str(resolved.get("delta") or "")
    return str(resolved.get("instruction") or "")


def _widget_body(item: dict) -> dict:
    config = item.get("valueConfig")
    return config if isinstance(config, dict) else item


def _text_or_decor(item: dict) -> bool:
    body = _widget_body(item)
    chart = str(body.get("chartType") or item.get("chartType") or item.get("type") or item.get("kind") or "")
    return chart in {"text", "title", "clock", "decoration"} or item.get("kind") in {"text", "decoration"}


def _role_filled(item: dict, key: str) -> bool:
    for source in (_widget_body(item), item):
        if not isinstance(source, dict):
            continue
        current = source
        found = True
        for part in str(key).split("."):
            if not isinstance(current, dict) or part not in current:
                found = False
                break
            current = current[part]
        if found and current not in (None, "", []):
            return True
    return False


def _query_bound(item: dict) -> bool:
    """按现有组件字段契约判断有没有查询绑定。合法绑定仍不能证明特定统计口径。"""
    from apps.operation_analysis.services.dashboard_editor_catalog import widget_specs

    body = _widget_body(item)
    source = body.get("dataSource") if body.get("dataSource") not in (None, "") else item.get("dataSource")
    if source in (None, ""):
        return False
    chart = str(body.get("chartType") or item.get("chartType") or item.get("type") or "")
    spec = widget_specs().get(chart) if chart else None
    roles = [role for role in (spec or {}).get("roles") or [] if isinstance(role, dict) and role.get("key")]
    required = [role["key"] for role in roles if role.get("required")]
    if required and all(_role_filled(item, key) for key in required):
        return True
    fields = body.get("selectedFields") or body.get("fields") or item.get("fields")
    generic = body.get("dimensionField") or body.get("valueField") or item.get("dimensionField") or item.get("valueField")
    if fields or generic:
        return True
    return any(_role_filled(item, role["key"]) for role in roles)


def _requirement_texts(utterance: str, grant: dict | None) -> list[str]:
    texts = []
    for item in (grant or {}).get("requirements") or []:
        text = str(item.get("text") if isinstance(item, dict) else item).strip()
        if text and text not in texts:
            texts.append(text)
    for clause in _specific_requirements(utterance):
        if clause not in texts:
            texts.append(clause)
    return texts


def _widget_ident(item: dict) -> str:
    value = item.get("i") or item.get("id")
    return value if isinstance(value, str) else ""


def _confirmed_candidate(candidate: list | None, receipt: dict | None, confirm_page: bool) -> list:
    items = [item for item in candidate or [] if isinstance(item, dict)]
    if not confirm_page:
        return items
    if not isinstance(receipt, dict):
        return []
    outcome = receipt.get("outcome")
    if outcome == "refused":
        return []
    if outcome == "partial":
        applied = set()
        for item in receipt.get("appliedIds") or []:
            if isinstance(item, str) and item:
                applied.add(item)
            elif isinstance(item, dict):
                for key in ("submittedId", "appliedId"):
                    value = item.get(key)
                    if isinstance(value, str) and value:
                        applied.add(value)
        return [item for item in items if _widget_ident(item) in applied]
    if outcome in {"applied", "noop"}:
        return items
    return []


def review_analysis_requirements(
    utterance: str,
    *,
    grant: dict | None = None,
    before: list | None = None,
    candidate: list | None = None,
    origins: list | None = None,
    evidence: dict | None = None,
    receipt: dict | None = None,
    confirm_page: bool = False,
) -> dict:
    """对照原话、授权需求、修改前画布和候选配置。不授予写入，也不把标题重合当成完成。"""
    shown = _confirmed_candidate(candidate, receipt, confirm_page)
    widgets = [item for item in [*(before or []), *shown] if isinstance(item, dict) and item.get("removed") is not True]
    evidence = evidence if isinstance(evidence, dict) else {}
    rows = []
    for index, text in enumerate(_requirement_texts(utterance, grant), 1):
        data_needed = bool(_REQUIREMENT_MARK_RE.search(text) or "展示" in text)
        capable = []
        for item in widgets:
            if data_needed and (_text_or_decor(item) or not _query_bound(item)):
                continue
            capable.append(item)
        reason = ""
        if data_needed and not capable:
            verdict = "missing"
            reason = "structure"
        elif not capable:
            verdict = "unknown"
            reason = "evidence"
        else:
            statuses = []
            for item in capable:
                source = _widget_body(item).get("dataSource") or item.get("dataSource")
                statuses.append(evidence.get(str(source), evidence.get(source)))
            if any(status == "mismatch" for status in statuses):
                verdict = "unknown"
                reason = "caliber"
            elif evidence and any(status == "empty" for status in statuses):
                verdict = "unknown"
                reason = "empty"
            elif evidence and any(status == "failed" for status in statuses):
                verdict = "unknown"
                reason = "failed"
            else:
                verdict = "unknown"
                reason = "evidence"
        rows.append({"id": f"r{index}", "text": text, "verdict": verdict, "reason": reason})
    missing = [item["text"] for item in rows if item["verdict"] == "missing"]
    unknown = [item["text"] for item in rows if item["verdict"] == "unknown"]
    return {
        "requirements": rows,
        "missing": missing,
        "unknown": unknown,
        "repairableMissing": [],
        "complete": bool(rows) and not missing and not unknown,
        "grantExpanded": False,
    }


_PUBLIC_DROP_KEYS = frozenset({"held", "origins", "ledger", "chain", "submitted"})
_PUBLIC_REDACT_KEYS = frozenset(
    {
        "password",
        "passwd",
        "token",
        "secret",
        "api_key",
        "apiKey",
        "sql",
        "address",
        "dsn",
    }
)


def public_analysis_value(value):
    """面向模型和前端的结果去掉内部账本、凭据和来源细节。"""
    if isinstance(value, dict):
        public = {}
        for key, item in value.items():
            if key in _PUBLIC_DROP_KEYS or key in _PUBLIC_REDACT_KEYS:
                continue
            public[key] = public_analysis_value(item)
        return public
    if isinstance(value, list):
        return [public_analysis_value(item) for item in value]
    return value


def unmet_requirements(utterance: str, items: list) -> list[str]:
    """完成判断不再使用标题重合。这里只返回复核标出的遗漏。"""
    return review_analysis_requirements(utterance, candidate=items)["missing"]


def _settled_revise(instruction: str) -> bool:
    """唯一目标上的明确字段修改。换数据源、多目标或没写清改什么都不是。"""
    positive = _positive_clause(instruction)
    if "数据源" in positive or not _SETTLED_REVISE_RE.search(positive):
        return False
    if _MULTI_SUBJECT_RE.search(positive):
        return False
    return len(_NAMED_CLAUSE_RE.findall(positive)) <= 1


def is_analysis_task(message: str, available_names: set[str], extra: dict, resolved: dict | None = None) -> bool:
    """在混合工具集里，仅凭注册了工具不能改变其他任务的模型参数或注入历史。

    传入的 resolved 必须和门禁、方案工具用的是同一次判断。没传入时只根据本轮原话和提问卡，
    不从历史搭建句单独授权。
    """
    if not available_names & ANALYSIS_TOOLS:
        return False
    if not isinstance(extra, dict):
        extra = {}
    on_canvas = any(isinstance(extra.get(key), dict) for key in ("dashboard_canvas", "screen_canvas"))
    if resolved is None:
        resolved = resolve_analysis_turn(message, on_canvas=on_canvas, reply=analysis_reply_state(extra))
    intent = resolved.get("intent")
    if resolved.get("continued") or intent in WRITE_INTENTS or intent in {"clarify", "catalog", "add_datasource", "unsupported"}:
        return True
    text = analysis_instruction(message)
    if _CANVAS_RE.search(text):
        return True
    return on_canvas and bool(_CANVAS_EDIT_RE.search(text) or _VAGUE_EDIT_RE.fullmatch(text))


def follow_up_for_reason(reason: str) -> str:
    return REASON_ACTIONS.get(str(reason or ""), "retry")


def _corrections_sentence(corrections) -> str:
    if not isinstance(corrections, list):
        return ""
    bits = []
    for item in corrections:
        sentence = _correction_sentence(item) if isinstance(item, dict) else ""
        if sentence:
            bits.append(sentence)
    if not bits:
        return ""
    return "页面结果和这次提交不一致：" + "".join(bits)


def _correction_sentence(entry: dict) -> str:
    field = entry.get("field")
    if not isinstance(field, str) or not field:
        return ""
    who = entry.get("name") if isinstance(entry.get("name"), str) and entry.get("name") else entry.get("i")
    prefix = f"{who}：" if isinstance(who, str) and who else ""
    values = entry.get("values")
    sentence = ""
    if isinstance(values, list) and values:
        shown = "、".join(str(item) for item in values)
        sentence = f"{field} 的合法值是 {shown}。"
    preset = entry.get("preset")
    if isinstance(preset, list) and preset:
        sentence += "titleFrame.preset 的合法值是 " + "、".join(str(item) for item in preset) + "。"
    note = entry.get("note")
    if isinstance(note, str) and note and note not in sentence:
        sentence += note
    return prefix + sentence if sentence else ""


def notice_for(reason: str) -> str:
    text = _NOTICES.get(str(reason or ""))
    if text:
        return text
    if follow_up_for_reason(reason) == "skip":
        return "这项配置已跳过。"
    return "请检查失败原因后再继续。"


def merge_analysis_notice(hint: str, notice: str) -> str:
    """工具错误里已经写过的句子不再拼一次。"""
    if not notice:
        return hint
    if not hint:
        return notice
    if notice in hint:
        return hint
    extra = notice
    for text in sorted((item for item in _NOTICES.values() if item), key=len, reverse=True):
        if text in hint and text in extra:
            extra = extra.replace(text, "", 1)
    extra = extra.strip()
    if not extra or extra in hint:
        return hint
    return f"{hint}{extra}"


def _actor_material(actor: dict | None) -> tuple[str, str]:
    identity = actor if isinstance(actor, dict) else {}
    user = str(identity.get("user") or identity.get("username") or "")
    team = str(identity.get("team") if identity.get("team") is not None else identity.get("team_id") or "")
    return user, team


def _turn_cache_key(conversation_key: str, actor: dict | None) -> str:
    user, team = _actor_material(actor)
    material = "\0".join((str(conversation_key or ""), user, team))
    return f"operation_analysis:analysis_turn:{hashlib.sha256(material.encode()).hexdigest()}"


TURN_LOCK_TTL = 5
_REPAIRABLE_SKIP_REASONS = frozenset(
    {
        "unknown_field",
        "chart_type_mismatch",
        "incomplete_widget",
        "param_value_rejected",
        "icon_key",
        "radar-required",
        "card-title-required",
        "card-leading-required",
        "screen-widget-rejected",
        "requirement_omission",
    }
)
_USER_PARAM_SKIP_REASONS = frozenset({"param-required", "required_param"})
_REPAIRABLE_SCREEN_DETAILS = frozenset({"fields", "kind", "conflict"})
_CHROME_REQUEST_RE = re.compile(r"标题|背景|装饰|边框|主题|布局|时钟")
_CHROME_EDIT_RE = re.compile(r"加个标题|加上标题|添加标题|改标题|标题叫|标题改成|把标题|背景改|改背景|把背景|只把背景|装饰|边框")
_KEEP_CONTENT_RE = re.compile(r"保持原样|图表保持|图表不变|其余不变|其他不变")
_DATA_BUILD_RE = re.compile(r"概览|总览|分布|趋势|总数|数量|占比|排行|清单|明细|图表|组件|指标")


def _turn_seq(record: dict | None, field: str) -> int:
    value = record.get(field) if isinstance(record, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def turn_write_allowed(current: dict | None, incoming: dict) -> bool:
    if not isinstance(current, dict):
        return True
    if _turn_seq(incoming, "taskSeq") < _turn_seq(current, "taskSeq"):
        return False
    if current.get("cancelled") is True and incoming.get("cancelled") is not True and _turn_seq(incoming, "taskSeq") == _turn_seq(current, "taskSeq"):
        return False
    if _turn_seq(incoming, "taskSeq") == _turn_seq(current, "taskSeq") and _turn_seq(incoming, "requestSeq") < _turn_seq(current, "requestSeq"):
        return False
    return True


def _with_turn_lock(cache_key: str, writer):
    from django.core.cache import cache

    lock_key = f"{cache_key}:lock"
    token = uuid4().hex
    for _ in range(40):
        if cache.add(lock_key, token, TURN_LOCK_TTL):
            try:
                return writer(cache)
            finally:
                if cache.get(lock_key) == token:
                    cache.delete(lock_key)
        time.sleep(0.01)
    logger.warning(
        "event=analysis_turn_lock_failed correlation_id=%s failed_stage=cache error_type=%s",
        cache_key.rsplit(":", 1)[-1][:16],
        "LockTimeout",
    )
    return None


def update_analysis_turn(conversation_key: str, actor: dict | None, mutator) -> dict | None:
    if not str(conversation_key or "").strip() or not callable(mutator):
        return None
    cache_key = _turn_cache_key(conversation_key, actor)

    def writer(cache):
        current = cache.get(cache_key)
        current = current if isinstance(current, dict) else None
        incoming = mutator(current)
        if not isinstance(incoming, dict):
            return current
        if not turn_write_allowed(current, incoming):
            return current
        cache.set(cache_key, incoming, TURN_CACHE_TTL)
        return incoming

    try:
        return _with_turn_lock(cache_key, writer)
    except Exception as exc:
        logger.warning(
            "event=analysis_turn_store_failed correlation_id=%s failed_stage=cache error_type=%s",
            cache_key.rsplit(":", 1)[-1][:16],
            type(exc).__name__,
        )
        return None


_TURN_IDENTITY_FIELDS = ("taskSeq", "proposalId", "requestSeq", "requestToken")
_TURN_STATE_FIELDS = ("held", "delivered", "cancelled", "seenTokens")
_TERMINAL_OUTCOMES = frozenset({"prepared", "applied", "partial", "noop", "rejected"})


def remember_analysis_turn(conversation_key: str, actor: dict | None, record: dict) -> None:
    if not str(conversation_key or "").strip() or not isinstance(record, dict):
        return

    def mutate(current):
        if not isinstance(current, dict) or not current.get("proposalId"):
            return dict(record)
        incoming_proposal = record.get("proposalId")
        incoming_token = record.get("requestToken")
        if incoming_proposal and incoming_proposal != current.get("proposalId"):
            return current
        if incoming_token and current.get("requestToken") and incoming_token != current.get("requestToken"):
            return current
        has_identity = any(record.get(field) not in (None, "") for field in _TURN_IDENTITY_FIELDS)
        if not has_identity and record.get("outcome") in _TERMINAL_OUTCOMES:
            return current
        merged = {**current, **record}
        for field in _TURN_IDENTITY_FIELDS + _TURN_STATE_FIELDS:
            if field not in record and field in current:
                merged[field] = current[field]
        return merged

    update_analysis_turn(conversation_key, actor, mutate)


def begin_analysis_request(conversation_key: str, actor: dict | None, *, token: str, continued: bool, cancelled: bool = False) -> dict | None:
    if not str(conversation_key or "").strip() or not token:
        return None

    def mutate(current):
        current = current if isinstance(current, dict) else {}
        seen = [item for item in (current.get("seenTokens") or []) if isinstance(item, str) and item]
        if current.get("requestToken") == token and current.get("proposalId"):
            if cancelled:
                return {**current, "cancelled": True, "awaiting": False, "held": None}
            return current
        if token in seen:
            return current
        if current.get("requestToken"):
            seen.append(str(current["requestToken"]))
        task_seq = _turn_seq(current, "taskSeq") or 1
        if current and not continued:
            task_seq = _turn_seq(current, "taskSeq") + 1
        elif not current:
            task_seq = 1
        request_seq = _turn_seq(current, "requestSeq") + 1
        record = {
            **current,
            "taskSeq": task_seq,
            "requestSeq": request_seq,
            "requestToken": token,
            "proposalId": uuid4().hex,
            "held": None,
            "delivered": False,
            "cancelled": cancelled,
            "seenTokens": seen[-32:],
        }
        record.pop("grant", None)
        if cancelled or not continued:
            record.pop("openItems", None)
        if cancelled:
            record["awaiting"] = False
            record.pop("openItems", None)
        return record

    return update_analysis_turn(conversation_key, actor, mutate)


def hold_analysis_proposal(conversation_key: str, actor: dict | None, held: dict) -> dict | None:
    def mutate(current):
        if not isinstance(current, dict) or current.get("cancelled") is True or current.get("delivered") is True:
            return current
        if not held.get("proposalId") or held.get("proposalId") != current.get("proposalId"):
            return current
        return {**current, "held": held}

    return update_analysis_turn(conversation_key, actor, mutate)


def claim_analysis_delivery(conversation_key: str, actor: dict | None, proposal_id: str) -> bool:
    if not str(conversation_key or "").strip() or not proposal_id:
        return False
    from django.core.cache import cache

    delivery_key = f"{_turn_cache_key(conversation_key, actor)}:deliver:{proposal_id}"
    try:
        claimed = cache.add(delivery_key, 1, TURN_CACHE_TTL)
    except Exception as exc:
        logger.warning(
            "event=analysis_delivery_claim_failed correlation_id=%s failed_stage=cache error_type=%s",
            delivery_key.rsplit(":", 1)[-1][:16],
            type(exc).__name__,
        )
        return False
    if not claimed:
        return False

    def mutate(current):
        if not isinstance(current, dict) or current.get("cancelled") is True:
            return current
        if current.get("proposalId") and current.get("proposalId") != proposal_id:
            return current
        return {**current, "delivered": True, "held": None}

    updated = update_analysis_turn(conversation_key, actor, mutate)
    return bool(isinstance(updated, dict) and updated.get("delivered") is True and updated.get("proposalId") == proposal_id)


def skip_is_repairable(item) -> bool:
    if not isinstance(item, dict):
        return False
    reason = str(item.get("reason") or "")
    if reason in _REPAIRABLE_SKIP_REASONS:
        return True
    if reason != "screen-item-invalid":
        return False
    detail = str(item.get("detail") or "")
    if detail in _REPAIRABLE_SCREEN_DETAILS:
        return True
    return bool(item.get("field") or item.get("values"))


def repairable_skips(skips) -> list[dict]:
    return [item for item in skips or [] if skip_is_repairable(item)]


def user_param_skips(skips) -> list[dict]:
    return [item for item in skips or [] if isinstance(item, dict) and item.get("reason") in _USER_PARAM_SKIP_REASONS]


def open_item_rows(record) -> list[dict]:
    if not isinstance(record, dict):
        return []
    return [item for item in record.get("openItems") or [] if isinstance(item, dict) and _stable_ident(item)]


def collect_open_items(prior, skips, written, canvas, surface: str, proposal_id: str = "") -> list[dict]:
    """部分交付后仍保留未创建组件的编号、原因和用户已经明确的配置。投递不等于页面已应用。"""
    stored = _canvas_ids(canvas, surface)
    written_ids = {_stable_ident(item) for item in written or [] if isinstance(item, dict) and _stable_ident(item)}
    written_by_id = {_stable_ident(item): dict(item) for item in written or [] if isinstance(item, dict) and _stable_ident(item)}
    previous = {_stable_ident(item): dict(item) for item in open_item_rows(prior)}
    found: dict[str, dict] = {}
    for skip in skips or []:
        if not isinstance(skip, dict):
            continue
        ident = _stable_ident(skip)
        if not ident or ident in stored:
            continue
        row = previous.get(ident, {})
        name = skip.get("name") or row.get("name") or ""
        item = {
            "i": ident,
            "name": name if isinstance(name, str) else "",
            "created": False,
            "reason": skip.get("reason") or row.get("reason") or "",
        }
        for key in ("missing", "field", "values", "detail", "choices"):
            value = skip.get(key) if skip.get(key) not in (None, "", []) else row.get(key)
            if value not in (None, "", []):
                item[key] = value
        if isinstance(row.get("decisions"), dict) and row["decisions"]:
            item["decisions"] = dict(row["decisions"])
        found[ident] = item
    for ident, row in previous.items():
        if ident in stored or ident in found:
            continue
        kept = {**row, "i": ident, "created": False}
        if ident in written_ids:
            kept["awaitingApply"] = True
            if proposal_id:
                kept["proposalId"] = proposal_id
            kept["submitted"] = written_by_id[ident]
        found[ident] = kept
    for item in written or []:
        if not isinstance(item, dict):
            continue
        ident = _stable_ident(item)
        if not ident or ident in stored:
            continue
        row = found.get(ident) or dict(previous.get(ident) or {})
        name = item.get("title") or item.get("name") or row.get("name") or ""
        found[ident] = {
            **row,
            "i": ident,
            "name": name if isinstance(name, str) else row.get("name") or "",
            "created": False,
            "awaitingApply": True,
            "proposalId": proposal_id or row.get("proposalId") or "",
            "submitted": written_by_id[ident],
        }
    return settle_open_items(list(found.values()), canvas, surface, prior)


def _receipt_applied_ids(receipt: dict | None) -> set[str]:
    found = set()
    for item in (receipt or {}).get("appliedIds") or []:
        if isinstance(item, str) and item:
            found.add(item)
        elif isinstance(item, dict):
            for key in ("submittedId", "appliedId"):
                value = item.get(key)
                if isinstance(value, str) and value:
                    found.add(value)
    return found


def _stale_refused_receipt(canvas, prior) -> bool:
    """画布版本、任务或会话已失效的拒绝不能当成可重试拒绝。"""
    if not isinstance(canvas, dict) or not isinstance(prior, dict):
        return False
    receipt = canvas.get("lastWrite") if isinstance(canvas.get("lastWrite"), dict) else None
    if not receipt or receipt.get("outcome") != "refused":
        return False
    if prior.get("sessionEpoch") and canvas.get("sessionEpoch") and canvas.get("sessionEpoch") != prior.get("sessionEpoch"):
        return True
    if isinstance(prior.get("taskSeq"), int) and isinstance(receipt.get("taskSeq"), int) and receipt.get("taskSeq") != prior.get("taskSeq"):
        return True
    delivered_revision = prior.get("baseRevision")
    current_revision = canvas.get("canvasRevision")
    return isinstance(delivered_revision, int) and isinstance(current_revision, int) and current_revision != delivered_revision


def settle_open_items(open_items, canvas, surface: str, prior=None) -> list[dict]:
    """只有当前画布或匹配回执能结束未完成项。无回执时保持等待，不视为完成。"""
    stored = _canvas_ids(canvas, surface)
    receipt = canvas.get("lastWrite") if isinstance(canvas, dict) else None
    receipt = receipt if isinstance(receipt, dict) else None
    outcome = receipt.get("outcome") if receipt else None
    applied = _receipt_applied_ids(receipt)
    stale_refuse = _stale_refused_receipt(canvas, prior if isinstance(prior, dict) else None)
    kept = []
    for item in open_items or []:
        if not isinstance(item, dict):
            continue
        ident = _stable_ident(item)
        if not ident:
            continue
        if ident in stored:
            continue
        row = dict(item)
        proposal_id = str(row.get("proposalId") or "")
        matched = bool(receipt and proposal_id and receipt.get("proposalId") == proposal_id and outcome in _PAGE_RECEIPTS)
        if matched and outcome in {"applied", "noop"} and (not applied or ident in applied):
            continue
        if matched and outcome == "partial" and ident in applied:
            continue
        if matched and outcome == "partial" and applied:
            row["awaitingApply"] = False
        if matched and outcome == "refused" and not stale_refuse:
            row["awaitingApply"] = False
        kept.append(row)
    return kept


_ABANDON_RE = re.compile(r"放弃|不要了|先不做|不用做|不要这个|不要那")
_ALL_OPEN_RE = re.compile(r"全部|所有|两个|二者|两者|都保留|都继续|都修正")
_ABANDON_CLAUSE_RE = re.compile(r"[，,；;。\n]")


def _abandoned_open_ids(utterance: str, open_items) -> set[str]:
    text = analysis_instruction(utterance)
    if not _ABANDON_RE.search(text):
        return set()
    abandoned = set()
    for clause in (piece.strip() for piece in _ABANDON_CLAUSE_RE.split(text) if piece.strip()):
        if not _ABANDON_RE.search(clause):
            continue
        for item in open_items or []:
            if not isinstance(item, dict):
                continue
            name = item.get("name") if isinstance(item.get("name"), str) else ""
            ident = _stable_ident(item)
            if (name and name in clause) or (ident and ident in clause):
                abandoned.add(ident)
    return abandoned


def continuation_create_items(utterance: str, open_items, extra: dict | None = None) -> list[dict]:
    """本轮确认继续的未完成项。点名某一项时不扩大到其他项。选择卡开放已解析的那一张，并重开回执已释放且未上屏的原编号。"""
    rows = [dict(item) for item in open_items or [] if isinstance(item, dict)]
    text = analysis_instruction(utterance)
    abandoned = _abandoned_open_ids(utterance, rows)
    kept = [item for item in rows if _stable_ident(item) not in abandoned]
    resolved = resolve_choice_binding(kept, utterance, extra)
    if resolved is not None:
        if resolved.get("ambiguous") or not resolved.get("widgetId"):
            return []
        chosen = resolved["widgetId"]
        return [item for item in kept if _stable_ident(item) == chosen or item.get("awaitingApply") is False]
    named = [
        item
        for item in kept
        if (isinstance(item.get("name"), str) and item["name"] and item["name"] in text) or (_stable_ident(item) and _stable_ident(item) in text)
    ]
    if named and not _ALL_OPEN_RE.search(text):
        return named
    return kept


def restore_retryable_widgets(proposal, open_items, create_ids, surface: str):
    """续接时把回执已释放、模型这轮没再提交的原编号补回方案。"""
    if not isinstance(proposal, dict) or create_ids is None:
        return proposal
    key = "items" if surface == "screen" else "layout"
    items = [item for item in (proposal.get(key) or []) if isinstance(item, dict)]
    present = {_stable_ident(item) for item in items}
    restored = list(items)
    for row in open_items or []:
        if not isinstance(row, dict):
            continue
        ident = _stable_ident(row)
        submitted = row.get("submitted")
        if ident and ident in create_ids and ident not in present and isinstance(submitted, dict):
            restored.append(dict(submitted))
            present.add(ident)
    if len(restored) == len(items):
        return proposal
    return {**proposal, key: restored}


def drop_abandoned_open_items(utterance: str, open_items) -> list[dict]:
    rows = [dict(item) for item in open_items or [] if isinstance(item, dict)]
    abandoned = _abandoned_open_ids(utterance, rows)
    return [item for item in rows if _stable_ident(item) not in abandoned]


_CHOICE_INDEX = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _pending_choice_options(pending) -> list[dict]:
    if not isinstance(pending, dict):
        return []
    options = []
    for option in pending.get("options") or []:
        if isinstance(option, dict):
            label = str(option.get("label") or option.get("key") or "").strip()
            key = option.get("key") if option.get("key") not in (None, "") else label
            if label:
                options.append({"key": key, "label": label, "value": option.get("value")})
        else:
            label = str(option or "").strip()
            if label:
                options.append({"key": label, "label": label})
    return options


def _choice_index(text: str) -> int | None:
    if re.fullmatch(r"[1-9]\d?", text):
        return int(text)
    matched = re.fullmatch(r"第([一二三四五六七八九十]|\d{1,2})(?:个|项|种)?", text)
    if not matched:
        return None
    token = matched.group(1)
    if token.isdigit():
        return int(token)
    return _CHOICE_INDEX.get(token)


def _selected_choice_option(utterance: str, pending, extra: dict | None = None) -> dict | None:
    options = _pending_choice_options(pending)
    if not options:
        return None
    option_id = ""
    if isinstance(extra, dict):
        raw_id = extra.get("choice_option")
        if raw_id not in (None, ""):
            option_id = str(raw_id)
    if option_id:
        matched = [option for option in options if str(option.get("key")) == option_id]
        return matched[0] if len(matched) == 1 else None
    text = "".join(str(utterance or "").split())
    if not text:
        return None
    labeled = [option for option in options if text == "".join(str(option.get("label") or "").split())]
    if len(labeled) == 1:
        return labeled[0]
    if len(labeled) > 1:
        return None
    index = _choice_index(text)
    if index is not None and 1 <= index <= len(options):
        return options[index - 1]
    return None


def _open_item_choices(item: dict, pending) -> list[dict]:
    choices = [choice for choice in item.get("choices") or [] if isinstance(choice, dict)]
    if choices:
        return choices
    return [
        {"label": option.get("label"), "value": option.get("value") if option.get("value") not in (None, "") else option.get("key")}
        for option in _pending_choice_options(pending)
    ]


def _locate_open_items(rows, utterance: str, pending) -> list[dict]:
    text = analysis_instruction(utterance)
    title = str((pending or {}).get("title") or "") if isinstance(pending, dict) else ""
    locate = f"{text}\n{title}".strip()
    named = [
        item
        for item in rows
        if (isinstance(item.get("name"), str) and item["name"] and item["name"] in locate) or (_stable_ident(item) and _stable_ident(item) in locate)
    ]
    if len(named) == 1:
        return named
    waiting = [item for item in rows if item.get("missing")]
    if not named and len(waiting) == 1:
        return waiting
    if not named and len(rows) == 1:
        return rows
    return []


def resolve_choice_binding(rows, utterance: str, extra: dict | None) -> dict | None:
    """把有效选择卡解析成唯一的组件、参数和选项值。对不上就返回空，不猜测。"""
    from apps.operation_analysis.services.dashboard_proposal_service import _choose_required_options, _match_option_value

    if analysis_reply_state(extra) != "valid":
        return None
    pending = extra.get("pending_question") if isinstance(extra, dict) else None
    selected = _selected_choice_option(utterance, pending, extra)
    if selected is None:
        return {"ambiguous": True}
    targets = _locate_open_items(rows, utterance, pending)
    if len(targets) != 1:
        return {"ambiguous": True}
    target = targets[0]
    missing = [name for name in target.get("missing") or [] if isinstance(name, str) and name]
    question = ""
    if isinstance(pending, dict):
        question = f"{pending.get('title') or ''}\n{pending.get('question') or ''}"
    if len(missing) > 1:
        named_params = [name for name in missing if name in question or name in analysis_instruction(utterance)]
        if len(named_params) != 1:
            return {"ambiguous": True}
        missing = named_params
    if len(missing) != 1:
        return {"ambiguous": True}
    choices = _open_item_choices(target, pending)
    value = None
    if selected.get("value") not in (None, ""):
        value = _match_option_value(selected.get("value"), choices)
        if value in (None, ""):
            value = selected.get("value")
    if value in (None, "") and selected.get("key") not in (None, ""):
        value = _match_option_value(selected.get("key"), choices)
    if value in (None, ""):
        options = _pending_choice_options(pending)
        keys = [str(option.get("key")) for option in options]
        selected_key = str(selected.get("key"))
        if selected_key in keys:
            index = keys.index(selected_key)
            if index < len(choices) and str(choices[index].get("label") or "") == str(selected.get("label") or ""):
                value = choices[index].get("value")
    if value in (None, ""):
        hits, _matched = _choose_required_options(choices, analysis_instruction(utterance), False)
        if len(hits) == 1:
            value = hits[0].get("value")
    if value in (None, "") and selected.get("label"):
        same_label = [choice for choice in choices if str(choice.get("label") or "") == str(selected.get("label") or "")]
        if len(same_label) == 1:
            value = same_label[0].get("value")
    if value in (None, ""):
        return {"ambiguous": True}
    return {"widgetId": _stable_ident(target), "param": missing[0], "value": value, "ambiguous": False}


def _bind_open_item_params(rows, utterance: str, extra: dict | None) -> list[dict]:
    """选项答复只补能定位到的那个待补字段。显示名、卡片标题和复核文案不产生新需求。"""
    resolved = resolve_choice_binding(rows, utterance, extra)
    if not resolved or resolved.get("ambiguous") or not resolved.get("widgetId"):
        return rows
    bound = []
    for item in rows:
        row = dict(item)
        if _stable_ident(row) == resolved["widgetId"]:
            decisions = dict(row.get("decisions") or {})
            decisions[resolved["param"]] = resolved["value"]
            row["decisions"] = decisions
        bound.append(row)
    return bound


def bind_open_item_decisions(open_items, utterance: str, extra: dict | None = None) -> list[dict]:
    """把用户点名的数据源绑到对应未完成组件。数据源编号只从用户原话读取，提问卡标题只用于定位组件。"""
    from apps.operation_analysis.services.dashboard_origin import explicit_source_ids

    rows = [dict(item) for item in open_items or [] if isinstance(item, dict)]
    text = analysis_instruction(utterance)
    title = ""
    pending = extra.get("pending_question") if isinstance(extra, dict) else None
    if isinstance(pending, dict):
        title = str(pending.get("title") or "")
    source_ids = explicit_source_ids(text)
    if len(source_ids) == 1:
        source_id = next(iter(source_ids))
        locate = f"{text}\n{title}".strip()
        named = [item for item in rows if isinstance(item.get("name"), str) and item["name"] and item["name"] in locate]
        targets = named if len(named) == 1 else rows if len(rows) == 1 else []
        if targets:
            target_ids = {_stable_ident(item) for item in targets}
            bound = []
            for item in rows:
                row = dict(item)
                if _stable_ident(row) in target_ids:
                    decisions = dict(row.get("decisions") or {})
                    decisions["dataSource"] = source_id
                    row["decisions"] = decisions
                bound.append(row)
            rows = bound
    return _bind_open_item_params(rows, utterance, extra)


def apply_open_item_param_decisions(proposal: dict | None, open_items, surface: str) -> dict | None:
    """把已确认的待补参数写回对应组件，仍交给现有参数校验。"""
    if not isinstance(proposal, dict):
        return proposal
    key = "items" if surface == "screen" else "layout"
    decisions_by_id = {}
    for item in open_items or []:
        if not isinstance(item, dict):
            continue
        ident = _stable_ident(item)
        decisions = item.get("decisions") if isinstance(item.get("decisions"), dict) else {}
        params = {name: value for name, value in decisions.items() if name != "dataSource" and value not in (None, "")}
        if ident and params:
            decisions_by_id[ident] = params
    if not decisions_by_id:
        return proposal
    written = []
    for item in proposal.get(key) or []:
        if not isinstance(item, dict):
            written.append(item)
            continue
        ident = _stable_ident(item)
        params = decisions_by_id.get(ident)
        if not params:
            written.append(item)
            continue
        next_item = dict(item)
        config = dict(next_item.get("valueConfig") or {}) if isinstance(next_item.get("valueConfig"), dict) else {}
        current = list(config.get("dataSourceParams") or next_item.get("dataSourceParams") or [])
        by_name = {entry.get("name"): dict(entry) for entry in current if isinstance(entry, dict) and entry.get("name")}
        for name, value in params.items():
            entry = by_name.get(name) or {"name": name}
            entry["value"] = value
            by_name[name] = entry
        merged = list(by_name.values())
        if config or next_item.get("valueConfig") is not None or surface != "screen":
            config["dataSourceParams"] = merged
            next_item["valueConfig"] = config
        else:
            next_item["dataSourceParams"] = merged
        written.append(next_item)
    return {**proposal, key: written}


def open_item_source_conflicts(proposal: dict | None, open_items, surface: str) -> list[dict]:
    key = "items" if surface == "screen" else "layout"
    expected = {}
    for item in open_items or []:
        if not isinstance(item, dict):
            continue
        source = (item.get("decisions") or {}).get("dataSource") if isinstance(item.get("decisions"), dict) else None
        ident = _stable_ident(item)
        if ident and source not in (None, ""):
            expected[ident] = source
    conflicts = []
    for item in (proposal or {}).get(key) or []:
        if not isinstance(item, dict):
            continue
        ident = _stable_ident(item)
        wanted = expected.get(ident)
        if wanted in (None, ""):
            continue
        config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
        actual = config.get("dataSource", item.get("dataSource"))
        if actual in (None, ""):
            continue
        if actual != wanted and str(actual) != str(wanted):
            conflicts.append({"i": ident, "field": "dataSource", "reason": "source_mismatch", "values": [wanted]})
    return conflicts


def carry_user_param_skips(held: dict | None, skips, prepared: dict, surface: str) -> list[dict]:
    key = "items" if surface == "screen" else "layout"
    present = {
        str(item.get("id") or item.get("i")) for item in (prepared.get(key) or []) if isinstance(item, dict) and (item.get("id") or item.get("i"))
    }
    incoming = [item for item in skips or [] if isinstance(item, dict)]
    incoming_ids = {str(item.get("i") or item.get("id") or "") for item in incoming}
    carried = []
    for item in (held or {}).get("skips") or []:
        if not isinstance(item, dict):
            continue
        if item.get("reason") not in _USER_PARAM_SKIP_REASONS and not skip_is_repairable(item):
            continue
        ident = str(item.get("i") or item.get("id") or "")
        if ident and ident not in present and ident not in incoming_ids:
            carried.append(item)
    return incoming + carried


def _proposal_items(proposal: dict | None, surface: str) -> list[dict]:
    key = "items" if surface == "screen" else "layout"
    return [item for item in ((proposal or {}).get(key) or []) if isinstance(item, dict)]


def _canvas_ids(canvas: dict | None, surface: str) -> set[str]:
    ids = set()
    rows = []
    if isinstance(canvas, dict):
        rows = canvas.get("items") if surface == "screen" else canvas.get("widgets")
    for item in rows or []:
        if isinstance(item, dict):
            ident = item.get("id") or item.get("i")
            if isinstance(ident, str) and ident:
                ids.add(ident)
    return ids


def _chrome_item(item: dict) -> bool:
    kind = str(item.get("kind") or "")
    chart = str(item.get("chartType") or (item.get("valueConfig") or {}).get("chartType") or "")
    return kind in {"text", "clock", "titleFrame", "decoration", "shape", "title"} or chart in {"text", "title", "clock", "decoration"}


def chrome_only_request(instruction: str, intent: str) -> bool:
    text = analysis_instruction(instruction)
    positive = _positive_clause(text)
    if _CHROME_EDIT_RE.search(positive) or (_CHROME_REQUEST_RE.search(positive) and _KEEP_CONTENT_RE.search(positive)):
        return True
    if intent == "revise" and _CHROME_REQUEST_RE.search(text) and not _DATA_BUILD_RE.search(text):
        return True
    if _CHROME_REQUEST_RE.search(text) and not _DATA_BUILD_RE.search(positive):
        return True
    return False


def data_build_request(instruction: str, intent: str) -> bool:
    """数据搭建看原话，不要求旧分类必须是 build。明确的标题、背景或装饰修改不算数据搭建。"""
    if intent in {"read_only", "catalog", "add_datasource", "unsupported"}:
        return False
    if chrome_only_request(instruction, intent):
        return False
    text = _positive_clause(analysis_instruction(instruction))
    return bool(_DATA_BUILD_RE.search(text) or _DELIVERABLE_RE.search(text))


def delivery_worthwhile(instruction: str, intent: str, proposal: dict | None, surface: str, canvas: dict | None = None) -> bool:
    """数据搭建只剩标题或装饰时不投递。标题类请求和已有组件修改仍可投递。"""
    raw_items = _proposal_items(proposal, surface)
    if any(item.get("removed") is True for item in raw_items):
        return True
    items = [item for item in raw_items if item.get("removed") is not True]
    existing = _canvas_ids(canvas, surface)
    changed_existing = [item for item in items if str(item.get("id") or item.get("i") or "") in existing]
    new_business = [item for item in items if str(item.get("id") or item.get("i") or "") not in existing and not _chrome_item(item)]
    if changed_existing or new_business:
        return True
    extras = proposal or {}
    has_chrome = bool(items) or any(
        key in extras for key in ("viewport", "decorations", "filters", "filterValues", "name", "description", "otherConfig")
    )
    if not has_chrome:
        return False
    if chrome_only_request(instruction, intent):
        return True
    if data_build_request(instruction, intent):
        return False
    return True


def _stable_ident(item: dict | None) -> str:
    if not isinstance(item, dict):
        return ""
    ident = item.get("id") or item.get("i")
    return ident.strip() if isinstance(ident, str) and ident.strip() else ""


def _fresh_ident(taken: set[str]) -> str:
    index = 1
    while f"draft-{index}" in taken:
        index += 1
    ident = f"draft-{index}"
    taken.add(ident)
    return ident


def _stamp_ident(item: dict, ident: str, surface: str) -> None:
    if surface == "screen":
        item["id"] = ident
    else:
        item["i"] = ident


def taken_proposal_idents(canvas: dict | None, held: dict | None, surface: str) -> set[str]:
    taken = _canvas_ids(canvas, surface)
    if isinstance(held, dict):
        for item in _proposal_items(held.get("proposal") if isinstance(held.get("proposal"), dict) else None, surface):
            ident = _stable_ident(item)
            if ident:
                taken.add(ident)
        for item in held.get("skips") or []:
            ident = _stable_ident(item)
            if ident:
                taken.add(ident)
    return taken


def compact_held_identities(held: dict | None, surface: str) -> list[dict]:
    """给模型的精简身份清单：编号、名称和角色，不含暂存配置。"""
    rows = []
    seen = set()
    proposal = held.get("proposal") if isinstance(held, dict) and isinstance(held.get("proposal"), dict) else None
    for item in _proposal_items(proposal, surface):
        ident = _stable_ident(item)
        if not ident or ident in seen:
            continue
        seen.add(ident)
        name = item.get("title") or item.get("name")
        row = {"i": ident, "role": "held"}
        if isinstance(name, str) and name:
            row["name"] = name
        rows.append(row)
    for item in (held or {}).get("skips") or [] if isinstance(held, dict) else []:
        if not isinstance(item, dict):
            continue
        ident = _stable_ident(item)
        reason = str(item.get("reason") or "")
        if reason in _USER_PARAM_SKIP_REASONS:
            role = "param"
        elif reason == "requirement_omission":
            role = "omission"
        elif skip_is_repairable(item):
            role = "repair"
        else:
            continue
        if ident and ident in seen:
            continue
        if ident:
            seen.add(ident)
        row = {"role": role}
        if ident:
            row["i"] = ident
        name = item.get("name")
        if isinstance(name, str) and name:
            row["name"] = name
        rows.append(row)
    return rows


def held_allows_new_idents(held: dict | None) -> bool:
    return any(isinstance(item, dict) and item.get("reason") == "requirement_omission" for item in (held or {}).get("skips") or [])


def unknown_submission_idents(raw_items, known: set[str]) -> list[str]:
    unknown = []
    for item in raw_items or []:
        ident = _stable_ident(item if isinstance(item, dict) else None)
        if ident and ident not in known and ident not in unknown:
            unknown.append(ident)
    return unknown


def duplicate_submission_ident(raw_items) -> str:
    seen = set()
    for item in raw_items or []:
        ident = _stable_ident(item if isinstance(item, dict) else None)
        if not ident:
            continue
        if ident in seen:
            return ident
        seen.add(ident)
    return ""


def stamp_submission_idents(proposal: dict, surface: str, taken: set[str]) -> None:
    key = "items" if surface == "screen" else "layout"
    items = [item for item in proposal.get(key) or [] if isinstance(item, dict)]
    for item in items:
        ident = _stable_ident(item)
        if ident:
            taken.add(ident)
    for item in items:
        if _stable_ident(item):
            continue
        _stamp_ident(item, _fresh_ident(taken), surface)


def submission_identity_mode(held: dict | None, raw_items, surface: str) -> str:
    """首次提交可补号。暂存后只按编号合并；缺号、混用编号或对不上时不替换、不猜测。"""
    legal = _proposal_items(held.get("proposal") if isinstance(held, dict) and isinstance(held.get("proposal"), dict) else None, surface)
    skips = (held or {}).get("skips") or [] if isinstance(held, dict) else []
    pending = repairable_skips(skips) + user_param_skips(skips)
    if not legal and not pending:
        return "fresh"
    incoming = [item for item in raw_items or [] if isinstance(item, dict)]
    idents = [_stable_ident(item) for item in incoming]
    if incoming and all(idents):
        return "merge"
    if incoming and any(idents):
        return "mixed"
    return "unmatched"


def _copy_proposal(proposal: dict, surface: str) -> dict:
    key = "items" if surface == "screen" else "layout"
    copied = dict(proposal)
    copied[key] = [dict(item) for item in proposal.get(key) or [] if isinstance(item, dict)]
    return copied


def merge_held_proposal(held: dict | None, prepared: dict, surface: str) -> dict:
    key = "items" if surface == "screen" else "layout"
    merged = dict(prepared)
    previous = []
    if isinstance(held, dict) and isinstance(held.get("proposal"), dict):
        previous = [item for item in held["proposal"].get(key) or [] if isinstance(item, dict)]
    incoming = [item for item in prepared.get(key) or [] if isinstance(item, dict)]
    by_id = {}
    order = []
    for item in previous + incoming:
        ident = _stable_ident(item)
        if not ident:
            continue
        if ident not in by_id:
            order.append(ident)
        by_id[ident] = item
    merged[key] = [by_id[marker] for marker in order]
    return merged


def reconcile_held_submission(held: dict | None, prepared: dict, skips, surface: str, mode: str) -> tuple[dict, list]:
    if mode in {"unmatched", "mixed"} and isinstance(held, dict) and isinstance(held.get("proposal"), dict):
        return _copy_proposal(held["proposal"], surface), [item for item in held.get("skips") or [] if isinstance(item, dict)]
    if mode == "fresh" or not isinstance(held, dict):
        return prepared, [item for item in skips or [] if isinstance(item, dict)]
    merged = merge_held_proposal(held, prepared, surface)
    identified = [item for item in skips or [] if isinstance(item, dict) and _stable_ident(item)]
    return merged, carry_user_param_skips(held, identified, merged, surface)


def recall_analysis_turn(conversation_key: str, actor: dict | None) -> dict | None:
    if not str(conversation_key or "").strip():
        return None
    from django.core.cache import cache

    try:
        value = cache.get(_turn_cache_key(conversation_key, actor))
    except Exception as exc:
        logger.warning(
            "event=analysis_turn_load_failed correlation_id=%s failed_stage=cache error_type=%s",
            _turn_cache_key(conversation_key, actor).rsplit(":", 1)[-1][:16],
            type(exc).__name__,
        )
        return None
    return value if isinstance(value, dict) else None


def prior_turn_text(record: dict | None, *, canvas: dict | None = None, surface: str | None = None) -> str:
    if not record or (surface and surface != record.get("surface")):
        return ""
    if record.get("targetId") is not None:
        if not canvas or str(canvas.get(f"{surface}Id")) != str(record["targetId"]):
            return ""
    if record.get("outcome") == "prepared":
        receipt = canvas.get("lastWrite") if isinstance(canvas, dict) else None
        outcome = receipt.get("outcome") if isinstance(receipt, dict) else None
        matched = (
            isinstance(receipt, dict) and record.get("proposalId") and receipt.get("proposalId") == record["proposalId"] and outcome in _PAGE_RECEIPTS
        )
        if matched:
            notice = _NOTICES[outcome]
            corrections = receipt.get("corrections") if isinstance(receipt, dict) else None
            sentence = _corrections_sentence(corrections)
            if sentence:
                notice += sentence
            record = {**record, "outcome": outcome, "notice": notice, "pageReceipt": outcome}
            if isinstance(corrections, list) and corrections:
                record["corrections"] = corrections
        else:
            # 没有页面回执时仍是 prepared，不把它当成失败去 retry，也不升级成已写入。
            record = {**record, "pageReceipt": "absent"}
        shown = []
        if isinstance(canvas, dict):
            shown = canvas.get("items") if record.get("surface") == "screen" else canvas.get("widgets")
        record = {
            **record,
            "requirementReview": review_analysis_requirements(
                record.get("instruction") or "",
                grant=record.get("grant") if isinstance(record.get("grant"), dict) else None,
                before=shown or [],
                candidate=shown or [],
                receipt=receipt if matched else None,
                confirm_page=bool(matched),
            ),
        }
    return "上一轮结构化结果：\n" + json.dumps(public_analysis_value(record), ensure_ascii=False)


_DASHBOARD_ID_KEYS = ("dashboard_id", "dashboardId")


def drop_echoed_dashboard_id(proposal: dict, target) -> str | None:
    """当前盘编号写进 proposal 时拿掉。指向另一张盘时保留原值并拒绝。"""
    if not isinstance(proposal, dict) or target in (None, ""):
        return None
    present = [key for key in _DASHBOARD_ID_KEYS if key in proposal]
    if not present:
        return None
    accepted = {"current", str(target), f"dashboard_{target}"}
    for key in present:
        if str(proposal.get(key) if proposal.get(key) is not None else "") not in accepted:
            return "dashboard_target"
    for key in present:
        proposal.pop(key, None)
    return None


def validate_proposal_envelope(proposal: Any, surface: str) -> dict | None:
    """非法顶层键和非法信封在进入 RPC 前拒绝，并指出可改的字段。"""
    if surface not in {"dashboard", "screen"}:
        return _schema_error(["surface"], "只能校验仪表盘或大屏方案。")
    if not isinstance(proposal, dict):
        return _schema_error(["proposal"], "proposal 必须是对象。")
    allowed = DASHBOARD_TOP_LEVEL if surface == "dashboard" else SCREEN_TOP_LEVEL
    illegal = [key for key in proposal.keys() if key not in allowed or key in FORBIDDEN_TOP_LEVEL]
    if surface == "dashboard" and "items" in proposal and "layout" not in proposal:
        illegal.append("items")
    if surface == "screen" and "layout" in proposal and "items" not in proposal:
        illegal.append("layout")
    if proposal.get("schemaVersion") != "1.0":
        illegal.insert(0, "schemaVersion")
    illegal = list(dict.fromkeys(illegal))
    if illegal:
        names = "、".join(illegal)
        if surface == "dashboard":
            hint = (
                f"从 proposal 删除这些字段后再提交：{names}。"
                'schemaVersion 必须是 "1.0"。仪表盘用 layout，不要用 title、panels、row 或 children。'
                "dashboard_id 是工具参数，不要写进 proposal。"
            )
        else:
            hint = f'改这些字段后再提交：{names}。schemaVersion 必须是 "1.0"。大屏组件放在 items，位置用像素。不要写 layout。'
        return _schema_error(illegal, hint)
    items_key = "layout" if surface == "dashboard" else "items"
    raw_items = proposal.get(items_key)
    if items_key in proposal and not isinstance(raw_items, list):
        return _schema_error([items_key], f"{items_key} 必须是数组。")
    if isinstance(raw_items, list):
        for item in raw_items:
            if not isinstance(item, dict):
                return _schema_error([items_key], f"{items_key} 中的组件必须是对象。")
            found = [key for key in _ENVELOPE_ITEM_RE if key in item]
            if "type" in item and (not isinstance(item["type"], str) or item["type"] in ("row", "container")):
                found.append("type")
            if found:
                return _schema_error(
                    found,
                    "不要用 row、children 或 panels 包组件。仪表盘把组件直接放进 layout，大屏放进 items。",
                )
    return None


def _schema_error(fields: list[str], hint: str) -> dict:
    return {
        "ok": False,
        "reason": "schema",
        "action": "retry",
        "fields": fields,
        "pending": [{"fields": fields, "hint": hint}],
        "hint": hint,
    }


def analysis_sampling_plan(model_name: str, vendor_type: str = "") -> tuple[str, float | None]:
    """网关已知会拒绝温度时不改温度。其余工具调用轮次用固定低温。"""
    from apps.opspilot.metis.llm.common.provider_options import _is_fixed_unit_temperature_model

    if _is_fixed_unit_temperature_model(model_name, vendor_type):
        return "unchanged", None
    return "lowered", TOOL_SAMPLING_TEMPERATURE


def is_temperature_rejection(exc: BaseException) -> bool:
    text = str(exc or "").casefold()
    if "temperature" not in text:
        return False
    return any(token in text for token in ("unsupported", "unknown parameter", "not supported", "invalid", "unrecognized", "400"))


async def ainvoke_with_sampling(primary, messages, config, *, fallback, state: dict):
    """先按计划的温度调用。网关拒绝该参数时，不带自定义温度再试一次。"""
    if "fallback_client" in state:
        return await state["fallback_client"].ainvoke(messages, config=config)
    try:
        return await primary.ainvoke(messages, config=config)
    except Exception as exc:
        if state.get("temperature") == "unchanged" or fallback is None or not is_temperature_rejection(exc):
            raise
        state["temperature"] = "unchanged"
        client = fallback() if callable(fallback) else fallback
        state["fallback_client"] = client
        return await client.ainvoke(messages, config=config)


def _entry(reason: str, **extra) -> dict:
    item = {"reason": reason, "action": follow_up_for_reason(reason)}
    item.update(extra)
    return item


def build_turn_record(
    *,
    intent: str,
    surface: str,
    outcome: str,
    review: str = "checked",
    temperature: str | None = None,
    reasons: list | None = None,
    skips: list | None = None,
    fields: list | None = None,
    advisory: list | None = None,
    instruction: str = "",
    awaiting: bool = False,
    focus_ids: list | None = None,
    gaps: list | None = None,
) -> dict:
    entries = []
    for reason in reasons or []:
        if isinstance(reason, dict):
            code = str(reason.get("reason") or "")
            if not code:
                continue
            extra = {key: value for key, value in reason.items() if key not in {"reason", "action"}}
            entries.append(_entry(code, **extra))
        elif reason:
            entries.append(_entry(str(reason)))
    for skip in skips or []:
        if not isinstance(skip, dict):
            continue
        code = str(skip.get("reason") or "")
        if not code:
            continue
        entries.append(
            _entry(
                code,
                **{key: skip.get(key) for key in ("i", "name", "field", "values", "detail", "note", "preset") if skip.get(key) not in (None, "", [])},
            )
        )
    if fields:
        error = next((item for item in entries if item["reason"] == "schema"), None)
        if error is not None:
            error["fields"] = list(fields)
    notices = ["本轮没有改画布。" if outcome == "noted" else _NOTICES[outcome]]
    seen = set()
    for item in entries:
        text = notice_for(item["reason"])
        if text not in seen:
            seen.add(text)
            notices.append(text)
        correction = _correction_sentence(item)
        if correction and correction not in seen:
            seen.add(correction)
            notices.append(correction)
    if review == "unchecked":
        notices.append(_NOTICES["unchecked"])
    elif review == "advisory":
        notices.append(_NOTICES["advisory"])
        quotes = [str(item) for item in advisory or [] if str(item or "").strip()]
        if quotes:
            notices.append("对照提示这些原话片段还没看到对应字段：" + "；".join(quotes) + "。")
    record = {
        "intent": intent if intent in INTENTS else "clarify",
        "surface": surface,
        "outcome": outcome,
        "review": review if review in REVIEW_STATES else "unchecked",
        "entries": entries,
        "notice": "".join(notices),
    }
    if temperature in {"lowered", "unchanged"}:
        record["temperature"] = temperature
    if instruction:
        record["instruction"] = instruction
    if awaiting:
        record["awaiting"] = True
    focus = [item for item in focus_ids or [] if isinstance(item, str) and item]
    if focus:
        record["focusIds"] = focus
    if gaps:
        record["gaps"] = list(gaps)
    return record


def _instruction_chain(prior, resolved: dict) -> list[str]:
    chain = []
    if isinstance(prior, dict):
        for item in list(prior.get("chain") or []) + str(prior.get("instruction") or "").splitlines():
            text = str(item or "").strip()
            if text and text not in chain:
                chain.append(text)
    for item in str(resolved.get("instruction") or "").splitlines() + [resolved.get("delta") or ""]:
        text = str(item or "").strip()
        if text and text not in chain:
            chain.append(text)
    return chain


def analysis_turn_update(
    resolved: dict,
    prior,
    *,
    surface: str,
    temperature: str | None = None,
    outcome: str = "noted",
    reasons: list | None = None,
    fields: list | None = None,
) -> dict | None:
    """按同一次判断更新已有任务记录。没有结束或续接时返回 None，调用方不得改缓存。"""
    if not isinstance(resolved, dict):
        return None
    focus = prior.get("focusIds") if isinstance(prior, dict) else None
    gaps = prior.get("gaps") if isinstance(prior, dict) else None
    if resolved.get("continued"):
        intent = resolved.get("intent") if resolved.get("intent") in WRITE_INTENTS else (prior or {}).get("intent") or "clarify"
        record = build_turn_record(
            intent=intent,
            surface=surface,
            outcome=outcome,
            temperature=temperature,
            reasons=reasons,
            fields=fields,
            instruction=resolved.get("instruction") or "",
            awaiting=True,
            focus_ids=focus,
            gaps=gaps,
        )
        record["chain"] = _instruction_chain(prior, resolved)
        if open_item_rows(prior):
            record["openItems"] = open_item_rows(prior)
        return record
    ended = resolved.get("ended")
    if ended == "switch" and isinstance(prior, dict):
        record = build_turn_record(
            intent=prior.get("intent") if prior.get("intent") in INTENTS else "clarify",
            surface=prior.get("surface") or surface,
            outcome=outcome,
            temperature=temperature,
            reasons=reasons,
            fields=fields,
            instruction=prior.get("instruction") or "",
            awaiting=False,
        )
        record["awaiting"] = False
        return record
    if ended == "cancel":
        record = build_turn_record(
            intent="read_only",
            surface=surface,
            outcome=outcome,
            temperature=temperature,
            reasons=reasons,
            fields=fields,
            instruction=(prior.get("instruction") or "") if isinstance(prior, dict) else "",
        )
        record.update(cancelled=True, held=None, awaiting=False)
        return record
    if ended == "replaced" or resolved.get("intent") in _TASK_END_INTENTS:
        intent = resolved.get("intent") or "clarify"
        if intent in WRITE_INTENTS:
            return build_turn_record(
                intent=intent,
                surface=surface,
                outcome=outcome,
                temperature=temperature,
                reasons=reasons,
                fields=fields,
                instruction=resolved.get("instruction") or "",
                awaiting=True,
            )
        record = build_turn_record(
            intent=intent if intent in INTENTS else "clarify",
            surface=surface,
            outcome=outcome,
            temperature=temperature,
            reasons=reasons,
            fields=fields,
        )
        record["awaiting"] = False
        return record
    if resolved.get("intent") in WRITE_INTENTS:
        record = build_turn_record(
            intent=resolved["intent"],
            surface=surface,
            outcome=outcome,
            temperature=temperature,
            reasons=reasons,
            fields=fields,
            instruction=resolved.get("instruction") or "",
            awaiting=True,
        )
        record["chain"] = _instruction_chain(prior, resolved)
        return record
    if _open_write(prior if isinstance(prior, dict) else None):
        return None
    intent = resolved.get("intent") if resolved.get("intent") in INTENTS else "clarify"
    record = build_turn_record(intent=intent, surface=surface, outcome=outcome, temperature=temperature, reasons=reasons, fields=fields)
    record["awaiting"] = False
    return record


def _step_tools(steps) -> set[str]:
    return {tool for step in steps for tool in (step.tools or [])}


def _capability_tool(screen_canvas: bool) -> str:
    return SCREEN_CAPABILITY_TOOL if screen_canvas else DASHBOARD_CAPABILITY_TOOL


def _write_tools(prepare_tool: str, available_names: set[str], screen_canvas: bool) -> list[str]:
    tools = [prepare_tool]
    capability = _capability_tool(screen_canvas)
    if capability in available_names:
        tools = [capability, *tools]
    if DATASOURCE_CAPABILITY_TOOL in available_names:
        tools = [DATASOURCE_CAPABILITY_TOOL, *tools]
    return tools


def _keep_capability(steps, available_names: set[str], screen_canvas: bool, canvas: bool = True):
    """查阅数据源或来源的步骤只保留数据源能力清单。画布类别在写入步骤按需查阅，并在同请求内复用。"""
    extras = []
    if DATASOURCE_CAPABILITY_TOOL in available_names:
        extras.append(DATASOURCE_CAPABILITY_TOOL)
    if not extras:
        return steps
    kept = []
    for step in steps:
        tools = list(step.tools or [])
        if not _LOOKUP_TOOLS.intersection(tools):
            kept.append(step)
            continue
        missing = [name for name in extras if name not in tools]
        kept.append(step.model_copy(update={"tools": [*missing, *tools]}) if missing else step)
    return kept


def _without_tools(plan, blocked: set[str]):
    steps = []
    for step in plan.steps:
        tools = [tool for tool in step.tools if tool not in blocked]
        if not tools:
            continue
        if tools != list(step.tools):
            steps.append(step.model_copy(update={"tools": tools}))
        else:
            steps.append(step)
    return steps


class ToolExecutionStep:
    def __init__(self, objective: str, tools: list[str]):
        self.objective = objective
        self.tools = tools

    def model_copy(self, update: dict | None = None):
        data = {"objective": self.objective, "tools": list(self.tools)}
        data.update(update or {})
        return ToolExecutionStep(objective=data["objective"], tools=data["tools"])


class ToolExecutionPlan:
    def __init__(self, goal: str = "", steps: list | None = None):
        self.goal = goal
        self.steps = list(steps or [])

    def model_copy(self, update: dict | None = None):
        data = {"goal": self.goal, "steps": list(self.steps)}
        data.update(update or {})
        return ToolExecutionPlan(goal=data["goal"], steps=data["steps"])


_PlanStep = ToolExecutionStep


def gate_analysis_tool_plan(
    plan,
    *,
    message: str,
    available_names: set[str],
    screen_canvas: bool,
    max_steps: int,
    on_canvas: bool = False,
    prior: dict | None = None,
    canvas: dict | None = None,
    surface: str | None = None,
    reply: str = "none",
    restored_instruction: str = "",
    resolved: dict | None = None,
):
    """只收敛运营分析步骤。写权限来自同一份意图判断，未授权时不切换画布。"""
    ToolExecutionStep = _PlanStep

    planned = _step_tools(plan.steps)
    if not available_names & ANALYSIS_TOOLS or (planned - {CHOICE_TOOL} and not planned & ANALYSIS_TOOLS):
        return plan
    if resolved is None:
        resolved = resolve_analysis_turn(
            message,
            on_canvas=on_canvas or screen_canvas,
            prior=prior,
            canvas=canvas,
            surface=surface or ("screen" if screen_canvas else "dashboard"),
            reply=reply,
            restored_instruction=restored_instruction,
        )
    intent = resolved["intent"]
    instruction = resolved["instruction"]
    goal = datasource_task_goal(instruction, on_canvas=on_canvas or screen_canvas)
    if goal == "create_then_canvas" and intent not in WRITE_INTENTS and intent not in {"read_only", "unsupported", "catalog"}:
        intent = "build"
        resolved = {**resolved, "intent": "build"}
    if not planned & ANALYSIS_TOOLS and not resolved["continued"]:
        mixed = available_names - ANALYSIS_TOOLS - {CHOICE_TOOL}
        if intent == "none" or (mixed and not (on_canvas or screen_canvas or _CANVAS_RE.search(instruction))):
            return plan

    def finish(steps):
        return plan.model_copy(update={"steps": steps[:max_steps]})

    if intent not in WRITE_INTENTS:
        canvas_open = on_canvas or screen_canvas
        planned_write = bool(planned & CANVAS_WRITE_TOOLS)
        keep_planned_write = canvas_open and planned_write and intent in {"none", "clarify"} and not is_affirmation(instruction)
        blocked = set() if keep_planned_write else set(CANVAS_WRITE_TOOLS)
        if intent != "add_datasource":
            blocked.add(ORIGIN_TOOL)
        if intent == "unsupported":
            blocked.add(SEARCH_TOOL)
        kept = _without_tools(plan, blocked)
        if intent == "none" and not _DELIVERABLE_RE.search(instruction) and not _CANVAS_RE.search(instruction) and not keep_planned_write:
            return finish(kept)
        if intent == "catalog" and SEARCH_TOOL in available_names and SEARCH_TOOL not in planned:
            kept.insert(0, ToolExecutionStep(objective="检索当前组织可见的数据源目录", tools=[SEARCH_TOOL]))
        if intent == "add_datasource" and DATASOURCE_CAPABILITY_TOOL in available_names:
            kept = _keep_capability(kept, available_names, screen_canvas, canvas=False)
            if DATASOURCE_CAPABILITY_TOOL not in {tool for step in kept for tool in step.tools}:
                kept.insert(0, ToolExecutionStep(objective="查阅数据源某一类必填项和确认规则", tools=[DATASOURCE_CAPABILITY_TOOL]))
        if (
            not keep_planned_write
            and intent in {"clarify", "none"}
            and CHOICE_TOOL in available_names
            and CHOICE_TOOL not in {tool for step in kept for tool in step.tools}
        ):
            kept = kept[: max_steps - 1] + [ToolExecutionStep(objective="问清要改哪一项、改成什么，不要直接写画布", tools=[CHOICE_TOOL])]
        return finish(kept)

    prepare_tool = SCREEN_PREPARE_TOOL if screen_canvas else DASHBOARD_PREPARE_TOOL
    objective = _SCREEN_PREPARE_OBJECTIVE if screen_canvas else _DASHBOARD_PREPARE_OBJECTIVE
    write_tools = _write_tools(prepare_tool, available_names, screen_canvas)
    capability = _capability_tool(screen_canvas)
    if capability in write_tools:
        objective = f"写某一类字段前，步骤摘要里已有的同类能力说明直接复用，没有的类别才调用 {capability}。" + objective
    prepare = ToolExecutionStep(objective=objective, tools=write_tools)
    settled = intent == "revise" and _settled_revise(resolved["delta"] if resolved["continued"] else instruction)
    blocked = set(ANALYSIS_TOOLS | {CHOICE_TOOL}) if settled else set(CANVAS_WRITE_TOOLS)
    if _drop_unsolicited_choice(intent, instruction):
        blocked.add(CHOICE_TOOL)
    if goal != "create_then_canvas":
        from apps.operation_analysis.services.dashboard_proposal_service import utterance_supplies_origin

        if not utterance_supplies_origin(instruction):
            blocked.add(ORIGIN_TOOL)
    kept = _keep_capability(_without_tools(plan, blocked), available_names, screen_canvas)
    if goal == "create_then_canvas" and ORIGIN_TOOL in available_names and ORIGIN_TOOL not in {tool for step in kept for tool in step.tools}:
        kept.insert(0, ToolExecutionStep(objective="核对或新增本轮图表要用的数据源", tools=[ORIGIN_TOOL]))
    choice_kept = CHOICE_TOOL in {tool for step in kept for tool in step.tools}
    write_planned = bool(planned & (CANVAS_WRITE_TOOLS | {SEARCH_TOOL}))
    # 只拦住「还没说清口径的新增」。已经点名的修改仍可带着模型原有的问题进入方案工具。
    wait_for_measure = choice_kept and intent == "build" and not _drop_unsolicited_choice(intent, instruction)
    if prepare_tool in available_names and (
        settled or resolved["continued"] or intent == "redesign" or goal == "create_then_canvas" or (write_planned and not wait_for_measure)
    ):
        kept.append(prepare)
    return finish(kept)


def _analysis_plan_context(config: dict | None, surface: str):
    from apps.opspilot.services.skill_channel_tool_organization import TOOL_ACTOR_KEY
    from apps.opspilot.utils.pending_question import resolve_conversation_key_from_mapping

    configurable = (config or {}).get("configurable") or {}
    if configurable.get(TOOL_ACTOR_KEY):
        return None, None
    identity = configurable.get("caller_identity")
    if not isinstance(identity, dict) or not identity.get("username") or not identity.get("team_id"):
        return None, None
    extra = getattr(configurable.get("graph_request"), "extra_config", None) or configurable.get("extra_config") or {}
    canvas = extra.get(surface + "_canvas") if isinstance(extra, dict) else None
    record = recall_analysis_turn(resolve_conversation_key_from_mapping(configurable), identity)
    return record if isinstance(record, dict) else None, canvas if isinstance(canvas, dict) else None


def _prior_analysis_turn_text(config: dict | None) -> str:
    from apps.opspilot.services.skill_channel_tool_organization import TOOL_ACTOR_KEY
    from apps.opspilot.utils.pending_question import resolve_conversation_key_from_mapping

    configurable = (config or {}).get("configurable") or {}
    if configurable.get(TOOL_ACTOR_KEY):
        return ""
    identity = configurable.get("caller_identity")
    if not isinstance(identity, dict) or not identity.get("username") or not identity.get("team_id"):
        return ""
    record = recall_analysis_turn(resolve_conversation_key_from_mapping(configurable), identity)
    extra = getattr(configurable.get("graph_request"), "extra_config", None) or configurable.get("extra_config") or {}
    for surface in ("screen", "dashboard"):
        canvas = extra.get(surface + "_canvas")
        if isinstance(canvas, dict):
            return prior_turn_text(record, canvas=canvas, surface=surface)
    return prior_turn_text(record)


def _clear_cancelled_origin_task(config: dict | None) -> None:
    from types import SimpleNamespace

    from apps.operation_analysis.services.dashboard_datasource_acquisition import clear_origin_canvas_task
    from apps.opspilot.utils.pending_question import resolve_conversation_key_from_mapping

    configurable = (config or {}).get("configurable") or {}
    identity = configurable.get("caller_identity")
    team_id = identity.get("team_id") if isinstance(identity, dict) else None
    if team_id in (None, ""):
        team_id = identity.get("team") if isinstance(identity, dict) else None
    if not isinstance(identity, dict) or team_id in (None, ""):
        return
    conversation = resolve_conversation_key_from_mapping(configurable)
    actor = SimpleNamespace(
        username=str(identity.get("username") or identity.get("user") or ""),
        domain=str(identity.get("domain") or ""),
    )
    clear_origin_canvas_task(conversation, actor, int(team_id))


def ensure_dashboard_prepare_follows_search(
    plan,
    available_names: set[str],
    *,
    max_steps: int,
    user_message: str = "",
    screen_canvas: bool = False,
    on_canvas: bool = False,
    config: dict | None = None,
):
    """按本轮意图决定要不要在检索后补方案。询问步骤保留。"""
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import resolve_live_analysis_turn
    from apps.opspilot.utils.pending_question import resolve_conversation_key_from_mapping

    before = {tool for step in plan.steps for tool in step.tools}
    screen = screen_canvas or (not on_canvas and ("## 大屏编辑状态" in user_message or "## 大屏组件编号" in user_message))
    surface = "screen" if screen else "dashboard"
    prior, canvas = _analysis_plan_context(config, surface)
    resolved = (
        resolve_live_analysis_turn(config, user_message, prior=prior, canvas=canvas, surface=surface, on_canvas=on_canvas or screen)
        if config is not None
        else None
    )
    fixed = gate_analysis_tool_plan(
        plan,
        message=user_message,
        available_names=available_names,
        screen_canvas=screen,
        on_canvas=on_canvas,
        max_steps=max_steps,
        prior=prior,
        canvas=canvas,
        surface=surface,
        resolved=resolved,
    )
    if config is not None and available_names & ANALYSIS_TOOLS and isinstance(resolved, dict):
        update = analysis_turn_update(resolved, prior, surface=surface)
        store = bool(update) and (
            resolved.get("continued")
            or resolved.get("ended")
            or resolved.get("intent") in WRITE_INTENTS
            or resolved.get("intent") in {"catalog", "unsupported", "add_datasource"}
        )
        if store:
            if isinstance(canvas, dict) and canvas.get(surface + "Id") is not None and resolved.get("ended") != "switch":
                update["targetId"] = str(canvas.get(surface + "Id"))
            elif isinstance(prior, dict) and prior.get("targetId") and resolved.get("continued"):
                update["targetId"] = str(prior.get("targetId"))
            identity = ((config.get("configurable") or {}).get("caller_identity")) or {}
            remember_analysis_turn(resolve_conversation_key_from_mapping(config.get("configurable") or {}), identity, update)
        if resolved.get("ended") == "cancel":
            _clear_cancelled_origin_task(config)
    added = {tool for step in fixed.steps for tool in step.tools} - before
    prepare_tool = next((tool for tool in ("prepare_screen_proposal", "prepare_dashboard_proposal") if tool in added), "")
    if prepare_tool and "search_data_sources" in before:
        logger.debug(
            "event=dashboard_prepare_step_appended search_tool=%s prepare_tool=%s",
            "search_data_sources",
            prepare_tool,
        )
    return fixed
