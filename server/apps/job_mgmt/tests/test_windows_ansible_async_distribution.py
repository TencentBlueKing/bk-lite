"""Windows Ansible 文件分发不再占住 Celery job 槽位。"""

import logging
from datetime import timedelta
from unittest.mock import MagicMock

import pytest
from django.utils import timezone

from apps.job_mgmt import config as job_config
from apps.job_mgmt.constants import ExecutionStatus, ExecutorDriver, JobType, OSType, SSHCredentialType, TargetSource
from apps.job_mgmt.models import JobExecution, Target, WindowsAnsibleFileDispatch
from apps.job_mgmt.services.execution_base_service import ExecutionTaskBaseService
from apps.job_mgmt.services.file_distribution_runner import FileDistributionRunner
from apps.job_mgmt.services.windows_ansible_file_distribution import (
    MSG_CANCEL_WAIT,
    MSG_QUERY_UNKNOWN,
    MSG_TIMEOUT,
    WindowsAnsibleFileDistributionService as Service,
)
from apps.job_mgmt.tasks import advance_windows_ansible_file_distribution, dispatch_pending_job_completion_outbox

pytestmark = [pytest.mark.unit, pytest.mark.django_db]

SERVICE = "apps.job_mgmt.services.windows_ansible_file_distribution"
RUNNER = "apps.job_mgmt.services.file_distribution_runner"
FORBIDDEN = ("远端拷贝已停止", "远程拷贝已停止", "已停止远端拷贝", "远端复制已停止")
Phase = WindowsAnsibleFileDispatch.Phase
Pending = WindowsAnsibleFileDispatch.PendingRpc


def _assert_honest(value):
    text = str(value)
    for phrase in FORBIDDEN:
        assert phrase not in text


@pytest.fixture(autouse=True)
def _identity_decrypt(monkeypatch):
    monkeypatch.setattr(ExecutionTaskBaseService, "decrypt_password", staticmethod(lambda value: value))


@pytest.fixture
def ansible(monkeypatch):
    executor = MagicMock()
    executor.playbook.return_value = {"accepted": True, "task_id": "ignored-by-state-machine"}
    executor.task_query.return_value = {"status": "running"}
    monkeypatch.setattr(f"{SERVICE}.AnsibleExecutor", lambda node_id: executor)
    monkeypatch.setattr(ExecutionTaskBaseService, "_get_ansible_node", staticmethod(lambda cloud_region_id: "ansible-node"))
    return executor


@pytest.fixture(autouse=True)
def _capture_schedule(monkeypatch):
    scheduled = []

    def apply_async(*args, **kwargs):
        scheduled.append(kwargs.get("args") or (args[0] if args else None))
        return None

    monkeypatch.setattr(advance_windows_ansible_file_distribution, "apply_async", apply_async)
    return scheduled


def _execution(**overrides):
    defaults = {
        "name": "dist",
        "job_type": JobType.FILE_DISTRIBUTION,
        "status": ExecutionStatus.RUNNING,
        "target_source": TargetSource.MANUAL,
        "target_list": [],
        "files": [{"name": "a.txt", "file_key": "k-a"}, {"name": "b.txt", "file_key": "k-b"}],
        "target_path": "C:/dist",
        "timeout": 60,
        "team": [1],
    }
    defaults.update(overrides)
    return JobExecution.objects.create(**defaults)


def _windows(**overrides):
    defaults = {
        "name": "win-1",
        "ip": "10.0.0.8",
        "os_type": OSType.WINDOWS,
        "driver": ExecutorDriver.ANSIBLE,
        "cloud_region_id": 9,
        "winrm_port": 5986,
        "winrm_user": "Administrator",
        "winrm_password": "secret",
        "team": [1],
    }
    defaults.update(overrides)
    return Target.objects.create(**defaults)


