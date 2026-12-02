"""IT 服务台 Python 集成与独立转换服务的调用契约。"""

from types import SimpleNamespace

import pytest

from apps.itsm.services.transform_executor import TransformExecutor
from apps.operation_analysis.services.transform.errors import TransformError


@pytest.mark.parametrize(
    ("base_url", "token", "code"),
    [
        ("", "secret", "transform_runner_unavailable"),
        ("https://runner.example", "", "transform_runner_misconfigured"),
    ],
)
def test_python_integration_requires_independent_runner(base_url, token, code):
    executor = TransformExecutor(base_url=base_url, token=token)

    with pytest.raises(TransformError) as exc:
        executor.execute([{"value": 1}], {}, "def transform(rows, params): return rows")

    assert exc.value.code == code


def test_python_integration_sends_rows_to_runner_and_reads_result():
    requests = []

    def request(method, url, **kwargs):
        requests.append((method, url, kwargs))
        return SimpleNamespace(
            status_code=200,
            content=b'{"rows":[{"value":2}]}',
            json=lambda: {"rows": [{"value": 2}]},
        )

    executor = TransformExecutor(base_url="https://runner.example/", token="secret", request_func=request)
    result = executor.execute(
        [{"value": 1}],
        {"rate": 2},
        "def transform(rows, params): return rows",
        org_id="domain.com",
        request_id="itsm-42",
    )

    assert result == [{"value": 2}]
    assert requests[0][0:2] == ("POST", "https://runner.example/v1/transform")
    assert requests[0][2]["json"]["request_id"] == "itsm-42"
    assert requests[0][2]["json"]["rows"] == [{"value": 1}]
    assert requests[0][2]["headers"]["Authorization"] == "Bearer secret"
