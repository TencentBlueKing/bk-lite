"""真实 PG 验证作业线程池的工作线程归还连接，不依赖线程退出或垃圾回收。"""

import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from django.db import connections
from django.db.backends.signals import connection_created

from apps.job_mgmt.constants import ExecutionStatus, ScriptType, TargetSource
from apps.job_mgmt.models import JobExecution
from apps.job_mgmt.services.file_distribution_runner import FileDistributionRunner
from apps.job_mgmt.services.script_execution_runner import ScriptExecutionRunner

pytestmark = [pytest.mark.integration, pytest.mark.django_db]

SCRIPT_RUNNER = "apps.job_mgmt.services.script_execution_runner"
TARGETS = [{"node_id": f"n{index}", "name": f"h{index}", "ip": f"10.0.0.{index}"} for index in range(1, 8)]


@pytest.fixture
def worker_drivers():
    if connections["default"].vendor != "postgresql":
        pytest.skip("需要 PostgreSQL 验证实际连接回收")
    drivers = []
    main_thread = threading.get_ident()

    def observe(sender, connection, **kwargs):
        if threading.get_ident() != main_thread:
            # 保留驱动引用，垃圾回收就不能替代应有的显式关闭。
            drivers.append(connection.connection)

    connection_created.connect(observe, weak=False)
    try:
        yield drivers
    finally:
        connection_created.disconnect(observe)
        for driver in drivers:
            driver.close()


def _execution(**fields):
    # 不是 JobExecution 实例，主线程跳过租约续期；工作线程照常按 id 查取消状态。
    return SimpleNamespace(id=987654321, timeout=60, **fields)


def _script_runner():
    runner = ScriptExecutionRunner(987654321)
    runner.MAX_WORKERS = 3
    return runner


@pytest.mark.parametrize("max_age", [0, 3600, None])
def test_script_worker_threads_return_connections_after_every_batch(monkeypatch, worker_drivers, max_age):
    monkeypatch.setitem(connections.settings["default"], "CONN_MAX_AGE", max_age)
    executor = MagicMock()
    executor.execute_local_stream.return_value = {"stdout": "ok", "stderr": "", "exit_code": 0}
    execution = _execution(target_source=TargetSource.NODE_MGMT, script_type=ScriptType.SHELL)

    with patch(f"{SCRIPT_RUNNER}.Executor", return_value=executor), patch(f"{SCRIPT_RUNNER}.publish_done_sentinel"):
        results = _script_runner()._run_via_sidecar(execution, TARGETS, "echo ok")

    assert [item["status"] for item in results] == [ExecutionStatus.SUCCESS] * len(TARGETS)
    assert executor.execute_local_stream.call_count == len(TARGETS)
    # 每个目标都在自己的工作线程里查过取消状态，并在返回前归还。
    assert len(worker_drivers) == len(TARGETS)
    assert all(driver.closed for driver in worker_drivers)
    # 主线程连接不受影响，仍在测试事务内可用。
    assert JobExecution.objects.filter(id=execution.id).count() == 0


def test_script_worker_thread_returns_connection_when_target_raises(monkeypatch, worker_drivers):
    runner = _script_runner()
    error = RuntimeError("target exploded")

    def explode(target_info, *args):
        assert runner.is_cancelled(987654321) is False
        raise error

    monkeypatch.setattr(runner, "execute_script_on_target", explode)
    execution = _execution(target_source=TargetSource.NODE_MGMT, script_type=ScriptType.SHELL)

    with patch(f"{SCRIPT_RUNNER}.publish_done_sentinel"):
        results = runner._run_via_sidecar(execution, TARGETS[:3], "echo ok")

    # 原有失败语义不变：异常由收集端转成该目标的失败结果。
    assert [item["status"] for item in results] == [ExecutionStatus.FAILED] * 3
    assert {item["error_message"] for item in results} == {"target exploded"}
    assert len(worker_drivers) == 3
    assert all(driver.closed for driver in worker_drivers)


@pytest.mark.parametrize("max_age", [0, 3600, None])
def test_file_distribution_worker_threads_return_connections_after_every_batch(monkeypatch, worker_drivers, max_age):
    monkeypatch.setitem(connections.settings["default"], "CONN_MAX_AGE", max_age)
    runner = FileDistributionRunner(987654321)
    runner.MAX_WORKERS = 3
    execution = _execution(target_source=TargetSource.NODE_MGMT)
    files = [{"name": "a.txt", "file_key": "k1"}, {"name": "b.txt", "file_key": "k2"}]

    with patch.object(FileDistributionRunner, "download_to_local_target", return_value="success") as download:
        results = runner.run_distribution_for_targets(execution, TARGETS, files, "/tmp/app", True, "distribute_files_task")

    assert [item["status"] for item in results] == [ExecutionStatus.SUCCESS] * len(TARGETS)
    assert download.call_count == len(TARGETS) * len(files)
    assert len(worker_drivers) == len(TARGETS)
    assert all(driver.closed for driver in worker_drivers)
    assert JobExecution.objects.filter(id=execution.id).count() == 0


def test_file_worker_thread_returns_connection_when_target_raises(monkeypatch, worker_drivers):
    runner = FileDistributionRunner(987654321)
    runner.MAX_WORKERS = 3
    error = RuntimeError("target exploded")

    def explode(target_info, *args):
        assert runner.is_cancelled(987654321) is False
        raise error

    monkeypatch.setattr(runner, "distribute_file_to_target", explode)
    execution = _execution(target_source=TargetSource.NODE_MGMT)
    files = [{"name": "a.txt", "file_key": "k1"}]

    results = runner.run_distribution_for_targets(execution, TARGETS[:3], files, "/tmp/app", True, "distribute_files_task")

    # 原有失败语义不变：异常由收集端转成该目标的失败结果。
    assert [item["status"] for item in results] == [ExecutionStatus.FAILED] * 3
    assert {item["error_message"] for item in results} == {"target exploded"}
    assert len(worker_drivers) == 3
    assert all(driver.closed for driver in worker_drivers)
