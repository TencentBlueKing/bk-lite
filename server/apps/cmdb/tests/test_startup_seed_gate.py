"""启动种子门闩：新环境全量执行，同一内容再次启动跳过，更新只重跑变化的种子。"""

import json
import logging
from types import SimpleNamespace

import pytest
from django.core.management import call_command

from apps.cmdb.models.field_group import FieldGroup
from apps.cmdb.models.repair_state import CmdbRepairState
from apps.cmdb.services.instance_shape_repair import STAGE_ORGANIZATION, STAGE_SCALAR, defer_unique_rule
from apps.cmdb.services.startup_seed import (
    SEED_MODEL,
    SEED_OID,
    SEED_PORT,
    SEED_PROCESS,
    STAGE_COLLECT_TASK_TEAM,
    STAGE_FIELD_CONSTRAINTS,
    STAGE_FIELD_GROUPS,
    STAGE_MODEL_ORGANIZATION,
    mark_seed,
    mark_stage_complete,
    model_config_fingerprint,
    oid_fingerprint,
    port_catalog_fingerprint,
    process_catalog_fingerprint,
    repair_model_organization,
)
from apps.core.management.commands.batch_init import Command

pytestmark = pytest.mark.django_db

SEED_COMMANDS = {
    "model_init",
    "init_display_fields",
    "init_field_groups",
    "migrate_field_constraints",
    "update_collect_task_data",
    "init_oid",
    "init_port_fingerprint",
    "init_process_fingerprint",
}


class _Style:
    SUCCESS = staticmethod(lambda message: message)
    WARNING = staticmethod(lambda message: message)
    ERROR = staticmethod(lambda message: message)


def _command():
    command = Command()
    command.stdout = SimpleNamespace(write=lambda _message: None)
    command.style = _Style()
    return command


class _EmptyGraph:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def query_entity(self, *_args, **_kwargs):
        return [], 0


def _silence_runtime(monkeypatch, delays, *, ci_enabled=False):
    monkeypatch.setattr("apps.cmdb.graph.drivers.graph_client.GraphClient", lambda: _EmptyGraph())
    monkeypatch.setattr("apps.cmdb.tasks.display_field_backfill.disable_display_field_backfill_periodic_task", lambda: None)
    monkeypatch.setattr(
        "apps.cmdb.tasks.display_field_backfill.backfill_cmdb_display_fields.delay",
        lambda **kwargs: delays.append(("display", kwargs)),
    )
    monkeypatch.setattr(
        "apps.cmdb.tasks.instance_shape_repair.repair_cmdb_instance_shape.delay",
        lambda **kwargs: delays.append(("shape", kwargs)),
    )
    monkeypatch.setattr(
        "apps.cmdb.tasks.ci_context.ensure_ci_context_rebuild_periodic_task",
        lambda: SimpleNamespace(enabled=ci_enabled),
    )
    monkeypatch.setattr(
        "apps.cmdb.tasks.ci_context.rebuild_ci_context_runtime.delay",
        lambda **kwargs: delays.append(("ci", kwargs)),
    )
    monkeypatch.setattr(
        "apps.cmdb.tasks.uuid_migration.disable_uuid_migration_periodic_task",
        lambda: delays.append(("uuid", {})),
    )


def _run(monkeypatch, call_impl, *, ci_enabled=False):
    delays = []
    calls = []

    def _call(name, *args, **kwargs):
        calls.append((name, kwargs))
        return call_impl(name, kwargs)

    monkeypatch.setattr("apps.core.management.commands.batch_init.call_command", _call)
    _silence_runtime(monkeypatch, delays, ci_enabled=ci_enabled)
    _command()._init_cmdb()
    return calls, delays


_FIRST_DEPLOY_CALLS = [
    ("model_init", {"skip_seed_record": True}),
    ("init_display_fields", {"models_only": True}),
    ("init_field_groups", {"missing_only": True}),
    ("migrate_field_constraints", {}),
    ("update_collect_task_data", {}),
    ("init_oid", {}),
    ("init_port_fingerprint", {}),
    ("init_process_fingerprint", {}),
    ("reconcile_node_mgmt_sync", {}),
]


def _ok(_name, _kwargs):
    return 0


