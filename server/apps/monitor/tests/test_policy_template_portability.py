import io
import json
import zipfile
from types import SimpleNamespace

import pytest
from django.db import IntegrityError, transaction

from apps.monitor.management.services import policy_migrate
from apps.monitor.models import Metric, MetricGroup, MonitorObject, MonitorPlugin, PolicyTemplate
from apps.monitor.services.policy import PolicyService

pytestmark = pytest.mark.django_db


def _catalog():
    monitor_object = MonitorObject.objects.create(name="TemplateHost", level="base")
    plugin = MonitorPlugin.objects.create(name="TemplatePlugin", collector="Telegraf")
    plugin.monitor_object.add(monitor_object)
    return monitor_object, plugin


def _document(names):
    return {
        "object": "TemplateHost",
        "plugin": "TemplatePlugin",
        "templates": [{"name": name, "metric_name": name.lower()} for name in names],
    }


def _document_for(object_name, plugin_name, names):
    return {
        "object": object_name,
        "plugin": plugin_name,
        "templates": [{"name": name, "metric_name": name.lower()} for name in names],
    }


def _user():
    return SimpleNamespace(username="tester", domain="example.com")


def test_builtin_sync_is_idempotent_and_never_touches_custom_templates():
    monitor_object, plugin = _catalog()
    custom = PolicyTemplate.objects.create(
        key="custom-key",
        scope_key="custom:7",
        template_type="custom",
        organization=7,
        monitor_object=monitor_object,
        plugin=plugin,
        name="CPU",
        config={"threshold": []},
    )

    first = PolicyService.sync_builtin_policy_templates([_document(["CPU", "Memory"])])
    second = PolicyService.sync_builtin_policy_templates([_document(["CPU"])])

    assert first["created_count"] == 2
    assert second["created_count"] == 0
    assert PolicyTemplate.objects.filter(template_type="builtin").values_list("name", flat=True).get() == "CPU"
    assert PolicyTemplate.objects.get(id=custom.id).template_type == "custom"


def test_builtin_sync_removes_templates_when_a_complete_document_is_removed():
    monitor_object, plugin = _catalog()
    other_object = MonitorObject.objects.create(name="TemplateDatabase", level="base")
    other_plugin = MonitorPlugin.objects.create(name="TemplateDatabasePlugin", collector="Telegraf")
    other_plugin.monitor_object.add(other_object)

    PolicyService.sync_builtin_policy_templates(
        [
            _document(["CPU"]),
            _document_for(other_object.name, other_plugin.name, ["Connections"]),
        ]
    )
    result = PolicyService.sync_builtin_policy_templates([_document(["CPU"])])

    assert result["deleted_count"] == 1
    assert set(PolicyTemplate.objects.filter(template_type="builtin").values_list("name", flat=True)) == {"CPU"}
    assert PolicyTemplate.objects.filter(monitor_object=monitor_object, plugin=plugin, name="CPU").exists()


def test_builtin_sync_rejects_the_whole_snapshot_before_writing_when_any_document_is_invalid():
    _catalog()
    PolicyService.sync_builtin_policy_templates([_document(["CPU"])])

    with pytest.raises(Exception, match="templates 必须是列表"):
        PolicyService.sync_builtin_policy_templates(
            [
                _document(["Memory"]),
                {"object": "BrokenObject", "plugin": "BrokenPlugin", "templates": None},
            ]
        )

    assert set(PolicyTemplate.objects.filter(template_type="builtin").values_list("name", flat=True)) == {"CPU"}


def test_migrate_policy_preserves_the_whole_snapshot_when_any_file_cannot_be_read(tmp_path, mocker):
    monitor_object, plugin = _catalog()
    PolicyTemplate.objects.create(
        key="builtin:existing",
        scope_key="builtin",
        template_type="builtin",
        monitor_object=monitor_object,
        plugin=plugin,
        name="CPU",
        config={},
    )
    valid_file = tmp_path / "valid-policy.json"
    valid_file.write_text(json.dumps(_document(["CPU"])), encoding="utf-8")
    missing_file = tmp_path / "missing-policy.json"
    mocker.patch.object(
        policy_migrate,
        "find_files_by_pattern",
        side_effect=[[str(valid_file), str(missing_file)], []],
    )
    sync = mocker.patch.object(policy_migrate.PolicyService, "sync_builtin_policy_templates")

    policy_migrate.migrate_policy()

    sync.assert_not_called()
    assert PolicyTemplate.objects.filter(template_type="builtin", name="CPU").exists()


