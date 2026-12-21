import pytest

from apps.opspilot.services.job_followup_evidence import (
    followup_evidence_for_review,
    grounded_probe_responses,
    has_unobserved_probe_location,
    record_followup_evidence,
    recorded_probe,
    response_identifies_object,
)


def _args(ids="a,b", *, source="node_mgmt", command="read-manager"):
    return {"target_source": source, "target_ids": ids, "script_content": command, "prepare_followup": True}


def _target(name, ip, stdout, *, exit_code=0, stderr=""):
    return {"name": name, "ip": ip, "stdout": stdout, "stderr": stderr, "exit_code": exit_code, "timed_out": False}


def _receipt(task_id, *targets, status="成功", execution_status="success"):
    return {"task_id": task_id, "status": status, "execution_status": execution_status, "targets": list(targets)}


@pytest.mark.parametrize("option", ["-c /etc/widget.conf", "-c/etc/widget.conf", "--config=/etc/widget.conf"])
def test_probe_location_requires_evidence_on_every_target_or_an_explicit_user_value(option):
    script = f"componentctl {option} status widget"
    first = {"stdout": "active config: /etc/widget.conf"}
    assert has_unobserved_probe_location(script, [], [first, {"stdout": "/etc/widget.conf.backup"}])
    assert has_unobserved_probe_location(script, [], [first, {"stdout": "Error: could not find config file /etc/widget.conf"}])
    assert not has_unobserved_probe_location(script, [], [first, first])
    assert not has_unobserved_probe_location(script, ["指定 /etc/widget.conf 查询 widget"], [first, {}])


def test_default_native_connection_and_positional_object_paths_are_allowed():
    assert not has_unobserved_probe_location("componentctl status widget", [], [{}])
    assert not has_unobserved_probe_location("componentctl status -- /work/widget", [], [{}])
    assert has_unobserved_probe_location("componentctl --endpoint=unix:///run/widget.sock status widget", [], [{}])


def test_review_accumulates_real_outputs_per_target_across_confirmed_probes():
    prior = _receipt(
        75,
        _target("a", "10.0.0.7", "manager-a version 1", exit_code=3),
        _target("b", "10.0.0.8", "manager-b version 1"),
        status="失败",
        execution_status="failed",
    )
    latest = _receipt(76, _target("b", "10.0.0.8", "owner-b"), _target("a", "10.0.0.7", "owner-a", stderr="a warning"))
    previous = record_followup_evidence(None, receipt=prior, executed_args=_args(command="read-manager"))
    stored = record_followup_evidence(previous, receipt=latest, executed_args=_args(command="read-owner"))

    b, a = followup_evidence_for_review(stored, receipt=latest, executed_args=_args(command="read-owner"))

    assert b["stdout"].splitlines() == ["manager-b version 1", "owner-b"]
    assert a["stdout"].splitlines() == ["manager-a version 1", "owner-a"]
    assert a["stderr"] == "a warning"
    assert [(item["task_id"], item["execution_status"], item["exit_code"]) for item in a["observations"]] == [
        (75, "failed", 3),
        (76, "success", 0),
    ]
    assert [item["executed_script"] for item in b["observations"]] == ["read-manager", "read-owner"]
    assert [item["stdout_line_count"] for item in a["observations"]] == [1, 1]


def test_evidence_cannot_cross_a_confirmed_target_scope_or_an_ambiguous_target_receipt():
    prior = _receipt(75, _target("a", "10.0.0.7", "old-a"), _target("b", "10.0.0.8", "old-b"))
    latest = _receipt(76, _target("a", "10.0.0.7", "new-a"), _target("b", "10.0.0.8", "new-b"))
    previous = record_followup_evidence(None, receipt=prior, executed_args=_args())

    for args in (_args("a,c"), _args(source="manual")):
        targets = followup_evidence_for_review(previous, receipt=latest, executed_args=args)
        assert [target["stdout"] for target in targets] == ["new-a", "new-b"]

    invalid_identity = _receipt(76, _target("a", "10.0.0.7", "new-a"), _target("a", "10.0.0.7", "duplicate-a"))
    targets = followup_evidence_for_review(previous, receipt=invalid_identity, executed_args=_args())
    assert [target["stdout"] for target in targets] == ["new-a", "duplicate-a"]


