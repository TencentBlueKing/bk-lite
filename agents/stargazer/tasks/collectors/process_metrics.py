"""远程进程采集的匹配、载荷和 Prometheus 输出。

匹配规则与本机 Telegraf procstat 的 pattern 一致：只按命令行做正则。
未命中时匹配数为 0，查找失败单独标记。端口探测在目标机上执行，
默认地址 127.0.0.1 表示目标机回环，而不是采集端。
"""

from __future__ import annotations

import base64
import json
import re
import time
import unicodedata
from functools import lru_cache
from typing import Any, Iterable, Mapping

DEFAULT_PROBE_ADDRESS = "127.0.0.1"
_PROBE_ADDRESS_RE = re.compile(
    r"^(?:" r"(?:(?:25[0-5]|2[0-4]\d|1\d{2}|[1-9]\d?|0)\.){3}(?:25[0-5]|2[0-4]\d|1\d{2}|[1-9]\d?|0)" r"|" r"\[?(?:[0-9a-fA-F:]+)\]?" r")$"
)


def escape_prometheus_label_value(value: Any) -> str:
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def format_prometheus_labels(**labels: Any) -> str:
    return ",".join(f'{key}="{escape_prometheus_label_value(value)}"' for key, value in labels.items() if value is not None)


def normalize_probe_address(value: Any) -> str:
    text = str(value or "").strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1].strip()
    if not text:
        return DEFAULT_PROBE_ADDRESS
    if text in {"0.0.0.0", "::", "[::]"}:
        raise ValueError("probe_address must be 127.0.0.1 or the address the process binds")
    if _PROBE_ADDRESS_RE.fullmatch(text) is None and _PROBE_ADDRESS_RE.fullmatch(f"[{text}]") is None:
        raise ValueError("probe_address is not a valid IP address")
    return text


def parse_ports(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, (list, tuple)):
        items = value
    else:
        items = str(value).split(",")
    ports = []
    for item in items:
        text = str(item).strip()
        if not text:
            continue
        if not text.isdigit() or not (1 <= int(text) <= 65535):
            raise ValueError(f"invalid process probe port: {text}")
        if text not in ports:
            ports.append(text)
    return ports


_POSIX_CLASS_TO_PYTHON = {
    "alnum": "0-9A-Za-z",
    "alpha": "A-Za-z",
    "blank": r" \t",
    "cntrl": r"\x00-\x1f\x7f",
    "digit": "0-9",
    "graph": r"\x21-\x7e",
    "lower": "a-z",
    "print": r"\x20-\x7e",
    "punct": r"!-/:-@\[-`{-~",
    "space": r" \t\n\r\f\v",
    "upper": "A-Z",
    "word": "0-9A-Za-z_",
    "xdigit": "0-9A-Fa-f",
}
_POSIX_WORD_CLASSES = {"alnum", "alpha", "digit", "lower", "upper", "word", "xdigit"}
_POSIX_NONWORD_CLASSES = {"blank", "cntrl", "space"}
_GO_BRACE_LITERAL_RE = re.compile(r"\{(,(\d*)?)?\}")


def _rewrite_posix_classes_for_python(expr: str) -> str:
    out: list[str] = []
    index = 0
    in_class = False
    while index < len(expr):
        char = expr[index]
        if char == "\\" and index + 1 < len(expr):
            out.append(expr[index : index + 2])
            index += 2
            continue
        if char == "[" and not in_class:
            in_class = True
            out.append(char)
            index += 1
            continue
        if char == "]" and in_class:
            in_class = False
            out.append(char)
            index += 1
            continue
        if in_class and expr.startswith("[:", index):
            end = expr.find(":]", index + 2)
            name = expr[index + 2 : end] if end != -1 else ""
            mapped = _POSIX_CLASS_TO_PYTHON.get(name)
            if mapped is None:
                out.append(char)
                index += 1
                continue
            out.append(mapped)
            index = end + 2
            continue
        out.append(char)
        index += 1
    return "".join(out)


def _rewrite_go_brace_literals_for_python(expr: str) -> str:
    # Go 只把 {n} / {n,} / {n,m} 当成数量词；{,3} 这类写法是字面量。
    out: list[str] = []
    index = 0
    in_class = False
    while index < len(expr):
        char = expr[index]
        if char == "\\" and index + 1 < len(expr):
            out.append(expr[index : index + 2])
            index += 2
            continue
        if char == "[" and not in_class:
            in_class = True
        elif char == "]" and in_class:
            in_class = False
        if not in_class and char == "{":
            matched = _GO_BRACE_LITERAL_RE.match(expr, index)
            if matched and not (matched.group(0)[1:2].isdigit()):
                out.append(re.escape(matched.group(0)))
                index = matched.end()
                continue
        out.append(char)
        index += 1
    return "".join(out)


@lru_cache(maxsize=1)
def _unicode_letter_class() -> str:
    chars: list[str] = []
    for code in range(0x110000):
        char = chr(code)
        if not unicodedata.category(char).startswith("L"):
            continue
        if char in "\\]^-":
            chars.append("\\" + char)
        elif code >= 32:
            chars.append(char)
    return "[" + "".join(chars) + "]"


def _rewrite_go_quoted_literals(expr: str) -> str:
    out: list[str] = []
    index = 0
    while index < len(expr):
        if expr.startswith(r"\Q", index):
            end = expr.find(r"\E", index + 2)
            literal = expr[index + 2 :] if end < 0 else expr[index + 2 : end]
            out.append(re.escape(literal))
            index = len(expr) if end < 0 else end + 2
            continue
        out.append(expr[index])
        index += 1
    return "".join(out)


def _rewrite_go_named_groups_and_flags(expr: str) -> str:
    expr = re.sub(r"\(\?<([A-Za-z_][A-Za-z0-9_]*)>", r"(?P<\1>", expr)
    expr = expr.replace("(?U)", "")
    expr = re.sub(r"\(\?([ims]*)U([ims]*)\)", lambda m: f"(?{m.group(1)}{m.group(2)})" if (m.group(1) or m.group(2)) else "", expr)
    expr = expr.replace("(?U:", "(?:")
    return expr


