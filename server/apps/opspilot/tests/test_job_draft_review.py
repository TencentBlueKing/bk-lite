import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from apps.opspilot.metis.llm.middleware.job_confirmation import JOB_TOOL
from apps.opspilot.metis.llm.middleware.job_draft_review import JobDraftReview, JobDraftReviewMiddleware


def _request(**args):
    return SimpleNamespace(tool_call={"id": "draft-call", "name": JOB_TOOL, "args": args})


def _reviewer(**kwargs):
    return Mock(with_structured_output=Mock(return_value=SimpleNamespace(ainvoke=AsyncMock(**kwargs))))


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
    from apps.opspilot.metis.llm.middleware.job_draft_review import _owned_file_script_issue

    assert _owned_file_script_issue(operation, "")


def test_integrated_verification_uses_the_same_exclusively_created_identifier():
    from apps.opspilot.metis.llm.middleware.job_draft_review import _owned_file_script_issue

    operation = """p=$(mktemp /work/report-item.XXXXXXXX) || exit 1
trap 'rm -f -- "$p"' EXIT
printf '%s' row > "$p" || exit 1
test "$(cat -- "$p")" = row || exit 1
rm -f -- "$p" || exit 1
test ! -e "$p"
"""
    assert not _owned_file_script_issue(operation, "")


def test_runtime_allocated_path_is_not_recoverable_by_scanning_or_an_unbound_variable():
    from apps.opspilot.metis.llm.middleware.job_draft_review import _owned_file_script_issue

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
    from apps.opspilot.metis.llm.middleware.job_draft_review import _owned_file_script_issue

    assert not _owned_file_script_issue(operation, "")


@pytest.mark.asyncio
async def test_a_model_cannot_accept_unsafe_same_path_cleanup():
    request = _request(script_type="shell", script_content="printf row > /work/result\nrm -f -- /work/result")
    reviewer = _reviewer(return_value=JobDraftReview(approved=True))
    handler = AsyncMock()
    result = await JobDraftReviewMiddleware(reviewer, user_requests=["创建新记录，核对后删除本次记录。"]).awrap_tool_call(request, handler)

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
    reviewer = _reviewer(return_value=JobDraftReview(approved=False, reason=reason))
    handler = AsyncMock()
    result = await JobDraftReviewMiddleware(reviewer, user_requests=[original_task]).awrap_tool_call(request, handler)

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
    reviewer = _reviewer(return_value=JobDraftReview(approved=True))
    handler = AsyncMock(return_value=object())
    result = await JobDraftReviewMiddleware(reviewer, user_requests=["在指定目标计算并打印结果"]).awrap_tool_call(request, handler)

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
    result = await JobDraftReviewMiddleware(reviewer, user_requests=[user_text]).awrap_tool_call(request, handler)

    assert result is handler.return_value
    reviewer.with_structured_output.assert_not_called()


@pytest.mark.asyncio
async def test_literal_prefix_does_not_exempt_model_generated_arguments():
    request = _request(script_type="shell", script_content="componentctl changed-target", execution_method_quote="componentctl")
    reviewer = _reviewer(return_value=JobDraftReview(approved=False, reason="目标不在用户指定范围。"))
    handler = AsyncMock()
    result = await JobDraftReviewMiddleware(reviewer, user_requests=["请用 `componentctl` 检查 widget"]).awrap_tool_call(request, handler)

    assert result.status == "error"
    handler.assert_not_awaited()
    reviewer.with_structured_output.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(("failure", "expected"), [(TimeoutError, "审查超时"), (RuntimeError, "未取得有效回应")])
async def test_review_failure_preserves_retry_reason_without_exception_details(failure, expected):
    request = _request(script_type="shell", script_content="printf result")
    reviewer = _reviewer(side_effect=failure("provider-secret"))
    handler = AsyncMock()
    result = await JobDraftReviewMiddleware(reviewer, user_requests=["打印结果"]).awrap_tool_call(request, handler)

    handler.assert_not_awaited()
    assert result.status == "error" and expected in result.content
    assert "provider-secret" not in result.content
