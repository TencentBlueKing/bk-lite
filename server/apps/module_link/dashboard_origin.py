"""仪表盘对话中的来源选择。仅匹配调用方提供的候选，不查询或写入产品数据。"""

import re

# 页面时间下拉里的固定预设。value 是分钟。自定义的选项值是 0，真正存盘是起止时间，不能当成可写入的范围。
# 来源：web/src/constants/shared.ts useTimeRangeList，且页面展示标签会丢掉 value 0。
TIME_RANGE_ASK_CHOICES = [
    {"label": "最近15分钟", "value": 15},
    {"label": "最近30分钟", "value": 30},
    {"label": "最近1小时", "value": 60},
    {"label": "最近6小时", "value": 360},
    {"label": "最近12小时", "value": 720},
    {"label": "最近1天", "value": 1440},
    {"label": "最近7天", "value": 10080},
    {"label": "最近30天", "value": 43200},
]

# 页面日期范围预设。存盘是 {rangeType}。custom 还要 startDate 和 endDate，不列进可直接写入的选项。
# 来源：web/src/app/ops-analysis/types/dateRange.ts 与 locales/zh.json dateRange。
DATE_RANGE_ASK_CHOICES = [
    {"label": "今天", "value": {"rangeType": "today"}},
    {"label": "昨天", "value": {"rangeType": "yesterday"}},
    {"label": "本周", "value": {"rangeType": "this_week"}},
    {"label": "上周", "value": {"rangeType": "last_week"}},
    {"label": "本月", "value": {"rangeType": "this_month"}},
    {"label": "上月", "value": {"rangeType": "last_month"}},
    {"label": "最近7天", "value": {"rangeType": "last_7_days"}},
    {"label": "最近30天", "value": {"rangeType": "last_30_days"}},
    {"label": "最近90天", "value": {"rangeType": "last_90_days"}},
]
_EXPLICIT_SOURCE_ID_RE = re.compile(r"(?:数据源|编号|(?<![A-Za-z])id(?![A-Za-z]))\s*[:：]?\s*(\d+)", re.I)
_SQL_MARK_RE = re.compile(r"select\s+.+?\sfrom\s", re.I)
_ORIGIN_LOCATION_RE = re.compile(
    r"https?://|\b\d{1,3}(?:\.\d{1,3}){3}\b|(?<![\w])[\w.-]+:\d{2,5}(?![\w])|[A-Za-z][\w.-]*/[A-Za-z0-9_][\w./-]*",
    re.I,
)
_BARE_PICK_RE = re.compile(r"^(?:[1-9]\d?|第[1-9]\d?个|第[一二三四五六七八九十]个|第一个|第二个|第三个)$")
_ORDINAL_INDEX = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "七": 6, "八": 7, "九": 8, "十": 9}


def _brief_labels(brief: dict) -> list[str]:
    return [str(item).strip() for item in brief.get("namespaces") or [] if str(item).strip()]


def _mentioned_brief_labels(text: str, briefs: list[dict]) -> set[str]:
    found = set()
    for brief in briefs:
        for label in _brief_labels(brief):
            if label and label in text:
                found.add(label)
    return {label for label in found if not any(label != other and label in other for other in found)}


def _unique_briefs(rows: list[dict]) -> list[dict]:
    seen = set()
    unique = []
    for row in rows:
        source_id = row.get("id")
        if source_id in seen:
            continue
        seen.add(source_id)
        unique.append(row)
    unique.sort(key=lambda item: item.get("id") or 0)
    return unique


def _explicit_source_ids(text: str) -> set[int]:
    """「数据源 10」「编号 10」才是点名。原话里的日期和数量不算编号。"""
    return {int(match.group(1)) for match in _EXPLICIT_SOURCE_ID_RE.finditer(str(text or ""))}


def _names_in_text(rows: list[dict], utterance: str) -> list[dict]:
    named = [row for row in rows if str(row.get("name") or "") and str(row["name"]) in utterance]
    return [
        row
        for row in named
        if not any(row is not other and str(row.get("name")) in str(other.get("name")) and str(other.get("name")) in utterance for other in named)
    ]


def utterance_supplies_origin(text: str) -> bool:
    """原话里有网址、IP、主机端口或 SQL。单独的「字母/字母」不是地址，也不算接口。"""
    raw = str(text or "")
    if _SQL_MARK_RE.search(raw):
        return True
    for match in _ORIGIN_LOCATION_RE.finditer(raw):
        token = match.group(0)
        if "/" in token and token.count("/") == 1 and "_" not in token:
            continue
        return True
    return False


