"""作业完成 outbox 的恢复、租约和幂等投递测试。"""

from datetime import timedelta
from importlib import import_module
from unittest.mock import MagicMock, patch

import pytest
from django.apps import apps as django_apps
from django.db import connection, transaction
from django.db.migrations.loader import MigrationLoader
from django.utils import timezone
from nats.js.errors import ObjectNotFoundError

from apps.core.openapi.async_callback import callback_result_data as _callback_result_data
from apps.job_mgmt.constants import CallbackType, ExecutionStatus, JobType, TargetSource
from apps.job_mgmt.models import JobCompletionOutbox, JobExecution, Playbook
from apps.job_mgmt.services.completion_outbox_service import (
    _claim_delivery,
    _mark_delivery_succeeded,
    deliver_outbox_record,
    due_outbox_ids,
    enqueue_terminal_effects,
    reserve_playbook_cleanup,
)

pytestmark = pytest.mark.integration


def test_callback_result_data_unwraps_itsm_renderer_layers():
    wrapped = {
        "result": True,
        "code": "20000",
        "message": "success",
        "data": {"success": True, "ticket_schedule": False, "error": ""},
    }
    assert _callback_result_data(wrapped)["success"] is True

    nested = {
        "result": True,
        "data": {
            "result": True,
            "code": "20000",
            "data": {"success": False, "ticket_schedule": True, "error": ""},
        },
    }
    data = _callback_result_data(nested)
    assert data["ticket_schedule"] is True
    assert data["success"] is False


def _terminal_execution(callback_type=CallbackType.BOTH):
    return JobExecution.objects.create(
        name="outbox-job",
        job_type=JobType.SCRIPT,
        status=ExecutionStatus.SUCCESS,
        target_source=TargetSource.MANUAL,
        target_list=[{"target_id": "target-1", "name": "host-1", "ip": "10.0.0.1"}],
        execution_results=[{"target_key": "target-1", "status": ExecutionStatus.SUCCESS}],
        total_count=1,
        success_count=1,
        callback_type=callback_type,
        callback_url="https://example.com/callback",
        callback_subject="bklite.alert_job_result",
        finished_at=timezone.now(),
        team=[1],
        created_by="testuser",
        updated_by="testuser",
    )


@pytest.mark.django_db
def test_current_schema_allows_previous_worker_to_insert_execution():
    """当前 schema 下，上一版模型仍可写入执行记录。"""
    old_apps = MigrationLoader(connection).project_state([("job_mgmt", "0016_jobexecution_enforce_scheduled_team_boundary")]).apps
    OldJobExecution = old_apps.get_model("job_mgmt", "JobExecution")

    old_execution = OldJobExecution.objects.create(name="old-worker", job_type=JobType.SCRIPT)

    current_execution = JobExecution.objects.get(pk=old_execution.pk)
    assert current_execution.terminal_source == ""
    assert current_execution.playbook_temp_file_key == ""
    assert current_execution.cancel_finalize_at is None
    assert current_execution.enforce_scheduled_team_boundary is False


@pytest.mark.django_db
def test_0014_backfills_active_playbook_cleanup_key():
    playbook = Playbook.objects.create(
        name="legacy-playbook",
        file="playbooks/2026/07/legacy.zip",
        team=[1],
    )
    execution = JobExecution.objects.create(
        name="legacy-running",
        job_type=JobType.PLAYBOOK,
        status=ExecutionStatus.RUNNING,
        playbook=playbook,
        playbook_temp_file_key=None,
        team=[1],
    )

    migration = import_module("apps.job_mgmt.migrations.0014_jobcompletionoutbox")
    migration.backfill_active_playbook_temp_file_keys(django_apps, None)

    execution.refresh_from_db()
    assert execution.playbook_temp_file_key == f"job-playbooks/{execution.id}/legacy.zip"


@pytest.mark.django_db(transaction=True)
def test_terminal_and_effect_intents_rollback_together():
    execution = _terminal_execution()
    execution.status = ExecutionStatus.RUNNING
    execution.save(update_fields=["status", "updated_at"])

    with pytest.raises(RuntimeError, match="rollback"):
        with transaction.atomic():
            execution.status = ExecutionStatus.SUCCESS
            execution.save(update_fields=["status", "updated_at"])
            enqueue_terminal_effects(execution)
            raise RuntimeError("rollback")

    execution.refresh_from_db()
    assert execution.status == ExecutionStatus.RUNNING
    assert not JobCompletionOutbox.objects.filter(execution_id=execution.id).exists()


