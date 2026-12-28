"""仪表盘对话意图。规划器和提案服务依据同一句原话区分查询、搭建和编辑。"""

import re

_REMOVE_RE = re.compile(r"删除|去掉|移除")
_PAGE_MARKERS = ("以下是用户当前正在查看的页面快照", "<current_page>", "## 仪表盘编辑状态")


def compact_text(text: str) -> str:
    return re.sub(r"[\s，。！？、,.!；;：:（）()]+", "", str(text or ""))


def user_utterance(message: str) -> str:
    text = str(message or "")
    for marker in _PAGE_MARKERS:
        index = text.find(marker)
        if index >= 0:
            text = text[:index]
    return text.strip()


def is_widget_removal(message: str) -> bool:
    return bool(_REMOVE_RE.search(user_utterance(message)))


_DEFERRED_RE = re.compile(r"字段|筛选|单位|小数|阈值|精度|换算|值映射")
_UNSUPPORTED_RE = re.compile(r"分组|刷新周期|刷新间隔|另存|导出|网络拓扑|关联拓扑|场景组件|仪表盘改名|盘名")
_BUILD_RE = re.compile(r"搭盘|搭一个|搭建|搞一个|帮我.*仪表盘|加一张|加个|再加|新建.*仪表盘|创建.*仪表盘")
_DASHBOARD_CREATE_ACTION_RE = re.compile(r"搭建|创建|新建|新增|增加|生成|制作|配置|搞一个|做一个")
_DASHBOARD_NOUN_RE = re.compile(r"仪表盘|看板|大屏")
_EXTEND_ACTION_RE = re.compile(r"新增|增加|添加|加上|再加|补充")
_ADD_ONE_RE = re.compile(r"加一个")
_WIDGET_NOUN_RE = re.compile(r"图表|组件|卡片")
_IMPLICIT_WIDGET_GOAL_RE = re.compile(
    r"top\s*\d*|趋势|变化|走势|时间序列|分布|占比|比例|构成|明细|列表|清单|详情|" r"排行|排名|榜单|统计|计数|总数|数量|总量|概览|总览|概况|关系|依赖|拓扑",
    re.I,
)
_BUILD_NEGATION_RE = re.compile(r"(?:不想|不要|无需|别).{0,6}(?:搭建|创建|新建|新增|增加|生成|制作|配置)")
_SPLIT_RE = re.compile(r"加一张|加个|再加|搭一个|(?:新建|新增|增加|创建).*仪表盘")
_EDIT_RE = re.compile(r"改成|改为|换成|调成|调整|改名|标题|布局|每行|一行|宽度|高度|并排|挪到|移到|交换|删除|去掉|移除")
_CHART_ALIASES = (
    ("事件时间线", "eventTimeline"),
    ("时间线", "eventTimeline"),
    ("事件表格", "eventTable"),
    ("卡片列表", "cardList"),
    ("节点关系", "nodeGraph"),
    ("关系拓扑", "topologyMap"),
    ("柱状图", "bar"),
    ("柱状", "bar"),
    ("折线图", "line"),
    ("折线", "line"),
    ("饼图", "pie"),
    ("雷达图", "radar"),
    ("雷达", "radar"),
    ("多值", "multiValue"),
    ("单值", "single"),
    ("排行", "topN"),
    ("表格", "table"),
    ("卡片", "cardList"),
)


def _creates_new_dashboard(utterance: str) -> bool:
    """「新增一个……仪表盘」是新建。盘名里的「概览」不算往当前盘追加组件。"""
    if not (_DASHBOARD_CREATE_ACTION_RE.search(utterance) and _DASHBOARD_NOUN_RE.search(utterance)):
        return False
    if _WIDGET_NOUN_RE.search(utterance):
        return False
    return not re.search(r"(?:当前|这个|现有|已有).{0,12}(?:仪表盘|看板|大屏)|(?:仪表盘|看板|大屏)(?:上|里|中)", utterance)


_CATALOG_QUESTION_RE = re.compile(r"(?:有哪些|哪些|列出|罗列|都有什么|有什么|找一下|查一下).{0,40}数据源|" r"(?:能|可以|用于|用来).{0,24}数据源|" r"数据源(?:都)?有哪些(?!字段|参数|指标)")


def is_datasource_catalog_question(message: str) -> bool:
    """问有哪些数据源时只列目录。搭盘、改盘和问某个源的字段都不是目录咨询。"""
    utterance = user_utterance(message)
    if not utterance or classify_dashboard_request(utterance) != "none":
        return False
    if re.search(r"数据源的?(?:字段|参数|指标|返回)", utterance):
        return False
    return bool(_CATALOG_QUESTION_RE.search(utterance))


def classify_dashboard_request(message: str) -> str:
    """按用户这句话决定方案处理类型：revise、build、extend 或不支持的类型。"""
    utterance = user_utterance(message)
    compact = compact_text(utterance)
    if not compact:
        return "none"
    if _creates_new_dashboard(utterance):
        return "build"
    implicit_widget = _WIDGET_NOUN_RE.search(utterance) or _IMPLICIT_WIDGET_GOAL_RE.search(utterance)
    chart_request = bool(_chart_type_from_text(utterance))
    if (_EXTEND_ACTION_RE.search(utterance) or _ADD_ONE_RE.search(utterance)) and (implicit_widget or chart_request):
        return "extend"
    removing = _REMOVE_RE.search(compact)
    editing = bool(_EDIT_RE.search(compact) or removing)
    if removing and _SPLIT_RE.search(utterance):
        return "split"
    if editing and _DEFERRED_RE.search(compact) and not removing:
        return "deferred"
    if editing and _UNSUPPORTED_RE.search(compact):
        return "unsupported"
    if editing:
        return "revise"
    semantic_build = _DASHBOARD_CREATE_ACTION_RE.search(utterance) and _DASHBOARD_NOUN_RE.search(utterance)
    if _BUILD_RE.search(utterance) or (semantic_build and not _BUILD_NEGATION_RE.search(utterance)):
        return "build"
    return "none"


def _chart_type_from_text(text: str) -> str:
    folded = str(text or "").lower()
    for label, chart_type in _CHART_ALIASES:
        if label.lower() in folded:
            return chart_type
    return ""
