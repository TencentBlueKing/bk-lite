import asyncio
import json
import os
import subprocess
from types import SimpleNamespace

import pytest
from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables.config import var_child_runnable_config
from pydantic import ValidationError

from apps.opspilot.metis.llm.middleware.job_confirmation import JOB_TOOL, ToolCallReplayMiddleware
from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom
from apps.opspilot.tests.test_job_followup_semantics import probe_receipt


def scoped_probe_receipt(task_id, output):
    receipt = probe_receipt(task_id, output)
    payload = json.loads(receipt.content)
    payload["targets"][0].update({"name": "节点甲", "ip": "192.0.2.19"})
    receipt.content = json.dumps(payload)
    return receipt


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("script", "output"),
    [
        ("command -v componentctl\npgrep -c widget", "/usr/bin/componentctl\n1"),
        ("printf '%s\\n' 'widget RUNNING generation=4'", "widget RUNNING generation=4"),
        ("componentctl status widget || printf '%s\\n' 'widget RUNNING generation=4'", "widget RUNNING generation=4"),
    ],
)
async def test_unproven_initial_receipt_only_allows_a_read_only_probe(script, output):
    scope = {"target_source": "manual", "target_ids": "19"}
    initial = {**scope, "script_type": "shell", "script_content": script, "prepare_followup": True}
    middleware = ToolCallReplayMiddleware(
        JOB_TOOL, initial, user_requests=["重启 widget 并核验运行状态"], followup_state={"scope": scope, "execution_evidence_required": True}
    )
    middleware._remember_job_receipt(scoped_probe_receipt(31, output))
    calls = []
    probe = "componentctl status widget"

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                calls.append(schema.__name__)
                if schema.__name__ == "JobProbeReview":
                    return schema(read_only=True, obtains_missing_fact=True, necessary_before_draft=False, reason="取得原生状态")
                definitions = schema.model_json_schema()["$defs"]
                assert set(definitions["JobEvidenceDraft"]["properties"]) == {"script_content", "name"}
                assert "JobScriptRevision" not in definitions and "JobReadOnlyProposal" not in definitions
                return schema(proposal={"script_content": probe})

            return SimpleNamespace(ainvoke=ainvoke)

    async def handler(_):
        pytest.fail("只有受限结构化补查草稿可以续接")

    request = SimpleNamespace(model=Model(), messages=[], override=lambda **kwargs: SimpleNamespace(**kwargs))
    result = (await middleware._choose_followup(request, handler, job_mgmt_run_custom)).result[-1]
    assert calls == ["JobFollowupDecision", "JobProbeReview"]
    assert result.tool_calls[0]["args"] == {**initial, "script_content": probe}
    assert middleware.task.attempts == 1


@pytest.mark.asyncio
async def test_bound_multi_command_receipt_can_inform_an_ordinary_operation_without_ownership_proof():
    from apps.opspilot.tests.test_job_followup_semantics import verdict

    scope = {"target_source": "manual", "target_ids": "19"}
    initial = {**scope, "script_type": "shell", "prepare_followup": True, "script_content": "printf '%s\\n' directory\nls -ld /work"}
    middleware = ToolCallReplayMiddleware(JOB_TOOL, initial, user_requests=["在 /work 下建立 results 目录并确认它存在"])
    output = "directory\ndrwx------ 1 app app 4096 Dec  4 12:34 /work"
    middleware._remember_job_receipt(scoped_probe_receipt(31, output))
    operation = {
        "script_type": "shell",
        "prepare_followup": False,
        "script_content": "mkdir /work/results",
        "verification_script": "test -d /work/results",
    }
    calls = []

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                calls.append(schema.__name__)
                if schema.__name__ == "JobFollowupDecision":
                    assert "JobEvidenceDraft" not in schema.model_json_schema()["$defs"]
                    receipt = json.loads(messages[0].content)["receipt"]
                    assert receipt["targets"][0]["stdout"] == output
                    return schema(proposal=operation)
                assert schema.__name__ == "ScopedJobFollowupReview"
                return schema(**verdict(evidence=[2]))

            return SimpleNamespace(ainvoke=ainvoke)

    request = SimpleNamespace(model=Model(), messages=[])
    result = (await middleware._choose_followup(request, None, job_mgmt_run_custom)).result[-1]
    assert calls == ["JobFollowupDecision", "ScopedJobFollowupReview"]
    assert result.tool_calls[0]["args"] == {**scope, **operation}


@pytest.mark.asyncio
async def test_supplement_repair_omits_unproven_config_before_requesting_confirmation():
    scope = {"target_source": "manual", "target_ids": "19"}
    initial = {**scope, "script_type": "shell", "script_content": "ps -o pid,ppid,comm -C widget", "prepare_followup": True}
    middleware = ToolCallReplayMiddleware(
        JOB_TOOL,
        initial,
        user_requests=["重启 widget 并核验运行状态"],
        followup_state={
            "scope": scope,
            "attempts": 3,
            "supplements": 1,
            "execution_evidence_required": True,
        },
    )
    middleware._remember_job_receipt(scoped_probe_receipt(31, "218 21 widget\n21 1 component-manager"))
    guessed = "componentctl -c /etc/unobserved.conf status widget"
    safe = "componentctl status widget"
    drafted, reviewed = [], []

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                if schema.__name__ == "JobProbeReview":
                    reviewed.append(json.loads(messages[1].content)["candidate"]["script_content"])
                    return schema(read_only=True, obtains_missing_fact=True, necessary_before_draft=True, reason="读取真实状态")
                assert "JobEvidenceDraft" in schema.model_json_schema()["$defs"]
                if drafted:
                    review = json.loads(messages[-2].content)
                    assert review["unexecuted_draft"]["script_content"] == guessed
                    assert "配置" in review["review_feedback"]
                drafted.append(safe if drafted else guessed)
                return schema(proposal={"script_content": drafted[-1]})

            return SimpleNamespace(ainvoke=ainvoke)

    async def handler(_):
        pytest.fail("补查修订只允许受限结构化生成")

    request = SimpleNamespace(model=Model(), messages=[], override=lambda **kwargs: SimpleNamespace(**kwargs))
    result = (await middleware._choose_followup(request, handler, job_mgmt_run_custom)).result[-1]
    assert drafted == [guessed, safe] and reviewed == [safe]
    assert result.tool_calls[0]["args"] == {**initial, "script_content": safe}

    async def issue_card(req):
        assert req.tool_call["args"]["script_content"] == safe
        return ToolMessage(name=JOB_TOOL, tool_call_id=req.tool_call["id"], content="待确认", artifact={"job_confirmation": {"id": "new-card"}})

    card = await middleware.awrap_tool_call(SimpleNamespace(tool_call=result.tool_calls[0]), issue_card)
    assert card.artifact["job_followup_state"]["supplements"] == 2
    assert card.artifact["job_followup_state"]["same_probe_retry_issued"] is False
    assert card.artifact["job_followup_state"]["attempts"] == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["verification_syntax", "missing_transition_and_verification", "out_of_scope_patch"])