def test_migrate_policy_fails_bootstrap_when_any_file_cannot_be_read(tmp_path, mocker):
    from django.core.management import CommandError

    valid_file = tmp_path / "valid-policy.json"
    valid_file.write_text(json.dumps(_document(["CPU"])), encoding="utf-8")
    missing_file = tmp_path / "missing-policy.json"
    mocker.patch.object(
        policy_migrate,
        "find_files_by_pattern",
        side_effect=[[str(valid_file), str(missing_file)], []],
    )
    sync = mocker.patch.object(policy_migrate.PolicyService, "sync_builtin_policy_templates")

    with pytest.raises(CommandError, match="内置策略模板尚未重建"):
        policy_migrate.migrate_policy()

    sync.assert_not_called()


def test_migrate_policy_fails_bootstrap_when_no_readable_documents(mocker):
    from django.core.management import CommandError

    mocker.patch.object(policy_migrate, "find_files_by_pattern", return_value=[])
    with pytest.raises(CommandError, match="没有可读的策略配置"):
        policy_migrate.migrate_policy()


def test_migrate_policy_fails_bootstrap_when_sync_raises(tmp_path, mocker):
    from django.core.management import CommandError

    valid_file = tmp_path / "valid-policy.json"
    valid_file.write_text(json.dumps(_document(["CPU"])), encoding="utf-8")
    mocker.patch.object(
        policy_migrate,
        "find_files_by_pattern",
        side_effect=[[str(valid_file)], []],
    )
    mocker.patch.object(
        policy_migrate.PolicyService,
        "sync_builtin_policy_templates",
        side_effect=RuntimeError("broken catalog"),
    )
    with pytest.raises(CommandError, match="策略模板校验或对账失败"):
        policy_migrate.migrate_policy()


def test_builtin_and_custom_with_same_name_can_coexist():
    monitor_object, plugin = _catalog()
    PolicyService.sync_builtin_policy_templates([_document(["CPU"])])
    PolicyTemplate.objects.create(
        key="custom-key",
        scope_key="custom:7",
        template_type="custom",
        organization=7,
        monitor_object=monitor_object,
        plugin=plugin,
        name="CPU",
        config={},
    )

    templates = PolicyService.get_policy_templates("TemplateHost", organization=7)
    assert {item["template_type"] for item in templates} == {"builtin", "custom"}
    assert PolicyService.get_policy_templates_monitor_object() == [monitor_object.id]

    PolicyTemplate.objects.filter(template_type="builtin").delete()

    assert PolicyService.get_policy_templates_monitor_object() == []


def test_custom_template_requires_project_but_builtin_must_not_have_one():
    monitor_object, plugin = _catalog()
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            PolicyTemplate.objects.create(
                key="bad-custom",
                scope_key="custom:missing",
                template_type="custom",
                organization=None,
                monitor_object=monitor_object,
                plugin=plugin,
                name="bad",
                config={},
            )
    invalid = PolicyTemplate(
        key="bad-bulk",
        scope_key="custom:missing",
        template_type="custom",
        organization=None,
        monitor_object=monitor_object,
        plugin=plugin,
        name="bad bulk",
        config={},
    )
    with pytest.raises(IntegrityError):
        PolicyTemplate.objects.bulk_create([invalid])
    with pytest.raises(ValueError, match="逐条 save"):
        PolicyTemplate.objects.update(scope_key="custom:missing")
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            PolicyTemplate.objects.create(
                key="bad-builtin",
                scope_key="custom:7",
                template_type="builtin",
                organization=None,
                monitor_object=monitor_object,
                plugin=plugin,
                name="bad builtin",
                config={},
            )
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            PolicyTemplate.objects.create(
                key="bad-custom-scope",
                scope_key="custom:8",
                template_type="custom",
                organization=7,
                monitor_object=monitor_object,
                plugin=plugin,
                name="bad custom scope",
                config={},
            )


def test_export_import_prompts_then_overwrites_custom_only():
    monitor_object, plugin = _catalog()
    builtin = PolicyTemplate.objects.create(
        key="builtin:cpu",
        scope_key="builtin",
        template_type="builtin",
        monitor_object=monitor_object,
        plugin=plugin,
        name="CPU",
        config={"threshold": [{"level": "warning", "method": ">", "value": 80}]},
    )
    archive = PolicyService.export_archive([f"builtin:{builtin.id}"], organization=7)

    first = PolicyService.import_archive(archive, organization=7, user=_user())
    assert first["imported_count"] == 1
    custom = PolicyTemplate.objects.get(template_type="custom")
    assert custom.name == builtin.name

    combined = PolicyService.export_archive(
        [f"builtin:{builtin.id}", f"custom:{custom.id}"],
        organization=7,
    )
    with zipfile.ZipFile(combined) as exported:
        assert len([name for name in exported.namelist() if name.startswith("templates/")]) == 1
    combined.seek(0)
    assert PolicyService.import_archive(combined, organization=8, user=_user())["imported_count"] == 1

    archive.seek(0)
    conflict = PolicyService.import_archive(archive, organization=7, user=_user())
    assert conflict["requires_overwrite"] is True
    assert PolicyTemplate.objects.filter(template_type="custom", organization=7).count() == 1

    archive.seek(0)
    result = PolicyService.import_archive(archive, organization=7, user=_user(), overwrite=True)
    assert result["imported_count"] == 1
    assert PolicyTemplate.objects.filter(template_type="custom", organization=7).count() == 1
    assert PolicyTemplate.objects.get(id=builtin.id).template_type == "builtin"


