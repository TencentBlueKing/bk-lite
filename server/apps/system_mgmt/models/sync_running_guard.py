from django.db import models, transaction
from django.db.models import F
from django.db.models.expressions import BaseExpression

RUNNING_GUARD_SLOT = 0
RUNNING_GUARD_INSERT_PLACEHOLDER = -1


def running_guard_value(*, status, pk, running_status: str) -> int:
    if status == running_status:
        return RUNNING_GUARD_SLOT
    if pk:
        return int(pk)
    return RUNNING_GUARD_INSERT_PLACEHOLDER


class IntegerRunningGuardQuerySet(models.QuerySet):
    status_field = "status"
    guard_field = "running_guard"

    def update(self, **kwargs):
        if self.guard_field in kwargs and self.status_field not in kwargs:
            raise ValueError(f"{self.guard_field} 是派生保护字段，不能单独更新")
        if self.status_field in kwargs:
            value = kwargs[self.status_field]
            if isinstance(value, BaseExpression):
                raise ValueError(
                    f"{self.status_field} 表达式更新无法安全推导 {self.guard_field}，请使用 bulk_update 或逐条 save"
                )
            if value == self.model.running_status:
                kwargs[self.guard_field] = RUNNING_GUARD_SLOT
            else:
                kwargs[self.guard_field] = F("id")
        return super().update(**kwargs)

    def bulk_create(self, objs, *args, **kwargs):
        objs = list(objs)
        placeholder = RUNNING_GUARD_INSERT_PLACEHOLDER
        pending_finalize = []
        for obj in objs:
            if getattr(obj, self.status_field) == obj.running_status:
                setattr(obj, self.guard_field, RUNNING_GUARD_SLOT)
            elif obj.pk:
                setattr(obj, self.guard_field, obj.pk)
            else:
                setattr(obj, self.guard_field, placeholder)
                placeholder -= 1
                pending_finalize.append(obj)
        with transaction.atomic(using=self.db):
            created = super().bulk_create(objs, *args, **kwargs)
            to_fix = []
            for obj in pending_finalize:
                if obj.pk and getattr(obj, self.guard_field) != obj.pk:
                    setattr(obj, self.guard_field, obj.pk)
                    to_fix.append(obj)
            if to_fix:
                super().bulk_update(to_fix, [self.guard_field])
            return created

    def bulk_update(self, objs, fields, *args, **kwargs):
        objs = list(objs)
        fields = list(fields)
        if self.guard_field in fields and self.status_field not in fields:
            raise ValueError(f"{self.guard_field} 是派生保护字段，不能单独更新")
        if self.status_field in fields and self.guard_field not in fields:
            fields.append(self.guard_field)
        if self.status_field in fields:
            for obj in objs:
                setattr(
                    obj,
                    self.guard_field,
                    running_guard_value(status=getattr(obj, self.status_field), pk=obj.pk, running_status=obj.running_status),
                )
        return super().bulk_update(objs, fields, *args, **kwargs)


class IntegerRunningGuardMixin:
    running_status = "running"

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        persist_guard = update_fields is None or "status" in update_fields
        needs_finalize = False
        if persist_guard:
            if self.status == self.running_status:
                self.running_guard = RUNNING_GUARD_SLOT
            elif self.pk:
                self.running_guard = self.pk
            else:
                self.running_guard = RUNNING_GUARD_INSERT_PLACEHOLDER
                needs_finalize = True
            if update_fields is not None:
                kwargs["update_fields"] = set(update_fields) | {"running_guard"}
        if not needs_finalize:
            return super().save(*args, **kwargs)
        with transaction.atomic(using=kwargs.get("using")):
            result = super().save(*args, **kwargs)
            if self.running_guard != self.pk:
                self.running_guard = self.pk
                super().save(update_fields=["running_guard"])
            return result
