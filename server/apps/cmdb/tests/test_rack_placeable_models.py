"""机柜可上架模型：资格判定、种子升级、布局过滤与放置门禁。"""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import openpyxl
import pytest
import yaml

from apps.cmdb.services import rack_placeable, rack_room
from apps.cmdb.services.instance_scope import resolve_room_rack_devices
from apps.cmdb.services.rack_room_edit import (
    ACTION_PLACE_CREATE,
    ACTION_PLACE_EXISTING,
    ACTION_UNPLACE,
    CANDIDATE_OCCUPIED,
    CANDIDATE_SELECTABLE,
    RackRoomEditError,
    execute_layout_action,
    list_layout_candidates,
)
from apps.cmdb.tests.test_migrate_display_slice import FakeGraph, _patch_graph

pytestmark = pytest.mark.unit

XLSX = Path(__file__).resolve().parents[1] / "support-files" / "model_config.xlsx"
LANG_DIR = Path(__file__).resolve().parents[1] / "language"
ORIGINAL_FIVE = ("switch", "router", "firewall", "loadbalance", "physcial_server")


def _uuid(value: int) -> str:
    return f"00000000-0000-4000-8000-{value:012d}"


def _contains(dst: str, asst_id: str = "contains", src: str = "rack") -> dict:
    return {"src_model_id": src, "dst_model_id": dst, "asst_id": asst_id}


def _model(model_id: str, attr_ids: list[str], name: str | None = None) -> dict:
    return {
        "model_id": model_id,
        "model_name": name or model_id,
        "attrs": json.dumps([{"attr_id": attr_id} for attr_id in attr_ids]),
    }


def _patch_model_graph(monkeypatch, associations, models):
    monkeypatch.setattr(
        "apps.cmdb.services.model.ModelManage.model_association_search",
        lambda model_id: list(associations),
    )
    monkeypatch.setattr(
        "apps.cmdb.services.model.ModelManage.search_models_by_ids",
        lambda model_ids: {mid: models[mid] for mid in model_ids if mid in models},
    )


def _seed_models_and_rack_associations():
    wb = openpyxl.load_workbook(XLSX, read_only=True)
    associations = []
    for row in wb["asso-rack"].iter_rows(min_row=3, values_only=True):
        if not row or not row[0]:
            continue
        associations.append({"src_model_id": row[0], "dst_model_id": row[1], "asst_id": row[2]})
    models = {}
    for sheet_name in wb.sheetnames:
        if not sheet_name.startswith("attr-"):
            continue
        model_id = sheet_name[5:]
        attr_ids = []
        for row in wb[sheet_name].iter_rows(min_row=3, values_only=True):
            if row and row[0]:
                attr_ids.append(str(row[0]))
        models[model_id] = _model(model_id, attr_ids)
    return associations, models


@contextmanager
def _passthrough_rack_lock(lock_keys, *, lease_seconds=None):
    yield "passthrough"


def _install_passthrough_rack_lock(monkeypatch):
    monkeypatch.setattr(
        "apps.cmdb.services.unique_write_lock.UniqueWriteLockService.hold",
        _passthrough_rack_lock,
    )


def test_model_with_contains_and_u_fields_is_placeable(monkeypatch):
    _patch_model_graph(
        monkeypatch,
        [_contains("custom_pdu")],
        {"custom_pdu": _model("custom_pdu", ["rack_u_start", "u_size"], "配电单元")},
    )
    assert rack_placeable.is_rack_placeable_model("custom_pdu") is True
    assert rack_placeable.list_rack_placeable_models() == [{"model_id": "custom_pdu", "model_name": "配电单元"}]


def test_contains_without_rack_u_start_is_not_placeable(monkeypatch):
    _patch_model_graph(
        monkeypatch,
        [_contains("custom_pdu")],
        {"custom_pdu": _model("custom_pdu", ["u_size"])},
    )
    assert rack_placeable.is_rack_placeable_model("custom_pdu") is False


def test_contains_without_u_size_is_not_placeable(monkeypatch):
    _patch_model_graph(
        monkeypatch,
        [_contains("custom_pdu")],
        {"custom_pdu": _model("custom_pdu", ["rack_u_start"])},
    )
    assert rack_placeable.is_rack_placeable_model("custom_pdu") is False


def test_u_fields_without_rack_contains_are_not_placeable(monkeypatch):
    _patch_model_graph(
        monkeypatch,
        [],
        {"custom_pdu": _model("custom_pdu", ["rack_u_start", "u_size"])},
    )
    assert rack_placeable.is_rack_placeable_model("custom_pdu") is False


def test_non_contains_rack_association_is_not_placeable(monkeypatch):
    _patch_model_graph(
        monkeypatch,
        [_contains("custom_pdu", asst_id="connect")],
        {"custom_pdu": _model("custom_pdu", ["rack_u_start", "u_size"])},
    )
    assert rack_placeable.is_rack_placeable_model("custom_pdu") is False


