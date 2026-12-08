"""对一批已取到的行执行一条只读查询，结束即删除临时库。

与 workflow `run_data_transform` 的方向相同（临时文件库、写完再只读、拒绝写/ATTACH/扩展/读文件），
但不调用它：这里是行进、行出，一条 SELECT 的结果列就是新表。

同一连接上先插入再查询。Python 3.12 的 sqlite3 默认 `isolation_level` 为 `""`，
未提交的 INSERT 只在创建它的连接上可见，`close()` 会回滚。授权器打开后不能再
`commit()` 或 `PRAGMA query_only = OFF`，所以写完立刻打开 query_only，再装授权器，
查询必须走这条连接。

`json_extract` 的 true/false 会变成整数 1/0，对象会变成文本。结果原样返回，不改回布尔或对象。
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any

from apps.core.logger import operation_analysis_logger as logger
from apps.operation_analysis.services.transform.errors import TransformError
from apps.operation_analysis.services.user_messages import oa_message

MAX_ROWS = 10_000
QUERY_TIMEOUT_SECONDS = 5
_PROGRESS_INSTRUCTIONS = 1_000
_DENIED_FUNCTIONS = {"load_extension", "writefile", "readfile", "edit", "fts3_tokenizer"}
_SQLITE_INT_MIN = -(2**63)
_SQLITE_INT_MAX = 2**63 - 1


def _denied_actions() -> frozenset[int]:
    names = (
        "SQLITE_CREATE_INDEX",
        "SQLITE_CREATE_TABLE",
        "SQLITE_CREATE_TEMP_INDEX",
        "SQLITE_CREATE_TEMP_TABLE",
        "SQLITE_CREATE_TEMP_TRIGGER",
        "SQLITE_CREATE_TEMP_VIEW",
        "SQLITE_CREATE_TRIGGER",
        "SQLITE_CREATE_VIEW",
        "SQLITE_DELETE",
        "SQLITE_DROP_INDEX",
        "SQLITE_DROP_TABLE",
        "SQLITE_DROP_TEMP_INDEX",
        "SQLITE_DROP_TEMP_TABLE",
        "SQLITE_DROP_TEMP_TRIGGER",
        "SQLITE_DROP_TEMP_VIEW",
        "SQLITE_DROP_TRIGGER",
        "SQLITE_DROP_VIEW",
        "SQLITE_INSERT",
        "SQLITE_PRAGMA",
        "SQLITE_TRANSACTION",
        "SQLITE_UPDATE",
        "SQLITE_ATTACH",
        "SQLITE_DETACH",
        "SQLITE_ALTER_TABLE",
        "SQLITE_REINDEX",
        "SQLITE_ANALYZE",
        "SQLITE_CREATE_VTABLE",
        "SQLITE_DROP_VTABLE",
        "SQLITE_SAVEPOINT",
    )
    return frozenset(getattr(sqlite3, name) for name in names if hasattr(sqlite3, name))


_DENIED_ACTIONS = _denied_actions()


def _authorizer(action: int, arg1: str | None, arg2: str | None, db_name: str | None, source: str | None) -> int:
    del arg2, source
    if action in _DENIED_ACTIONS:
        return sqlite3.SQLITE_DENY
    if action == getattr(sqlite3, "SQLITE_FUNCTION", -1) and str(arg1 or "").lower() in _DENIED_FUNCTIONS:
        return sqlite3.SQLITE_DENY
    if db_name not in {None, "", "main"}:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _output_byte_limit() -> int:
    """复用 REST 响应体与 Excel 文件已有的 2MiB 上限，不另起一个数字。"""
    from apps.operation_analysis.services.datasource_preview.excel import MAX_EXCEL_BYTES
    from apps.operation_analysis.services.datasource_preview.rest_api import MAX_RESPONSE_BYTES

    return min(MAX_RESPONSE_BYTES, MAX_EXCEL_BYTES)


def _disable_fts3_tokenizer(connection: sqlite3.Connection) -> None:
    """关掉 fts3_tokenizer。授权器拦不住它读出代码指针，必须在连接上禁用。"""
    option = getattr(sqlite3, "SQLITE_DBCONFIG_ENABLE_FTS3_TOKENIZER", None)
    if option is None or not hasattr(connection, "setconfig"):
        return
    try:
        connection.setconfig(option, False)
    except (sqlite3.Error, TypeError, ValueError):
        return


def _references_fts3_tokenizer(sql: str) -> bool:
    """语句里出现 fts3_tokenizer 标识符。字符串和注释里的同名文本不算。"""
    index = 0
    length = len(sql)
    while index < length:
        nxt = _skip_comment(sql, index)
        if nxt != index:
            index = nxt
            continue
        char = sql[index]
        if char in {"'", '"', "`"}:
            index = _skip_quoted(sql, index, char)
            continue
        if char == "[":
            end = sql.find("]", index + 1)
            if end < 0:
                return False
            if sql[index + 1 : end].lower() == "fts3_tokenizer":
                return True
            index = end + 1
            continue
        if char.isalpha() or char == "_":
            end = index + 1
            while end < length and (sql[end].isalnum() or sql[end] == "_"):
                end += 1
            if sql[index:end].lower() == "fts3_tokenizer":
                return True
            index = end
            continue
        index += 1
    return False


def _encoded_row_size(row: dict[str, Any]) -> int:
    safe: dict[str, Any] = {}
    for key, value in row.items():
        safe[key] = value.hex() if isinstance(value, bytes) else value
    return len(json.dumps(safe, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def quote_ident(name: str) -> str:
    if "\x00" in name:
        raise TransformError(
            oa_message("messages.transform_column_invalid", "字段名不能包含空字符"),
            code="transform_column_invalid",
            status_code=400,
        )
    return '"' + name.replace('"', '""') + '"'


def _column_names(rows: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row:
            name = key if isinstance(key, str) else str(key)
            if not name or name in seen:
                continue
            seen.add(name)
            names.append(name)
    return names


def _cell(value: Any) -> Any:
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        if value < _SQLITE_INT_MIN or value > _SQLITE_INT_MAX:
            return str(value)
        return value
    if isinstance(value, float):
        return value
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return json.dumps(value, ensure_ascii=False, default=str)


def _skip_quoted(sql: str, start: int, quote: str) -> int:
    i = start + 1
    n = len(sql)
    while i < n:
        if sql[i] == quote:
            if i + 1 < n and sql[i + 1] == quote:
                i += 2
                continue
            return i + 1
        i += 1
    raise _fail("transform_query_invalid", oa_message("messages.transform_query_invalid", "查询不完整"))


def _skip_comment(sql: str, start: int) -> int:
    if sql.startswith("--", start):
        newline = sql.find("\n", start)
        return len(sql) if newline < 0 else newline + 1
    if sql.startswith("/*", start):
        end = sql.find("*/", start + 2)
        if end < 0:
            raise _fail("transform_query_invalid", oa_message("messages.transform_query_invalid", "查询不完整"))
        return end + 2
    return start


def _starts_with_select(sql: str) -> bool:
    i = 0
    n = len(sql)
    while i < n:
        if sql[i].isspace():
            i += 1
            continue
        nxt = _skip_comment(sql, i)
        if nxt != i:
            i = nxt
            continue
        break
    head = sql[i:]
    upper = head.upper()
    for keyword in ("SELECT", "WITH"):
        if not upper.startswith(keyword):
            continue
        if len(head) == len(keyword):
            return True
        follower = head[len(keyword)]
        if follower.isalnum() or follower == "_":
            return False
        return True
    return False


def _has_extra_statement(sql: str) -> bool:
    i = 0
    n = len(sql)
    seen_semicolon = False
    while i < n:
        if seen_semicolon:
            if sql[i].isspace():
                i += 1
                continue
            nxt = _skip_comment(sql, i)
            if nxt != i:
                i = nxt
                continue
            return True
        char = sql[i]
        if char in {"'", '"', "`"}:
            i = _skip_quoted(sql, i, char)
            continue
        if char == "[":
            end = sql.find("]", i + 1)
            if end < 0:
                raise _fail("transform_query_invalid", oa_message("messages.transform_query_invalid", "查询不完整"))
            i = end + 1
            continue
        nxt = _skip_comment(sql, i)
        if nxt != i:
            i = nxt
            continue
        if char == ";":
            seen_semicolon = True
        i += 1
    return False


def _require_one_select(sql: str) -> None:
    if not isinstance(sql, str) or not sql.strip():
        raise _fail(
            "transform_query_required",
            oa_message("messages.transform_query_required", "请输入查询语句"),
        )
    if not _starts_with_select(sql) or _has_extra_statement(sql):
        raise _fail(
            "transform_query_invalid",
            oa_message("messages.transform_query_one_select", "只能执行一条以 SELECT 或 WITH 开头的查询"),
        )
    if _references_fts3_tokenizer(sql):
        raise _fail(
            "transform_query_forbidden",
            oa_message("messages.transform_query_readonly", "查询只能读取当前这批数据"),
        )


def _fail(code: str, message: str, *, status_code: int = 400) -> TransformError:
    logger.info("[RowQuery] failed code=%s error_type=%s", code, "TransformError")
    return TransformError(message, code=code, status_code=status_code)


def _map_sqlite_error(error: sqlite3.Error) -> TransformError:
    text = str(error).lower()
    if "interrupt" in text:
        code = "transform_timeout"
        message = oa_message("messages.transform_timeout", "转换执行超时")
        status_code = 504
    elif "authorized" in text or "fts3tokenize" in text:
        code = "transform_query_forbidden"
        message = oa_message("messages.transform_query_readonly", "查询只能读取当前这批数据")
        status_code = 400
    elif "too big" in text:
        code = "transform_output_too_large"
        message = oa_message(
            "messages.transform_output_too_large",
            "查询结果超过体积上限（{limit} 字节）",
            limit=_output_byte_limit(),
        )
        status_code = 400
    elif isinstance(error, sqlite3.ProgrammingError):
        code = "transform_query_invalid"
        message = oa_message("messages.transform_query_one_select", "只能执行一条以 SELECT 或 WITH 开头的查询")
        status_code = 400
    else:
        code = "transform_query_failed"
        message = oa_message("messages.transform_query_failed", "查询执行失败")
        status_code = 400
    logger.info("[RowQuery] failed code=%s error_type=%s", code, type(error).__name__)
    return TransformError(message, code=code, status_code=status_code)


def run_readonly_row_query(
    rows: list[dict[str, Any]],
    query: str,
    *,
    timeout_seconds: float = QUERY_TIMEOUT_SECONDS,
) -> list[dict[str, Any]]:
    """把这一批行写入临时表 `rows`，执行一条只读查询，返回结果行。"""
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise _fail(
            "rows_invalid",
            oa_message("messages.transform_rows_must_be_array", "rows 必须为数组"),
        )
    if len(rows) > MAX_ROWS:
        raise _fail(
            "rows_too_many",
            oa_message("messages.transform_rows_too_many", "输入超过 {limit} 行", limit=MAX_ROWS),
        )
    _require_one_select(query)

    try:
        directory = Path(tempfile.mkdtemp(prefix="bklite-oa-row-query-"))
    except OSError as exc:
        logger.info("[RowQuery] failed code=%s error_type=%s", "transform_temp_unavailable", type(exc).__name__)
        raise TransformError(
            oa_message("messages.transform_temp_unavailable", "查询临时目录不可写"),
            code="transform_temp_unavailable",
            status_code=500,
        ) from exc

    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(directory / "rows.sqlite3", isolation_level="")
        if hasattr(connection, "enable_load_extension"):
            try:
                connection.enable_load_extension(False)
            except sqlite3.Error:
                pass
        _disable_fts3_tokenizer(connection)
        if hasattr(connection, "setlimit") and hasattr(sqlite3, "SQLITE_LIMIT_LENGTH"):
            connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _output_byte_limit())
        columns = _column_names(rows)
        if columns:
            definitions = ", ".join(f"{quote_ident(name)} BLOB" for name in columns)
            connection.execute(f'CREATE TABLE "rows" ({definitions})')
            placeholders = ", ".join("?" for _ in columns)
            quoted = ", ".join(quote_ident(name) for name in columns)
            connection.executemany(
                f'INSERT INTO "rows" ({quoted}) VALUES ({placeholders})',
                [tuple(_cell(row.get(name)) for name in columns) for row in rows],
            )
        else:
            connection.execute('CREATE TABLE "rows" (__empty BLOB)')
        connection.execute("PRAGMA query_only = ON")
        connection.set_authorizer(_authorizer)
        deadline = time.monotonic() + float(timeout_seconds)

        def progress() -> int:
            return 1 if time.monotonic() >= deadline else 0

        connection.set_progress_handler(progress, _PROGRESS_INSTRUCTIONS)
        try:
            cursor = connection.execute(query)
        except sqlite3.Error as exc:
            raise _map_sqlite_error(exc) from exc
        description = cursor.description or ()
        output_columns = [item[0] for item in description]
        output: list[dict[str, Any]] = []
        byte_limit = _output_byte_limit()
        used_bytes = 2
        for record in cursor:
            row = dict(zip(output_columns, record, strict=True))
            piece = _encoded_row_size(row)
            next_bytes = used_bytes + piece + (1 if output else 0)
            if next_bytes > byte_limit:
                raise _fail(
                    "transform_output_too_large",
                    oa_message(
                        "messages.transform_output_too_large",
                        "查询结果超过体积上限（{limit} 字节）",
                        limit=byte_limit,
                    ),
                )
            used_bytes = next_bytes
            output.append(row)
            if len(output) > MAX_ROWS:
                raise _fail(
                    "rows_too_many",
                    oa_message("messages.transform_output_too_many", "查询结果超过 {limit} 行", limit=MAX_ROWS),
                )
        logger.info("[RowQuery] ok input_rows=%s output_rows=%s", len(rows), len(output))
        return output
    except TransformError:
        raise
    except sqlite3.Error as exc:
        raise _map_sqlite_error(exc) from exc
    finally:
        if connection is not None:
            connection.close()
        shutil.rmtree(directory, ignore_errors=True)
