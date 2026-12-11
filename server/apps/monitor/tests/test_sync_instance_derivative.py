"""全量对账：派生实例继承父组织，并按 resource_name 刷新自动发现实例名。"""

import pytest

from apps.monitor.models.monitor_object import MonitorInstance, MonitorInstanceOrganization, MonitorObject
from apps.monitor.tasks.services.sync_instance import SyncInstance

pytestmark = pytest.mark.django_db


def _tree():
    parent_object = MonitorObject.objects.create(
        name="SyncParent",
        level="base",
        default_metric="any({instance_type='sync_parent'}) by (instance_id)",
        instance_id_keys=["instance_id"],
    )
    child_object = MonitorObject.objects.create(
        name="SyncChild",
        level="derivative",
        parent=parent_object,
        default_metric="any({resource_type='sync_child'}) by (instance_id, resource_id, resource_name)",
        instance_id_keys=["instance_id", "resource_id"],
    )
    return parent_object, child_object


def _parent(parent_object, instance_id, name, organizations):
    parent = MonitorInstance.objects.create(
        id=instance_id,
        name=name,
        monitor_object=parent_object,
        interval=60,
    )
    for organization in organizations:
        MonitorInstanceOrganization.objects.create(monitor_instance=parent, organization=organization)
    return parent


def _query(rows_by_marker):
    def query(promql, step=None):
        for marker, rows in rows_by_marker.items():
            if marker in promql:
                return {"data": {"result": rows}}
        return {"data": {"result": []}}

    return query


def _orgs(instance_id):
    return sorted(
        MonitorInstanceOrganization.objects.filter(monitor_instance_id=instance_id).values_list(
            "organization",
            flat=True,
        )
    )


def test_full_sync_child_inherits_parent_organizations(mocker):
    parent_object, child_object = _tree()
    _parent(parent_object, "('ac-01',)", "ac-01", [7])
    mocker.patch(
        "apps.monitor.tasks.services.sync_instance.VictoriaMetricsAPI.query",
        side_effect=_query(
            {
                "sync_child": [{"metric": {"instance_id": "ac-01", "resource_id": "0.1.2.3"}}],
                "sync_parent": [{"metric": {"instance_id": "ac-01"}}],
            }
        ),
    )

    SyncInstance().run()

    child = MonitorInstance.objects.get(monitor_object=child_object)
    assert child.id == "('ac-01', '0.1.2.3')"
    assert child.name == "ac-01__0.1.2.3"
    assert _orgs(child.id) == [7]


def test_full_sync_does_not_overwrite_existing_child_organization(mocker):
    parent_object, _child_object = _tree()
    _parent(parent_object, "('ac-01',)", "ac-01", [7])
    child = MonitorInstance.objects.create(
        id="('ac-01', '0.1.2.3')",
        name="kept",
        monitor_object_id=parent_object.children.get().id,
        auto=True,
    )
    MonitorInstanceOrganization.objects.create(monitor_instance=child, organization=9)
    mocker.patch(
        "apps.monitor.tasks.services.sync_instance.VictoriaMetricsAPI.query",
        side_effect=_query({"sync_child": [{"metric": {"instance_id": "ac-01", "resource_id": "0.1.2.3"}}]}),
    )

    SyncInstance().run()

    assert _orgs(child.id) == [9]


def test_full_sync_keeps_children_of_different_parents_apart(mocker):
    parent_object, _child_object = _tree()
    _parent(parent_object, "('ac-01',)", "ac-01", [7])
    _parent(parent_object, "('ac-02',)", "ac-02", [8, 9])
    mocker.patch(
        "apps.monitor.tasks.services.sync_instance.VictoriaMetricsAPI.query",
        side_effect=_query(
            {
                "sync_child": [
                    {"metric": {"instance_id": "ac-01", "resource_id": "0.1"}},
                    {"metric": {"instance_id": "ac-02", "resource_id": "0.2"}},
                ]
            }
        ),
    )

    SyncInstance().run()

    assert _orgs("('ac-01', '0.1')") == [7]
    assert _orgs("('ac-02', '0.2')") == [8, 9]


def test_full_sync_parent_without_organization_leaves_child_unassigned(mocker):
    parent_object, _child_object = _tree()
    _parent(parent_object, "('ac-01',)", "ac-01", [])
    mocker.patch(
        "apps.monitor.tasks.services.sync_instance.VictoriaMetricsAPI.query",
        side_effect=_query({"sync_child": [{"metric": {"instance_id": "ac-01", "resource_id": "0.1"}}]}),
    )

    SyncInstance().run()

    assert _orgs("('ac-01', '0.1')") == []


