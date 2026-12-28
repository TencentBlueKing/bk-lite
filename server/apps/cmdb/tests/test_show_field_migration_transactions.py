"""展示字段备份表的 DDL 与数据迁移应遵守不同的事务边界。"""

from importlib import import_module

import pytest
from django.db import connection, migrations
from django.db.migrations.state import ProjectState


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("can_rollback_ddl", [False, True])
def test_show_field_backup_transactions(monkeypatch, can_rollback_ddl):
    name = "0061_showfield_created_by_model_unique"
    migration = import_module(f"apps.cmdb.migrations.{name}").Migration(name, "cmdb")
    migration.operations = [op for op in migration.operations if isinstance(op, migrations.RunPython)]
    monkeypatch.setattr(connection.features, "can_rollback_ddl", can_rollback_ddl)
    transactions = {}

    def observe(callback):
        def record(apps, editor):
            transactions[callback.__name__] = editor.connection.in_atomic_block

        return record

    for operation in migration.operations:
        monkeypatch.setattr(operation, "code", observe(operation.code))
        monkeypatch.setattr(operation, "reverse_code", observe(operation.reverse_code))

    for migrate in (migration.apply, migration.unapply):
        with connection.schema_editor(atomic=migration.atomic) as editor:
            migrate(ProjectState(), editor)

    assert transactions == {
        "create_backup_table": can_rollback_ddl,
        "merge_duplicate_show_fields": True,
        "restore_duplicate_show_fields": True,
        "drop_backup_table": can_rollback_ddl,
    }