def test_default_seed_excludes_host_storage_tape_and_includes_builtin_placeable(monkeypatch):
    associations, models = _seed_models_and_rack_associations()
    _patch_model_graph(monkeypatch, associations, models)
    ids = rack_placeable.rack_placeable_model_ids()
    assert "host" not in ids
    assert "storage" not in ids
    assert "tape_library" not in ids
    for model_id in ORIGINAL_FIVE:
        assert model_id in ids
    assert "security_device" in ids


def test_language_packs_cover_security_device_u_fields():
    zh = yaml.safe_load((LANG_DIR / "zh-Hans.yaml").read_text(encoding="utf-8"))
    en = yaml.safe_load((LANG_DIR / "en.yaml").read_text(encoding="utf-8"))
    assert zh["ATTR"]["security_device"]["rack_u_start"]
    assert zh["ATTR"]["security_device"]["u_size"]
    assert en["ATTR"]["security_device"]["rack_u_start"]
    assert en["ATTR"]["security_device"]["u_size"]


@pytest.mark.django_db
def test_builtin_init_adds_missing_security_device_u_fields_only(monkeypatch):
    from apps.cmdb.model_migrate import migrete_service

    monkeypatch.setattr(migrete_service.ModelMigrate, "get_model_config", lambda self: {})
    monkeypatch.setattr(migrete_service, "get_default_group_id", lambda: [1])
    monkeypatch.setattr(migrete_service.ExcludeFieldsCache, "refresh_cache", classmethod(lambda cls: True))
    migrate = migrete_service.ModelMigrate(file_source=None, is_pre=True)
    existing_attrs = [
        {"attr_id": "inst_name", "attr_type": "str", "attr_name": "实例名"},
        {"attr_id": "vendor", "attr_type": "str", "attr_name": "旧厂商"},
    ]
    ag = FakeGraph()
    result = migrate._sync_added_attrs_to_existing_models(
        ag,
        {
            "security_device": existing_attrs
            + [
                {"attr_id": "rack_u_start", "attr_type": "int", "attr_name": "起始U位", "attr_group": "基本信息"},
                {"attr_id": "u_size", "attr_type": "int", "attr_name": "占用U数", "attr_group": "基本信息"},
            ]
        },
        {"security_device": {"_id": "n1", "model_id": "security_device", "attrs": json.dumps(existing_attrs)}},
    )
    written = json.loads(next(call for call in ag.calls if call[0] == "set_entity_properties")[1][2]["attrs"])
    by_id = {item["attr_id"]: item for item in written}
    assert result["added_attr_count"] == 2
    assert result["updated_attr_count"] == 0
    assert by_id["vendor"]["attr_name"] == "旧厂商"
    assert "rack_u_start" in by_id
    assert "u_size" in by_id


def test_builtin_init_creates_missing_rack_contains_security_device(monkeypatch):
    from apps.cmdb.model_migrate import migrete_service

    monkeypatch.setattr(
        migrete_service.ModelMigrate,
        "get_model_config",
        lambda self: {
            "models": [{"model_id": "rack"}, {"model_id": "security_device"}],
            "asso-rack": [
                {
                    "src_model_id": "rack",
                    "dst_model_id": "security_device",
                    "asst_id": "contains",
                    "mapping": "1:n",
                    "quick_filter": True,
                }
            ],
        },
    )
    monkeypatch.setattr(migrete_service, "get_default_group_id", lambda: [1])
    migrate = migrete_service.ModelMigrate(file_source=None, is_pre=True)
    fake = _patch_graph(
        monkeypatch,
        "apps.cmdb.model_migrate.migrete_service",
        query_entity=([{"model_id": "rack", "_id": "n1"}, {"model_id": "security_device", "_id": "n2"}], 2),
        query_edge=[],
        batch_create_edge=[{"success": True}],
    )
    migrate.migrate_associations()
    asso_list = next(call for call in fake.calls if call[0] == "batch_create_edge")[1][3]
    assert asso_list[0]["model_asst_id"] == "rack_contains_security_device"
    assert asso_list[0]["mapping"] == "1:n"


