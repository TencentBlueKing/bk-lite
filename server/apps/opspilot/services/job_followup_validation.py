"""校验后续 Shell 作业草稿的语法。"""

import asyncio
import re
import subprocess
import time
from dataclasses import dataclass

from apps.core.utils.script_text import normalize_unix_line_endings
from apps.opspilot.services.job_tool_service import _custom_script_content

_BASH_CHECK = ("/bin/bash", "--noprofile", "--norc", "-n", "-s")
_CHECK_TIMEOUT_SECONDS = 2
_MAX_SHELL_BYTES = 64 * 1024
_BASH_DIAGNOSTIC = re.compile(rb"^/bin/bash: line ([0-9]{1,6}): (?!warning: )([^\n]*)", re.MULTILINE)
_SECTION_TITLES = {
    "script_content": "主操作段",
    "verification_script": "独立核验段",
    "transition_probe": "前后标识读取段",
    "diagnostic_script": "可选诊断段",
}


@dataclass(frozen=True)
class ShellSyntaxIssue:
    reason: str
    fields: tuple[str, ...] = ()


async def check_followup_shell(candidate: dict) -> ShellSyntaxIssue | None:
    return await asyncio.to_thread(check_shell_syntax, candidate)


async def validate_followup_shell(candidate: dict) -> str | None:
    issue = await check_followup_shell(candidate)
    return issue.reason if issue else None


def _script_body(candidate: dict, sections: dict[str, str]) -> bytes:
    content = _custom_script_content(
        sections["script_content"],
        sections["verification_script"],
        sections["diagnostic_script"],
        sections["transition_probe"],
        "shell",
        candidate.get("prepare_followup", False),
        candidate.get("include_process_tree"),
    )
    return normalize_unix_line_endings(content).encode("utf-8")


def check_shell_syntax(candidate: dict) -> ShellSyntaxIssue | None:
    if candidate.get("script_type") != "shell":
        return None
    sections = {field: str(candidate.get(field) or "").strip() for field in _SECTION_TITLES}
    deadline = time.monotonic() + _CHECK_TIMEOUT_SECONDS
    try:
        body = _script_body(candidate, sections)
        if len(body) > _MAX_SHELL_BYTES:
            return ShellSyntaxIssue("Shell 草稿超过 Bash 语法校验的 64 KiB 大小上限。")
        issue = _bash_syntax_issue(body, deadline)
    except UnicodeEncodeError:
        return ShellSyntaxIssue("Shell 草稿含有无法编码为 UTF-8 的字符。")
    except subprocess.TimeoutExpired:
        return ShellSyntaxIssue("Bash 语法校验超时。")
    except OSError:
        return ShellSyntaxIssue("无法启动 Bash 语法校验。")
    if issue is None:
        return None
    return _locate_syntax_issue(candidate, sections, issue, deadline)


def _locate_syntax_issue(candidate: dict, sections: dict[str, str], issue: str, deadline: float) -> ShellSyntaxIssue:
    active = [field for field, source in sections.items() if source]
    if "transition_probe" in active and not (sections["verification_script"] or sections["diagnostic_script"]):
        active.remove("transition_probe")
    composed = f"合成脚本{issue}"
    isolated = {}
    wrapped = []
    try:
        for field in active:
            source = normalize_unix_line_endings(sections[field]).encode("utf-8")
            if section_issue := _bash_syntax_issue(source, deadline):
                isolated[field] = f"{_SECTION_TITLES[field]}{section_issue}"
        if not isolated:
            blank = {field: ":" if field in active else "" for field in sections}
            if _bash_syntax_issue(_script_body(candidate, blank), deadline) is None:
                # 保留各段的包装和顺序，只把其他段替换成 Bash 的空操作。
                for field in active:
                    if _bash_syntax_issue(_script_body(candidate, {**blank, field: sections[field]}), deadline):
                        wrapped.append(field)
    except (OSError, subprocess.TimeoutExpired):
        # 保留第一次已确认的错误，辅助定位失败不能覆盖它。
        pass
    if isolated:
        return ShellSyntaxIssue(" ".join(isolated.values()), tuple(isolated))
    if wrapped:
        titles = "、".join(_SECTION_TITLES[field] for field in wrapped)
        return ShellSyntaxIssue(f"{composed} 问题可在{titles}中复现。", tuple(wrapped))
    return ShellSyntaxIssue(composed)


def _bash_syntax_issue(content: bytes, deadline: float) -> str | None:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise subprocess.TimeoutExpired(_BASH_CHECK, _CHECK_TIMEOUT_SECONDS)
    result = subprocess.run(
        _BASH_CHECK,
        input=content,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env={"LC_ALL": "C"},
        timeout=remaining,
        check=False,
    )
    if not result.returncode:
        return None

    # Bash 的报错可能附带整行原文。仅从首条诊断提取行号和固定错误类型。
    diagnostic = _BASH_DIAGNOSTIC.search(result.stderr)
    position = f"第 {int(diagnostic[1])} 行" if diagnostic else ""
    message = diagnostic[2] if diagnostic else b""
    if message == b"syntax error: unexpected end of file":
        return f"{position}有 Bash 语法错误，脚本意外结束。"
    if message.startswith(b"unexpected EOF while looking for matching"):
        return f"{position}有 Bash 语法错误，引号或定界符未闭合。"
    if message.startswith(b"syntax error near unexpected token"):
        return f"{position}有 Bash 语法错误，存在意外的语法符号。"
    return f"{position}未通过 Bash 语法校验。"