@pytest.mark.django_db
def test_each_channel_and_target_has_independent_stable_delivery_id():
    execution = _terminal_execution()
    with transaction.atomic():
        first = enqueue_terminal_effects(execution)
    with transaction.atomic():
        second = enqueue_terminal_effects(execution)

    assert len(first) == 3
    assert [record.pk for record in first] == [record.pk for record in second]
    assert JobCompletionOutbox.objects.filter(execution_id=execution.id).count() == 3
    assert len(set(JobCompletionOutbox.objects.values_list("idempotency_key", flat=True))) == 3

    web = JobCompletionOutbox.objects.get(kind=JobCompletionOutbox.Kind.WEB_CALLBACK)
    nats = JobCompletionOutbox.objects.get(kind=JobCompletionOutbox.Kind.NATS_CALLBACK)
    assert web.payload["delivery_id"] == web.idempotency_key
    assert nats.payload["callback_payload"]["delivery_id"] == nats.idempotency_key


@pytest.mark.django_db(transaction=True)
def test_failed_delivery_retries_with_same_payload_and_delivery_id():
    execution = _terminal_execution(callback_type=CallbackType.NATS)
    with patch("apps.job_mgmt.services.completion_outbox_service._schedule_deliveries"):
        with transaction.atomic():
            enqueue_terminal_effects(execution)
    record = JobCompletionOutbox.objects.get(kind=JobCompletionOutbox.Kind.NATS_CALLBACK)
    original_payload = record.payload

    with patch(
        "apps.job_mgmt.services.completion_outbox_service.publish_job_result_to_subject",
        side_effect=RuntimeError("nats down"),
    ) as publish:
        with pytest.raises(RuntimeError, match="nats down"):
            deliver_outbox_record(record.pk)
    record.refresh_from_db()
    assert record.status == JobCompletionOutbox.Status.PENDING
    assert record.attempts == 1
    assert record.payload == original_payload
    first_payload = publish.call_args.args[1]

    JobCompletionOutbox.objects.filter(pk=record.pk).update(next_retry_at=timezone.now())
    with patch("apps.job_mgmt.services.completion_outbox_service.publish_job_result_to_subject") as publish:
        assert deliver_outbox_record(record.pk) is True
    assert publish.call_args.args[1] == first_payload
    record.refresh_from_db()
    assert record.status == JobCompletionOutbox.Status.DELIVERED
    assert record.attempts == 2


@pytest.mark.django_db(transaction=True)
def test_exhausted_retry_cycle_cools_down_then_recovers_automatically():
    record = JobCompletionOutbox.objects.create(
        execution_id=1,
        kind=JobCompletionOutbox.Kind.NATS_CALLBACK,
        payload={
            "subject": "bklite.alert_job_result",
            "callback_payload": {"task_id": 1, "delivery_id": "cycle-retry"},
            "delivery_id": "cycle-retry",
        },
        idempotency_key="cycle-retry",
        max_attempts=1,
    )

    with patch(
        "apps.job_mgmt.services.completion_outbox_service.publish_job_result_to_subject",
        side_effect=RuntimeError("nats down"),
    ):
        with pytest.raises(RuntimeError, match="nats down"):
            deliver_outbox_record(record.pk)
    record.refresh_from_db()
    assert record.status == JobCompletionOutbox.Status.FAILED
    assert record.next_retry_at > timezone.now()

    JobCompletionOutbox.objects.filter(pk=record.pk).update(next_retry_at=timezone.now())
    assert due_outbox_ids() == [record.pk]
    with patch("apps.job_mgmt.services.completion_outbox_service.publish_job_result_to_subject"):
        assert deliver_outbox_record(record.pk) is True

    record.refresh_from_db()
    assert record.status == JobCompletionOutbox.Status.DELIVERED
    assert record.attempts == 1


