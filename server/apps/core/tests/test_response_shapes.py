import json

import pytest
from django.http import JsonResponse
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from apps.core.utils.drf_response import drf_coded_detail, drf_coded_message, drf_detail, drf_error
from apps.core.utils.web_utils import WebUtils, json_failure, json_success


@pytest.mark.parametrize("value", [None, False, 0, "", [], {"原因": ["字段错误"]}])
def test_json_envelopes_preserve_falsy_values_and_legacy_status(value):
    for make_response, expected in (
        (json_success, {"result": True, "data": value}),
        (json_failure, {"result": False, "message": value}),
    ):
        original = JsonResponse(expected)
        actual = make_response(value)
        assert type(actual) is JsonResponse
        assert actual.status_code == 200
        assert actual.content == original.content
        assert actual.headers == original.headers
        assert make_response(value, status=422).status_code == 422


@pytest.mark.parametrize("make_response, status", [(WebUtils.response_401, 401), (WebUtils.response_403, 403)])
def test_permission_errors_keep_status_and_two_fields(make_response, status):
    response = make_response("权限不足")
    assert response.status_code == status
    assert json.loads(response.content) == {"result": False, "message": "权限不足"}


@pytest.mark.parametrize(
    "make_response,args,expected",
    [
        (drf_detail, (None,), {"detail": None}),
        (drf_error, (["错误"],), {"error": ["错误"]}),
        (drf_coded_detail, (0, {"id": ["缺失"]}), {"code": 0, "detail": {"id": ["缺失"]}}),
        (drf_coded_message, ("not_found", ""), {"code": "not_found", "message": ""}),
    ],
)
def test_drf_envelopes_keep_renderer_selection_and_field_order(make_response, args, expected):
    response = make_response(*args, status=409)
    assert type(response) is Response
    assert not response.is_rendered
    assert response.status_code == 409
    response.accepted_renderer = JSONRenderer()
    response.accepted_media_type = "application/json"
    response.renderer_context = {}
    assert response.render().content == JSONRenderer().render(expected)
