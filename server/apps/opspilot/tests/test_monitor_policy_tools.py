"""监控策略工具：先查再预览，确认后才保存，组规则和单策略不混用。"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from apps.opspilot.metis.llm.agent.tool_execution_planner import _monitor_catalog_hint
from apps.opspilot.metis.llm.tools.monitor.policies import (
    monitor_apply_policy_change,
    monitor_get_policy_group,
    monitor_get_standalone_policy,
    monitor_preview_policy_change,
)

CALLER = {
    "username": "alice",
    "domain": "tenant-a.com",
    "team_id": 12,
    "include_children": False,
}


def _config(extra=None):
    configurable = {"caller_identity": CALLER}
    if extra is not None:
        configurable["extra_config"] = extra
    return {"configurable": configurable}


def _rpc(mocker):
    rpc = mocker.Mock()
    rpc.preview_monitor_policy_change.return_value = {
        "result": True,
        "data": {"summary": "将修改策略组 3 的规则 8", "confirm_token": "token"},
    }
    rpc.apply_monitor_policy_change.return_value = {"result": True, "data": {"id": 8}}
    rpc.get_monitor_policy_group.return_value = {"result": True, "data": {"id": 3, "kind": "policy_group"}}
    rpc.get_standalone_monitor_policy.return_value = {"result": True, "data": {"id": 9, "kind": "standalone"}}
    mocker.patch("apps.opspilot.metis.llm.tools.monitor.utils.MonitorOperationAnaRpc", return_value=rpc)
    return rpc


def test_preview_reaches_monitor_and_does_not_save(mocker):
    rpc = _rpc(mocker)
    result = monitor_preview_policy_change.invoke(
        {"action": "update_group_rule", "payload": {"group_id": 3, "rule_id": 8}},
        config=_config(),
    )
    assert result["success"] is True
    assert "request_user_choice" in result["_next_step_hint"]
    rpc.preview_monitor_policy_change.assert_called_once()
    assert rpc.preview_monitor_policy_change.call_args.kwargs["action"] == "update_group_rule"
    rpc.apply_monitor_policy_change.assert_not_called()


def test_apply_without_confirmation_does_not_call_monitor(mocker):
    rpc = _rpc(mocker)
    result = monitor_apply_policy_change.invoke(
        {"action": "update_standalone", "payload": {"policy_id": 9}, "confirm_token": "token"},
        config=_config(),
    )
    assert result["success"] is False
    assert "不要保存" in result["error"]
    rpc.apply_monitor_policy_change.assert_not_called()


def test_confirmed_apply_uses_the_preview_body(mocker):
    rpc = _rpc(mocker)
    payload = {"policy_id": 9, "threshold": [{"level": "critical", "method": ">", "value": 90}]}
    result = monitor_apply_policy_change.invoke(
        {"action": "update_standalone", "payload": payload, "confirm_token": "token"},
        config=_config({"selected_choice": True, "choice_option": "yes"}),
    )
    assert result["success"] is True
    kwargs = rpc.apply_monitor_policy_change.call_args.kwargs
    assert kwargs["action"] == "update_standalone"
    assert kwargs["payload"] == payload
    assert kwargs["confirm_token"] == "token"


def test_unattended_session_cannot_preview_or_apply(mocker):
    rpc = _rpc(mocker)
    extra = {"unattended": True}
    preview = monitor_preview_policy_change.invoke(
        {"action": "delete_group", "payload": {"group_id": 3}},
        config=_config(extra),
    )
    applied = monitor_apply_policy_change.invoke(
        {"action": "delete_group", "payload": {"group_id": 3}, "confirm_token": "token"},
        config=_config(extra),
    )
    assert preview["success"] is False
    assert applied["success"] is False
    assert "不能修改" in preview["error"]
    rpc.preview_monitor_policy_change.assert_not_called()
    rpc.apply_monitor_policy_change.assert_not_called()


def test_group_and_standalone_use_different_interfaces(mocker):
    rpc = _rpc(mocker)
    group = monitor_get_policy_group.invoke({"group_id": 3}, config=_config())
    standalone = monitor_get_standalone_policy.invoke({"policy_id": 9}, config=_config())
    assert group["data"]["kind"] == "policy_group"
    assert standalone["data"]["kind"] == "standalone"
    rpc.get_monitor_policy_group.assert_called_once()
    rpc.get_standalone_monitor_policy.assert_called_once()
    assert rpc.get_monitor_policy_group.call_args.kwargs["group_id"] == 3
    assert rpc.get_standalone_monitor_policy.call_args.kwargs["policy_id"] == 9
    description = monitor_preview_policy_change.description
    assert "update_group_rule" in description
    assert "update_standalone" in description
    assert "组内规则禁止使用" in description


def test_planner_hints_keep_writes_out_of_unattended_sessions():
    interactive = _monitor_catalog_hint(False)
    unattended = _monitor_catalog_hint(True)
    assert "update_group_rule" in interactive
    assert "update_standalone" in interactive
    assert "monitor_preview_policy_change" in interactive
    assert "update_group_rule" not in unattended
    assert "monitor_apply_policy_change" not in unattended


def test_unattended_tool_list_hides_policy_writes():
    from apps.opspilot.metis.llm.chain.node import ToolsNodes

    node = ToolsNodes()
    preview = MagicMock()
    preview.name = "monitor_preview_policy_change"
    listed = MagicMock()
    listed.name = "monitor_list_policy_groups"
    node.all_tools = [preview, listed]
    request = SimpleNamespace(extra_config={"unattended": True})
    with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
        tools = node._collect_deepagent_tools(request)
    assert [tool.name for tool in tools] == ["monitor_list_policy_groups"]


@pytest.mark.parametrize("channel", ["WECOM_BOT"])
def test_third_party_channel_cannot_apply(mocker, channel):
    rpc = _rpc(mocker)
    result = monitor_apply_policy_change.invoke(
        {"action": "create_standalone", "payload": {"name": "CPU"}, "confirm_token": "token"},
        config=_config({"reply_channel": channel, "selected_choice": True, "choice_option": "yes"}),
    )
    assert result["success"] is False
    rpc.apply_monitor_policy_change.assert_not_called()