def test_evidence_is_bounded_and_replayed_task_ids_do_not_duplicate_observations():
    args = _args("a", command="inspect selected object\n" * 1_200)
    stored = None
    for task_id in range(1, 20):
        latest = _receipt(task_id, _target("a", "10.0.0.7", f"begin {task_id}\n" + "sandbox diagnostic\n" * 2_000 + f"end {task_id}"))
        stored = record_followup_evidence(stored, receipt=latest, executed_args=args)
    stored = record_followup_evidence(stored, receipt=latest, executed_args=args)

    (target,) = followup_evidence_for_review(stored, receipt=latest, executed_args=args)
    task_ids = [item["task_id"] for item in target["observations"]]
    assert task_ids == sorted(set(task_ids))
    assert task_ids[-1] == 19 and 1 not in task_ids
    assert "end 19" in target["stdout"]
    assert all(len(item["executed_script"]) < len(args["script_content"]) for item in target["observations"])
    assert len(target["stdout"]) < len(latest["targets"][0]["stdout"])


def test_probe_history_keeps_a_completed_query_after_its_raw_output_ages_out():
    original = _args("a", command="componentctl status 'api.widget'")
    prior = _receipt(75, _target("a", "10.0.0.7", "componentctl: command not found", exit_code=127))
    stored = record_followup_evidence(None, receipt=prior, executed_args=original)
    legacy = {"target_source": stored["target_source"], "target_ids": stored["target_ids"], "receipts": stored["receipts"]}
    same_query = _args("a", command="componentctl   status api.widget")
    assert recorded_probe(legacy, executed_args=same_query)

    stored = legacy
    for task_id in range(76, 90):
        args = _args("a", command=f"componentctl status other-{task_id}")
        current = _receipt(task_id, _target("a", "10.0.0.7", "output for a different object"))
        stored = record_followup_evidence(stored, receipt=current, executed_args=args)

    assert 75 not in {item["task_id"] for item in stored["receipts"]}
    assert recorded_probe(stored, executed_args=same_query)
    assert not recorded_probe(stored, executed_args=_args("b", command=same_query["script_content"]))
    assert not recorded_probe(stored, executed_args={**same_query, "target_source": "manual"})
    assert not recorded_probe(stored, executed_args=_args("a", command="/usr/bin/componentctl status api.widget"))

    rebound = _receipt(90, _target("a", "10.0.0.9", "output from the replacement target"))
    stored = record_followup_evidence(stored, receipt=rebound, executed_args=args)
    assert not recorded_probe(stored, executed_args=same_query)


def test_mixed_output_keeps_script_provenance_without_claiming_native_object_proof():
    original = _args("a", command="uname -s\nls -ld /work")
    first = _receipt(80, _target("a", "10.0.0.7", "Linux\n\ndrwx------ /work", stderr="optional warning"))
    stored = record_followup_evidence(None, receipt=first, executed_args=original)
    current = _receipt(81, _target("a", "10.0.0.7", "api.widget RUNNING"))
    args = _args("a", command="componentctl status api.widget")

    (target,) = followup_evidence_for_review(stored, receipt=current, executed_args=args)

    mixed, direct = target["observations"]
    assert mixed["executed_script"] == original["script_content"]
    assert mixed["stdout_line_range"] == [1, 2]
    assert mixed["stderr_line_range"] == [1, 1]
    assert direct["stdout_line_range"] == [3, 3]
    assert direct["stderr_line_range"] is None
    assert grounded_probe_responses(stored, receipt=current, executed_args=args) == [
        [{"task_id": 81, "command": args["script_content"], "output": "api.widget RUNNING"}]
    ]


def test_legacy_unnamed_receipt_still_provides_latest_actual_target_output():
    latest = _receipt(76, {"stdout": "latest receipt output", "exit_code": 7}, status="失败", execution_status="failed")
    assert followup_evidence_for_review(None, receipt=latest, executed_args={}) == latest["targets"]


