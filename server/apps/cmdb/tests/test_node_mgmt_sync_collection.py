import logging
import threading
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.db import close_old_connections
from django.utils import timezone

from apps.cmdb.constants.constants import CollectRunStatusType
from apps.cmdb.models.collect_model import CollectModels
from apps.cmdb.models.node_mgmt_sync import (
    NodeMgmtSyncConfig,
    NodeMgmtSyncRegionSnapshot,
    NodeMgmtSyncRegionState,
    NodeMgmtSyncRun,
    NodeMgmtSyncSnapshotRow,
)
from apps.cmdb.services.collect_service import CollectModelService
from apps.cmdb.services.node_mgmt_sync_service import NodeMgmtSyncError, NodeMgmtSyncService
from apps.core.utils.web_utils import WebUtils

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _keep_precreated_collect_tasks(mocker, request):
    """默认不走源侧刷新，避免空源退役测试里预创建的区域任务。"""
    if request.node.get_closest_marker("live_collect_source"):
        return
    mocker.patch.object(
        NodeMgmtSyncService,
        "_fetch_non_container_nodes",
        return_value=[{"ip": "10.0.0.1", "cloud_region_id": 1, "organization_ids": []}],
    )
    mocker.patch.object(NodeMgmtSyncService, "_load_existing_host_map", return_value={})
    mocker.patch.object(NodeMgmtSyncService, "_refresh_region_collect_tasks_from_source", return_value=False)


@pytest.fixture
def config():
    return NodeMgmtSyncConfig.objects.create(
        auto_sync_enabled=True,
        auto_collect_enabled=True,
        schedule_status="healthy",
        node_config_status="healthy",
    )


def _collect_task(region_id):
    return CollectModels.objects.create(
        name=f"区域采集-{region_id}",
        task_type="host",
        driver_type="job",
        model_id="host",
        cycle_value_type="cycle",
        cycle_value="30",
        scan_cycle="*/30 * * * *",
        instances=[{"ip_addr": f"10.0.0.{region_id}"}],
        access_point=[{"id": f"ap-{region_id}"}],
        credential=[],
        params={},
        team=[],
        is_interval=True,
        is_system=True,
        is_visible=False,
        system_code=f"{NodeMgmtSyncService.SYSTEM_TASK_PREFIX}{region_id}",
    )


def _successful_sync(config, *, config_version=None):
    return NodeMgmtSyncRun.objects.create(
        task=config,
        run_type=NodeMgmtSyncRun.RUN_TYPE_SYNC,
        status=NodeMgmtSyncRun.STATUS_SUCCESS,
        started_at=timezone.now(),
        finished_at=timezone.now(),
        detail_json={"config_version": config.version if config_version is None else config_version},
    )


def _accept_with_execution(task, execution_id):
    task.task_id = execution_id
    task.exec_status = CollectRunStatusType.RUNNING
    task.save(update_fields=["task_id", "exec_status", "updated_at"])
    return WebUtils.response_success({"id": task.pk, "execution_id": execution_id})


def test_collect_runs_without_successful_sync(config):
    collect_task = _collect_task(7)
    with patch.object(
        CollectModelService,
        "exec_task",
        side_effect=lambda task, operator: _accept_with_execution(task, "execution-no-sync"),
    ):
        run = NodeMgmtSyncService.execute_collect(operator="system")

    assert run.status == NodeMgmtSyncRun.STATUS_SUBMITTED
    assert run.active_scope == NodeMgmtSyncService.COLLECT_ACTIVE_SCOPE
    assert run.region_states.get().collect_task_id == collect_task.pk
    assert not NodeMgmtSyncRun.objects.filter(status=NodeMgmtSyncRun.STATUS_WAITING_SYNC).exists()


def test_collect_does_not_wait_when_latest_sync_is_empty_blocked(config):
    NodeMgmtSyncRun.objects.create(
        task=config,
        run_type=NodeMgmtSyncRun.RUN_TYPE_SYNC,
        status=NodeMgmtSyncRun.STATUS_BLOCKED,
        reason_code=NodeMgmtSyncService.REASON_NODE_SOURCE_EMPTY,
        detail_json={"config_version": config.version},
    )
    _collect_task(7)
    with patch.object(
        CollectModelService,
        "exec_task",
        side_effect=lambda task, operator: _accept_with_execution(task, "execution-after-empty-sync"),
    ):
        run = NodeMgmtSyncService.execute_collect(operator="system")

    assert run.status == NodeMgmtSyncRun.STATUS_SUBMITTED


def test_collect_blocks_without_submission_when_config_changes_before_children(
    config,
):
    _collect_task(7)
    original_list = NodeMgmtSyncService._list_region_collect_tasks

    def change_version_before_children():
        NodeMgmtSyncConfig.objects.filter(pk=config.pk).update(version=config.version + 1)
        return original_list()

    with patch.object(
        NodeMgmtSyncService,
        "_list_region_collect_tasks",
        side_effect=change_version_before_children,
    ):
        with patch.object(CollectModelService, "exec_task") as submit:
            run = NodeMgmtSyncService.execute_collect(operator="system")

    run.refresh_from_db()
    assert run.status == NodeMgmtSyncRun.STATUS_BLOCKED
    assert run.reason_code == "COLLECT_SUBMISSION_BLOCKED"
    submit.assert_not_called()


def test_rejected_child_submission_is_blocked_not_success(config):
    _successful_sync(config)
    collect_task = _collect_task(7)

    with patch.object(
        CollectModelService,
        "exec_task",
        return_value=WebUtils.response_error({}, "任务正在执行", status_code=400),
    ):
        run = NodeMgmtSyncService.execute_collect(operator="system")

    run.refresh_from_db()
    state = run.region_states.get()
    assert run.status == NodeMgmtSyncRun.STATUS_BLOCKED
    assert run.finished_at is not None
    assert state.status == NodeMgmtSyncRun.STATUS_BLOCKED
    assert state.reason_code == "COLLECT_ALREADY_RUNNING"
    assert state.collect_task_id == collect_task.pk
    assert state.child_execution_id == ""


