import asyncio

import pytest
from core.collection.contracts import RunSummary
from core.collection.enums import RunStatus
from core.collection.runtime import CollectionRequest, CollectionRuntime, CollectionRuntimeSettings, InMemoryRunStateStore, SubmissionStatus


class RecordingRunStateStore(InMemoryRunStateStore):
    def __init__(self):
        super().__init__()
        self.heartbeats = 0
        self.finishes = []

    async def heartbeat(self, lease, *, ttl_seconds):
        self.heartbeats += 1
        return await super().heartbeat(lease, ttl_seconds=ttl_seconds)

    async def finish(self, lease, status, summary=None):
        self.finishes.append((status, summary))
        return await super().finish(lease, status, summary)


class FailingFinishRunStateStore(RecordingRunStateStore):
    def __init__(self, failures):
        super().__init__()
        self.failures = failures

    async def finish(self, lease, status, summary=None):
        error = self.failures.get(lease.task_id)
        if error is not None:
            raise error
        return await super().finish(lease, status, summary)


@pytest.mark.asyncio
async def test_run_with_target_errors_finishes_as_completed_with_errors():
    tasks = []
    store = RecordingRunStateStore()

    async def execute(_request, _lease):
        return RunSummary(
            total=2,
            collection_succeeded=2,
            collection_failed=0,
            unreachable=0,
            deferred=0,
            skipped=0,
            publish_succeeded=1,
            publish_failed=1,
        )

    runtime = CollectionRuntime(
        state_store=store,
        execute=execute,
        schedule=lambda coroutine, *, name: tasks.append(asyncio.create_task(coroutine, name=name)) or tasks[-1],
        owner_id="pod-a",
    )
    await runtime.submit(
        CollectionRequest(
            task_id="completed-with-errors",
            plugin_ref="network.config",
            targets=("10.10.24.1", "10.10.24.2"),
            params={"collect_task_id": "formal-completed-with-errors"},
        )
    )

    await tasks[0]

    assert store.finishes[0][0] == RunStatus.COMPLETED_WITH_ERRORS
    assert runtime.active_runs == 0
    assert runtime.active_run_targets == 0
    assert not runtime.formal_collect_active("formal-completed-with-errors")


@pytest.mark.asyncio
async def test_round_marker_publish_failure_finishes_as_completed_with_errors():
    tasks = []
    store = RecordingRunStateStore()

    async def execute(_request, _lease):
        return RunSummary(
            total=1,
            collection_succeeded=1,
            collection_failed=0,
            unreachable=0,
            deferred=0,
            skipped=0,
            publish_succeeded=1,
            round_complete_marker_failed=1,
        )

    runtime = CollectionRuntime(
        state_store=store,
        execute=execute,
        schedule=lambda coroutine, *, name: tasks.append(asyncio.create_task(coroutine, name=name)) or tasks[-1],
        owner_id="pod-a",
    )
    await runtime.submit(
        CollectionRequest(
            task_id="marker-failed",
            plugin_ref="network.config",
            targets=("10.10.24.1",),
        )
    )

    await tasks[0]

    assert store.finishes[0][0] == RunStatus.COMPLETED_WITH_ERRORS
    assert store.finishes[0][1]["round_complete_marker_failed"] == 1