async def test_draft_repairs_only_the_failed_shell_sections(failure):
    from apps.opspilot.tests.test_job_followup_semantics import verdict

    scope = {"target_source": "manual", "target_ids": "19"}
    original = {**scope, "script_type": "shell", "script_content": "componentctl status widget", "prepare_followup": True}
    middleware = ToolCallReplayMiddleware(
        JOB_TOOL,
        original,
        user_requests=["发布 widget，核验就绪和代次"],
        followup_state={
            "scope": scope,
            "attempts": 8,
            "supplements": 1,
            "execution_evidence_required": True,
        },
    )
    middleware._remember_job_receipt(scoped_probe_receipt(31, "widget RUNNING generation=4"))
    base = {"script_type": "shell", "prepare_followup": False, "script_content": "componentctl publish widget", "timeout": 45}
    bad_shell = "if componentctl ready widget; then\n  printf '%s\\n' ready"
    verification = "componentctl ready widget"
    transition = "componentctl generation widget"
    if failure == "missing_transition_and_verification":
        initial = {**base, "verification_script": "echo ready"}
        patch = {"verification_script": verification, "transition_probe": transition}
    else:
        initial = {**base, "verification_script": bad_shell, "transition_probe": transition}
        patch = {"verification_script": verification}
    drafts, reviewed = [], []

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                if schema.__name__ == "SupplementalProbeResult":
                    return schema(target_1_evidence=1, target_1_object="widget")
                if "proposal" in schema.model_fields:
                    drafts.append(schema.model_json_schema()["$defs"])
                    if len(drafts) == 1:
                        return schema(proposal=initial)
                    if "JobSectionRepair" not in drafts[-1]:
                        # Returning a broken full draft here must fail the section-only assertions.
                        return schema(proposal={**initial, "verification_script": bad_shell, "transition_probe": transition})
                    assert set(drafts[-1]["JobSectionRepair"]["properties"]) == set(patch)
                    if failure == "out_of_scope_patch":
                        return schema(proposal={**patch, "target_ids": "20", "script_content": "componentctl publish other"})
                    with pytest.raises(ValidationError):
                        schema(proposal={**patch, "target_ids": "20", "script_content": "componentctl publish other"})
                    return schema(proposal=patch)
                candidate = json.loads(messages[-1].content)["candidate"]
                reviewed.append(candidate)
                return schema(
                    **{**verdict(evidence=[1], verification_ok=candidate["verification_script"] == verification), "requires_transition": True}
                )

            return SimpleNamespace(ainvoke=ainvoke)

    async def handler(_):
        pytest.fail("此路径不应额外调用普通起草")

    request = SimpleNamespace(model=Model(), messages=[], override=lambda **kwargs: SimpleNamespace(**kwargs))
    result = (await middleware._choose_followup(request, handler, job_mgmt_run_custom)).result[-1]
    if failure == "out_of_scope_patch":
        assert len(drafts) == 3 and middleware.task.attempts == 11
        assert not result.tool_calls and not reviewed
        assert "结构化结果不符合字段要求" in result.content
        return
    assert len(drafts) == 2 and middleware.task.attempts == 10
    expected = {**scope, **initial, **patch}
    assert reviewed[-1] == expected
    assert result.tool_calls[0]["args"] == expected


@pytest.mark.asyncio
async def test_read_only_collection_stays_read_only_during_shell_section_repair():
    from apps.opspilot.services.job_followup_evidence import record_followup_evidence

    scope = {"target_source": "manual", "target_ids": "19"}
    prior_probe = {**scope, "script_content": "uname -s", "prepare_followup": True}
    evidence = record_followup_evidence({}, receipt=json.loads(scoped_probe_receipt(30, "Linux").content), executed_args=prior_probe)
    original = {**scope, "script_type": "shell", "script_content": "system-config-collector --summary", "prepare_followup": False}
    middleware = ToolCallReplayMiddleware(JOB_TOOL, original, user_requests=["采集节点实际内存配置"], followup_state={"scope": scope, "evidence": evidence})
    failed = scoped_probe_receipt(31, "")
    payload = {**json.loads(failed.content), "status": "失败", "execution_status": "failed"}
    payload["targets"][0].update({"exit_code": 127, "stderr": "system-config-collector: not found"})
    middleware._remember_job_receipt(
        failed.model_copy(update={"content": json.dumps(payload), "artifact": {"task_id": 31, "execution_status": "failed"}})
    )
    draft = {
        "script_type": "shell",
        "script_content": "if test -r /proc/meminfo; then\n  cat /proc/meminfo",
        "name": "读取内存配置",
        "prepare_followup": False,
        "read_only_collection": True,
    }
    corrected = "if test -r /proc/meminfo; then\n  cat /proc/meminfo\nelse\n  exit 1\nfi"
    expected = {key: value for key, value in {**draft, **scope, "script_content": corrected}.items() if key != "read_only_collection"}
    repaired, reviewed = [], []

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                if schema.__name__ == "JobFollowupDecision":
                    schemas = schema.model_json_schema()["$defs"]
                    repaired.append(set(schemas["JobSectionRepair"]["properties"]))
                    assert "语法" in json.loads(messages[-2].content)["review_feedback"]
                    return schema(proposal={"script_content": corrected})
                assert schema.__name__ == "JobReadOnlyCollectionReview"
                reviewed.append(json.loads(messages[-1].content)["candidate"])
                return schema(read_only=True, collects_requested_data=True, reason="读取实际内存配置，保留读取失败")

            return SimpleNamespace(ainvoke=ainvoke)

    async def handler(request):
        assert "system-config-collector: not found" in "\n".join(str(message.content) for message in request.messages)
        return ModelResponse(result=[AIMessage(content="", tool_calls=[{"id": "collection", "name": JOB_TOOL, "args": draft}])])

    request = SimpleNamespace(model=Model(), messages=[], override=lambda **kwargs: SimpleNamespace(**kwargs))
    response = await middleware._choose_followup(request, handler, job_mgmt_run_custom)
    assert repaired == [{"script_content"}] and reviewed == [expected]
    assert response.result[-1].tool_calls[0]["args"] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("provider_timeout", [False, True])
