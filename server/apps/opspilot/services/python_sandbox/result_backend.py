"""本轮工具结果文件的可见范围与落盘预算。"""

from pathlib import Path

RESULT_PATH = "/large_tool_results/"
RESULT_READ_TOOLS = frozenset({"read_file", "grep"})


def is_result_read(call):
    name = call.get("name")
    args = call.get("args") or {}
    path = args.get("file_path") if name == "read_file" else args.get("path")
    return name in RESULT_READ_TOOLS and isinstance(path, str) and path.startswith(RESULT_PATH) and ".." not in Path(path).parts


def result_token_limit_for_request(request):
    trim = getattr(request, "message_trim_config", None)
    single = trim.get("max_single_message_tokens", 4000) if isinstance(trim, dict) else getattr(trim, "max_single_message_tokens", 4000)
    return min(20000, max(1, int(single or 4000) // 4))