@pytest.mark.asyncio
async def test_run_lifecycle_logs_merge_searchable_context(monkeypatch):
    tasks = []
    logged = []

    def capture(message, *args):
        logged.append(message % args if args else message)

    async def execute(_request, _lease):
        return RunSummary(
            total=2,
            collection_succeeded=1,
            collection_failed=1,
            unreachable=0,
            deferred=0,
            skipped=0,
        )

    monkeypatch.setattr("core.collection.runtime.logger.info", capture)
    runtime = CollectionRuntime(
        state_store=InMemoryRunStateStore(),
        execute=execute,
        schedule=lambda coroutine, *, name: tasks.append(asyncio.create_task(coroutine, name=name)) or tasks[-1],
        owner_id="pod-a",
    )
    await runtime.submit(
        CollectionRequest(
            task_id="searchable-run",
            plugin_ref="network.config",
            targets=("10.0.0.1", "10.0.0.2"),
            credentials=({"credential_id": "credential-1"},),
            params={
                "model_id": "network",
                "plugin_name": "snmp_facts",
                "instance_id": "cmdb_network_7",
            },
        )
    )

    await tasks[0]

    assert len(logged) == 2
    assert "event=collection_run_started" in logged[0]
    assert "task_id=" not in logged[0]
    assert "plugin_ref=network.config" in logged[0]
    assert "plugin_name=" not in logged[0]
    assert "instance_id=cmdb_network_7" in logged[0]
    assert "任务开始" in logged[0]
    assert "目标数=2" in logged[0]
    assert "event=collection_run_terminal" in logged[1]
    assert "task_id=" not in logged[1]
    assert "instance_id=cmdb_network_7" in logged[1]
    assert "status=completed_with_errors" in logged[1]
    assert "model_id=" not in logged[1]
    assert "最终状态=" not in logged[1]
    assert "执行批次=" not in logged[1]
    assert "duration_ms=" in logged[1]


@pytest.mark.asyncio
async def test_same_task_id_and_request_only_schedule_one_collection_run(monkeypatch):
    started = asyncio.Event()
    release = asyncio.Event()
    scheduled_tasks = []
    warning_calls = []

    monkeypatch.setattr(
        "core.collection.runtime.logger.warning",
        lambda message, *args: warning_calls.append((message, args)),
    )

    async def execute(_request, _lease):
        started.set()
        await release.wait()

    def schedule(coroutine, *, name):
        task = asyncio.create_task(coroutine, name=name)
        scheduled_tasks.append(task)
        return task

    runtime = CollectionRuntime(
        state_store=InMemoryRunStateStore(),
        execute=execute,
        schedule=schedule,
        settings=CollectionRuntimeSettings(max_active_runs=2),
        owner_id="pod-a",
    )
    task_id = "collect-001\r\nforged=true"
    request = CollectionRequest(
        task_id=task_id,
        plugin_ref="mysql.config",
        targets=("10.10.24.1",),
        credentials=({"credential_id": "credential-1", "password": "duplicate-secret-sentinel"},),
        params={"model_id": "mysql", "collect_task_id": "formal-collect-001"},
    )

    first = await runtime.submit(request)
    await started.wait()
    duplicate = await runtime.submit(request)

    try:
        assert first.status == SubmissionStatus.ACCEPTED
        assert duplicate.status == SubmissionStatus.DUPLICATE_ACTIVE
        assert first.round_key
        assert duplicate.round_key == first.round_key
        assert first.round_key != first.task_id
        assert duplicate.task_id == first.task_id
        assert duplicate.fence == first.fence
        assert len(scheduled_tasks) == 1
        assert runtime.active_runs == 1
        assert runtime.active_run_targets == 1
        assert runtime.formal_collect_active("formal-collect-001")
        assert warning_calls == [
            (
                "event=collection_run_duplicate_skipped %s fence=%s",
                ("collect_task_id=formal-collect-001", first.fence),
            )
        ]
        rendered = warning_calls[0][0] % warning_calls[0][1]
        assert rendered == (
            "event=collection_run_duplicate_skipped "
            "collect_task_id=formal-collect-001 fence=1"
        )
        assert duplicate.task_id == task_id
        assert "duplicate-secret-sentinel" not in rendered
    finally:
        release.set()
        await scheduled_tasks[0]

    assert runtime.active_runs == 0
    assert runtime.active_run_targets == 0
    assert not runtime.formal_collect_active("formal-collect-001")