@pytest.mark.django_db(transaction=True)
def test_both_channels_progress_independently_when_nats_fails():
    execution = _terminal_execution(callback_type=CallbackType.BOTH)
    with patch("apps.job_mgmt.services.completion_outbox_service._schedule_deliveries"):
        with transaction.atomic():
            enqueue_terminal_effects(execution)
    web = JobCompletionOutbox.objects.get(
        execution_id=execution.id,
        kind=JobCompletionOutbox.Kind.WEB_CALLBACK,
    )
    nats = JobCompletionOutbox.objects.get(
        execution_id=execution.id,
        kind=JobCompletionOutbox.Kind.NATS_CALLBACK,
    )

    with patch("apps.job_mgmt.services.completion_outbox_service.SSRFValidator.validate_callback"), patch(
        "apps.job_mgmt.services.completion_outbox_service.safe_post",
        return_value=MagicMock(status_code=200),
    ):
        assert deliver_outbox_record(web.pk) is True
    with patch(
        "apps.job_mgmt.services.completion_outbox_service.publish_job_result_to_subject",
        side_effect=RuntimeError("nats down"),
    ):
        with pytest.raises(RuntimeError, match="nats down"):
            deliver_outbox_record(nats.pk)

    web.refresh_from_db()
    nats.refresh_from_db()
    assert web.status == JobCompletionOutbox.Status.DELIVERED
    assert nats.status == JobCompletionOutbox.Status.PENDING


@pytest.mark.django_db
def test_expired_delivery_lease_is_recovered_but_live_lease_is_not():
    expired = JobCompletionOutbox.objects.create(
        execution_id=1,
        kind=JobCompletionOutbox.Kind.DONE_SENTINEL,
        payload={},
        idempotency_key="expired",
        status=JobCompletionOutbox.Status.DELIVERING,
        lease_expires_at=timezone.now() - timedelta(seconds=1),
    )
    JobCompletionOutbox.objects.create(
        execution_id=2,
        kind=JobCompletionOutbox.Kind.DONE_SENTINEL,
        payload={},
        idempotency_key="live",
        status=JobCompletionOutbox.Status.DELIVERING,
        lease_expires_at=timezone.now() + timedelta(minutes=5),
    )

    assert due_outbox_ids() == [expired.pk]


@pytest.mark.django_db(transaction=True)
def test_expired_worker_token_cannot_overwrite_new_delivery_owner():
    record = JobCompletionOutbox.objects.create(
        execution_id=1,
        kind=JobCompletionOutbox.Kind.DONE_SENTINEL,
        payload={"execution_id": 1, "target_key": "t1", "status": ExecutionStatus.SUCCESS},
        idempotency_key="lease-fencing",
    )
    first_token = _claim_delivery(record.pk)[2]
    JobCompletionOutbox.objects.filter(pk=record.pk).update(lease_expires_at=timezone.now() - timedelta(seconds=1))

    second_token = _claim_delivery(record.pk)[2]
    assert second_token != first_token
    assert _mark_delivery_succeeded(record.pk, first_token) is False

    record.refresh_from_db()
    assert record.status == JobCompletionOutbox.Status.DELIVERING
    assert record.lease_token == second_token
    assert _mark_delivery_succeeded(record.pk, second_token) is True


@pytest.mark.django_db(transaction=True)
def test_web_delivery_signs_additive_delivery_id():
    execution = _terminal_execution(callback_type=CallbackType.WEB)
    with patch("apps.job_mgmt.services.completion_outbox_service._schedule_deliveries"):
        with transaction.atomic():
            enqueue_terminal_effects(execution)
    record = JobCompletionOutbox.objects.get(kind=JobCompletionOutbox.Kind.WEB_CALLBACK)
    response = MagicMock(status_code=204)

    with patch("apps.job_mgmt.services.completion_outbox_service.SSRFValidator.validate_callback"), patch(
        "apps.job_mgmt.services.completion_outbox_service.get_signed_headers",
        return_value={"X-Test": "signed"},
    ) as signed_headers, patch(
        "apps.job_mgmt.services.completion_outbox_service.safe_post",
        return_value=response,
    ) as safe_post:
        assert deliver_outbox_record(record.pk) is True

    callback_payload = safe_post.call_args.kwargs["json"]
    assert callback_payload["delivery_id"] == record.idempotency_key
    signed_headers.assert_called_once_with(callback_payload)
    assert safe_post.call_args.kwargs["headers"] == {"X-Test": "signed"}


@pytest.mark.django_db
def test_cleanup_replay_treats_already_deleted_object_as_success():
    record = JobCompletionOutbox.objects.create(
        execution_id=1,
        kind=JobCompletionOutbox.Kind.PLAYBOOK_CLEANUP,
        payload={"file_key": "job-playbooks/1/demo.yml", "delivery_id": "cleanup-1"},
        idempotency_key="cleanup-1",
    )

    with patch(
        "apps.job_mgmt.services.completion_outbox_service.delete_s3_file",
        side_effect=ObjectNotFoundError,
    ):
        assert deliver_outbox_record(record.pk) is True

    record.refresh_from_db()
    assert record.status == JobCompletionOutbox.Status.DELIVERED


