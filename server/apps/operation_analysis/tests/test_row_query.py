import logging
import sqlite3
import tempfile
from pathlib import Path

import pytest

from apps.operation_analysis.services.datasource_preview.base import ConnectorError
from apps.operation_analysis.services.datasource_preview.excel import ExcelConnectorExecutor
from apps.operation_analysis.services.datasource_preview.rest_api import RestApiConnectorExecutor, maybe_apply_transform
from apps.operation_analysis.services.transform.errors import TransformError
from apps.operation_analysis.services.transform.row_query import _authorizer, run_readonly_row_query

SECRET_QUERY = "SELECT SECRET_QUERY_TEXT FROM rows"
ROW_SECRET = "SECRET_ROW_VALUE"


def test_query_replaces_the_table_and_quotes_field_names():
    rows = [{"姓名": "张", "1班": 2, "a b": 3}, {"姓名": "李", "1班": 4, "a b": 5}]
    result = run_readonly_row_query(
        rows,
        'SELECT "姓名" AS name, "1班" AS klass FROM rows WHERE "a b" = 3',
    )
    assert result == [{"name": "张", "klass": 2}]


def test_empty_query_result_is_success():
    rows = [{"n": 1}, {"n": 2}]
    assert run_readonly_row_query(rows, 'SELECT "n" FROM rows WHERE 0') == []


def test_json_extract_keeps_sqlite_types():
    rows = [{"payload": {"ok": True, "child": {"n": 1}}}]
    result = run_readonly_row_query(
        rows,
        """SELECT json_extract("payload", '$.ok') AS ok, json_extract("payload", '$.child') AS child FROM rows""",
    )
    assert result == [{"ok": 1, "child": '{"n":1}'}]


def test_disabled_transform_passes_rows_through_even_with_script():
    rows = [{"a": 1}]
    assert maybe_apply_transform(rows, {"enabled": False, "script": "def transform(rows, params):\n return rows"}) is rows


def test_legacy_enabled_python_fails_without_returning_rows():
    rows = [{"a": 1}]
    with pytest.raises(ConnectorError) as exc:
        maybe_apply_transform(
            rows,
            {"enabled": True, "language": "python", "script": "def transform(rows, params):\n return rows"},
        )
    assert exc.value.code == "transform_legacy_python"
    assert "查询" in exc.value.message


def test_script_alone_does_not_activate_transform():
    rows = [{"a": 1}]
    assert maybe_apply_transform(rows, {"enabled": False, "script": "print('no')", "query": ""}) is rows


def test_query_failure_does_not_return_original_rows():
    with pytest.raises(TransformError) as exc:
        run_readonly_row_query([{"a": 1}], "SELECT missing FROM rows")
    assert exc.value.code == "transform_query_failed"


def test_rejects_write_attach_and_file_functions():
    rows = [{"a": 1}]
    with pytest.raises(TransformError) as attach_exc:
        run_readonly_row_query(rows, "ATTACH DATABASE ':memory:' AS other")
    assert attach_exc.value.code == "transform_query_invalid"

    with pytest.raises(TransformError) as write_exc:
        run_readonly_row_query(rows, 'WITH t AS (SELECT 1 AS a) INSERT INTO rows ("a") SELECT a FROM t')
    assert write_exc.value.code == "transform_query_forbidden"

    with pytest.raises(TransformError) as read_exc:
        run_readonly_row_query(rows, "SELECT readfile('/etc/passwd') AS secret FROM rows")
    # 这套 SQLite 可能没编译 readfile。没这个函数，或授权器拒绝，都不能读出文件。
    assert read_exc.value.code in {"transform_query_forbidden", "transform_query_failed"}
    assert _authorizer(sqlite3.SQLITE_FUNCTION, "readfile", None, "main", None) == sqlite3.SQLITE_DENY
    assert _authorizer(sqlite3.SQLITE_ATTACH, None, None, "main", None) == sqlite3.SQLITE_DENY


def test_fts3_tokenizer_cannot_read_or_swap_pointers():
    statements = (
        "SELECT hex(fts3_tokenizer('simple')) AS ptr FROM rows",
        "SELECT fts3_tokenizer('simple', fts3_tokenizer('porter')) AS replaced FROM rows",
    )
    for sql in statements:
        with pytest.raises(TransformError) as exc:
            run_readonly_row_query([{"n": 1}], sql)
        assert exc.value.code in {"transform_query_forbidden", "transform_query_failed"}
        assert "20850" not in exc.value.message
        assert "ptr" not in exc.value.message.lower()

    kept = run_readonly_row_query([{"n": 1}], "SELECT 'fts3_tokenizer' AS name FROM rows")
    assert kept == [{"name": "fts3_tokenizer"}]


