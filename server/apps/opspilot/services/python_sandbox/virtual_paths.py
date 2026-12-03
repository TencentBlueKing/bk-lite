from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

VIRTUAL_PREFIXES = ("/skills", "/attachments", "/large_tool_results", "/ppt-workspace")
_PATH_ARG_KEYS = ("file_path", "path", "sandbox_path")


def _root_spellings(root: str) -> list[str]:
    raw = str(root).rstrip("/\\")
    if not raw:
        return []
    spellings = {raw, raw.replace("\\", "/"), raw.replace("/", "\\")}
    return sorted((item for item in spellings if item), key=len, reverse=True)


def strip_host_root(text: str, root: str) -> str:
    if not text or not root:
        return text
    spellings = _root_spellings(root)
    if not spellings:
        return text
    pattern = "|".join(rf"{re.escape(item)}(?=$|[/\\])" for item in spellings)
    return re.sub(pattern, "", text, flags=re.IGNORECASE)


def to_virtual_path(path: str, root: str) -> str:
    if not isinstance(path, str) or not path or not root:
        return path
    normalized = path.replace("\\", "/")
    stripped = strip_host_root(normalized, root)
    if stripped == normalized:
        return path
    if not stripped:
        return "/"
    if not stripped.startswith("/"):
        return "/" + stripped
    return stripped


def rewrite_tool_paths(call: dict, root: str) -> dict:
    if not isinstance(call, dict) or not root:
        return call
    args = call.get("args")
    if not isinstance(args, dict):
        return call
    updated = None
    for key in _PATH_ARG_KEYS:
        value = args.get(key)
        if not isinstance(value, str):
            continue
        rewritten = to_virtual_path(value, root)
        if rewritten == value:
            continue
        if updated is None:
            updated = dict(args)
        updated[key] = rewritten
    if updated is None:
        return call
    return {**call, "args": updated}


def resolve_workspace_path(path: str, root: Path) -> Path:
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
    for prefix in VIRTUAL_PREFIXES:
        if virtual == prefix or virtual.startswith(prefix + "/"):
            relative = virtual[1:]
            return root.joinpath(*PurePosixPath(relative).parts)
    if text.startswith("/"):
        raise ValueError("文件路径必须位于当前任务工作目录")
    target = Path(path)
    if target.is_absolute():
        return target
    return root.joinpath(*PurePosixPath(text).parts)