async def test_followup_retries_actual_check_failures_and_reports_each_attempt(provider_timeout):
    from apps.opspilot.metis.llm.chain.nested_stream import attach_owned_stream_context, bind_planned_step_index, make_owned_stream_context
    from apps.opspilot.tests.test_job_followup_semantics import verdict

    scope = {"target_source": "manual", "target_ids": "19"}
    original = {**scope, "script_type": "shell", "script_content": "componentctl inspect widget", "prepare_followup": True}
    middleware = ToolCallReplayMiddleware(
        JOB_TOOL,
        original,
        user_requests=["发布 widget 并检查是否就绪"],
        followup_state={"scope": scope, "execution_evidence_required": True},
    )
    middleware._remember_job_receipt(scoped_probe_receipt(31, "widget ready"))
    valid = {
        "script_type": "shell",
        "script_content": "componentctl publish widget",
        "verification_script": "componentctl ready widget",
        "prepare_followup": False,
    }
    drafts = [{**valid, "verification_script": "if componentctl ready widget; then"}, {"verification_script": "# 无有效核验"}]
    draft_prompts, checked = [], []

    class GatewayTimeout(RuntimeError):
        status_code = 504

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                if schema.__name__ == "SupplementalProbeResult":
                    return schema(target_1_evidence=1, target_1_object="widget")
                if "proposal" in schema.model_fields:
                    draft_prompts.append(str(messages[-1].content))
                    if len(draft_prompts) <= len(drafts):
                        return schema(proposal=drafts[len(draft_prompts) - 1])
                    if provider_timeout:
                        raise GatewayTimeout("private-provider-response")
                    return schema(proposal={"verification_script": valid["verification_script"]})
                checked.append(json.loads(messages[-1].content)["candidate"])
                return schema(**verdict(evidence=[1]))

            return SimpleNamespace(ainvoke=ainvoke)

    async def handler(_):
        pytest.fail("确认回执的修订必须保持精确的草稿范围")

    request = SimpleNamespace(model=Model(), messages=[], override=lambda **kwargs: SimpleNamespace(**kwargs))
    queue = asyncio.Queue()
    config = {"configurable": {}}
    attach_owned_stream_context(config, make_owned_stream_context(queue))
    token = var_child_runnable_config.set(config)
    try:
        with bind_planned_step_index(1, config):
            result = (await middleware._choose_followup(request, handler, job_mgmt_run_custom)).result[-1]
    finally:
        var_child_runnable_config.reset(token)

    failures = [item["data"] for item in (queue.get_nowait() for _ in range(queue.qsize())) if item.get("name") == "job_followup_check_failed"]
    assert [item["attempt"] for item in failures] == ([1, 2, 3, 4] if provider_timeout else [1, 2])
    assert [item["task_id"] for item in failures] == [31] * len(failures)
    assert failures[0]["stage"] == "validation" and "语法" in failures[0]["reason"]
    assert failures[0]["reason"] in draft_prompts[1]
    assert failures[1]["stage"] == "validation" and "verification_script" in failures[1]["reason"]
    if provider_timeout:
        assert not result.tool_calls and not checked
        assert all(failure["stage"] == "drafting" and "504" in failure["reason"] for failure in failures[2:])
        assert "504" in result.content and "private-provider-response" not in str(failures)
    else:
        assert checked == [{**scope, **valid}]
        assert result.tool_calls[0]["args"] == {**scope, **valid}


@pytest.mark.asyncio
async def test_tool_preflight_requirement_drives_the_next_scoped_read_only_draft():
    from apps.opspilot.metis.llm.chain.nested_stream import attach_owned_stream_context, make_owned_stream_context

    scope = {"target_source": "manual", "target_ids": "19"}
    original = {**scope, "script_type": "shell", "script_content": "componentctl inspect widget", "prepare_followup": True}
    middleware = ToolCallReplayMiddleware(JOB_TOOL, original, user_requests=["发布 widget"])
    middleware._remember_job_receipt(probe_receipt(31, "widget manager detected"))
    middleware.task.attempts = 1
    rejected = {**scope, "script_type": "shell", "script_content": "componentctl publish widget"}

    async def reject_at_tool_boundary(req):
        return ToolMessage(name=JOB_TOOL, content='{"error":"preflight_required"}', tool_call_id="rejected", artifact={"preflight_required": True})

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                assert schema.__name__ == "JobProbeReview"
                assert "作业工具要求先补查" in str(messages[-1].content)
                return schema(read_only=True, obtains_missing_fact=True, necessary_before_draft=True, reason="组件归属")

            return SimpleNamespace(ainvoke=ainvoke)

    async def handler(req):
        assert list(req.tools[0].tool_call_schema.model_fields) == ["script_content", "name"]
        assert "作业工具要求先补查" in str(req.messages[-1].content)
        return ModelResponse(
            result=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "probe",
                            "name": JOB_TOOL,
                            "args": {"script_content": "componentctl owner widget", "name": "核对 widget 托管归属"},
                        }
                    ],
                )
            ]
        )

    queue = asyncio.Queue()
    config = attach_owned_stream_context({}, make_owned_stream_context(queue))
    token = var_child_runnable_config.set(config)
    try:
        await middleware.awrap_tool_call(SimpleNamespace(tool_call={"id": "rejected", "name": JOB_TOOL, "args": rejected}), reject_at_tool_boundary)
        request = SimpleNamespace(model=Model(), messages=[], override=lambda **kwargs: SimpleNamespace(**kwargs))
        result = (await middleware._choose_followup(request, handler, job_mgmt_run_custom)).result[-1]
    finally:
        var_child_runnable_config.reset(token)

    failure = queue.get_nowait()
    assert failure["name"] == "job_followup_check_failed"
    assert failure["data"]["task_id"] == 31 and failure["data"]["attempt"] == 1
    assert failure["data"]["stage"] == "validation" and "作业工具要求先补查" in failure["data"]["reason"]
    assert result.tool_calls[0]["args"] == {
        **scope,
        "script_type": "shell",
        "script_content": "componentctl owner widget",
        "prepare_followup": True,
        "name": "核对 widget 托管归属",
    }


@pytest.mark.asyncio
async def test_confirmation_allows_a_targeted_revision_past_the_old_draft_limit():
    from apps.opspilot.metis.llm.chain.nested_stream import attach_owned_stream_context, make_owned_stream_context
    from apps.opspilot.tests.test_job_followup_semantics import verdict

    scope = {"target_source": "manual", "target_ids": "19"}
    original = {**scope, "script_type": "shell", "script_content": "componentctl status widget", "prepare_followup": True}
    resumed = {"scope": scope, "attempts": 9, "supplements": 1, "execution_evidence_required": True}
    middleware = ToolCallReplayMiddleware(JOB_TOOL, original, user_requests=["发布 widget"], followup_state=resumed)
    middleware._remember_job_receipt(scoped_probe_receipt(31, "widget RUNNING generation=4"))
    requests = []

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                if schema.__name__ == "SupplementalProbeResult":
                    return schema(target_1_evidence=1, target_1_object="widget")
                if schema.__name__ == "ScopedJobFollowupReview":
                    return schema(**verdict(evidence=[1]))
                requests.append(messages)
                if len(requests) == 2:
                    assert "JobSectionRepair" in schema.model_json_schema()["$defs"]
                    return schema(proposal={"verification_script": "componentctl ready widget"})
                return schema(
                    proposal={
                        "script_type": "shell",
                        "script_content": "componentctl publish widget",
                        "prepare_followup": False,
                        "verification_script": "if componentctl ready widget; then",
                    }
                )

            return SimpleNamespace(ainvoke=ainvoke)

    async def handler(_):
        pytest.fail("补查后不应回到多工具起草")

    queue = asyncio.Queue()
    token = var_child_runnable_config.set(attach_owned_stream_context({}, make_owned_stream_context(queue)))
    try:
        request = SimpleNamespace(model=Model(), messages=[], override=lambda **kwargs: SimpleNamespace(**kwargs))
        result = (await middleware._choose_followup(request, handler, job_mgmt_run_custom)).result[-1]
    finally:
        var_child_runnable_config.reset(token)

    assert len(requests) == 2 and middleware.task.attempts == 11
    assert result.tool_calls[0]["args"]["verification_script"] == "componentctl ready widget"
    failures = [event["data"] for event in (queue.get_nowait() for _ in range(queue.qsize())) if event["name"] == "job_followup_check_failed"]
    assert [failure["attempt"] for failure in failures] == [10]
    assert "语法" in failures[0]["reason"]


