"""技能对话中按用户问题选取可见图表及指标。只处理已清洗的页面数据。"""

import json
import re


def _caption_title(caption: str) -> str:
    return str(caption or "").split("；", 1)[0].strip()


def _normalize_chart_text(value: str) -> str:
    return "".join(str(value or "").split()).lower()


def _is_generic_chart_title(title: str) -> bool:
    text = str(title or "").strip()
    return (not text) or text == "图表" or bool(re.fullmatch(r"(value|series)\d*", text, re.IGNORECASE))


# 标题与问法常共用的主题词；图名级匹配不看图例，避免「CPU 使用时间」命中「资源使用趋势」里的 CPU 使用率。
_CHART_TOPIC_MARKERS = (
    "时间分布",
    "使用时间",
    "iowait",
    "cpu",
    "负载",
    "磁盘",
    "内存",
    "网络",
    "吞吐",
    "错误",
)
# 问法带了更细的度量词时，禁止只靠「磁盘/网络」这种粗主题命中另一类图（使用率 ≠ 吞吐）。
_CHART_QUALIFIERS = (
    "使用率",
    "吞吐",
    "错误",
    "时间分布",
    "使用时间",
    "负载",
)
_QUESTION_TITLE_ALIASES = (
    ("使用时间", "时间分布"),
    ("时间分布", "使用时间"),
)
# 避免 desktop/stop 这类词误伤；「磁盘使用率top」里的 top 仍算排行。
_RANKING_MARKER_RE = re.compile(r"(?:^|[^a-z])top(?:[^a-z]|$)|排行")


def _chart_qualifiers(text: str) -> set[str]:
    found = {item for item in _CHART_QUALIFIERS if item in text}
    if "使用时间" in found:
        found.add("时间分布")
    if "时间分布" in found:
        found.add("使用时间")
    return found


def _qualifiers_conflict(left: str, right: str) -> bool:
    left_quals = _chart_qualifiers(left)
    right_quals = _chart_qualifiers(right)
    return bool(left_quals and right_quals and left_quals.isdisjoint(right_quals))


def has_ranking_marker(text: str) -> bool:
    return bool(_RANKING_MARKER_RE.search(_normalize_chart_text(text)))


def chart_title_matches_question(title: str, question: str) -> bool:
    t = _normalize_chart_text(title)
    q = _normalize_chart_text(question)
    if not t or _is_generic_chart_title(title) or len(q) < 2:
        return False
    if len(t) >= 2 and t in q:
        return True
    core = t.removesuffix("top").removesuffix("趋势")
    if len(core) >= 2 and core in q:
        return True
    if 2 <= len(q) <= 12 and q in t:
        return True
    if any(alias in q and target in t for alias, target in _QUESTION_TITLE_ALIASES):
        return True
    return _matches_topic(t, q, require_qualifier=False)


def _matches_topic(text: str, question: str, *, require_qualifier: bool) -> bool:
    qualifiers = _chart_qualifiers(question)
    if not qualifiers and require_qualifier:
        return False
    if qualifiers and qualifiers.isdisjoint(_chart_qualifiers(text)):
        return False
    return any(marker in text and marker in question for marker in _CHART_TOPIC_MARKERS)


def chart_matches_question(caption: str, question: str) -> bool:
    """综合趋势图允许靠序列说明命中完整度量，排行则必须命中图名。"""
    if chart_title_matches_question(_caption_title(caption), question):
        return True
    q = _normalize_chart_text(question)
    if len(q) < 2 or has_ranking_marker(q):
        return False
    return _matches_topic(_normalize_chart_text(caption), q, require_qualifier=True)


def _visible_chart_captions(snapshot: dict) -> list[str]:
    captions: list[str] = []
    for image in snapshot.get("images") or []:
        caption = str(image.get("caption") or "").strip()
        if caption and not _is_generic_chart_title(_caption_title(caption)):
            captions.append(caption)
    for section in snapshot.get("sections") or []:
        if section.get("id") != "visible-charts":
            continue
        for line in str(section.get("content") or "").splitlines():
            text = line.split(".", 1)[-1].strip() if "." in line[:4] else line.strip()
            if text and not _is_generic_chart_title(_caption_title(text)):
                captions.append(text)
    return captions


def _visible_chart_titles(snapshot: dict) -> list[str]:
    return [_caption_title(caption) for caption in _visible_chart_captions(snapshot)]


def unique_titles(titles: list[str]) -> list[str]:
    unique = {}
    for title in titles:
        key = _normalize_chart_text(title)
        if key:
            unique.setdefault(key, title)
    return list(unique.values())


def _parse_metric_series(content: str) -> list[dict] | None:
    text = str(content or "").strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return None
    return [item for item in data if isinstance(item, dict)]


def _metric_item_matches(item: dict, question: str) -> bool:
    name = str(item.get("name") or "").strip()
    metric = str(item.get("metric") or "").strip()
    group = str(item.get("group") or "").strip()
    if chart_title_matches_question(name, question) or chart_title_matches_question(metric, question):
        return True
    return chart_title_matches_question(group, question) and not _qualifiers_conflict(_normalize_chart_text(name), _normalize_chart_text(question))


def focus_metric_series(question: str, sections: list[dict], value_cap: int) -> tuple[list[dict], list[str]]:
    focused: list[str] = []
    next_sections: list[dict] = []
    for section in sections:
        if section.get("id") != "metric-series":
            next_sections.append(section)
            continue
        items = _parse_metric_series(str(section.get("content") or ""))
        if items is None:
            next_sections.append(section)
            continue
        kept: list[dict] = []
        kept_with_value = 0
        for item in items:
            if kept_with_value >= value_cap or not _metric_item_matches(item, question):
                kept.append({key: value for key, value in item.items() if key != "value"})
                continue
            kept.append(item)
            kept_with_value += 1
            name = str(item.get("name") or item.get("metric") or "").strip()
            if name:
                focused.append(name)
        next_sections.append({**section, "content": json.dumps(kept, ensure_ascii=False, separators=(",", ":"))})
    return next_sections, unique_titles(focused)


def _title_key(caption: str) -> str:
    return _normalize_chart_text(_caption_title(caption))


def focus_charts(question: str, snapshot: dict) -> list[str]:
    """按匹配结果更新当轮快照副本，截图标题优先于列表中的同名说明。"""
    captions = _visible_chart_captions(snapshot)
    matched = unique_titles([_caption_title(caption) for caption in captions if chart_matches_question(caption, question)])
    if not matched:
        return []
    if has_ranking_marker(question):
        matched = [title for title in matched if has_ranking_marker(title)] or matched

    keys = {_normalize_chart_text(title) for title in matched}
    images = [image for image in snapshot["images"] if _title_key(image["caption"]) in keys]
    ordered = {}
    for caption in [*(image["caption"].strip() for image in images), *captions]:
        key = _title_key(caption)
        if key in keys:
            ordered.setdefault(key, caption)
    content = "\n".join(f"{idx}. {caption}" for idx, caption in enumerate(ordered.values(), start=1))
    snapshot["images"] = images
    snapshot["sections"] = [
        {**section, "content": content} if section["id"] == "visible-charts" else section
        for section in snapshot["sections"]
    ]
    return matched