def test_all_regions_without_access_points_aggregate_parent_reason(config):
    _successful_sync(config)
    first = _collect_task(7)
    second = _collect_task(8)
    CollectModels.objects.filter(pk__in=[first.pk, second.pk]).update(access_point=[])

    run = NodeMgmtSyncService.execute_collect(operator="system")

    assert run.status == NodeMgmtSyncRun.STATUS_BLOCKED
    assert run.reason_code == "NO_ACCESS_POINT"
    assert set(run.region_states.values_list("reason_code", flat=True)) == {"NO_ACCESS_POINT"}
    assert NodeMgmtSyncService.serialize_run(run)["reason_code"] == "NO_ACCESS_POINT"


def test_mixed_blocked_regions_use_generic_parent_reason(config):
    _successful_sync(config)
    no_access_point = _collect_task(7)
    no_access_point.access_point = []
    no_access_point.save(update_fields=["access_point", "updated_at"])
    invalid = _collect_task(8)
    invalid.system_code = f"{NodeMgmtSyncService.SYSTEM_TASK_PREFIX}bad"
    invalid.save(update_fields=["system_code", "updated_at"])

    run = NodeMgmtSyncService.execute_collect(operator="system")

    assert run.status == NodeMgmtSyncRun.STATUS_BLOCKED
    assert run.reason_code == "COLLECT_SUBMISSION_BLOCKED"
    assert set(run.region_states.values_list("reason_code", flat=True)) == {
        "INVALID_REGION_CODE",
        "NO_ACCESS_POINT",
    }


def test_accepted_child_makes_parent_submitted_not_success(config):
    _successful_sync(config)
    collect_task = _collect_task(7)

    with patch.object(
        CollectModelService,
        "exec_task",
        side_effect=lambda task, operator: _accept_with_execution(task, "execution-7"),
    ):
        run = NodeMgmtSyncService.execute_collect(operator="system")

    run.refresh_from_db()
    state = run.region_states.get()
    assert run.status == NodeMgmtSyncRun.STATUS_SUBMITTED
    assert run.submitted_at is not None
    assert run.finished_at is None
    assert run.active_scope == NodeMgmtSyncService.COLLECT_ACTIVE_SCOPE
    assert state.status == NodeMgmtSyncRun.STATUS_SUBMITTED
    assert state.child_execution_id == "execution-7"
    assert state.submitted_at is not None
    assert state.finished_at is None
    collect_task.refresh_from_db()
    assert collect_task.exec_status == CollectRunStatusType.RUNNING


@pytest.mark.parametrize(
    ("child_statuses", "expected"),
    [
        (
            [CollectRunStatusType.SUCCESS, CollectRunStatusType.SUCCESS],
            NodeMgmtSyncRun.STATUS_SUCCESS,
        ),
        (
            [CollectRunStatusType.SUCCESS, CollectRunStatusType.ERROR],
            NodeMgmtSyncRun.STATUS_PARTIAL_SUCCESS,
        ),
        (
            [CollectRunStatusType.ERROR, CollectRunStatusType.ERROR],
            NodeMgmtSyncRun.STATUS_FAILED,
        ),
    ],
)
def test_parent_finishes_from_child_terminal_states(config, child_statuses, expected):
    _successful_sync(config)
    collect_tasks = [_collect_task(7), _collect_task(8)]

    def accept(task, operator):
        return _accept_with_execution(task, f"execution-{task.pk}")

    with patch.object(CollectModelService, "exec_task", side_effect=accept):
        run = NodeMgmtSyncService.execute_collect(operator="system")

    assert run.status == NodeMgmtSyncRun.STATUS_SUBMITTED
    for task, child_status in zip(collect_tasks, child_statuses):
        CollectModels.objects.filter(pk=task.pk).update(exec_status=child_status)

    refreshed = NodeMgmtSyncService.refresh_collect_run(run.pk)

    assert refreshed.status == expected
    assert refreshed.finished_at is not None
    assert refreshed.active_scope is None
    assert not refreshed.region_states.filter(status=NodeMgmtSyncRun.STATUS_SUBMITTED).exists()
    if expected == NodeMgmtSyncRun.STATUS_FAILED:
        assert refreshed.reason_code == "COLLECT_CHILD_FAILED"
        assert NodeMgmtSyncService.serialize_run(refreshed)["reason_code"] == "COLLECT_CHILD_FAILED"
    elif expected == NodeMgmtSyncRun.STATUS_SUCCESS:
        assert refreshed.reason_code == ""


