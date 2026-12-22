from types import SimpleNamespace

from rest_framework.response import Response


def test_skill_tools_list_includes_builtin_monitor_tool(mocker):
    from apps.opspilot.viewsets.llm_view import SkillToolsViewSet

    viewset = SkillToolsViewSet()
    request = SimpleNamespace(user=SimpleNamespace(locale="en"))

    mocker.patch(
        "apps.core.utils.viewset_utils.AuthViewSet.list",
        return_value=Response([{"name": "custom-tool"}]),
    )

    response = SkillToolsViewSet.list.__wrapped__(viewset, request)

    assert response.status_code == 200
    monitor_tool = next(item for item in response.data if item["name"] == "monitor")
    assert monitor_tool["params"]["kwargs"] == []
    for name in ("cmdb", "alerts", "log"):
        tool = next(item for item in response.data if item["name"] == name)
        assert tool["params"]["kwargs"] == []
        assert tool["params"]["url"] == f"langchain:{name}"


def test_catalog_and_chat_keep_saved_tools_first_and_share_builtin_order(mocker):
    from apps.opspilot.services import chat_service
    from apps.opspilot.viewsets.llm_view import SkillToolsViewSet

    saved = {"id": 30, "name": "monitor", "display_name": "Saved monitor"}
    mocker.patch("apps.core.utils.viewset_utils.AuthViewSet.list", return_value=Response([saved]))
    request = SimpleNamespace(user=SimpleNamespace(locale="en"))
    catalog = SkillToolsViewSet.list.__wrapped__(SkillToolsViewSet(), request).data
    assert catalog[0] == {"id": 30, "name": "monitor", "display_name": "Saved monitor"}
    assert [row["id"] for row in catalog[1:]] == [-5, -7, -8, -9, -1, -2, -3, -4, -10, -11, -12, -13]

    mocker.patch.object(chat_service.SkillTools.objects, "filter", return_value=[SimpleNamespace(**saved, is_build_in=False)])
    mocker.patch.object(chat_service, "bind_chat_tools", side_effect=lambda tools, skill_id: tools)
    selected = [{"id": row["id"], "name": row["name"]} for row in reversed(catalog)]
    selected.append({"id": -6, "name": "monitor"})
    chat = {"execution_id": "test"}
    chat_service.ChatService._process_tools_and_extra_config({"tools": selected}, chat, {})

    assert [tool["name"] for tool in chat["tools_servers"]] == [row["name"] for row in catalog]
