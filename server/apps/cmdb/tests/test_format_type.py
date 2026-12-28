"""CMDB 查询条件格式化覆盖测试。

对照 specs/capabilities/legacy-prd-cmdb-搜索.md：查询参数按类型(str/int/list/id/time/bool)编译为 Cypher 条件片段。
"""

import pytest

from apps.cmdb.graph import format_type as ft
from apps.core.exceptions.base_app_exception import BaseAppException

# --------------------------------------------------------------------------
# 直接拼接版本（FORMAT_TYPE）
# --------------------------------------------------------------------------


def test_format_bool():
    assert ft.format_bool({"field": "active", "value": True}) == "n.active = True"


def test_format_bool_false_includes_missing_property():
    assert ft.format_bool({"field": "auto_collect", "value": False}) == "(n.auto_collect = False OR n.auto_collect IS NULL)"


def test_format_bool_params_false_includes_missing_property():
    collector = ft.ParameterCollector()
    out = ft.format_bool_params({"field": "auto_collect", "value": False}, collector)
    assert out == "(n.auto_collect = $bool1 OR n.auto_collect IS NULL)"
    assert collector.get_params() == {"bool1": False}


def test_format_bool_params_true_stays_equality():
    collector = ft.ParameterCollector()
    out = ft.format_bool_params({"field": "auto_collect", "value": True}, collector)
    assert out == "n.auto_collect = $bool1"
    assert collector.get_params() == {"bool1": True}


def test_format_time():
    out = ft.format_time({"field": "ts", "start": "2026-01-01", "end": "2026-01-02"})
    assert "n.ts >= '2026-01-01'" in out and "n.ts <= '2026-01-02'" in out


def test_format_str_eq_neq():
    assert ft.format_str_eq({"field": "name", "value": "host"}) == "n.name = 'host'"
    assert ft.format_str_neq({"field": "name", "value": "host"}) == "n.name <> 'host'"


def test_format_str_contains_like():
    assert ft.format_str_contains({"field": "name", "value": "h"}) == "n.name =~ '.*h.*'"
    assert ft.format_str_like({"field": "name", "value": "h"}) == "n.name contains 'h'"


def test_format_str_in_user_in():
    assert ft.format_str_in({"field": "name", "value": ["a", "b"]}) == "n.name IN ['a', 'b']"
    assert ft.format_user_in({"field": "owner", "value": ["u"]}) == "n.owner IN ['u']"


def test_format_int_ops():
    assert ft.format_int_eq({"field": "c", "value": 1}) == "n.c = 1"
    assert ft.format_int_gt({"field": "c", "value": 1}) == "n.c > 1"
    assert ft.format_int_lt({"field": "c", "value": 1}) == "n.c < 1"
    assert ft.format_int_neq({"field": "c", "value": 1}) == "n.c <> 1"
    assert ft.format_int_in({"field": "c", "value": [1, 2]}) == "n.c IN [1, 2]"


def test_format_list_in():
    assert ft.format_list_in({"field": "tags", "value": [2, 5]}) == "(2 IN n.tags AND 5 IN n.tags)"
    assert ft.format_list_in({"field": "tags", "value": []}) == "false"
    assert ft.format_list_in({"field": "tags", "value": "bad"}) == "false"


def test_format_list_any():
    assert ft.format_list_any({"field": "tags", "value": [2, 5]}) == "(2 IN n.tags OR 5 IN n.tags)"
    assert ft.format_list_any({"field": "tags", "value": []}) == "false"


def test_format_list_none():
    assert ft.format_list_none({"field": "tags", "value": ["a", "b"]}) == "(NOT ('a' IN n.tags) AND NOT ('b' IN n.tags))"
    collector = ft.ParameterCollector()
    assert ft.format_list_none_params({"field": "tags", "value": ["a"]}, collector).startswith("NONE(")


def test_format_id_eq_in():
    assert ft.format_id_eq({"value": 115}) == "ID(n) = 115"
    assert ft.format_id_in({"value": [115, 116]}) == "ID(n) IN [115, 116]"
    assert ft.id_eq({"value": 1}) == "id(n) = 1"
    assert ft.id_in({"value": [1, 2]}) == "id(n) IN [1, 2]"


def test_compile_tag_exact_match_query():
    assert ft.compile_tag_exact_match_query("tags", []) == []
    out = ft.compile_tag_exact_match_query("tags", ["a", "b"])
    assert out and out[0]["field"] == "tags"


def test_format_type_map_complete():
    expected = {
        "bool",
        "time",
        "str=",
        "str<>",
        "str*",
        "str[]",
        "user[]",
        "int=",
        "int>",
        "int<",
        "int<>",
        "int[]",
        "id=",
        "id[]",
        "list[]",
        "list_any[]",
        "list_none[]",
    }
    assert expected <= set(ft.FORMAT_TYPE.keys())


# --------------------------------------------------------------------------
# 参数化版本（FORMAT_TYPE_PARAMS）
# --------------------------------------------------------------------------


def test_parameter_collector():
    c = ft.ParameterCollector()
    p1 = c.add_param("v1")
    p2 = c.add_param("v2", prefix="x")
    assert p1 == "$p1"
    assert p2 == "$x2"
    assert c.get_params() == {"p1": "v1", "x2": "v2"}
    c.reset()
    assert c.get_params() == {}


def test_format_str_eq_params():
    c = ft.ParameterCollector()
    out = ft.format_str_eq_params({"field": "name", "value": "host"}, c)
    assert out.startswith("n.name = $")
    assert "host" in c.get_params().values()