def test_empty_raw_child_is_explained_on_the_parent_run(config, caplog):
    _successful_sync(config)
    collect_task = _collect_task(7)

    with patch.object(
        CollectModelService,
        "exec_task",
        side_effect=lambda task, operator: _accept_with_execution(task, "execution-empty-raw"),
    ):
        run = NodeMgmtSyncService.execute_collect(operator="system")

    CollectModels.objects.filter(pk=collect_task.pk).update(
        exec_status=CollectRunStatusType.ERROR,
        collect_digest={
            "message": "未发现任何有效数据，请检查采集目标连通性、凭据与采集范围配置",
            "decision": "empty_raw",
            "raw_host": 0,
            "raw_process": 0,
            "collect_success": 0,
            "collect_failed": 0,
            "password": "sentinel-secret-9f3a",
        },
    )
    caplog.set_level(logging.INFO, logger="cmdb")

    refreshed = NodeMgmtSyncService.refresh_collect_run(run.pk)

    assert refreshed.status == NodeMgmtSyncRun.STATUS_FAILED
    assert refreshed.reason_code == "COLLECT_CHILD_FAILED"
    diagnosis = refreshed.detail_json["collect_diagnoses"]
    assert diagnosis == [
        {
            "cloud_region_id": 7,
            "task_id": collect_task.id,
            "decision": "empty_raw",
            "child_status": NodeMgmtSyncRun.STATUS_FAILED,
            "reason_code": "COLLECT_CHILD_FAILED",
            "raw_host": 0,
            "raw_process": 0,
            "collect_success": 0,
            "collect_failed": 0,
        }
    ]
    assert "sentinel-secret-9f3a" not in str(diagnosis)
    child_logs = [record for record in caplog.records if "event=node_mgmt_sync_collect_child_finished" in record.getMessage()]
    assert len(child_logs) == 1
    assert child_logs[0].levelno == logging.WARNING
    assert child_logs[0].msg == (
        "event=node_mgmt_sync_collect_child_finished run_id=%s cloud_region_id=%s "
        "task_id=%s execution_id=%s child_status=%s reason_code=%s decision=%s "
        "raw_host=%s raw_process=%s collect_success=%s collect_failed=%s"
    )
    rendered = child_logs[0].getMessage()
    assert f"run_id={run.id}" in rendered
    assert "cloud_region_id=7" in rendered
    assert f"task_id={collect_task.id}" in rendered
    assert "execution_id=execution-empty-raw" in rendered
    assert "decision=empty_raw" in rendered
    assert "sentinel-secret-9f3a" not in rendered
    assert "sentinel-secret-9f3a" not in str(child_logs[0].args)
    parent_logs = [record for record in caplog.records if "event=node_mgmt_sync_collect_run_finished" in record.getMessage()]
    assert len(parent_logs) == 1
    assert "failed_region_count=1" in parent_logs[0].getMessage()
    assert "sentinel-secret-9f3a" not in caplog.text


def test_terminal_child_is_captured_into_immutable_parent_batch(config):
    _successful_sync(config)
    collect_task = _collect_task(7)

    with patch.object(
        CollectModelService,
        "exec_task",
        side_effect=lambda task, operator: _accept_with_execution(task, "execution-7"),
    ):
        run = NodeMgmtSyncService.execute_collect(operator="system")

    CollectModels.objects.filter(pk=collect_task.pk).update(
        exec_status=CollectRunStatusType.SUCCESS,
        collect_digest={"all": 1, "last_time": "2026-07-27T10:00:00+08:00"},
        format_data={
            "__raw_data__": [
                {
                    "__name__": "host_proc_usage_info_gauge",
                    "name": "next-server",
                    "pid": "2171",
                    "ip": "10.10.24.11",
                    "collect_status": "success",
                }
            ]
        },
    )

    refreshed = NodeMgmtSyncService.refresh_collect_run(run.pk)

    assert refreshed.snapshot_schema_version == 2
    assert refreshed.snapshot_status == "complete"
    assert refreshed.expected_region_count == 1
    snapshot = NodeMgmtSyncRegionSnapshot.objects.get(run=refreshed)
    assert snapshot.child_execution_id == "execution-7"
    assert snapshot.capture_status == NodeMgmtSyncRegionSnapshot.CAPTURE_COMPLETE
    assert snapshot.summary_json["raw_process"] == 1
    row = snapshot.rows.get()
    assert row.row_type == "process"
    assert row.process_name == "next-server"
    assert row.payload_json["_row_key"] == row.row_key
    assert refreshed.detail_json["raw_data"]["data"] == [row.payload_json]


def test_parent_stays_submitted_while_any_child_is_running(config):
    _successful_sync(config)
    first = _collect_task(7)
    second = _collect_task(8)

    with patch.object(
        CollectModelService,
        "exec_task",
        side_effect=lambda task, operator: _accept_with_execution(task, f"execution-{task.pk}"),
    ):
        run = NodeMgmtSyncService.execute_collect(operator="system")

    CollectModels.objects.filter(pk=first.pk).update(exec_status=CollectRunStatusType.SUCCESS)
    CollectModels.objects.filter(pk=second.pk).update(exec_status=CollectRunStatusType.RUNNING)

    refreshed = NodeMgmtSyncService.refresh_collect_run(run.pk)

    assert refreshed.status == NodeMgmtSyncRun.STATUS_SUBMITTED
    assert refreshed.finished_at is None
    assert refreshed.active_scope == NodeMgmtSyncService.COLLECT_ACTIVE_SCOPE
    assert refreshed.region_states.get(collect_task=first).status == "success"
    assert refreshed.region_states.get(collect_task=second).status == "submitted"


def test_parent_timeout_closes_unfinished_regions_with_complete_placeholders(config):
    _successful_sync(config)
    _collect_task(7)
    with patch.object(
        CollectModelService,
        "exec_task",
        side_effect=lambda task, operator: _accept_with_execution(task, "execution-7"),
    ):
        run = NodeMgmtSyncService.execute_collect(operator="system")
    NodeMgmtSyncRun.objects.filter(pk=run.pk).update(
        deadline_at=timezone.now() - timedelta(seconds=1),
    )

    assert NodeMgmtSyncService.recover_stale_runs() == 1

    run.refresh_from_db()
    state = run.region_states.get()
    assert run.status == NodeMgmtSyncRun.STATUS_TIMEOUT
    assert run.snapshot_status == "complete"
    assert state.status == NodeMgmtSyncRun.STATUS_FAILED
    assert state.reason_code == NodeMgmtSyncService.REASON_TIMEOUT
    assert state.snapshot.capture_status == NodeMgmtSyncRegionSnapshot.CAPTURE_COMPLETE
    assert NodeMgmtSyncService.get_display_payload()["run"]["id"] == run.pk