def test_query_output_over_size_limit_fails_without_returning_source_rows():
    from apps.operation_analysis.services.datasource_preview.excel import MAX_EXCEL_BYTES
    from apps.operation_analysis.services.datasource_preview.rest_api import MAX_RESPONSE_BYTES

    assert MAX_RESPONSE_BYTES == MAX_EXCEL_BYTES == 2 * 1024 * 1024
    source = [{"secret": "wide-table"}]
    with pytest.raises(TransformError) as exc:
        run_readonly_row_query(source, "SELECT length(hex(zeroblob(2000000))) AS n FROM rows")
    assert exc.value.code == "transform_output_too_large"
    assert "体积上限" in exc.value.message
    assert "wide-table" not in exc.value.message

    with pytest.raises(ConnectorError) as wrapped:
        maybe_apply_transform(
            source,
            {"enabled": True, "query": "SELECT hex(zeroblob(1000000)) AS a, hex(zeroblob(1000000)) AS b FROM rows"},
        )
    assert wrapped.value.code == "transform_output_too_large"


def test_rejects_a_second_statement_and_allows_a_semicolon_inside_text():
    with pytest.raises(TransformError) as exc:
        run_readonly_row_query([{"a": 1}], "SELECT 1; SELECT 2")
    assert exc.value.code == "transform_query_invalid"
    assert run_readonly_row_query([{"a": 1}], "SELECT ';' AS mark FROM rows") == [{"mark": ";"}]


def test_output_over_limit_fails_instead_of_truncating():
    with pytest.raises(TransformError) as exc:
        run_readonly_row_query(
            [{"n": 1}],
            "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c WHERE x < 10001) SELECT x FROM c",
            timeout_seconds=5,
        )
    assert exc.value.code == "rows_too_many"


def test_timeout_fails_closed(monkeypatch):
    created = []
    real_mkdtemp = tempfile.mkdtemp

    def tracking_mkdtemp(*args, **kwargs):
        path = real_mkdtemp(*args, **kwargs)
        created.append(path)
        return path

    monkeypatch.setattr("apps.operation_analysis.services.transform.row_query.tempfile.mkdtemp", tracking_mkdtemp)
    with pytest.raises(TransformError) as exc:
        run_readonly_row_query(
            [{"n": 1}],
            "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c WHERE x < 100000000) SELECT COUNT(*) AS n FROM c",
            timeout_seconds=0.2,
        )
    assert exc.value.code == "transform_timeout"
    assert created
    assert all(not Path(path).exists() for path in created)


def test_temp_directory_is_removed_after_success(monkeypatch):
    created = []
    real_mkdtemp = tempfile.mkdtemp

    def tracking_mkdtemp(*args, **kwargs):
        path = real_mkdtemp(*args, **kwargs)
        created.append(path)
        return path

    monkeypatch.setattr("apps.operation_analysis.services.transform.row_query.tempfile.mkdtemp", tracking_mkdtemp)
    assert run_readonly_row_query([{"n": 1}], 'SELECT "n" FROM rows') == [{"n": 1}]
    assert created and all(not Path(path).exists() for path in created)


def test_logs_omit_query_text_and_row_values(caplog):
    caplog.set_level(logging.INFO, logger="operation_analysis")
    run_readonly_row_query([{"n": ROW_SECRET}], 'SELECT "n" FROM rows')
    success = next(record for record in caplog.records if record.msg == "[RowQuery] ok input_rows=%s output_rows=%s")
    assert success.args == (1, 1)
    assert ROW_SECRET not in success.getMessage()
    assert "SELECT" not in success.getMessage()

    caplog.clear()
    with pytest.raises(TransformError):
        run_readonly_row_query([{"n": ROW_SECRET}], SECRET_QUERY)
    assert caplog.records
    for record in caplog.records:
        rendered = record.getMessage()
        assert "SECRET_QUERY_TEXT" not in rendered
        assert ROW_SECRET not in rendered
        assert record.exc_info is None
        assert record.levelno < logging.ERROR


def test_rest_preview_transforms_before_sampling():
    class FakeResponse:
        headers = {"content-length": "128"}

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            yield b'[{"n":1},{"n":2},{"n":3}]'

        def close(self):
            return None

    class FakeClient:
        def request(self, **kwargs):
            return FakeResponse()

    result = RestApiConnectorExecutor(http_client=FakeClient()).preview(
        {"url": "https://example.com/items", "method": "GET"},
        {},
        limit=1,
        transform_config={"enabled": True, "query": 'SELECT "n" * 10 AS n FROM rows ORDER BY "n"'},
    )
    assert result.items == [{"n": 10}]
    assert result.count == 3
    assert result.raw_items == [{"n": 1}]
    assert result.transform_error is None


def test_rest_preview_transform_failure_keeps_raw_sample_and_empties_result():
    class FakeResponse:
        headers = {"content-length": "64"}

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            yield b'[{"n":1},{"n":2}]'

        def close(self):
            return None

    class FakeClient:
        calls = 0

        def request(self, **kwargs):
            FakeClient.calls += 1
            return FakeResponse()

    FakeClient.calls = 0
    result = RestApiConnectorExecutor(http_client=FakeClient()).preview(
        {"url": "https://example.com/items", "method": "GET"},
        {},
        limit=10,
        transform_config={"enabled": True, "query": "SELECT missing FROM rows"},
    )
    assert FakeClient.calls == 1
    assert result.raw_items == [{"n": 1}, {"n": 2}]
    assert result.transform_error["code"] == "transform_query_failed"
    assert result.items == []
    assert result.count == 0


