from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from apps.opspilot.metis.llm.common.tool_failure import POLICY_RESULT_MARKER
from apps.opspilot.services.tool_policies.tool_runtime import repeated_successful_tool_denial


def test_repeated_successful_tool_call_is_denied():
    request = type(
        "Req",
        (),
        {
            "tool_call": {"id": "call-2", "name": "alerts_list_alerts", "args": {"keyword": "web-1"}},
            "messages": [
                AIMessage(
                    content="",
                    tool_calls=[{"id": "call-1", "name": "alerts_list_alerts", "args": {"keyword": "web-1"}}],
                ),
                ToolMessage(content='{"success": true}', tool_call_id="call-1", name="alerts_list_alerts"),
            ],
        },
    )()
    denied = repeated_successful_tool_denial(request)
    assert denied is not None
    assert POLICY_RESULT_MARKER in denied.content
    assert denied.tool_call_id == "call-2"


def test_repeated_failed_tool_call_is_allowed():
    args = {"view": "summary", "horizon_days": 5, "metric": "disk_used_percent"}
    request = type(
        "Req",
        (),
        {
            "tool_call": {"id": "call-2", "name": "mlops_predict_timeseries", "args": args},
            "messages": [
                AIMessage(
                    content="",
                    tool_calls=[{"id": "call-1", "name": "mlops_predict_timeseries", "args": args}],
                ),
                ToolMessage(
                    content='{"success": false, "error": "请同时传入 monitor_obj_id、metric、instance_ids"}',
                    tool_call_id="call-1",
                    name="mlops_predict_timeseries",
                ),
            ],
        },
    )()
    assert repeated_successful_tool_denial(request) is None


@pytest.mark.parametrize(
    ("name", "artifact", "answered"),
    [
        ("select_region", {"user_input_request": {"question": "选择地区", "options": ["北区", "南区"]}}, {"tool_input_call_id": "first"}),
        (
            "job_mgmt_run_custom",
            {"job_confirmation": {"id": "proposal-id", "question": "确认执行？", "options": ["确认执行", "取消"]}},
            {"job_confirmation": {"id": "proposal-id"}},
        ),
    ],
)
def test_user_reply_can_resume_same_tool_call_once(name, artifact, answered):
    args = {"target": "example"}
    first_call = {"id": "first", "name": name, "args": args}
    # 空候选和终止提示都可能出现在提问正文中。
    question = ToolMessage(
        name=name,
        tool_call_id="first",
        content=f'{{"ask":true,"data":{{"results":[]}},"message":"不要再次调用 {name}"}}',
        artifact=artifact,
    )
    history = [AIMessage(content="", tool_calls=[first_call]), question, HumanMessage(content="请继续执行下一步")]
    resume = {"id": "resume", "name": name, "args": args}
    extra = {"unattended": True}
    graph_request = SimpleNamespace(extra_config=extra)
    request = SimpleNamespace(
        state={"messages": history}, tool_call=resume, runtime=SimpleNamespace(config={"configurable": {"graph_request": graph_request}})
    )

    completed = ToolMessage(name=name, tool_call_id="resume", content='{"success":true}')

    def assert_still_waiting():
        waiting = repeated_successful_tool_denial(request)
        assert waiting.status == "error"
        assert "仍需用户输入" in waiting.content
        assert "成功" not in waiting.content

    assert_still_waiting()
    extra.clear()
    extra["pending_question"] = {"tool_input_call_id": "another-call", "job_confirmation": {"id": "another-proposal"}}
    assert_still_waiting()
    extra["pending_question"] = answered
    history.append(HumanMessage(content="1"))
    assert repeated_successful_tool_denial(request) is None

    history.extend([AIMessage(content="", tool_calls=[resume]), completed])
    request.tool_call = {"id": "duplicate", "name": name, "args": args}
    denied = repeated_successful_tool_denial(request)
    assert denied.status == "error"
    assert "已用相同参数成功执行过" in denied.content


