"""真实 PG 验证编排 Worker 的原子线程归还连接，不依赖线程退出或垃圾回收。"""

import threading
from datetime import timedelta

import pytest
from django.db import connections
from django.db.backends.signals import connection_created

from apps.workflow.management.commands.run_workflow_worker import _run_atom_with_heartbeat
from apps.workflow.models import AtomDefinition

pytestmark = [pytest.mark.integration, pytest.mark.django_db]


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


def _run(execute):
    return _run_atom_with_heartbeat(
        client=None,
        execute=execute,
        runtime_inputs={"key": "missing"},
        interval=5,
        atom_execution=None,
        claim_token=None,
        lease_duration=timedelta(seconds=60),
        workflow_id="workflow-1",
        task_id="task-1",
        worker_id="worker-1",
        task_type="bklite_http_request",
    )


@pytest.mark.parametrize("max_age", [0, 3600, None])
def test_atom_thread_returns_connection_before_result_is_delivered(monkeypatch, worker_drivers, max_age):
    monkeypatch.setitem(connections.settings["default"], "CONN_MAX_AGE", max_age)
    output = {"message": "done"}

    def execute(inputs):
        assert AtomDefinition.objects.filter(key=inputs["key"]).first() is None
        return output

    for round_number in range(1, 4):
        assert _run(execute) is output
        assert len(worker_drivers) == round_number
        assert all(driver.closed for driver in worker_drivers)
    # 主线程连接不受影响，仍在测试事务内可用。
    assert AtomDefinition.objects.filter(key="missing").count() == 0


@pytest.mark.parametrize("error", [ValueError("atom failed"), KeyboardInterrupt()])
def test_atom_thread_returns_connection_and_preserves_exception(worker_drivers, error):
    def execute(inputs):
        assert AtomDefinition.objects.filter(key=inputs["key"]).first() is None
        raise error

    with pytest.raises(type(error)) as raised:
        _run(execute)

    assert raised.value is error
    assert len(worker_drivers) == 1
    assert worker_drivers[0].closed
