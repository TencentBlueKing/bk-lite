import pytest

from apps.operation_analysis.services.datasource_preview.base import ConnectorError
from apps.operation_analysis.services.datasource_preview.rest_api import MAX_TRANSFORM_ROWS, RestApiConnectorExecutor, maybe_apply_transform
from apps.operation_analysis.services.transform.config import prepare_transform_config
from apps.operation_analysis.services.transform.errors import TransformError


def test_maybe_apply_transform_skips_when_disabled():
    rows = [{"a": 1}]
    assert maybe_apply_transform(rows, {"enabled": False, "script": "x"}) is rows


def test_maybe_apply_transform_rejects_legacy_python():
    with pytest.raises(ConnectorError) as exc:
        maybe_apply_transform(
            [{"a": 1}],
            {"enabled": True, "language": "python", "script": "def transform(rows, params):\n  return rows"},
        )
    assert exc.value.code == "transform_legacy_python"


def test_prepare_transform_config_drops_python_after_query_or_disable():
    saved = prepare_transform_config(
        {"enabled": True, "query": "SELECT 1", "script": "def transform(rows, params):\n return rows", "language": "python"},
        "rest_api",
    )
    assert saved == {"enabled": True, "query": "SELECT 1"}
    disabled = prepare_transform_config(
        {"enabled": False, "script": "def transform(rows, params):\n return rows"},
        "excel",
    )
    assert disabled == {"enabled": False, "query": ""}
    assert prepare_transform_config(
        {"enabled": True, "script": "def transform(rows, params):\n return rows"},
        "mysql",
    ) == {"enabled": False, "query": ""}


def test_prepare_transform_config_rejects_enabled_python_without_query():
    with pytest.raises(ValueError) as exc:
        prepare_transform_config(
            {"enabled": True, "language": "python", "script": "def transform(rows, params):\n return rows"},
            "rest_api",
        )
    assert exc.value.code == "transform_legacy_python"


def test_rest_preview_uses_injected_executor_for_the_query_only():
    class FakeResponse:
        headers = {"content-length": "32"}

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            yield b'[{"n":1}]'

        def close(self):
            return None

    class FakeClient:
        def request(self, **kwargs):
            return FakeResponse()

    class FakeTransform:
        def execute(self, rows, query):
            assert rows == [{"n": 1}]
            assert query == "SELECT 1 AS n"
            return [{"n": 7}]

    result = RestApiConnectorExecutor(http_client=FakeClient(), transform_executor=FakeTransform()).preview(
        {"url": "https://example.com/items", "method": "GET"},
        {},
        limit=10,
        transform_config={"enabled": True, "query": "SELECT 1 AS n"},
    )
    assert result.items == [{"n": 7}]


def test_injected_executor_error_becomes_connector_error():
    class Boom:
        def execute(self, rows, query):
            raise TransformError("查询执行失败", code="transform_query_failed", status_code=400)

    with pytest.raises(ConnectorError) as exc:
        maybe_apply_transform([{"a": 1}], {"enabled": True, "query": "SELECT 1"}, transform_executor=Boom())
    assert exc.value.code == "transform_query_failed"


def test_rest_preview_rejects_more_than_max_rows_before_transform():
    payload = "[" + ",".join(['{"n":%d}' % i for i in range(MAX_TRANSFORM_ROWS + 1)]) + "]"

    class FakeResponse:
        headers = {}

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            yield payload.encode("utf-8")

        def close(self):
            return None

    class FakeClient:
        def request(self, **kwargs):
            return FakeResponse()

    class FakeTransform:
        def execute(self, *args, **kwargs):
            raise AssertionError("should not transform oversized input")

    with pytest.raises(ConnectorError) as exc:
        RestApiConnectorExecutor(http_client=FakeClient(), transform_executor=FakeTransform()).preview(
            {"url": "https://example.com/big"},
            {},
            limit=10,
        )

    assert exc.value.code == "rest_rows_too_many"