@pytest.mark.parametrize(
    "state",
    ["matched", "not_clicked", "other_option", "foreign_owner", "different_picker", "other_runtime_target", "generic_ask", "script_confirmation"],
)
def test_bound_target_choice_releases_only_matching_native_picker(state):
    owner = {"username": "reader", "domain": "example", "team_id": 1}
    target = {"source": "node_mgmt", "id": "node-a", "name": "节点 A", "ip": "192.0.2.1"}
    other = {"source": "manual", "id": "node-b", "name": "节点 B", "ip": "192.0.2.2"}
    picked = {**target, "owner": owner}
    target_choices = {"节点 A": target, "节点 B": other}
    targets = [target, other]
    name = "job_mgmt_run_custom"
    artifact = {
        "user_input_request": {"question": "请选择本次作业的执行目标。", "options": ["节点 A", "节点 B", "取消"]},
        "job_target_options": targets,
    }
    extra = {
        "selected_choice": state != "not_clicked",
        "choice_option": "节点 B" if state == "other_option" else "节点 A",
        "pending_question": {"job_target_choice": {"owner": owner, "options": target_choices}, "selected_job_target": picked},
    }
    caller = {**owner, "team_id": 2} if state == "foreign_owner" else owner
    current_target = {**other, "owner": owner} if state == "other_runtime_target" else picked
    if state == "different_picker":
        artifact["job_target_options"] = [target]
    if state == "generic_ask":
        artifact.pop("job_target_options")
    if state == "script_confirmation":
        artifact = {"job_confirmation": {"id": "actual-proposal", "question": "确认运行脚本？", "options": ["确认执行", "取消"]}}
    args = {"target_source": target["source"], "target_ids": target["id"], "script_content": "componentctl status demo"}
    first_call = {"id": "retained-from-history", "name": name, "args": args}
    resumed_call = {**first_call, "id": "new-after-answer"}
    old_question = ToolMessage(name=name, tool_call_id=first_call["id"], content='{"ask":true}', artifact=artifact)
    history = [AIMessage(content="", tool_calls=[first_call]), old_question, HumanMessage(content="节点 A")]
    request = SimpleNamespace(
        tool_call=resumed_call,
        messages=history,
        runtime=SimpleNamespace(
            config={
                "configurable": {
                    "graph_request": SimpleNamespace(extra_config=extra),
                    "caller_identity": caller,
                    "_selected_job_target": current_target,
                }
            }
        ),
    )
    denied = repeated_successful_tool_denial(request)
    if state != "matched":
        assert denied and "仍需用户输入" in denied.content
        return
    assert denied is None
    # Picking the host cannot satisfy the subsequently issued script confirmation.
    preview = ToolMessage(
        name=name,
        tool_call_id=resumed_call["id"],
        content='{"ask":true}',
        artifact={
            "job_confirmation": {"id": "new-proposal", "question": "确认运行脚本？", "options": ["确认执行", "取消"]},
        },
    )
    history.extend([AIMessage(content="", tool_calls=[resumed_call]), preview])
    request.tool_call = {**resumed_call, "id": "no-script-approval"}
    denied = repeated_successful_tool_denial(request)
    assert denied and "仍需用户输入" in denied.content
    history[-1] = ToolMessage(name=name, tool_call_id=resumed_call["id"], content='{"task_id":25,"status":"成功"}', artifact={"task_id": 25})
    denied = repeated_successful_tool_denial(request)
    assert denied and "已用相同参数成功执行过" in denied.content


@pytest.mark.parametrize(
    ("choice_keys", "batch_keys", "released"),
    [
        (["节点 A", "节点 B"], ["节点 A", "节点 B"], True),
        (["节点 A"], ["节点 A", "节点 B"], False),
        (["节点 A", "节点 A"], ["节点 A", "节点 B"], False),
        (["节点 B", "节点 C"], ["节点 A", "节点 B"], False),
        (["节点 A", "节点 C"], ["节点 A", "节点 C"], False),
    ],
)
def test_native_job_picker_requires_every_selected_batch_key(choice_keys, batch_keys, released):
    owner = {"username": "reader", "domain": "example", "team_id": 1}
    rows = {
        "节点 A": {"source": "node_mgmt", "id": "A", "name": "节点 A", "ip": "192.0.2.1"},
        "节点 B": {"source": "node_mgmt", "id": "B", "name": "节点 B", "ip": "192.0.2.2"},
        "节点 C": {"source": "manual", "id": "C", "name": "节点 C", "ip": "192.0.2.3"},
    }
    selected = {"owner": owner, "source": "node_mgmt", "targets": [rows[key] for key in batch_keys]}
    extra = {
        "selected_choice": True,
        "choice_option": choice_keys[0],
        "choice_options": choice_keys,
        "pending_question": {"job_target_choice": {"owner": owner, "options": rows}, "selected_job_target": selected},
    }
    name = "job_mgmt_run_custom"
    previous = {"id": "issued", "name": name, "args": {"target_source": "node_mgmt", "target_ids": "A,B", "script_content": "test -f /tmp/example"}}
    artifact = {"user_input_request": {"question": "请选择目标", "options": list(rows)}, "job_target_options": list(rows.values())}
    history = [AIMessage(content="", tool_calls=[previous]), ToolMessage(name=name, tool_call_id="issued", content='{"ask":true}', artifact=artifact)]
    request = SimpleNamespace(
        tool_call={**previous, "id": "retry"},
        messages=[*history, HumanMessage(content="选择了节点")],
        runtime=SimpleNamespace(
            config={
                "configurable": {
                    "caller_identity": owner,
                    "graph_request": SimpleNamespace(extra_config=extra),
                    "_selected_job_target": selected,
                }
            }
        ),
    )
    result = repeated_successful_tool_denial(request)
    if released:
        assert result is None
    else:
        assert result and "仍需用户输入" in result.content


def test_unmarked_result_with_question_in_content_still_counts_as_completed():
    name = "read_document"
    args = {"id": "example"}
    request = SimpleNamespace(
        tool_call={"id": "retry", "name": name, "args": args},
        messages=[
            AIMessage(content="", tool_calls=[{"id": "first", "name": name, "args": args}]),
            ToolMessage(name=name, tool_call_id="first", content='{"ask":true,"question":"选择地区","options":["北区","南区"]}'),
        ],
    )
    denied = repeated_successful_tool_denial(request)
    assert denied is not None
    assert "已用相同参数成功执行过" in denied.content