def _linux(**overrides):
    defaults = {
        "name": "linux-1",
        "ip": "10.0.0.9",
        "os_type": OSType.LINUX,
        "driver": ExecutorDriver.SIDECAR,
        "node_id": "node-linux",
        "ssh_port": 22,
        "ssh_user": "root",
        "ssh_credential_type": SSHCredentialType.PASSWORD,
        "ssh_password": "secret",
        "team": [1],
    }
    defaults.update(overrides)
    return Target.objects.create(**defaults)


def _bind(execution, *targets):
    execution.target_list = [{"target_id": target.id, "name": target.name, "ip": target.ip} for target in targets]
    execution.total_count = len(targets)
    execution.save(update_fields=["target_list", "total_count", "updated_at"])
    return execution


def _schedule(execution, targets, *, sync_expected=False):
    pairs = [({"target_id": target.id, "name": target.name, "ip": target.ip}, target) for target in targets]
    Service.ensure_scheduled(
        execution,
        pairs,
        execution.files,
        execution.target_path,
        True,
        sync_expected=sync_expected,
    )
    return list(WindowsAnsibleFileDispatch.objects.filter(execution=execution).order_by("id"))


def _pump(dispatch_id, limit=8):
    for _ in range(limit):
        WindowsAnsibleFileDispatch.objects.filter(pk=dispatch_id).update(next_action_at=timezone.now() - timedelta(seconds=1))
        Service.advance(dispatch_id)
        dispatch = WindowsAnsibleFileDispatch.objects.get(pk=dispatch_id)
        if dispatch.phase in (Phase.DONE, Phase.STOPPED):
            return dispatch
    return WindowsAnsibleFileDispatch.objects.get(pk=dispatch_id)


def _success_query():
    return {"status": "success", "result": {"success": True, "result": [{"status": "success", "host": "10.0.0.8"}], "error": ""}}


def _failed_query(message):
    return {
        "status": "failed",
        "result": {"success": False, "result": [{"status": "failed", "error_message": message}], "error": message},
    }


def test_run_returns_while_windows_ansible_is_still_open(monkeypatch, ansible):
    windows = _windows()
    execution = _bind(_execution(status=ExecutionStatus.PENDING), windows)
    monkeypatch.setattr(f"{RUNNER}.time.sleep", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("slept")))
    monkeypatch.setattr(
        FileDistributionRunner,
        "_download_to_windows_via_ansible",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("sync poll")),
    )

    FileDistributionRunner(execution.id).run()

    execution.refresh_from_db()
    dispatch = WindowsAnsibleFileDispatch.objects.get(execution=execution)
    assert execution.status == ExecutionStatus.RUNNING
    assert dispatch.phase == Phase.WAITING_SLOT
    assert dispatch.remote_task_id == ""
    assert execution.converge_deadline_at is not None
    deadline = execution.converge_deadline_at

    Service.advance(dispatch.id)
    execution.refresh_from_db()
    dispatch.refresh_from_db()
    assert execution.status == ExecutionStatus.RUNNING
    assert execution.converge_deadline_at == deadline
    assert dispatch.phase == Phase.POLLING
    assert dispatch.remote_task_id == f"file-dist-{execution.id}-{windows.id}-0"
    ansible.playbook.assert_called_once()
    assert ansible.playbook.call_args.kwargs["task_id"] == dispatch.remote_task_id
    assert ansible.playbook.call_args.kwargs["files"] == [execution.files[0]]


