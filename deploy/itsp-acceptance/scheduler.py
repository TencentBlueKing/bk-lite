"""只在 Server 中运行。通过 Django ORM 读取调度状态，显式停写时限于七项托管任务。"""


def history():
    from django.db import connection
    from django.db.migrations.recorder import MigrationRecorder

    applied = {name for app, name in MigrationRecorder(connection).applied_migrations() if app == "itsm"}
    tables = sum(table.startswith("itsm_") for table in connection.introspection.table_names())
    if (applied or tables) and "0034_remove_chat_and_business_objects" not in applied:
        raise RuntimeError("pilot_history")
    return {"migrations": len(applied), "tables": tables}


def check_owned(rows, expected, owned):
    if len(rows) != 7 or {row.name: row.task for row in rows} != expected or not all(owned(row) for row in rows):
        raise RuntimeError("ownership")


def schedules(action):
    from django.db import transaction
    from django_celery_beat.models import PeriodicTask, PeriodicTasks

    tasks = PeriodicTask.objects.filter(task__startswith="apps.itsm.")
    if action in ("pause", "resume"):
        from apps.core.celery import _has_managed_identity, _refresh_managed_identity
        from apps.itsm.config import CELERY_BEAT_SCHEDULE

        expected = {name: rule["task"] for name, rule in CELERY_BEAT_SCHEDULE.items()}
        with transaction.atomic():
            rows = list(tasks.select_for_update().order_by("pk"))
            check_owned(rows, expected, _has_managed_identity)
            for row in rows:
                if row.enabled != (action == "resume"):
                    row.enabled = action == "resume"
                    _refresh_managed_identity(row)
                    row.save(update_fields=["enabled", "description", "last_run_at"])
            PeriodicTasks.update_changed()
    return dict(tasks.filter(enabled=True).values_list("name", "total_run_count"))


def workers(drain):
    import io
    import json

    from celery import current_app
    from django.core.management import call_command

    output = io.StringIO()
    call_command("celery_runtime_report", workers=True, strict=True, timeout=2, stdout=output)
    report = json.loads(output.getvalue())
    queues = ("state", "notification", "background")
    counts = report["runtime"]["queue_consumers"]
    ready = {q: report["broker"]["ready"][q] for q in queues}
    if any(counts[q] < 1 or not isinstance(ready[q], int) for q in queues):
        raise RuntimeError("consumer")
    if drain:
        inspector = current_app.control.inspect(timeout=2)
        for method in ("active", "reserved", "scheduled"):
            result = getattr(inspector, method)()
            if not result or result.keys() != report["runtime"]["workers"].keys():
                raise RuntimeError("incomplete")
            for entries in result.values():
                if any(task.get("request", task)["name"].startswith("apps.itsm.") for task in entries):
                    raise RuntimeError("inflight")
        if any(ready.values()):
            raise RuntimeError("backlog")
    return {"ready": ready, "consumers": {q: counts[q] for q in queues}}