@pytest.mark.django_db
def test_model_init_does_not_backfill_security_device_instances(monkeypatch):
    from apps.cmdb.constants.constants import CLASSIFICATION, INSTANCE, MODEL
    from apps.cmdb.model_migrate import migrete_service

    existing_instance = {
        "_id": "inst-sec-1",
        "model_id": "security_device",
        "inst_name": "legacy-sec",
        "inst_uuid": _uuid(88),
    }
    existing_model = {
        "_id": "n2",
        "model_id": "security_device",
        "model_name": "安全设备",
        "classification_id": "infrastructure",
        "attrs": json.dumps([{"attr_id": "inst_name", "attr_type": "str", "attr_name": "实例名"}]),
    }
    monkeypatch.setattr(
        migrete_service.ModelMigrate,
        "get_model_config",
        lambda self: {
            "models": [
                {"model_id": "rack", "model_name": "机柜", "classification_id": "infrastructure"},
                {"model_id": "security_device", "model_name": "安全设备", "classification_id": "infrastructure"},
            ],
            "attr-rack": [{"attr_id": "inst_name", "attr_type": "str", "attr_name": "实例名"}],
            "attr-security_device": [
                {"attr_id": "inst_name", "attr_type": "str", "attr_name": "实例名"},
                {"attr_id": "rack_u_start", "attr_type": "int", "attr_name": "起始U位", "attr_group": "基本信息"},
                {"attr_id": "u_size", "attr_type": "int", "attr_name": "占用U数", "attr_group": "基本信息"},
            ],
            "asso-rack": [
                {
                    "src_model_id": "rack",
                    "dst_model_id": "security_device",
                    "asst_id": "contains",
                    "mapping": "1:n",
                    "quick_filter": True,
                }
            ],
        },
    )
    monkeypatch.setattr(migrete_service, "get_default_group_id", lambda: [1])
    monkeypatch.setattr(migrete_service.ExcludeFieldsCache, "refresh_cache", classmethod(lambda cls: True))
    monkeypatch.setattr(migrete_service.ExcludeFieldsCache, "invalidate_models", classmethod(lambda cls, model_ids: True))

    def query_entity(label, *args, **kwargs):
        if label == MODEL:
            return (
                [
                    {
                        "_id": "n1",
                        "model_id": "rack",
                        "model_name": "机柜",
                        "classification_id": "infrastructure",
                        "attrs": "[]",
                    },
                    existing_model,
                ],
                2,
            )
        if label == CLASSIFICATION:
            return ([{"_id": "c1", "classification_id": "infrastructure"}], 1)
        if label == INSTANCE:
            return ([dict(existing_instance)], 1)
        return ([], 0)

    fake = _patch_graph(
        monkeypatch,
        "apps.cmdb.model_migrate.migrete_service",
        query_entity=query_entity,
        query_edge=[],
        batch_create_edge=[{"success": True}],
        set_entity_properties=True,
    )
    migrate = migrete_service.ModelMigrate(file_source=None, is_pre=True)
    migrate.migrate_models()
    migrate.migrate_associations()

    instance_writes = [
        call
        for call in fake.calls
        if call[0] in {"set_entity_properties", "batch_create_entity", "batch_create_edge"}
        and call[1]
        and call[1][0] in {INSTANCE, "instance_association"}
    ]
    assert instance_writes == []
    assert existing_instance == {
        "_id": "inst-sec-1",
        "model_id": "security_device",
        "inst_name": "legacy-sec",
        "inst_uuid": _uuid(88),
    }
    model_attr_writes = [
        call
        for call in fake.calls
        if call[0] == "set_entity_properties" and call[1] and call[1][0] == MODEL and isinstance(call[1][2], dict) and "attrs" in call[1][2]
    ]
    written_ids = set()
    for call in model_attr_writes:
        written_ids.update(item["attr_id"] for item in json.loads(call[1][2]["attrs"]))
    assert "rack_u_start" in written_ids
    assert "u_size" in written_ids
    asso_list = next(call for call in fake.calls if call[0] == "batch_create_edge")[1][3]
    assert asso_list[0]["model_asst_id"] == "rack_contains_security_device"


def _place_env(monkeypatch, *, allowed, captured, existing=None, related=None, placed=None, extra_models=None, extra_associations=None):
    _install_passthrough_rack_lock(monkeypatch)
    allowed_ids = set(allowed)
    associations = [_contains(model_id) for model_id in allowed_ids]
    associations.extend(extra_associations or [])
    models = {model_id: _model(model_id, ["rack_u_start", "u_size"]) for model_id in allowed_ids}
    models.update(extra_models or {})
    _patch_model_graph(monkeypatch, associations, models)
    monkeypatch.setattr(
        "apps.cmdb.services.rack_room.get_rack_layout",
        lambda *a, **k: {"rack": {"u_count": 42}, "placed": list(placed or [])},
    )

    class InstanceManage:
        @staticmethod
        def instance_create(model_id, payload, operator, allowed_org_ids=None, **_extra):
            captured["create"] = {"model_id": model_id, "payload": payload}
            return {"_id": 21, "inst_uuid": "dev-new", "model_id": model_id, **payload}

        @staticmethod
        def instance_update(user_groups, roles, inst_id, update_attr, operator, allowed_org_ids=None, **_extra):
            captured["update"] = update_attr
            return {**(existing or {}), **update_attr}

        @staticmethod
        def instance_association_create(data, operator):
            captured["assoc"] = data

        @staticmethod
        def instance_association_map(model_id, inst_ids, related_model=None):
            if related is None:
                return {}
            return {int(inst_ids[0]): list(related)}

        @staticmethod
        def instance_association_delete_by_key(**kwargs):
            captured["delete"] = kwargs

    monkeypatch.setattr("apps.cmdb.services.instance.InstanceManage", InstanceManage)