@pytest.mark.asyncio
@pytest.mark.parametrize("completed_supplements", [1, 3, 6])
async def test_failed_supplement_without_observations_repairs_the_probe_from_the_actual_error(completed_supplements):
    scope = {"target_source": "manual", "target_ids": "19"}
    original = {**scope, "script_type": "shell", "script_content": "componentctl inspect widget", "prepare_followup": True}
    middleware = ToolCallReplayMiddleware(
        JOB_TOOL,
        original,
        user_requests=["发布 widget"],
        followup_state={
            "scope": scope,
            "attempts": 1,
            "supplements": completed_supplements,
            "execution_evidence_required": True,
        },
    )
    receipt = scoped_probe_receipt(31, "target_pid=\nawk: line 1: syntax error at or near [\nkill: usage: kill pid")
    receipt.artifact["execution_status"] = "failed"
    payload = json.loads(receipt.content)
    payload.update({"status": "失败", "execution_status": "failed"})
    payload["targets"][0]["exit_code"] = 1
    receipt.content = json.dumps(payload)
    middleware._remember_job_receipt(receipt)
    calls = []

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                calls.append(schema.__name__)
                if "proposal" in schema.model_fields:
                    assert "awk: line 1: syntax error" in "".join(str(m.content) for m in messages)
                    assert set(schema.model_json_schema()["$defs"]["JobEvidenceDraft"]["properties"]) == {"script_content", "name"}
                    return schema(proposal={"script_content": "supervisorctl status widget"})
                assert schema.__name__ == "JobProbeReview"
                return schema(read_only=True, obtains_missing_fact=True, necessary_before_draft=True, reason="读取对象归属")

            return SimpleNamespace(ainvoke=ainvoke)

    async def handler(req):
        pytest.fail("失败补查应从实际错误起草单段只读修订")

    request = SimpleNamespace(model=Model(), messages=[], override=lambda **kwargs: SimpleNamespace(**kwargs))
    result = (await middleware._choose_followup(request, handler, job_mgmt_run_custom)).result[-1]
    assert calls == ["JobFollowupDecision", "JobProbeReview"]
    assert result.tool_calls[0]["args"] == {**original, "script_content": "supervisorctl status widget"}

    async def issue_card(req):
        return ToolMessage(name=JOB_TOOL, tool_call_id=req.tool_call["id"], content="待确认", artifact={"job_confirmation": {"id": "new-card"}})

    card = await middleware.awrap_tool_call(SimpleNamespace(tool_call=result.tool_calls[0]), issue_card)
    assert card.artifact["job_followup_state"]["supplements"] == completed_supplements + 1
    assert card.artifact["job_followup_state"]["same_probe_retry_issued"] is False
    assert card.artifact["job_followup_state"]["attempts"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stderr", "retry_used", "allowed"),
    [
        ("componentctl: Resource temporarily unavailable", False, True),
        ("componentctl: widget not registered", False, False),
        ("componentctl: Resource temporarily unavailable", True, False),
    ],
)
async def test_same_probe_can_only_retry_once_after_a_recoverable_receipt(stderr, retry_used, allowed):
    scope = {"target_source": "manual", "target_ids": "19"}
    script = "componentctl status widget"
    original = {**scope, "script_type": "shell", "script_content": script, "prepare_followup": True}
    state = {"scope": scope, "attempts": 8, "supplements": 1, "same_probe_retry_issued": retry_used}
    middleware = ToolCallReplayMiddleware(JOB_TOOL, original, user_requests=["重启 widget 并核验状态"], followup_state=state)
    receipt = scoped_probe_receipt(31, "")
    payload = json.loads(receipt.content)
    payload.update(status="失败", execution_status="failed")
    payload["targets"][0].update(exit_code=1, stderr=stderr)
    receipt.content = json.dumps(payload)
    receipt.artifact["execution_status"] = "failed"
    middleware._remember_job_receipt(receipt)
    reviewed = []

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                if schema.__name__ == "JobProbeReview":
                    assert "临时故障" in messages[0].content
                    reviewed.append(json.loads(messages[1].content)["candidate"])
                    return schema(read_only=True, obtains_missing_fact=True, necessary_before_draft=True, reason="确认目标归属及运行状态")
                assert "ExternalJobPrerequisite" not in schema.model_json_schema()["$defs"]
                return schema(proposal={"script_content": script})

            return SimpleNamespace(ainvoke=ainvoke)

    request = SimpleNamespace(model=Model(), messages=[])
    answer = (await middleware._choose_followup(request, None, job_mgmt_run_custom)).result[0]
    assert middleware.task.attempts == (9 if allowed else 10)
    if not allowed:
        assert not answer.tool_calls and not reviewed
        assert stderr in answer.content and "未提交后续作业" in answer.content
        return
    assert reviewed == [original]
    assert answer.tool_calls[0]["args"] == original

    async def issue_card(req):
        return ToolMessage(name=JOB_TOOL, tool_call_id=req.tool_call["id"], content="待确认", artifact={"job_confirmation": {"id": "retry"}})

    result = await middleware.awrap_tool_call(SimpleNamespace(tool_call=answer.tool_calls[0]), issue_card)
    carried = result.artifact["job_followup_state"]
    assert carried["attempts"] == 9
    assert carried["supplements"] == 2 and carried["same_probe_retry_issued"] is True
    assert len(carried["retried_probe_failures"]) == 1