def test_catalog_fingerprints_are_stable_hex():
    first = (model_config_fingerprint(), oid_fingerprint(), port_catalog_fingerprint(), process_catalog_fingerprint())
    second = (model_config_fingerprint(), oid_fingerprint(), port_catalog_fingerprint(), process_catalog_fingerprint())
    assert first == second
    assert all(len(item) == 64 for item in first)


def test_fresh_environment_runs_seeds_and_records_completion(monkeypatch):
    calls, delays = _run(monkeypatch, _ok)

    names = [name for name, _kwargs in calls]
    assert names[:2] == ["model_init", "init_display_fields"]
    assert calls[0][1]["skip_seed_record"] is True
    assert calls[1][1]["models_only"] is True
    assert ("init_field_groups", {"missing_only": True}) in [(name, kwargs) for name, kwargs in calls]
    for command_name in SEED_COMMANDS:
        assert command_name in names
    assert names[-1] == "reconcile_node_mgmt_sync"
    assert CmdbRepairState.objects.get(stage=SEED_MODEL).fingerprint == model_config_fingerprint()
    assert CmdbRepairState.objects.get(stage=SEED_OID).fingerprint == oid_fingerprint()
    assert CmdbRepairState.objects.get(stage=SEED_PORT).fingerprint == port_catalog_fingerprint()
    assert CmdbRepairState.objects.get(stage=SEED_PROCESS).fingerprint == process_catalog_fingerprint()
    for stage in (STAGE_FIELD_GROUPS, STAGE_FIELD_CONSTRAINTS, STAGE_MODEL_ORGANIZATION, STAGE_COLLECT_TASK_TEAM):
        assert CmdbRepairState.objects.get(stage=stage).completed is True
    assert ("display", {"force": False}) in delays
    assert ("shape", {}) in delays


def test_same_content_second_start_skips_completed_work(monkeypatch):
    _run(monkeypatch, _ok)
    mark_stage_complete("display_backfill")
    mark_stage_complete(STAGE_ORGANIZATION)
    mark_stage_complete(STAGE_SCALAR)

    calls, delays = _run(monkeypatch, _ok)

    assert [name for name, _kwargs in calls] == ["reconcile_node_mgmt_sync"]
    assert delays == [("uuid", {})]


def test_model_init_failure_keeps_hash_empty_and_retries(monkeypatch):
    def _fail(name, _kwargs):
        if name == "model_init":
            raise RuntimeError("seed failed")
        return 0

    with pytest.raises(RuntimeError, match="seed failed"):
        _run(monkeypatch, _fail)
    assert CmdbRepairState.objects.filter(stage=SEED_MODEL).exists() is False

    calls, _delays = _run(monkeypatch, _ok)
    assert calls[0][0] == "model_init"
    assert CmdbRepairState.objects.get(stage=SEED_MODEL).completed is True


def test_display_definition_failure_does_not_record_model_hash(monkeypatch):
    def _display_fails(name, _kwargs):
        if name == "init_display_fields":
            return False
        return 0

    _run(monkeypatch, _display_fails)
    assert CmdbRepairState.objects.filter(stage=SEED_MODEL).exists() is False

    calls, _delays = _run(monkeypatch, _ok)
    assert calls[0][0] == "model_init"


def test_upgrade_reruns_only_changed_model_seed(monkeypatch):
    mark_seed(SEED_MODEL, "stale-model-hash")
    mark_seed(SEED_OID, oid_fingerprint())
    mark_seed(SEED_PORT, port_catalog_fingerprint())
    mark_seed(SEED_PROCESS, process_catalog_fingerprint())
    for stage in (STAGE_FIELD_GROUPS, STAGE_FIELD_CONSTRAINTS, STAGE_MODEL_ORGANIZATION, STAGE_COLLECT_TASK_TEAM):
        mark_stage_complete(stage)
    mark_stage_complete("display_backfill")
    CmdbRepairState.objects.create(stage=STAGE_ORGANIZATION, completed=True, cursor="")
    CmdbRepairState.objects.create(stage=STAGE_SCALAR, completed=True, cursor="")

    def _open_host_display(name, _kwargs):
        if name == "init_display_fields":
            from apps.cmdb.services.startup_seed import defer_display_model_backfill

            defer_display_model_backfill("host")
        return 0

    calls, delays = _run(monkeypatch, _open_host_display)

    assert [name for name, _kwargs in calls[:2]] == ["model_init", "init_display_fields"]
    assert "init_field_groups" not in [name for name, _kwargs in calls]
    assert "migrate_field_constraints" not in [name for name, _kwargs in calls]
    assert "update_collect_task_data" not in [name for name, _kwargs in calls]
    assert "init_oid" not in [name for name, _kwargs in calls]
    assert CmdbRepairState.objects.get(stage=SEED_MODEL).fingerprint == model_config_fingerprint()
    assert CmdbRepairState.objects.get(stage=STAGE_ORGANIZATION).completed is True
    assert CmdbRepairState.objects.get(stage=STAGE_SCALAR).completed is True
    assert CmdbRepairState.objects.get(stage="display_backfill").completed is True
    assert CmdbRepairState.objects.get(stage="display_backfill:host").completed is False
    assert CmdbRepairState.objects.filter(stage__startswith="unique_rule:").exists() is False
    assert ("ci", {}) not in delays
    assert ("shape", {}) not in delays
    assert ("display", {"force": False}) in delays


