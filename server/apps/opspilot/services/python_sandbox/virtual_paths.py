"""任务目录和智能体之间只交换虚拟路径。

本机绝对路径留在执行层。挂载目录使用 `/skills/...` 等虚拟路径，普通文件相对任务目录。
"""

from __future__ import annotations

import os
import re
from pathlib import Path, PurePosixPath

VIRTUAL_PREFIXES = ("/skills", "/attachments", "/large_tool_results", "/ppt-workspace")


def _is_mounted(path: str) -> bool:
    return any(path == prefix or path.startswith(prefix + "/") for prefix in VIRTUAL_PREFIXES)


def to_virtual_path(path: str, workspace: str) -> str:
    """任务目录内的本机路径换成工作区可解析的路径。目录外的路径原样返回。"""
    if not isinstance(path, str) or not path or not workspace:
        return path
    text = path.replace("\\", "/")
    root = str(workspace).replace("\\", "/").rstrip("/")
    folded_text = text.casefold() if os.name == "nt" else text
    folded_root = root.casefold() if os.name == "nt" else root
    if folded_text == folded_root:
        return "/"
    prefix = folded_root + "/"
    if not folded_text.startswith(prefix):
        return path
    virtual = text[len(root) :]
    return virtual if _is_mounted(virtual) else "." + virtual


def _continues_token(text: str, index: int) -> bool:
    return index < len(text) and text[index] not in "/\\ \t\r\n'\"<>|*?" and ord(text[index]) > 31


def virtualize_text(text: str, workspace: str) -> str:
    """把文本里出现的任务目录前缀换成虚拟路径。"""
    if not isinstance(text, str) or not text or not workspace:
        return text
    forms = []
    raw = str(workspace).rstrip("/\\")
    for item in (raw, raw.replace("\\", "/"), raw.replace("/", "\\")):
        if item and item not in forms:
            forms.append(item)
    forms.sort(key=len, reverse=True)
    pattern = "|".join(re.escape(item) for item in forms)
    flags = re.IGNORECASE if os.name == "nt" else 0
    pieces = []
    cursor = 0
    for match in re.finditer(pattern, text, flags):
        if match.start() < cursor:
            continue
        rest = text[match.end() :]
        extra = re.match(r"(?:[\\/][^\\/\s'\"<>|*?\x00-\x1f]*)*", rest)
        end = match.end() + (extra.end() if extra else 0)
        if _continues_token(text, end):
            continue
        virtual = to_virtual_path(text[match.start() : end], workspace)
        if virtual == text[match.start() : end]:
            continue
        pieces.append(text[cursor : match.start()])
        pieces.append(virtual)
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


def rewrite_tool_paths(tool_call: dict, workspace: str) -> dict:
    """文件工具参数里的任务目录路径改成虚拟路径。命令字符串不动。"""
    if not isinstance(tool_call, dict):
        return tool_call
    args = tool_call.get("args")
    if not isinstance(args, dict):
        return tool_call
    updated = dict(args)
    changed = False
    for key in ("file_path", "path", "sandbox_path"):
        value = updated.get(key)
        if not isinstance(value, str):
            continue
        virtual = to_virtual_path(value, workspace)
        if ".." in PurePosixPath(virtual.replace("\\", "/")).parts:
            continue
        if virtual != value:
            updated[key] = virtual.replace("\\", "/")
            changed = True
    if not changed:
        return tool_call
    return {**tool_call, "args": updated}


def resolve_workspace_path(path: str, root: Path) -> Path:
    """虚拟前缀映射进任务目录。已经位于目录内的绝对路径保持原文件。"""
    if not isinstance(path, str) or not path.strip():
        raise ValueError("文件路径必须位于当前任务工作目录")
    text = path.replace("\\", "/").strip()
    if ".." in PurePosixPath(text).parts:
        raise ValueError("文件路径必须位于当前任务工作目录")
    root = Path(root).resolve()
    candidate = Path(text)
    if candidate.is_absolute() and (candidate == root or candidate.is_relative_to(root)):
        return candidate
    virtual = text.rstrip("/") or "/"
    if _is_mounted(virtual):
        return root.joinpath(*PurePosixPath(virtual[1:]).parts)
    if text.startswith("/"):
        raise ValueError("文件路径必须位于当前任务工作目录")
    target = Path(path)
    if target.is_absolute():
        return target
    return root.joinpath(*PurePosixPath(text).parts)
