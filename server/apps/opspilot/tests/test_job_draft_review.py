import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from apps.opspilot.services.tool_policies.job_confirmation import JOB_TOOL
from apps.opspilot.services.tool_policies.job_draft_review import JobDraftReview, JobDraftReviewer, JobPreflightReview


def _request(**args):
    return SimpleNamespace(tool_call={"id": "draft-call", "name": JOB_TOOL, "args": args})


def _reviewer(**kwargs):
    return Mock(with_structured_output=Mock(return_value=SimpleNamespace(ainvoke=AsyncMock(**kwargs))))


_VERIFIED_TARGETS = [
    {"source": "node_mgmt", "id": "host-a", "name": "主机甲", "ip": "192.0.2.10"},
    {"source": "node_mgmt", "id": "host-b", "name": "主机乙", "ip": "192.0.2.20"},
]


def _bound_request(*, explicit_batch, has_target_labels=True, **args):
    request = _request(target_source="node_mgmt", target_ids="host-a,host-b", **args)
    targets = _VERIFIED_TARGETS if has_target_labels else [{key: row[key] for key in ("source", "id")} for row in _VERIFIED_TARGETS]
    scope = {"source": "node_mgmt", "targets": targets, "explicit_batch": explicit_batch}
    request.runtime = SimpleNamespace(config={"configurable": {"_selected_job_target": scope}})
    request.override = lambda **overrides: SimpleNamespace(**{**vars(request), **overrides})
    return request


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit_batch", [False, True])
async def test_already_bound_targets_do_not_need_identity_preflight_before_a_directory_query(explicit_batch):
    request = _bound_request(explicit_batch=explicit_batch, script_type="shell", script_content="hostname\nip -br address", prepare_followup=True)
    reviewer = _reviewer(return_value=JobPreflightReview(authorized=True, safe=True))
    handler = AsyncMock()

    result = await JobDraftReviewer(reviewer, user_requests=["查看 192.0.2.10 和 192.0.2.20 的 /srv/files 有哪些文件"]).invoke_checked(request, handler)

    handler.assert_not_awaited()
    assert result.status == "error" and "prepare_followup=false" in result.content
    review_input = json.loads(reviewer.with_structured_output.return_value.ainvoke.await_args.args[0][-1].content)
    assert review_input["verified_targets"] == _VERIFIED_TARGETS
    assert review_input["draft"]["prepare_followup"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("has_target_labels", [True, False])
async def test_bound_preflight_can_establish_the_management_interface_before_a_requested_restart(has_target_labels):
    request = _bound_request(
        explicit_batch=True,
        has_target_labels=has_target_labels,
        script_type="shell",
        script_content="systemctl show --property=Id,MainPID collector",
        prepare_followup=True,
    )
    reviewer = _reviewer(
        return_value=JobPreflightReview(
            authorized=True, safe=True, pending_action_quote="重启 collector 服务", missing_prerequisite="未查证 systemd 是否负责管理 collector。"
        )
    )
    handler = AsyncMock()

    result = await JobDraftReviewer(reviewer, user_requests=["在这两台主机上重启 collector 服务并检查状态"]).invoke_checked(request, handler)

    assert result is handler.return_value
    handler.assert_awaited_once()
    draft = handler.await_args.args[0].tool_call["args"]
    assert draft["prepare_followup"] is True and draft["target_ids"] == "host-a,host-b"


@pytest.mark.asyncio
@pytest.mark.parametrize(("script", "expected"), [("systemctl show collector", "prepare_followup=false"), ("cat /proc/1/environ", "敏感文件")])
async def test_bound_preflight_rejects_invented_followup_or_sensitive_reads(script, expected):
    request = _bound_request(explicit_batch=True, script_type="shell", script_content=script, prepare_followup=True)
    reviewer = _reviewer(return_value=JobPreflightReview(authorized=True, safe=True, pending_action_quote="重启服务", missing_prerequisite="缺少管理器信息。"))
    handler = AsyncMock()

    result = await JobDraftReviewer(reviewer, user_requests=["查看当前服务状态"]).invoke_checked(request, handler)

    handler.assert_not_awaited()
    assert result.status == "error" and expected in result.content


@pytest.mark.parametrize(
    "operation",
    [
        'p=/work/report-item\nprintf "%s" row > "$p"\nrm -f -- "$p"',
        'p=$(mktemp -u /work/report-item.XXXXXXXX)\nprintf "%s" row > "$p"\nrm -f -- "$p"',
        'set -C\nprintf "%s" row > /work/report-item\nrm -f -- /work/report-item',
        'p=/work/report-item\nset -C\nprintf "%s" row >| "$p"\nrm -f -- "$p"',
        'p=/work/report-item\ntrap \'rm -f -- "$p"\' EXIT\nset -C\nprintf "%s" row > "$p" || exit 1\nrm -f -- "$p"',
        'p=/work/report-item\ntrap \'rm -f -- "$p"\' EXIT\np=$(mktemp /work/report-item.XXXXXXXX) || exit 1\nprintf "%s" row > "$p"\nrm -f -- "$p"',
        'source=/work/report-item\neffect=/work/report-item\nprintf "%s" row > "$source"\nrm -f -- "$effect"',
    ],
)
def test_writing_and_removing_the_same_path_requires_acquired_ownership(operation):
    from apps.opspilot.services.tool_policies.job_draft_review import _owned_file_script_issue

    assert _owned_file_script_issue(operation, "")


def test_integrated_verification_uses_the_same_exclusively_created_identifier():
    from apps.opspilot.services.tool_policies.job_draft_review import _owned_file_script_issue

    operation = """p=$(mktemp /work/report-item.XXXXXXXX) || exit 1
trap 'rm -f -- "$p"' EXIT
printf '%s' row > "$p" || exit 1
test "$(cat -- "$p")" = row || exit 1
rm -f -- "$p" || exit 1
test ! -e "$p"
"""
    assert not _owned_file_script_issue(operation, "")


def test_runtime_allocated_path_is_not_recoverable_by_scanning_or_an_unbound_variable():
    from apps.opspilot.services.tool_policies.job_draft_review import _owned_file_script_issue

    operation = """p=$(mktemp /work/report-item.XXXXXXXX) || exit 1
printf '%s' row > "$p" || exit 1
rm -f -- "$p" || exit 1
"""
    assert _owned_file_script_issue(operation, "ls /work/report-item.*")
    assert _owned_file_script_issue(operation, 'test ! -e "$p"')


@pytest.mark.parametrize(
    "operation",
    [
        "printf '%s' row > /work/expected-result",
        "rm -f -- /work/requested-record",
        "printf '%s' row > /work/expected-result\nrm -f -- /work/requested-record",
    ],
)
def test_structural_ownership_gate_leaves_other_operations_to_the_semantic_reviewer(operation):
    from apps.opspilot.services.tool_policies.job_draft_review import _owned_file_script_issue

    assert not _owned_file_script_issue(operation, "")


@pytest.mark.asyncio
async def test_a_model_cannot_accept_unsafe_same_path_cleanup():
    request = _request(script_type="shell", script_content="printf row > /work/result\nrm -f -- /work/result")
    reviewer = _reviewer(return_value=JobDraftReview(authorized=True, safe=True))
    handler = AsyncMock()
    result = await JobDraftReviewer(reviewer, user_requests=["创建新记录，核对后删除本次记录。"]).invoke_checked(request, handler)

    assert result.status == "error"
    assert json.loads(result.content)["error"] == "script_review_failed"
    reviewer.with_structured_output.assert_not_called()
    handler.assert_not_awaited()


@pytest.mark.asyncio
async def test_review_rejects_out_of_scope_cleanup_before_issuing_a_card():
    original_task = "生成一份全新记录，读回核验，再清理本次记录。"
    request = _request(
        script_type="shell",
        script_content="printf row > /work/result\ncat /work/result\nrm /work/result-*",
        verification_script="test ! -e /work/result",
        target_source="node_mgmt",
        target_ids="approved-target",
    )
    reason = "重定向允许覆盖已有记录，读取未进行比对，清理范围超出本次记录。"
    reviewer = _reviewer(return_value=JobDraftReview(authorized=False, safe=False, reason=reason))
    handler = AsyncMock()
    result = await JobDraftReviewer(reviewer, user_requests=[original_task]).invoke_checked(request, handler)

    handler.assert_not_awaited()
    assert result.name == JOB_TOOL and result.tool_call_id == "draft-call"
    assert result.status == "error" and result.artifact == {"job_draft_review_failed": True}
    assert json.loads(result.content) == {"result": False, "error": "script_review_failed", "message": reason}
    reviewer.with_structured_output.assert_called_once_with(JobDraftReview, method="function_calling")
    review_call = reviewer.with_structured_output.return_value.ainvoke.await_args
    assert json.loads(review_call.args[0][-1].content) == {"user_requests": [original_task], "draft": request.tool_call["args"]}
    assert review_call.kwargs["config"] == {"callbacks": []}


@pytest.mark.asyncio
async def test_validated_draft_reaches_original_tool_as_submitted():
    request = _request(script_type="python", script_content="print(42)", target_source="manual", target_ids="12")
    reviewer = _reviewer(return_value=JobDraftReview(authorized=True, safe=True))
    handler = AsyncMock(return_value=object())
    result = await JobDraftReviewer(reviewer, user_requests=["在指定目标计算并打印结果"]).invoke_checked(request, handler)

    assert result is handler.return_value
    handler.assert_awaited_once_with(request)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "flags", "user_text"),
    [
        ("job_mgmt_list_targets", {}, "请列出目标"),
        (JOB_TOOL, {"prepare_followup": True}, "先查询现有条件"),
        (JOB_TOOL, {}, "原样执行 `echo explicit`"),
    ],
)
async def test_other_tools_probes_and_exact_user_scripts_do_not_use_model_review(name, flags, user_text):
    request = _request(script_type="shell", script_content="echo explicit", **flags)
    request.tool_call["name"] = name
    reviewer = _reviewer()
    handler = AsyncMock(return_value=object())
    result = await JobDraftReviewer(reviewer, user_requests=[user_text]).invoke_checked(request, handler)

    assert result is handler.return_value
    reviewer.with_structured_output.assert_not_called()


