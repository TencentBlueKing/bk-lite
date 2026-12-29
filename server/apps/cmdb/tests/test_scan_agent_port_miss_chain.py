import json
import subprocess
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
from django.utils.timezone import now

from apps.cmdb.models.scan_model import ScanExecution, ScanHit, ScanTask
from apps.cmdb.nats.nats import receive_scan_credential_result
from apps.cmdb.services.port_fingerprint import sync_builtin_port_fingerprints
from apps.cmdb.services.process_fingerprint import sync_builtin_process_fingerprints
from apps.cmdb.services.scan_trigger_service import poll_scan_finalize, trigger_scan_execution
from apps.cmdb.services.stargazer_collect_trigger import TriggerResult

pytestmark = pytest.mark.django_db

STARGAZER_ROOT = Path(__file__).resolve().parents[4] / "agents" / "stargazer"
AGENT_HOST = "172.18.102.62"
SKIP_HOST = "172.18.102.63"


def _scan_task(**overrides):
    values = {
        "name": "scan-agent-port-miss",
        "team": ["1"],
        "families": ["host"],
        "ip_ranges": [{"begin": AGENT_HOST, "end": SKIP_HOST}],
        "access_point": [{"id": "ap-1"}],
        "credentials": {"host": []},
        "cloud_region": {"id": 1},
        "timeout": 30,
    }
    values.update(overrides)
    return ScanTask.objects.create(**values)


def _patch_stargazer(mocker, *, scan_total=2):
    scan = mocker.patch(
        "apps.cmdb.services.scan_trigger_service.StargazerCollectTriggerClient.admit_scan_discover",
        return_value=TriggerResult("accepted", scan_total, scan_total),
    )
    mocker.patch("apps.cmdb.tasks.celery_tasks.finalize_scan_execution.apply_async")
    mocker.patch("apps.cmdb.tasks.celery_tasks.finalize_scan_execution.delay")
    return scan


def _trigger(mocker, **task_overrides):
    sync_builtin_port_fingerprints()
    sync_builtin_process_fingerprints()
    task = _scan_task(**task_overrides)
    execution = ScanExecution.objects.create(task=task)
    scan = _patch_stargazer(mocker, scan_total=2)
    trigger_scan_execution(execution.id)
    execution.refresh_from_db()
    return execution, scan.call_args.args[0]