def test_short_task_runs_while_two_slow_distributions_are_polling(monkeypatch, ansible):
    monkeypatch.setattr(job_config, "WINDOWS_ANSIBLE_DIST_MAX_INFLIGHT", 4)
    first = _bind(_execution(name="slow-1", files=[{"name": "a.txt", "file_key": "k"}]), _windows(name="w1", ip="10.0.0.11"))
    second = _bind(_execution(name="slow-2", files=[{"name": "b.txt", "file_key": "k"}]), _windows(name="w2", ip="10.0.0.12"))
    dispatches = _schedule(first, [Target.objects.get(name="w1")]) + _schedule(second, [Target.objects.get(name="w2")])

    # concurrency=2：两个慢分发各占一次槽位提交后必须返回，短任务才能插进来。
    Service.advance(dispatches[0].id)
    Service.advance(dispatches[1].id)
    phases = list(WindowsAnsibleFileDispatch.objects.filter(id__in=[item.id for item in dispatches]).values_list("phase", flat=True))
    short_ran_while_open = all(phase == Phase.POLLING for phase in phases)

    assert short_ran_while_open is True
    assert ansible.task_query.call_count == 0
    assert ansible.playbook.call_count == 2


class _InlinePool:
    """在调用线程执行，避免 sqlite 测试库被线程池连接打断。"""

    def __init__(self, max_workers=None):
        self.max_workers = max_workers

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def submit(self, fn, *args, **kwargs):
        from concurrent.futures import Future

        future = Future()
        try:
            future.set_result(fn(*args, **kwargs))
        except Exception as exc:
            future.set_exception(exc)
        return future


def test_file_order_partial_failure_and_mixed_targets(monkeypatch, ansible):
    windows = _windows()
    linux = _linux()
    execution = _bind(_execution(status=ExecutionStatus.PENDING), windows, linux)
    monkeypatch.setattr(f"{RUNNER}.ThreadPoolExecutor", _InlinePool)
    # 同步执行时没有工作线程，不能关掉调用线程在测试事务里的连接。
    monkeypatch.setattr(f"{RUNNER}.run_in_pool_thread", lambda func, *args: func(*args))
    monkeypatch.setattr(FileDistributionRunner, "prepare_manual_directory", staticmethod(lambda *args, **kwargs: None))
    monkeypatch.setattr(FileDistributionRunner, "download_to_remote", staticmethod(lambda *args, **kwargs: {"success": True}))
    ansible.task_query.side_effect = [_failed_query("disk full"), _success_query()]

    FileDistributionRunner(execution.id).run()
    execution.refresh_from_db()
    assert execution.status == ExecutionStatus.RUNNING
    linux_result = next(item for item in execution.execution_results if item["target_key"] == str(linux.id))
    assert linux_result["status"] == ExecutionStatus.SUCCESS
    assert {item["target_key"] for item in execution.execution_results} == {str(linux.id)}

    dispatch = _pump(WindowsAnsibleFileDispatch.objects.get(execution=execution).id)
    execution.refresh_from_db()
    names = [call.kwargs["files"][0]["name"] for call in ansible.playbook.call_args_list]
    assert names == ["a.txt", "b.txt"]
    assert [item["task_id"] for item in dispatch.reservations] == [
        f"file-dist-{execution.id}-{windows.id}-0",
        f"file-dist-{execution.id}-{windows.id}-1",
    ]
    assert dispatch.remote_task_id == ""
    windows_result = next(item for item in execution.execution_results if item["target_key"] == str(windows.id))
    assert [item["file_name"] for item in windows_result["file_results"]] == ["a.txt", "b.txt"]
    assert windows_result["file_results"][0]["success"] is False
    assert "disk full" in windows_result["file_results"][0]["error"]
    assert windows_result["file_results"][1]["success"] is True
    assert windows_result["status"] == ExecutionStatus.FAILED
    assert execution.status == ExecutionStatus.FAILED
    assert {item["target_key"] for item in execution.execution_results} == {str(windows.id), str(linux.id)}


def test_async_half_cannot_finalize_before_sync_half(monkeypatch, ansible):
    windows = _windows()
    linux = _linux()
    execution = _bind(_execution(), windows, linux)
    ansible.task_query.return_value = _success_query()
    dispatches = _schedule(execution, [windows], sync_expected=True)
    _pump(dispatches[0].id, limit=4)

    execution.refresh_from_db()
    assert execution.status == ExecutionStatus.RUNNING
    assert [item["target_key"] for item in execution.execution_results] == [str(windows.id)]

    Service.record_sync_results(
        execution.id,
        [{"target_key": str(linux.id), "name": linux.name, "ip": linux.ip, "status": ExecutionStatus.SUCCESS, "file_results": []}],
    )
    execution.refresh_from_db()
    assert execution.status == ExecutionStatus.SUCCESS
    assert {item["target_key"] for item in execution.execution_results} == {str(windows.id), str(linux.id)}