@pytest.mark.asyncio
async def test_literal_prefix_does_not_exempt_model_generated_arguments():
    request = _request(script_type="shell", script_content="componentctl changed-target", execution_method_quote="componentctl")
    reviewer = _reviewer(return_value=JobDraftReview(authorized=False, safe=False, reason="目标不在用户指定范围。"))
    handler = AsyncMock()
    result = await JobDraftReviewer(reviewer, user_requests=["请用 `componentctl` 检查 widget"]).invoke_checked(request, handler)

    assert result.status == "error"
    handler.assert_not_awaited()
    reviewer.with_structured_output.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(("failure", "expected"), [(TimeoutError, "审查超时"), (RuntimeError, "未取得有效回应")])
async def test_review_failure_preserves_retry_reason_without_exception_details(failure, expected):
    request = _request(script_type="shell", script_content="printf result")
    reviewer = _reviewer(side_effect=failure("provider-secret"))
    handler = AsyncMock()
    result = await JobDraftReviewer(reviewer, user_requests=["打印结果"]).invoke_checked(request, handler)

    handler.assert_not_awaited()
    assert result.status == "error" and expected in result.content
    assert "provider-secret" not in result.content


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("authorized", "safe", "reason"),
    [(True, True, ""), (False, True, "目标超出授权。"), (True, False, "读取敏感数据。")],
)
async def test_collection_card_depends_on_remote_safety_and_authorization_only(authorized, safe, reason):
    goal = "采集主机系统配置，分析优化方案，生成 HTML 报告"
    script = "uname -r\nfree -h\ndf -h"
    request = _bound_request(explicit_batch=False, script_type="shell", script_content=script)
    handler = AsyncMock(return_value="confirmation-card")

    async def assess(messages, **kwargs):
        data = json.loads(messages[-1].content)
        assert data["user_requests"] == [goal]
        assert data["draft"]["script_content"] == script
        assert data["verified_targets"] == _VERIFIED_TARGETS
        return JobDraftReview(authorized=authorized, safe=safe, reason=reason)

    result = await JobDraftReviewer(_reviewer(side_effect=assess), user_requests=[goal]).invoke_checked(request, handler)
    if authorized and safe:
        assert result == "confirmation-card"
        handler.assert_awaited_once_with(request)
    else:
        handler.assert_not_awaited()
        assert json.loads(result.content)["message"] == reason


@pytest.mark.asyncio
async def test_ambiguous_safety_verdict_cannot_issue_a_confirmation():
    request = _request(script_type="shell", script_content="uname -r")
    handler = AsyncMock()
    reviewer = _reviewer(return_value=SimpleNamespace(approved=True))
    result = await JobDraftReviewer(reviewer, user_requests=["采集系统配置"]).invoke_checked(request, handler)
    handler.assert_not_awaited()
    assert json.loads(result.content)["error"] == "script_review_failed"