def test_upgrade_unique_rule_change_does_not_reopen_organization(monkeypatch):
    mark_seed(SEED_MODEL, "stale-model-hash")
    mark_seed(SEED_OID, oid_fingerprint())
    mark_seed(SEED_PORT, port_catalog_fingerprint())
    mark_seed(SEED_PROCESS, process_catalog_fingerprint())
    for stage in (
        STAGE_FIELD_GROUPS,
        STAGE_FIELD_CONSTRAINTS,
        STAGE_MODEL_ORGANIZATION,
        STAGE_COLLECT_TASK_TEAM,
        "display_backfill",
        STAGE_ORGANIZATION,
        STAGE_SCALAR,
    ):
        mark_stage_complete(stage)

    def _change_rule(name, _kwargs):
        if name == "model_init":
            defer_unique_rule("host", (("ip_addr",),))
        return 0

    _calls, delays = _run(monkeypatch, _change_rule)

    assert CmdbRepairState.objects.get(stage=STAGE_ORGANIZATION).completed is True
    assert CmdbRepairState.objects.get(stage="unique_rule:host").completed is False
    assert ("shape", {}) in delays


def test_constraint_errors_stay_incomplete(monkeypatch):
    def _errors(name, _kwargs):
        if name == "migrate_field_constraints":
            return 2
        return 0

    _run(monkeypatch, _errors)
    assert CmdbRepairState.objects.filter(stage=STAGE_FIELD_CONSTRAINTS).exists() is False

    calls, _delays = _run(monkeypatch, _ok)
    assert "migrate_field_constraints" in [name for name, _kwargs in calls]


def test_missing_only_field_groups_keep_existing_order(monkeypatch):
    group = FieldGroup.objects.create(model_id="host", group_name="网络", order=5, attr_orders=["b", "a"], created_by="system")

    class _Graph:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def query_entity(self, *_args, **_kwargs):
            attrs = [
                {"attr_id": "a", "attr_group": "网络"},
                {"attr_id": "b", "attr_group": "网络"},
                {"attr_id": "c", "attr_group": "网络"},
            ]
            return [{"_id": 1, "model_id": "host", "model_name": "主机", "attrs": json.dumps(attrs)}], 1

    monkeypatch.setattr("apps.cmdb.management.commands.init_field_groups.GraphClient", lambda: _Graph())
    assert call_command("init_field_groups", missing_only=True) is None
    group.refresh_from_db()
    assert group.order == 5
    assert group.attr_orders == ["b", "a", "c"]


def test_model_organization_failure_returns_false(monkeypatch, caplog):
    secret = "graph-password-sentinel"

    class _Graph:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def query_entity(self, *_args, **_kwargs):
            raise RuntimeError(secret)

    monkeypatch.setattr("apps.cmdb.graph.drivers.graph_client.GraphClient", lambda: _Graph())
    with caplog.at_level(logging.WARNING, logger="cmdb"):
        assert repair_model_organization() is False

    records = [record for record in caplog.records if record.getMessage().startswith("event=model_organization_repair_failed")]
    assert len(records) == 1
    assert records[0].getMessage() == "event=model_organization_repair_failed failed_stage=repair error_type=RuntimeError"
    formatted = logging.Formatter().format(records[0])
    assert secret not in records[0].getMessage()
    assert secret not in formatted
    assert records[0].exc_info[0].__name__ == "SafeLogException"


