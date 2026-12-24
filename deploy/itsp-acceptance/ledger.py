"""仅对隔离演练环境的受控请求单做只读核验。"""

import hashlib
import json
import re


class LedgerError(RuntimeError):
    """只返回固定错误码，禁止将数据库、对象存储和引擎异常内容带到宿主机。"""


def _require(condition, code):
    if not condition:
        raise LedgerError(code)


def _digest(data):
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _installation(mode):
    from django.apps import apps
    from django.conf import settings

    from apps.system_mgmt.models import App, Menu, Role

    enabled = apps.is_installed("apps.itsm")
    _require(enabled == (mode not in ("legacy", "off")), "installation")
    # 旧 master 没有 available()。WXC 允许保留用户已有的外部应用地址。
    visible = App.objects if mode == "legacy" else App.available()
    old = visible.filter(name="itsm", is_build_in=False).first()
    role = Role.objects.filter(app="itsm", name="user").first()
    _require(old and old.url and not old.url.startswith("/itsp") and role, "legacy")
    builtin = visible.filter(name="itsp", is_build_in=True).first()
    _require(bool(builtin) == enabled, "entry")
    tasks = sorted(rule["task"] for rule in settings.CELERY_BEAT_SCHEDULE.values() if rule["task"].startswith("apps.itsm."))
    if enabled:
        from apps.itsm.config import CELERY_BEAT_SCHEDULE

        _require(builtin.url == "/itsp/portal" and Menu.objects.filter(app="itsp", name="ticket-View").exists(), "menu")
        _require(len(set(tasks)) == 7 and tasks == sorted(rule["task"] for rule in CELERY_BEAT_SCHEDULE.values()), "beat")
    else:
        _require(not tasks, "beat")
    return {"legacy": old.pk, "legacy_role": role.pk, "enabled": enabled, "beat": len(tasks)}


def _attachments(ticket):
    from apps.itsm.services.attachment import BUCKET, MAX_ATTACHMENT_SIZE, storage_client

    items = list(ticket.attachments.order_by("pk")[:9])
    _require(1 <= len(items) <= 8, "attachment_count")
    client = storage_client()
    checks = []
    for item in items:
        _require(0 < item.size <= MAX_ATTACHMENT_SIZE, "attachment_size")
        stream = client.get_object(BUCKET, item.object_name)
        try:
            data = stream.read(item.size + 1)
            _require(len(data) == item.size, "attachment_content")
            checks.append((item.pk, item.size, hashlib.sha256(data).hexdigest()))
        finally:
            stream.close()
            stream.release_conn()
    return {"attachments": len(checks), "attachments_sha256": _digest(checks)}


def _receipts(ticket, tasks):
    from apps.itsm.models.extend import ScheduledRun, TriggerLog
    from apps.itsm.models.integration import TicketNoticeDelivery, TodoDelivery
    from apps.itsm.models.sla import SLANotice

    # 限于本单有明确关联的事件。排除消息、接收人、凭据、载荷、时钟和租约。
    keys = [f"itsm-task-{task.flowable_task_id}" for task in tasks]
    notices = TicketNoticeDelivery.objects.filter(domain=ticket.domain, event_key__in=keys)
    triggers = TriggerLog.objects.filter(domain=ticket.domain, ticket_id=ticket.pk)
    rows = {
        "task_notices": notices.order_by("pk").values_list("pk", "status", "delivery_attempts"),
        "triggers": triggers.order_by("pk").values_list("pk", "status", "action", "delivery_attempts"),
        "automatic": ticket.auto_executions.order_by("pk").values_list("pk", "status", "kind", "detail__attempt"),
        "scheduled": ScheduledRun.objects.filter(ticket=ticket).order_by("pk").values_list("pk", "status"),
        "todo": TodoDelivery.objects.filter(task__ticket=ticket).order_by("pk").values_list("pk", "status", "attempts"),
        "sla": SLANotice.objects.filter(record__ticket=ticket).order_by("pk").values_list("pk", "status", "record_id", "kind", "notification_id"),
    }
    evidence = {name: list(items) for name, items in rows.items()}
    _require(len(evidence["task_notices"]) == len(keys) and all(row[2] > 0 for row in evidence["task_notices"]), "task_notice")
    expected = {"task_notices": "success", "triggers": "success", "automatic": "done", "scheduled": "succeeded", "todo": "done", "sla": "sent"}
    for name, status in expected.items():
        _require(all(row[1] == status for row in evidence[name]), "receipt_" + name)
    _require(all(row[4] for row in evidence["sla"]), "sla_notification")
    _require(len({(row[2], row[3]) for row in evidence["sla"]}) == len(evidence["sla"]), "sla_duplicate")
    return {**{name: len(items) for name, items in evidence.items()}, "sha256": _digest(evidence)}


