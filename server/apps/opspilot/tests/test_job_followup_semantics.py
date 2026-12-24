import json

import pytest
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from apps.opspilot.services.tool_policies.job_confirmation import JOB_TOOL, review_job_followup


class ReviewModel:
    """只返回语义审查结果，同时保留实际发给审查模型的消息。"""

    def __init__(self, verdict=None, error=None):
        self.verdict = verdict
        self.error = error
        self.calls = []

    def with_structured_output(self, schema, **kwargs):
        self.schema = schema
        return self

    async def ainvoke(self, messages, config=None):
        self.calls.append(messages)
        if self.error:
            raise self.error
        return self.schema(**self.verdict) if self.verdict is not None else None


def probe_receipt(task_id, output):
    return ToolMessage(
        name=JOB_TOOL,
        tool_call_id="probe-call",
        content=json.dumps({"task_id": task_id, "status": "成功", "targets": [{"stdout": output, "stderr": "", "exit_code": 0}]}, ensure_ascii=False),
        artifact={"task_id": task_id, "execution_status": "success"},
    )


def verdict(operation_ok=True, verification_ok=True, method_ok=True, evidence=(), reason=""):
    return {
        "value_trace": "无",
        "required_check_trace": "核对文件内容",
        "requires_transition": False,
        "runtime_observations_safe": True,
        "unrelated_check_can_fail_job": False,
        "operation_matches_goal": operation_ok,
        "verification_proves_goal": verification_ok,
        "direct_process_control": False,
        "execution_method_supported": method_ok,
        **{f"target_{i}_evidence": quote for i, quote in enumerate(evidence, start=1)},
        "reason": reason,
    }


@pytest.mark.asyncio
async def test_a_review_reports_missing_transition_and_stale_baseline_together():
    request = "重新发布组件并核验代次变化"
    candidate = {
        "script_type": "shell",
        "script_content": 'test "$(componentctl generation widget)" = old-12 && componentctl publish widget',
        "verification_script": "componentctl ready widget",
    }
    result = await review_job_followup(
        ReviewModel({**verdict(evidence=[1]), "requires_transition": True, "runtime_observations_safe": False}),
        [request],
        probe_receipt(34, "widget generation=old-12"),
        candidate,
    )
    assert result.kind == "transition"
    assert "transition_probe" in result.visible_reason
    assert "临时标识" in result.visible_reason


@pytest.mark.asyncio
async def test_reload_and_process_presence_do_not_justify_a_requested_restart():
    request = "重启 chronyd，然后核验该服务是否在运行"
    output = "system manager offline; current process 1711 chronyd"
    candidate = {
        "target_source": "node_mgmt",
        "target_ids": "container-7",
        "script_type": "shell",
        "script_content": 'kill -HUP "$(pgrep -x chronyd)"',
        "verification_script": "pgrep -x chronyd",
    }
    reason = "重载与所需重启不同，存活检查也无法证明发生过重启。"
    model = ReviewModel(verdict(False, False, False, reason=reason))
    result = await review_job_followup(model, [request], probe_receipt(34, output), candidate, executed_args={"script_content": "ps -e -o pid,comm"})
    assert reason in result.reason
    (messages,) = model.calls
    data = "\n".join(str(m.content) for m in messages if isinstance(m, HumanMessage))
    for fact in (request, "34", output, "ps -e -o pid,comm", "kill -HUP", "pgrep -x chronyd"):
        assert fact in data
    assert "kill -HUP" not in "\n".join(str(m.content) for m in messages if isinstance(m, SystemMessage))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("operation_ok", "verification_ok", "method_ok", "operation", "verification", "output", "reason"),
    [
        (False, True, True, "touch published", "cmp staged published", "both files accessible", "创建空文件无法发布已准备的内容。"),
        (True, False, True, "cp staged published", "test -e published", "both files accessible", "文件存在不足以证明内容一致。"),
        (True, True, False, "export-tool staged published", "cmp staged published", "export-tool unavailable", "目标未安装所选导出工具。"),
        (True, True, True, "cp staged published", "cmp staged published", "staged readable, published writable", ""),
    ],
)
async def test_file_publication_requires_the_operation_the_verification_and_a_supported_method(
    operation_ok, verification_ok, method_ok, operation, verification, output, reason
):
    model = ReviewModel(verdict(operation_ok, verification_ok, method_ok, evidence=[1], reason=reason))
    requests = ["发布暂存内容到目标文件", "请逐字节验证发布结果"]
    candidate = {
        "target_source": "manual",
        "target_ids": "9",
        "script_type": "shell",
        "script_content": operation,
        "verification_script": verification,
    }
    result = await review_job_followup(model, requests, probe_receipt(217, output), candidate)
    if reason:
        assert reason in result.reason
    else:
        assert result is None
    (messages,) = model.calls
    data = "\n".join(str(m.content) for m in messages if isinstance(m, HumanMessage))
    for fact in (*requests, "217", operation, verification, output):
        assert fact in data