def _run_stargazer(payload, scenario=None):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as handle:
        json.dump(payload, handle)
        payload_path = handle.name
    command = ["uv", "run", "python", "tests/scan_agent_port_miss_harness.py", "--payload-file", payload_path]
    if scenario:
        command.extend(["--scenario", scenario])
    else:
        command.append("--all")
    completed = subprocess.run(
        command,
        cwd=STARGAZER_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    Path(payload_path).unlink(missing_ok=True)
    if completed.returncode != 0:
        raise AssertionError(f"stargazer harness failed: {completed.stderr or completed.stdout}")
    return json.loads(completed.stdout)


def _rewrite_execution_id(events, execution_id):
    rewritten = []
    for event in events:
        item = dict(event)
        item["collect_task_id"] = execution_id
        rewritten.append(item)
    return rewritten


def _replay(events):
    responses = []
    for event in events:
        responses.append(receive_scan_credential_result(data=event))
    return responses


def test_empty_host_credentials_emit_agent_placeholder(mocker):
    _execution, body = _trigger(mocker)
    assert body["host_login"]["pool"] == [{"credential_id": "agent", "port": 22}]
    assert body["host_login"]["cloud_region"] == {"id": 1}
    assert body["host_login"]["execution_id"] == _execution.id
    assert body["collect_credentials"]["host"] == [{"credential_id": "agent", "port": 22}]
    assert "mysql" not in body["collect_credentials"]
    process_types = {item["target_type"] for item in body["process_fingerprints"]}
    port_types = {item["target_type"] for item in body["port_fingerprints"]}
    assert "mysql" in process_types
    assert "mysql" in port_types
    assert body["credential_result_subject"] == "receive_scan_credential_result"


def test_ssh_host_credentials_are_not_replaced_by_agent_placeholder(mocker):
    _execution, body = _trigger(
        mocker,
        credentials={"host": [{"credential_id": "cred-ssh", "username": "root", "password": "p"}]},
    )
    assert body["host_login"]["pool"][0]["credential_id"] == "cred-ssh"
    assert body["host_login"]["pool"][0]["username"] == "root"


def test_process_only_hit_then_done_completes_without_timeout(mocker):
    execution, _body = _trigger(mocker)
    mocker.patch("apps.cmdb.services.scan_finalize_service.write_scan_execution", return_value={"status": "written"})
    _replay(
        [
            {
                "collect_task_id": execution.id,
                "host": AGENT_HOST,
                "port": 0,
                "target_type": "mysql",
                "stage": "process",
                "status": "success",
                "credential_id": "",
                "snapshot": {"host": AGENT_HOST, "port": 0, "process": "/usr/sbin/mysqld"},
            },
            {"collect_task_id": execution.id, "stage": "done", "status": "success"},
        ]
    )
    hit = ScanHit.objects.get(execution=execution, host=AGENT_HOST, cmdb_model_id="mysql")
    assert hit.port == 0
    assert hit.confidence == ScanHit.CONFIDENCE_MEDIUM
    assert "process" in hit.evidence
    result = poll_scan_finalize(execution.id, execution.claim_token)
    execution.refresh_from_db()
    assert result["status"] == ScanExecution.STATUS_COMPLETED
    assert execution.status == ScanExecution.STATUS_COMPLETED
    assert execution.status != ScanExecution.STATUS_TIMED_OUT


def test_zero_hit_done_completes_with_empty_inventory(mocker):
    execution, _body = _trigger(mocker)
    mocker.patch("apps.cmdb.services.scan_finalize_service.write_scan_execution", return_value={"status": "written"})
    _replay([{"collect_task_id": execution.id, "stage": "done", "status": "success"}])
    assert ScanHit.objects.filter(execution=execution).count() == 0
    result = poll_scan_finalize(execution.id, execution.claim_token)
    execution.refresh_from_db()
    assert result["status"] == ScanExecution.STATUS_COMPLETED
    assert execution.status == ScanExecution.STATUS_COMPLETED


def test_missing_done_before_deadline_stays_running(mocker):
    execution, _body = _trigger(mocker)
    result = poll_scan_finalize(execution.id, execution.claim_token)
    execution.refresh_from_db()
    assert result["status"] == "waiting"
    assert execution.status == ScanExecution.STATUS_RUNNING


def test_missing_done_after_deadline_times_out(mocker):
    execution, _body = _trigger(mocker)
    mocker.patch("apps.cmdb.services.scan_finalize_service.write_scan_execution", return_value={"status": "written"})
    execution.deadline_at = now() - timedelta(minutes=1)
    execution.save(update_fields=["deadline_at"])
    result = poll_scan_finalize(execution.id, execution.claim_token)
    execution.refresh_from_db()
    assert result["status"] == ScanExecution.STATUS_TIMED_OUT
    assert execution.status == ScanExecution.STATUS_TIMED_OUT


def test_failed_done_still_marks_scan_done(mocker):
    execution, _body = _trigger(mocker)
    mocker.patch("apps.cmdb.services.scan_finalize_service.write_scan_execution", return_value={"status": "written"})
    _replay(
        [
            {
                "collect_task_id": execution.id,
                "host": AGENT_HOST,
                "port": 3306,
                "target_type": "mysql",
                "stage": "port",
                "status": "success",
            },
            {
                "collect_task_id": execution.id,
                "stage": "done",
                "status": "failed",
                "error_code": "node_lookup_failed",
            },
        ]
    )
    execution.refresh_from_db()
    assert execution.schedule["scan_done"] is True
    assert ScanHit.objects.filter(execution=execution, host=AGENT_HOST, port=3306).exists()
    result = poll_scan_finalize(execution.id, execution.claim_token)
    execution.refresh_from_db()
    assert result["status"] == ScanExecution.STATUS_COMPLETED
    assert execution.status != ScanExecution.STATUS_TIMED_OUT


@pytest.mark.integration
def test_real_chain_covers_port_miss_scenarios(mocker):
    execution, body = _trigger(mocker)
    mocker.patch("apps.cmdb.services.scan_finalize_service.write_scan_execution", return_value={"status": "written"})
    results = _run_stargazer(body)

    mysql_chain = results["port_miss_agent_mysql"]
    assert mysql_chain["events"][-1]["stage"] == "done"
    assert any(event.get("stage") == "process" and event.get("host") == AGENT_HOST for event in mysql_chain["events"])
    _replay(_rewrite_execution_id(mysql_chain["events"], execution.id))
    hit = ScanHit.objects.get(execution=execution, host=AGENT_HOST, cmdb_model_id="mysql")
    assert hit.confidence == ScanHit.CONFIDENCE_MEDIUM
    assert hit.port == 0
    poll = poll_scan_finalize(execution.id, execution.claim_token)
    execution.refresh_from_db()
    assert poll["status"] == ScanExecution.STATUS_COMPLETED
    assert execution.status != ScanExecution.STATUS_TIMED_OUT

    zero_execution, _zero_body = _trigger(mocker)
    zero_chain = results["port_miss_agent_no_match"]
    assert [event["stage"] for event in zero_chain["events"] if event["stage"] == "process"] == []
    _replay(_rewrite_execution_id(zero_chain["events"], zero_execution.id))
    assert ScanHit.objects.filter(execution=zero_execution, cmdb_model_id="mysql").count() == 0
    zero_poll = poll_scan_finalize(zero_execution.id, zero_execution.claim_token)
    zero_execution.refresh_from_db()
    assert zero_poll["status"] == ScanExecution.STATUS_COMPLETED
    assert zero_execution.status != ScanExecution.STATUS_TIMED_OUT

    empty_execution, _empty_body = _trigger(mocker)
    empty_chain = results["empty_collect_with_credentials"]
    assert empty_chain["events"][-1]["stage"] == "done"
    _replay(_rewrite_execution_id(empty_chain["events"], empty_execution.id))
    empty_poll = poll_scan_finalize(empty_execution.id, empty_execution.claim_token)
    empty_execution.refresh_from_db()
    assert empty_poll["status"] == ScanExecution.STATUS_COMPLETED

    failed_execution, _failed_body = _trigger(mocker)
    failed_chain = results["node_lookup_failure"]
    assert failed_chain["events"][-1]["error_code"] == "node_lookup_failed"
    _replay(_rewrite_execution_id(failed_chain["events"], failed_execution.id))
    failed_execution.refresh_from_db()
    assert failed_execution.schedule["scan_done"] is True
    failed_poll = poll_scan_finalize(failed_execution.id, failed_execution.claim_token)
    failed_execution.refresh_from_db()
    assert failed_poll["status"] == ScanExecution.STATUS_COMPLETED
    assert failed_execution.status != ScanExecution.STATUS_TIMED_OUT

    mixed = results["mixed_subnet"]
    mixed_process_hosts = {event["host"] for event in mixed["events"] if event["stage"] == "process"}
    mixed_port_hosts = {event["host"] for event in mixed["events"] if event["stage"] == "port"}
    assert mixed["payload"]["ip_ranges"] == [{"begin": AGENT_HOST, "end": "172.18.102.65"}]
    assert mixed["payload"]["skip_hosts"] == [SKIP_HOST]
    assert mixed_port_hosts == {"172.18.102.65"}
    assert mixed_process_hosts == {AGENT_HOST}
    assert mixed["listed_hosts"] == [AGENT_HOST]
    assert SKIP_HOST not in mixed["listed_hosts"]
    assert mixed["events"][-1]["stage"] == "done"
    assert mixed["payload"]["host_login"]["pool"][0]["credential_id"] == "agent"
    assert any(item["target_type"] == "mysql" for item in mixed["payload"]["process_fingerprints"])

    skip = results["skip_host_agent"]
    assert skip["listed_hosts"] == [AGENT_HOST]
    assert skip["payload"]["skip_hosts"] == [SKIP_HOST]

    windows = results["windows_agent"]
    assert windows["payload"]["ip_ranges"] == [{"begin": "172.18.102.66", "end": "172.18.102.66"}]
    assert [event["stage"] for event in windows["events"]] == ["done"]
    assert windows["listed_hosts"] == []

    unmanaged = results["port_miss_ssh_unmanaged"]
    assert [event["stage"] for event in unmanaged["events"]] == ["done"]
    assert unmanaged["listed_hosts"] == []
    assert unmanaged["subjects"] == []

    ssh_fallback = results["ssh_fallback_on_port_hit"]
    assert ssh_fallback["listed_hosts"] == ["172.18.102.65"]
    assert ssh_fallback["subjects"] == ["ssh.execute.ap-1"]
    assert ssh_fallback["events"][-1]["stage"] == "done"