def test_duplicate_delivery_and_crash_reuse_the_same_task_id(monkeypatch, ansible):
    windows = _windows()
    execution = _bind(_execution(files=[{"name": "a.txt", "file_key": "k"}]), windows)
    dispatch = _schedule(execution, [windows])[0]

    Service.advance(dispatch.id)
    Service.advance(dispatch.id)
    dispatch.refresh_from_db()
    task_id = dispatch.remote_task_id
    assert ansible.playbook.call_count == 1
    assert dispatch.submit_accepted is True

    WindowsAnsibleFileDispatch.objects.filter(pk=dispatch.id).update(
        phase=Phase.SUBMITTING,
        pending_rpc=Pending.SUBMIT_INFLIGHT,
        submit_accepted=False,
        submit_attempts=1,
        counts_inflight=True,
        next_action_at=timezone.now() - timedelta(seconds=1),
        remote_task_id=task_id,
    )
    ansible.task_query.return_value = {"status": "running"}
    Service.advance(dispatch.id)
    dispatch.refresh_from_db()
    assert ansible.playbook.call_count == 1
    assert dispatch.remote_task_id == task_id
    assert dispatch.submit_accepted is True
    assert dispatch.phase == Phase.POLLING


def test_unconfirmed_submit_queries_then_resubmits_same_task_id(monkeypatch, ansible):
    windows = _windows()
    execution = _bind(_execution(files=[{"name": "a.txt", "file_key": "k"}]), windows)
    task_id = f"file-dist-{execution.id}-{windows.id}-0"
    dispatch = WindowsAnsibleFileDispatch.objects.create(
        execution=execution,
        target_id=windows.id,
        target_key=str(windows.id),
        target_name=windows.name,
        target_ip=windows.ip,
        ansible_node_id="ansible-node",
        files=execution.files,
        target_path="C:/dist",
        timeout_seconds=60,
        phase=Phase.SUBMITTING,
        pending_rpc=Pending.SUBMIT_INFLIGHT,
        remote_task_id=task_id,
        submit_attempts=1,
        counts_inflight=True,
        file_deadline_at=timezone.now() + timedelta(seconds=60),
        next_action_at=timezone.now() - timedelta(seconds=1),
    )
    ansible.task_query.return_value = {"success": False, "error": f"task not found: {task_id}"}

    Service.advance(dispatch.id)
    dispatch.refresh_from_db()
    assert ansible.playbook.call_count == 0
    assert dispatch.remote_task_id == task_id
    assert dispatch.pending_rpc == Pending.SUBMIT

    WindowsAnsibleFileDispatch.objects.filter(pk=dispatch.id).update(next_action_at=timezone.now() - timedelta(seconds=1))
    Service.advance(dispatch.id)
    dispatch.refresh_from_db()
    assert ansible.playbook.call_count == 1
    assert ansible.playbook.call_args.kwargs["task_id"] == task_id
    assert dispatch.remote_task_id == task_id