@pytest.mark.asyncio
async def test_pre_submission_review_uses_probe_for_current_conditions_and_code_for_future_outcome():
    output = "release A active; revision=71"
    model = ReviewModel(verdict(evidence=[1]))
    probe = {"script_type": "shell", "script_content": "release-cli current A", "prepare_followup": True}
    candidate = {
        "script_type": "shell",
        "script_content": 'test "$(release-cli revision A)" = 71 && release-cli switch A --to 72',
        "verification_script": 'test "$(release-cli revision A)" = 72',
    }
    assert await review_job_followup(model, ["将 A 切换到版本 72，并核验当前版本"], probe_receipt(45, output), candidate, executed_args=probe) is None
    context = json.loads(next(message.content for message in model.calls[0] if isinstance(message, HumanMessage)))
    assert context["executed_args"] == probe
    assert context["receipt"]["targets"][0]["stdout"] == "[1] " + output
    assert context["candidate"] == candidate
    # 三项审查的时间点属于发给线上模型的 schema 契约。
    fields = model.schema.model_fields
    assert "当前" in fields["execution_method_supported"].description
    assert "将来" in fields["operation_matches_goal"].description
    assert "将来" in fields["verification_proves_goal"].description
    assert "样例" in fields["operation_matches_goal"].description and "可达" in fields["operation_matches_goal"].description
    assert "额外前提" in fields["verification_proves_goal"].description


@pytest.mark.asyncio
async def test_unrequested_failure_condition_keeps_the_confirmed_goal_from_gaining_a_dependency():
    candidate = {"script_type": "shell", "script_content": "cp staged published", "verification_script": "cmp staged published\nreport-client health"}
    model = ReviewModel({**verdict(evidence=[1]), "required_check_trace": "无", "unrelated_check_can_fail_job": True})
    reason = await review_job_followup(model, ["发布文件并核验内容"], probe_receipt(218, "staged readable"), candidate)
    assert "可选诊断" in reason.reason and "无" not in reason.reason


@pytest.mark.asyncio
async def test_a_positive_review_cannot_use_a_line_number_from_the_candidate_as_probe_evidence():
    model = ReviewModel(verdict(evidence=[218]))
    result = await review_job_followup(
        model,
        ["发布并核验文件"],
        probe_receipt(217, "file exists"),
        {"script_type": "shell", "script_content": "# [218] writer ready\ncp staged published", "verification_script": "cmp staged published"},
    )
    assert result and result.reason.strip()


