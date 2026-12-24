import pydantic.root_model  # noqa

"""apps/core/management/commands/batch_init.py 的真实行为测试。

被测对象是初始化编排命令 Command。它的核心逻辑是“按 app 分发到对应的
call_command 序列 + 错误处理策略（默认失败即中断，启用 continue_on_error
后继续执行并汇总失败）”。
"""

from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.core.management.base import CommandError

import apps.core.management.commands.batch_init as bi
from apps.core.logger import SafeLogException

pytestmark = pytest.mark.unit
_verify_critical_schema = bi.Command._verify_critical_schema
_any_admin_username_exists = bi.Command._any_admin_username_exists


class _Style:
    SUCCESS = staticmethod(lambda m: m)
    WARNING = staticmethod(lambda m: f"WARN:{m}")
    ERROR = staticmethod(lambda m: f"ERR:{m}")


def _make_command():
    cmd = bi.Command()
    cmd.stdout = SimpleNamespace(messages=[], write=lambda m: cmd.stdout.messages.append(m))
    cmd.style = _Style()
    return cmd


@pytest.fixture
def calls(monkeypatch):
    recorded = []

    def fake_call_command(name, *args, **kwargs):
        recorded.append((name, args, kwargs))

    monkeypatch.setattr(bi, "call_command", fake_call_command)
    monkeypatch.setattr(
        bi,
        "preload_language_cache",
        lambda *a, **k: {"loaded": [1], "skipped": [], "failed": []},
    )
    return recorded


