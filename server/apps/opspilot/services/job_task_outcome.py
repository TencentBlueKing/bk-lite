"""把已确认作业的实际回执整理为任务结论。"""

import re
from dataclasses import dataclass
from typing import Literal

_TERMINAL_STATUS = {"成功", "失败", "部分失败"}
_TERMINAL_EXECUTION_STATUS = {"success", "failed", "timeout", "cancelled"}
_MAX_CAPTURE_CHARS = 128 * 1024
_MAX_VISIBLE_TARGETS = 8
_OPERATION_MARK = re.compile(r"\[主操作退出码\][ \t]+(-?\d{1,10})[ \t]*")
_VERIFICATION_MARK = re.compile(r"\[必需核验退出码\][ \t]+(-?\d{1,10})[ \t]*")
_TRANSITION_MARK = re.compile(r"对象标识变化[：:]\s*(.+?)\s+→\s+(.+)")

JobTaskStatus = Literal["not_submitted", "failed", "verification_failed", "verified", "partial", "unconfirmed", "cancelled"]


@dataclass(frozen=True)
class JobTaskOutcome:
    task_id: int
    status: JobTaskStatus
    text: str


@dataclass(frozen=True)
class _TargetOutcome:
    state: Literal["complete", "failed", "verification_failed", "unconfirmed"]
    detail: str
    state_line: str = ""
    transition: tuple[str, str] | None = None


def _display_text(value: str) -> str:
    value = "".join(character for character in " ".join(value.split()) if character.isprintable())
    return re.sub(r"([\\`*_\[\]<>|&])", r"\\\1", value[:120])


def _code_span(text: str) -> str:
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    delimiter = "`" * (longest + 1)
    return f"{delimiter} {text} {delimiter}"


def _excerpt_lines(lines):
    for line in lines:
        candidate = line.strip().replace("\t", " ")
        if candidate and candidate.isprintable() and len(candidate) <= 200 and not candidate.startswith("对象标识变化"):
            yield candidate


def _excerpt(lines) -> str:
    return next(_excerpt_lines(lines), "")


def _partial_primary_output(target, shown_line: str) -> list[str]:
    if not isinstance(target, dict) or target.get("output_limited") is True:
        return []
    stdout = target.get("stdout")
    if not isinstance(stdout, str) or len(stdout) > _MAX_CAPTURE_CHARS:
        return []
    lines = []
    for line in _excerpt_lines(stdout.splitlines()):
        if _OPERATION_MARK.fullmatch(line):
            break
        if line != shown_line:
            lines.append(line)
    excerpts = lines if len(lines) <= 6 else [*lines[:3], *lines[-3:]]
    return list(dict.fromkeys(excerpts))


def _wrapper_results(stdout: str) -> tuple[int, int, list[str]] | None:
    if not isinstance(stdout, str) or len(stdout) > _MAX_CAPTURE_CHARS:
        return None
    lines = stdout.splitlines()
    operation = [(i, match) for i, line in enumerate(lines) if (match := _OPERATION_MARK.fullmatch(line))]
    verification = [(i, match) for i, line in enumerate(lines) if (match := _VERIFICATION_MARK.fullmatch(line))]
    if len(operation) != 1 or len(verification) != 1:
        return None
    (begin, operation_match), (end, verification_match) = operation[0], verification[0]
    if begin >= end:
        return None
    return int(operation_match[1]), int(verification_match[1]), lines[begin + 1 : end]


def _transition(verification: list[str]) -> tuple[str, str] | None:
    lines = [row.strip() for row in verification if row.strip()]
    if not lines or sum(row.startswith("对象标识变化") for row in lines) != 1:
        return None
    match = _TRANSITION_MARK.fullmatch(lines[-1])
    if not match:
        return None
    before, after = (value.strip() for value in match.groups())
    if before == after or not all(0 < len(value) <= 256 and value.isprintable() for value in (before, after)):
        return None
    return before, after