def test_lost_schedule_is_compensated_without_a_new_task_id(monkeypatch, ansible):
    windows = _windows()
    execution = _bind(_execution(files=[{"name": "a.txt", "file_key": "k"}]), windows)
    task_id = f"file-dist-{execution.id}-{windows.id}-0"
    dispatch = WindowsAnsibleFileDispatch.objects.create(
        execution=execution,
        target_id=windows.id,
        target_key=str(windows.id),
        ansible_node_id="ansible-node",
        files=execution.files,
        target_path="C:/dist",
        timeout_seconds=60,
        phase=Phase.POLLING,
        pending_rpc=Pending.QUERY,
        remote_task_id=task_id,
        submit_accepted=True,
        submit_attempts=1,
        counts_inflight=True,
        file_deadline_at=timezone.now() + timedelta(seconds=60),
        next_action_at=timezone.now() - timedelta(seconds=5),
    )
    scheduled = []
    monkeypatch.setattr(advance_windows_ansible_file_distribution, "apply_async", lambda *args, **kwargs: scheduled.append(kwargs["args"]))

    assert Service.compensate_due() == 1
    assert scheduled == [[dispatch.id]]
    dispatch.refresh_from_db()
    assert dispatch.remote_task_id == task_id

    ansible.task_query.return_value = _success_query()
    WindowsAnsibleFileDispatch.objects.filter(pk=dispatch.id).update(next_action_at=timezone.now() - timedelta(seconds=1))
    Service.advance(dispatch.id)
    dispatch.refresh_from_db()
    execution.refresh_from_db()
    assert ansible.playbook.call_count == 0
    assert dispatch.phase == Phase.DONE
    assert dispatch.reservations[0]["task_id"] == task_id
    assert execution.status == ExecutionStatus.SUCCESS


def test_cancel_and_timeout_do_not_overwrite_terminal_state_or_send_the_next_file(monkeypatch, ansible):
    windows = _windows()
    execution = _bind(
        _execution(execution_results=[{"target_key": str(windows.id), "status": ExecutionStatus.SUCCESS}]),
        windows,
    )
    execution.status = ExecutionStatus.CANCELLED
    execution.save(update_fields=["status", "updated_at"])
    task_id = f"file-dist-{execution.id}-{windows.id}-0"
    dispatch = WindowsAnsibleFileDispatch.objects.create(
        execution=execution,
        target_id=windows.id,
        target_key=str(windows.id),
        ansible_node_id="ansible-node",
        files=execution.files,
        target_path="C:/dist",
        phase=Phase.POLLING,
        pending_rpc=Pending.QUERY,
        remote_task_id=task_id,
        submit_accepted=True,
        counts_inflight=True,
        file_deadline_at=timezone.now() + timedelta(seconds=60),
        next_action_at=timezone.now() - timedelta(seconds=1),
    )
    ansible.task_query.return_value = _success_query()

    Service.advance(dispatch.id)

    execution.refresh_from_db()
    dispatch.refresh_from_db()
    assert execution.status == ExecutionStatus.CANCELLED
    assert execution.execution_results == [{"target_key": str(windows.id), "status": ExecutionStatus.SUCCESS}]
    assert dispatch.phase == Phase.STOPPED
    assert dispatch.counts_inflight is False
    assert ansible.playbook.call_count == 0

    running = _bind(_execution(name="cancel-race"), _windows(name="win-race", ip="10.0.0.21"))
    race = WindowsAnsibleFileDispatch.objects.create(
        execution=running,
        target_id=running.target_list[0]["target_id"],
        target_key=str(running.target_list[0]["target_id"]),
        ansible_node_id="ansible-node",
        files=running.files,
        target_path="C:/dist",
        phase=Phase.POLLING,
        pending_rpc=Pending.QUERY,
        remote_task_id="file-dist-race-0",
        submit_accepted=True,
        counts_inflight=True,
        file_index=0,
        file_deadline_at=timezone.now() + timedelta(seconds=60),
        next_action_at=timezone.now() - timedelta(seconds=1),
    )

    def cancel_during_query(*args, **kwargs):
        JobExecution.objects.filter(pk=running.id).update(status=ExecutionStatus.CANCELLING)
        return _success_query()

    ansible.task_query.side_effect = cancel_during_query
    Service.advance(race.id)
    running.refresh_from_db()
    race.refresh_from_db()
    assert running.status == ExecutionStatus.CANCELLING
    assert race.phase == Phase.STOPPED
    assert race.file_index == 0
    assert ansible.playbook.call_count == 0
    assert MSG_CANCEL_WAIT in running.execution_results[0]["error_message"]
    _assert_honest(running.execution_results)

    timed = _bind(_execution(name="timeout"), _windows(name="win-timeout", ip="10.0.0.22"))
    timed_dispatch = WindowsAnsibleFileDispatch.objects.create(
        execution=timed,
        target_id=timed.target_list[0]["target_id"],
        target_key=str(timed.target_list[0]["target_id"]),
        ansible_node_id="ansible-node",
        files=timed.files,
        target_path="C:/dist",
        phase=Phase.POLLING,
        pending_rpc=Pending.QUERY,
        remote_task_id="file-dist-timeout-0",
        submit_accepted=True,
        counts_inflight=True,
        file_deadline_at=timezone.now() - timedelta(seconds=1),
        next_action_at=timezone.now() - timedelta(seconds=1),
    )
    ansible.task_query.side_effect = None
    ansible.task_query.return_value = {"status": "running"}
    Service.advance(timed_dispatch.id)
    timed.refresh_from_db()
    timed_dispatch.refresh_from_db()
    assert timed_dispatch.phase == Phase.STOPPED
    assert timed_dispatch.file_index == 0
    assert timed.status == ExecutionStatus.FAILED
    assert MSG_TIMEOUT in timed.execution_results[0]["error_message"]
    assert len(timed.execution_results[0]["file_results"]) == 1
    _assert_honest(timed.execution_results)
    assert ansible.playbook.call_count == 0