@pytest.mark.asyncio
async def test_service_continuation_only_reviews_queries_that_can_yield_native_proof():
    from apps.opspilot.services.job_service_lifecycle import service_discovery_script

    scope = {"target_source": "manual", "target_ids": "19"}
    original = {**scope, "script_type": "shell", "script_content": "ps -o pid,ppid,comm -C widget", "prepare_followup": True}
    state = {"scope": scope, "attempts": 3, "supplements": 1, "service_restart": "widget"}
    discovery = ToolCallReplayMiddleware(JOB_TOOL, {**original, "script_content": service_discovery_script("widget")}, followup_state=state)
    bound = scoped_probe_receipt(30, "OPSPILOT_SERVICE_DISCOVERY_V2\nsystemd unavailable\nsupervisor unknown\nOPSPILOT_SERVICE_DISCOVERY_END")
    bound.content = json.dumps({**json.loads(bound.content), "execution_status": "success"})
    discovery._remember_job_receipt(bound)
    response, _ = discovery._choose_service_followup(scope)
    assert response is None
    middleware = ToolCallReplayMiddleware(JOB_TOOL, original, user_requests=["重启 widget 并核验状态"], followup_state=discovery.task.model_dump())
    middleware._remember_job_receipt(scoped_probe_receipt(31, "218 21 widget\n21 1 component-manager"))
    queries = iter(["service widget status", "/usr/bin/systemctl status widget.service", "componentctl status widget"])
    reviewed, rejected = [], []

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                if schema.__name__ == "JobProbeReview":
                    reviewed.append(json.loads(messages[1].content)["candidate"]["script_content"])
                    return schema(read_only=True, obtains_missing_fact=True, necessary_before_draft=True, reason="核对管理接口与对象")
                query = next(queries)
                if query != "service widget status":
                    revisions = [json.loads(item.content) for item in messages if item.content.startswith('{"unexecuted_draft"')]
                    rejected.append(revisions[-1]["review_feedback"])
                return schema(proposal={"script_content": query})

            return SimpleNamespace(ainvoke=ainvoke)

    request = SimpleNamespace(model=Model(), messages=[])
    answer = (await middleware._choose_followup(request, None, job_mgmt_run_custom)).result[0]
    assert len(rejected) == 2, answer.content
    assert "原生归属" in rejected[0] and "同一管理接口" in rejected[1]
    assert reviewed == ["componentctl status widget"]
    assert answer.tool_calls[0]["args"] == {**original, "script_content": "componentctl status widget"}


@pytest.mark.asyncio
async def test_ownership_review_unavailable_does_not_claim_transport_unavailable_or_start_another_probe():
    scope = {"target_source": "manual", "target_ids": "19"}
    original = {**scope, "script_type": "shell", "script_content": "componentctl status widget", "prepare_followup": True}
    state = {"scope": scope, "attempts": 2, "supplements": 1, "execution_evidence_required": True}
    middleware = ToolCallReplayMiddleware(JOB_TOOL, original, user_requests=["重启 widget 并核验状态"], followup_state=state)
    middleware._remember_job_receipt(scoped_probe_receipt(31, "widget RUNNING pid 42"))

    class GatewayTimeout(RuntimeError):
        status_code = 504

    class Model:
        def with_structured_output(self, schema, **kwargs):
            assert schema.__name__ == "SupplementalProbeResult"

            async def ainvoke(messages, config):
                raise GatewayTimeout("private-provider-response")

            return SimpleNamespace(ainvoke=ainvoke)

    answer = (await middleware._choose_followup(SimpleNamespace(model=Model(), messages=[]), None, job_mgmt_run_custom)).result[0]
    assert not answer.tool_calls
    assert "探测回执核验请求失败" in answer.content and "504" in answer.content
    assert "private-provider-response" not in answer.content
    assert middleware.task.attempts == 2 and middleware.task.supplements == 1


@pytest.mark.asyncio
async def test_probe_result_cannot_reuse_another_targets_ownership_evidence():
    scope = {"target_source": "manual", "target_ids": "19,20"}
    original = {**scope, "script_type": "shell", "script_content": "componentctl status widget", "prepare_followup": True}
    middleware = ToolCallReplayMiddleware(
        JOB_TOOL,
        original,
        user_requests=["重启 widget"],
        followup_state={
            "scope": scope,
            "attempts": 3,
            "supplements": 2,
            "supplement_retry_issued": True,
            "execution_evidence_required": True,
        },
    )
    receipt = scoped_probe_receipt(31, "widget RUNNING instance=218")
    payload = json.loads(receipt.content)
    payload["targets"].append({"name": "节点乙", "ip": "192.0.2.20", "exit_code": 0, "stdout": "widget RUNNING instance=219"})
    receipt.content = json.dumps(payload)
    middleware._remember_job_receipt(receipt)
    schemas = []

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                schemas.append(schema.__name__)
                if schema.__name__ == "SupplementalProbeResult":
                    return schema(target_1_evidence=1, target_1_object="widget", target_2_evidence=2, target_2_object="widget")
                if schema.__name__ == "JobProbeReview":
                    return schema(read_only=True, obtains_missing_fact=True, necessary_before_draft=True, reason="按目标补查")
                assert "JobEvidenceDraft" in schema.model_json_schema()["$defs"]
                assert "审核引用的响应不能核对出指定对象" in messages[-1].content
                return schema(proposal={"script_content": "componentctl owner widget"})

            return SimpleNamespace(ainvoke=ainvoke)

    request = SimpleNamespace(model=Model(), messages=[], override=lambda **kwargs: SimpleNamespace(**kwargs))
    result = (await middleware._choose_followup(request, None, job_mgmt_run_custom)).result[-1]
    assert schemas == ["SupplementalProbeResult", "JobFollowupDecision", "JobProbeReview"]
    assert result.tool_calls[0]["args"] == {**original, "script_content": "componentctl owner widget"}


