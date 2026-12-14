r"""把已声明的参数值填进 PromQL。

记号和组件名称一样，是 ``$key$`` 或 ``$key:type$``。``\$`` 输出字面量 ``$``。
只替换本次请求里已经给出的标量参数。没声明的记号原样留下。空字符串保持空字符串。
反斜杠和双引号按 PromQL 字符串转义，不把点号当成正则转义。
"""

from __future__ import annotations

FILTER_TYPES = {"string", "number", "timeRange", "dateRange"}
SKIP_NAMES = {"query"}


def _is_break(char: str | None) -> bool:
    return char is None or char in "$:\\" or char.isspace()


def _read_token(text: str, start: int) -> tuple[str, int] | None:
    cursor = start + 1
    chars: list[str] = []
    while cursor < len(text) and not _is_break(text[cursor]):
        chars.append(text[cursor])
        cursor += 1
    if not chars:
        return None
    if cursor < len(text) and text[cursor] == ":":
        type_start = cursor + 1
        closing = text.find("$", type_start)
        if closing < 0 or text[type_start:closing] not in FILTER_TYPES:
            return None
        return "".join(chars), closing + 1
    if cursor >= len(text) or text[cursor] != "$":
        return None
    return "".join(chars), cursor + 1


def _scalar(value) -> str | None:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return None


def promql_literal(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "").replace("\r", "")


def substitute_promql(query: str, params: dict | None) -> str:
    values = params or {}
    if not query:
        return query or ""
    parts: list[str] = []
    cursor = 0
    while cursor < len(query):
        if query[cursor] == "\\" and cursor + 1 < len(query) and query[cursor + 1] == "$":
            parts.append("$")
            cursor += 2
            continue
        if query[cursor] != "$":
            parts.append(query[cursor])
            cursor += 1
            continue
        token = _read_token(query, cursor)
        if token is None:
            parts.append("$")
            cursor += 1
            continue
        name, end = token
        scalar = None if name in SKIP_NAMES or name not in values else _scalar(values.get(name))
        parts.append(query[cursor:end] if scalar is None else promql_literal(scalar))
        cursor = end
    return "".join(parts)