def _place_create(model_id, u_start=5, u_size=2):
    return execute_layout_action(
        action=ACTION_PLACE_CREATE,
        scope="rack",
        container={"_id": 9, "model_id": "rack", "inst_uuid": "rack-9", "u_count": 42},
        operator="bob",
        allowed_org_ids=[1],
        user_groups=[],
        roles=[],
        model_id=model_id,
        instance_info={"inst_name": "dev"},
        u_start=u_start,
        u_size=u_size,
    )


def test_place_create_security_device_writes_u_and_association(monkeypatch):
    captured = {}
    _place_env(monkeypatch, allowed={"security_device"}, captured=captured)
    result = _place_create("security_device", u_start=8, u_size=2)
    assert result["action"] == ACTION_PLACE_CREATE
    assert captured["create"]["payload"]["rack_u_start"] == 8
    assert captured["create"]["payload"]["u_size"] == 2
    assert captured["assoc"]["model_asst_id"] == "rack_contains_security_device"


def test_place_existing_security_device_writes_u_and_association(monkeypatch):
    captured = {}
    existing = {"_id": 21, "inst_uuid": "sec-1", "model_id": "security_device", "u_size": 2}
    _place_env(monkeypatch, allowed={"security_device"}, captured=captured, existing=existing)
    result = execute_layout_action(
        action=ACTION_PLACE_EXISTING,
        scope="rack",
        container={"_id": 9, "model_id": "rack", "inst_uuid": "rack-9", "u_count": 42},
        operator="bob",
        allowed_org_ids=[1],
        user_groups=[],
        roles=[],
        existing=existing,
        u_start=6,
        u_size=2,
    )
    assert result["action"] == ACTION_PLACE_EXISTING
    assert captured["update"] == {"rack_u_start": 6, "u_size": 2}
    assert captured["assoc"]["model_asst_id"] == "rack_contains_security_device"


def test_place_custom_model_uses_rack_contains_custom_association(monkeypatch):
    captured = {}
    _place_env(monkeypatch, allowed={"custom_pdu"}, captured=captured)
    _place_create("custom_pdu")
    assert captured["assoc"]["model_asst_id"] == "rack_contains_custom_pdu"

    existing = {"_id": 22, "inst_uuid": "pdu-1", "model_id": "custom_pdu", "u_size": 1}
    captured_existing = {}
    _place_env(monkeypatch, allowed={"custom_pdu"}, captured=captured_existing, existing=existing)
    execute_layout_action(
        action=ACTION_PLACE_EXISTING,
        scope="rack",
        container={"_id": 9, "model_id": "rack", "inst_uuid": "rack-9", "u_count": 42},
        operator="bob",
        allowed_org_ids=[1],
        user_groups=[],
        roles=[],
        existing=existing,
        u_start=3,
        u_size=1,
    )
    assert captured_existing["assoc"]["model_asst_id"] == "rack_contains_custom_pdu"


@pytest.mark.parametrize(
    "model_id,extra_models,extra_associations",
    [
        ("host", {"host": _model("host", ["inst_name"])}, []),
        ("custom_no_u", {"custom_no_u": _model("custom_no_u", ["inst_name"])}, [_contains("custom_no_u")]),
        ("custom_no_asso", {"custom_no_asso": _model("custom_no_asso", ["rack_u_start", "u_size"])}, []),
    ],
)
def test_place_rejects_ineligible_models_without_writes(monkeypatch, model_id, extra_models, extra_associations):
    captured = {}
    _place_env(
        monkeypatch,
        allowed={"security_device"},
        captured=captured,
        extra_models=extra_models,
        extra_associations=extra_associations,
    )
    with pytest.raises(RackRoomEditError, match="不能放置"):
        _place_create(model_id)
    assert captured == {}


def test_candidates_accept_placeable_models_and_keep_status(monkeypatch):
    _patch_model_graph(
        monkeypatch,
        [_contains("security_device"), _contains("custom_pdu")],
        {
            "security_device": _model("security_device", ["rack_u_start", "u_size"], "安全设备"),
            "custom_pdu": _model("custom_pdu", ["rack_u_start", "u_size"], "配电单元"),
        },
    )

    class InstanceManage:
        @staticmethod
        def instance_list(**kwargs):
            model_id = kwargs["model_id"]
            return (
                [
                    {"_id": 1, "inst_uuid": "a", "inst_name": "free", "model_id": model_id, "u_size": 1},
                    {"_id": 2, "inst_uuid": "b", "inst_name": "other", "model_id": model_id, "rack_u_start": 2, "u_size": 1},
                    {"_id": 3, "inst_uuid": "c", "inst_name": "here", "model_id": model_id, "rack_u_start": 4, "u_size": 1},
                ],
                3,
            )

        @staticmethod
        def instance_association_map(model_id, inst_ids, related_model=None):
            return {1: [], 2: [8], 3: [9]}

    monkeypatch.setattr("apps.cmdb.services.instance.InstanceManage", InstanceManage)
    for model_id in ("security_device", "custom_pdu"):
        result = list_layout_candidates(
            scope="rack",
            container={"_id": 9, "model_id": "rack"},
            model_id=model_id,
            permission_map={},
        )
        statuses = {item["inst_uuid"]: item["status"] for item in result["items"]}
        assert statuses["a"] == CANDIDATE_SELECTABLE
        assert statuses["b"] == CANDIDATE_OCCUPIED
        assert "c" not in statuses


