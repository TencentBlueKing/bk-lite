import os
import time
from pathlib import Path

from celery import shared_task

from apps.core.logger import itsm_logger as logger
from apps.core.logger import safe_exception_info
from apps.itsm.models import EmailRule
from apps.itsm.services.notify.service import deliver_with_retry


@shared_task(bind=True, max_retries=3)
def send_notify(self, event: str, variables: dict, receivers: list[str], event_key: str = "", domain: str = ""):
    """异步发送通知。调用方未启动 Celery 时也可直接执行本函数完成三次重试。"""
    try:
        return deliver_with_retry(event, variables, receivers, event_key, domain=domain)
    except Exception as exc:
        raise self.retry(exc=exc, countdown=2)


@shared_task
def sla_tick():
    from apps.itsm.services.sla_notices import scan

    return scan()


@shared_task
def email_poll():
    """读取 ITSM_MAIL_DIR 里的 eml。没有目录时不创建工单。"""
    mail_dir = os.environ.get("ITSM_MAIL_DIR", "")
    if not mail_dir:
        return {"checked": EmailRule.objects.filter(is_enabled=True).count(), "created": 0}
    root = Path(mail_dir)
    if not root.is_dir():
        return {"checked": 0, "created": 0}
    from apps.itsm.services.inbound_mail import ingest_email
    from apps.itsm.views.tickets import _service

    checked = created = 0
    for path in root.glob("*.eml"):
        checked += 1
        try:
            result = ingest_email(path, _service)
            created += result == "created"
            if result in {"created", "duplicate"}:
                path.rename(path.with_suffix(".eml.done"))
        except FileNotFoundError:
            continue
        except Exception as error:
            logger.error("ITSM 邮件处理失败 error_type=%s", type(error).__name__, exc_info=safe_exception_info(error))
    return {"checked": checked, "created": created}


@shared_task
def schedule_tick():
    from types import SimpleNamespace

    from django.conf import settings

    from apps.itsm.flowable.client import FlowableClient
    from apps.itsm.services.integrations import live_identity
    from apps.itsm.services.schedules import run_due, target_workflow
    from apps.itsm.services.service_access import check_service_request
    from apps.itsm.services.ticket.service import TicketService

    def service_for(item, run, config):
        identity = live_identity(item, actor=run.created_by, permission="ticket-Add")
        user = SimpleNamespace(username=identity.user, domain=identity.domain, is_superuser=identity.is_superuser)
        check_service_request(SimpleNamespace(user=user), target_workflow(item, config).current_version)
        client = FlowableClient(settings.FLOWABLE_URL, settings.FLOWABLE_USER, settings.FLOWABLE_PASSWORD) if settings.FLOWABLE_PASSWORD else None
        return TicketService(client, identity=identity)

    return {"runs": run_due(service_for)}


@shared_task
def auto_tick():
    """领取 Flowable itsm.auto 外部作业并记一条执行。"""
    from django.conf import settings

    from apps.itsm.flowable.client import AUTO_ACQUIRE_BATCH_SIZE, FlowableClient, FlowableError
    from apps.itsm.services.todo_sync import drain_deliveries

    drain_deliveries()
    if not settings.FLOWABLE_PASSWORD:
        return {"acquired": 0}
    client = FlowableClient(settings.FLOWABLE_URL, settings.FLOWABLE_USER, settings.FLOWABLE_PASSWORD)
    from apps.itsm.services.external_jobs import reconcile_stale_executions
    from apps.itsm.services.ticket.manual_recovery import reconcile_manual_operations
    from apps.itsm.services.ticket.start_recovery import reconcile_starts

    starts = reconcile_starts(client)
    operations = reconcile_manual_operations(client)
    recovered = reconcile_stale_executions(client)
    done = 0
    started = time.monotonic()
    from apps.itsm.services.external_jobs import poll_awaiting_job_templates, reconcile_tickets

    resumed = poll_awaiting_job_templates(client, deadline=started + 15)
    for topic in ("itsm.auto", "itsm.notify"):
        for batch in range(4):
            if batch and time.monotonic() - started >= 15:
                break
            try:
                jobs = client.acquire_jobs(topic)
            except FlowableError as exc:
                logger.warning(
                    "event=itsm_auto_acquire_failed topic=%s failed_stage=acquire_jobs error_type=%s status_code=%s",
                    topic,
                    type(exc).__name__,
                    exc.status,
                )
                break
            for job in jobs:
                from apps.itsm.services.external_jobs import process_job

                if process_job(client, job):
                    done += 1
            if len(jobs) < AUTO_ACQUIRE_BATCH_SIZE:
                break
    reconciled = reconcile_tickets(client)
    result = {"acquired": done, "resumed": resumed, "reconciled": reconciled, "starts": starts, "operations": operations, "stale_jobs": recovered}
    if done or resumed or reconciled or starts or operations or recovered:
        log = logger.info if done or resumed or starts or operations or recovered else logger.debug
        log(
            "event=itsm_auto_tick_summary acquired=%s resumed=%s reconciled=%s starts=%s operations=%s stale_jobs=%s",
            done,
            resumed,
            reconciled,
            starts,
            operations,
            recovered,
        )
    return result


@shared_task(ignore_result=True)
def trigger_notice_tick(log_id=None, ordinary=False):
    from apps.itsm.services.trigger_delivery import deliver_trigger_notice, drain_trigger_notices

    if log_id is None:
        drain_trigger_notices()
    else:
        deliver_trigger_notice(log_id, ordinary=ordinary)


@shared_task(ignore_result=True, soft_time_limit=180, time_limit=210)
def generate_ticket_export(task_id):
    from apps.itsm.services.ticket.export_jobs import generate

    generate(task_id)


@shared_task(ignore_result=True)
def knowledge_attachment_cleanup(object_names=None):
    from apps.itsm.services.knowledge_attachments import drain_attachment_cleanup

    drain_attachment_cleanup(object_names=object_names)


@shared_task(ignore_result=True)
def export_file_cleanup():
    from apps.itsm.services.ticket.export_jobs import purge_expired_files

    purge_expired_files()