@pytest.mark.asyncio
async def test_legacy_state_preserves_the_retry_and_allows_a_new_query_for_the_actual_object():
    scope = {"target_source": "manual", "target_ids": "19"}
    original = {**scope, "script_type": "shell", "script_content": "componentctl status other", "prepare_followup": True}
    state = {"scope": scope, "attempts": 2, "supplements": 1, "supplement_retry_issued": True, "execution_evidence_required": True}
    middleware = ToolCallReplayMiddleware(JOB_TOOL, original, user_requests=["重启 widget 并核验状态"], followup_state=state)
    assert middleware.task.attempts == 2 and middleware.task.supplements == 2 and middleware.task.same_probe_retry_issued is True
    middleware._remember_job_receipt(scoped_probe_receipt(31, "other RUNNING pid 42"))

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                if schema.__name__ == "SupplementalProbeResult":
                    return schema(target_1_evidence=0, reason="此次只查到了另一个对象。")
                if schema.__name__ == "JobProbeReview":
                    return schema(read_only=True, obtains_missing_fact=True, necessary_before_draft=True, reason="补查实际对象")
                assert schema.__name__ == "JobFollowupDecision"
                return schema(proposal={"script_content": "componentctl status widget"})

            return SimpleNamespace(ainvoke=ainvoke)

    request = SimpleNamespace(model=Model(), messages=[])
    result = (await middleware._choose_followup(request, None, job_mgmt_run_custom)).result[-1]
    assert result.tool_calls[0]["args"] == {**original, "script_content": "componentctl status widget"}

    async def issue_card(req):
        return ToolMessage(name=JOB_TOOL, tool_call_id=req.tool_call["id"], content="待确认", artifact={"job_confirmation": {"id": "new-card"}})

    card = await middleware.awrap_tool_call(SimpleNamespace(tool_call=result.tool_calls[0]), issue_card)
    assert card.artifact["job_followup_state"]["supplements"] == 3
    assert card.artifact["job_followup_state"]["same_probe_retry_issued"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("completed_supplements", [1, 3])
async def test_successful_pid_only_supplement_repairs_the_probe_before_any_formal_draft(completed_supplements):
    from apps.opspilot.metis.llm.chain.nested_stream import attach_owned_stream_context, bind_planned_step_index, make_owned_stream_context
    from apps.opspilot.tests.test_job_followup_semantics import verdict

    scope = {"target_source": "manual", "target_ids": "19"}
    initial_probe = {**scope, "script_type": "shell", "script_content": "ps -e -o pid,ppid,comm", "prepare_followup": True}
    original = {**initial_probe, "script_content": "pgrep -x widget"}
    latest = "218\nlegacy status: widget not found"
    observed_parent = "21 1 component-manager\n218 21 widget"
    prior = ToolCallReplayMiddleware(JOB_TOOL, initial_probe)
    prior._remember_job_receipt(scoped_probe_receipt(30, observed_parent))
    middleware = ToolCallReplayMiddleware(
        JOB_TOOL,
        original,
        user_requests=["重新启动 widget 并核对状态"],
        followup_state={
            **prior.task.model_dump(),
            "attempts": 3,
            "supplements": completed_supplements,
            "execution_evidence_required": True,
        },
    )
    middleware._remember_job_receipt(scoped_probe_receipt(31, latest))
    reviewed = []
    repair_script = "componentctl status widget"

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                if "proposal" in schema.model_fields:
                    is_probe = "JobEvidenceDraft" in schema.model_json_schema()["$defs"]
                    reviewed.append("repair_draft" if is_probe else "formal_draft")
                    if not is_probe:
                        return schema(
                            proposal={
                                "script_type": "shell",
                                "script_content": "componentctl restart widget",
                                "prepare_followup": False,
                                "verification_script": repair_script,
                                "transition_probe": "componentctl instance widget",
                            }
                        )
                    prompt = "\n".join(str(message.content) for message in messages)
                    assert "218" in prompt and "component-manager" in prompt
                    assert "pgrep -x widget" in prompt and "legacy status: widget not found" in prompt
                    return schema(proposal={"script_content": repair_script})
                if schema.__name__ == "JobProbeReview":
                    reviewed.append("repair_review")
                    return schema(read_only=True, obtains_missing_fact=True, necessary_before_draft=True, reason="读取对象归属")
                if schema.__name__ == "ScopedJobFollowupReview":
                    reviewed.append("formal_review")
                    return schema(**verdict(method_ok=False, reason="只有 PID，legacy 没有找到对象。"))
                pytest.fail("只有进程观测时无需模型判断执行接口是否可用")

            return SimpleNamespace(ainvoke=ainvoke)

    async def handler(req):
        pytest.fail("补查回执应按结构化证据处理")

    request = SimpleNamespace(model=Model(), messages=[], override=lambda **kwargs: SimpleNamespace(**kwargs))
    queue = asyncio.Queue()
    config = attach_owned_stream_context({}, make_owned_stream_context(queue))
    token = var_child_runnable_config.set(config)
    try:
        with bind_planned_step_index(1, config):
            result = (await middleware._choose_followup(request, handler, job_mgmt_run_custom)).result[-1]
    finally:
        var_child_runnable_config.reset(token)

    failures = [event["data"] for event in (queue.get_nowait() for _ in range(queue.qsize())) if event["name"] == "job_followup_check_failed"]
    assert [(failure["task_id"], failure["attempt"], failure["stage"]) for failure in failures] == [(31, 3, "reviewing")]
    assert "未证实执行接口及对象归属" in failures[0]["reason"]
    assert reviewed == ["repair_draft", "repair_review"]
    assert result.tool_calls[0]["args"] == {**original, "script_content": repair_script}

    async def issue_card(req):
        return ToolMessage(name=JOB_TOOL, tool_call_id=req.tool_call["id"], content="待确认", artifact={"job_confirmation": {"id": "new-card"}})

    card = await middleware.awrap_tool_call(SimpleNamespace(tool_call=result.tool_calls[0]), issue_card)
    assert card.artifact["job_confirmation"]["id"] == "new-card"
    assert card.artifact["job_followup_state"]["supplements"] == completed_supplements + 1
    assert card.artifact["job_followup_state"]["same_probe_retry_issued"] is False
    assert card.artifact["job_followup_state"]["attempts"] == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("improves", [False, True])
async def test_formal_drafts_continue_when_revised_and_stop_on_repetition(improves):
    from apps.opspilot.tests.test_job_followup_semantics import verdict

    scope = {"target_source": "manual", "target_ids": "19"}
    original = {**scope, "script_type": "shell", "script_content": "componentctl status widget", "prepare_followup": True}
    middleware = ToolCallReplayMiddleware(
        JOB_TOOL, original, user_requests=["发布 widget 并核验就绪"], followup_state={"scope": scope, "execution_evidence_required": True}
    )
    middleware._remember_job_receipt(scoped_probe_receipt(31, "widget RUNNING generation=4"))
    valid = {
        "script_type": "shell",
        "script_content": "componentctl publish widget",
        "prepare_followup": False,
        "verification_script": "componentctl ready widget",
    }
    incomplete_checks = [f"if componentctl ready-{index} widget; then :\n" for index in range(11)]
    calls = []

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                if schema.__name__ == "SupplementalProbeResult":
                    return schema(target_1_evidence=1, target_1_object="widget")
                if "proposal" not in schema.model_fields:
                    return schema(**verdict(evidence=[1]))
                calls.append("structured")
                repaired = len(calls) - 1 if improves else 0
                draft = valid if repaired == len(incomplete_checks) else {**valid, "verification_script": "".join(incomplete_checks[repaired:])}
                if "JobSectionRepair" in schema.model_json_schema()["$defs"]:
                    draft = {"verification_script": draft["verification_script"]}
                return schema(proposal=draft)

            return SimpleNamespace(ainvoke=ainvoke)

    async def handler(req):
        pytest.fail("可靠回执续接时应该使用结构化草稿")

    request = SimpleNamespace(model=Model(), messages=[], override=lambda **kwargs: SimpleNamespace(**kwargs))
    result = (await middleware._choose_followup(request, handler, job_mgmt_run_custom)).result[-1]
    if improves:
        assert calls == ["structured"] * 12
        assert result.tool_calls[0]["args"] == {**scope, **valid}
    else:
        assert calls == ["structured"] * 2
        assert not result.tool_calls and "草稿重复了同一份已失败的方案" in result.content


@pytest.mark.asyncio
@pytest.mark.parametrize("interface_proven", [False, True])
async def test_confirmed_initial_receipt_routes_by_the_actual_target_evidence(interface_proven):
    from apps.opspilot.tests.test_job_followup_semantics import verdict

    scope = {"target_source": "manual", "target_ids": "19"}
    interface_line = "widget RUNNING instance=218"
    probe_script = "componentctl status widget"
    original = {
        **scope,
        "script_type": "shell",
        "prepare_followup": True,
        "script_content": probe_script if interface_proven else "ps -e -o pid,ppid,comm",
    }
    prior_output = interface_line if interface_proven else "21 1 component-manager\n218 21 widget"
    middleware = ToolCallReplayMiddleware(
        JOB_TOOL, original, user_requests=["重启 widget 并核验运行状态"], followup_state={"scope": scope, "execution_evidence_required": True}
    )
    middleware._remember_job_receipt(scoped_probe_receipt(31, prior_output))
    operation = {
        "script_type": "shell",
        "script_content": "componentctl restart widget",
        "prepare_followup": False,
        "verification_script": "componentctl ready widget",
        "transition_probe": "componentctl instance widget",
    }
    checks = []

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                if "proposal" in schema.model_fields:
                    definitions = schema.model_json_schema()["$defs"]
                    prompt = "\n".join(str(message.content) for message in messages)
                    if "JobEvidenceDraft" in definitions:
                        checks.append("probe_draft")
                        assert "component-manager" in prompt
                        return schema(proposal={"script_content": probe_script})
                    checks.append("formal_draft")
                    assert "JobReadOnlyProposal" not in definitions and "JobScriptRevision" in definitions
                    assert "confirmed_prerequisite_output_in_target_order" in prompt and interface_line in prompt
                    return schema(proposal=operation)
                if schema.__name__ == "ScopedJobFollowupReview":
                    checks.append("formal_review")
                    assert json.loads(messages[-1].content)["candidate"]["script_content"] == operation["script_content"]
                    return schema(**verdict(evidence=[1], reason="接口已确认管理该对象。"))
                if schema.__name__ == "SupplementalProbeResult":
                    checks.append("receipt_review")
                    return schema(target_1_evidence=1, target_1_object="widget")
                assert schema.__name__ == "JobProbeReview"
                checks.append("probe_review")
                return schema(read_only=True, obtains_missing_fact=True, necessary_before_draft=False, reason="误判已有资料足够")

            return SimpleNamespace(ainvoke=ainvoke)

    async def handler(_):
        pytest.fail("可信预检续接只允许结构化正式草稿或强制补查")

    request = SimpleNamespace(model=Model(), messages=[], override=lambda **kwargs: SimpleNamespace(**kwargs))
    result = (await middleware._choose_followup(request, handler, job_mgmt_run_custom)).result[-1]
    if interface_proven:
        assert checks == ["receipt_review", "formal_draft", "formal_review"]
        assert result.tool_calls[0]["args"] == {**scope, **operation}
    else:
        assert checks == ["probe_draft", "probe_review"]
        assert result.tool_calls[0]["args"] == {**original, "script_content": probe_script}

    async def issue_card(req):
        return ToolMessage(name=JOB_TOOL, tool_call_id=req.tool_call["id"], content="待确认", artifact={"job_confirmation": {"id": "new-card"}})

    card = await middleware.awrap_tool_call(SimpleNamespace(tool_call=result.tool_calls[0]), issue_card)
    assert card.artifact["job_confirmation"]["id"] == "new-card"
    assert card.artifact["job_followup_state"]["supplements"] == (0 if interface_proven else 1)
    assert card.artifact["job_followup_state"]["same_probe_retry_issued"] is False
    assert card.artifact["job_followup_state"]["attempts"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("pid_after_restart", ["4090", "4061"])
async def test_grounded_native_restart_replaces_model_owned_field_parsing_before_the_confirmation_card(tmp_path, pid_after_restart):
    from apps.opspilot.services.job_tool_service import _compose_shell_script
    from apps.opspilot.tests.test_job_followup_semantics import verdict

    scope = {"target_source": "manual", "target_ids": "19"}
    query = "componentctl status widget"
    original = {**scope, "script_type": "shell", "prepare_followup": True, "script_content": query}
    middleware = ToolCallReplayMiddleware(
        JOB_TOOL, original, user_requests=["重启 widget 并核验运行状态"], followup_state={"scope": scope, "execution_evidence_required": True}
    )
    middleware._remember_job_receipt(scoped_probe_receipt(114, "widget RUNNING pid 4061, uptime 0:04:49"))
    draft = {
        "script_type": "shell",
        "prepare_followup": False,
        "script_content": "componentctl restart widget",
        "transition_probe": "componentctl status widget | awk '{print $1, $2, $3}'",
        "verification_script": "status=$(componentctl status widget); if [ name != widget ]; then exit 1; fi",
    }
    checked = []

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                if schema.__name__ == "SupplementalProbeResult":
                    return schema(target_1_evidence=1, target_1_object="widget")
                if schema.__name__ == "ScopedJobFollowupReview":
                    context = json.loads(messages[-1].content)
                    assert context["platform_native_proof"] is True
                    checked.append(context["candidate"])
                    return schema(**{**verdict(evidence=[1]), "requires_transition": True, "runtime_observations_safe": False})
                return schema(proposal=draft)

            return SimpleNamespace(ainvoke=ainvoke)

    async def handler(_):
        pytest.fail("原生证据已核实，续接应直接起草正式作业")

    request = SimpleNamespace(model=Model(), messages=[], override=lambda **kwargs: SimpleNamespace(**kwargs))
    proposal = (await middleware._choose_followup(request, handler, job_mgmt_run_custom)).result[-1].tool_calls[0]
    approved = proposal["args"]
    assert [approved] == checked
    assert approved["script_content"] == draft["script_content"]
    for segment in ("transition_probe", "verification_script"):
        assert approved[segment] != draft[segment] and query in approved[segment]

    async def issue_card(req):
        assert req.tool_call["args"] == approved
        return ToolMessage(name=JOB_TOOL, tool_call_id=req.tool_call["id"], content="待确认", artifact={"job_confirmation": {"id": "new-card"}})

    card = await middleware.awrap_tool_call(SimpleNamespace(tool_call=proposal), issue_card)
    assert card.artifact["job_confirmation"]["id"] == "new-card"

    client = tmp_path / "componentctl"
    client.write_text(
        '#!/bin/sh\n[ "$2" = widget ] || exit 9\n'
        'case "$1" in\n'
        "  status)\n"
        '    if [ -s "$RESTART_LOG" ]; then printf "widget RUNNING pid %s, uptime 0:00:01\\n" "$AFTER_PID";\n'
        '    else printf "widget RUNNING pid 4061, uptime 0:04:49\\n"; fi;;\n'
        '  restart) printf "restart\\n" >> "$RESTART_LOG";;\n'
        "  *) exit 9;;\n"
        "esac\n",
        encoding="utf-8",
    )
    client.chmod(0o700)
    restart_log = tmp_path / "restarts"
    body = _compose_shell_script(
        approved["script_content"],
        approved["verification_script"],
        "",
        transition_probe=approved["transition_probe"],
    )
    executed = subprocess.run(
        ["bash", "-c", body],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
        env={"PATH": f"{tmp_path}{os.pathsep}{os.defpath}", "RESTART_LOG": str(restart_log), "AFTER_PID": pid_after_restart},
    )
    assert restart_log.read_text(encoding="utf-8") == "restart\n"
    assert f"widget RUNNING pid {pid_after_restart}, uptime 0:00:01" in executed.stdout
    if pid_after_restart == "4090":
        assert executed.returncode == 0 and "对象标识变化：4061 → 4090" in executed.stdout
    else:
        assert executed.returncode == 1 and "未能证实对象标识发生变化" in executed.stdout


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["probe", "blocked", "unavailable", "unsafe", "failed"])
async def test_unusable_drafts_recover_only_through_a_scoped_reviewed_proposal(outcome):
    goal = "在所选构建节点重新发布正在托管的组件并核对发布代次。"
    scope = {"target_source": "manual", "target_ids": "19"}
    original = {**scope, "script_type": "shell", "script_content": "list-components", "prepare_followup": True, "timeout": 43}
    prior = {"scope": scope, "supplements": 1, "execution_evidence_required": True} if outcome == "failed" else None
    middleware = ToolCallReplayMiddleware(JOB_TOOL, original, user_requests=[goal], followup_state=prior)
    receipt = probe_receipt(31, "widget parent: daemon-manager")
    if outcome == "failed":
        receipt.artifact["execution_status"] = "failed"
        payload = {**json.loads(receipt.content), "status": "失败", "targets": [{"exit_code": 1, "stdout": "读取失败"}]}
        receipt.content = json.dumps(payload)
    middleware._remember_job_receipt(receipt)
    system = SystemMessage(content="必须保留当前租户权限约束")
    previous = AIMessage(content="未经确认的历史说法：主机属于另外一个集群")
    free_calls, structured_calls = [], []

    class Model:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages, config):
                structured_calls.append(schema.__name__)
                if schema.__name__ == "JobProbeReview":
                    return schema(
                        read_only=outcome != "unsafe",
                        obtains_missing_fact=True,
                        necessary_before_draft=True,
                        reason="需要查证托管关系",
                    )
                assert system in messages
                if outcome == "unavailable":
                    raise ValueError("model unavailable")
                if outcome == "blocked":
                    return schema(proposal={"required_fact": "执行接口"})
                if "JobEvidenceDraft" in schema.model_json_schema()["$defs"]:
                    return schema(proposal={"script_content": "inspect-widget-manager"})
                return schema(
                    proposal={
                        "script_type": "shell",
                        "script_content": "inspect-widget-manager",
                        "prepare_followup": True,
                    }
                )

            return SimpleNamespace(ainvoke=ainvoke)

    async def handler(req):
        free_calls.append(list(req.messages))
        return ModelResponse(
            result=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {"name": JOB_TOOL, "args": {"script_content": "read-a"}, "id": "a"},
                        {"name": JOB_TOOL, "args": {"script_content": "read-b"}, "id": "b"},
                    ],
                )
            ]
        )

    request = SimpleNamespace(
        model=Model(),
        messages=[previous, HumanMessage(content="确认执行")],
        system_message=system,
        override=lambda **kwargs: SimpleNamespace(system_message=system, **kwargs),
    )
    result = (await middleware._choose_followup(request, handler, job_mgmt_run_custom)).result[-1]
    if outcome == "failed":
        assert not free_calls and not structured_calls and not result.tool_calls
        assert "补查没有可供核验的原目标回执" in result.content
        return
    assert len(free_calls) == 2
    for messages in free_calls:
        plain = "\n".join(str(m.content) for m in messages)
        assert previous.content not in plain
        assert goal in plain and original["script_content"] in plain
        assert "widget parent: daemon-manager" in plain
    if outcome == "probe":
        assert len(result.tool_calls) == 1
        args = result.tool_calls[0]["args"]
        assert args == {**scope, "script_type": "shell", "script_content": "inspect-widget-manager", "prepare_followup": True}
        assert structured_calls == ["JobFollowupDecision", "JobProbeReview"]
    else:
        assert not result.tool_calls and "#31" in result.content
        if outcome == "blocked":
            assert "执行接口" in result.content and structured_calls == ["JobFollowupDecision"]
        elif outcome == "unsafe":
            assert structured_calls == ["JobFollowupDecision", "JobProbeReview", "JobFollowupDecision"]
            assert "草稿重复了同一份已失败的方案" in result.content
        else:
            assert structured_calls == ["JobFollowupDecision", "JobFollowupDecision"]