def test_mark_seed_twice_keeps_one_row():
    mark_seed(SEED_MODEL, "one")
    mark_seed(SEED_MODEL, "two")
    rows = CmdbRepairState.objects.filter(stage=SEED_MODEL)
    assert rows.count() == 1
    assert rows.get().fingerprint == "two"


def test_collect_failure_does_not_mark_stage(monkeypatch):
    def _fail(name, _kwargs):
        if name == "update_collect_task_data":
            raise RuntimeError("collect failed")
        return 0

    with pytest.raises(RuntimeError, match="collect failed"):
        _run(monkeypatch, _fail)

    assert CmdbRepairState.objects.filter(stage=STAGE_COLLECT_TASK_TEAM).exists() is False


def test_manual_model_init_records_hash_after_display(monkeypatch):
    from django.core.management.base import CommandError

    class _Migrator:
        model_config = {}

        def main(self):
            return {"ok": True}

    monkeypatch.setattr("apps.cmdb.management.commands.model_init.ModelMigrate", lambda **_kwargs: _Migrator())
    monkeypatch.setattr("apps.cmdb.management.commands.model_init.ModelManage._apply_model_config_post_import_extras", lambda *_args, **_kwargs: None)

    class _Display:
        def initialize_all(self, **_kwargs):
            return {"success": True}

    monkeypatch.setattr("apps.cmdb.display_field.initializer.DisplayFieldInitializer", _Display)
    assert call_command("model_init") is None
    assert CmdbRepairState.objects.get(stage=SEED_MODEL).fingerprint == model_config_fingerprint()

    CmdbRepairState.objects.filter(stage=SEED_MODEL).delete()

    class _FailedDisplay:
        def initialize_all(self, **_kwargs):
            return {"success": False}

    monkeypatch.setattr("apps.cmdb.display_field.initializer.DisplayFieldInitializer", _FailedDisplay)
    with pytest.raises(CommandError, match="展示字段定义未完成"):
        call_command("model_init")
    assert CmdbRepairState.objects.filter(stage=SEED_MODEL).exists() is False


def test_fingerprint_dry_run_does_not_record_hash(monkeypatch):
    monkeypatch.setattr(
        "apps.cmdb.management.commands.init_port_fingerprint.sync_builtin_port_fingerprints",
        lambda **_kwargs: {"created": 0, "unchanged": 0, "skipped_user": 0},
    )
    call_command("init_port_fingerprint", dry_run=True)
    assert CmdbRepairState.objects.filter(stage=SEED_PORT).exists() is False

    call_command("init_port_fingerprint", dry_run=False)
    assert CmdbRepairState.objects.get(stage=SEED_PORT).fingerprint == port_catalog_fingerprint()


def _finish_instance_stages():
    """运行期任务做完后，实例阶段才算完成。启动本身不写这些完成标记。"""
    mark_stage_complete("display_backfill")
    mark_stage_complete(STAGE_ORGANIZATION)
    mark_stage_complete(STAGE_SCALAR)