def test_query_failures_stop_at_the_configured_bound(monkeypatch, ansible):
    monkeypatch.setattr(job_config, "WINDOWS_ANSIBLE_DIST_MAX_QUERY_FAILURES", 2)
    windows = _windows()
    execution = _bind(_execution(files=[{"name": "a.txt", "file_key": "k"}, {"name": "b.txt", "file_key": "k2"}]), windows)
    dispatch = WindowsAnsibleFileDispatch.objects.create(
        execution=execution,
        target_id=windows.id,
        target_key=str(windows.id),
        ansible_node_id="ansible-node",
        files=execution.files,
        target_path="C:/dist",
        phase=Phase.POLLING,
        pending_rpc=Pending.QUERY,
        remote_task_id=f"file-dist-{execution.id}-{windows.id}-0",
        submit_accepted=True,
        counts_inflight=True,
        file_deadline_at=timezone.now() + timedelta(minutes=5),
        next_action_at=timezone.now() - timedelta(seconds=1),
    )
    ansible.task_query.side_effect = RuntimeError("broker down")

    stopped = _pump(dispatch.id, limit=4)
    execution.refresh_from_db()
    assert stopped.phase == Phase.STOPPED
    assert stopped.query_failures == 2
    assert stopped.file_index == 0
    assert MSG_QUERY_UNKNOWN in execution.execution_results[0]["error_message"]
    assert ansible.playbook.call_count == 0
    _assert_honest(execution.execution_results)


def test_cross_job_inflight_cap_queues_the_next_distribution(monkeypatch, ansible):
    monkeypatch.setattr(job_config, "WINDOWS_ANSIBLE_DIST_MAX_INFLIGHT", 1)
    first = _bind(_execution(name="cap-1", files=[{"name": "a.txt", "file_key": "k"}]), _windows(name="cap-win-1", ip="10.0.0.31"))
    second = _bind(_execution(name="cap-2", files=[{"name": "b.txt", "file_key": "k"}]), _windows(name="cap-win-2", ip="10.0.0.32"))
    first_dispatch = _schedule(first, [Target.objects.get(name="cap-win-1")])[0]
    second_dispatch = _schedule(second, [Target.objects.get(name="cap-win-2")])[0]

    Service.advance(first_dispatch.id)
    Service.advance(second_dispatch.id)
    second_dispatch.refresh_from_db()
    assert ansible.playbook.call_count == 1
    assert second_dispatch.phase == Phase.WAITING_SLOT
    assert second_dispatch.counts_inflight is False
    assert second_dispatch.remote_task_id == ""

    ansible.task_query.return_value = _success_query()
    _pump(first_dispatch.id, limit=3)
    WindowsAnsibleFileDispatch.objects.filter(pk=second_dispatch.id).update(next_action_at=timezone.now() - timedelta(seconds=1))
    Service.advance(second_dispatch.id)
    second_dispatch.refresh_from_db()
    assert ansible.playbook.call_count == 2
    assert second_dispatch.remote_task_id == f"file-dist-{second.id}-{second_dispatch.target_id}-0"