def test_candidates_reject_ineligible_model(monkeypatch):
    _patch_model_graph(monkeypatch, [], {"host": _model("host", ["inst_name"])})
    with pytest.raises(RackRoomEditError, match="不能放置"):
        list_layout_candidates(
            scope="rack",
            container={"_id": 9, "model_id": "rack"},
            model_id="host",
            permission_map={},
        )


def test_placeable_device_still_rejects_overlap_overflow_and_other_rack(monkeypatch):
    captured = {}
    occupied = [{"inst_id": "sw-1", "model_id": "switch", "rack_u_start": 10, "u_size": 2}]
    existing = {"_id": 21, "inst_uuid": "sec-1", "model_id": "security_device", "u_size": 2}
    _place_env(monkeypatch, allowed={"security_device"}, captured=captured, existing=existing, placed=occupied)
    with pytest.raises(RackRoomEditError, match="重叠"):
        execute_layout_action(
            action=ACTION_PLACE_EXISTING,
            scope="rack",
            container={"_id": 9, "model_id": "rack", "inst_uuid": "rack-9", "u_count": 42},
            operator="bob",
            allowed_org_ids=[1],
            user_groups=[],
            roles=[],
            existing=existing,
            u_start=10,
            u_size=2,
        )
    with pytest.raises(RackRoomEditError, match="超出"):
        execute_layout_action(
            action=ACTION_PLACE_EXISTING,
            scope="rack",
            container={"_id": 9, "model_id": "rack", "inst_uuid": "rack-9", "u_count": 42},
            operator="bob",
            allowed_org_ids=[1],
            user_groups=[],
            roles=[],
            existing=existing,
            u_start=41,
            u_size=3,
        )
    captured_other = {}
    _place_env(
        monkeypatch,
        allowed={"security_device"},
        captured=captured_other,
        existing=existing,
        related=[8],
    )
    with pytest.raises(RackRoomEditError, match="其他机柜"):
        execute_layout_action(
            action=ACTION_PLACE_EXISTING,
            scope="rack",
            container={"_id": 9, "model_id": "rack", "inst_uuid": "rack-9", "u_count": 42},
            operator="bob",
            allowed_org_ids=[1],
            user_groups=[],
            roles=[],
            existing=existing,
            u_start=1,
            u_size=2,
        )
    assert captured_other.get("update") is None


@pytest.mark.parametrize("model_id", ["security_device", "custom_pdu"])
def test_unplace_placeable_device_clears_start_keeps_u_size(monkeypatch, model_id):
    captured = {}
    existing = {
        "_id": 11,
        "inst_uuid": "dev-1",
        "model_id": model_id,
        "rack_u_start": 10,
        "u_size": 2,
        "inst_name": "dev",
    }
    _place_env(monkeypatch, allowed={model_id}, captured=captured, existing=existing, related=[9])
    result = execute_layout_action(
        action=ACTION_UNPLACE,
        scope="rack",
        container={"_id": 9, "model_id": "rack", "inst_uuid": "rack-9", "u_count": 42},
        operator="bob",
        allowed_org_ids=[1],
        user_groups=[],
        roles=[],
        existing=existing,
    )
    assert result["action"] == ACTION_UNPLACE
    assert captured["update"] == {"rack_u_start": ""}
    assert "u_size" not in captured["update"]
    assert captured["delete"]["model_asst_id"] == f"rack_contains_{model_id}"


def _assoc(src_model, dst_model, asst, ids):
    return {
        "src_model_id": src_model,
        "dst_model_id": dst_model,
        "model_asst_id": f"{src_model}_{asst}_{dst_model}",
        "asst_id": asst,
        "inst_list": [{"_id": i} for i in ids],
    }


def _patch_rack_layout_instances(monkeypatch, devices):
    monkeypatch.setattr(
        rack_room.InstanceManage,
        "query_entity_by_id",
        lambda rack_id: {"_id": 5, "inst_uuid": _uuid(5), "inst_name": "A03", "model_id": "rack", "u_count": 42},
    )
    monkeypatch.setattr(
        rack_room.InstanceManage,
        "instance_association_instance_list",
        lambda *a, **k: [_assoc("rack", device["model_id"], "contains", [device["_id"]]) for device in devices],
    )
    monkeypatch.setattr(
        rack_room.InstanceManage,
        "_query_instance_map_by_ids",
        lambda ids: {device["_id"]: device for device in devices},
    )
    monkeypatch.setattr(rack_room.InstanceManage, "_has_topology_view_permission", lambda *a, **k: True)