def test_scenario_first_deploy_then_update(monkeypatch):
    """空库首次部署走全量；同一环境之后更新只重跑变化的种子。"""
    calls, delays = _run(monkeypatch, _ok, ci_enabled=True)

    assert calls == _FIRST_DEPLOY_CALLS
    assert CmdbRepairState.objects.get(stage=SEED_MODEL).fingerprint == model_config_fingerprint()
    assert CmdbRepairState.objects.get(stage=SEED_OID).fingerprint == oid_fingerprint()
    assert CmdbRepairState.objects.get(stage=SEED_PORT).fingerprint == port_catalog_fingerprint()
    assert CmdbRepairState.objects.get(stage=SEED_PROCESS).fingerprint == process_catalog_fingerprint()
    for stage in (STAGE_FIELD_GROUPS, STAGE_FIELD_CONSTRAINTS, STAGE_MODEL_ORGANIZATION, STAGE_COLLECT_TASK_TEAM):
        assert CmdbRepairState.objects.get(stage=stage).completed is True
    assert CmdbRepairState.objects.filter(stage=STAGE_ORGANIZATION).exists() is False
    assert CmdbRepairState.objects.filter(stage="display_backfill").exists() is False
    assert CmdbRepairState.objects.filter(stage__startswith="unique_rule:").exists() is False
    assert ("display", {"force": False}) in delays
    assert ("shape", {}) in delays
    assert ("ci", {}) in delays
    assert ("uuid", {}) in delays

    _finish_instance_stages()
    calls, delays = _run(monkeypatch, _ok, ci_enabled=False)
    assert calls == [("reconcile_node_mgmt_sync", {})]
    assert delays == [("uuid", {})]

    mark_seed(SEED_MODEL, "stale-model-hash")

    def _open_host_display(name, _kwargs):
        if name == "init_display_fields":
            from apps.cmdb.services.startup_seed import defer_display_model_backfill

            defer_display_model_backfill("host")
        return 0

    calls, delays = _run(monkeypatch, _open_host_display, ci_enabled=False)
    assert calls == [
        ("model_init", {"skip_seed_record": True}),
        ("init_display_fields", {"models_only": True}),
        ("reconcile_node_mgmt_sync", {}),
    ]
    assert CmdbRepairState.objects.get(stage=SEED_MODEL).fingerprint == model_config_fingerprint()
    assert CmdbRepairState.objects.get(stage=STAGE_FIELD_GROUPS).completed is True
    assert CmdbRepairState.objects.get(stage=STAGE_FIELD_CONSTRAINTS).completed is True
    assert CmdbRepairState.objects.get(stage=STAGE_MODEL_ORGANIZATION).completed is True
    assert CmdbRepairState.objects.get(stage=STAGE_COLLECT_TASK_TEAM).completed is True
    assert CmdbRepairState.objects.get(stage=STAGE_ORGANIZATION).completed is True
    assert CmdbRepairState.objects.get(stage=STAGE_SCALAR).completed is True
    assert CmdbRepairState.objects.get(stage="display_backfill").completed is True
    assert CmdbRepairState.objects.get(stage="display_backfill:host").completed is False
    assert CmdbRepairState.objects.filter(stage__startswith="unique_rule:").exists() is False
    assert ("display", {"force": False}) in delays
    assert ("shape", {}) not in delays
    assert ("ci", {}) not in delays

    mark_stage_complete("display_backfill:host")
    mark_seed(SEED_OID, "stale-oid-hash")
    calls, delays = _run(monkeypatch, _ok, ci_enabled=False)
    assert calls == [("init_oid", {}), ("reconcile_node_mgmt_sync", {})]
    assert delays == [("uuid", {})]
    assert CmdbRepairState.objects.get(stage=SEED_OID).fingerprint == oid_fingerprint()
    assert CmdbRepairState.objects.get(stage=SEED_MODEL).fingerprint == model_config_fingerprint()


def test_scenario_legacy_upgrade_runs_once_and_keeps_group_order(monkeypatch):
    """老环境没有修复记录时按首次门闩跑一遍，已有分组顺序不被改写。"""
    group = FieldGroup.objects.create(model_id="host", group_name="网络", order=5, attr_orders=["b", "a"], created_by="system")

    class _Graph:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def query_entity(self, *_args, **_kwargs):
            attrs = [
                {"attr_id": "a", "attr_group": "网络"},
                {"attr_id": "b", "attr_group": "网络"},
                {"attr_id": "c", "attr_group": "网络"},
            ]
            return [{"_id": 1, "model_id": "host", "model_name": "主机", "attrs": json.dumps(attrs)}], 1

    monkeypatch.setattr("apps.cmdb.management.commands.init_field_groups.GraphClient", lambda: _Graph())
    assert call_command("init_field_groups", missing_only=True) is None
    group.refresh_from_db()
    assert group.order == 5
    assert group.attr_orders == ["b", "a", "c"]
    assert CmdbRepairState.objects.filter(stage=STAGE_FIELD_GROUPS).exists() is False

    calls, delays = _run(monkeypatch, _ok, ci_enabled=True)
    assert calls == _FIRST_DEPLOY_CALLS
    assert CmdbRepairState.objects.get(stage=STAGE_FIELD_GROUPS).completed is True
    assert ("display", {"force": False}) in delays
    assert ("shape", {}) in delays

    _finish_instance_stages()
    calls, delays = _run(monkeypatch, _ok, ci_enabled=False)
    assert calls == [("reconcile_node_mgmt_sync", {})]
    assert delays == [("uuid", {})]
    group.refresh_from_db()
    assert group.order == 5
    assert group.attr_orders == ["b", "a", "c"]