def test_submit_failure_log_keeps_template_and_hides_secret(caplog, monkeypatch, ansible):
    secret = "windows-ansible-secret-sentinel"
    error = RuntimeError(secret)
    ansible.playbook.side_effect = error
    windows = _windows()
    execution = _bind(_execution(files=[{"name": "a.txt", "file_key": "k"}]), windows)
    dispatch = _schedule(execution, [windows])[0]
    caplog.set_level(logging.ERROR, logger="job")

    Service.advance(dispatch.id)

    dispatch.refresh_from_db()
    execution.refresh_from_db()
    records = [record for record in caplog.records if record.exc_info]
    assert len(records) == 1
    record = records[0]
    assert record.msg == "windows ansible file distribution rpc failed: execution_id=%s, dispatch_id=%s, failed_stage=%s, error_type=%s"
    assert record.args == (execution.id, dispatch.id, "submit_playbook", "RuntimeError")
    rendered = record.getMessage()
    formatted = logging.Formatter().format(record)
    assert secret not in rendered
    assert secret not in formatted
    assert str(error) == secret
    assert dispatch.remote_task_id == f"file-dist-{execution.id}-{windows.id}-0"
    assert dispatch.pending_rpc == Pending.QUERY
    assert execution.status == ExecutionStatus.RUNNING
    assert execution.execution_results == []


def test_periodic_compensation_is_wired_into_the_existing_sweep(monkeypatch):
    monkeypatch.setattr(Service, "compensate_due", staticmethod(lambda **kwargs: 3))
    result = dispatch_pending_job_completion_outbox()
    assert result["windows_ansible_scheduled"] == 3


def test_closed_execution_releases_inflight_slot(monkeypatch, ansible):
    monkeypatch.setattr(job_config, "WINDOWS_ANSIBLE_DIST_MAX_INFLIGHT", 1)
    holder = _bind(_execution(name="holder", files=[{"name": "a.txt", "file_key": "k"}]), _windows(name="holder-win", ip="10.0.0.41"))
    holder.status = ExecutionStatus.TIMEOUT
    holder.save(update_fields=["status", "updated_at"])
    WindowsAnsibleFileDispatch.objects.create(
        execution=holder,
        target_id=holder.target_list[0]["target_id"],
        target_key=str(holder.target_list[0]["target_id"]),
        ansible_node_id="ansible-node",
        files=holder.files,
        target_path="C:/dist",
        phase=Phase.POLLING,
        pending_rpc=Pending.QUERY,
        remote_task_id="file-dist-held",
        submit_accepted=True,
        counts_inflight=True,
        next_action_at=timezone.now() + timedelta(minutes=10),
    )
    waiter = _bind(_execution(name="waiter", files=[{"name": "b.txt", "file_key": "k"}]), _windows(name="waiter-win", ip="10.0.0.42"))
    waiting = _schedule(waiter, [Target.objects.get(name="waiter-win")])[0]

    assert Service.compensate_due() == 1
    Service.advance(waiting.id)
    waiting.refresh_from_db()
    assert WindowsAnsibleFileDispatch.objects.get(remote_task_id="file-dist-held").counts_inflight is False
    assert waiting.phase == Phase.POLLING
    assert ansible.playbook.call_count == 1
