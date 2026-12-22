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


def compile_process_pattern(pattern: Any) -> re.Pattern[str]:
    expr = str(pattern or "").strip()
    if not expr:
        raise ValueError("process match pattern is required")
    try:
        return re.compile(expr)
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
        if char == "[" and text[index + 1 : index + 2] in {":", ".", "="}:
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


def _classify_ere_side(text: str, index: int, *, previous: bool) -> str:
    """判断 ``\\b`` / ``\\B`` 一侧是单词、非单词，还是无法静态判断。"""
    if previous:
        if index < 0:
            return "patstart"
        char = text[index]
        if index >= 1 and text[index - 1] == "\\":
            escape = char
            if escape in {"w", "d"}:
                return "word"
            if escape in {"W", "D", "s", "S"}:
                return "nonword"
            if escape in {"A"}:
                return "anchor"
            if escape in {"Z"}:
                return "end"
            if escape in _LITERAL_ESCAPES:
                lit = _LITERAL_ESCAPES[escape]
                return "word" if lit.isalnum() or lit == "_" else "nonword"
            if escape in _ERE_SPECIAL or not escape.isalnum():
                return "word" if escape.isalnum() or escape == "_" else "nonword"
            return "unknown"
        if char == "^":
            return "anchor"
        if char in "(|":
            return "altstart"
        if char in "$)":
            return "end"
        if char in ".[*+?{":
            return "unknown"
        return "word" if char.isalnum() or char == "_" else "nonword"
    if index >= len(text):
        return "end"
    char = text[index]
    if char == "\\":
        escape = text[index + 1 : index + 2]
        if escape in {"w", "d"}:
            return "word"
        if escape in {"W", "D", "s", "S"}:
            return "nonword"
        if escape in {"A", "Z"}:
            return "end" if escape == "Z" else "anchor"
        if escape in _LITERAL_ESCAPES:
            lit = _LITERAL_ESCAPES[escape]
            return "word" if lit.isalnum() or lit == "_" else "nonword"
        if escape in _ERE_SPECIAL or (escape and not escape.isalnum()):
            return "word" if escape.isalnum() or escape == "_" else "nonword"
        return "unknown"
    if char in "$)|":
        return "end"
    if char in ".^([*+?{":
        return "unknown"
    return "word" if char.isalnum() or char == "_" else "nonword"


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


def _translate_ere_boundary(text: str, slash_index: int, kind: str, out: list[str]) -> tuple[str, str | None]:
    """把 ``\\b`` / ``\\B`` 译成 bash 可执行检查，必要时收紧相邻的 ``.``。

    返回 (写入当前边界的文本, 若需改写下一项 ``.`` 则给出替换文本)。
    """
    prev = _classify_ere_side(text, slash_index - 1, previous=True)
    nxt = _classify_ere_side(text, slash_index + 2, previous=False)
    prev_word = _side_is_word(prev)
    next_word = _side_is_word(nxt)
    prefix = f"(^|{_ERE_NONWORD_CHAR})"
    suffix = f"({_ERE_NONWORD_CHAR}|$)"
    prev_word_char = _ERE_WORD_CHAR

    def known_holds() -> bool:
        differs = prev_word != next_word
        return differs if kind == "b" else (not differs)

    # 模式开头的 \\b / \\B 是非锚定搜索，需要可消耗的前缀。
    if prev in {"patstart", "altstart"} and next_word is True:
        return (prefix if kind == "b" else prev_word_char), None
    if prev in {"patstart", "altstart"} and next_word is False:
        if nxt == "end" and slash_index + 2 >= len(text):
            # 单独的 \\b 等价于存在单词字符；单独的 \\B 等价于存在非单词，或相邻两个单词字符。
            if kind == "b":
                return _ERE_WORD_CHAR, None
            return f"({_ERE_NONWORD_CHAR}|{_ERE_WORD_CHAR}{_ERE_WORD_CHAR})", None
        return (("" if kind == "B" else _ERE_NEVER), None)
    if prev == "anchor" and next_word is True:
        return ("" if kind == "b" else _ERE_NEVER), None
    if prev == "anchor" and next_word is False:
        return (_ERE_NEVER if kind == "b" else ""), None
    if prev_word is not None and next_word is not None:
        if nxt == "end" and slash_index + 2 >= len(text):
            if kind == "b":
                return (suffix if prev_word else _ERE_WORD_CHAR), None
            return (f"({_ERE_NONWORD_CHAR}|$)" if not prev_word else _ERE_WORD_CHAR), None
        return ("" if known_holds() else _ERE_NEVER), None
    if prev == "unknown" and text[slash_index - 1 : slash_index] == "." and next_word is not None:
        if out and out[-1] in {".", "[^\n]"}:
            out[-1] = _constrain_dot_for_boundary(kind, next_word)
            return "", None
        raise _unsupported(f"\\{kind}")
    if next_word is None and text[slash_index + 2 : slash_index + 3] == "." and prev_word is not None:
        return "", _constrain_dot_for_boundary(kind, prev_word)
    if prev in {"patstart", "altstart"} and nxt == "unknown" and text[slash_index + 2 : slash_index + 3] == ".":
        # \\b. 要求被 . 吃掉的字符是单词；\\B. 则要求非单词。
        if kind == "b":
            return prefix, _ERE_WORD_CHAR
        return "", _ERE_NONWORD_NOT_NL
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
    if text.startswith("(?", index):
        raise _unsupported(text[index : index + 4])
    return "(", index + 1


def _translate_ere_brace(text: str, index: int) -> tuple[str, int, bool]:
    quantifier = _QUANTIFIER_RE.match(text, index)
    if quantifier and (quantifier.group(1) or quantifier.group(3)):
        low = quantifier.group(1) or "0"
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
    text, nocase, dotall, multiline = _consume_ere_flags(str(pattern).strip())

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


def python_regex_to_dotnet(pattern: str) -> str:
    """Windows 端用 .NET 正则匹配；只改写 Python 独有的命名组写法和 a/u/L 标志。"""
    text = str(pattern).strip()
    flags = _LEADING_FLAGS_RE.match(text)
    if flags:
        kept = "".join(flag for flag in flags.group(1) if flag in "imsx")
        if "L" in flags.group(1):
            raise ValueError("Windows match rule does not support (?L)")
        text = (f"(?{kept})" if kept else "") + text[flags.end() :]
    text = re.sub(r"\(\?P<([A-Za-z_][A-Za-z0-9_]*)>", r"(?<\1>", text)
    return re.sub(r"\(\?P=([A-Za-z_][A-Za-z0-9_]*)\)", r"\\k<\1>", text)


def process_matches(pattern: re.Pattern[str], name: Any, command_line: Any) -> bool:
    # 与本机 Telegraf procstat 的 pattern 一致：只匹配命令行，空命令行也参与匹配。
    text = "" if command_line is None else str(command_line)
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
    compiled = compile_process_pattern(pattern)
    return {
        "pattern": compiled.pattern,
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
            lines.append(_metric_line("procstat_cpu_usage", base_labels, float(result.get("cpu_usage") or 0), timestamp))
        lines.append(_metric_line("procstat_memory_usage", base_labels, float(result.get("memory_usage") or 0), timestamp))
        lines.append(_metric_line("procstat_memory_rss", base_labels, int(result.get("memory_rss") or 0), timestamp))
        lines.append(_metric_line("procstat_num_threads", base_labels, int(result.get("num_threads") or 0), timestamp))
        if result.get("num_fds") is not None:
            lines.append(_metric_line("procstat_num_fds", base_labels, int(result.get("num_fds") or 0), timestamp))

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