@pytest.mark.django_db
def test_cleanup_uses_file_key_persisted_when_playbook_was_uploaded():
    execution = _terminal_execution(callback_type=CallbackType.WEB)
    execution.callback_url = None
    execution.playbook_temp_file_key = f"job-playbooks/{execution.id}/original.zip"
    execution.save(update_fields=["callback_url", "playbook_temp_file_key", "updated_at"])

    with transaction.atomic():
        enqueue_terminal_effects(execution)

    cleanup = JobCompletionOutbox.objects.get(
        execution_id=execution.id,
        kind=JobCompletionOutbox.Kind.PLAYBOOK_CLEANUP,
    )
    assert cleanup.payload["file_key"] == f"job-playbooks/{execution.id}/original.zip"


@pytest.mark.django_db
def test_preupload_cleanup_reservation_is_refreshed_by_terminal_transaction():
    execution = _terminal_execution(callback_type=CallbackType.WEB)
    execution.job_type = JobType.PLAYBOOK
    execution.status = ExecutionStatus.RUNNING
    execution.timeout = 60
    execution.callback_url = None
    execution.playbook_temp_file_key = f"job-playbooks/{execution.id}/original.zip"
    execution.save(
        update_fields=[
            "job_type",
            "status",
            "timeout",
            "callback_url",
            "playbook_temp_file_key",
            "updated_at",
        ]
    )

    reserved = reserve_playbook_cleanup(execution, execution.playbook_temp_file_key)
    assert reserved.next_retry_at > timezone.now()

    execution.status = ExecutionStatus.SUCCESS
    with patch("apps.job_mgmt.services.completion_outbox_service._schedule_deliveries"):
        with transaction.atomic():
            records = enqueue_terminal_effects(execution)

    cleanup = next(record for record in records if record.kind == JobCompletionOutbox.Kind.PLAYBOOK_CLEANUP)
    cleanup.refresh_from_db()
    assert cleanup.pk == reserved.pk
    assert cleanup.status == JobCompletionOutbox.Status.PENDING
    assert cleanup.next_retry_at is None


@pytest.mark.django_db
def test_playbook_without_exact_key_never_scans_shared_object_store():
    execution = _terminal_execution(callback_type=CallbackType.WEB)
    execution.job_type = JobType.PLAYBOOK
    execution.callback_url = None
    execution.playbook_temp_file_key = None
    execution.playbook = None
    execution.save(update_fields=["job_type", "callback_url", "playbook_temp_file_key", "playbook", "updated_at"])
    with transaction.atomic():
        enqueue_terminal_effects(execution)
    cleanup = JobCompletionOutbox.objects.filter(
        execution_id=execution.id,
        kind=JobCompletionOutbox.Kind.PLAYBOOK_CLEANUP,
    )
    assert not cleanup.exists()


@pytest.mark.django_db(transaction=True)
def test_async_callback_http_failure_does_not_change_execution_status():
    execution = _terminal_execution(callback_type=CallbackType.WEB)
    execution.callback_url = ""
    execution.async_callback_context = {
        "callback_url": "https://example.com/openapi/v1/callback/",
        "callback_token": "tok-iso-1",
        "operator": "system",
        "user": "alice",
        "domain": "example.com",
        "team_id": 1,
    }
    execution.async_callback_key = "iso-key-1"
    execution.save(update_fields=["callback_url", "async_callback_context", "async_callback_key", "updated_at"])

    with patch("apps.job_mgmt.services.completion_outbox_service._schedule_deliveries"):
        with transaction.atomic():
            enqueue_terminal_effects(execution)
    record = JobCompletionOutbox.objects.get(kind=JobCompletionOutbox.Kind.ASYNC_CALLBACK, execution_id=execution.id)

    failed = MagicMock(status_code=500, json=MagicMock(return_value={"result": False}))
    with patch("apps.core.openapi.async_callback.SSRFValidator.validate_callback"), patch(
        "apps.core.openapi.async_callback.requests.post",
        return_value=failed,
    ):
        assert deliver_outbox_record(record.pk) is False

    execution.refresh_from_db()
    record.refresh_from_db()
    assert execution.status == ExecutionStatus.SUCCESS
    assert record.status in (JobCompletionOutbox.Status.PENDING, JobCompletionOutbox.Status.FAILED, JobCompletionOutbox.Status.STOPPED)
    assert record.status != JobCompletionOutbox.Status.DELIVERED
