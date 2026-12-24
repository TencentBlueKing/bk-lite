"""宿主机标准库回归。模拟外部依赖，不读取环境凭据或现场数据。"""

import json
import sys
import unittest
from types import SimpleNamespace as Row
from unittest.mock import MagicMock, Mock, patch

import ledger


def queryset(*items):
    rows = MagicMock()
    rows.filter.return_value = rows.select_related.return_value = rows.order_by.return_value = rows
    rows.exists.return_value = bool(items)
    rows.first.return_value = items[0] if items else None
    rows.values_list.return_value = list(items)
    rows.__getitem__.side_effect = items.__getitem__
    return rows


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.old = Row(pk=1, url="/itsm/?third_login_code=bklite")
        self.builtin = Row(pk=2, url="/itsp/portal")
        self.app = Mock()
        self.app.objects.filter.side_effect = lambda name, **kwargs: queryset(self.old) if name == "itsm" else queryset()
        self.app.available.return_value.filter.side_effect = lambda name, **kwargs: queryset(self.old if name == "itsm" else self.builtin)
        self.apps = Mock()
        self.apps.is_installed.return_value = True
        self.rules = {key: {"task": f"apps.itsm.tasks.t{key}"} for key in range(7)}
        self.settings = Row(
            CELERY_BEAT_SCHEDULE=self.rules.copy(),
            FLOWABLE_URL="http://flowable.invalid",
            FLOWABLE_USER="private-user",
            FLOWABLE_PASSWORD="private-password",
        )
        self.version = Row(
            pk=4,
            version_no=1,
            domain="pilot",
            workflow_id=3,
            is_published=True,
            process_definition_id="def",
            process_definition_key="itsm_request",
            flowable_deployment_id="dep",
        )
        self.draft = {"setting": "private-design"}
        workflow = Row(pk=3, key="itsm_request", domain="pilot", current_version_id=4, versions=queryset((5, 2, self.draft)))
        service = Row(
            pk=6,
            workflow_id=3,
            domain="pilot",
            visibility="restricted",
            visible_users=["private-user"],
            handler_group_id=9,
            handler_group=Row(domain="pilot", members=["private-handler"]),
        )
        self.submit = Row(node_id="submit", process_instance_id="inst", flowable_task_id="s", status="done", assignee="private-user")
        self.approval = Row(node_id="approve", process_instance_id="inst", flowable_task_id="a", status="pending", assignee="private-handler")
        self.ticket = Row(
            pk=7,
            sn="REQ1",
            creator="private-user",
            domain="pilot",
            workflow=workflow,
            workflow_version=self.version,
            service=service,
            process_instance_id="inst",
            status=Row(key="processing"),
            finished_at=None,
            start_attempts=queryset(1),
            manual_operations=queryset(),
            tasks=queryset(self.submit, self.approval),
            attachments=queryset(Row(pk=8, size=4, object_name="private-object")),
            auto_executions=queryset(),
        )
        self.stream = Mock()
        self.stream.read.return_value = b"data"
        self.notices = queryset((1, "success", 1), (2, "success", 1))
        self.sla = queryset()
        self.session = MagicMock()
        self.session.get.side_effect = self.get
        self.history = dict(id="inst", businessKey="REQ1", processDefinitionId="def", endTime=None)
        self.task = dict(id="a", processInstanceId="inst", taskDefinitionKey="approve", assignee="private-handler")
        self.pages = {
            "repository/process-definitions": [dict(id="def", deploymentId="dep", key="itsm_request")],
            "history/historic-process-instances": [self.history],
            "runtime/tasks": [self.task],
        }
        modules = {
            "django.apps": Row(apps=self.apps),
            "django.conf": Row(settings=self.settings),
            "apps.system_mgmt.models": Row(App=self.app, Menu=Row(objects=queryset(1)), Role=Row(objects=queryset(Row(pk=10)))),
            "apps.itsm.config": Row(CELERY_BEAT_SCHEDULE=self.rules),
            "apps.itsm.models": Row(Ticket=Row(objects=queryset(self.ticket))),
            "apps.itsm.models.extend": Row(ScheduledRun=Row(objects=queryset()), TriggerLog=Row(objects=queryset())),
            "apps.itsm.models.integration": Row(TicketNoticeDelivery=Row(objects=self.notices), TodoDelivery=Row(objects=queryset())),
            "apps.itsm.models.sla": Row(SLANotice=Row(objects=self.sla)),
            "apps.itsm.services.attachment": Row(
                BUCKET="bucket", MAX_ATTACHMENT_SIZE=100, storage_client=lambda: Row(get_object=Mock(return_value=self.stream))
            ),
            "requests": Row(Session=Mock(return_value=MagicMock(__enter__=Mock(return_value=self.session)))),
        }
        fixture = patch.dict(sys.modules, modules)
        fixture.start()
        self.addCleanup(fixture.stop)

    def get(self, url, *, params, timeout, allow_redirects):
        self.assertFalse(allow_redirects)
        self.assertEqual(timeout, 5)
        path = url.split("/service/")[-1]
        if path == "history/historic-task-instances/a":
            result = self.task
        else:
            rows = self.pages[path]
            result = dict(data=rows, total=len(rows))
        return Row(status_code=200, json=lambda: result)

    def test_installation_without_ticket_and_legacy_api(self):
        self.assertEqual(ledger.probe("on"), {"legacy": 1, "legacy_role": 10, "enabled": True, "beat": 7})
        self.session.get.assert_not_called()
        self.apps.is_installed.return_value = False
        self.settings.CELERY_BEAT_SCHEDULE = {}
        self.app.available.return_value = self.app.objects
        saved = ledger.probe("off")
        self.app.available.side_effect = AttributeError("master has no available API")
        self.assertEqual(ledger.probe("legacy"), saved)
        self.assertEqual(saved["beat"], 0)
        self.assertFalse(saved["enabled"])

    def test_missing_beat_and_stale_switch_fail(self):
        self.settings.CELERY_BEAT_SCHEDULE.pop(0)
        with self.assertRaisesRegex(ledger.LedgerError, "^beat$"):
            ledger.probe("on")
        with self.assertRaisesRegex(ledger.LedgerError, "^installation$"):
            ledger.probe("off")

    def test_pending_and_finished_retain_identity(self):
        snapshot = ledger.probe("pending", "REQ1")
        self.assertNotIn("private-", json.dumps(snapshot))
        self.assertEqual(snapshot, ledger.probe("pending", "REQ1"))
        self.approval.status = "done"
        handle = Row(node_id="handle", flowable_task_id="h", process_instance_id="inst", status="done", assignee="private-handler")
        self.ticket.tasks = queryset(self.submit, self.approval, handle)
        self.notices.values_list.return_value.append((3, "success", 1))
        self.ticket.status.key, self.ticket.finished_at = "finished", "time"
        self.history["endTime"] = "time"
        self.pages["runtime/tasks"] = []
        with self.assertRaisesRegex(ledger.LedgerError, "^approval_history$"):
            ledger.probe("done", "REQ1")
        self.task["endTime"] = "time"
        done = ledger.probe("done", "REQ1")
        self.assertEqual({key for key in snapshot if snapshot[key] != done[key]}, {"state", "receipts"})
        self.assertEqual(done["task"], "a")

    def test_draft_attachment_and_delivery_changes_are_visible(self):
        before = ledger.probe("pending", "REQ1")
        self.draft["setting"] = "private-change"
        self.stream.read.return_value = b"edit"
        self.notices.values_list.return_value[0] = (1, "success", 2)
        after = ledger.probe("pending", "REQ1")
        self.assertEqual({k for k in before if before[k] != after[k]}, {"draft_sha256", "attachments_sha256", "receipts"})

    def test_reject_duplicate_instance_or_replaced_approval(self):
        self.pages["history/historic-process-instances"].append(self.history)
        with self.assertRaisesRegex(ledger.LedgerError, "^flowable_count$"):
            ledger.probe("pending", "REQ1")
        self.pages["history/historic-process-instances"].pop()
        self.task["id"] = "other"
        with self.assertRaisesRegex(ledger.LedgerError, "^approval$"):
            ledger.probe("pending", "REQ1")

    def test_short_attachment_releases_connection(self):
        self.stream.read.return_value = b"a"
        with self.assertRaisesRegex(ledger.LedgerError, "^attachment_content$"):
            ledger.probe("pending", "REQ1")
        self.stream.read.assert_called_once_with(5)
        self.stream.close.assert_called_once()
        self.stream.release_conn.assert_called_once()

    def test_duplicate_sla_and_stalled_delivery_fail(self):
        self.sla.values_list.return_value = [(1, "sent", 10, "warning", 11), (2, "sent", 10, "warning", 12)]
        with self.assertRaisesRegex(ledger.LedgerError, "^sla_duplicate$"):
            ledger.probe("pending", "REQ1")
        self.sla.values_list.return_value.pop()
        self.notices.values_list.return_value[0] = (1, "failed", 1)
        with self.assertRaisesRegex(ledger.LedgerError, "^receipt_task_notices$"):
            ledger.probe("pending", "REQ1")

    def test_reject_wrong_version_and_absent_draft(self):
        self.ticket.workflow.current_version_id = 99
        with self.assertRaisesRegex(ledger.LedgerError, "^version$"):
            ledger.probe("pending", "REQ1")
        self.ticket.workflow.current_version_id = self.version.pk
        self.ticket.workflow.versions = queryset()
        with self.assertRaisesRegex(ledger.LedgerError, "^draft$"):
            ledger.probe("pending", "REQ1")

    def test_bad_inputs_and_remote_exceptions_are_redacted(self):
        for mode, sn in [("private-mode", None), ("pending", None), ("off", "private-key")]:
            with self.assertRaisesRegex(ledger.LedgerError, "^(mode|serial)$"):
                ledger.probe(mode, sn)
        self.session.get.side_effect = RuntimeError("private-key")
        with self.assertRaisesRegex(ledger.LedgerError, "^ledger_read$") as error:
            ledger.probe("pending", "REQ1")
        self.assertTrue(error.exception.__suppress_context__)


if __name__ == "__main__":
    unittest.main()