def test_an_unfinished_poll_does_not_discard_existing_terminal_observations():
    args = _args("a")
    terminal = _receipt(75, _target("a", "10.0.0.7", "known interface"))
    previous = record_followup_evidence(None, receipt=terminal, executed_args=args)
    unfinished = _receipt(76, status="仍在执行", execution_status="pending")
    assert record_followup_evidence(previous, receipt=unfinished, executed_args=args) == previous


@pytest.mark.parametrize(
    ("command", "stdout", "exit_code"),
    [
        ("command -v componentctl", "/usr/bin/componentctl", 0),
        ("pgrep -c widget", "1", 0),
        ("ps -e -o pid,ppid,comm", "123 1 widget", 0),
        ("printf 'widget RUNNING pid 123\\n'", "widget RUNNING pid 123", 0),
        ("componentctl status widget || printf 'widget RUNNING\\n'", "widget RUNNING", 0),
        ("componentctl status widget\nfalse", "widget RUNNING", 0),
        ("componentctl status widget", "/usr/bin/componentctl", 0),
        ("componentctl status widget", "123", 0),
        ("componentctl status widget", "123 1 widget", 0),
        ("componentctl status widget", "widget: no such process", 0),
        ("componentctl status widget", "widget RUNNING", 1),
    ],
)
def test_discovery_or_failed_queries_are_not_management_responses(command, stdout, exit_code):
    args = _args("a", command=command)
    receipt = _receipt(96, _target("a", "10.0.0.7", stdout, exit_code=exit_code))
    assert grounded_probe_responses(None, receipt=receipt, executed_args=args) == [[]]


def test_grounded_queries_follow_receipt_target_identity_and_direct_stdout():
    previous = _receipt(
        75,
        _target("a", "10.0.0.7", "api.widget RUNNING"),
        _target("b", "10.0.0.8", "worker.widget STOPPED"),
    )
    stored = record_followup_evidence(None, receipt=previous, executed_args=_args(command="componentctl list"))
    current = _receipt(
        76,
        _target("b", "10.0.0.8", "worker.widget RUNNING", stderr="api.widget RUNNING"),
        _target("a", "10.0.0.7", "api.widget RUNNING", exit_code=1),
        status="部分失败",
        execution_status="failed",
    )
    args = _args(command="componentctl status")

    b, a = grounded_probe_responses(stored, receipt=current, executed_args=args)

    assert b == [
        {"task_id": 76, "command": "componentctl status", "output": "worker.widget RUNNING"},
        {"task_id": 75, "command": "componentctl list", "output": "worker.widget STOPPED"},
    ]
    assert a == [{"task_id": 75, "command": "componentctl list", "output": "api.widget RUNNING"}]
    assert response_identifies_object(b[0], "worker.widget")
    assert not response_identifies_object(b[0], "widget")
    assert not response_identifies_object(b[0], "api.widget")


def test_malformed_target_identity_and_truncated_receipt_cannot_supply_a_response():
    args = _args("a", command="componentctl status widget")
    empty_identity = _receipt(96, {"stdout": "widget RUNNING", "exit_code": 0})
    assert grounded_probe_responses(None, receipt=empty_identity, executed_args=args) == []

    target = _target("a", "10.0.0.7", "widget RUNNING")
    for flag in ("output_limited", "timed_out"):
        receipt = _receipt(96, {**target, flag: True})
        assert grounded_probe_responses(None, receipt=receipt, executed_args=args) == [[]]

    receipt = _receipt(96, target)
    stored = record_followup_evidence(None, receipt=receipt, executed_args={**args, "include_process_tree": True})
    latest = _receipt(97, _target("a", "10.0.0.7", "1"))
    assert grounded_probe_responses(stored, receipt=latest, executed_args=_args("a", command="pgrep -c widget")) == [[]]


def test_status_lists_do_not_resolve_incidental_mentions_but_named_queries_can_report_labeled_objects():
    assert not response_identifies_object({"command": "componentctl list", "output": "worker RUNNING with widget"}, "widget")
    assert response_identifies_object({"command": "componentctl status widget", "output": "Object: widget (RUNNING)"}, "widget")
    assert response_identifies_object({"command": "stat /work/published", "output": "  File: /work/published"}, "/work/published")