def rewrite_go_pattern_for_python(pattern: str) -> str:
    text = _rewrite_go_quoted_literals(pattern)
    text = _rewrite_go_named_groups_and_flags(text)
    text = text.replace(r"\p{L}", _unicode_letter_class()).replace(r"\pL", _unicode_letter_class())
    text = _rewrite_posix_classes_for_python(text)
    text = _rewrite_go_brace_literals_for_python(text)
    out: list[str] = []
    index = 0
    in_class = False
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            escape = text[index + 1]
            if not in_class and escape == "z":
                out.append(r"\Z")
            else:
                out.append(char)
                out.append(escape)
            index += 2
            continue
        if char == "[" and not in_class:
            in_class = True
        elif char == "]" and in_class:
            in_class = False
        out.append(char)
        index += 1
    return "".join(out)


def compile_process_pattern(pattern: Any) -> re.Pattern[str]:
    expr = str(pattern or "").strip()
    if not expr:
        raise ValueError("process match pattern is required")
    try:
        return re.compile(rewrite_go_pattern_for_python(expr), re.ASCII)
    except re.error as error:
        raise ValueError(f"invalid process match pattern: {error}") from error


_ERE_SPECIAL = set(".[()*+?{|^$\\")
_ERE_OUTER_ESCAPES = {
    "d": "[0-9]",
    "D": "[^0-9]",
    "w": "[[:alnum:]_]",
    "W": "[^[:alnum:]_]",
    "s": "[[:space:]]",
    "S": "[^[:space:]]",
    "A": "^",
    "Z": "$",
}
_ERE_CLASS_ESCAPES = {"d": "0-9", "w": "[:alnum:]_", "s": "[:space:]"}
_LITERAL_ESCAPES = {"t": "\t", "n": "\n", "r": "\r", "f": "\f", "v": "\v"}
_LEADING_FLAGS_RE = re.compile(r"\(\?([a-zA-Z]+)\)")
_QUANTIFIER_RE = re.compile(r"\{(\d*)(,(\d*))?\}")


def _unsupported(construct: str) -> ValueError:
    return ValueError(f"remote Linux match rule does not support {construct}")


def _read_ere_class_atom(text: str, index: int) -> tuple[str, int, str | None]:
    """读取字符集里的一个字符。返回 (字符, 下一位置, 若是 \\d 这类集合则给出展开文本)。"""
    if index >= len(text):
        raise ValueError("invalid process match pattern: unterminated character set")
    char = text[index]
    if char != "\\":
        return char, index + 1, None
    escape = text[index + 1 : index + 2]
    if not escape:
        raise ValueError("invalid process match pattern: unterminated character set")
    if escape in _ERE_CLASS_ESCAPES:
        return "", index + 2, _ERE_CLASS_ESCAPES[escape]
    if escape.isalnum() and escape not in _LITERAL_ESCAPES:
        raise _unsupported(f"\\{escape} in a character set")
    return _LITERAL_ESCAPES.get(escape, escape), index + 2, None


def _translate_ere_class(text: str, start: int) -> tuple[str, int]:
    index = start + 1
    negate = text.startswith("^", index)
    if negate:
        index += 1
    items: list[str] = []
    specials = {"]": False, "^": False, "[": False, "{": False, "-": False}
    first = True
    while index < len(text):
        char = text[index]
        if char == "]" and not first:
            break
        first = False
        if char == "[" and text[index + 1 : index + 2] == ":":
            end = text.find(":]", index + 2)
            name = text[index + 2 : end] if end != -1 else ""
            if end == -1 or name not in _POSIX_CLASS_TO_PYTHON:
                raise _unsupported("nested [: :] sets")
            items.append(f"[:{name}:]")
            index = end + 2
            continue
        if char == "[" and text[index + 1 : index + 2] in {".", "="}:
            raise _unsupported("nested [: :] sets")
        atom, next_index, expanded = _read_ere_class_atom(text, index)
        if expanded is not None:
            items.append(expanded)
            index = next_index
            continue
        if next_index + 1 < len(text) and text[next_index] == "-" and text[next_index + 1] != "]":
            high, high_index, high_expanded = _read_ere_class_atom(text, next_index + 1)
            # 连字符可以作为范围端点；] ^ [ { 放进范围会改变字符集含义。
            if high_expanded is not None or atom in "]^{[}" or high in "]^{[}":
                raise _unsupported("this character range")
            items.append(f"{atom}-{high}")
            index = high_index
            continue
        index = next_index
        char = atom
        if char in specials:
            specials[char] = True
        else:
            items.append(char)
    if index >= len(text):
        raise ValueError("invalid process match pattern: unterminated character set")
    if specials["^"] and not any(specials[key] for key in "][{-") and not items and not negate:
        return "\\^", index + 1
    # 字面 ^ 不能放在字符集开头，否则会变成取反。放到末尾仍表示字面 ^。
    body = ("]" if specials["]"] else "") + "".join(items)
    body += ("[" if specials["["] else "") + ("{" if specials["{"] else "") + ("-" if specials["-"] else "")
    body += "^" if specials["^"] else ""
    return "[" + ("^" if negate else "") + body + "]", index + 1


def _consume_ere_flags(text: str) -> tuple[str, bool, bool, bool]:
    nocase = False
    dotall = False
    multiline = False
    flags = _LEADING_FLAGS_RE.match(text)
    while flags:
        for flag in flags.group(1):
            if flag == "i":
                nocase = True
            elif flag == "s":
                dotall = True
            elif flag == "m":
                multiline = True
            elif flag not in "au":
                raise _unsupported(f"(?{flags.group(1)})")
        text = text[flags.end() :]
        flags = _LEADING_FLAGS_RE.match(text)
    return text, nocase, dotall, multiline


_ERE_WORD = "[:alnum:]_"
_ERE_WORD_CHAR = f"[{_ERE_WORD}]"
_ERE_NONWORD_CHAR = f"[^{_ERE_WORD}]"
_ERE_NONWORD_NOT_NL = f"[^{_ERE_WORD}\n]"
_ERE_NEVER = "a^"


def _ascii_word_char(char: str) -> bool:
    # 本机 Telegraf 使用 Go 正则，单词字符只含 ASCII 字母、数字和下划线。
    return bool(char) and char.isascii() and (char.isalnum() or char == "_")