def test_rack_layout_shows_placed_and_unplaced_security_device(monkeypatch):
    placed = {
        "_id": 10,
        "inst_uuid": _uuid(10),
        "inst_name": "fw-a",
        "model_id": "security_device",
        "rack_u_start": 4,
        "u_size": 2,
    }
    unplaced_start = {
        "_id": 11,
        "inst_uuid": _uuid(11),
        "inst_name": "fw-b",
        "model_id": "security_device",
        "rack_u_start": None,
        "u_size": 2,
    }
    unplaced_size = {
        "_id": 12,
        "inst_uuid": _uuid(12),
        "inst_name": "fw-c",
        "model_id": "security_device",
        "rack_u_start": 8,
        "u_size": None,
    }
    _patch_rack_layout_instances(monkeypatch, [placed, unplaced_start, unplaced_size])
    monkeypatch.setattr(
        rack_placeable,
        "list_rack_placeable_models",
        lambda: [{"model_id": "security_device", "model_name": "安全设备"}],
    )
    out = rack_room.get_rack_layout(5, permission_map={"x": 1}, user=None)
    assert [item["inst_uuid"] for item in out["placed"]] == [_uuid(10)]
    assert out["placed"][0]["rack_u_start"] == 4
    assert out["placed"][0]["u_end"] == 5
    assert out["placed"][0]["model_name"] == "安全设备"
    assert {item["inst_uuid"] for item in out["unplaced"]} == {_uuid(11), _uuid(12)}


def test_rack_layout_shows_custom_placeable_model(monkeypatch):
    device = {
        "_id": 10,
        "inst_uuid": _uuid(10),
        "inst_name": "pdu-1",
        "model_id": "custom_pdu",
        "rack_u_start": 2,
        "u_size": 1,
    }
    _patch_rack_layout_instances(monkeypatch, [device])
    monkeypatch.setattr(
        rack_placeable,
        "list_rack_placeable_models",
        lambda: [{"model_id": "custom_pdu", "model_name": "配电单元"}],
    )
    out = rack_room.get_rack_layout(5, permission_map={"x": 1}, user=None)
    assert out["placed"][0]["model_id"] == "custom_pdu"
    assert out["placed"][0]["model_name"] == "配电单元"


def test_rack_layout_hides_devices_when_model_loses_eligibility(monkeypatch):
    missing_asso = {
        "_id": 10,
        "inst_uuid": _uuid(10),
        "inst_name": "pdu-1",
        "model_id": "custom_pdu",
        "rack_u_start": 2,
        "u_size": 1,
    }
    missing_u = {
        "_id": 11,
        "inst_uuid": _uuid(11),
        "inst_name": "custom-1",
        "model_id": "custom_net",
        "rack_u_start": 6,
        "u_size": 1,
    }
    _patch_rack_layout_instances(monkeypatch, [missing_asso, missing_u])
    _patch_model_graph(
        monkeypatch,
        [_contains("custom_net")],
        {
            "custom_pdu": _model("custom_pdu", ["rack_u_start", "u_size"], "配电单元"),
            "custom_net": _model("custom_net", ["u_size"], "自定义网络"),
        },
    )
    out = rack_room.get_rack_layout(5, permission_map={"x": 1}, user=None)
    assert out["placed"] == []
    assert out["unplaced"] == []
    assert missing_asso["rack_u_start"] == 2
    assert missing_asso["u_size"] == 1
    assert missing_u["rack_u_start"] == 6
    assert missing_u["u_size"] == 1