def _target_outcome(target: dict, phase: str, *, verified: bool, requires_transition: bool) -> _TargetOutcome:
    if target.get("timed_out") is True:
        return _TargetOutcome("failed", "执行超时")
    exit_code = target.get("exit_code")
    if type(exit_code) is not int:
        return _TargetOutcome("unconfirmed", "缺少有效的目标退出状态")
    stdout = target.get("stdout")
    has_target = bool(target.get("name") or target.get("ip"))
    output_limited = target.get("output_limited") is True
    wrapper = _wrapper_results(stdout) if verified and has_target and not output_limited else None
    if exit_code or (wrapper and any(wrapper[:2])):
        stderr = target.get("stderr")
        error_line = _excerpt(stderr.splitlines()) if not output_limited and isinstance(stderr, str) and len(stderr) <= _MAX_CAPTURE_CHARS else ""
        if wrapper and wrapper[0]:
            return _TargetOutcome("failed", f"主操作退出码 {wrapper[0]}", error_line)
        if wrapper and wrapper[1]:
            detail = f"核验退出码 {wrapper[1]}"
            transition = _transition(wrapper[2]) if requires_transition else None
            if requires_transition and transition is None:
                detail += "，未能确认对象标识发生变化"
            return _TargetOutcome("verification_failed", detail, _excerpt(wrapper[2]), transition)
        return _TargetOutcome("failed", f"作业退出码 {exit_code}", error_line)
    if output_limited:
        return _TargetOutcome("unconfirmed", "回执输出不完整")
    if not has_target:
        return _TargetOutcome("unconfirmed", "回执缺少目标标识")
    if not verified:
        if requires_transition:
            return _TargetOutcome("unconfirmed", "缺少证明对象标识变化的独立核验")
        if phase in {"read", "script"}:
            line = _excerpt(stdout.splitlines()) if isinstance(stdout, str) and len(stdout) <= _MAX_CAPTURE_CHARS else ""
            if phase == "script":
                return _TargetOutcome("complete", "脚本执行成功", line)
            if line:
                return _TargetOutcome("complete", "查询成功", line)
        detail = "查询没有返回可确认的结果" if phase == "read" else "缺少独立核验依据"
        return _TargetOutcome("unconfirmed", detail)
    if not wrapper:
        return _TargetOutcome("unconfirmed", "缺少完整的主操作和独立核验回执")
    state_line = _excerpt(wrapper[2])
    transition = _transition(wrapper[2]) if requires_transition else None
    if requires_transition and transition is None:
        return _TargetOutcome("unconfirmed", "未能确认对象标识发生变化", state_line)
    return _TargetOutcome("complete", "主操作和独立核验通过", state_line, transition)


