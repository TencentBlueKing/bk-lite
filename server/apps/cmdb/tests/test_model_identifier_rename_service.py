"""model_identifier_rename 服务：SQL 侧（字段分组 / repair_state）重命名覆盖。

图库部分通过 monkeypatch 跳过，仅验证 ORM 层把旧 model_id / 旧 stage 迁到新值。
"""

import pytest

from apps.cmdb.models import FieldGroup
from apps.cmdb.models.repair_state import CmdbRepairState
from apps.cmdb.services import model_identifier_rename as svc


def _stub_graph(monkeypatch):
    monkeypatch.setattr(svc, "_graph", lambda: None)
    monkeypatch.setattr(svc, "_plan_counts", lambda graph: {})
    monkeypatch.setattr(svc, "_apply_classification", lambda *a, **k: None)
    monkeypatch.setattr(svc, "_apply_model", lambda *a, **k: None)


@pytest.mark.django_db
def test_dry_run_does_not_write(monkeypatch):
    _stub_graph(monkeypatch)
    FieldGroup.objects.create(model_id="physcial_server", group_name="基本信息", attr_orders=["inst_name"])
    CmdbRepairState.objects.create(stage="display_backfill:physcial_server")

    result = svc.rename_builtin_identifiers(apply=False)

    assert result["applied"] is False
    assert FieldGroup.objects.filter(model_id="physcial_server").exists()
    assert result["counts"]["sql"].get("cmdb_field_group.model_id") == 1
    assert result["counts"]["repair_state"] == 1


@pytest.mark.django_db
def test_apply_renames_field_group_and_repair_state(monkeypatch):
    _stub_graph(monkeypatch)
    FieldGroup.objects.create(model_id="physcial_server", group_name="基本信息", attr_orders=["inst_name"])
    FieldGroup.objects.create(model_id="qcloud_plusar_cluster", group_name="default", attr_orders=[])
    CmdbRepairState.objects.create(stage="display_backfill:physcial_server")

    result = svc.rename_builtin_identifiers(apply=True)

    assert result["applied"] is True
    assert set(FieldGroup.objects.values_list("model_id", flat=True)) == {"physical_server", "qcloud_pulsar_cluster"}
    assert CmdbRepairState.objects.filter(stage="display_backfill:physical_server").exists()
    assert not CmdbRepairState.objects.filter(stage="display_backfill:physcial_server").exists()


@pytest.mark.django_db
def test_apply_repair_state_dedup_keeps_new(monkeypatch):
    _stub_graph(monkeypatch)
    CmdbRepairState.objects.create(stage="display_backfill:physcial_server")
    CmdbRepairState.objects.create(stage="display_backfill:physical_server")

    svc.rename_builtin_identifiers(apply=True)

    assert CmdbRepairState.objects.filter(stage="display_backfill:physical_server").count() == 1
    assert not CmdbRepairState.objects.filter(stage="display_backfill:physcial_server").exists()