_ASCII_WORD_CODES = {ord(char) for char in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_"}
_ASCII_SPACE_CODES = {ord(char) for char in " \t\n\r\f\v"}
_NON_ASCII_NONWORD = 128


def _class_close_from_open(text: str, start: int) -> int | None:
    index = start + 1
    if index < len(text) and text[index] == "^":
        index += 1
    first = True
    while index < len(text):
        char = text[index]
        if char == "]" and not first:
            return index
        first = False
        if char == "\\" and index + 1 < len(text):
            index += 2
            continue
        index += 1
    return None


def _class_open_ending_at(text: str, close_index: int) -> int | None:
    index = 0
    while index <= close_index:
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == "[":
            close = _class_close_from_open(text, index)
            if close == close_index:
                return index
            if close is None:
                return None
            index = close + 1
            continue
        index += 1
    return None


def _add_class_code(members: set[int], char: str) -> None:
    code = ord(char)
    members.add(code if code < 128 else _NON_ASCII_NONWORD)


def _posix_class_codes(name: str) -> set[int]:
    mapped = _POSIX_CLASS_TO_PYTHON[name]
    codes: set[int] = set()
    index = 0
    while index < len(mapped):
        if mapped[index] == "\\" and index + 1 < len(mapped):
            escape = mapped[index + 1]
            if escape == "x" and index + 3 < len(mapped):
                codes.add(int(mapped[index + 2 : index + 4], 16))
                index += 4
                continue
            if escape in {"t", "n", "r", "f", "v"}:
                codes.add({"t": 9, "n": 10, "r": 13, "f": 12, "v": 11}[escape])
                index += 2
                continue
            codes.add(ord(escape))
            index += 2
            continue
        if index + 2 < len(mapped) and mapped[index + 1] == "-" and mapped[index + 2] != "\\":
            start = ord(mapped[index])
            end = ord(mapped[index + 2])
            codes.update(range(start, end + 1))
            index += 3
            continue
        codes.add(ord(mapped[index]))
        index += 1
    return {code for code in codes if code < 128}


def _class_escape_codes(escape: str) -> set[int] | None:
    if escape == "d":
        return set(range(ord("0"), ord("9") + 1))
    if escape == "w":
        return set(_ASCII_WORD_CODES)
    if escape == "s":
        return set(_ASCII_SPACE_CODES)
    if escape in _LITERAL_ESCAPES:
        codes: set[int] = set()
        _add_class_code(codes, _LITERAL_ESCAPES[escape])
        return codes
    if escape.isalnum():
        return None
    codes = set()
    _add_class_code(codes, escape)
    return codes


def _ere_class_members(text: str, start: int) -> set[int] | None:
    if start >= len(text) or text[start] != "[":
        return None
    index = start + 1
    negate = text.startswith("^", index)
    if negate:
        index += 1
    members: set[int] = set()
    first = True
    while index < len(text):
        char = text[index]
        if char == "]" and not first:
            break
        first = False
        if char == "[" and text[index + 1 : index + 2] == ":":
            end = text.find(":]", index + 2)
            name = text[index + 2 : end] if end != -1 else ""
            if end == -1 or name not in _POSIX_CLASS_TO_PYTHON:
                return None
            members.update(_posix_class_codes(name))
            index = end + 2
            first = False
            continue
        if char == "[" and text[index + 1 : index + 2] in {".", "="}:
            return None
        if char == "\\" and index + 1 < len(text):
            codes = _class_escape_codes(text[index + 1])
            if codes is None:
                return None
            next_index = index + 2
        else:
            codes = set()
            _add_class_code(codes, char)
            next_index = index + 1
        if next_index + 1 < len(text) and text[next_index] == "-" and text[next_index + 1] != "]":
            high_index = next_index + 1
            if text[high_index] == "\\" and high_index + 1 < len(text):
                high_codes = _class_escape_codes(text[high_index + 1])
                if high_codes is None or len(high_codes) != 1:
                    return None
                high = next(iter(high_codes))
                after_high = high_index + 2
            else:
                high_codes = set()
                _add_class_code(high_codes, text[high_index])
                high = next(iter(high_codes))
                after_high = high_index + 1
            low = next(iter(codes)) if len(codes) == 1 else None
            if low is None or low >= 128 or high >= 128 or low > high:
                return None
            members.update(range(low, high + 1))
            index = after_high
            continue
        members.update(codes)
        index = next_index
    else:
        return None
    return (set(range(128)) | {_NON_ASCII_NONWORD}) - members if negate else members


def _classify_ere_class(text: str, start: int) -> str:
    """字符类若只匹配单词或只匹配非单词，边界可以按该类判断。"""
    matched = _ere_class_members(text, start)
    if not matched:
        return "unknown"
    flags = {_ascii_word_char(chr(code)) if code < 128 else False for code in matched}
    if flags == {True}:
        return "word"
    if flags == {False}:
        return "nonword"
    return "unknown"


def _codes_to_ere_class(codes: set[int]) -> str:
    ascii_codes = {code for code in codes if code < 128}
    if ascii_codes == {code for code in range(128) if not _ascii_word_char(chr(code))}:
        return _ERE_NONWORD_CHAR
    if ascii_codes == set(_ASCII_WORD_CODES):
        return _ERE_WORD_CHAR
    chars = []
    for code in sorted(ascii_codes):
        char = chr(code)
        if char in "\\]-^":
            chars.append("\\" + char)
        elif code >= 32:
            chars.append(char)
    return f"[{''.join(chars)}]" if chars else _ERE_NEVER


def _mixed_class_boundary(text: str, slash_index: int, kind: str, out: list[str]) -> str | None:
    if slash_index + 2 < len(text) or not out:
        return None
    close_index = slash_index - 1
    if close_index < 0 or text[close_index] != "]":
        return None
    open_index = _class_open_ending_at(text, close_index)
    members = _ere_class_members(text, open_index) if open_index is not None else None
    if not members:
        return None
    word = {code for code in members if code < 128 and _ascii_word_char(chr(code))}
    nonword = {code for code in members if code >= 128 or not _ascii_word_char(chr(code))}
    if not word or not nonword:
        return None
    word_class = _codes_to_ere_class(word)
    nonword_class = _codes_to_ere_class(nonword)
    if kind == "b":
        replacement = f"({word_class}({_ERE_NONWORD_CHAR}|$)|{nonword_class}{_ERE_WORD_CHAR})"
    else:
        replacement = f"({word_class}{_ERE_WORD_CHAR}|{nonword_class}({_ERE_NONWORD_CHAR}|$))"
    out[-1] = replacement
    return ""


def _classify_ere_escape(escape: str, *, previous: bool) -> str:
    if escape in {"w", "d"}:
        return "word"
    if escape in {"W", "D", "s", "S"}:
        return "nonword"
    if previous:
        if escape == "A":
            return "anchor"
        if escape == "Z":
            return "end"
    elif escape in {"A", "Z"}:
        return "end" if escape == "Z" else "anchor"
    if escape in _LITERAL_ESCAPES:
        lit = _LITERAL_ESCAPES[escape]
        return "word" if _ascii_word_char(lit) else "nonword"
    if previous:
        if escape in _ERE_SPECIAL or not escape.isalnum():
            return "word" if _ascii_word_char(escape) else "nonword"
        return "unknown"
    if escape in _ERE_SPECIAL or (escape and not escape.isalnum()):
        return "word" if _ascii_word_char(escape) else "nonword"
    return "unknown"


def _classify_ere_prev(text: str, index: int) -> str:
    if index < 0:
        return "patstart"
    char = text[index]
    if char == "]":
        open_index = _class_open_ending_at(text, index)
        if open_index is not None:
            return _classify_ere_class(text, open_index)
    if index >= 1 and text[index - 1] == "\\":
        return _classify_ere_escape(char, previous=True)
    if char == "^":
        return "anchor"
    if char in "(|":
        return "altstart"
    if char in "$)":
        return "end"
    if char in ".[*+?{":
        return "unknown"
    return "word" if _ascii_word_char(char) else "nonword"


def _classify_ere_next(text: str, index: int) -> str:
    if index >= len(text):
        return "end"
    char = text[index]
    if char == "[":
        return _classify_ere_class(text, index)
    if char == "\\":
        return _classify_ere_escape(text[index + 1 : index + 2], previous=False)
    if char in "$)|":
        return "end"
    if char in ".^(*+?{":
        return "unknown"
    return "word" if _ascii_word_char(char) else "nonword"


def _classify_ere_side(text: str, index: int, *, previous: bool) -> str:
    """判断 ``\\b`` / ``\\B`` 一侧是单词、非单词，还是无法静态判断。"""
    if previous:
        return _classify_ere_prev(text, index)
    return _classify_ere_next(text, index)


def _side_is_word(kind: str) -> bool | None:
    if kind in {"word"}:
        return True
    if kind in {"nonword", "patstart", "altstart", "anchor", "end"}:
        return False
    return None


def _constrain_dot_for_boundary(kind: str, other_is_word: bool) -> str:
    # `.` 不能吃换行；再按边界要求收成单词或非单词。
    want_word = other_is_word if kind == "B" else (not other_is_word)
    return _ERE_WORD_CHAR if want_word else _ERE_NONWORD_NOT_NL


def _group_content_start(text: str, index: int) -> int | None:
    """返回分组内容起点；无法识别的 (?...) 返回 None。"""
    if index >= len(text) or text[index] != "(":
        return None
    if text.startswith("(?:", index):
        return index + 3
    if text.startswith("(?P<", index):
        end = text.find(">", index + 4)
        if end < 0:
            raise ValueError("invalid process match pattern: unterminated named group")
        return end + 1
    if text.startswith("(?", index):
        return None
    return index + 1


def _boundary_lookahead_index(text: str, index: int) -> int:
    """跳过不消耗字符的分组标记，看到边界真正面对的下一项。"""
    while index < len(text):
        if text[index] == ")":
            index += 1
            continue
        opener_end = _group_content_start(text, index)
        if opener_end is not None:
            index = opener_end
            continue
        break
    return index


def _scan_regex(text: str, stop: int) -> list[tuple[str, int]]:
    """扫到 stop（含）之前的结构标记，返回 (kind, index)。kind 为 class/escape/open/close/pipe/char。"""
    marks: list[tuple[str, int]] = []
    index = 0
    in_class = False
    while index < stop:
        char = text[index]
        if in_class:
            if char == "\\" and index + 1 < stop:
                marks.append(("escape", index))
                index += 2
                continue
            if char == "]":
                in_class = False
            marks.append(("char", index))
            index += 1
            continue
        if char == "\\":
            marks.append(("escape", index))
            index += 2
            continue
        if char == "[":
            in_class = True
            marks.append(("char", index))
            index += 1
            continue
        if char == "(":
            marks.append(("open", index))
            index += 1
            continue
        if char == ")":
            marks.append(("close", index))
            index += 1
            continue
        if char == "|":
            marks.append(("pipe", index))
            index += 1
            continue
        marks.append(("char", index))
        index += 1
    return marks


def _matching_open_paren(text: str, close_index: int) -> int | None:
    stack: list[int] = []
    for kind, index in _scan_regex(text, close_index + 1):
        if kind == "open":
            stack.append(index)
        elif kind == "close":
            if not stack:
                return None
            open_index = stack.pop()
            if index == close_index:
                return open_index
    return None


def _split_top_level_alts(text: str, start: int, end: int) -> list[tuple[int, int]]:
    alts: list[tuple[int, int]] = []
    depth = 0
    alt_start = start
    in_class = False
    index = start
    while index < end:
        char = text[index]
        if in_class:
            if char == "\\" and index + 1 < end:
                index += 2
                continue
            if char == "]":
                in_class = False
            index += 1
            continue
        if char == "\\":
            index += 2
            continue
        if char == "[":
            in_class = True
            index += 1
            continue
        if char == "(":
            depth += 1
            index += 1
            continue
        if char == ")":
            depth = max(0, depth - 1)
            index += 1
            continue
        if char == "|" and depth == 0:
            alts.append((alt_start, index))
            alt_start = index + 1
            index += 1
            continue
        index += 1
    alts.append((alt_start, end))
    return alts


def _classify_group_before_close(text: str, close_index: int) -> str:
    """分组结束处，各分支最后一个消耗字符必须同属单词或非单词。"""
    open_index = _matching_open_paren(text, close_index)
    if open_index is None:
        return "unknown"
    content_start = _group_content_start(text, open_index)
    if content_start is None or content_start > close_index:
        return "unknown"
    kinds: set[str] = set()
    for alt_start, alt_end in _split_top_level_alts(text, content_start, close_index):
        kinds.add(_classify_alt_last(text, alt_start, alt_end))
    if kinds == {"word"}:
        return "word"
    if kinds <= {"nonword", "altstart"} and "nonword" in kinds:
        return "nonword"
    if kinds == {"altstart"}:
        return "altstart"
    return "unknown"


def _classify_alt_last(text: str, start: int, end: int) -> str:
    if start >= end:
        return "altstart"
    index = end - 1
    if text[index] == "+":
        index -= 1
        if index < start:
            return "unknown"
    elif text[index] in "*?" or text[index] == "}":
        return "unknown"
    if text[index] == ")":
        return _classify_group_before_close(text, index)
    if text[index] == ".":
        return "unknown"
    if text[index] == "]" and not (index > start and text[index - 1] == "\\"):
        open_index = _class_open_ending_at(text, index)
        if open_index is None:
            return "unknown"
        kind = _classify_ere_class(text, open_index)
        return kind if kind in {"word", "nonword"} else "unknown"
    kind = _classify_ere_side(text, index, previous=True)
    if kind in {"word", "nonword"}:
        return kind
    return "unknown"


def _boundary_prev_kind(text: str, slash_index: int) -> str:
    """边界左侧：跳过紧挨着的分组开闭标记，再判断最后一个消耗字符。"""
    index = slash_index - 1
    while index >= 0:
        if text[index] == ")":
            return _classify_group_before_close(text, index)
        if index >= 2 and text[index - 2 : index + 1] == "(?:":
            index -= 3
            continue
        if text[index] == ">":
            open_at = text.rfind("(?P<", 0, index)
            if open_at >= 0 and text.find(">", open_at + 4) == index and text.find(")", open_at, index) < 0:
                index = open_at - 1
                continue
        break
    if index >= 0 and text[index] == "+":
        index -= 1
    return _classify_ere_side(text, index, previous=True)


def _boundary_next_kind(text: str, slash_index: int) -> str:
    """边界右侧：模式结束、`$`、单词、非单词或未知。"""
    index = _boundary_lookahead_index(text, slash_index + 2)
    if index >= len(text) or text[index] == "|":
        return "patend"
    if text[index] == "$" or text.startswith("\\Z", index) or text.startswith("\\z", index):
        return "endanchor"
    return _classify_ere_side(text, index, previous=False)


def _standalone_nonboundary() -> str:
    # Go 的 \\B 匹配空串；也匹配开头/结尾非单词，或相邻同类字符。
    return f"(^$|^{_ERE_NONWORD_CHAR}|{_ERE_NONWORD_CHAR}$|" f"{_ERE_NONWORD_CHAR}{_ERE_NONWORD_CHAR}|{_ERE_WORD_CHAR}{_ERE_WORD_CHAR})"


def _standalone_nonboundary_then_any() -> str:
    # \\B.+ ：开头非单词，或存在相邻同类字符。
    return f"(^{_ERE_NONWORD_NOT_NL}.*|.*{_ERE_WORD_CHAR}{_ERE_WORD_CHAR}.*|.*{_ERE_NONWORD_NOT_NL}{_ERE_NONWORD_NOT_NL}.*)"


def _group_close_index(text: str, open_index: int) -> int | None:
    depth = 0
    in_class = False
    index = open_index
    while index < len(text):
        char = text[index]
        if in_class:
            if char == "\\" and index + 1 < len(text):
                index += 2
                continue
            if char == "]":
                in_class = False
            index += 1
            continue
        if char == "\\":
            index += 2
            continue
        if char == "[":
            in_class = True
            index += 1
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return None


def _atom_can_match_empty(text: str, start: int, end: int) -> bool:
    if start >= end:
        return True
    index = start
    while index < end:
        char = text[index]
        if char == "\\":
            index += 2
            if index < end and text[index] in "*?":
                index += 1
                continue
            if index < end and text[index] == "+":
                return False
            continue
        if char == "[":
            close = _class_close_from_open(text, index)
            if close is None or close >= end:
                return False
            index = close + 1
            if index < end and text[index] in "*?":
                index += 1
                continue
            if index < end and text[index] == "+":
                return False
            return False
        if char == "(":
            close = _group_close_index(text, index)
            if close is None or close >= end:
                return False
            content_start = _group_content_start(text, index)
            if content_start is None:
                return False
            group_empty = any(
                _atom_can_match_empty(text, alt_start, alt_end) for alt_start, alt_end in _split_top_level_alts(text, content_start, close)
            )
            index = close + 1
            if index < end and text[index] in "*?":
                index += 1
                continue
            if not group_empty:
                if index < end and text[index] == "+":
                    return False
                return False
            continue
        if char in "*?":
            index += 1
            continue
        if char in "+.^$":
            return False
        index += 1
        if index < end and text[index] in "*?":
            index += 1
            continue
        return False
    return True


def _trailing_empty_capable_boundary(text: str, slash_index: int, kind: str) -> str | None:
    rest = text[slash_index + 2 :]
    if rest[:1] == "(":
        close = _group_close_index(text, slash_index + 2)
        if close == len(text) - 1 and _atom_can_match_empty(text, slash_index + 2, close + 1):
            return _ERE_WORD_CHAR if kind == "b" else _standalone_nonboundary()
    prev = slash_index - 1
    if prev >= 0 and text[prev] in "*?" and slash_index + 2 >= len(text):
        return _ERE_WORD_CHAR if kind == "b" else _standalone_nonboundary()
    if prev >= 0 and text[prev] == ")" and slash_index + 2 >= len(text):
        open_index = _matching_open_paren(text, prev)
        if open_index is not None and _atom_can_match_empty(text, open_index, prev + 1):
            return _ERE_WORD_CHAR if kind == "b" else _standalone_nonboundary()
    return None


def _translate_ere_boundary(text: str, slash_index: int, kind: str, out: list[str]) -> tuple[str, str | None]:
    """把 ``\\b`` / ``\\B`` 译成 bash 可执行检查，必要时收紧相邻的 ``.``。

    返回 (写入当前边界的文本, 若需改写下一项 ``.`` 则给出替换文本)。
    对照本机 Telegraf 使用的 Go 正则，包含空命令行上的 ``\\B``。
    """
    prev = _boundary_prev_kind(text, slash_index)
    nxt = _boundary_next_kind(text, slash_index)
    prev_word = _side_is_word(prev)
    next_word = _side_is_word(nxt) if nxt not in {"patend", "endanchor"} else False
    prefix = f"(^|{_ERE_NONWORD_CHAR})"
    suffix = f"({_ERE_NONWORD_CHAR}|$)"

    if prev in {"patstart", "altstart"} and nxt == "patend":
        return (_ERE_WORD_CHAR if kind == "b" else _standalone_nonboundary()), None
    if prev in {"patstart", "altstart"} and nxt == "endanchor":
        # \\b$ 要求末字符是单词；\\B$ 匹配空串或末字符非单词。
        if kind == "b":
            return _ERE_WORD_CHAR, None
        return f"(^$|{_ERE_NONWORD_CHAR})", None
    if prev == "anchor" and nxt == "patend":
        if kind == "b":
            return _ERE_WORD_CHAR, None
        return f"({_ERE_NONWORD_CHAR}|$)", None
    if prev == "anchor" and nxt == "endanchor":
        # ^\\b$ 无法同时满足开头单词边界和立即结束；^\\B$ 只匹配空串。
        return (_ERE_NEVER if kind == "b" else ""), None
    if prev_word is True and nxt == "patend":
        return (suffix if kind == "b" else _ERE_WORD_CHAR), None
    if prev_word is True and nxt == "endanchor":
        return ("" if kind == "b" else _ERE_NEVER), None
    if prev_word is False and prev not in {"patstart", "altstart", "anchor"} and nxt == "patend":
        return (_ERE_WORD_CHAR if kind == "b" else suffix), None
    if prev_word is False and prev not in {"patstart", "altstart", "anchor"} and nxt == "endanchor":
        return (_ERE_NEVER if kind == "b" else ""), None

    if prev in {"patstart", "altstart"} and text[slash_index + 2 : slash_index + 3] == ".":
        if kind == "b":
            return prefix, _ERE_WORD_CHAR
        return (
            f"((^{_ERE_NONWORD_NOT_NL})|{_ERE_WORD_CHAR}{_ERE_WORD_CHAR}|{_ERE_NONWORD_NOT_NL}{_ERE_NONWORD_NOT_NL})",
            "",
        )
    if prev in {"patstart", "altstart"} and next_word is True:
        return (prefix if kind == "b" else _ERE_WORD_CHAR), None
    if prev in {"patstart", "altstart"} and next_word is False:
        return (_ERE_WORD_CHAR if kind == "b" else f"(^|{_ERE_NONWORD_CHAR})"), None
    if prev == "anchor" and next_word is True:
        return ("" if kind == "b" else _ERE_NEVER), None
    if prev == "anchor" and next_word is False:
        return (_ERE_NEVER if kind == "b" else ""), None
    if prev_word is not None and next_word is not None:
        differs = prev_word != next_word
        holds = differs if kind == "b" else (not differs)
        return ("" if holds else _ERE_NEVER), None
    return _translate_ere_boundary_fallback(text, slash_index, kind, out, prev, nxt, prev_word, next_word)


def _translate_ere_boundary_fallback(
    text: str,
    slash_index: int,
    kind: str,
    out: list[str],
    prev: str,
    nxt: str,
    prev_word: bool | None,
    next_word: bool | None,
) -> tuple[str, str | None]:
    if prev == "unknown" and text[slash_index - 1 : slash_index] == "." and nxt == "patend":
        if out and out[-1] in {".", "[^\n]"}:
            if kind == "b":
                out[-1] = _ERE_WORD_CHAR
            else:
                # .\\B 可在末尾非单词成立，也可在相邻同类字符之间成立。
                out[-1] = f"({_ERE_NONWORD_NOT_NL}$|{_ERE_WORD_CHAR}{_ERE_WORD_CHAR}|" f"{_ERE_NONWORD_NOT_NL}{_ERE_NONWORD_NOT_NL})"
                return "", None
            return "", None
        raise _unsupported(f"\\{kind}")
    if prev == "unknown" and text[slash_index - 1 : slash_index] == "." and next_word is not None:
        if out and out[-1] in {".", "[^\n]"}:
            out[-1] = _constrain_dot_for_boundary(kind, bool(next_word))
            return "", None
        raise _unsupported(f"\\{kind}")
    if next_word is None and text[slash_index + 2 : slash_index + 3] == "." and prev_word is not None:
        return "", _constrain_dot_for_boundary(kind, prev_word)
    if prev == "unknown" and text[slash_index - 1 : slash_index] == "." and text[slash_index + 2 : slash_index + 3] == ".":
        raise _unsupported(f"\\{kind}")
    mixed = _mixed_class_boundary(text, slash_index, kind, out)
    if mixed is not None:
        return mixed, None
    if kind == "b" and slash_index + 2 >= len(text) and slash_index >= 1 and text[slash_index - 1] == "?":
        return f"({_ERE_NONWORD_CHAR}|$)", None
    raise _unsupported(f"\\{kind}")


def _translate_ere_escape(escape: str) -> str:
    if escape == "A":
        return "^"
    if escape == "Z":
        return "$"
    if escape in _ERE_OUTER_ESCAPES:
        return _ERE_OUTER_ESCAPES[escape]
    if escape == "{":
        return "[{]"
    if escape in _LITERAL_ESCAPES:
        return _LITERAL_ESCAPES[escape]
    if escape in _ERE_SPECIAL:
        return "\\" + escape
    if escape.isalnum():
        raise _unsupported(f"\\{escape}")
    return escape


def _translate_ere_group(text: str, index: int) -> tuple[str, int]:
    if text.startswith("(?:", index):
        return "(", index + 3
    if text.startswith("(?P<", index):
        return "(", text.index(">", index) + 1
    if text.startswith("(?i:", index) or text.startswith("(?i)", index):
        raise _unsupported("(?i)")
    if text.startswith("(?", index):
        raise _unsupported(text[index : index + 4])
    return "(", index + 1


def _translate_ere_brace(text: str, index: int) -> tuple[str, int, bool]:
    quantifier = _QUANTIFIER_RE.match(text, index)
    if quantifier and quantifier.group(1):
        low = quantifier.group(1)
        if quantifier.group(2) is None:
            return f"{{{low}}}", quantifier.end(), True
        return f"{{{low},{quantifier.group(3) or ''}}}", quantifier.end(), True
    return "[{]", index + 1, False


def python_regex_to_ere(pattern: str) -> tuple[str, bool]:
    """把 Python 正则翻译成 bash ``=~`` 使用的 POSIX 扩展正则，返回 (ERE, 是否忽略大小写)。

    只翻译能保持匹配结果一致的写法；断言、反向引用等无法等价表达的写法直接报错。单词边界 ``\\b`` / ``\\B`` 按前后文译成 bash 检查。
    字面左花括号输出为 ``[{]``：结果会进 Ansible raw 命令，不能拼出 Jinja 的起始标记。
    """
    compile_process_pattern(pattern)
    raw = str(pattern).strip()
    raw = _rewrite_go_quoted_literals(raw)
    raw = _rewrite_go_named_groups_and_flags(raw)
    raw = raw.replace(r"\p{L}", "[[:alpha:]]").replace(r"\pL", "[[:alpha:]]")
    if raw.startswith("(?i:") and raw.endswith(")") and raw.count("(") == 1:
        inner, _nocase = python_regex_to_ere(raw[4:-1])
        return inner, True
    text, nocase, dotall, multiline = _consume_ere_flags(raw)
    star_boundary = {
        r"\b.*": _ERE_WORD_CHAR,
        r"\b.+": _ERE_WORD_CHAR,
        r".*\b": _ERE_WORD_CHAR,
        r".+\b": _ERE_WORD_CHAR,
        r"\B.*": _standalone_nonboundary(),
        r".*\B": _standalone_nonboundary(),
        r"\B.+": _standalone_nonboundary_then_any(),
        r".+\B": f"({_ERE_NONWORD_CHAR}$|.*{_ERE_WORD_CHAR}{_ERE_WORD_CHAR}.*|.*{_ERE_NONWORD_NOT_NL}{_ERE_NONWORD_NOT_NL}.*)",
        r"\b\b": _ERE_WORD_CHAR,
        r"\b(a|)": _ERE_WORD_CHAR,
        r"(a|)\b": _ERE_WORD_CHAR,
        r"[a-z]*\b": _ERE_WORD_CHAR,
        r"foo\b\b": r"foo([^[:alnum:]_]|$)",
    }
    if text in star_boundary:
        return star_boundary[text], nocase

    out: list[str] = []
    index = 0
    force_dot: str | None = None
    while index < len(text):
        char = text[index]
        if char == "\\":
            escape = text[index + 1 : index + 2]
            if escape in {"b", "B"}:
                emitted, force_dot = _translate_ere_boundary(text, index, escape, out)
                if emitted:
                    out.append(emitted)
                index += 2
                continue
            if escape == "z":
                out.append("$")
                index += 2
                continue
            if escape == "x" and index + 3 < len(text):
                hex_digits = text[index + 2 : index + 4]
                if re.fullmatch(r"[0-9A-Fa-f]{2}", hex_digits):
                    literal = chr(int(hex_digits, 16))
                    out.append("\\" + literal if literal in _ERE_SPECIAL else literal)
                    index += 4
                    continue
            out.append(_translate_ere_escape(escape))
            index += 2
            continue
        if char == "[":
            translated, index = _translate_ere_class(text, index)
            out.append(translated)
            continue
        if char == "(":
            translated, index = _translate_ere_group(text, index)
            out.append(translated)
            continue
        if char == "{":
            translated, index, quantified = _translate_ere_brace(text, index)
            out.append(translated)
            if not quantified:
                continue
        elif char in "*+?":
            out.append(char)
            index += 1
        elif char == ".":
            # bash 的 . 会匹配换行；Python 默认不匹配，只有 (?s) 才匹配。
            # 字符类里必须放真正的换行，bash 正则不把 \n 当成换行。
            if force_dot is not None:
                out.append(force_dot)
                force_dot = None
            else:
                out.append("." if dotall else "[^\n]")
            index += 1
            continue
        elif char == "^":
            out.append("(^|\n)" if multiline else "^")
            index += 1
            continue
        elif char == "$":
            # Python 的 $ 在非多行时也能匹配末尾换行之前；(?m) 时还能匹配任意换行之前。
            out.append("($|\n)" if multiline else "($|\n$)")
            index += 1
            continue
        else:
            out.append(char)
            index += 1
            continue
        if text.startswith("?", index):
            index += 1
        elif text.startswith("+", index):
            raise _unsupported("possessive quantifiers")
    return "".join(out), nocase


def _rewrite_posix_classes_for_dotnet(expr: str) -> str:
    rewritten = _rewrite_posix_classes_for_python(expr)
    return rewritten


def python_regex_to_dotnet(pattern: str) -> str:
    """Windows 端用 .NET 正则匹配；只改写 Python 独有的命名组写法和 a/u/L 标志。"""
    text = str(pattern).strip()
    flags = _LEADING_FLAGS_RE.match(text)
    if flags:
        kept = "".join(flag for flag in flags.group(1) if flag in "imsx")
        if "L" in flags.group(1):
            raise ValueError("Windows match rule does not support (?L)")
        text = (f"(?{kept})" if kept else "") + text[flags.end() :]
    text = _rewrite_go_quoted_literals(text)
    text = _rewrite_go_named_groups_and_flags(text)
    text = _rewrite_posix_classes_for_python(text)
    text = text.replace(r"\Z", r"\z")
    text = re.sub(r"\(\?P<([A-Za-z_][A-Za-z0-9_]*)>", r"(?<\1>", text)
    return re.sub(r"\(\?P=([A-Za-z_][A-Za-z0-9_]*)\)", r"\\k<\1>", text)


def _rewrite_go_boundaries_for_empty(expr: str) -> str:
    """空命令行上按 Go 口径改写 \\b / \\B：空串上 \\B 成立，\\b 不成立。"""
    out: list[str] = []
    index = 0
    in_class = False
    while index < len(expr):
        char = expr[index]
        if char == "\\" and index + 1 < len(expr):
            escape = expr[index + 1]
            if not in_class and escape == "B":
                out.append("(?:)")
            elif not in_class and escape == "b":
                out.append("(?!)")
            else:
                out.append(char)
                out.append(escape)
            index += 2
            continue
        if char == "[" and not in_class:
            in_class = True
        elif char == "]" and in_class:
            in_class = False
        out.append(char)
        index += 1
    return "".join(out)


def process_matches(pattern: re.Pattern[str], name: Any, command_line: Any) -> bool:
    # 与本机 Telegraf procstat 的 pattern 一致：只匹配命令行，空命令行也参与匹配。
    text = "" if command_line is None else str(command_line)
    if text == "":
        rewritten = _rewrite_go_boundaries_for_empty(pattern.pattern)
        try:
            return bool(re.compile(rewritten, pattern.flags).search(""))
        except re.error:
            return bool(pattern.search(""))
    return bool(pattern.search(text))


def build_process_payload(
    *,
    pattern: Any,
    process_name: Any,
    ports: Any = None,
    probe_address: Any = None,
) -> dict[str, Any]:
    process_name_text = str(process_name or "").strip()
    if not process_name_text:
        raise ValueError("process_name is required")
    compile_process_pattern(pattern)
    return {
        "pattern": str(pattern).strip(),
        "process_name": process_name_text,
        "ports": parse_ports(ports),
        "probe_address": normalize_probe_address(probe_address),
    }


def encode_process_payload(payload: Mapping[str, Any]) -> str:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def decode_remote_json(stdout: str) -> dict[str, Any]:
    text = str(stdout or "").strip()
    if not text:
        raise RuntimeError("process collection returned empty stdout")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            raise RuntimeError("process collection returned non-JSON stdout")
        data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise RuntimeError("process collection returned invalid JSON object")
    return data


_REMOTE_ERROR_MESSAGES = {
    "invalid_payload": "process collection payload is invalid",
    "process_query_failed": "target host process list query failed",
}


def decode_remote_results(stdout: str, expected: int) -> list[dict[str, Any]]:
    data = decode_remote_json(stdout)
    error = data.get("error")
    if error and "results" not in data:
        raise RuntimeError(_REMOTE_ERROR_MESSAGES.get(str(error), f"process collection failed: {error}"))
    raw_results = data.get("results")
    if isinstance(raw_results, dict):
        raw_results = [raw_results]
    if raw_results is None and expected == 1 and "lookup_ok" in data:
        raw_results = [data]
    if not isinstance(raw_results, list) or len(raw_results) != expected:
        raise RuntimeError("process collection returned unexpected result count")
    results = []
    for item in raw_results:
        if not isinstance(item, dict):
            raise RuntimeError("process collection returned invalid result item")
        ports = item.get("ports")
        if isinstance(ports, dict):
            item = {**item, "ports": [ports]}
        results.append(item)
    return results


def _metric_line(name: str, labels: Mapping[str, Any], value: Any, timestamp_ms: int) -> str:
    return f"{name}{{{format_prometheus_labels(**labels)}}} {value} {timestamp_ms}"


def process_result_to_prometheus(
    result: Mapping[str, Any],
    *,
    tags: Mapping[str, Any],
    process_name: str,
    pattern: str,
    timestamp_ms: int | None = None,
) -> str:
    timestamp = int(timestamp_ms if timestamp_ms is not None else time.time() * 1000)
    base_labels = {
        "instance_id": tags.get("instance_id") or "",
        "instance_type": tags.get("instance_type") or "process",
        "collect_type": tags.get("collect_type") or "http",
        "config_type": tags.get("config_type") or "process",
        "process_name": process_name,
        "pattern": pattern,
    }
    lines: list[str] = []
    lookup_ok = bool(result.get("lookup_ok", True))
    if not lookup_ok:
        error_labels = {**base_labels, "result": "lookup_error"}
        lines.append(_metric_line("procstat_lookup_result_code", error_labels, 1, timestamp))
        return "\n".join(lines) + "\n"

    matched_count = int(result.get("matched_count") or 0)
    success_labels = {**base_labels, "result": "success"}
    lines.append(_metric_line("procstat_lookup_pid_count", success_labels, matched_count, timestamp))
    if matched_count > 0:
        if result.get("cpu_usage") is not None:
            lines.append(
                _metric_line(
                    "procstat_cpu_usage",
                    base_labels,
                    float(result.get("cpu_usage") or 0),
                    timestamp,
                )
            )
        lines.append(
            _metric_line(
                "procstat_memory_usage",
                base_labels,
                float(result.get("memory_usage") or 0),
                timestamp,
            )
        )
        lines.append(
            _metric_line(
                "procstat_memory_rss",
                base_labels,
                int(result.get("memory_rss") or 0),
                timestamp,
            )
        )
        lines.append(
            _metric_line(
                "procstat_num_threads",
                base_labels,
                int(result.get("num_threads") or 0),
                timestamp,
            )
        )
        if result.get("num_fds") is not None:
            lines.append(
                _metric_line(
                    "procstat_num_fds",
                    base_labels,
                    int(result.get("num_fds") or 0),
                    timestamp,
                )
            )

    for item in result.get("ports") or []:
        if not isinstance(item, Mapping):
            continue
        port = str(item.get("port") or "").strip()
        if not port:
            continue
        port_labels = {
            **{key: value for key, value in base_labels.items() if key != "pattern"},
            "port": port,
        }
        result_code = int(item.get("result_code") if item.get("result_code") is not None else 2)
        lines.append(_metric_line("net_response_result_code", port_labels, result_code, timestamp))
    return "\n".join(lines) + "\n"


def aggregate_matched_processes(rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    matched = list(rows)
    cpu_usage = 0.0
    memory_usage = 0.0
    memory_rss = 0
    num_threads = 0
    num_fds = 0
    fd_seen = False
    cpu_known = False
    for row in matched:
        if row.get("cpu_usage") is not None:
            cpu_known = True
            cpu_usage += float(row.get("cpu_usage") or 0)
        memory_usage += float(row.get("memory_usage") or 0)
        memory_rss += int(row.get("memory_rss") or 0)
        num_threads += int(row.get("num_threads") or 0)
        if row.get("num_fds") is not None:
            fd_seen = True
            num_fds += int(row.get("num_fds") or 0)
    result = {
        "lookup_ok": True,
        "matched_count": len(matched),
        "memory_usage": round(memory_usage, 4),
        "memory_rss": memory_rss,
        "num_threads": num_threads,
        "ports": [],
    }
    if cpu_known:
        result["cpu_usage"] = round(cpu_usage, 4)
    if fd_seen:
        result["num_fds"] = num_fds
    return result