@pytest.fixture(autouse=True)
def _stub_cmdb_seed_gate(monkeypatch):
    monkeypatch.setattr("apps.cmdb.services.startup_seed.seed_is_current", lambda *_args, **_kwargs: False)
    monkeypatch.setattr("apps.cmdb.services.startup_seed.stage_completed", lambda *_args, **_kwargs: False)
    monkeypatch.setattr("apps.cmdb.services.startup_seed.mark_seed", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("apps.cmdb.services.startup_seed.mark_stage_complete", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("apps.cmdb.services.startup_seed.repair_model_organization", lambda: True)
    monkeypatch.setattr("apps.cmdb.services.startup_seed.model_config_fingerprint", lambda: "model")
    monkeypatch.setattr("apps.cmdb.services.startup_seed.oid_fingerprint", lambda: "oid")
    monkeypatch.setattr("apps.cmdb.services.startup_seed.port_catalog_fingerprint", lambda: "port")
    monkeypatch.setattr("apps.cmdb.services.startup_seed.process_catalog_fingerprint", lambda: "process")
    monkeypatch.setattr("apps.cmdb.tasks.display_field_backfill.display_backfill_pending", lambda: False)
    monkeypatch.setattr("apps.cmdb.services.instance_shape_repair.instance_shape_repair_pending", lambda: False)
    monkeypatch.setattr(
        "apps.cmdb.tasks.ci_context.ensure_ci_context_rebuild_periodic_task",
        lambda: SimpleNamespace(enabled=False),
    )
    monkeypatch.setattr("apps.cmdb.tasks.uuid_migration.disable_uuid_migration_periodic_task", lambda: None)


@pytest.fixture(autouse=True)
def _stub_critical_schema_gate(monkeypatch):
    monkeypatch.setattr(bi.Command, "_verify_critical_schema", lambda self: None)
    monkeypatch.setattr(bi.Command, "_any_admin_username_exists", lambda _self: False)
    monkeypatch.setattr(bi.Command, "_create_admin_runtime_user", staticmethod(lambda: None))
    monkeypatch.setattr(bi.transaction, "atomic", nullcontext)
    monkeypatch.setenv("BK_INIT_ADMIN_PASSWORD", "Managed-Secret-1!")
    monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD_FILE", raising=False)
    monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD_MIGRATE_EXISTING", raising=False)


def test_opspilot_init_seeds_workbench_skill_templates(calls):
    _make_command()._init_opspilot()
    names = [name for name, _args, _kwargs in calls]
    assert "init_llm" not in names
    assert names[:3] == ["init_skill_templates", "parse_tools_yml", "retire_kubernetes_data_collection"]
    assert names[3] == "init_opspilot_credential_types"
    assert "init_opspilot_builtin_openapi_token" in names
    assert "init_chatflow" not in names


def test_opspilot_credential_type_command_error_does_not_escape(monkeypatch):
    names = []

    def fake_call_command(name, *args, **kwargs):
        names.append(name)
        if name == "init_opspilot_credential_types":
            raise CommandError("credential type seed failed")

    monkeypatch.setattr(bi, "call_command", fake_call_command)
    cmd = _make_command()
    cmd._init_opspilot()

    assert names[:3] == ["init_skill_templates", "parse_tools_yml", "retire_kubernetes_data_collection"]
    assert "init_opspilot_credential_types" in names
    assert "init_skill_packages" in names
    assert "init_opspilot_builtin_openapi_token" in names
    warnings = [message for message in cmd.stdout.messages if str(message).startswith("WARN:")]
    assert len(warnings) == 1
    assert "CommandError" in warnings[0]
    assert "credential type seed failed" in warnings[0]


def test_opspilot_credential_types_are_not_called_without_opspilot(calls):
    _make_command().handle(apps="log", continue_on_error=False)
    names = [name for name, _args, _kwargs in calls]
    assert "log_init" in names
    assert "init_opspilot_credential_types" not in names


class TestHandleDispatch:
    @pytest.mark.parametrize("selection", ["", "itsm"])
    @pytest.mark.parametrize("installed", [False, True])
    def test_itsm_only_runs_when_django_installed_it(self, calls, monkeypatch, selection, installed):
        original = bi.django_apps.is_installed
        monkeypatch.setattr(bi.django_apps, "is_installed", lambda app: installed if app == "apps.itsm" else original(app))
        cmd = _make_command()
        cmd.handle(apps=selection, continue_on_error=False)
        seeds = [name for name, _, _ in calls if name in ("init_itsm", "init_itsm_itil")]
        assert seeds == (["init_itsm", "init_itsm_itil"] if installed else [])

    def test_critical_schema_is_verified_before_preload_and_dispatch(self, monkeypatch):
        events = []
        monkeypatch.setattr(bi.Command, "_verify_critical_schema", lambda self: events.append("schema"))
        monkeypatch.setattr(
            bi,
            "preload_language_cache",
            lambda: events.append("preload") or {"loaded": [], "skipped": [], "failed": []},
        )
        monkeypatch.setattr(bi, "call_command", lambda name, *args, **kwargs: events.append(name))

        _make_command().handle(apps="node_mgmt", continue_on_error=False)

        assert events == ["schema", "preload", "node_init"]

    def test_critical_schema_failure_is_always_a_hard_gate(self, monkeypatch):
        calls = []

        def fail_schema():
            calls.append("schema")
            raise RuntimeError("permission version table missing")

        cmd = _make_command()
        monkeypatch.setattr(cmd, "_verify_critical_schema", fail_schema)
        monkeypatch.setattr(bi, "preload_language_cache", lambda: calls.append("preload"))
        monkeypatch.setattr(bi, "call_command", lambda *args, **kwargs: calls.append("dispatch"))

        with pytest.raises(RuntimeError, match="permission version table missing"):
            cmd.handle(apps="node_mgmt", continue_on_error=True)

        assert calls == ["schema"]

    def test_critical_schema_check_queries_permission_version_table(self, monkeypatch):
        calls = []
        queryset = SimpleNamespace(first=lambda: calls.append("first"))
        manager = SimpleNamespace(values_list=lambda *args, **kwargs: calls.append(("values_list", args, kwargs)) or queryset)
        model = SimpleNamespace(objects=manager)
        monkeypatch.setattr(bi.django_apps, "get_model", lambda *args: calls.append(("get_model", args)) or model)

        _verify_critical_schema()

        assert calls == [
            ("get_model", ("system_mgmt", "UserPermissionVersion")),
            ("values_list", ("id",), {"flat": True}),
            "first",
        ]

    def test_single_known_app_runs_its_command_sequence(self, calls):
        cmd = _make_command()
        cmd.handle(apps="node_mgmt", continue_on_error=False)
        names = [c[0] for c in calls]
        assert names == ["node_init"]

    def test_monitor_app_runs_plugin_init(self, calls):
        cmd = _make_command()
        cmd.handle(apps="monitor", continue_on_error=False)
        assert [c[0] for c in calls] == ["plugin_init", "init_default_policy_groups"]

    def test_patch_mgmt_migrates_settings_before_initializing_builtin_sources(self, calls):
        cmd = _make_command()

        cmd.handle(apps="patch_mgmt", continue_on_error=False)

        assert [c[0] for c in calls] == ["migrate_patch_settings_split", "init_patch_sources"]

    def test_multiple_apps_dispatched_in_order(self, calls):
        cmd = _make_command()
        cmd.handle(apps="log,mlops", continue_on_error=False)
        assert [c[0] for c in calls] == [
            "log_init",
            "init_algorithm_config",
            "init_builtin_timeseries",
            "init_builtin_log_clustering",
        ]

    def test_console_mgmt_dispatches_to_noop_init(self, calls):
        cmd = _make_command()
        cmd.handle(apps="console_mgmt", continue_on_error=False)
        assert calls == []
        assert any("控制台管理资源初始化" in m for m in cmd.stdout.messages)
        assert not any("未知模块" in m for m in cmd.stdout.messages)

    def test_unknown_app_emits_warning_and_no_command(self, calls):
        cmd = _make_command()
        cmd.handle(apps="does_not_exist", continue_on_error=False)
        assert calls == []
        assert any("WARN:" in m and "未知模块" in m for m in cmd.stdout.messages)

    def test_empty_apps_uses_full_default_list(self, calls):
        cmd = _make_command()
        cmd.handle(apps="", continue_on_error=False)
        names = [c[0] for c in calls]
        assert "init_realm_resource" in names
        assert "model_init" in names
        assert "plugin_init" in names
        assert "node_init" in names
        assert "log_init" in names
        assert names.index("init_realm_resource") < names.index("migrate_patch_settings_split")

    def test_cmdb_reconciles_node_sync_as_last_init_step(self, calls):
        cmd = _make_command()

        cmd.handle(apps="cmdb", continue_on_error=False)

        assert [call[0] for call in calls][-1] == "reconcile_node_mgmt_sync"

    def test_fresh_system_mgmt_without_managed_secret_uses_default_password(self, calls, monkeypatch):
        monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD", raising=False)
        monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD_FILE", raising=False)
        monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD_MIGRATE_EXISTING", raising=False)

        _make_command().handle(apps="system_mgmt", continue_on_error=False)

        create_user = [call for call in calls if call[0] == "create_user"]
        assert create_user[0][1] == ("admin", "password")
        assert create_user[0][2]["update_existing_password"] is False

    def test_fresh_system_mgmt_uses_explicit_managed_secret(self, calls):
        _make_command().handle(apps="system_mgmt", continue_on_error=False)

        create_user = [call for call in calls if call[0] == "create_user"]
        assert create_user[0][1] == ("admin", "Managed-Secret-1!")
        assert create_user[0][2]["update_existing_password"] is False
        assert "temporary_password" not in create_user[0][2]

    def test_system_mgmt_secret_file_can_migrate_existing_admin(self, calls, monkeypatch, tmp_path):
        monkeypatch.setattr(bi.Command, "_any_admin_username_exists", lambda _self: True)
        password_file = tmp_path / "admin-password"
        password_file.write_text("Generated-Secret-1!\n", encoding="utf-8")
        monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD", raising=False)
        monkeypatch.setenv("BK_INIT_ADMIN_PASSWORD_FILE", str(password_file))
        monkeypatch.setenv("BK_INIT_ADMIN_PASSWORD_MIGRATE_EXISTING", "true")

        _make_command().handle(apps="system_mgmt", continue_on_error=False)

        create_user = [c for c in calls if c[0] == "create_user"]
        assert create_user[0][1] == ("admin", "Generated-Secret-1!")
        assert "temporary_password" not in create_user[0][2]
        assert create_user[0][2]["update_existing_password"] is True

    def test_existing_admin_without_migration_skips_password_bootstrap(self, calls, monkeypatch, tmp_path):
        monkeypatch.setattr(bi.Command, "_any_admin_username_exists", lambda _self: True)
        monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD", raising=False)
        monkeypatch.setenv("BK_INIT_ADMIN_PASSWORD_FILE", str(tmp_path / "missing-secret"))
        monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD_MIGRATE_EXISTING", raising=False)

        _make_command().handle(apps="system_mgmt", continue_on_error=False)

        assert not [call for call in calls if call[0] == "create_user"]

    def test_existing_admin_without_migration_still_ensures_runtime_user(self, calls, monkeypatch, tmp_path):
        monkeypatch.setattr(bi.Command, "_any_admin_username_exists", lambda _self: True)
        ensured = []
        monkeypatch.setattr(bi.Command, "_create_admin_runtime_user", staticmethod(lambda: ensured.append(True)))
        monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD", raising=False)
        monkeypatch.setenv("BK_INIT_ADMIN_PASSWORD_FILE", str(tmp_path / "missing-secret"))
        monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD_MIGRATE_EXISTING", raising=False)

        _make_command().handle(apps="system_mgmt", continue_on_error=False)

        assert not [call for call in calls if call[0] == "create_user"]
        assert ensured == [True]

    def test_fresh_system_mgmt_ensures_runtime_user_after_create_user(self, calls, monkeypatch):
        ensured = []
        monkeypatch.setattr(bi.Command, "_create_admin_runtime_user", staticmethod(lambda: ensured.append(True)))

        _make_command().handle(apps="system_mgmt", continue_on_error=False)

        assert [call for call in calls if call[0] == "create_user"]
        assert ensured == [True]

    def test_runtime_user_ensure_runs_outside_admin_bootstrap_transaction(self, monkeypatch):
        inside = {"atomic": False, "create_inside_atomic": None}

        class FakeAtomic:
            def __enter__(self):
                inside["atomic"] = True
                return self

            def __exit__(self, *args):
                inside["atomic"] = False
                return False

        monkeypatch.setattr(bi.transaction, "atomic", lambda: FakeAtomic())
        monkeypatch.setattr(bi.Command, "_any_admin_username_exists", lambda self: True)
        monkeypatch.setattr(
            bi.Command,
            "_create_admin_runtime_user",
            staticmethod(lambda: inside.__setitem__("create_inside_atomic", inside["atomic"])),
        )

        _make_command()._bootstrap_admin()

        assert inside["create_inside_atomic"] is False

    def test_any_domain_admin_preserves_legacy_noop_without_secret(self, calls, monkeypatch, tmp_path):
        monkeypatch.setattr(bi.Command, "_any_admin_username_exists", lambda _self: True)
        monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD", raising=False)
        monkeypatch.setenv("BK_INIT_ADMIN_PASSWORD_FILE", str(tmp_path / "missing-secret"))

        _make_command().handle(apps="system_mgmt", continue_on_error=False)

        assert not [call for call in calls if call[0] == "create_user"]

    @pytest.mark.parametrize(("pks", "expected"), [([7], True), ([], False)])
    def test_admin_existence_check_locks_legacy_cross_domain_scope_without_limit(self, monkeypatch, pks, expected):
        calls = []

        def forbidden_exists():
            raise AssertionError("exists() 带 LIMIT 1，达梦不支持 FOR UPDATE 与 LIMIT 同用")

        queryset = SimpleNamespace(exists=forbidden_exists)
        queryset.values_list = lambda *fields, **kwargs: calls.append(("values_list", fields, kwargs)) or pks
        manager = SimpleNamespace(filter=lambda **kwargs: calls.append(("filter", kwargs)) or queryset)
        manager.select_for_update = lambda: calls.append("select_for_update") or manager
        model = SimpleNamespace(objects=manager)
        monkeypatch.setattr(bi.django_apps, "get_model", lambda *args: calls.append(("get_model", args)) or model)

        assert _any_admin_username_exists() is expected
        assert calls == [
            ("get_model", ("system_mgmt", "User")),
            "select_for_update",
            ("filter", {"username": "admin"}),
            ("values_list", ("pk",), {"flat": True}),
        ]

    def test_system_mgmt_runs_opspilot_legacy_menu_cleanup_before_realm_resource(self, calls):
        cmd = _make_command()
        cmd.handle(apps="system_mgmt", continue_on_error=False)
        names = [c[0] for c in calls]
        assert names.index("cleanup_opspilot_legacy_knowledge_menus") < names.index("init_realm_resource")


class TestErrorHandlingPolicy:
    @pytest.mark.parametrize("failed_command", ["init_itsm", "init_itsm_itil"])
    def test_itsm_seed_failure_is_safe_and_retryable(self, calls, monkeypatch, caplog, failed_command):
        import logging

        secret = "seed-secret-must-not-leak"
        error = RuntimeError(secret)
        attempted = []

        def invoke(command):
            attempted.append(command)
            if command == failed_command and attempted.count(command) == 1:
                raise error

        monkeypatch.setattr(bi, "call_command", invoke)
        monkeypatch.setattr(bi.django_apps, "is_installed", lambda app: app == "apps.itsm")
        caplog.set_level(logging.WARNING, logger="app")
        cmd = _make_command()
        cmd.handle(apps="itsm,node_mgmt", continue_on_error=False)
        assert attempted[-1] == "node_init"
        assert any(failed_command in line and "RuntimeError" in line for line in cmd.stdout.messages)
        assert all(secret not in line for line in cmd.stdout.messages)
        (record,) = [record for record in caplog.records if record.name == "app" and record.exc_info]
        assert record.msg == "event=itsm_seed_failed failed_stage=%s error_type=%s"
        assert record.args == (failed_command, "RuntimeError")
        assert record.getMessage() == f"event=itsm_seed_failed failed_stage={failed_command} error_type=RuntimeError"
        assert record.exc_info[0] is SafeLogException and record.exc_info[2] is error.__traceback__
        formatted = logging.Formatter().format(record)
        assert formatted.count("Traceback (most recent call last)") == 1
        assert secret not in formatted and secret not in caplog.text
        cmd.handle(apps="itsm", continue_on_error=False)
        assert attempted[-2:] == ["init_itsm", "init_itsm_itil"]

    def test_notification_tag_init_failure_warns_and_does_not_block_startup(self, monkeypatch, caplog):
        import logging

        calls = []
        secret = "Managed-Secret-1!"
        raised = {}

        def fake_call_command(name, *args, **kwargs):
            calls.append(name)
            if name == "init_notification_tags":
                error = RuntimeError(f"tag seed failed {secret}")
                raised["error"] = error
                raise error

        monkeypatch.setattr(bi, "call_command", fake_call_command)
        monkeypatch.setattr(
            bi,
            "preload_language_cache",
            lambda *args, **kwargs: {"loaded": [], "skipped": [], "failed": []},
        )
        monkeypatch.setattr(bi.Command, "_init_cmdb", lambda self: calls.append("cmdb"))
        caplog.set_level(logging.WARNING, logger="app")
        cmd = _make_command()

        cmd.handle(apps="system_mgmt,cmdb", continue_on_error=False)

        assert calls[-2:] == ["init_notification_tags", "cmdb"]
        assert not any(message.startswith("ERR:初始化 system_mgmt") for message in cmd.stdout.messages)
        assert any("WARN:通知渠道标签初始化跳过（RuntimeError），可运行 init_notification_tags 重试" in message for message in cmd.stdout.messages)
        assert all(secret not in message for message in cmd.stdout.messages)
        records = [record for record in caplog.records if record.name == "app" and getattr(record, "exc_info", None)]
        assert len(records) == 1
        record = records[0]
        assert record.msg == "event=notification_tag_init_failed failed_stage=init_notification_tags error_type=%s"
        assert record.args == ("RuntimeError",)
        assert record.exc_info[0] is SafeLogException
        assert record.exc_info[2] is raised["error"].__traceback__
        rendered = record.getMessage()
        formatted = logging.Formatter().format(record)
        assert rendered == "event=notification_tag_init_failed failed_stage=init_notification_tags error_type=RuntimeError"
        assert formatted.count("Traceback (most recent call last)") == 1
        assert secret not in rendered
        assert secret not in formatted
        assert secret not in caplog.text

    def test_admin_runtime_user_failure_warns_and_does_not_block_startup(self, monkeypatch, caplog):
        import logging

        calls = []
        secret = "runtime-user-init-secret"
        raised = {}

        def fake_call_command(name, *args, **kwargs):
            calls.append(name)

        def boom():
            error = RuntimeError(f"runtime user failed {secret}")
            raised["error"] = error
            raise error

        monkeypatch.setattr(bi, "call_command", fake_call_command)
        monkeypatch.setattr(
            bi,
            "preload_language_cache",
            lambda *args, **kwargs: {"loaded": [], "skipped": [], "failed": []},
        )
        monkeypatch.setattr(bi.Command, "_create_admin_runtime_user", staticmethod(boom))
        monkeypatch.setattr(bi.Command, "_init_cmdb", lambda self: calls.append("cmdb"))
        caplog.set_level(logging.WARNING, logger="app")
        cmd = _make_command()

        cmd.handle(apps="system_mgmt,cmdb", continue_on_error=False)

        assert "create_user" in calls
        assert calls[-1] == "cmdb"
        assert not any(message.startswith("ERR:初始化 system_mgmt") for message in cmd.stdout.messages)
        assert any("WARN:默认域 admin 运行时账号初始化跳过（RuntimeError），首次登录后仍可自动补齐" in message for message in cmd.stdout.messages)
        assert all(secret not in message for message in cmd.stdout.messages)
        records = [record for record in caplog.records if record.name == "app" and getattr(record, "exc_info", None)]
        assert len(records) == 1
        record = records[0]
        assert record.msg == "event=admin_runtime_user_init_failed failed_stage=ensure_admin_runtime_user error_type=%s"
        assert record.args == ("RuntimeError",)
        assert record.exc_info[0] is SafeLogException
        assert record.exc_info[2] is raised["error"].__traceback__
        rendered = record.getMessage()
        formatted = logging.Formatter().format(record)
        assert rendered == "event=admin_runtime_user_init_failed failed_stage=ensure_admin_runtime_user error_type=RuntimeError"
        assert formatted.count("Traceback (most recent call last)") == 1
        assert secret not in rendered
        assert secret not in formatted
        assert secret not in caplog.text

    def test_default_policy_group_init_failure_warns_and_continues(self, monkeypatch, caplog):
        import logging

        calls = []
        secret = "policy-group-init-secret"
        raised = {}

        def fake_call_command(name, *args, **kwargs):
            calls.append(name)
            if name == "init_default_policy_groups":
                error = RuntimeError(f"default groups failed {secret}")
                raised["error"] = error
                raise error

        monkeypatch.setattr(bi, "call_command", fake_call_command)
        monkeypatch.setattr(
            bi,
            "preload_language_cache",
            lambda *args, **kwargs: {"loaded": [], "skipped": [], "failed": []},
        )
        caplog.set_level(logging.WARNING, logger="app")
        cmd = _make_command()

        cmd.handle(apps="monitor,node_mgmt", continue_on_error=False)

        assert calls == ["plugin_init", "init_default_policy_groups", "node_init"]
        assert not any(message.startswith("ERR:初始化 monitor") for message in cmd.stdout.messages)
        assert any("WARN:默认策略组初始化跳过（RuntimeError），可运行 init_default_policy_groups 重试" in message for message in cmd.stdout.messages)
        assert all(secret not in message for message in cmd.stdout.messages)
        records = [record for record in caplog.records if record.name == "app" and getattr(record, "exc_info", None)]
        assert len(records) == 1
        record = records[0]
        assert record.msg == "event=policy_group_default_init_failed failed_stage=init_default_policy_groups error_type=%s"
        assert record.args == ("RuntimeError",)
        assert record.exc_info[0] is SafeLogException
        assert record.exc_info[2] is raised["error"].__traceback__
        rendered = record.getMessage()
        formatted = logging.Formatter().format(record)
        assert rendered == "event=policy_group_default_init_failed failed_stage=init_default_policy_groups error_type=RuntimeError"
        assert formatted.count("Traceback (most recent call last)") == 1
        assert secret not in rendered
        assert secret not in formatted
        assert secret not in caplog.text

    def test_builtin_timeseries_init_failure_warns_and_does_not_block_startup(self, monkeypatch, caplog):
        import logging

        calls = []
        cause = "默认组织 Default 不存在，无法写入预置时序发布记录"
        raised = {}

        def fake_call_command(name, *args, **kwargs):
            calls.append(name)
            if name == "init_builtin_timeseries":
                error = CommandError(cause)
                raised["error"] = error
                raise error

        monkeypatch.setattr(bi, "call_command", fake_call_command)
        monkeypatch.setattr(
            bi,
            "preload_language_cache",
            lambda *args, **kwargs: {"loaded": [], "skipped": [], "failed": []},
        )
        caplog.set_level(logging.WARNING, logger="app")
        cmd = _make_command()

        cmd.handle(apps="mlops", continue_on_error=False)

        assert calls == ["init_algorithm_config", "init_builtin_timeseries", "init_builtin_log_clustering"]
        assert any("WARN:预置时序发布初始化跳过（CommandError），可运行 init_builtin_timeseries 重试" in message for message in cmd.stdout.messages)
        assert all(cause not in message for message in cmd.stdout.messages)
        records = [record for record in caplog.records if record.name == "app" and getattr(record, "exc_info", None)]
        assert len(records) == 1
        record = records[0]
        assert record.msg == ("event=builtin_timeseries_init_failed failed_stage=init_builtin_timeseries error_type=%s error=%s")
        assert record.args == ("CommandError", cause)
        assert record.exc_info[0] is SafeLogException
        assert record.exc_info[2] is raised["error"].__traceback__
        rendered = record.getMessage()
        formatted = logging.Formatter().format(record)
        assert rendered == ("event=builtin_timeseries_init_failed failed_stage=init_builtin_timeseries " f"error_type=CommandError error={cause}")
        assert formatted.count("Traceback (most recent call last)") == 1
        assert formatted.count(cause) == 1
        assert "SafeLogException: CommandError" in formatted

    def test_builtin_log_clustering_init_failure_warns_and_does_not_block_startup(self, monkeypatch, caplog):
        import logging

        calls = []
        cause = "默认组织 Default 不存在，无法写入预置日志聚类发布记录"
        raised = {}

        def fake_call_command(name, *args, **kwargs):
            calls.append(name)
            if name == "init_builtin_log_clustering":
                error = CommandError(cause)
                raised["error"] = error
                raise error

        monkeypatch.setattr(bi, "call_command", fake_call_command)
        monkeypatch.setattr(
            bi,
            "preload_language_cache",
            lambda *args, **kwargs: {"loaded": [], "skipped": [], "failed": []},
        )
        caplog.set_level(logging.WARNING, logger="app")
        cmd = _make_command()

        cmd.handle(apps="mlops", continue_on_error=False)

        assert calls == ["init_algorithm_config", "init_builtin_timeseries", "init_builtin_log_clustering"]
        assert any("WARN:预置日志聚类发布初始化跳过（CommandError），可运行 init_builtin_log_clustering 重试" in message for message in cmd.stdout.messages)
        assert all(cause not in message for message in cmd.stdout.messages)
        records = [record for record in caplog.records if record.name == "app" and getattr(record, "exc_info", None)]
        assert len(records) == 1
        record = records[0]
        assert record.msg == ("event=builtin_log_clustering_init_failed failed_stage=init_builtin_log_clustering error_type=%s error=%s")
        assert record.args == ("CommandError", cause)
        assert record.exc_info[0] is SafeLogException
        assert record.exc_info[2] is raised["error"].__traceback__
        rendered = record.getMessage()
        formatted = logging.Formatter().format(record)
        assert rendered == (
            "event=builtin_log_clustering_init_failed failed_stage=init_builtin_log_clustering " f"error_type=CommandError error={cause}"
        )
        assert formatted.count("Traceback (most recent call last)") == 1
        assert formatted.count(cause) == 1
        assert "SafeLogException: CommandError" in formatted

    def test_patch_source_init_failure_warns_and_does_not_block_startup(self, monkeypatch):
        calls = []

        def fake_call_command(name, *args, **kwargs):
            calls.append(name)
            if name == "init_patch_sources":
                raise RuntimeError("patch source seed failed")

        monkeypatch.setattr(bi, "call_command", fake_call_command)
        monkeypatch.setattr(
            bi,
            "preload_language_cache",
            lambda *args, **kwargs: {"loaded": [], "skipped": [], "failed": []},
        )
        cmd = _make_command()

        cmd.handle(apps="patch_mgmt,node_mgmt", continue_on_error=False)

        assert calls == ["migrate_patch_settings_split", "init_patch_sources", "node_init"]
        assert any("WARN:内置补丁源初始化跳过（RuntimeError）: patch source seed failed" in message for message in cmd.stdout.messages)

    def test_patch_settings_migration_failure_blocks_patch_initialization(self, monkeypatch):
        calls = []

        def fake_call_command(name, *args, **kwargs):
            calls.append(name)
            if name == "migrate_patch_settings_split":
                raise RuntimeError("patch permission migration failed")

        monkeypatch.setattr(bi, "call_command", fake_call_command)
        monkeypatch.setattr(
            bi,
            "preload_language_cache",
            lambda *args, **kwargs: {"loaded": [], "skipped": [], "failed": []},
        )
        cmd = _make_command()

        with pytest.raises(RuntimeError, match="patch permission migration failed"):
            cmd.handle(apps="patch_mgmt,node_mgmt", continue_on_error=False)

        assert calls == ["migrate_patch_settings_split"]

    def test_invalid_default_namespace_config_warns_and_continues_operation_analysis_init(self, monkeypatch):
        calls = []

        def fake_call_command(name, *args, **kwargs):
            calls.append(name)
            if name == "init_default_namespace":
                raise CommandError("NATS_SERVERS 配置非法")

        monkeypatch.setattr(bi, "call_command", fake_call_command)
        cmd = _make_command()

        cmd._init_operation_analysis()

        assert calls == [
            "init_default_namespace",
            "init_default_groups",
            "init_builtin_canvases",
        ]
        assert any("WARN:默认命名空间初始化跳过（CommandError）: NATS_SERVERS 配置非法" in message for message in cmd.stdout.messages)

    def test_builtin_canvas_sync_failure_does_not_block_operation_analysis_init(self, monkeypatch):
        calls = []

        def fake_call_command(name, *args, **kwargs):
            calls.append(name)
            if name == "init_builtin_canvases":
                raise RuntimeError("invalid builtin config")

        monkeypatch.setattr(bi, "call_command", fake_call_command)
        cmd = _make_command()

        cmd._init_operation_analysis()

        assert calls == ["init_default_namespace", "init_default_groups", "init_builtin_canvases"]
        assert any("WARN:内置画布与数据源同步跳过（RuntimeError）: invalid builtin config" in message for message in cmd.stdout.messages)

    def test_cmdb_reconcile_failure_obeys_continue_on_error(self, monkeypatch):
        calls = []

        def fake_call_command(name, *args, **kwargs):
            calls.append(name)
            if name == "reconcile_node_mgmt_sync":
                raise RuntimeError("reconcile failed")

        monkeypatch.setattr(bi, "call_command", fake_call_command)
        monkeypatch.setattr(
            bi,
            "preload_language_cache",
            lambda *a, **k: {"loaded": [], "skipped": [], "failed": []},
        )
        cmd = _make_command()

        cmd.handle(apps="cmdb,node_mgmt", continue_on_error=True)

        assert calls[-1] == "node_init"
        assert any("初始化 cmdb 失败: reconcile failed" in message for message in cmd.stdout.messages)

    def test_system_mgmt_failure_reraises_and_aborts(self, monkeypatch):
        calls = []

        def fake_call_command(name, *args, **kwargs):
            calls.append(name)
            if name == "init_realm_resource":
                raise RuntimeError("sysmgmt boom")

        monkeypatch.setattr(bi, "call_command", fake_call_command)
        monkeypatch.setattr(bi, "preload_language_cache", lambda *a, **k: {"loaded": [], "skipped": [], "failed": []})
        cmd = _make_command()
        with pytest.raises(RuntimeError, match="sysmgmt boom"):
            cmd.handle(apps="system_mgmt,cmdb", continue_on_error=False)
        assert "model_init" not in calls

    def test_non_system_app_failure_raises_by_default_and_aborts(self, monkeypatch):
        calls = []

        def fake_call_command(name, *args, **kwargs):
            calls.append(name)
            if name == "plugin_init":
                raise RuntimeError("monitor boom")

        monkeypatch.setattr(bi, "call_command", fake_call_command)
        monkeypatch.setattr(bi, "preload_language_cache", lambda *a, **k: {"loaded": [], "skipped": [], "failed": []})
        cmd = _make_command()
        with pytest.raises(RuntimeError, match="monitor boom"):
            cmd.handle(apps="monitor,log", continue_on_error=False)
        assert "log_init" not in calls
        assert "init_default_policy_groups" not in calls
        assert any("ERR:" in m and "monitor" in m for m in cmd.stdout.messages)

    def test_continue_on_error_runs_remaining_apps_and_reports_failures(self, monkeypatch):
        calls = []

        def fake_call_command(name, *args, **kwargs):
            calls.append((name, args, kwargs))
            if name == "plugin_init":
                raise RuntimeError("plugin init failed")

        monkeypatch.setattr(bi, "call_command", fake_call_command)
        monkeypatch.setattr(bi, "preload_language_cache", lambda *a, **k: {"loaded": [], "skipped": [], "failed": []})
        cmd = _make_command()

        cmd.handle(apps="monitor,node_mgmt", continue_on_error=True)

        assert calls == [("plugin_init", (), {}), ("node_init", (), {})]
        assert "init_default_policy_groups" not in [name for name, _args, _kwargs in calls]
        assert any("ERR:" in m and "初始化 monitor 失败: plugin init failed" in m for m in cmd.stdout.messages)
        assert any("WARN:" in m and "批量初始化完成，失败模块: monitor: plugin init failed" in m for m in cmd.stdout.messages)


class TestGetAdminPassword:
    def test_env_password_used_when_set(self, monkeypatch):
        monkeypatch.setenv("BK_INIT_ADMIN_PASSWORD", "  s3cret  ")
        assert bi.Command._get_admin_password() == "s3cret"

    def test_blank_env_without_file_uses_default_password(self, monkeypatch, caplog):
        monkeypatch.setenv("BK_INIT_ADMIN_PASSWORD", "   ")
        monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD_FILE", raising=False)
        with caplog.at_level("WARNING", logger="app"):
            assert bi.Command._get_admin_password() == "password"
        assert "使用内置初始密码" in caplog.text

    def test_missing_env_reads_secret_file(self, monkeypatch, tmp_path):
        monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD", raising=False)
        password_file = tmp_path / "admin-password"
        password_file.write_text("Managed-Secret-1!\n", encoding="utf-8")
        monkeypatch.setenv("BK_INIT_ADMIN_PASSWORD_FILE", str(password_file))
        assert bi.Command._get_admin_password() == "Managed-Secret-1!"

    def test_empty_secret_file_fails_closed(self, monkeypatch, tmp_path):
        monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD", raising=False)
        password_file = tmp_path / "admin-password"
        password_file.write_text("\n", encoding="utf-8")
        monkeypatch.setenv("BK_INIT_ADMIN_PASSWORD_FILE", str(password_file))
        with pytest.raises(CommandError, match="不能为空"):
            bi.Command._get_admin_password()

    def test_oversized_secret_file_fails_closed(self, monkeypatch, tmp_path):
        monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD", raising=False)
        password_file = tmp_path / "admin-password"
        password_file.write_text("x" * 4097, encoding="utf-8")
        monkeypatch.setenv("BK_INIT_ADMIN_PASSWORD_FILE", str(password_file))
        with pytest.raises(CommandError, match="内容过大"):
            bi.Command._get_admin_password()

    def test_non_utf8_secret_file_fails_with_sanitized_error(self, monkeypatch, tmp_path):
        monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD", raising=False)
        password_file = tmp_path / "admin-password"
        password_file.write_bytes(b"\xff")
        monkeypatch.setenv("BK_INIT_ADMIN_PASSWORD_FILE", str(password_file))
        with pytest.raises(CommandError, match="无法读取.*UnicodeDecodeError"):
            bi.Command._get_admin_password()

    def test_missing_secret_file_fails_closed_when_password_is_needed(self, monkeypatch, tmp_path):
        monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD", raising=False)
        monkeypatch.setenv("BK_INIT_ADMIN_PASSWORD_FILE", str(tmp_path / "missing-secret"))
        with pytest.raises(CommandError, match="无法读取"):
            bi.Command._get_admin_password()

    def test_invalid_migration_switch_fails_closed(self, monkeypatch):
        monkeypatch.setenv("BK_INIT_ADMIN_PASSWORD_MIGRATE_EXISTING", "maybe")
        with pytest.raises(CommandError, match="仅支持"):
            bi.Command._should_migrate_admin_password()

    def test_migration_without_managed_password_fails_closed(self, monkeypatch):
        monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD", raising=False)
        monkeypatch.delenv("BK_INIT_ADMIN_PASSWORD_FILE", raising=False)
        monkeypatch.setenv("BK_INIT_ADMIN_PASSWORD_MIGRATE_EXISTING", "true")
        with pytest.raises(CommandError, match="必须配置"):
            bi.Command._should_migrate_admin_password()

    def test_dev_password_remains_scoped_to_explicit_make_target(self):
        makefile = (Path(__file__).resolve().parents[3] / "Makefile").read_text(encoding="utf-8")
        setup_dev_user = makefile.split("setup-dev-user:", 1)[1].split("\n\n", 1)[0]

        assert "DJANGO_SUPERUSER_PASSWORD=password" in setup_dev_user
        assert "manage.py createsuperuser --noinput" in setup_dev_user
        assert "batch_init" not in setup_dev_user


class TestPreloadLanguageCache:
    def test_preload_failure_is_swallowed_with_warning(self, monkeypatch):
        monkeypatch.setattr(bi, "call_command", lambda *a, **k: None)

        def boom(*a, **k):
            raise RuntimeError("preload boom")

        monkeypatch.setattr(bi, "preload_language_cache", boom)
        cmd = _make_command()
        cmd.handle(apps="node_mgmt", continue_on_error=False)
        assert any("WARN:" in m and "语言缓存预热失败" in m for m in cmd.stdout.messages)

    def test_add_arguments_registers_apps_option(self):
        import argparse

        parser = argparse.ArgumentParser()
        bi.Command().add_arguments(parser)
        ns = parser.parse_args(["--apps", "cmdb,log"])
        assert ns.apps == "cmdb,log"

    def test_add_arguments_registers_continue_on_error_option(self):
        import argparse

        parser = argparse.ArgumentParser()
        bi.Command().add_arguments(parser)
        ns = parser.parse_args(["--continue-on-error"])
        assert ns.continue_on_error is True