def test_parent_timeout_recovers_existing_capturing_snapshot(config):
    _successful_sync(config)
    _collect_task(7)
    with patch.object(
        CollectModelService,
        "exec_task",
        side_effect=lambda task, operator: _accept_with_execution(task, "execution-7"),
    ):
        run = NodeMgmtSyncService.execute_collect(operator="system")
    state = run.region_states.get()
    NodeMgmtSyncRegionSnapshot.objects.create(
        run=run,
        region_state=state,
        cloud_region_id=state.cloud_region_id,
        child_execution_id=state.child_execution_id,
        status=NodeMgmtSyncRun.STATUS_SUBMITTED,
        capture_status=NodeMgmtSyncRegionSnapshot.CAPTURE_CAPTURING,
        capture_token="dead-worker",
        capture_deadline=timezone.now() - timedelta(seconds=1),
        capture_attempt=1,
    )
    NodeMgmtSyncRun.objects.filter(pk=run.pk).update(
        deadline_at=timezone.now() - timedelta(seconds=1),
    )

    assert NodeMgmtSyncService.recover_stale_runs() == 1

    run.refresh_from_db()
    state.refresh_from_db()
    snapshot = state.snapshot
    snapshot.refresh_from_db()
    assert run.status == NodeMgmtSyncRun.STATUS_TIMEOUT
    assert run.snapshot_status == "complete"
    assert snapshot.capture_status == NodeMgmtSyncRegionSnapshot.CAPTURE_COMPLETE
    assert snapshot.capture_token == ""
    assert snapshot.reason_code == NodeMgmtSyncService.REASON_TIMEOUT
    assert snapshot.rows.count() == 0


@pytest.mark.parametrize("changed", ["deadline", "execution", "capture_token"])
def test_snapshot_commit_rechecks_ownership_after_building_rows(config, mocker, changed):
    task = _collect_task(7)
    with patch.object(CollectModelService, "exec_task", side_effect=lambda task, operator: _accept_with_execution(task, "child-7")):
        run = NodeMgmtSyncService.execute_collect()
    CollectModels.objects.filter(pk=task.pk).update(
        exec_status=CollectRunStatusType.SUCCESS,
        format_data={"__raw_data__": [{"__name__": "host_info_gauge", "ip": "10.10.24.11"}]},
    )
    build_rows = NodeMgmtSyncService._snapshot_row_payloads

    def replace_owner(**kwargs):
        result = build_rows(**kwargs)
        assert result[0]
        if changed == "deadline":
            NodeMgmtSyncRun.objects.filter(pk=run.pk).update(deadline_at=timezone.now() - timedelta(seconds=1))
        elif changed == "execution":
            CollectModels.objects.filter(pk=task.pk).update(task_id="new-child")
        else:
            run.region_snapshots.update(capture_token="other-worker")
        return result

    mocker.patch.object(NodeMgmtSyncService, "_snapshot_row_payloads", side_effect=replace_owner)
    refreshed = NodeMgmtSyncService.refresh_collect_run(run.pk)

    assert refreshed.status == NodeMgmtSyncRun.STATUS_SUBMITTED
    assert refreshed.region_states.get().status == NodeMgmtSyncRun.STATUS_SUBMITTED
    snapshot = refreshed.region_snapshots.get()
    assert snapshot.capture_status == NodeMgmtSyncRegionSnapshot.CAPTURE_CAPTURING
    assert not snapshot.rows.exists()


def test_active_capture_lease_is_fenced_then_reclaimed_after_expiry(config):
    _successful_sync(config)
    collect_task = _collect_task(7)
    with patch.object(
        CollectModelService,
        "exec_task",
        side_effect=lambda task, operator: _accept_with_execution(task, "execution-7"),
    ):
        run = NodeMgmtSyncService.execute_collect(operator="system")
    state = run.region_states.get()
    snapshot = NodeMgmtSyncRegionSnapshot.objects.create(
        run=run,
        region_state=state,
        cloud_region_id=state.cloud_region_id,
        child_execution_id=state.child_execution_id,
        status=NodeMgmtSyncRun.STATUS_SUBMITTED,
        capture_status=NodeMgmtSyncRegionSnapshot.CAPTURE_CAPTURING,
        capture_token="active-worker",
        capture_deadline=timezone.now() + timedelta(minutes=1),
        capture_attempt=1,
    )
    CollectModels.objects.filter(pk=collect_task.pk).update(
        exec_status=CollectRunStatusType.SUCCESS,
        format_data={"__raw_data__": [{"__name__": "host_info_gauge", "ip": "10.10.24.11"}]},
    )

    still_submitted = NodeMgmtSyncService.refresh_collect_run(run.pk)
    snapshot.refresh_from_db()
    assert still_submitted.status == NodeMgmtSyncRun.STATUS_SUBMITTED
    assert snapshot.capture_token == "active-worker"
    assert snapshot.capture_attempt == 1

    NodeMgmtSyncRegionSnapshot.objects.filter(pk=snapshot.pk).update(
        capture_deadline=timezone.now() - timedelta(seconds=1),
    )
    completed = NodeMgmtSyncService.refresh_collect_run(run.pk)
    snapshot.refresh_from_db()
    assert completed.status == NodeMgmtSyncRun.STATUS_SUCCESS
    assert snapshot.capture_status == NodeMgmtSyncRegionSnapshot.CAPTURE_COMPLETE
    assert snapshot.capture_token == ""
    assert snapshot.capture_attempt == 2
    assert snapshot.rows.count() == 1


def test_periodic_collect_refreshes_submitted_runs_before_starting_next(mocker):
    from apps.cmdb.tasks.node_mgmt_sync import run_collect

    recover = mocker.patch.object(NodeMgmtSyncService, "recover_stale_runs")
    refresh = mocker.patch.object(NodeMgmtSyncService, "refresh_submitted_collect_runs")
    trigger = mocker.patch.object(
        NodeMgmtSyncService,
        "trigger_collect",
        return_value={"status": "submitted"},
    )

    assert run_collect() == {"status": "submitted"}
    recover.assert_called_once_with()
    refresh.assert_called_once_with()
    trigger.assert_called_once_with()


