import os
import subprocess

import pytest

from apps.opspilot.services.job_native_lifecycle_proof import derive_native_lifecycle_proof


def _response(line, *, command="supervisorctl status chronyd", object_name="chronyd"):
    return {"command": command, "output": line, "object_name": object_name}


@pytest.fixture
def native_query(tmp_path):
    command = tmp_path / "supervisorctl"
    command.write_text(
        '#!/bin/sh\n[ "$1" = status ] || exit 77\nprintf "%s\\n" "$NATIVE_FIXTURE_STATUS"\nexit "$NATIVE_FIXTURE_EXIT"\n',
        encoding="utf-8",
    )
    command.chmod(0o700)

    def invoke(script, status, exit_code=0):
        return subprocess.run(
            ["bash", "-c", script],
            env={"PATH": f"{tmp_path}{os.pathsep}{os.defpath}", "NATIVE_FIXTURE_STATUS": status, "NATIVE_FIXTURE_EXIT": str(exit_code)},
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )

    return invoke


def test_native_proof_extracts_the_actual_job_115_pid_and_preserves_the_successful_status_row(native_query):
    before = "chronyd                          RUNNING   pid 4061, uptime 0:04:49"
    after = "chronyd                          RUNNING   pid 4090, uptime 0:00:01"
    proof = derive_native_lifecycle_proof([_response(before)], "supervisorctl restart chronyd")
    assert proof is not None

    assert native_query(proof.transition_probe, before).stdout == "4061\n"
    assert native_query(proof.transition_probe, after).stdout == "4090\n"
    verification = native_query(proof.verification_script, after)
    assert verification.returncode == 0 and verification.stdout == f"{after}\n"


def test_native_proof_accepts_actual_job_112_pids_but_ignores_uptime_changes(native_query):
    discovery = "chronyd                          RUNNING   pid 3854, uptime 0:18:57"
    before = "chronyd                          RUNNING   pid 3854, uptime 0:20:42"
    after = "chronyd                          RUNNING   pid 4061, uptime 0:00:02"
    proof = derive_native_lifecycle_proof([_response(discovery)], "supervisorctl restart chronyd")
    assert proof is not None

    assert native_query(proof.transition_probe, discovery).stdout == native_query(proof.transition_probe, before).stdout == "3854\n"
    assert native_query(proof.transition_probe, after).stdout == "4061\n"


def test_generic_proof_requires_same_query_and_object_from_all_targets():
    first = _response("widget running PID: 4061;", command="componentctl status widget", object_name="widget")
    second = _response("widget RUNNING pid 4090.", command="componentctl status widget", object_name="widget")
    operation = "componentctl restart widget"

    assert derive_native_lifecycle_proof([first, second], operation) is not None
    assert derive_native_lifecycle_proof([first, {**second, "command": "componentctl status"}], operation) is None
    assert derive_native_lifecycle_proof([first, {**second, "object_name": "other"}], operation) is None


@pytest.mark.parametrize(
    "status",
    [
        "chronyd RUNNING pid 0,",
        "chronyd RUNNING pid",
        "chronyd STOPPED pid 4090,",
        "chronyd-backup RUNNING pid 4090,",
        "chronyd RUNNING pid 4090,\nchronyd RUNNING pid 4091,",
        "chronyd RUNNING pid 4090, " + "x" * 512,
    ],
)
def test_native_proof_never_accepts_invalid_or_ambiguous_runtime_status(native_query, status):
    proof = derive_native_lifecycle_proof([_response("chronyd RUNNING pid 4061,")], "supervisorctl restart chronyd")
    assert proof is not None
    for script in (proof.transition_probe, proof.verification_script):
        result = native_query(script, status)
        assert result.returncode != 0 and result.stdout == ""


def test_native_proof_does_not_report_status_from_an_unsuccessful_native_query(native_query):
    proof = derive_native_lifecycle_proof([_response("chronyd RUNNING pid 4061,")], "supervisorctl restart chronyd")
    assert proof is not None
    result = native_query(proof.verification_script, "chronyd RUNNING pid 4090,", exit_code=3)
    assert result.returncode == 3 and result.stdout == ""


def test_numeric_object_names_are_compared_as_exact_strings(native_query):
    observed = _response("01 RUNNING pid 4090,", command="supervisorctl status 01", object_name="01")
    proof = derive_native_lifecycle_proof([observed], "supervisorctl restart 01")
    assert proof is not None
    result = native_query(proof.transition_probe, "1 RUNNING pid 4090,")
    assert result.returncode != 0 and result.stdout == ""


@pytest.mark.parametrize(
    ("response", "operation"),
    [
        (_response("chronyd RUNNING pid 4061,"), "componentctl restart chronyd"),
        (_response("chronyd RUNNING pid 4061,"), "supervisorctl restart chronyd-backup"),
        (_response("chronyd RUNNING pid 4061,"), "supervisorctl restart chronyd || true"),
        (_response("chronyd RUNNING pid 4061,"), "supervisorctl status chronyd"),
        (_response("chronyd RUNNING pid 4061,", command="supervisorctl status chronyd-backup"), "supervisorctl restart chronyd"),
        (_response("-a RUNNING pid 4061,", command="supervisorctl status -a", object_name="-a"), "supervisorctl restart -a"),
        (_response("chronyd RUNNING pid -1"), "supervisorctl restart chronyd"),
        (_response("chronyd STARTING pid 4061,"), "supervisorctl restart chronyd"),
    ],
)
def test_native_proof_leaves_unsupported_shapes_to_the_existing_flow(response, operation):
    assert derive_native_lifecycle_proof([response], operation) is None