def test_room_occupancy_and_3d_ignore_ineligible_models(monkeypatch):
    rack = {
        "_id": 5,
        "inst_uuid": _uuid(5),
        "inst_name": "A03",
        "model_id": "rack",
        "location": "A01",
        "u_count": 10,
        "datacenter_type": "1",
    }
    switch = {"_id": 10, "inst_uuid": _uuid(10), "model_id": "switch", "rack_u_start": 1, "u_size": 2}
    host = {"_id": 11, "inst_uuid": _uuid(11), "model_id": "host", "rack_u_start": 4, "u_size": 2}
    instances = {_uuid(5): rack, _uuid(10): switch, _uuid(11): host}

    class Client:
        def query_edge(self, _label, query):
            src_model = next(item["value"] for item in query if item["field"] == "src_model_id")
            if src_model == "server_room":
                return [{"src_inst_uuid": _uuid(7), "dst_inst_uuid": _uuid(5), "dst_model_id": "rack"}]
            return [
                {"src_inst_uuid": _uuid(5), "dst_inst_uuid": _uuid(10)},
                {"src_inst_uuid": _uuid(5), "dst_inst_uuid": _uuid(11)},
            ]

    context = type("C", (), {"__enter__": lambda self: Client(), "__exit__": lambda self, *a: False})()
    monkeypatch.setattr(rack_room.InstanceManage, "query_entity_by_id", lambda room_id: {"_id": 7, "inst_uuid": _uuid(7), "model_id": "server_room"})
    monkeypatch.setattr(
        rack_placeable,
        "list_rack_placeable_models",
        lambda: [{"model_id": "switch", "model_name": "交换机"}],
    )
    with (
        patch("apps.cmdb.services.instance_scope.GraphClient", return_value=context),
        patch(
            "apps.cmdb.services.instance_scope.InstanceManage.query_entity_by_uuids",
            side_effect=lambda uuids: [instances[item] for item in uuids if item in instances],
        ),
        patch("apps.cmdb.services.instance_scope.InstanceManage._has_topology_view_permission", return_value=True),
    ):
        layout = rack_room.get_room_layout(7, permission_map={"x": 1}, user=None)
    assert layout["racks"][0]["used_u"] == 2

    rack_uuid = _uuid(5)
    device_rows = [
        {"_id": 10, "inst_uuid": _uuid(10), "inst_name": "sw", "model_id": "switch", "rack_u_start": 1, "u_size": 2},
        {"_id": 11, "inst_uuid": _uuid(11), "inst_name": "host", "model_id": "host", "rack_u_start": 4, "u_size": 2},
    ]
    graph_client = type("G", (), {})()
    graph_client.query_edge = lambda *a, **k: [
        {"src_inst_uuid": rack_uuid, "dst_inst_uuid": _uuid(10)},
        {"src_inst_uuid": rack_uuid, "dst_inst_uuid": _uuid(11)},
    ]
    graph_context = type("C", (), {"__enter__": lambda self: graph_client, "__exit__": lambda self, *a: False})()
    monkeypatch.setattr(rack_room.InstanceManage, "query_entity_by_ids", lambda ids: [rack])
    monkeypatch.setattr(
        rack_room.InstanceManage,
        "query_entity_by_uuids",
        lambda uuids: [rack] if rack_uuid in uuids else device_rows,
    )
    monkeypatch.setattr(rack_room.InstanceManage, "_has_topology_view_permission", lambda *a, **k: True)
    monkeypatch.setattr(
        rack_placeable,
        "list_rack_placeable_models",
        lambda: [{"model_id": "switch", "model_name": "交换机"}],
    )
    with patch("apps.cmdb.services.instance_scope.GraphClient", return_value=graph_context):
        summaries = rack_room.get_room3d_rack_device_summaries([rack_uuid], permission_map={"x": 1})
    assert summaries[rack_uuid]["device_count"] == 1
    assert summaries[rack_uuid]["devices"][0]["model_id"] == "switch"


def test_original_five_models_keep_layout_overlap_and_overflow(monkeypatch):
    devices = [
        {"_id": 10, "inst_uuid": _uuid(10), "inst_name": "sw", "model_id": "switch", "rack_u_start": 41, "u_size": 2},
        {"_id": 11, "inst_uuid": _uuid(11), "inst_name": "rt", "model_id": "router", "rack_u_start": 42, "u_size": 2},
        {"_id": 12, "inst_uuid": _uuid(12), "inst_name": "fw", "model_id": "firewall", "rack_u_start": 1, "u_size": 1},
        {"_id": 13, "inst_uuid": _uuid(13), "inst_name": "lb", "model_id": "loadbalance", "rack_u_start": 3, "u_size": 1},
        {"_id": 14, "inst_uuid": _uuid(14), "inst_name": "ps", "model_id": "physcial_server", "rack_u_start": 5, "u_size": 2},
    ]
    _patch_rack_layout_instances(monkeypatch, devices)
    monkeypatch.setattr(
        rack_placeable,
        "list_rack_placeable_models",
        lambda: [
            {"model_id": "switch", "model_name": "交换机"},
            {"model_id": "router", "model_name": "路由器"},
            {"model_id": "firewall", "model_name": "防火墙"},
            {"model_id": "loadbalance", "model_name": "负载均衡"},
            {"model_id": "physcial_server", "model_name": "物理服务器"},
        ],
    )
    out = rack_room.get_rack_layout(5, permission_map={"x": 1}, user=None)
    placed = {item["model_id"]: item for item in out["placed"]}
    assert set(placed) == set(ORIGINAL_FIVE)
    assert placed["switch"]["overflow"] is False
    assert placed["switch"]["u_end"] == 42
    assert placed["router"]["overflow"] is True
    assert placed["router"]["u_end"] == 43
    assert placed["firewall"]["u_end"] == 1
    assert placed["loadbalance"]["u_end"] == 3
    assert placed["physcial_server"]["u_end"] == 6
    assert any(set(pair) == {_uuid(10), _uuid(11)} for pair in out["overlaps"])