def _flowable(ticket, approval, done):
    import requests
    from django.conf import settings

    version = ticket.workflow_version
    instance = ticket.process_instance_id
    base = settings.FLOWABLE_URL.rstrip("/") + "/flowable-rest/service/"
    with requests.Session() as session:
        session.trust_env = False
        session.auth = (settings.FLOWABLE_USER, settings.FLOWABLE_PASSWORD)

        def get(path, **params):
            response = session.get(base + path, params=params, timeout=5, allow_redirects=False)
            _require(response.status_code == 200, "flowable_http")
            return response.json()

        def page(path, count=1, **params):
            result = get(path, **params)
            rows = result.get("data")
            _require(result.get("total") == count and isinstance(rows, list) and len(rows) == count, "flowable_count")
            return rows[0] if count else None

        deployment = version.flowable_deployment_id
        key = version.process_definition_key
        definition = page("repository/process-definitions", deploymentId=deployment, key=key)
        _require(
            definition.get("id") == version.process_definition_id
            and definition.get("deploymentId") == deployment
            and definition.get("key") == key
            and not definition.get("suspended"),
            "definition",
        )
        history = page("history/historic-process-instances", businessKey=ticket.sn)
        _require(
            history.get("id") == instance
            and history.get("businessKey") == ticket.sn
            and history.get("processDefinitionId") == version.process_definition_id
            and not history.get("deleteReason")
            and bool(history.get("endTime")) == done,
            "history",
        )
        task = page("runtime/tasks", count=0 if done else 1, processInstanceId=instance)
        if done:
            task = get("history/historic-task-instances/" + approval.flowable_task_id)
            _require(task.get("endTime") and task.get("deleteReason") in (None, "", "completed"), "approval_history")
        _require(
            task.get("id") == approval.flowable_task_id
            and task.get("processInstanceId") == instance
            and task.get("taskDefinitionKey") == "approve"
            and not task.get("suspended")
            and str(task.get("assignee") or "").strip('"') == approval.assignee,
            "approval",
        )


def _ticket(sn, done):
    from apps.itsm.models import Ticket

    queryset = Ticket.objects.select_related("workflow", "workflow_version", "service__handler_group", "status")
    ticket = queryset.filter(sn=sn, is_test=False, creation_state="complete").first()
    _require(ticket and ticket.status and ticket.workflow_version and ticket.service, "ticket")
    _require(ticket.status.key == ("finished" if done else "processing") and bool(ticket.finished_at) == done, "state")
    workflow, version, service = ticket.workflow, ticket.workflow_version, ticket.service
    _require(
        workflow.key == "itsm_request"
        and service.domain == workflow.domain == version.domain == ticket.domain
        and service.workflow_id == version.workflow_id == workflow.pk
        and service.handler_group_id
        and service.handler_group.domain == ticket.domain
        and service.visibility == "restricted"
        and (service.visible_users or service.visible_groups),
        "service",
    )
    _require(
        workflow.current_version_id == version.pk and version.is_published and version.process_definition_id and version.process_definition_key,
        "version",
    )
    drafts = workflow.versions.filter(is_published=False, version_no__gt=version.version_no)
    designs = list(drafts.order_by("version_no").values_list("pk", "version_no", "design"))
    _require(designs and all(row[2] for row in designs), "draft")
    _require(
        ticket.start_attempts.filter(
            kind="initial", state="complete", business_key=sn, instance_id=ticket.process_instance_id, definition_id=version.process_definition_id
        ).exists()
        and not ticket.manual_operations.filter(status__in=["prepared", "sending", "applied"]).exists(),
        "operation",
    )
    tasks = list(ticket.tasks.order_by("pk")[:4])
    expected = ["submit", "approve", "handle"] if done else ["submit", "approve"]
    _require([row.node_id for row in tasks] == expected, "nodes")
    approval = tasks[1]
    _require(
        all(row.process_instance_id == ticket.process_instance_id for row in tasks)
        and len({row.flowable_task_id for row in tasks}) == len(tasks)
        and all(row.status == ("pending" if row is approval and not done else "done") for row in tasks)
        and approval.assignee
        and service.handler_group.members == [approval.assignee]
        and tasks[0].assignee == ticket.creator
        and (not done or tasks[2].assignee == approval.assignee),
        "tasks",
    )
    ids = [ticket.process_instance_id, version.flowable_deployment_id, *(row.flowable_task_id for row in tasks)]
    _require(all(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value) for value in ids), "engine_id")
    _flowable(ticket, approval, done)
    return {
        "ticket": ticket.pk,
        "instance": ticket.process_instance_id,
        "deployment": version.flowable_deployment_id,
        "version": version.pk,
        "service": service.pk,
        "draft_sha256": _digest(designs),
        **_attachments(ticket),
        "task": approval.flowable_task_id,
        "state": "done" if done else "pending",
        "receipts": _receipts(ticket, tasks),
    }


def probe(mode, sn=None):
    """legacy/off/on 只查安装。pending/done 核对正常提交、审批、处理的同一张请求单。"""
    try:
        _require(mode in ("legacy", "off", "on", "pending", "done"), "mode")
        check_ticket = mode in ("pending", "done")
        _require(isinstance(sn, str) and 0 < len(sn) <= 32 if check_ticket else not sn, "serial")
        result = _installation(mode)
        if check_ticket:
            result.update(_ticket(sn, mode == "done"))
        return result
    except LedgerError:
        raise
    except Exception:
        raise LedgerError("ledger_read") from None
