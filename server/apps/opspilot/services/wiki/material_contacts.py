"""单份资料内复用联系方式提取结果。原始事实仅用于正文补全和构建记录。"""

import re

_CONTACT_LABEL_RE = re.compile(
    r"(?P<label>联系人|联系电话|电话|手机|内线|分机|邮箱|E-?mail|Email)\s*[:：]?\s*"
    r"(?P<value>.+?)"
    r"(?=(?:\s{1,6}(?:联系人|联系电话|电话|手机|内线|分机|邮箱|E-?mail|Email)\s*[:：])|$)",
    re.IGNORECASE,
)
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d{9}(?!\d)|(?<!\d)0\d{2,3}-?\d{7,8}(?!\d)")
_CONTACT_SECTION_TITLE = "## 联系方式"
_CONTACT_TARGET_HINTS = ("联系", "指引", "管理", "安全", "通讯", "值班", "热线")


def _normalize_contact_token(value):
    return re.sub(r"\s+", "", str(value or "").strip().casefold())


def _extract_contact_facts(source_text):
    """从原文抽取联系方式类可核验事实（姓名/电话/内线等）。"""
    text = str(source_text or "")
    facts = {}

    def add_fact(kind, value, *, line=""):
        cleaned = str(value or "").strip().strip("。.;；,，")
        if not cleaned:
            return
        key = (kind, _normalize_contact_token(cleaned))
        if not key[1] or key in facts:
            return
        facts[key] = {"kind": kind, "value": cleaned, "line": (line or "").strip()}

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        for match in _CONTACT_LABEL_RE.finditer(line):
            label = (match.group("label") or "").casefold()
            value = (match.group("value") or "").strip()
            if "联系人" in label:
                # 同行可能还有电话/内线，先取姓名片段
                name = re.split(r"[；;|,，\s]{2,}|\s{2,}|联系电话|电话|内线|分机", value, maxsplit=1)[0].strip()
                add_fact("name", name or value, line=line)
            elif "内线" in label or "分机" in label:
                add_fact("extension", value, line=line)
            elif "邮箱" in label or "mail" in label:
                add_fact("email", value, line=line)
            else:
                add_fact("phone", value, line=line)
        for phone in _PHONE_RE.findall(line):
            add_fact("phone", phone, line=line)
        # 形如：联系人：张三  联系电话：0757-xxx   内线：3013
        if "联系人" in line and ("电话" in line or "内线" in line or "分机" in line):
            add_fact("line", line, line=line)
    return facts


def _target_score(page):
    blob = f"{page.get('title') or ''}\n{page.get('body') or ''}"
    page_type = str(page.get("page_type") or "")
    return 3 * sum(hint in blob for hint in _CONTACT_TARGET_HINTS) + {"source": 1, "concept": 2, "entity": 2}.get(page_type, 0)


def _insert_contact_section(text, section):
    """把联系方式小节插到正文靠前位置，避免仅出现在页末被检索摘录截断。"""
    if not text:
        return section + "\n"
    lines = text.splitlines()
    if lines and lines[0].lstrip().startswith("#"):
        rest = "\n".join(lines[1:]).lstrip("\n")
        if rest:
            return f"{lines[0]}\n\n{section}\n\n{rest}\n"
        return f"{lines[0]}\n\n{section}\n"
    return f"{section}\n\n{text}\n"


class MaterialContacts:
    def __init__(self, source_text):
        self._facts = _extract_contact_facts(source_text)

    def missing_from(self, pages):
        if not self._facts:
            return []
        bodies = "\n".join(str(page.get("body") or "") for page in pages or [] if isinstance(page, dict))
        normalized = _normalize_contact_token(bodies)
        return [fact for (_, token), fact in self._facts.items() if token not in normalized]

    def _fill(self, page):
        missing = self.missing_from([page])
        if not missing:
            return
        body = str(page.get("body") or "").rstrip()
        if _CONTACT_SECTION_TITLE in body:
            # 既有小节按逐条事实补写，保留原来的顺序和行数。
            existing = _normalize_contact_token(body)
            lines = [fact["line"] or fact["value"] for fact in missing]
            additions = [f"- {line}" for line in lines if _normalize_contact_token(line) not in existing]
            if additions:
                page["body"] = "\n".join([body, *additions, ""])
        else:
            # 新建小节时，同一行的姓名、电话等组合事实只展示一次。
            lines = {}
            for fact in missing:
                line = fact["line"] or fact["value"]
                lines.setdefault(_normalize_contact_token(line), f"- {line}")
            section = "\n".join([_CONTACT_SECTION_TITLE, "", *lines.values()])
            page["body"] = _insert_contact_section(body, section)

    def preserve(self, pages):
        """主题页可能进入待审核，所以最佳匹配页和来源页都要保留联系方式。"""
        result = [dict(page) for page in pages or [] if isinstance(page, dict)]
        if result and self._facts:
            targets = [max(result, key=_target_score)]
            for page in result:
                if page.get("page_type") == "source" and page not in targets:
                    targets.append(page)
            for page in targets:
                self._fill(page)
        return result

    def prepare(self, page_data):
        """即将写入的单页独立补全，不修改原始候选。"""
        page = dict(page_data or {})
        self._fill(page)
        return page
