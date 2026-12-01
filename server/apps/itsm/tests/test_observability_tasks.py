import logging
from unittest.mock import Mock, patch

from django.test import override_settings

from apps.itsm.flowable.client import FlowableError
from apps.itsm.tasks import auto_tick


@override_settings(FLOWABLE_PASSWORD="test-only")
def test_auto_tick_logs_acquire_failure_without_response_body(caplog):
    client = Mock()
    client.acquire_jobs.side_effect = [FlowableError(503, "private-secret"), []]
    with (
        caplog.at_level(logging.WARNING, logger="itsm"),
        patch("apps.itsm.flowable.client.FlowableClient", return_value=client),
        patch("apps.itsm.services.todo_sync.drain_deliveries"),
        patch("apps.itsm.services.ticket.start_recovery.reconcile_starts", return_value=0),
        patch("apps.itsm.services.ticket.manual_recovery.reconcile_manual_operations", return_value=0),
        patch("apps.itsm.services.external_jobs.reconcile_stale_executions", return_value=0),
        patch("apps.itsm.services.external_jobs.reconcile_tickets", return_value=0),
    ):
        assert auto_tick()["acquired"] == 0
    messages = [record.getMessage() for record in caplog.records]
    assert any("event=itsm_auto_acquire_failed topic=itsm.auto" in message for message in messages)
    assert all("private-secret" not in message for message in messages)
