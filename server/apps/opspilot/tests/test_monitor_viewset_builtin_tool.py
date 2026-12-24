from types import SimpleNamespace

from rest_framework.response import Response


def test_skill_tools_list_includes_http_and_mlops_without_monitor(mocker):
    from apps.opspilot.viewsets.llm_view import SkillToolsViewSet

    viewset = SkillToolsViewSet()
    request = SimpleNamespace(user=SimpleNamespace(locale="en"))

    mocker.patch(
        "apps.core.utils.viewset_utils.AuthViewSet.list",
        return_value=Response([{"name": "custom-tool"}]),
    )

    response = SkillToolsViewSet.list.__wrapped__(viewset, request)

    assert response.status_code == 200
    assert all(item.get("name") != "monitor" for item in response.data)
    http_tool = next(item for item in response.data if item["name"] == "openapi_http")
    assert http_tool["params"]["kwargs"] == []
    assert http_tool["params"]["url"] == "langchain:openapi_http"
    assert http_tool["description"].strip() == "Call the platform's internal OpenAPI based on the current user's permissions."
    mlops_tool = next(item for item in response.data if item["name"] == "mlops")
    assert mlops_tool["params"]["url"] == "langchain:mlops"
    assert all(item.get("name") != "job_mgmt" for item in response.data)
