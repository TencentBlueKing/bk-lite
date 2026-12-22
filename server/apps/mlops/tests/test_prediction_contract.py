"""非流式推理的 HTTP 请求结构与失败日志。"""

import logging
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from apps.mlops.views import prediction

pytestmark = pytest.mark.unit


@pytest.fixture(
    params=[
        ("classification", "Classification", "texts"),
        ("anomaly_detection", "AnomalyDetection", "data"),
        ("image_classification", "ImageClassification", "images"),
    ]
)
def endpoint(request, monkeypatch):
    suffix, prefix, field = request.param
    module = import_module(f"apps.mlops.views.{suffix}")
    view = getattr(module, f"{prefix}ServingViewSet")()
    view.get_object = lambda: SimpleNamespace(id=17, container_info={"port": 9000})
    user = SimpleNamespace(locale="en", permission={"mlops": {f"{suffix}-Predict"}})
    data = {field: ["PRIVATE_PREDICTION_SENTINEL"], "config": {"key": "PRIVATE_CONFIG_SENTINEL"}}
    http_request = SimpleNamespace(user=user, data=data)
    url = "http://test.invalid/PRIVATE_URL_SENTINEL"
    post = Mock()
    records = []
    monkeypatch.setattr(module, "build_predict_url", lambda **kwargs: url)
    monkeypatch.setattr(module.requests, "post", post)
    monkeypatch.setattr(prediction.logger, "handle", records.append)

    def call():
        result = view.predict(http_request, pk=17)
        expected = {field: data[field]} if field == "data" else data
        post.assert_called_once_with(url, json=expected, timeout=60, headers={"Content-Type": "application/json"})
        assert all("PRIVATE_" not in logging.Formatter().format(record) for record in records)
        return result

    return prefix, field, post, records, call


@pytest.mark.parametrize("http_error", [True, False])
def test_prediction_rejection_preserves_upstream_details_only_in_response(endpoint, http_error):
    prefix, field, post, records, call = endpoint
    reply = {"success": False, "error": {"message": "PRIVATE_ERROR_SENTINEL", "code": "PRIVATE_CODE_SENTINEL", "details": [1]}}
    post.return_value = Mock(status_code=422 if http_error else 200, text="PRIVATE_RESPONSE_SENTINEL")
    post.return_value.json.return_value = reply
    result = call()
    if not http_error and field == "images":
        assert result.status_code == 200 and result.data == reply
        assert not records
        return
    (record,) = records
    assert record.levelno == logging.ERROR
    assert record.exc_info is None
    if http_error:
        assert result.status_code == 422
        assert result.data["detail"] == "PRIVATE_RESPONSE_SENTINEL"
        assert record.msg == "event=mlops_prediction_rejected prefix=%s serving_id=%s failed_stage=http error_type=UpstreamStatus status=%s"
        assert record.args == (prefix, 17, 422)
        assert (
            record.getMessage()
            == f"event=mlops_prediction_rejected prefix={prefix} serving_id=17 failed_stage=http error_type=UpstreamStatus status=422"
        )
    else:
        assert result.status_code == 400
        assert result.data == {"error": "PRIVATE_ERROR_SENTINEL", "error_code": "PRIVATE_CODE_SENTINEL", "details": [1]}
        assert record.msg == "event=mlops_prediction_rejected prefix=%s serving_id=%s failed_stage=result error_type=BusinessError"
        assert record.args == (prefix, 17)
        assert record.getMessage() == f"event=mlops_prediction_rejected prefix={prefix} serving_id=17 failed_stage=result error_type=BusinessError"


@pytest.mark.parametrize(
    "error_class,stage,status",
    [
        (requests.Timeout, "predict_timeout", 504),
        (requests.ConnectionError, "predict_connect", 503),
        (requests.RequestException, "predict_request", 500),
        (RuntimeError, "predict", 500),
    ],
)
def test_prediction_exception_owns_one_safe_traceback(endpoint, error_class, stage, status):
    prefix, field, post, records, call = endpoint
    error = error_class("PRIVATE_TRANSPORT_SENTINEL")
    post.side_effect = error
    result = call()
    assert result.status_code == status
    assert result.data["error"]
    if field == "images" and stage == "predict_request":
        stage = "predict"
    (record,) = records
    assert record.levelno == logging.ERROR
    assert record.msg == "event=mlops_serving_failed prefix=%s serving_id=%s failed_stage=%s error_type=%s"
    assert record.args == (prefix, "17", stage, error_class.__name__)
    assert record.getMessage() == f"event=mlops_serving_failed prefix={prefix} serving_id=17 failed_stage={stage} error_type={error_class.__name__}"
    assert record.exc_info[2] is error.__traceback__ is not None
    assert record.exc_info[1] is not error