def test_metric_organization_id_is_kept(mocker):
    parent_object, _child_object = _tree()
    _parent(parent_object, "('ac-01',)", "ac-01", [7])
    mocker.patch(
        "apps.monitor.tasks.services.sync_instance.VictoriaMetricsAPI.query",
        side_effect=_query({"sync_child": [{"metric": {"instance_id": "ac-01", "resource_id": "0.1", "organization_id": "3"}}]}),
    )

    SyncInstance().run()

    assert _orgs("('ac-01', '0.1')") == [3]


def test_resource_name_names_new_instance_and_refreshes_auto_instance(mocker):
    parent_object, child_object = _tree()
    _parent(parent_object, "('ac-01',)", "ac-01", [7])
    manual = MonitorInstance.objects.create(
        id="('ac-01', '0.9')",
        name="手工名称",
        monitor_object=child_object,
        auto=False,
    )
    auto = MonitorInstance.objects.create(
        id="('ac-01', '0.1')",
        name="旧名",
        monitor_object=child_object,
        auto=True,
    )
    mocker.patch(
        "apps.monitor.tasks.services.sync_instance.VictoriaMetricsAPI.query",
        side_effect=_query(
            {
                "sync_child": [
                    {
                        "metric": {
                            "instance_id": "ac-01",
                            "resource_id": "0.1",
                            "resource_name": "AP-3F-01",
                        }
                    },
                    {
                        "metric": {
                            "instance_id": "ac-01",
                            "resource_id": "0.2",
                            "resource_name": "AP-新",
                        }
                    },
                    {
                        "metric": {
                            "instance_id": "ac-01",
                            "resource_id": "0.9",
                            "resource_name": "不该覆盖",
                        }
                    },
                ]
            }
        ),
    )

    SyncInstance().run()

    auto.refresh_from_db()
    manual.refresh_from_db()
    created = MonitorInstance.objects.get(id="('ac-01', '0.2')")
    assert auto.name == "AP-3F-01"
    assert created.name == "AP-新"
    assert created.auto is True
    assert manual.name == "手工名称"


def test_raw_selector_resource_name_label_does_not_rename(mocker):
    parent_object = MonitorObject.objects.create(
        name="RawParent",
        level="base",
        default_metric="any({instance_type='raw_parent'}) by (instance_id)",
        instance_id_keys=["instance_id"],
    )
    child_object = MonitorObject.objects.create(
        name="RawChild",
        level="derivative",
        parent=parent_object,
        default_metric="raw_vm_gauge{resource_type='raw_vm'}",
        instance_id_keys=["instance_id", "resource_id"],
    )
    _parent(parent_object, "('cn-01',)", "cn-01", [])
    kept = MonitorInstance.objects.create(
        id="('cn-01', 'vm-1')",
        name="手改的名字",
        monitor_object=child_object,
        auto=True,
    )
    mocker.patch(
        "apps.monitor.tasks.services.sync_instance.VictoriaMetricsAPI.query",
        side_effect=_query(
            {
                "raw_vm_gauge": [
                    {"metric": {"instance_id": "cn-01", "resource_id": "vm-1", "resource_name": "vm-real"}},
                    {"metric": {"instance_id": "cn-01", "resource_id": "vm-2", "resource_name": "vm-new"}},
                ]
            }
        ),
    )

    SyncInstance().run()

    kept.refresh_from_db()
    assert kept.name == "手改的名字"
    assert MonitorInstance.objects.get(id="('cn-01', 'vm-2')").name == "cn-01__vm-2"


def test_missing_resource_name_does_not_rename(mocker):
    parent_object, child_object = _tree()
    _parent(parent_object, "('ac-01',)", "ac-01", [])
    auto = MonitorInstance.objects.create(
        id="('ac-01', '0.1')",
        name="保持",
        monitor_object=child_object,
        auto=True,
    )
    mocker.patch(
        "apps.monitor.tasks.services.sync_instance.VictoriaMetricsAPI.query",
        side_effect=_query({"sync_child": [{"metric": {"instance_id": "ac-01", "resource_id": "0.1"}}]}),
    )

    SyncInstance().run()

    auto.refresh_from_db()
    assert auto.name == "保持"