def test_import_rejects_path_traversal():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("../manifest.json", "{}")
    buffer.seek(0)
    with pytest.raises(Exception, match="非法路径"):
        PolicyService.import_archive(buffer, organization=7, user=_user())


def test_import_rejects_oversized_manifest_file():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("manifest.json", b"x" * (2 * 1024 * 1024 + 1))
    buffer.seek(0)
    with pytest.raises(Exception, match="单个文件"):
        PolicyService.import_archive(buffer, organization=7, user=_user())


def test_template_selection_rejects_non_list_and_unbounded_batches():
    with pytest.raises(Exception, match="必须是列表"):
        PolicyService.get_selected_templates("builtin:1", organization=7)
    with pytest.raises(Exception, match="单次最多操作 99 个模板"):
        PolicyService.get_selected_templates([f"builtin:{item}" for item in range(1, 101)], organization=7)


def test_formula_config_is_stored_portably_and_resolved_for_runtime():
    monitor_object, plugin = _catalog()
    group = MetricGroup.objects.create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        name="system",
    )
    cpu = Metric.objects.create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        metric_group=group,
        name="cpu_usage",
    )
    memory = Metric.objects.create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        metric_group=group,
        name="memory_usage",
    )
    config = {
        "organizations": [7],
        "source": {"type": "instance", "values": ["host-a"]},
        "notice_type_ids": [9],
        "collect_type": plugin.id,
        "schedule": {"type": "min", "value": 5},
        "query_condition": {
            "type": "formula",
            "result_name": "资源压力",
            "expression": "$A + $B",
            "queries": [
                {"ref": "A", "metric_id": cpu.id, "group_algorithm": "avg", "group_by": ["instance_id"]},
                {"ref": "B", "metric_id": memory.id, "group_algorithm": "avg", "group_by": ["instance_id"]},
            ],
        },
    }

    portable = PolicyService.portable_config(config)
    assert "organizations" not in portable
    assert "source" not in portable
    assert "notice_type_ids" not in portable
    assert "collect_type" not in portable
    assert [item["metric_name"] for item in portable["query_condition"]["queries"]] == [
        "cpu_usage",
        "memory_usage",
    ]

    runtime = PolicyService._runtime_query_condition(portable["query_condition"], monitor_object)
    assert [item["metric_id"] for item in runtime["queries"]] == [cpu.id, memory.id]


def test_old_template_gets_new_field_defaults():
    portable = PolicyService.portable_config(
        {
            "name": "old",
            "algorithm": "avg_over_time",
            "threshold": [{"method": ">", "value": 80, "level": "warning"}],
        }
    )
    assert portable["compare_mode"] == "absolute"
    assert portable["compare_value_kind"] == ""
    assert portable["count_predicate"] == {}
    assert portable["forecast_lookback"] == {}
    assert portable["recovery_threshold"] == {}
    assert portable["forecast_target"] is None
    assert portable["forecast_target_unit"] == ""
    assert portable["compare_offset_hours"] is None
    assert portable["compare_offset_days"] is None
    assert portable["compare_baseline_weeks"] is None


def test_ensure_group_by_falls_back_to_instance_id_without_object_keys():
    portable = {}
    PolicyService._ensure_group_by(
        portable,
        monitor_object=SimpleNamespace(instance_id_keys=["instance_id", "resource_id"]),
    )
    assert portable["group_by"] == ["instance_id"]


def test_ensure_group_by_keeps_explicit_group_by():
    portable = {"group_by": ["instance_id"]}
    PolicyService._ensure_group_by(
        portable,
        monitor_object=SimpleNamespace(instance_id_keys=["instance_id", "resource_id"]),
    )
    assert portable["group_by"] == ["instance_id"]


def test_portable_config_keeps_new_fields():
    portable = PolicyService.portable_config(
        {
            "compare_mode": "previous_window",
            "compare_value_kind": "percent",
            "recovery_threshold": {"method": "<", "value": 70},
            "count_predicate": {"method": ">", "value": 3},
            "forecast_target": 90,
            "forecast_target_unit": "gibibytes",
            "forecast_lookback": {"type": "hour", "value": 4},
        }
    )
    assert portable["compare_mode"] == "previous_window"
    assert portable["compare_value_kind"] == "percent"
    assert portable["recovery_threshold"] == {"method": "<", "value": 70}
    assert portable["count_predicate"] == {"method": ">", "value": 3}
    assert portable["forecast_target"] == 90
    assert portable["forecast_target_unit"] == "gibibytes"
    assert portable["forecast_lookback"] == {"type": "hour", "value": 4}