def test_excel_preview_transforms_before_declared_param_filter(monkeypatch):
    rows = [
        {"region": "east", "n": 1},
        {"region": "east", "n": 2},
        {"region": "west", "n": 10},
    ]
    monkeypatch.setattr(
        "apps.operation_analysis.services.excel_materialize.row_probe.read_excel_rows_for_materialize",
        lambda *args, **kwargs: rows,
    )
    result = ExcelConnectorExecutor().preview(
        {"file": object()},
        {},
        limit=10,
        transform_config={
            "enabled": True,
            "query": 'SELECT "region", SUM("n") AS total, (SELECT SUM("n") FROM rows) AS grand FROM rows GROUP BY "region"',
        },
        param_specs=[{"name": "region", "type": "string"}],
        resolved_params={"region": "east"},
    )
    assert result.transform_error is None
    assert result.filter_error is None
    assert result.items == [{"region": "east", "total": 3, "grand": 13}]
    assert result.raw_items == rows


def test_excel_preview_keeps_transformed_rows_when_filter_field_is_missing(monkeypatch):
    source = [{"city": "shanghai", "status": "paid", "amount": 10, "created_at": "2026-07-01"}]
    monkeypatch.setattr(
        "apps.operation_analysis.services.excel_materialize.row_probe.read_excel_rows_for_materialize",
        lambda *args, **kwargs: source,
    )
    result = ExcelConnectorExecutor().preview(
        {"file": object()},
        {},
        limit=10,
        transform_config={
            "enabled": True,
            "query": 'SELECT "city", "status", "amount" FROM rows WHERE "status" = \'paid\' ORDER BY "amount" DESC',
        },
        param_specs=[
            {"name": "city", "type": "string"},
            {"name": "created_at", "type": "timeRange"},
        ],
        resolved_params={
            "city": "shanghai",
            "created_at": ["2026-07-01T00:00:00Z", "2026-07-08T00:00:00Z"],
        },
    )
    payload = result.as_dict()

    assert result.transform_error is None
    assert "transform_error" not in payload
    assert payload["filter_error"] == {
        "code": "excel_filter_field_missing",
        "message": "转换结果里没有这些筛选字段：created_at",
    }
    assert payload["items"] == [{"city": "shanghai", "status": "paid", "amount": 10}]
    assert payload["raw_items"] == source


def test_excel_preview_without_transform_still_rejects_missing_filter_field(monkeypatch):
    monkeypatch.setattr(
        "apps.operation_analysis.services.excel_materialize.row_probe.read_excel_rows_for_materialize",
        lambda *args, **kwargs: [{"city": "shanghai", "status": "paid", "amount": 10}],
    )
    with pytest.raises(ConnectorError) as caught:
        ExcelConnectorExecutor().preview(
            {"file": object()},
            {},
            limit=10,
            transform_config={"enabled": False},
            param_specs=[{"name": "created_at", "type": "timeRange"}],
            resolved_params={"created_at": ["2026-07-01T00:00:00Z", "2026-07-08T00:00:00Z"]},
        )

    assert caught.value.code == "excel_filter_field_missing"
    assert caught.value.message == "数据里没有这些筛选字段：created_at"


def test_excel_runtime_rejects_missing_filter_field(monkeypatch):
    from types import SimpleNamespace

    from apps.operation_analysis.models.excel_materialization_models import ExcelMaterializationSlot
    from apps.operation_analysis.services.excel_materialize.runtime import load_excel_runtime

    slot = SimpleNamespace(
        status=ExcelMaterializationSlot.STATUS_SUCCEEDED,
        transform_enabled=True,
        field_schema=[],
    )
    datasource = SimpleNamespace(
        excel_success_slot=slot,
        excel_candidate_slot=None,
        excel_resubmit_pending=False,
        query_config={},
    )
    monkeypatch.setattr(
        "apps.operation_analysis.services.excel_materialize.runtime.load_slot_result_rows",
        lambda _slot: [{"city": "shanghai", "status": "paid", "amount": 10}],
    )
    specs = [{"name": "created_at", "type": "timeRange"}]
    resolved = {"created_at": ["2026-07-01T00:00:00Z", "2026-07-08T00:00:00Z"]}

    with pytest.raises(ConnectorError) as transformed:
        load_excel_runtime(datasource, param_specs=specs, resolved_params=resolved)
    assert transformed.value.code == "excel_filter_field_missing"
    assert transformed.value.message == "转换结果里没有这些筛选字段：created_at"

    slot.transform_enabled = False
    with pytest.raises(ConnectorError) as plain:
        load_excel_runtime(datasource, param_specs=specs, resolved_params=resolved)
    assert plain.value.message == "数据里没有这些筛选字段：created_at"