def specified_origin_matches(text: str, briefs: list[dict]) -> list[dict] | None:
    """用户原话给出了能定位来源的内容时，返回对上的已有源。没有这种内容时返回 None，表示模糊场景。"""
    utterance = str(text or "")
    rows = [item for item in briefs if isinstance(item, dict) and item.get("id") is not None]
    if not utterance.strip() or not rows:
        return None
    specified = False
    found = []
    apis = []
    for row in rows:
        api = str(row.get("rest_api") or "").strip()
        if api and api in utterance:
            apis.append(row)
    labels = _mentioned_brief_labels(utterance, rows)
    if apis:
        specified = True
        found.extend(row for row in apis if not labels or set(_brief_labels(row)) & labels)
    paths = []
    for row in rows:
        query = str(row.get("query") or "").strip()
        if query.startswith("/") and len(query) > 1 and query in utterance:
            paths.append(row)
    if paths:
        specified = True
        longest = max(len(str(row.get("query") or "").strip()) for row in paths)
        found.extend(row for row in paths if len(str(row.get("query") or "").strip()) == longest)
    sql_hits = []
    if _SQL_MARK_RE.search(utterance):
        specified = True
        folded = " ".join(utterance.split())
        for row in rows:
            stored = " ".join(str(row.get("sql") or row.get("query") or "").split())
            if stored.startswith("/"):
                continue
            if stored and stored in folded:
                sql_hits.append(row)
        found.extend(sql_hits)
    if not sql_hits:
        for row in rows:
            address = str(row.get("address") or "").strip().rstrip("/")
            if address and address in utterance:
                specified = True
                found.append(row)
    index = str(utterance)
    for row in rows:
        stored_index = str(row.get("index") or "").strip()
        if stored_index and stored_index in index and ("查询" in utterance or "{" in utterance):
            specified = True
            found.append(row)
    if not specified:
        names = _names_in_text(rows, utterance)
        if not names:
            return None
        groups: dict[str, list[dict]] = {}
        for row in names:
            groups.setdefault(str(row["name"]), []).append(row)
        if len(groups) > 1 and all(len(group) == 1 for group in groups.values()):
            return None
        found.extend(names)
    return _unique_briefs(found)


def _ordinal_index(text: str) -> int | None:
    compact = "".join(str(text or "").split())
    if not _BARE_PICK_RE.fullmatch(compact):
        return None
    if compact.isdigit():
        return int(compact) - 1
    digits = re.search(r"\d+", compact)
    if digits:
        return int(digits.group(0)) - 1
    for name, index in _ORDINAL_INDEX.items():
        if name in compact:
            return index
    return None


def utterance_selects_source(text: str, candidates: list[dict]) -> dict | None:
    """只有用户这一句对上编号、全名或「第一个」才算选定。"""
    if not candidates:
        return None
    ordinal = _ordinal_index(text)
    if ordinal is not None:
        if 0 <= ordinal < len(candidates):
            return candidates[ordinal]
        return None
    utterance = str(text or "")
    by_name = _names_in_text(candidates, utterance)
    explicit_ids = _explicit_source_ids(utterance)
    by_id = []
    for row in candidates:
        try:
            number = int(row.get("id"))
        except (TypeError, ValueError):
            continue
        if number in explicit_ids:
            by_id.append(row)
    if len(by_name) == 1:
        return by_name[0]
    if len(by_id) == 1 and not by_name:
        return by_id[0]
    if len(by_name) == 1 and len(by_id) == 1 and by_name[0].get("id") == by_id[0].get("id"):
        return by_name[0]
    return None


def origin_decision(context: str, current: str, briefs: list[dict]) -> dict:
    matches = specified_origin_matches(context, briefs)
    if matches is None:
        return {"status": "vague", "matches": [], "selected": None}
    if not matches:
        return {"status": "open", "matches": [], "selected": None}
    selected = utterance_selects_source(current, matches) or utterance_selects_source(context, matches)
    if len(matches) == 1:
        return {"status": "single", "matches": matches, "selected": matches[0]}
    if selected is not None:
        return {"status": "selected", "matches": matches, "selected": selected}
    return {"status": "wait", "matches": matches, "selected": None}



_CONFIRM_RE = re.compile(r"^(确认(保存)?|好的?|可以|同意|保存|是|yes|ok|就按这个|按这个保存)[。.!！]?$", re.I)
_DATASOURCE_OBJECT_RE = re.compile(r"(?:新增|新建|添加|另建|单独建|再建|建一条|建一个).{0,24}(?:数据源|连接)")
_RESTATE_CREATE_RE = re.compile(r"^(?:另建一条|单独建(?:一条)?|单独新建|(?:仍然|还是|仍要|还要)?要?(?:单独|另)?(?:新建|新增|再建)(?:一条)?)[。.!！]?$")


def explicit_create(text: str, state: dict | None = None) -> bool:
    """新增的对象是数据源或连接。上一轮刚请用户再说明一次新建时，短回复也算。"""
    raw = str(text or "")
    if any(phrase in raw for phrase in ("不要新增", "不用新增", "不要新建", "不用新建", "不新建")):
        return False
    if _DATASOURCE_OBJECT_RE.search(raw):
        return True
    if state and state.get("phase") == "disclosed" and _RESTATE_CREATE_RE.fullmatch(raw.strip()):
        return True
    return False


def is_confirm(text: str) -> bool:
    return bool(_CONFIRM_RE.fullmatch(text.strip()))


def is_origin_action(text: str) -> bool:
    return bool(is_confirm(text) or explicit_create(text) or _RESTATE_CREATE_RE.fullmatch(text.strip()))