def test_rack_layout_still_filters_devices_without_view_permission(monkeypatch):
    device = {
        "_id": 10,
        "inst_uuid": _uuid(10),
        "inst_name": "sw",
        "model_id": "switch",
        "rack_u_start": 1,
        "u_size": 1,
    }
    _patch_rack_layout_instances(monkeypatch, [device])
    monkeypatch.setattr(rack_room.InstanceManage, "_has_topology_view_permission", lambda *a, **k: False)
    monkeypatch.setattr(
        rack_placeable,
        "list_rack_placeable_models",
        lambda: [{"model_id": "switch", "model_name": "交换机"}],
    )
    out = rack_room.get_rack_layout(5, permission_map={"x": 1}, user=None)
    assert out["placed"] == []
    assert out["unplaced"] == []


def test_room_scope_drops_ineligible_rack_devices(monkeypatch):
    room = _uuid(7)
    rack = _uuid(5)
    switch = _uuid(10)
    host = _uuid(11)
    instances = {
        rack: {"inst_uuid": rack, "model_id": "rack", "inst_name": "A01"},
        switch: {"inst_uuid": switch, "model_id": "switch", "inst_name": "sw", "rack_u_start": 1, "u_size": 1},
        host: {"inst_uuid": host, "model_id": "host", "inst_name": "h1", "rack_u_start": 3, "u_size": 1},
    }

    class Client:
        def query_edge(self, _label, query):
            src_model = next(item["value"] for item in query if item["field"] == "src_model_id")
            if src_model == "server_room":
                return [{"src_inst_uuid": room, "dst_inst_uuid": rack, "dst_model_id": "rack"}]
            return [
                {"src_inst_uuid": rack, "dst_inst_uuid": switch},
                {"src_inst_uuid": rack, "dst_inst_uuid": host},
            ]

    context = type("C", (), {"__enter__": lambda self: Client(), "__exit__": lambda self, *a: False})()
    monkeypatch.setattr(
        rack_placeable,
        "list_rack_placeable_models",
        lambda: [{"model_id": "switch", "model_name": "交换机"}],
    )
    with (
        patch("apps.cmdb.services.instance_scope.GraphClient", return_value=context),
        patch(
            "apps.cmdb.services.instance_scope.InstanceManage.query_entity_by_uuids",
            side_effect=lambda uuids: [instances[item] for item in uuids if item in instances],
        ),
        patch("apps.cmdb.services.instance_scope.InstanceManage._has_topology_view_permission", return_value=True),
    ):
        scope = resolve_room_rack_devices(room, permission_map={"x": 1}, user=None)
    assert [item["inst_uuid"] for item in scope.devices_by_rack_uuid[rack]] == [switch]


@pytest.mark.parametrize("model_id", ORIGINAL_FIVE)
def test_original_five_models_still_place_create(monkeypatch, model_id):
    captured = {}
    _place_env(monkeypatch, allowed=set(ORIGINAL_FIVE), captured=captured)
    _place_create(model_id, u_start=1, u_size=1)
    assert captured["create"]["model_id"] == model_id
    assert captured["assoc"]["model_asst_id"] == f"rack_contains_{model_id}"


@pytest.mark.parametrize("model_id", ORIGINAL_FIVE)
def test_original_five_models_still_place_existing_and_reject_conflict(monkeypatch, model_id):
    captured = {}
    existing = {"_id": 21, "inst_uuid": "dev-1", "model_id": model_id, "u_size": 1}
    _place_env(monkeypatch, allowed=set(ORIGINAL_FIVE), captured=captured, existing=existing)
    result = execute_layout_action(
        action=ACTION_PLACE_EXISTING,
        scope="rack",
        container={"_id": 9, "model_id": "rack", "inst_uuid": "rack-9", "u_count": 42},
        operator="bob",
        allowed_org_ids=[1],
        user_groups=[],
        roles=[],
        existing=existing,
        u_start=4,
        u_size=1,
    )
    assert result["action"] == ACTION_PLACE_EXISTING
    assert captured["update"] == {"rack_u_start": 4, "u_size": 1}
    assert captured["assoc"]["model_asst_id"] == f"rack_contains_{model_id}"

    captured_conflict = {}
    occupied = [{"inst_id": "other", "model_id": "switch", "rack_u_start": 10, "u_size": 2}]
    _place_env(
        monkeypatch,
        allowed=set(ORIGINAL_FIVE),
        captured=captured_conflict,
        existing=existing,
        placed=occupied,
    )
    with pytest.raises(RackRoomEditError, match="重叠"):
        execute_layout_action(
            action=ACTION_PLACE_EXISTING,
            scope="rack",
            container={"_id": 9, "model_id": "rack", "inst_uuid": "rack-9", "u_count": 42},
            operator="bob",
            allowed_org_ids=[1],
            user_groups=[],
            roles=[],
            existing=existing,
            u_start=10,
            u_size=1,
        )
    assert captured_conflict.get("update") is None