@pytest.mark.asyncio
async def test_active_collection_run_renews_its_fenced_lease():
    release = asyncio.Event()
    store = RecordingRunStateStore()

    async def execute(_request, _lease):
        await release.wait()

    runtime = CollectionRuntime(
        state_store=store,
        execute=execute,
        schedule=lambda coroutine, *, name: asyncio.create_task(coroutine, name=name),
        settings=CollectionRuntimeSettings(
            max_active_runs=1,
            lease_ttl_seconds=0.1,
            lease_heartbeat_seconds=0.01,
        ),
        owner_id="pod-a",
    )
    request = CollectionRequest(
        task_id="collect-heartbeat",
        plugin_ref="mysql.config",
        targets=("10.10.24.1",),
    )

    submission = await runtime.submit(request)
    await asyncio.sleep(0.035)

    assert submission.status == SubmissionStatus.ACCEPTED
    assert store.heartbeats >= 2
    release.set()
    await asyncio.sleep(0.02)
    assert runtime.active_runs == 0


@pytest.mark.asyncio
async def test_shutdown_stops_admission_and_cancels_after_grace_period():
    cancelled = asyncio.Event()

    async def execute(_request, _lease):
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    runtime = CollectionRuntime(
        state_store=InMemoryRunStateStore(),
        execute=execute,
        schedule=lambda coroutine, *, name: asyncio.create_task(coroutine, name=name),
        owner_id="pod-a",
    )
    request = CollectionRequest(
        task_id="collect-shutdown",
        plugin_ref="mysql.config",
        targets=("10.10.24.1",),
        params={"collect_task_id": "formal-shutdown"},
    )
    assert (await runtime.submit(request)).status == SubmissionStatus.ACCEPTED
    await asyncio.sleep(0)

    await runtime.shutdown(grace_seconds=0.01)
    rejected = await runtime.submit(
        CollectionRequest(
            task_id="collect-after-stop",
            plugin_ref="mysql.config",
            targets=("10.10.24.2",),
        )
    )

    assert cancelled.is_set()
    assert rejected.status == SubmissionStatus.BUSY
    assert rejected.reason == "collection runtime is shutting down"
    assert runtime.active_runs == 0
    assert runtime.active_run_targets == 0
    assert not runtime.formal_collect_active("formal-shutdown")


@pytest.mark.asyncio
async def test_finished_task_can_be_resubmitted_on_next_cycle():
    tasks = []

    async def execute(_request, _lease):
        return {"total": 2, "succeeded": 2, "failed": 0}

    def schedule(coroutine, *, name):
        task = asyncio.create_task(coroutine, name=name)
        tasks.append(task)
        return task

    runtime = CollectionRuntime(
        state_store=InMemoryRunStateStore(),
        execute=execute,
        schedule=schedule,
        owner_id="pod-a",
    )
    request = CollectionRequest(
        task_id="collect-summary",
        plugin_ref="mysql.config",
        targets=("10.10.24.1", "10.10.24.2"),
    )

    first = await runtime.submit(request)
    await tasks[0]
    second = await runtime.submit(request)

    assert first.status == SubmissionStatus.ACCEPTED
    assert second.status == SubmissionStatus.ACCEPTED
    assert len(tasks) == 2
    await tasks[1]


@pytest.mark.asyncio
async def test_run_deadline_cancels_slow_collection_and_releases_capacity():
    tasks = []

    async def execute(_request, _lease):
        await asyncio.sleep(1)

    runtime = CollectionRuntime(
        state_store=InMemoryRunStateStore(),
        execute=execute,
        schedule=lambda coroutine, *, name: tasks.append(asyncio.create_task(coroutine, name=name)) or tasks[-1],
        settings=CollectionRuntimeSettings(run_deadline_seconds=0.01),
        owner_id="pod-a",
    )
    await runtime.submit(CollectionRequest(task_id="deadline", plugin_ref="mysql.config", targets=("127.0.0.1",)))
    await tasks[0]
    assert runtime.active_runs == 0


