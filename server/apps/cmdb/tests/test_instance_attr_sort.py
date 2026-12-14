"""时间、数字、布尔、字符串字段的实例排序。

图库用例写入与页面提交一致的属性值：数字含整数、浮点和数字字符串，
时间为 YYYY-MM-DD HH:mm:ss，布尔为原生 true/false，字符串含大小写、
汉字和混入的整数，并带空值。
"""

import os
import socket
import uuid

import pytest

from apps.cmdb.display_field.cache import ExcludeFieldsCache
from apps.cmdb.graph.attr_sort import build_attr_order_clause, require_sortable_order
from apps.cmdb.graph.falkordb import FalkorDBClient
from apps.cmdb.services.instance import InstanceManage
from apps.core.exceptions.base_app_exception import ValidationAppException

ATTRS = [
    {"attr_id": "inst_name", "attr_type": "str"},
    {"attr_id": "cores", "attr_type": "int"},
    {"attr_id": "enabled", "attr_type": "bool"},
    {"attr_id": "boot_at", "attr_type": "time"},
    {"attr_id": "zone", "attr_type": "enum"},
]


def _falkordb_reachable() -> bool:
    host = os.getenv("FALKORDB_HOST", "")
    if not host:
        return False
    port = int(os.getenv("FALKORDB_PORT", "6379"))
    try:
        with socket.create_connection((host, port), timeout=3):
            return True
    except OSError:
        return False


def test_order_clause_keeps_blanks_last_and_breaks_ties_by_id():
    assert build_attr_order_clause("cores", "int", "DESC") == (" ORDER BY toFloat(n.cores) IS NULL ASC, toFloat(n.cores) DESC, ID(n) ASC")
    assert build_attr_order_clause("ratio", "float", "ASC") == (" ORDER BY toFloat(n.ratio) IS NULL ASC, toFloat(n.ratio) ASC, ID(n) ASC")
    assert "n.boot_at = ''" in build_attr_order_clause("boot_at", "time", "ASC")
    assert build_attr_order_clause("enabled", "bool", "ASC") == (" ORDER BY CASE WHEN n.enabled IS NULL THEN false ELSE n.enabled END ASC, ID(n) ASC")
    text_clause = build_attr_order_clause("label", "str", "ASC")
    assert "toString(n.label)" in text_clause
    assert "n.label IS NULL OR toString(n.label) = ''" in text_clause
    assert text_clause.endswith("ID(n) ASC")


def test_require_sortable_order_reads_model_attr_type(monkeypatch):
    monkeypatch.setattr(ExcludeFieldsCache, "get_model_attrs", staticmethod(lambda _model_id: ATTRS))

    resolved = require_sortable_order("host", "-boot_at")

    assert resolved.field == "boot_at"
    assert resolved.attr_type == "time"
    assert resolved.direction == "DESC"
    assert "ELSE n.boot_at END DESC" in resolved.clause
    assert resolved.clause.endswith("ID(n) ASC")


@pytest.mark.parametrize("order", ["zone", "-zone", "missing", "cores; DELETE"])
def test_require_sortable_order_rejects_other_fields(monkeypatch, order):
    monkeypatch.setattr(ExcludeFieldsCache, "get_model_attrs", staticmethod(lambda _model_id: ATTRS))

    with pytest.raises(ValidationAppException):
        require_sortable_order("host", order)


@pytest.fixture
def sortable_model(monkeypatch):
    model_id = "sortprobe_" + uuid.uuid4().hex[:10]
    monkeypatch.setattr(ExcludeFieldsCache, "get_model_attrs", staticmethod(lambda _model_id: ATTRS))
    client = FalkorDBClient()
    assert client.connect()
    rows = [
        {"inst_name": "neg", "cores": -2, "enabled": False, "boot_at": "2024-03-01 08:00:00"},
        {"inst_name": "zero", "cores": 0, "enabled": True, "boot_at": "2024-03-01 09:30:00"},
        {"inst_name": "floatish", "cores": 1.5, "enabled": False, "boot_at": "2024-12-31 23:59:59"},
        {"inst_name": "two_str", "cores": "2", "boot_at": ""},
        {"inst_name": "ten_str", "cores": "10", "enabled": True, "boot_at": "2025-01-01 00:00:00"},
        {"inst_name": "bad_num", "cores": "n/a"},
        {"inst_name": "empty_num", "cores": "", "enabled": False, "boot_at": "2023-01-01 00:00:00"},
    ]
    for row in rows:
        client._graph.query("CREATE (n:instance) SET n = $props", {"props": {"model_id": model_id, **row}})
    try:
        yield model_id
    finally:
        client._graph.query("MATCH (n:instance) WHERE n.model_id = $mid DETACH DELETE n", {"mid": model_id})