def job_task_outcome_from_receipt(title: str, phase: str, payload: dict, *, verified: bool, requires_transition: bool) -> JobTaskOutcome | None:
    """从同一份终态回执得到对话结论和业务状态。"""
    if not isinstance(payload, dict):
        return None
    task_id = payload.get("task_id")
    status = payload.get("status")
    execution_status = payload.get("execution_status")
    if (
        phase not in {"operation", "read", "script"}
        or not isinstance(title, str)
        or not title.strip()
        or type(task_id) is not int
        or task_id <= 0
        or not isinstance(status, str)
        or (execution_status is not None and (not isinstance(execution_status, str) or execution_status not in _TERMINAL_EXECUTION_STATUS))
    ):
        return None
    title = _display_text(title)
    if execution_status == "cancelled" or status in {"取消", "已取消"}:
        return JobTaskOutcome(task_id, "cancelled", f"**已取消「{title}」**")
    if status not in _TERMINAL_STATUS:
        return None

    targets = payload.get("targets")
    targets = targets if isinstance(targets, list) else []
    expected_count = payload.get("expected_target_count", payload.get("total_count"))
    expected_count = expected_count if type(expected_count) is int and expected_count >= 0 else len(targets)
    labels = [" ".join(str(target[key]) for key in ("name", "ip") if target.get(key)) if isinstance(target, dict) else "" for target in targets]
    duplicates = len({label for label in labels if label}) != sum(bool(label) for label in labels)
    matching_scope = len(targets) == expected_count and not duplicates
    outcomes = [
        _target_outcome(target, phase, verified=verified, requires_transition=requires_transition)
        if isinstance(target, dict)
        else _TargetOutcome("unconfirmed", "缺少逐目标回执")
        for target in targets
    ]
    complete_count = sum(outcome.state == "complete" for outcome in outcomes)
    all_verifications_failed = (
        phase == "operation" and matching_scope and expected_count > 0 and all(outcome.state == "verification_failed" for outcome in outcomes)
    )
    task_status: JobTaskStatus
    if matching_scope and expected_count and complete_count == expected_count and status == "成功" and execution_status in {None, "success"}:
        verb = "已执行" if phase == "script" else "已完成"
        headline = f"**{verb}「{title}」**"
        task_status = "unconfirmed" if phase == "script" else "verified"
    elif not duplicates and len(targets) <= expected_count and 0 < complete_count < expected_count:
        verb = "执行成功" if phase == "script" else "完成"
        headline = f"**「{title}」仅部分目标{verb}**"
        task_status = "partial"
    elif all_verifications_failed:
        scheduler_status = f"（作业状态为{status}）" if status in {"失败", "部分失败"} else ""
        headline = f"**「{title}」主操作已完成，核验未通过{scheduler_status}**"
        task_status = "verification_failed"
    elif phase == "operation" and (
        execution_status == "timeout" or any(isinstance(target, dict) and target.get("timed_out") is True for target in targets)
    ):
        headline = f"**「{title}」执行超时，变更结果未确认**"
        task_status = "unconfirmed"
    elif status in {"失败", "部分失败"} or any(outcome.state in {"failed", "verification_failed"} for outcome in outcomes):
        headline = f"**「{title}」执行失败**" if phase == "script" else f"**未完成「{title}」**"
        task_status = "failed"
    else:
        verb = "已执行" if phase == "script" else "已完成"
        headline = f"**未能确认「{title}」{verb}**"
        task_status = "unconfirmed"

    lines = [headline]
    for index, (label, outcome) in enumerate(zip(labels[:_MAX_VISIBLE_TARGETS], outcomes), 1):
        detail = outcome.detail
        if outcome.state == "verification_failed" and not all_verifications_failed:
            detail = "主操作已完成，核验未通过，" + detail
        text = f"- {_display_text(label) or f'目标 {index}'}，{detail}"
        if outcome.state_line:
            observation_label = {"verification_failed": "核验输出", "failed": "错误"}.get(outcome.state, "实测")
            text += f"，{observation_label} {_code_span(outcome.state_line)}"
        if task_status == "partial" and (primary := _partial_primary_output(targets[index - 1], outcome.state_line)):
            text += "，主操作输出（节选） " + "、".join(_code_span(line) for line in primary)
        if outcome.transition:
            before, after = outcome.transition
            text += f"，对象标识从 {_code_span(before)} 变为 {_code_span(after)}"
        lines.append(text)
    missing = expected_count - len(targets)
    if missing > 0:
        lines.append(f"- {missing} 个目标缺少回执")
    elif missing < 0 or duplicates:
        lines.append("- 目标回执数量或身份与确认范围不一致")
    elif not outcomes:
        lines.append("- 回执没有逐目标结果")
    if len(targets) > _MAX_VISIBLE_TARGETS:
        lines.append(f"- 其余 {len(targets) - _MAX_VISIBLE_TARGETS} 个目标见作业详情")
    return JobTaskOutcome(task_id, task_status, lines[0] + "\n\n" + "\n".join(lines[1:]))


def format_job_task_outcome(title: str, phase: str, payload: dict, *, verified: bool, requires_transition: bool) -> str:
    outcome = job_task_outcome_from_receipt(title, phase, payload, verified=verified, requires_transition=requires_transition)
    return outcome.text if outcome else ""
