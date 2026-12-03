import pytest

from apps.opspilot.services.job_task_outcome import format_job_task_outcome


def _target(name="节点甲", *, exit_code=0, timed_out=False, stdout=""):
    return {"name": name, "exit_code": exit_code, "timed_out": timed_out, "stdout": stdout}


def _payload(*targets, status="成功", **fields):
    return {"task_id": 42, "status": status, "targets": list(targets), **fields}


def _wrapped(*verification_lines, operation_rc=0, verification_rc=0):
    return "\n".join(
        [
            "已调用管理接口",
            f"[主操作退出码] {operation_rc}",
            *verification_lines,
            f"[必需核验退出码] {verification_rc}",
            "附加诊断",
        ]
    )


@pytest.mark.parametrize("phase", ["preflight", "supplement", "unknown"])
def test_probe_receipts_do_not_render_a_task_conclusion(phase):
    text = format_job_task_outcome("重启组件", phase, _payload(_target(stdout="widget RUNNING")), verified=False, requires_transition=False)
    assert text == ""


def test_verified_terminal_operation_shows_actual_state_and_changed_identifier():
    result = _payload(_target(stdout=_wrapped("widget RUNNING", "对象标识变化：372 → 418")))
    text = format_job_task_outcome("重启组件并核验状态", "operation", result, verified=True, requires_transition=True)

    assert "已完成「重启组件并核验状态」" in text
    assert "节点甲" in text and "widget RUNNING" in text
    assert "对象标识从" in text and "372" in text and "418" in text
    assert "PID" not in text
    assert "已调用管理接口" not in text and "附加诊断" not in text
    assert "查看作业记录" not in text


@pytest.mark.parametrize(
    "stdout",
    [
        "widget RUNNING",
        "[主操作退出码] 0\nwidget RUNNING\n[主操作退出码] 0\n[必需核验退出码] 0",
        "[必需核验退出码] 0\nwidget RUNNING\n[主操作退出码] 0",
        _wrapped("widget RUNNING", "对象标识变化：372 → 372"),
        _wrapped("widget RUNNING"),
    ],
)
def test_incomplete_ambiguous_or_unchanged_verification_does_not_claim_completion(stdout):
    result = _payload(_target(stdout=stdout))
    text = format_job_task_outcome("重启组件", "operation", result, verified=True, requires_transition=True)
    assert "已完成「重启组件」" not in text
    assert "未能确认" in text


def test_partial_operation_names_success_failed_and_missing_targets():
    result = _payload(
        _target("节点甲", stdout=_wrapped("widget RUNNING")),
        _target("节点乙", exit_code=2, stdout=_wrapped("widget STOPPED", verification_rc=2)),
        _target("节点丙", exit_code=None),
        status="部分失败",
    )
    text = format_job_task_outcome("设置组件", "operation", result, verified=True, requires_transition=False)

    assert "部分" in text and "已完成「设置组件」" not in text
    assert "节点甲" in text and "widget RUNNING" in text
    assert "节点乙" in text and "widget STOPPED" in text and "核验退出码 2" in text
    assert "节点丙" in text and "缺少" in text


def test_success_label_with_missing_target_or_unverified_operation_does_not_claim_task_success():
    for result, verified in (
        (_payload(_target(stdout=_wrapped("widget RUNNING")), expected_target_count=2), True),
        (_payload(_target(stdout="script exited without verified state")), False),
        (_payload(), True),
    ):
        text = format_job_task_outcome("启动组件", "operation", result, verified=verified, requires_transition=False)
        assert "已完成「启动组件」" not in text
        assert "未能确认" in text or "部分" in text


def test_read_only_terminal_result_shows_the_actual_query_output():
    result = _payload(_target(stdout="widget RUNNING"))
    text = format_job_task_outcome("查询组件状态", "read", result, verified=False, requires_transition=False)
    assert "查询组件状态" in text and "widget RUNNING" in text
    assert "重启" not in text


def test_pending_or_unbound_payload_does_not_render_conclusion():
    assert format_job_task_outcome("查询组件", "read", _payload(status="仍在执行"), verified=False, requires_transition=False) == ""
    assert format_job_task_outcome("查询组件", "read", {"status": "成功"}, verified=False, requires_transition=False) == ""


def test_timeout_is_never_reported_as_completed_even_with_success_markers():
    result = _payload(_target(timed_out=True, stdout=_wrapped("widget RUNNING")), status="失败")
    text = format_job_task_outcome("设置组件", "operation", result, verified=True, requires_transition=False)
    assert "超时" in text and "已完成「设置组件」" not in text


@pytest.mark.parametrize(
    "targets,expected_count",
    [
        ([_target("节点甲", stdout=_wrapped("widget RUNNING")), _target("节点甲", stdout=_wrapped("widget RUNNING"))], 2),
        ([_target("节点甲", stdout=_wrapped("widget RUNNING")), _target("节点乙", stdout=_wrapped("widget RUNNING"))], 1),
    ],
)
def test_target_identity_or_count_mismatch_does_not_claim_completion(targets, expected_count):
    result = _payload(*targets, expected_target_count=expected_count)
    text = format_job_task_outcome("启动组件", "operation", result, verified=True, requires_transition=False)
    assert "已完成「启动组件」" not in text
    assert "与确认范围不一致" in text