def test_consecutive_collect_runs_keep_independent_region_history(config):
    _successful_sync(config)
    collect_task = _collect_task(7)
    node_config_state = NodeMgmtSyncRegionState.objects.create(
        config=config,
        config_version=config.version,
        cloud_region_id="7",
        collect_task=collect_task,
        scope_key=f"config:{config.version}:region:7",
        node_config_status="healthy",
    )

    with patch.object(
        CollectModelService,
        "exec_task",
        side_effect=lambda task, operator: _accept_with_execution(task, f"execution-{operator}"),
    ):
        first = NodeMgmtSyncService.execute_collect(operator="first")
        CollectModels.objects.filter(pk=collect_task.pk).update(exec_status=CollectRunStatusType.SUCCESS)
        NodeMgmtSyncService.refresh_collect_run(first.pk)
        second = NodeMgmtSyncService.execute_collect(operator="second")

    first_state = first.region_states.get()
    second_state = second.region_states.get()
    assert first_state.pk != second_state.pk
    assert first_state.scope_key == f"collect-run:{first.pk}:region:7"
    assert second_state.scope_key == f"collect-run:{second.pk}:region:7"
    assert first_state.child_execution_id == "execution-first"
    assert second_state.child_execution_id == "execution-second"
    node_config_state.refresh_from_db()
    assert node_config_state.run_id is None
    assert node_config_state.node_config_status == "healthy"


def test_only_latest_complete_batch_retains_snapshot_rows(config):
    _successful_sync(config)
    collect_task = _collect_task(7)

    def execute_and_finish(execution_id, pid):
        with patch.object(
            CollectModelService,
            "exec_task",
            side_effect=lambda task, operator: _accept_with_execution(task, execution_id),
        ):
            current_run = NodeMgmtSyncService.execute_collect(operator=execution_id)
        CollectModels.objects.filter(pk=collect_task.pk).update(
            exec_status=CollectRunStatusType.SUCCESS,
            format_data={
                "__raw_data__": [
                    {
                        "__name__": "host_proc_usage_info_gauge",
                        "name": "next-server",
                        "pid": pid,
                        "ip": "10.10.24.11",
                    }
                ]
            },
        )
        return NodeMgmtSyncService.refresh_collect_run(current_run.pk)

    first = execute_and_finish("execution-first", "1")
    second = execute_and_finish("execution-second", "2")

    first_snapshot = NodeMgmtSyncRegionSnapshot.objects.get(run=first)
    second_snapshot = NodeMgmtSyncRegionSnapshot.objects.get(run=second)
    assert first_snapshot.rows.count() == 0
    assert first_snapshot.detail_retained is False
    assert first_snapshot.cleanup_status == NodeMgmtSyncRegionSnapshot.CLEANUP_SUMMARY_ONLY
    assert first_snapshot.summary_json["raw_total"] == 1
    assert second_snapshot.rows.count() == 1
    assert second_snapshot.detail_retained is True


def test_cleanup_never_deletes_newer_complete_batch_when_given_stale_keep_run(config):
    older = NodeMgmtSyncRun.objects.create(
        task=config,
        run_type=NodeMgmtSyncRun.RUN_TYPE_COLLECT,
        status=NodeMgmtSyncRun.STATUS_SUCCESS,
        snapshot_schema_version=2,
        snapshot_status="complete",
        finished_at=timezone.now() - timedelta(minutes=1),
    )
    newer = NodeMgmtSyncRun.objects.create(
        task=config,
        run_type=NodeMgmtSyncRun.RUN_TYPE_COLLECT,
        status=NodeMgmtSyncRun.STATUS_SUCCESS,
        snapshot_schema_version=2,
        snapshot_status="complete",
        finished_at=timezone.now(),
    )
    snapshots = []
    for run, suffix in ((older, "old"), (newer, "new")):
        state = NodeMgmtSyncRegionState.objects.create(
            config=config,
            run=run,
            scope_key=f"collect-run:{run.pk}:region:7",
            cloud_region_id="7",
            status=NodeMgmtSyncRun.STATUS_SUCCESS,
        )
        snapshot = NodeMgmtSyncRegionSnapshot.objects.create(
            run=run,
            region_state=state,
            cloud_region_id="7",
            child_execution_id=suffix,
            status=NodeMgmtSyncRun.STATUS_SUCCESS,
            capture_status=NodeMgmtSyncRegionSnapshot.CAPTURE_COMPLETE,
        )
        NodeMgmtSyncSnapshotRow.objects.create(
            snapshot=snapshot,
            bucket="raw_data",
            ordinal=0,
            row_type="host",
            row_key=suffix,
            payload_json={"_row_key": suffix},
        )
        snapshots.append(snapshot)

    NodeMgmtSyncService.cleanup_old_snapshot_rows(
        task_id=config.pk,
        keep_run_id=older.pk,
    )

    snapshots[0].refresh_from_db()
    snapshots[1].refresh_from_db()
    assert snapshots[0].rows.count() == 0
    assert snapshots[0].detail_retained is False
    assert snapshots[1].rows.count() == 1
    assert snapshots[1].detail_retained is True


def test_snapshot_strictly_drops_raw_row_without_known_metric_name(config):
    _successful_sync(config)
    collect_task = _collect_task(7)
    with patch.object(
        CollectModelService,
        "exec_task",
        side_effect=lambda task, operator: _accept_with_execution(task, "execution-7"),
    ):
        run = NodeMgmtSyncService.execute_collect(operator="system")
    CollectModels.objects.filter(pk=collect_task.pk).update(
        exec_status=CollectRunStatusType.SUCCESS,
        format_data={
            "__raw_data__": [
                {
                    "model_id": "host",
                    "inst_name": "must-not-be-guessed",
                    "ip": "10.10.24.11",
                }
            ]
        },
    )

    run = NodeMgmtSyncService.refresh_collect_run(run.pk)

    snapshot = run.region_snapshots.get()
    assert snapshot.summary_json["raw_total"] == 1
    assert snapshot.summary_json["raw_host"] == 0
    assert snapshot.summary_json["raw_process"] == 0
    assert snapshot.summary_json["raw_dropped"] == 1
    assert snapshot.rows.count() == 0


