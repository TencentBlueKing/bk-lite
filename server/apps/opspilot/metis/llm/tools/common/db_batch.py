"""数据库工具的只读批量调用。方言校验和连接处理由各驱动提供。"""

from collections.abc import Callable
from typing import Any

from apps.opspilot.metis.llm.tools.common.sql_guard import detect_select_star, sanitize_db_error


def run_select_batch(
    queries: list[str],
    *,
    validate: Callable[[str], tuple[bool, str]],
    execute: Callable[[str], Any],
) -> dict[str, Any]:
    results = []
    succeeded = 0
    for query in queries:
        is_safe, error_msg = validate(query)
        if not is_safe:
            results.append({"input": query, "ok": False, "error": f"SQL安全检查失败: {error_msg}"})
            continue
        if detect_select_star(query):
            results.append({"input": query, "ok": False, "error": "安全限制: 禁止使用SELECT *"})
            continue

        try:
            data = execute(query)
        except Exception as exc:
            results.append({"input": query, "ok": False, "error": sanitize_db_error(exc, "查询执行")})
        else:
            # ok 表示调用正常返回。多凭据结果里的驱动错误仍由调用方按原协议读取。
            results.append({"input": query, "ok": True, "data": data})
            succeeded += 1
    return {"total": len(queries), "succeeded": succeeded, "failed": len(results) - succeeded, "results": results}