@pytest.mark.asyncio
async def test_run_admission_limits_total_targets_and_releases_budget():
    release = asyncio.Event()
    tasks = []

    async def execute(_request, _lease):
        await release.wait()

    runtime = CollectionRuntime(
        state_store=InMemoryRunStateStore(),
        execute=execute,
        schedule=lambda coroutine, *, name: tasks.append(asyncio.create_task(coroutine, name=name)) or tasks[-1],
        settings=CollectionRuntimeSettings(max_active_runs=4, max_active_run_targets=4),
        owner_id="pod-a",
    )
    first = CollectionRequest(task_id="target-budget-1", plugin_ref="network.config", targets=("1", "2", "3"))
    second = CollectionRequest(task_id="target-budget-2", plugin_ref="network.config", targets=("4", "5"))

    assert (await runtime.submit(first)).status == SubmissionStatus.ACCEPTED
    rejected = await runtime.submit(second)

    assert rejected.status == SubmissionStatus.BUSY
    assert rejected.reason == "collection runtime target budget is full"
    assert runtime.active_run_targets == 3

    release.set()
    await tasks[0]
    assert runtime.active_run_targets == 0
    assert (await runtime.submit(second)).status == SubmissionStatus.ACCEPTED
    await tasks[1]


@pytest.mark.asyncio
async def test_single_oversized_run_is_admitted_when_target_budget_is_empty():
    release = asyncio.Event()
    tasks = []

    async def execute(_request, _lease):
        await release.wait()

    runtime = CollectionRuntime(
        state_store=InMemoryRunStateStore(),
        execute=execute,
        schedule=lambda coroutine, *, name: tasks.append(asyncio.create_task(coroutine, name=name)) or tasks[-1],
        settings=CollectionRuntimeSettings(max_active_runs=4, max_active_run_targets=2),
        owner_id="pod-a",
    )
    oversized = CollectionRequest(task_id="oversized", plugin_ref="network.config", targets=("1", "2", "3"))
    another = CollectionRequest(task_id="another", plugin_ref="network.config", targets=("4",))

    assert (await runtime.submit(oversized)).status == SubmissionStatus.ACCEPTED
    assert (await runtime.submit(another)).status == SubmissionStatus.BUSY

    release.set()
    await tasks[0]


@pytest.mark.asyncio
async def test_run_failure_keeps_one_safe_traceback_and_short_identity(monkeypatch, caplog):
    import logging

    sensitive = "runtime-password-secret-sentinel"
    original_error = RuntimeError(sensitive)
    tasks = []
    store = RecordingRunStateStore()

    async def execute(_request, _lease):
        raise original_error

    test_logger = logging.getLogger("test.stargazer.compact_runtime")
    monkeypatch.setattr("core.collection.runtime.logger", test_logger)
    runtime = CollectionRuntime(
        state_store=store,
        execute=execute,
        schedule=lambda coroutine, *, name: tasks.append(asyncio.create_task(coroutine, name=name)) or tasks[-1],
        owner_id="worker-1",
    )
    request = CollectionRequest(
        task_id="req-long-id",
        plugin_ref="network.config",
        targets=("192.168.198.1",),
        params={"instance_id": "cmdb_5", "collect_task_id": "formal-failed-run"},
    )
    with caplog.at_level(logging.DEBUG, logger=test_logger.name):
        await runtime.submit(request)
        await tasks[0]
    assert store.finishes[0][0] == RunStatus.FAILED
    assert str(original_error) == sensitive
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert len(errors) == 1
    record = errors[0]
    assert "%s" in record.msg and record.args
    assert "instance_id=cmdb_5" in record.getMessage()
    assert "failed_stage=run error_type=RuntimeError" in record.getMessage()
    assert record.exc_info[2] is original_error.__traceback__
    rendered = "\n".join(logging.Formatter().format(record) for record in caplog.records)
    assert sensitive not in rendered and request.task_id not in rendered
    assert runtime.active_runs == 0
    assert runtime.active_run_targets == 0
    assert not runtime.formal_collect_active("formal-failed-run")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "finish_error",
    [ConnectionError("Redis unavailable"), TimeoutError("Redis timed out"), asyncio.CancelledError()],
    ids=["connection-error", "timeout", "cancelled"],
)
async def test_finish_failure_releases_local_resources_and_allows_next_submit(finish_error):
    tasks = []
    store = FailingFinishRunStateStore({"finish-failed": finish_error})

    async def execute(_request, _lease):
        return {"total": 1, "succeeded": 1, "failed": 0}

    def schedule(coroutine, *, name):
        task = asyncio.create_task(coroutine, name=name)
        tasks.append(task)
        return task

    runtime = CollectionRuntime(
        state_store=store,
        execute=execute,
        schedule=schedule,
        settings=CollectionRuntimeSettings(max_active_runs=1, max_active_run_targets=2),
        owner_id="pod-a",
    )
    failed_request = CollectionRequest(
        task_id="finish-failed",
        plugin_ref="network.config",
        targets=("10.10.24.1", "10.10.24.2"),
        params={"collect_task_id": "formal-finish-failed"},
    )

    failed_submission = await runtime.submit(failed_request)
    assert failed_submission.status == SubmissionStatus.ACCEPTED
    with pytest.raises(type(finish_error)) as raised:
        await tasks[0]

    assert raised.value is finish_error
    assert runtime.active_runs == 0
    assert runtime.active_run_targets == 0
    assert not runtime.formal_collect_active("formal-finish-failed")

    next_submission = await runtime.submit(
        CollectionRequest(
            task_id="after-finish-failure",
            plugin_ref="network.config",
            targets=("10.10.24.3",),
            params={"collect_task_id": "formal-after-finish-failure"},
        )
    )
    assert next_submission.status == SubmissionStatus.ACCEPTED
    await tasks[1]
    assert runtime.active_runs == 0
    assert runtime.active_run_targets == 0
    assert not runtime.formal_collect_active("formal-after-finish-failure")