def test_invalid_region_child_is_persisted_and_makes_mixed_result_partial(config):
    _successful_sync(config)
    invalid_task = _collect_task(7)
    invalid_task.system_code = f"{NodeMgmtSyncService.SYSTEM_TASK_PREFIX}bad"
    invalid_task.save(update_fields=["system_code", "updated_at"])
    valid_task = _collect_task(8)

    with patch.object(
        CollectModelService,
        "exec_task",
        side_effect=lambda task, operator: _accept_with_execution(task, "execution-valid"),
    ):
        run = NodeMgmtSyncService.execute_collect(operator="system")

    invalid_state = run.region_states.get(collect_task=invalid_task)
    assert invalid_state.scope_key == f"collect-run:{run.pk}:task:{invalid_task.pk}"
    assert invalid_state.status == NodeMgmtSyncRun.STATUS_BLOCKED
    assert invalid_state.reason_code == "INVALID_REGION_CODE"
    CollectModels.objects.filter(pk=valid_task.pk).update(exec_status=CollectRunStatusType.SUCCESS)

    refreshed = NodeMgmtSyncService.refresh_collect_run(run.pk)

    assert refreshed.status == NodeMgmtSyncRun.STATUS_PARTIAL_SUCCESS


def test_collect_binds_execution_id_from_exec_task_response_not_stale_instance(config, settings, mocker):
    settings.DEBUG = False
    _successful_sync(config)
    collect_task = _collect_task(7)
    CollectModels.objects.filter(pk=collect_task.pk).update(task_id="stale-previous-execution")
    mocker.patch.object(CollectModelService, "repair_host_cloud_snapshot", return_value=False)
    mocker.patch("apps.cmdb.services.collect_service.create_change_record")
    mocker.patch("apps.cmdb.services.collect_service.sync_collect_task.delay")

    run = NodeMgmtSyncService.execute_collect(operator="system")

    collect_task.refresh_from_db()
    state = run.region_states.get()
    assert run.status == NodeMgmtSyncRun.STATUS_SUBMITTED
    assert state.child_execution_id == collect_task.task_id
    assert state.child_execution_id != "stale-previous-execution"


def test_submission_binds_in_memory_execution_id_not_concurrently_overwritten_db_value(config):
    _successful_sync(config)
    _collect_task(7)

    def accept_then_overwrite(task, operator):
        response = _accept_with_execution(task, "execution-this-run")
        CollectModels.objects.filter(pk=task.pk).update(task_id="execution-other-run")
        return response

    with patch.object(CollectModelService, "exec_task", side_effect=accept_then_overwrite):
        run = NodeMgmtSyncService.execute_collect(operator="system")

    state = run.region_states.get()
    assert state.child_execution_id == "execution-this-run"
    refreshed = NodeMgmtSyncService.refresh_collect_run(run.pk)
    assert refreshed.status == NodeMgmtSyncRun.STATUS_FAILED
    assert refreshed.reason_code == "COLLECT_EXECUTION_SUPERSEDED"
    assert NodeMgmtSyncService.serialize_run(refreshed)["reason_code"] == "COLLECT_EXECUTION_SUPERSEDED"
    state.refresh_from_db()
    assert state.reason_code == "COLLECT_EXECUTION_SUPERSEDED"


def test_execute_collect_forwards_operator_to_child_submission(config):
    _successful_sync(config)
    collect_task = _collect_task(7)

    def accept(task, operator):
        assert operator == "alice"
        return _accept_with_execution(task, "execution-alice")

    with patch.object(CollectModelService, "exec_task", side_effect=accept) as submit:
        run = NodeMgmtSyncService.execute_collect(operator="alice")

    assert run.status == NodeMgmtSyncRun.STATUS_SUBMITTED
    submit.assert_called_once_with(collect_task, "alice")


@pytest.mark.django_db(transaction=True)
def test_disable_cannot_succeed_after_dispatch_claim_before_remote_rpc():
    config = NodeMgmtSyncConfig.objects.create(
        auto_sync_enabled=True,
        auto_collect_enabled=True,
        schedule_status="healthy",
        node_config_status="healthy",
    )
    _successful_sync(config)
    _collect_task(7)
    rpc_window = threading.Event()
    release_rpc = threading.Event()
    update_started = threading.Event()
    update_done = threading.Event()
    failures = []
    expected_contention = []
    order = []

    def remote_rpc(task, operator):
        rpc_window.set()
        assert release_rpc.wait(timeout=5)
        order.append("rpc")
        return _accept_with_execution(task, "execution-serialized")

    def dispatch():
        close_old_connections()
        try:
            NodeMgmtSyncService.execute_collect(operator="system")
        except Exception as exc:  # pragma: no cover - 由主线程统一断言
            failures.append(exc)
        finally:
            close_old_connections()

    def disable():
        close_old_connections()
        update_started.set()
        try:
            NodeMgmtSyncService.update_task({"auto_sync_enabled": False, "auto_collect_enabled": False})
            order.append("update")
        except NodeMgmtSyncError as exc:
            expected_contention.append(str(exc))
        except Exception as exc:  # pragma: no cover - 由主线程统一断言
            failures.append(exc)
        finally:
            update_done.set()
            close_old_connections()

    with patch.object(CollectModelService, "exec_task", side_effect=remote_rpc):
        dispatch_thread = threading.Thread(target=dispatch)
        dispatch_thread.start()
        assert rpc_window.wait(timeout=5)

        update_thread = threading.Thread(target=disable)
        update_thread.start()
        assert update_started.wait(timeout=5)
        assert update_done.wait(timeout=5)
        try:
            current = NodeMgmtSyncConfig.objects.get(pk=config.pk)
            assert current.auto_sync_enabled is True
            assert current.auto_collect_enabled is True
            assert order == []
            assert expected_contention == ["CONFIG_UPDATE_CONTENDED"]
        finally:
            release_rpc.set()
            dispatch_thread.join(timeout=5)
            update_thread.join(timeout=5)

    assert not dispatch_thread.is_alive()
    assert not update_thread.is_alive()
    assert failures == []
    assert order == ["rpc"]