def test_format_int_eq_params():
    c = ft.ParameterCollector()
    out = ft.format_int_eq_params({"field": "c", "value": 5}, c)
    assert "n.c = $" in out
    assert 5 in c.get_params().values()


def test_format_list_in_params(monkeypatch):
    monkeypatch.setenv("FALKORDB_HOST", "localhost")
    c = ft.ParameterCollector()
    out = ft.format_list_in_params({"field": "tags", "value": [1, 2]}, c)
    assert "n.tags" in out
    assert "CASE typeof(n.tags) WHEN 'List' THEN n.tags ELSE [n.tags] END" in out


def test_format_list_in_params_neo4j(monkeypatch):
    monkeypatch.setenv("FALKORDB_HOST", "")
    c = ft.ParameterCollector()
    out = ft.format_list_in_params({"field": "tags", "value": [1, 2]}, c)
    assert "typeof" not in out
    assert "CASE WHEN n.tags IS NULL THEN [] ELSE n.tags END" in out


def test_format_list_any_params_accepts_string_or_list_field(monkeypatch):
    monkeypatch.setenv("FALKORDB_HOST", "localhost")
    c = ft.ParameterCollector()
    out = ft.format_list_any_params({"field": "tag", "value": ["env:test"]}, c)
    assert out.startswith("ANY(")
    assert "CASE typeof(n.tag) WHEN 'List' THEN n.tag ELSE [n.tag] END" in out
    assert ["env:test"] in c.get_params().values()


def test_format_id_eq_params():
    c = ft.ParameterCollector()
    out = ft.format_id_eq_params({"value": 5}, c)
    assert "ID(n) = $" in out


def test_format_type_params_map_complete():
    assert set(ft.FORMAT_TYPE_PARAMS.keys()) == set(ft.FORMAT_TYPE.keys())


def test_compile_search_param_group_is_and_inside():
    collector = ft.ParameterCollector()
    out = ft.compile_search_param(
        {
            "type": "group",
            "op": "AND",
            "query_list": [
                {"field": "os_type", "type": "str=", "value": "Linux"},
                {"field": "env", "type": "str=", "value": "prod"},
            ],
        },
        collector=collector,
    )
    assert " AND " in out
    assert " OR " not in out
    assert "os_type" in out and "env" in out


def test_cloud_id_eq_matches_int_and_legacy_string():
    assert ft.format_int_eq({"field": "cloud", "value": 1}) == "(n.cloud = 1 OR n.cloud = '1')"
    assert ft.format_str_eq({"field": "cloud", "value": "2"}) == "(n.cloud = 2 OR n.cloud = '2')"
    assert ft.format_str_eq({"field": "cloud_id", "value": "3"}) == "(n.cloud_id = 3 OR n.cloud_id = '3')"
    assert ft.format_str_eq({"field": "name", "value": "host"}) == "n.name = 'host'"


def test_cloud_id_eq_params_matches_int_and_legacy_string():
    collector = ft.ParameterCollector()
    out = ft.format_int_eq_params({"field": "cloud", "value": 1}, collector)
    params = collector.get_params()
    assert "n.cloud = $" in out and " OR " in out
    assert 1 in params.values()
    assert "1" in params.values()

    collector = ft.ParameterCollector()
    out = ft.format_str_eq_params({"field": "cloud", "value": "7"}, collector)
    params = collector.get_params()
    assert "n.cloud = $" in out and " OR " in out
    assert 7 in params.values()
    assert "7" in params.values()


def test_coerce_cloud_id_properties_normalizes_numeric_strings():
    props = {"cloud": "1", "cloud_id": "8", "inst_name": "h"}
    assert ft.coerce_cloud_id_properties(props) == {"cloud": 1, "cloud_id": 8, "inst_name": "h"}
    assert ft.coerce_cloud_id_properties({"inst_name": "h"}) == {"inst_name": "h"}


def test_attr_values_equal_cloud_int_matches_legacy_string():
    assert ft.attr_values_equal("cloud", 1, "1") is True
    assert ft.attr_values_equal("cloud_id", "8", 8) is True
    assert ft.attr_values_equal("cloud", 1, "2") is False
    assert ft.attr_values_equal("inst_name", "1", 1) is False


@pytest.mark.parametrize(
    ("key", "operator", "prefix"),
    [
        ("str=", "=", "str"),
        ("str<>", "<>", "str"),
        ("str>", ">", "str_cursor"),
        ("str[]", "IN", "str_list"),
        ("user[]", "IN", "user_list"),
        ("time<", "<", "time"),
        ("time>", ">", "time"),
        ("int=", "=", "int"),
        ("int>", ">", "int"),
        ("int>=", ">=", "int"),
        ("int<", "<", "int"),
        ("int<=", "<=", "int"),
        ("int<>", "<>", "int"),
        ("int[]", "IN", "int_list"),
    ],
)
def test_comparison_validates_before_binding_and_keeps_value(key, operator, prefix):
    collector = ft.ParameterCollector()
    collector.add_param("previous")
    formatter = ft.FORMAT_TYPE_PARAMS[key]
    with pytest.raises(BaseAppException, match="Invalid field name"):
        formatter({"field": "invalid field"}, collector)
    with pytest.raises(KeyError, match="value"):
        formatter({"field": "asset_name"}, collector)
    assert collector.get_params() == {"p1": "previous"}

    value = ["one", "two"] if key.endswith("[]") else 0 if key.startswith("int") else "alpha"
    result = formatter({"field": "asset_name", "value": value}, collector)
    assert result == f"n.asset_name {operator} ${prefix}2"
    assert collector.get_params()[f"{prefix}2"] is value