@pytest.mark.asyncio
async def test_finish_failure_releases_only_its_own_parallel_task_budget():
    tasks = []
    started = {"finish-failed": asyncio.Event(), "still-running": asyncio.Event()}
    release_survivor = asyncio.Event()
    finish_error = ConnectionError("Redis unavailable")
    store = FailingFinishRunStateStore({"finish-failed": finish_error})

    async def execute(request, _lease):
        started[request.task_id].set()
        if request.task_id == "still-running":
            await release_survivor.wait()
        return {"total": len(request.targets), "succeeded": len(request.targets), "failed": 0}

    def schedule(coroutine, *, name):
        task = asyncio.create_task(coroutine, name=name)
        tasks.append(task)
        return task

    runtime = CollectionRuntime(
        state_store=store,
        execute=execute,
        schedule=schedule,
        settings=CollectionRuntimeSettings(max_active_runs=2, max_active_run_targets=5),
        owner_id="pod-a",
    )
    await runtime.submit(
        CollectionRequest(
            task_id="finish-failed",
            plugin_ref="network.config",
            targets=("10.10.24.1", "10.10.24.2"),
            params={"collect_task_id": "formal-finish-failed-parallel"},
        )
    )
    await started["finish-failed"].wait()
    await runtime.submit(
        CollectionRequest(
            task_id="still-running",
            plugin_ref="network.config",
            targets=("10.10.24.3", "10.10.24.4", "10.10.24.5"),
            params={"collect_task_id": "formal-still-running"},
        )
    )
    await started["still-running"].wait()

    with pytest.raises(ConnectionError) as raised:
        await tasks[0]

    try:
        assert raised.value is finish_error
        assert runtime.active_runs == 1
        assert runtime.active_run_targets == 3
        assert not runtime.formal_collect_active("formal-finish-failed-parallel")
        assert runtime.formal_collect_active("formal-still-running")
        rejected = await runtime.submit(
            CollectionRequest(
                task_id="over-budget-while-survivor-runs",
                plugin_ref="network.config",
                targets=("10.10.24.6", "10.10.24.7", "10.10.24.8"),
            )
        )
        assert rejected.status == SubmissionStatus.BUSY
        assert runtime.active_run_targets == 3
    finally:
        release_survivor.set()
        await tasks[1]
    assert runtime.active_runs == 0
    assert runtime.active_run_targets == 0
