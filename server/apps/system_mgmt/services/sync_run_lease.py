"""用户目录和 IM 账号同步共用的运行锁、心跳写入与超时回收。"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from django.db import connection, transaction
from django.db.models import Model, TextChoices
from django.db.utils import OperationalError
from django.utils import timezone

from apps.core.logger import system_mgmt_logger as logger


def supports_row_locks() -> bool:
    return connection.features.has_select_for_update


def supports_skip_locked() -> bool:
    return connection.features.has_select_for_update_skip_locked


@dataclass(frozen=True)
class SyncRunLease:
    run_model: type[Model]
    owner_model: type[Model]
    owner_field: str
    statuses: type[TextChoices]
    timeout_seconds: Callable[[], int]
    expired_error: type[RuntimeError]
    expired_message: str
    stale_summary: str
    busy_log: str

    def lock_running(self, run_id: int):
        """调用方持有写入事务，已被回收的旧任务不得继续落库。"""
        runs = self.run_model.objects
        if supports_row_locks():
            run = runs.select_for_update().get(pk=run_id)
            if run.status != self.statuses.RUNNING:
                raise self.expired_error(self.expired_message)
            return run

        # 无行锁时，条件 UPDATE 在同一条语句中检查状态并获取写锁。
        if not runs.filter(pk=run_id, status=self.statuses.RUNNING).update(updated_at=timezone.now()):
            raise self.expired_error(self.expired_message)
        return runs.get(pk=run_id)

    def touch(self, run_id: int):
        run = self.lock_running(run_id)
        run.updated_at = timezone.now()
        run.save(update_fields=["updated_at"])
        return run

    def _expire(self, runs, now) -> int:
        return runs.update(status=self.statuses.FAILED, summary=self.stale_summary, finished_at=now, updated_at=now)

    def release_stale(self, owner: Model) -> int:
        scope = {self.owner_field: owner}
        runs = self.run_model.objects
        if not supports_row_locks():
            now = timezone.now()
            cutoff = now - timedelta(seconds=self.timeout_seconds())
            try:
                stale = runs.filter(**scope, status=self.statuses.RUNNING, updated_at__lt=cutoff)
                return self._expire(stale, now)
            except OperationalError as error:
                # 活跃写入持有数据库写锁时，放弃本次回收。
                if "locked" in str(error).lower() or "busy" in str(error).lower():
                    logger.info(self.busy_log, owner.id)
                    return 0
                raise

        with transaction.atomic():
            # 与落库阶段同序，先锁定来源或账号关联，再按最新心跳判断过期。
            options = {"skip_locked": True} if supports_skip_locked() else {}
            locked_owner = self.owner_model.objects.select_for_update(**options).filter(pk=owner.pk).first()
            if locked_owner is None:
                return 0
            now = timezone.now()
            cutoff = now - timedelta(seconds=self.timeout_seconds())
            stale = {"status": self.statuses.RUNNING, "updated_at__lt": cutoff}
            ids = list(runs.select_for_update().filter(**scope, **stale).values_list("id", flat=True))
            if not ids:
                return 0
            return self._expire(runs.filter(id__in=ids, **stale), now)