def test_submitted_active_run_without_dispatch_claim_can_be_disabled(config):
    _successful_sync(config)
    _collect_task(7)

    with patch.object(
        CollectModelService,
        "exec_task",
        side_effect=lambda task, operator: _accept_with_execution(
            task,
            "execution-submitted",
        ),
    ):
        run = NodeMgmtSyncService.execute_collect(operator="system")

    config.refresh_from_db()
    assert run.status == NodeMgmtSyncRun.STATUS_SUBMITTED
    assert run.active_scope == NodeMgmtSyncService.COLLECT_ACTIVE_SCOPE
    assert config.collect_dispatch_claim_token is None

    updated = NodeMgmtSyncService.update_task({"auto_sync_enabled": False, "auto_collect_enabled": False})

    assert updated.auto_sync_enabled is False
    assert updated.auto_collect_enabled is False


def test_old_dispatch_owner_cannot_release_newer_claim(config):
    NodeMgmtSyncConfig.objects.filter(pk=config.pk).update(
        collect_dispatch_claim_token="new-owner",
        collect_dispatch_claim_version=config.version,
        collect_dispatch_claimed_at=timezone.now(),
    )

    released = NodeMgmtSyncService._release_collect_dispatch_claim(
        config.pk,
        "old-owner",
    )

    config.refresh_from_db()
    assert released is False
    assert config.collect_dispatch_claim_token == "new-owner"


def test_stale_dispatch_owner_cannot_submit_after_config_is_disabled(config):
    _successful_sync(config)
    collect_task = _collect_task(7)
    run = NodeMgmtSyncRun.objects.create(
        task=config,
        run_type=NodeMgmtSyncRun.RUN_TYPE_COLLECT,
        status=NodeMgmtSyncRun.STATUS_RUNNING,
        active_scope=NodeMgmtSyncService.COLLECT_ACTIVE_SCOPE,
    )
    claim_token = NodeMgmtSyncService._claim_collect_dispatch_version(
        run_id=run.pk,
        config_id=config.pk,
        config_version=config.version,
    )
    NodeMgmtSyncConfig.objects.filter(pk=config.pk).update(
        collect_dispatch_claimed_at=timezone.now() - timedelta(seconds=NodeMgmtSyncService.COLLECT_DISPATCH_CLAIM_TIMEOUT_SECONDS + 1)
    )

    updated = NodeMgmtSyncService.update_task({"auto_sync_enabled": False, "auto_collect_enabled": False})
    with patch.object(NodeMgmtSyncService, "_execute_collect_task") as submit:
        fenced, response = NodeMgmtSyncService._execute_collect_task_with_claim(
            collect_task,
            "system",
            config_id=config.pk,
            config_version=config.version,
            claim_token=claim_token,
        )

    assert updated.auto_collect_enabled is False
    assert fenced is False
    assert response is None
    submit.assert_not_called()


def test_refresh_same_terminal_result_is_idempotent_when_another_worker_wins(config, mocker):
    _successful_sync(config)
    collect_task = _collect_task(7)
    with patch.object(
        CollectModelService,
        "exec_task",
        side_effect=lambda task, operator: _accept_with_execution(task, "execution-7"),
    ):
        run = NodeMgmtSyncService.execute_collect(operator="system")
    CollectModels.objects.filter(pk=collect_task.pk).update(
        exec_status=CollectRunStatusType.SUCCESS,
    )

    original_finish = NodeMgmtSyncService.finish_run
    raced = False

    def finish_after_other_worker(stale_run, **kwargs):
        nonlocal raced
        if not raced:
            raced = True
            NodeMgmtSyncRun.objects.filter(pk=stale_run.pk).update(
                status=kwargs["status"],
                active_scope=None,
                finished_at=timezone.now(),
            )
        return original_finish(stale_run, **kwargs)

    mocker.patch.object(
        NodeMgmtSyncService,
        "finish_run",
        side_effect=finish_after_other_worker,
    )

    refreshed = NodeMgmtSyncService.refresh_collect_run(run.pk)

    assert refreshed.status == NodeMgmtSyncRun.STATUS_SUCCESS


def test_refresh_batch_isolates_one_run_error_and_sanitizes_log(config, mocker, caplog):
    first = NodeMgmtSyncRun.objects.create(
        task=config,
        run_type=NodeMgmtSyncRun.RUN_TYPE_COLLECT,
        status=NodeMgmtSyncRun.STATUS_SUBMITTED,
        active_scope=NodeMgmtSyncService.COLLECT_ACTIVE_SCOPE,
        deadline_at=timezone.now() + timezone.timedelta(minutes=5),
    )
    second = NodeMgmtSyncRun.objects.create(
        task=config,
        run_type=NodeMgmtSyncRun.RUN_TYPE_COLLECT,
        status=NodeMgmtSyncRun.STATUS_SUBMITTED,
        active_scope=None,
    )
    submitted = mocker.MagicMock()
    submitted.values_list.return_value = [first.pk, second.pk]
    mocker.patch.object(
        NodeMgmtSyncRun.objects,
        "filter",
        return_value=submitted,
    )

    refresh = mocker.patch.object(
        NodeMgmtSyncService,
        "refresh_collect_run",
        side_effect=[
            RuntimeError("credential=raw-sensitive-value"),
            second,
        ],
    )

    assert NodeMgmtSyncService.refresh_submitted_collect_runs() == 2
    assert refresh.call_args_list == [mocker.call(first.pk), mocker.call(second.pk)]
    assert "raw-sensitive-value" not in caplog.text
    assert "RuntimeError" in caplog.text