def _names(model_id, order, page=1, page_size=20):
    from apps.cmdb.graph.attr_sort import list_order_args

    raw_order, clause = list_order_args(model_id, order)
    rows, count = InstanceManage.instance_list(
        model_id=model_id,
        params=[],
        page=page,
        page_size=page_size,
        order=raw_order,
        order_clause=clause,
        permission_map={},
    )
    return [row["inst_name"] for row in rows], count


def _assert_order(names, expected):
    cursor = 0
    for item in expected:
        if isinstance(item, set):
            assert set(names[cursor : cursor + len(item)]) == item
            cursor += len(item)
        else:
            assert names[cursor] == item
            cursor += 1
    assert cursor == len(names)


@pytest.mark.skipif(not _falkordb_reachable(), reason="FALKORDB_HOST 不可达，跳过真实图库排序测试")
def test_number_time_and_bool_sort_real_instances(sortable_model):
    number_asc, count = _names(sortable_model, "cores")
    assert count == 7
    blanks = {"bad_num", "empty_num"}
    _assert_order(number_asc, ["neg", "zero", "floatish", "two_str", "ten_str", blanks])
    _assert_order(_names(sortable_model, "-cores")[0], ["ten_str", "two_str", "floatish", "zero", "neg", blanks])
    _assert_order(
        _names(sortable_model, "boot_at")[0],
        ["empty_num", "neg", "zero", "floatish", "ten_str", {"two_str", "bad_num"}],
    )
    _assert_order(
        _names(sortable_model, "-boot_at")[0],
        ["ten_str", "floatish", "zero", "neg", "empty_num", {"two_str", "bad_num"}],
    )
    false_group = {"neg", "floatish", "empty_num", "two_str", "bad_num"}
    _assert_order(_names(sortable_model, "enabled")[0], [false_group, {"zero", "ten_str"}])
    _assert_order(_names(sortable_model, "-enabled")[0], [{"zero", "ten_str"}, false_group])
    assert _names(sortable_model, "cores", page=2, page_size=2)[0] == ["floatish", "two_str"]


@pytest.fixture
def string_model(monkeypatch):
    model_id = "sortprobe_" + uuid.uuid4().hex[:10]
    attrs = [
        {"attr_id": "inst_name", "attr_type": "str"},
        {"attr_id": "label", "attr_type": "str"},
    ]
    monkeypatch.setattr(ExcludeFieldsCache, "get_model_attrs", staticmethod(lambda _model_id: attrs))
    client = FalkorDBClient()
    assert client.connect()
    rows = [
        {"inst_name": "two", "label": "2"},
        {"inst_name": "ten", "label": "10"},
        {"inst_name": "hundred", "label": "100"},
        {"inst_name": "upper", "label": "A"},
        {"inst_name": "lower", "label": "a"},
        {"inst_name": "shanghai", "label": "上海"},
        {"inst_name": "beijing", "label": "北京"},
        {"inst_name": "numeric", "label": 1},
        {"inst_name": "blank", "label": ""},
        {"inst_name": "missing"},
    ]
    for row in rows:
        client._graph.query("CREATE (n:instance) SET n = $props", {"props": {"model_id": model_id, **row}})
    try:
        yield model_id
    finally:
        client._graph.query("MATCH (n:instance) WHERE n.model_id = $mid DETACH DELETE n", {"mid": model_id})


@pytest.mark.skipif(not _falkordb_reachable(), reason="FALKORDB_HOST 不可达，跳过真实图库排序测试")
def test_string_sort_real_instances(string_model):
    ranked = ["numeric", "ten", "hundred", "two", "upper", "lower", "shanghai", "beijing"]
    blanks = {"blank", "missing"}
    names, count = _names(string_model, "label")
    assert count == 10
    _assert_order(names, [*ranked, blanks])
    _assert_order(_names(string_model, "-label")[0], [*reversed(ranked), blanks])