@pytest.mark.asyncio
async def test_receipt_body_from_a_different_job_cannot_authorize_a_proposal():
    receipt = probe_receipt(217, "writer ready")
    receipt = receipt.model_copy(update={"artifact": {"task_id": 219, "execution_status": "success"}})
    model = ReviewModel(verdict(evidence=[218]))
    result = await review_job_followup(
        model, ["发布并核验文件"], receipt, {"script_type": "shell", "script_content": "cp staged published", "verification_script": "cmp staged published"}
    )
    assert result and result.reason.strip()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("evidence", "accepted"),
    [([1], False), ([1, 1], False), ([1, 2], True)],
)
async def test_each_target_requires_its_own_receipt_evidence(evidence, accepted):
    receipt = probe_receipt(220, "writer A ready")
    body = json.loads(receipt.content)
    body["targets"].append({"stdout": "writer B ready", "stderr": "", "exit_code": 0})
    receipt = receipt.model_copy(update={"content": json.dumps(body, ensure_ascii=False)})
    result = await review_job_followup(
        ReviewModel(verdict(evidence=evidence)),
        ["将暂存内容同步到两台主机并校验文件"],
        receipt,
        {"script_type": "shell", "script_content": "cp staged published", "verification_script": "cmp staged published", "target_ids": "A,B"},
    )
    if accepted:
        assert result is None
    else:
        assert result and result.reason.strip()


@pytest.mark.asyncio
@pytest.mark.parametrize("model", [ReviewModel(error=TimeoutError()), ReviewModel()])
async def test_unavailable_or_empty_semantic_review_keeps_the_draft_unapproved(model):
    result = await review_job_followup(
        model,
        ["发布并核验文件"],
        probe_receipt(218, "staged readable"),
        {"script_type": "shell", "script_content": "cp staged published", "verification_script": "cmp staged published"},
    )
    assert result and result.reason.strip()


@pytest.mark.parametrize(
    ("fresh", "probe", "reason"),
    [(True, "", "transition_probe"), (False, "", "transition_probe"), (False, "read-version", "临时标识"), (True, "read-version", "")],
)
@pytest.mark.asyncio
async def test_revision_change_requires_a_live_read_of_the_same_object(fresh, probe, reason):
    model = ReviewModel({**verdict(evidence=[1]), "requires_transition": True, "runtime_observations_safe": fresh})
    candidate = {"script_content": "roll-forward stable-name", "verification_script": "is-ready stable-name", "transition_probe": probe}
    result = await review_job_followup(model, ["更换部署版本并核验"], probe_receipt(7, "stable-name active generation=27"), candidate)
    assert reason in result.reason if reason else result is None


@pytest.mark.asyncio
async def test_extra_readable_information_is_not_a_prerequisite_for_drafting():
    model = ReviewModel({"read_only": True, "obtains_missing_fact": True, "necessary_before_draft": False, "reason": "日志只供可选诊断"})
    candidate = {"script_type": "shell", "script_content": "release-tool logs store", "prepare_followup": True}
    result = await review_job_followup(model, ["切换 store 版本并核验"], probe_receipt(8, "store current release=3"), candidate)
    assert result.kind == "script"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("authority", "owner_line", "explicit_method", "accepted"),
    [
        ("process_observation", 1, "", False),
        ("owner_response", 90, "", False),
        ("owner_response", 2, "", True),
        ("user_instruction", 0, "replace-worker --stop-by-pid --start-from-image widget", True),
        ("user_instruction", 0, "替换 widget 进程", False),
    ],
)
async def test_direct_process_control_requires_independent_authority(authority, owner_line, explicit_method, accepted):
    operation = "replace-worker --stop-by-pid --start-from-image widget"
    request = "替换 widget 进程" + ("，使用 " + explicit_method if explicit_method else "")
    candidate = {"script_content": operation, "verification_script": "widget status", "transition_probe": "widget generation"}
    evidence = "301 1 /opt/widget --serving"
    if authority == "owner_response":
        evidence += "\nowner-policy: widget lifecycle delegated to replace-worker"
    first = {**verdict(evidence=[1]), "direct_process_control": True}
    second = {"source": authority, "target_1_evidence": owner_line}
    model = ReviewModel(first)
    calls = []
    original = model.with_structured_output

    def select(schema, **kwargs):
        calls.append(schema)
        model.verdict = first if len(calls) == 1 else second
        return original(schema, **kwargs)

    model.with_structured_output = select
    issue = await review_job_followup(
        model, [request], probe_receipt(33, evidence), candidate, executed_args={"script_content": "host inventory widget"}
    )
    assert len(calls) == 2
    assert (issue is None) == accepted
    if issue:
        assert issue.kind == "prerequisite"