@pytest.mark.parametrize(
    ("parent_status", "should_raise"),
    [
        (NodeMgmtSyncRun.STATUS_SUCCESS, False),
        (NodeMgmtSyncRun.STATUS_FAILED, True),
    ],
)
def test_refresh_heartbeat_race_only_accepts_matching_aggregated_terminal(
    config,
    mocker,
    parent_status,
    should_raise,
):
    _successful_sync(config)
    _collect_task(7)
    with patch.object(
        CollectModelService,
        "exec_task",
        side_effect=lambda task, operator: _accept_with_execution(task, "execution-7"),
    ):
        run = NodeMgmtSyncService.execute_collect(operator="system")
    state = run.region_states.get()
    state.status = NodeMgmtSyncRun.STATUS_SUCCESS
    state.reason_code = ""
    state.finished_at = timezone.now()
    state.save(update_fields=["status", "reason_code", "finished_at", "updated_at"])

    def other_worker_finishes(_run):
        NodeMgmtSyncRun.objects.filter(pk=run.pk).update(
            status=parent_status,
            active_scope=None,
            finished_at=timezone.now(),
        )
        raise NodeMgmtSyncError("RUN_NOT_ACTIVE")

    mocker.patch.object(
        NodeMgmtSyncService,
        "heartbeat_run",
        side_effect=other_worker_finishes,
    )

    if should_raise:
        with pytest.raises(NodeMgmtSyncError, match="RUN_NOT_ACTIVE"):
            NodeMgmtSyncService.refresh_collect_run(run.pk)
    else:
        refreshed = NodeMgmtSyncService.refresh_collect_run(run.pk)
        assert refreshed.status == NodeMgmtSyncRun.STATUS_SUCCESS


def test_region_and_parent_terminal_cas_rejects_reverse_worker_result(config):
    _successful_sync(config)
    _collect_task(7)
    with patch.object(
        CollectModelService,
        "exec_task",
        side_effect=lambda task, operator: _accept_with_execution(task, "execution-7"),
    ):
        run = NodeMgmtSyncService.execute_collect(operator="system")
    stale_state = run.region_states.get()

    NodeMgmtSyncRegionState.objects.filter(pk=stale_state.pk).update(
        status=NodeMgmtSyncRun.STATUS_SUCCESS,
        reason_code="",
        finished_at=timezone.now(),
    )
    NodeMgmtSyncRun.objects.filter(pk=run.pk).update(
        status=NodeMgmtSyncRun.STATUS_SUCCESS,
        active_scope=None,
        finished_at=timezone.now(),
    )

    with pytest.raises(NodeMgmtSyncError, match="COLLECT_REGION_STATE_CONFLICT"):
        NodeMgmtSyncService._cas_collect_region_terminal(
            stale_state,
            status=NodeMgmtSyncRun.STATUS_FAILED,
            reason_code="COLLECT_CHILD_FAILED",
        )
    with pytest.raises(NodeMgmtSyncError, match="RUN_NOT_ACTIVE"):
        NodeMgmtSyncService.finish_run(
            run,
            status=NodeMgmtSyncRun.STATUS_FAILED,
        )

    stale_state.refresh_from_db()
    run.refresh_from_db()
    assert stale_state.status == NodeMgmtSyncRun.STATUS_SUCCESS
    assert run.status == NodeMgmtSyncRun.STATUS_SUCCESS


@pytest.mark.live_collect_source
def test_collect_refresh_writes_claimed_hosts_and_skips_missing_inventory(config, mocker):
    mocker.patch.object(NodeMgmtSyncService, "_cloud_region_zone_map", return_value={7: "华东"})
    sidecar_id = "a" * 32
    existing = {
        ("10.0.0.7", 7): {
            "_id": 701,
            "inst_uuid": "11111111-1111-4111-8111-111111111111",
            "ip_addr": "10.0.0.7",
            "cloud": 7,
            "node_id": sidecar_id,
            "inst_name": "10.0.0.7[华东]",
        }
    }
    mocker.patch.object(
        NodeMgmtSyncService,
        "_fetch_non_container_nodes",
        return_value=[
            {
                "id": sidecar_id,
                "ip": "10.0.0.7",
                "cloud_region_id": 7,
                "cloud_region_name": "华东",
                "organization_ids": [1],
            },
            {
                "id": "b" * 32,
                "ip": "10.0.0.9",
                "cloud_region_id": 7,
                "cloud_region_name": "华东",
                "organization_ids": [1],
            },
        ],
    )
    mocker.patch.object(NodeMgmtSyncService, "_load_existing_host_map", return_value=existing)
    mocker.patch.object(NodeMgmtSyncService, "_pick_access_point", return_value={"id": "ap-7"})
    persist = mocker.patch.object(NodeMgmtSyncService, "_persist_hosts")
    mocker.patch.object(
        CollectModelService,
        "exec_task",
        side_effect=lambda task, operator: _accept_with_execution(task, "execution-refresh"),
    )

    run = NodeMgmtSyncService.execute_collect(operator="system")

    persist.assert_not_called()
    task = CollectModels.objects.get(system_code=f"{NodeMgmtSyncService.SYSTEM_TASK_PREFIX}7")
    assert {item.get("ip_addr") for item in task.instances} == {"10.0.0.7"}
    assert run.status == NodeMgmtSyncRun.STATUS_SUBMITTED
    assert run.active_scope == NodeMgmtSyncService.COLLECT_ACTIVE_SCOPE
