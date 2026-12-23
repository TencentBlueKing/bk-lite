import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import ToolMessage
from langchain_core.tools import tool

from apps.opspilot.metis.llm.middleware.job_confirmation import JOB_TOOL, ToolCallReplayMiddleware
from apps.opspilot.services.job_tool_service import job_followup_receipt


@tool(JOB_TOOL)
def job_mgmt_run_custom(script_content: str = ""):
    """旧作业执行名，仅用于回放中间件。"""
    return script_content


SCOPE = {"target_source": "manual", "target_ids": "19"}
QUERY = "componentctl status widget"
GOAL = ["重启 widget 并核验运行状态"]


def receipt(task_id, status, stdout):
    return ToolMessage(
        name=JOB_TOOL,
        tool_call_id="receipt",
        content=json.dumps(
            {
                "task_id": task_id,
                "status": "成功" if status == "success" else "失败",
                "execution_status": status,
                "targets": [{"name": "节点甲", "ip": "192.0.2.19", "stdout": stdout, "stderr": "", "exit_code": int(status == "failed")}],
            }
        ),
        artifact={"task_id": task_id, "execution_status": status},
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("check_status", ["success", "failed"])
@pytest.mark.parametrize("other_query", [False, True])
async def test_failed_operation_can_only_offer_one_new_same_target_read_only_review(check_status, other_query):
    probe_args = {**SCOPE, "script_type": "shell", "script_content": QUERY, "prepare_followup": True}
    preparation = ToolCallReplayMiddleware(JOB_TOOL, probe_args, user_requests=GOAL)
    preparation._remember_job_receipt(receipt(114, "success", "widget RUNNING pid 4061"))
    if other_query:
        alternative = ToolCallReplayMiddleware(
            JOB_TOOL,
            {**probe_args, "script_content": "componentctl status other"},
            user_requests=GOAL,
            followup_state=preparation.task.model_dump(),
        )
        alternative._remember_job_receipt(receipt(113, "success", "other RUNNING pid 4060"))
        preparation = alternative
    mutation_args = {**SCOPE, "script_type": "shell", "script_content": "componentctl restart widget", "verification_script": QUERY}
    middleware = ToolCallReplayMiddleware(
        JOB_TOOL,
        mutation_args,
        user_requests=GOAL,
        followup_state={
            **preparation.task.model_dump(),
            "attempts": 9,
            "supplements": 2,
            "verification_only": True,
            "post_change_query": QUERY if other_query else "",
        },
    )
    request = SimpleNamespace(model=object(), messages=[], tools=[job_mgmt_run_custom])

    async def unexpected_model_call(_):
        pytest.fail("实际变更后不再生成草稿")

    mutation_call = (await middleware.awrap_model_call(request, unexpected_model_call)).result[0].tool_calls[0]

    async def mutation(_):
        return receipt(115, "failed", "widget RUNNING pid 4090")

    await middleware.awrap_tool_call(SimpleNamespace(tool_call=mutation_call), mutation)
    proposal = (await middleware.awrap_model_call(request, unexpected_model_call)).result[0].tool_calls[0]
    assert {key: proposal["args"][key] for key in probe_args} == probe_args
    assert not {"verification_script", "diagnostic_script", "transition_probe"} & proposal["args"].keys()

    async def offer_review(req):
        origin = job_followup_receipt.get()
        assert origin.task_id == 115 and origin.post_change_check
        return ToolMessage(name=JOB_TOOL, tool_call_id=req.tool_call["id"], content="待确认", artifact={"job_confirmation": {"id": "new-card"}})

    card = await middleware.awrap_tool_call(SimpleNamespace(tool_call=proposal), offer_review)
    assert card.artifact["job_confirmation"]["id"] == "new-card"
    state = card.artifact["job_followup_state"]
    assert state["attempts"] == 10 and state["supplements"] == 2 and state["post_change_check_origin"] == 115

    resumed = ToolCallReplayMiddleware(JOB_TOOL, proposal["args"], user_requests=GOAL, followup_state=state)
    check_call = (await resumed.awrap_model_call(request, unexpected_model_call)).result[0].tool_calls[0]

    async def read_only_review(req):
        assert req.tool_call["args"] == proposal["args"]
        assert job_followup_receipt.get() is None
        return receipt(116, check_status, "widget RUNNING pid 4090")

    await resumed.awrap_tool_call(SimpleNamespace(tool_call=check_call), read_only_review)
    final = (await resumed.awrap_model_call(request, unexpected_model_call)).result[0]
    assert not final.tool_calls
    assert "原作业 #115" in final.content and "当前状态" in final.content and "没有再次执行变更" in final.content
    assert "widget RUNNING pid 4090" in final.content