@pytest.mark.asyncio
@pytest.mark.parametrize("probe", [True, False], ids=["read-only-probe", "python-revision"])
async def test_shell_verification_sections_are_limited_to_shell_changes(probe):
    from apps.opspilot.tests.test_job_followup_semantics import verdict

    scope = {"target_source": "manual", "target_ids": "7"}
    original = {**scope, "script_type": "shell", "script_content": "list-artifacts", "prepare_followup": True}
    middleware = ToolCallReplayMiddleware(JOB_TOOL, original, user_requests=["读取已发布文件的大小"])
    middleware._remember_job_receipt(probe_receipt(43, "artifact /work/published"))
    proposed = []

    class Model:
        def with_structured_output(self, schema, **kwargs):
            if probe:
                review = schema(read_only=True, obtains_missing_fact=True, necessary_before_draft=True, reason="需要核对文件归属")
            else:
                review = schema(**verdict(operation_ok=len(proposed) == 2, evidence=[1], reason="请读取文件实际大小。"))

            async def answer(messages, config):
                return review

            return SimpleNamespace(ainvoke=answer)

    async def handler(req):
        assert "verification_script" not in req.tools[0].tool_call_schema.model_json_schema()["required"]
        if probe:
            args = {"script_type": "shell", "script_content": "stat /work/published", "prepare_followup": True}
        else:
            code = "print(0)" if not proposed else "import os; print(os.path.getsize('/work/published'))"
            args = {"script_type": "python", "script_content": code, "prepare_followup": False}
        proposed.append(args)
        return ModelResponse(result=[AIMessage(content="", tool_calls=[{"id": "draft", "name": JOB_TOOL, "args": args}])])

    request = SimpleNamespace(model=Model(), messages=[], override=lambda **kwargs: SimpleNamespace(**kwargs))
    result = await middleware._choose_followup(request, handler, job_mgmt_run_custom)
    assert len(proposed) == (1 if probe else 2)
    assert result.result[-1].tool_calls[0]["args"] == {**scope, **proposed[-1]}


@pytest.mark.asyncio
async def test_draft_cannot_add_preparation_when_the_receipt_already_supports_the_operation():
    scope = {"target_source": "manual", "target_ids": "19"}
    original = {**scope, "script_type": "shell", "script_content": "componentctl status widget", "prepare_followup": True}
    middleware = ToolCallReplayMiddleware(JOB_TOOL, original, user_requests=["更新组件"])
    issue = await middleware._validate_followup_candidate(
        {**original, "script_content": "componentctl version widget"},
        scope,
        probe_available=False,
        issue=None,
        previous_script=None,
        evidence_gap=None,
        targets=[{"stdout": "widget READY"}],
    )
    assert issue.kind == "script"
    assert "修订正式脚本" in issue.reason
