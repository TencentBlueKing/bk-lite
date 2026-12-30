"""CMDB FalkorDB 客户端覆盖测试（fake 底层 graph，不连真实服务）。

对照 specs/capabilities/legacy-prd-cmdb-搜索.md：CQL 构建、属性转义/序列化、查询结果格式化、校验逻辑。
"""

import json
import threading
from uuid import UUID

import pytest

from apps.cmdb.display_field.cache import ExcludeFieldsCache
from apps.cmdb.graph.falkordb import FalkorDBClient, FalkorDBConnectionPool
from apps.core.exceptions.base_app_exception import BaseAppException

# --------------------------------------------------------------------------
# fake graph result
# --------------------------------------------------------------------------


class FakeNode:
    def __init__(self, node_id, labels, properties):
        self.id = node_id
        self.labels = labels
        self.properties = properties


class FakeResultSet:
    def __init__(self, header, rows):
        self.header = header  # list of (type, name) tuples
        self.result_set = rows


class FakeGraph:
    """记录最后一次查询，并返回预置结果集。"""

    def __init__(self, result=None):
        self._result = result if result is not None else FakeResultSet([], [])
        self.last_query = None
        self.last_params = None
        self.calls = []

    def query(self, cql, params=None):
        self.last_query = cql
        self.last_params = params
        self.calls.append((cql, params))
        if callable(self._result):
            return self._result(cql, params)
        return self._result


def _client(result=None):
    c = FalkorDBClient()
    c._client = object()
    c._graph = FakeGraph(result)
    return c


def _entity_result(nodes):
    rows = [[node] for node in nodes]
    return FakeResultSet([("node", "n")], rows)


# --------------------------------------------------------------------------
# 纯静态 helpers
# --------------------------------------------------------------------------


def test_escape_cql_string():
    assert FalkorDBClient.escape_cql_string("a'b") == "a\\'b"
    assert FalkorDBClient.escape_cql_string("c\\d") == "c\\\\d"
    assert FalkorDBClient.escape_cql_string(123) == 123


def test_format_properties():
    out = FalkorDBClient.format_properties({"name": "host", "count": 3})
    assert "name:'host'" in out
    assert "count:3" in out


def test_format_properties_escapes():
    out = FalkorDBClient.format_properties({"name": "it's"})
    assert "it\\'s" in out


def test_fulltext_exclude_clause_scopes_tokens():
    clause, params = ExcludeFieldsCache.fulltext_exclude_clause(["switch|sn", "bare", "laptop|sn"], parameterized=True)
    assert "n.model_id + '|' + key" in clause
    assert "NOT (" in clause
    assert "IN $fulltext_exclude_tokens" in clause
    assert "none(" not in clause
    assert params["fulltext_exclude_tokens"] == ["switch|sn", "laptop|sn"]
    literal, literal_params = ExcludeFieldsCache.fulltext_exclude_clause(["switch|sn"], parameterized=False)
    assert literal_params == {}
    assert "'switch|sn'" in literal
    assert "bare" not in literal
    assert "none(" not in literal
    assert "NOT (" in literal


def test_fulltext_exclude_clause_empty_tokens_keeps_membership_check():
    clause, params = ExcludeFieldsCache.fulltext_exclude_clause([], parameterized=True)
    assert clause == "NOT ((n.model_id + '|' + key) IN $fulltext_exclude_tokens)"
    assert params["fulltext_exclude_tokens"] == []


def test_format_properties_params():
    out = FalkorDBClient().format_properties_params({"a": 1})
    assert out == {"props": {"a": 1}}
    assert FalkorDBClient().format_properties_params({}) == {}


# --------------------------------------------------------------------------
# check helpers
# --------------------------------------------------------------------------


def test_check_unique_attr_conflict():
    check_attr_map = {"name": "名称"}
    exist = [{"name": "host1"}]
    with pytest.raises(BaseAppException):
        FalkorDBClient.check_unique_attr({"name": "host1"}, check_attr_map, exist)


def test_check_unique_attr_ok():
    FalkorDBClient.check_unique_attr({"name": "host2"}, {"name": "名称"}, [{"name": "host1"}])


def test_check_unique_attr_cloud_int_matches_legacy_string():
    with pytest.raises(BaseAppException):
        FalkorDBClient.check_unique_attr({"cloud": 1}, {"cloud": "云区域"}, [{"cloud": "1"}])


def test_check_required_attr_missing():
    c = _client()
    with pytest.raises(BaseAppException):
        c.check_required_attr({"name": ""}, {"name": "名称"})


def test_check_required_attr_ok():
    c = _client()
    c.check_required_attr({"name": "host"}, {"name": "名称"})


def test_get_editable_attr():
    c = _client()
    out = c.get_editable_attr({"a": 1, "b": 2, "c": 3}, {"a": "A", "c": "C"})
    assert out == {"a": 1, "c": 3}


def test_serialize_table_fields():
    c = _client()
    attrs = [{"attr_id": "spec", "attr_type": "table"}]
    out = c._serialize_table_fields("instance", {"spec": [{"x": 1}]}, attrs)
    assert isinstance(out["spec"], str)
    assert json.loads(out["spec"]) == [{"x": 1}]


def test_serialize_table_fields_non_instance():
    c = _client()
    props = {"spec": [{"x": 1}]}
    assert c._serialize_table_fields("model", props, [{"attr_id": "spec", "attr_type": "table"}]) == props


# --------------------------------------------------------------------------
# format_search_params / format_final_params
# --------------------------------------------------------------------------


def test_format_search_params_empty():
    c = _client()
    cond, params = c.format_search_params([])
    assert cond == ""


def test_format_search_params_str_eq():
    c = _client()
    cond, params = c.format_search_params([{"field": "name", "type": "str=", "value": "host"}])
    assert "n.name" in cond
    assert "host" in params.values()


def test_format_search_params_supports_node_id_cursor():
    c = _client()
    cond, params = c.format_search_params([{"field": "id", "type": "id>", "value": 12}])
    assert "ID(n) >" in cond
    assert 12 in params.values()


def test_format_search_params_bool_false_includes_missing_property():
    c = _client()
    cond, params = c.format_search_params([{"field": "auto_collect", "type": "bool", "value": False}])
    assert cond == "((n.auto_collect = $bool1 OR n.auto_collect IS NULL))"
    assert False in params.values()
    assert True not in params.values()


def test_format_search_params_bool_true_stays_equality():
    c = _client()
    cond, params = c.format_search_params([{"field": "auto_collect", "type": "bool", "value": True}])
    assert cond == "(n.auto_collect = $bool1)"
    assert True in params.values()


def test_format_final_params_only_permission():
    c = _client()
    assert c.format_final_params([], permission_params="n.org = 1") == "n.org = 1"


def test_format_final_params_combined():
    c = _client()
    out = c.format_final_params(
        [{"field": "name", "type": "str=", "value": "h"}],
        permission_params="n.org = 1",
    )
    assert "AND n.org = 1" in out


# --------------------------------------------------------------------------
# query_entity / by_id / by_ids（fake graph）
# --------------------------------------------------------------------------


def test_query_entity_returns_formatted_nodes():
    nodes = [FakeNode(1, ["instance"], {"inst_name": "host1", "model_id": "host"})]
    c = _client(_entity_result(nodes))
    result, count = c.query_entity(label="instance", params=[])
    assert result[0]["inst_name"] == "host1"
    assert result[0]["_id"] == 1
    assert "MATCH (n:instance)" in c._graph.last_query


def test_format_db_result_reads_list_and_tuple_column_headers():
    from apps.cmdb.graph.falkordb_format import FormatDBResult
    from apps.cmdb.services.generic_query_graph import _rows_from_falkor

    listed = FakeResultSet([[1, "value"], [1, "scanned"]], [[32, 4]])
    assert FormatDBResult(listed).headers == ["value", "scanned"]
    assert _rows_from_falkor(listed) == [{"value": 32, "scanned": 4}]
    tuples = FakeResultSet([(1, "value"), (1, "scanned")], [[None, 0]])
    assert FormatDBResult(tuples).headers == ["value", "scanned"]
    assert _rows_from_falkor(tuples) == [{"value": None, "scanned": 0}]


def test_format_db_result_coerces_legacy_string_cloud():
    from apps.cmdb.graph.falkordb_format import FormatDBResult

    node = FakeNode(1, ["instance"], {"inst_name": "h", "model_id": "host", "cloud": "1"})
    formatted = FormatDBResult(FakeResultSet([], []))._format_value(node)
    assert formatted["cloud"] == 1
    assert formatted["_id"] == 1


def test_query_entity_with_search_params():
    nodes = [FakeNode(1, ["instance"], {"inst_name": "host1"})]
    c = _client(_entity_result(nodes))
    c.query_entity(label="instance", params=[{"field": "inst_name", "type": "str=", "value": "host1"}])
    assert "WHERE" in c._graph.last_query


def test_query_entity_can_page_without_count_query():
    nodes = [FakeNode(1, ["instance"], {"inst_name": "host1"})]
    c = _client(_entity_result(nodes))

    rows, count = c.query_entity(
        label="instance",
        params=[],
        page={"skip": 0, "limit": 10},
        include_count=False,
    )

    assert len(rows) == 1
    assert count is None
    assert len(c._graph.calls) == 1
    assert "SKIP 0 LIMIT 10" in c._graph.calls[0][0]


def test_query_entity_invalid_label_raises():
    c = _client()
    with pytest.raises(BaseAppException):
        c.query_entity(label="bad label!", params=[])


def test_query_entity_by_id():
    nodes = [FakeNode(5, ["instance"], {"inst_name": "h"})]
    c = _client(_entity_result(nodes))
    out = c.query_entity_by_id(5)
    assert out["_id"] == 5


def test_query_entity_by_id_empty():
    c = _client(FakeResultSet([("node", "n")], []))
    assert c.query_entity_by_id(99) == {}


def test_query_entity_by_ids():
    nodes = [FakeNode(1, ["instance"], {"a": 1}), FakeNode(2, ["instance"], {"a": 2})]
    c = _client(_entity_result(nodes))
    out = c.query_entity_by_ids([1, 2])
    assert len(out) == 2


def test_query_entity_by_ids_invalid():
    c = _client()
    with pytest.raises(BaseAppException):
        c.query_entity_by_ids([])


# --------------------------------------------------------------------------
# set / remove properties build CQL
# --------------------------------------------------------------------------


def test_format_properties_set():
    c = _client()
    out = c.format_properties_set({"name": "host", "count": 3})
    assert "n.name" in out


def test_format_properties_remove():
    c = _client()
    out = c.format_properties_remove(["old_attr"])
    assert "old_attr" in out


def test_batch_delete_entity_builds_query():
    c = _client(FakeResultSet([], []))
    c.batch_delete_entity("instance", [1, 2])
    assert "DELETE" in c._graph.last_query.upper()


def test_entity_count_empty_params():
    # entity_count 在无结果时返回空
    c = _client(FakeResultSet([("count", "c")], []))
    result = c.entity_count("instance", group_by_attr="model_id")
    assert isinstance(result, (list, dict))


# --------------------------------------------------------------------------
# create_entity / set_entity_properties / batch ops（fake graph）
# --------------------------------------------------------------------------


def test_create_entity_success():
    created = FakeNode(7, ["instance"], {"inst_name": "newhost"})
    c = _client(_entity_result([created]))
    out = c.create_entity(
        label="instance",
        properties={"inst_name": "newhost"},
        check_attr_map={"is_only": {}, "is_required": {}},
        exist_items=[],
        operator="admin",
    )
    assert out["_id"] == 7
    assert "CREATE (n:instance)" in c._graph.last_query
    assert UUID(c._graph.last_params["props"]["inst_uuid"]).version == 4


def test_create_entity_skips_uuid_for_non_instance_label():
    created = FakeNode(7, ["model"], {"model_id": "host"})
    c = _client(_entity_result([created]))
    c.create_entity(
        label="model",
        properties={"model_id": "host"},
        check_attr_map={"is_only": {}, "is_required": {}},
        exist_items=[],
    )
    assert "inst_uuid" not in (c._graph.last_params or {}).get("props", {})


def test_create_entity_required_missing():
    c = _client()
    with pytest.raises(BaseAppException):
        c.create_entity(
            label="instance",
            properties={"inst_name": ""},
            check_attr_map={"is_only": {}, "is_required": {"inst_name": "名称"}},
            exist_items=[],
        )


def test_create_entity_unique_conflict():
    c = _client()
    with pytest.raises(BaseAppException):
        c.create_entity(
            label="instance",
            properties={"inst_name": "dup"},
            check_attr_map={"is_only": {"inst_name": "名称"}, "is_required": {}},
            exist_items=[{"inst_name": "dup"}],
        )


def test_ensure_node_property_index_uses_validated_schema_query():
    c = _client()

    c.ensure_node_property_index("instance", "inst_uuid")

    assert c._graph.last_query == "CREATE INDEX FOR (n:instance) ON (n.inst_uuid)"
    assert c._graph.last_params is None


def test_ensure_node_property_index_rejects_invalid_field():
    c = _client()

    with pytest.raises(BaseAppException):
        c.ensure_node_property_index("instance", "inst_uuid) DELETE n")

    assert c._graph.calls == []


def test_ensure_node_property_index_swallows_already_indexed():
    class AlreadyIndexedGraph(FakeGraph):
        def query(self, cql, params=None):
            raise Exception("Attribute 'inst_uuid' is already indexed")

    c = FalkorDBClient()
    c._client = object()
    c._graph = AlreadyIndexedGraph()

    assert c.ensure_node_property_index("instance", "inst_uuid") is None
    assert c._graph is not None


def test_create_edge_persists_uuid_endpoints_and_strips_numeric_ids():
    src_uuid = "123e4567-e89b-42d3-a456-426614174001"
    dst_uuid = "123e4567-e89b-42d3-a456-426614174002"
    edge = FakeRelEdge(
        9,
        "instance_association",
        {
            "model_asst_id": "conn",
            "src_inst_uuid": src_uuid,
            "dst_inst_uuid": dst_uuid,
        },
    )

    def result(cql, params):
        if "COUNT(e)" in cql:
            return FakeResultSet([("count", "count")], [[0]])
        return FakeResultSet([("edge", "e")], [[edge]])

    c = _client(result)
    c.create_edge(
        label="instance_association",
        a_id=1,
        a_label="instance",
        b_id=2,
        b_label="instance",
        properties={
            "model_asst_id": "conn",
            "src_inst_id": 1,
            "dst_inst_id": 2,
            "src_inst_uuid": src_uuid.upper(),
            "dst_inst_uuid": dst_uuid,
        },
        check_asst_key="model_asst_id",
    )

    props = c._graph.last_params["props"]
    assert props["src_inst_uuid"] == src_uuid
    assert props["dst_inst_uuid"] == dst_uuid
    assert "src_inst_id" not in props
    assert "dst_inst_id" not in props


def test_set_entity_properties_instance():
    updated = FakeNode(3, ["instance"], {"inst_name": "h", "desc": "new"})
    c = _client(_entity_result([updated]))
    out = c.set_entity_properties(
        label="instance",
        entity_ids=[3],
        properties={"desc": "new"},
        check_attr_map={"editable": {"desc": "描述"}},
        exist_items=[],
        check=True,
    )
    assert out[0]["_id"] == 3


def test_set_entity_properties_model_fills_defaults():
    attrs = [{"attr_id": "name", "attr_type": "str", "option": {}}]
    updated = FakeNode(1, ["model"], {"model_id": "host"})
    c = _client(_entity_result([updated]))
    c.set_entity_properties(
        label="model",
        entity_ids=[1],
        properties={"attrs": json.dumps(attrs)},
        check_attr_map={},
        exist_items=[],
        check=False,
    )
    assert "SET" in c._graph.last_query.upper()


def test_set_entity_properties_model_tolerates_legacy_option_type():
    attrs = [{"attr_id": "ip_status", "attr_type": "str", "option": [{"id": "online", "name": "在线"}]}]
    updated = FakeNode(1, ["model"], {"model_id": "ip"})
    c = _client(_entity_result([updated]))
    c.set_entity_properties(
        label="model",
        entity_ids=[1],
        properties={"attrs": json.dumps(attrs, ensure_ascii=False)},
        check_attr_map={},
        exist_items=[],
        check=False,
    )
    saved_attrs = json.loads(c._graph.last_params["val0"])
    assert saved_attrs[0]["option"]["validation_type"] == "unrestricted"


def test_batch_update_node_properties_empty_props_raises():
    c = _client()
    with pytest.raises(BaseAppException):
        c.batch_update_node_properties("instance", [1], {})


def test_batch_update_node_property_values_uses_one_parameterized_query():
    c = _client(_entity_result([]))
    property_values = [
        {"id": 1, "value": "report"},
        {"id": 2, "value": "photo"},
    ]

    updated = c.batch_update_node_property_values(
        "instance",
        "doc_display",
        property_values,
    )

    assert len(c._graph.calls) == 1
    assert "UNWIND $property_values AS row" in c._graph.last_query
    assert "ID(n) = row.id" in c._graph.last_query
    assert "SET n.doc_display = row.value" in c._graph.last_query
    assert c._graph.last_params == {"property_values": property_values}
    assert updated == []


def test_batch_update_node_property_values_empty_list_skips_query():
    c = _client(_entity_result([]))

    assert c.batch_update_node_property_values("instance", "doc_display", []) == []
    assert c._graph.calls == []


def test_batch_set_node_properties_writes_different_values_in_one_query():
    c = _client(_entity_result([]))
    rows = [
        {"id": 11, "properties": {"operator": [4], "operator_display": "李四(lisi)"}},
        {"id": 12, "properties": {"operator": [4, 5], "operator_display": "李四(lisi), 王五(wangwu)"}},
    ]

    updated = c.batch_set_node_properties("instance", rows)

    assert len(c._graph.calls) == 1
    assert "UNWIND $rows AS row" in c._graph.last_query
    assert "ID(n) = row.id" in c._graph.last_query
    assert "SET n.operator = row.operator, n.operator_display = row.operator_display" in c._graph.last_query
    assert c._graph.last_params["rows"][1]["operator"] == [4, 5]
    assert updated == []


def test_batch_set_node_properties_rejects_invalid_field():
    c = _client(_entity_result([]))

    with pytest.raises(BaseAppException):
        c.batch_set_node_properties("instance", [{"id": 1, "properties": {"bad-field": [1]}}])
    assert c._graph.calls == []


def test_batch_update_node_property_values_rejects_invalid_field():
    c = _client(_entity_result([]))

    with pytest.raises(BaseAppException):
        c.batch_update_node_property_values(
            "instance",
            "doc_display) DELETE n",
            [{"id": 1, "value": "report"}],
        )
    assert c._graph.calls == []


def test_batch_create_entity_mixed_results():
    created = FakeNode(1, ["instance"], {"inst_name": "ok"})
    c = _client(_entity_result([created]))
    results = c.batch_create_entity(
        label="instance",
        properties_list=[{"inst_name": "ok"}, {"inst_name": ""}],
        check_attr_map={"is_only": {}, "is_required": {"inst_name": "名称"}},
        exist_items=[],
    )
    assert results[0]["success"] is True
    assert results[1]["success"] is False


# --------------------------------------------------------------------------
# delete / remove / detach
# --------------------------------------------------------------------------


def test_detach_delete_entity():
    c = _client(FakeResultSet([], []))
    c.detach_delete_entity("instance", 5)
    assert "DETACH DELETE" in c._graph.last_query.upper()


def test_delete_edge():
    c = _client(FakeResultSet([], []))
    c.delete_edge(9)
    assert "DELETE" in c._graph.last_query.upper()


def test_remove_entitys_properties():
    c = _client(_entity_result([]))
    c.remove_entitys_properties("instance", [{"field": "inst_name", "type": "str=", "value": "h"}], ["old_attr"])
    assert "REMOVE" in c._graph.last_query.upper()


# --------------------------------------------------------------------------
# query_edge（fake edge path）
# --------------------------------------------------------------------------


class FakeEdge:
    def __init__(self, edge_id, properties):
        self.id = edge_id
        self.properties = properties


class FakePath:
    def __init__(self, edges, nodes):
        self._edges = edges
        self._nodes = nodes


def test_query_edge_returns_edges():
    edge = FakeEdge(1, {"src_model_id": "host", "dst_model_id": "switch", "model_asst_id": "conn"})
    src = FakeNode(10, ["instance"], {"model_id": "host", "inst_name": "h1"})
    dst = FakeNode(20, ["instance"], {"model_id": "switch", "inst_name": "s1"})
    path = FakePath([edge], [src, dst])
    result = FakeResultSet([("path", "p")], [[path]])
    c = _client(result)
    edges = c.query_edge(label="", params=[], return_entity=True)
    assert edges[0]["edge"]["model_asst_id"] == "conn"
    assert edges[0]["src"]["inst_name"] == "h1"
    assert edges[0]["dst"]["inst_name"] == "s1"


def test_query_edge_keeps_src_dst_when_models_are_the_same():
    edge = FakeEdge(8, {"src_model_id": "host", "dst_model_id": "host", "model_asst_id": "host_run_host"})
    src = FakeNode(11, ["instance"], {"model_id": "host", "inst_name": "src-host", "inst_uuid": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"})
    dst = FakeNode(22, ["instance"], {"model_id": "host", "inst_name": "dst-host", "inst_uuid": "ffffffff-bbbb-4ccc-8ddd-eeeeeeeeeeee"})
    path = FakePath([edge], [src, dst])
    result = FakeResultSet([("path", "p")], [[path]])
    c = _client(result)
    edges = c.query_edge(label="instance_association", params=[], return_entity=True)
    assert edges[0]["src"]["inst_name"] == "src-host"
    assert edges[0]["dst"]["inst_name"] == "dst-host"
    assert edges[0]["src"]["_id"] == 11
    assert edges[0]["dst"]["_id"] == 22


# --------------------------------------------------------------------------
# entity_objs / find_entity_by_id / create_node
# --------------------------------------------------------------------------


def test_entity_objs():
    c = _client(_entity_result([FakeNode(1, ["instance"], {})]))
    c.entity_objs("instance", [{"field": "inst_name", "type": "str=", "value": "h"}])
    assert "MATCH (n:instance)" in c._graph.last_query


def test_find_entity_by_id():
    c = _client()
    entities = [{"_id": 1, "name": "a"}, {"_id": 2, "name": "b"}]
    assert c.find_entity_by_id(2, entities)["name"] == "b"
    assert c.find_entity_by_id(99, entities) is None


def test_create_node_builds_tree():
    c = _client()
    entity = {"_id": 1, "inst_uuid": "123e4567-e89b-42d3-a456-426614174001", "model_id": "host", "inst_name": "h1"}
    entities = [entity, {"_id": 2, "inst_uuid": "123e4567-e89b-42d3-a456-426614174002", "model_id": "sw", "inst_name": "s1"}]
    edges = [{"src_inst_id": 1, "dst_inst_id": 2, "model_asst_id": "conn", "asst_id": "a1"}]
    node = c.create_node(entity, edges, entities, entity_is_src=True)
    assert node["_id"] == 1
    assert node["inst_uuid"] == "123e4567-e89b-42d3-a456-426614174001"
    assert node["children"][0]["inst_uuid"] == "123e4567-e89b-42d3-a456-426614174002"


def test_create_node_lite_depth_limit():
    c = _client()
    entity = {"_id": 1, "model_id": "host", "inst_name": "h1"}
    entities = [entity, {"_id": 2, "model_id": "sw", "inst_name": "s1"}]
    edges = [{"src_inst_id": 1, "dst_inst_id": 2, "model_asst_id": "conn", "asst_id": "a1"}]
    node = c.create_node_lite(entity, edges, entities, entity_is_src=True, level=1, max_depth=1)
    # 达到深度上限 → has_more
    assert node.get("has_more") is True


# --------------------------------------------------------------------------
# topo (fake path with relation edges)
# --------------------------------------------------------------------------


class FakeRelEdge:
    def __init__(self, edge_id, relation, properties, src_node=None, dest_node=None):
        self.id = edge_id
        self.relation = relation
        self.properties = properties
        self.src_node = src_node if src_node is not None else properties.get("src_inst_id", 1)
        self.dest_node = dest_node if dest_node is not None else properties.get("dst_inst_id", 2)


class FakeTopoElement:
    def __init__(self, nodes, edges):
        self._nodes = nodes
        self._edges = edges


def test_format_topo():
    c = _client()
    n1 = FakeNode(1, ["instance"], {"inst_uuid": "123e4567-e89b-42d3-a456-426614174001", "model_id": "host", "inst_name": "h1"})
    n2 = FakeNode(2, ["instance"], {"inst_uuid": "123e4567-e89b-42d3-a456-426614174002", "model_id": "sw", "inst_name": "s1"})
    e = FakeRelEdge(
        100,
        "connects",
        {"src_inst_uuid": n1.properties["inst_uuid"], "dst_inst_uuid": n2.properties["inst_uuid"], "model_asst_id": "conn", "asst_id": "a1"},
        src_node=1,
        dest_node=2,
    )
    element = FakeTopoElement([n1, n2], [e])
    objs = FakeResultSet([("path", "p")], [[element]])
    result = c.format_topo(1, objs, entity_is_src=True)
    assert result["inst_uuid"] == "123e4567-e89b-42d3-a456-426614174001"
    assert result["children"][0]["inst_uuid"] == "123e4567-e89b-42d3-a456-426614174002"


@pytest.mark.parametrize("formatter", ["format_topo", "format_topo_lite"])
def test_format_topo_prefers_graph_connection_endpoints(formatter):
    c = _client()
    n1 = FakeNode(1, ["instance"], {"inst_uuid": "123e4567-e89b-42d3-a456-426614174001", "model_id": "host", "inst_name": "h1"})
    n2 = FakeNode(2, ["instance"], {"inst_uuid": "123e4567-e89b-42d3-a456-426614174002", "model_id": "sw", "inst_name": "s1"})
    edge = FakeRelEdge(100, "connects", {"model_asst_id": "conn", "asst_id": "a1"}, src_node=1, dest_node=2)
    objs = FakeResultSet([("path", "p")], [[FakeTopoElement([n1, n2], [edge])]])

    result = getattr(c, formatter)(1, objs, entity_is_src=True)

    assert result["children"][0]["inst_uuid"] == "123e4567-e89b-42d3-a456-426614174002"


def test_format_topo_start_not_found():
    c = _client()
    objs = FakeResultSet([("path", "p")], [])
    assert c.format_topo(999, objs, entity_is_src=True) == {}


def test_query_topo():
    c = _client()
    n1 = FakeNode(1, ["instance"], {"inst_uuid": "123e4567-e89b-42d3-a456-426614174001", "model_id": "host", "inst_name": "h1"})
    n2 = FakeNode(2, ["instance"], {"inst_uuid": "123e4567-e89b-42d3-a456-426614174002", "model_id": "sw", "inst_name": "s1"})
    e = FakeRelEdge(100, "connects", {"model_asst_id": "conn", "asst_id": "a1"}, src_node=1, dest_node=2)
    element = FakeTopoElement([n1, n2], [e])
    c._graph = FakeGraph(FakeResultSet([("path", "p")], [[element]]))
    out = c.query_topo("instance", 1)
    assert "src_result" in out and "dst_result" in out


# --------------------------------------------------------------------------
# query_entity 分页 + 权限 dict
# --------------------------------------------------------------------------


def test_query_entity_with_pagination_and_permission():
    nodes = [FakeNode(1, ["instance"], {"inst_name": "h1"})]

    def result(cql, params):
        if "COUNT(n)" in cql:
            return FakeResultSet([("count", "count")], [[5]])
        return _entity_result(nodes)

    c = _client(result)
    res, count = c.query_entity(
        label="instance",
        params=[],
        format_permission_dict={4: [{"field": "inst_name", "type": "str[]", "value": ["h1"]}]},
        page={"skip": 0, "limit": 10},
        order="inst_name",
    )
    assert count == 5
    assert res[0]["inst_name"] == "h1"
    assert ", ID(n) ASC SKIP 0 LIMIT 10" in c._graph.last_query


def test_query_entity_applies_permission_by_model():
    c = _client(_entity_result([FakeNode(1, ["instance"], {"inst_name": "h1", "model_id": "host"})]))
    c.query_entity(
        label="instance",
        params=[{"field": "tag", "type": "list[]", "value": ["数据中心:金融云"]}],
        format_permission_dict={},
        format_permission_by_model={
            "host": {4: [{"field": "inst_name", "type": "str[]", "value": ["h1"]}]},
            "mysql": {4: [{"field": "inst_name", "type": "str[]", "value": ["db1"]}]},
        },
        fallback_format_permission_dict={4: []},
    )
    query = c._graph.last_query
    params = c._graph.last_params or {}
    assert "model_id" in query
    assert "host" in str(params.values()) or "host" in query
    assert "mysql" in str(params.values()) or "mysql" in query
    assert "h1" in str(params.values()) or "h1" in query
    assert "db1" in str(params.values()) or "db1" in query


def test_query_entity_by_inst_names():
    nodes = [FakeNode(1, ["instance"], {"inst_name": "h1"})]
    c = _client(_entity_result(nodes))
    out = c.query_entity_by_inst_names(["h1"], model_id="host")
    assert out[0]["inst_name"] == "h1"
    assert "n.inst_name IN" in c._graph.last_query


def test_query_entity_by_inst_names_empty():
    c = _client(FakeResultSet([("node", "n")], []))
    assert c.query_entity_by_inst_names(["x"]) == []


def test_query_entity_by_inst_uuid():
    uid = "123e4567-e89b-42d3-a456-426614174001"
    nodes = [FakeNode(1, ["instance"], {"inst_uuid": uid, "inst_name": "h1"})]
    c = _client(_entity_result(nodes))
    out = c.query_entity_by_inst_uuid(uid.upper())
    assert out["inst_uuid"] == uid
    assert c._graph.last_params == {"inst_uuid": uid}


def test_query_entity_by_inst_uuids_keeps_order():
    u1 = "123e4567-e89b-42d3-a456-426614174001"
    u2 = "123e4567-e89b-42d3-a456-426614174002"
    nodes = [
        FakeNode(2, ["instance"], {"inst_uuid": u2}),
        FakeNode(1, ["instance"], {"inst_uuid": u1}),
    ]
    c = _client(_entity_result(nodes))
    out = c.query_entity_by_inst_uuids([u1, u2])
    assert [item["inst_uuid"] for item in out] == [u1, u2]


def test_query_entity_by_inst_uuids_rejects_duplicates():
    uid = "123e4567-e89b-42d3-a456-426614174001"
    c = _client()
    with pytest.raises(BaseAppException, match="不允许重复"):
        c.query_entity_by_inst_uuids([uid, uid])


# --------------------------------------------------------------------------
# batch_create_entity / batch_create_edge / batch_update_entity_properties
# --------------------------------------------------------------------------


def test_batch_create_edge_mixed():
    src_uuid = "123e4567-e89b-42d3-a456-426614174001"
    dst_uuid = "123e4567-e89b-42d3-a456-426614174002"

    def result(cql, params):
        if "COUNT(e)" in cql:
            return FakeResultSet([("count", "count")], [[0]])
        return FakeResultSet(
            [("edge", "e")],
            [[FakeRelEdge(1, "connects", {"model_asst_id": "c", "src_inst_uuid": src_uuid, "dst_inst_uuid": dst_uuid})]],
        )

    c = _client(result)
    edges = [
        {
            "src_id": 1,
            "dst_id": 2,
            "model_asst_id": "c",
            "src_inst_uuid": src_uuid,
            "dst_inst_uuid": dst_uuid,
        }
    ]
    results = c.batch_create_edge("connects", "host", "switch", edges, "model_asst_id")
    assert results[0]["success"] is True
    props = c._graph.last_params["props"]
    assert props["src_inst_uuid"] == src_uuid
    assert "src_inst_id" not in props


def test_batch_update_entity_properties():
    updated = FakeNode(1, ["instance"], {"inst_name": "h", "desc": "x"})
    c = _client(_entity_result([updated]))
    out = c.batch_update_entity_properties(
        label="instance",
        entity_ids=[1],
        properties={"desc": "x"},
        check_attr_map={},
        check=False,
    )
    assert out["success"] is True
    assert out["data"][0]["_id"] == 1


# --------------------------------------------------------------------------
# set_edge_properties
# --------------------------------------------------------------------------


def test_set_edge_properties():
    edge = FakeRelEdge(5, "connects", {"model_asst_id": "c"})
    c = _client(FakeResultSet([("edge", "e")], [[edge]]))
    out = c.set_edge_properties(5, {"model_asst_id": "c2"})
    assert out["_id"] == 5


def test_set_edge_properties_empty():
    c = _client()
    with pytest.raises(BaseAppException):
        c.set_edge_properties(5, {})


# --------------------------------------------------------------------------
# entity_count grouping
# --------------------------------------------------------------------------


def test_entity_count_grouped():
    # to_result_of_count expects rows of [key, count]
    result = FakeResultSet([("model_id", "model_id"), ("count", "count")], [["host", 3], ["switch", 2]])
    c = _client(result)
    out = c.entity_count("instance", group_by_attr="model_id")
    assert out == {"host": 3, "switch": 2}


def test_entity_count_with_permission_dict():
    result = FakeResultSet([("model_id", "model_id"), ("count", "count")], [["host", 1]])
    c = _client(result)
    out = c.entity_count(
        "instance",
        group_by_attr="model_id",
        format_permission_dict={4: [{"field": "inst_name", "type": "str[]", "value": ["h"]}]},
    )
    assert out == {"host": 1}


# --------------------------------------------------------------------------
# full_text / full_text_stats / full_text_by_model
# --------------------------------------------------------------------------


@pytest.fixture
def patch_exclude(monkeypatch):
    monkeypatch.setattr(
        "apps.cmdb.graph.falkordb.ExcludeFieldsCache.get_exclude_fields",
        lambda: ["host|organization", "switch|sn"],
    )


def test_full_text(patch_exclude):
    nodes = [FakeNode(1, ["instance"], {"inst_name": "h1", "model_id": "host"})]
    c = _client(_entity_result(nodes))
    out = c.full_text("h1")
    assert out[0]["inst_name"] == "h1"


def test_full_text_merges_permission_params_dict(patch_exclude):
    c = _client(_entity_result([]))
    assert (
        c.full_text(
            "nginx",
            permission_params="n.organization IN $list1",
            inst_name_params="",
            permission_params_dict={"list1": [1]},
        )
        == []
    )
    assert "n.organization IN $list1" in c._graph.last_query
    assert c._graph.last_params["list1"] == [1]
    assert c._graph.last_params["search_term"] == "nginx"
    assert "n.model_id + '|' + key" in c._graph.last_query
    assert "NOT (" in c._graph.last_query
    assert "IN $fulltext_exclude_tokens" in c._graph.last_query
    assert "none(" not in c._graph.last_query
    assert c._graph.last_params["fulltext_exclude_tokens"] == ["host|organization", "switch|sn"]


def test_full_text_allows_legitimate_empty_exclude_fields(monkeypatch):
    monkeypatch.setattr("apps.cmdb.graph.falkordb.ExcludeFieldsCache.get_exclude_fields", lambda: [])
    c = _client(_entity_result([]))
    assert c.full_text("h1") == []


def test_full_text_stats(patch_exclude):
    result = FakeResultSet([("model_id", "model_id"), ("count", "count")], [["host", 3], ["switch", 2]])
    c = _client(result)
    out = c.full_text_stats("h")
    assert out["total"] == 5
    assert {m["model_id"] for m in out["model_stats"]} == {"host", "switch"}


def test_full_text_by_model(patch_exclude):
    nodes = [FakeNode(1, ["instance"], {"inst_name": "h1", "model_id": "host"})]

    def result(cql, params):
        if "COUNT(n)" in cql:
            return FakeResultSet([("total", "total")], [[1]])
        return _entity_result(nodes)

    c = _client(result)
    out = c.full_text_by_model("h1", "host", page=1, page_size=10)
    assert out["total"] == 1
    assert out["data"][0]["inst_name"] == "h1"


def test_full_text_by_model_skips_count_when_disabled(patch_exclude):
    nodes = [FakeNode(1, ["instance"], {"inst_name": "h1", "model_id": "host"})]

    def result(cql, params):
        assert "COUNT(n)" not in cql
        return _entity_result(nodes)

    c = _client(result)
    out = c.full_text_by_model("h1", "host", page=1, page_size=10, include_count=False)
    assert "total" not in out
    assert out["data"][0]["inst_name"] == "h1"
    assert len(c._graph.calls) == 1


def test_full_text_by_model_requires_model_id(patch_exclude):
    c = _client()
    with pytest.raises(BaseAppException):
        c.full_text_by_model("h", "")


def test_full_text_by_model_bad_page(patch_exclude):
    c = _client()
    with pytest.raises(BaseAppException):
        c.full_text_by_model("h", "host", page=0)


def _assert_fulltext_skips_non_scalars(query: str):
    assert "toString(CASE WHEN typeof(n[key]) IN" in query
    assert "'String'" in query
    assert "THEN n[key] ELSE NULL END" in query
    assert "toString(n[key])" not in query


def test_full_text_skips_list_and_map_before_tostring(patch_exclude):
    c = _client(_entity_result([]))
    c.full_text("h1")
    _assert_fulltext_skips_non_scalars(c._graph.last_query)

    c.full_text_stats("h")
    _assert_fulltext_skips_non_scalars(c._graph.last_query)

    def result(cql, params):
        if "COUNT(n)" in cql:
            return FakeResultSet([("total", "total")], [[0]])
        return _entity_result([])

    paged = _client(result)
    paged.full_text_by_model("h1", "host")
    _assert_fulltext_skips_non_scalars(paged._graph.calls[0][0])
    _assert_fulltext_skips_non_scalars(paged._graph.calls[1][0])


def test_full_text_skips_non_scalars_when_not_parameterized(patch_exclude):
    c = _client(_entity_result([]))
    c.ENABLE_PARAMETERIZATION = False
    c.full_text("h1", case_sensitive=True)
    _assert_fulltext_skips_non_scalars(c._graph.last_query)
    assert "CONTAINS 'h1'" in c._graph.last_query

    c.full_text_stats("h", case_sensitive=True)
    _assert_fulltext_skips_non_scalars(c._graph.last_query)
    assert "= 'h'" in c._graph.last_query


# --------------------------------------------------------------------------
# batch_save_entity
# --------------------------------------------------------------------------


def test_batch_save_entity_create_only():
    created = FakeNode(1, ["instance"], {"inst_name": "new"})
    c = _client(_entity_result([created]))
    result = c.batch_save_entity(
        label="instance",
        properties_list=[{"inst_name": "new"}],
        check_attr_map={},  # no unique key → all add
        exist_items=[],
    )
    # 返回 (add_results, update_results)
    add_results = result[0]
    assert add_results[0]["success"] is True


# --------------------------------------------------------------------------
# FalkorDBConnectionPool 线程安全（issue #3661）
# --------------------------------------------------------------------------


def test_connection_pool_singleton_under_concurrency(monkeypatch):
    """多线程并发构造 FalkorDBConnectionPool 只产生一个实例（__new__ 双检锁）。

    revert 双检锁后此测试有概率出现多个不同实例，即验证了修复点。
    """
    # 重置单例状态，使本测试独立于其他测试
    original_instance = FalkorDBConnectionPool._instance
    FalkorDBConnectionPool._instance = None

    instances = []
    barrier = threading.Barrier(20)

    def create_instance():
        barrier.wait()  # 所有线程同时冲入 __new__
        instances.append(FalkorDBConnectionPool())

    threads = [threading.Thread(target=create_instance) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # 恢复原始状态
    FalkorDBConnectionPool._instance = original_instance

    unique_instances = {id(i) for i in instances}
    assert len(unique_instances) == 1, f"预期单例，但并发创建出 {len(unique_instances)} 个不同实例（连接泄漏）"


def test_connection_pool_initialize_called_once_under_concurrency(monkeypatch):
    """多线程并发调用 get_connection 时，FalkorDB 连接只被创建一次（无连接泄漏）。

    通过 mock falkordb.FalkorDB 构造函数统计实际连接创建次数——
    revert _initialize 双检锁后此测试将断言 connection_count > 1，即验证了修复点。
    """
    import time

    from apps.cmdb.graph import falkordb as falkordb_module

    pool = FalkorDBConnectionPool()
    # 重置初始化状态
    original_initialized = pool._initialized
    original_client = pool._client
    original_graph = pool._graph
    pool._initialized = False
    pool._client = None
    pool._graph = None

    connection_count = [0]
    count_lock = threading.Lock()

    class FakeFalkorDB:
        def __init__(self, host, port, password):
            time.sleep(0.01)  # 拉长窗口，使无锁版本必然出现多次并发创建
            with count_lock:
                connection_count[0] += 1

        def select_graph(self, name):
            return object()

    # mock falkordb.FalkorDB，让真实的 _initialize 双检锁发挥作用
    monkeypatch.setattr(falkordb_module.falkordb, "FalkorDB", FakeFalkorDB)

    barrier = threading.Barrier(20)

    def call_get_connection():
        barrier.wait()
        pool.get_connection()

    threads = [threading.Thread(target=call_get_connection) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # 恢复状态
    pool._initialized = original_initialized
    pool._client = original_client
    pool._graph = original_graph

    assert connection_count[0] == 1, f"FalkorDB 连接应只被创建 1 次，实际创建了 {connection_count[0]} 次（出现连接泄漏）"


def test_connection_pool_reinitializes_when_handles_missing(monkeypatch):
    """_initialized 与连接句柄不一致时，get_connection 应重新初始化。

    若只检查 _initialized，本测试会返回 (None, None)，复现 issue #3672 的状态错乱。
    """
    from apps.cmdb.graph import falkordb as falkordb_module

    pool = FalkorDBConnectionPool()
    original_initialized = pool._initialized
    original_client = pool._client
    original_graph = pool._graph
    pool._initialized = True
    pool._client = None
    pool._graph = None

    connection_count = [0]

    class FakeFalkorDB:
        def __init__(self, host, port, password):
            connection_count[0] += 1

        def select_graph(self, name):
            return object()

    monkeypatch.setattr(falkordb_module.falkordb, "FalkorDB", FakeFalkorDB)

    try:
        client, graph = pool.get_connection()
    finally:
        pool._initialized = original_initialized
        pool._client = original_client
        pool._graph = original_graph

    assert client is not None
    assert graph is not None
    assert connection_count[0] == 1


def test_execute_query_invalidates_pool_after_graph_error(monkeypatch):
    """图查询失败后连接池应失效，下一次 connect 可重新建立连接。

    若失败后仍保留 _initialized=True，后续请求会继续拿到坏连接。
    """
    from apps.cmdb.graph import falkordb as falkordb_module

    pool = FalkorDBConnectionPool()
    original_initialized = pool._initialized
    original_client = pool._client
    original_graph = pool._graph

    class BrokenGraph:
        def query(self, cql, params=None):
            raise ConnectionError("connection closed")

    class FakeFalkorDB:
        def __init__(self, *args, **kwargs):
            pass

        def select_graph(self, name):
            return FakeGraph(FakeResultSet([], []))

    pool._initialized = True
    pool._client = object()
    pool._graph = BrokenGraph()

    client = FalkorDBClient()
    client._pool = pool
    client._client = pool._client
    client._graph = pool._graph
    monkeypatch.setattr(falkordb_module.falkordb, "FalkorDB", FakeFalkorDB)

    try:
        with pytest.raises(ConnectionError):
            client._execute_query("MATCH (n) RETURN n")

        assert pool._initialized is False
        assert pool._client is None
        assert pool._graph is None

        assert client.connect() is True
        assert pool._initialized is True
        assert pool._client is not None
        assert pool._graph is not None
    finally:
        pool._initialized = original_initialized
        pool._client = original_client
        pool._graph = original_graph


# --------------------------------------------------------------------------
# Issue #3664 - 非参数化路径 key 校验（CQL 注入防护）
# --------------------------------------------------------------------------


def test_format_properties_rejects_malicious_key():
    """非参数化路径 format_properties 对恶意 key 应拒绝（CQL 注入防护）。
    若将修复 revert，此测试必然 pass 而 BaseAppException 不会被 raise。
    """
    malicious_key = "x}); DROP TABLE instance; MATCH (n"
    with pytest.raises(BaseAppException):
        FalkorDBClient.format_properties({malicious_key: "value"})


def test_format_properties_valid_key_passes():
    """合法 key 在非参数化路径仍正常工作。"""
    out = FalkorDBClient.format_properties({"inst_name": "host1", "count": 5})
    assert "inst_name:'host1'" in out
    assert "count:5" in out


def test_format_properties_set_rejects_malicious_key():
    """非参数化路径 format_properties_set 对恶意 key 应拒绝（CQL 注入防护）。
    若将修复 revert，此测试必然 pass 而 BaseAppException 不会被 raise。
    """
    c = _client()
    malicious_key = "name}=1 DETACH DELETE n //"
    with pytest.raises(BaseAppException):
        c.format_properties_set({malicious_key: "value"})


def test_format_properties_set_valid_key_passes():
    """合法 key 在 format_properties_set 仍正常工作。"""
    c = _client()
    out = c.format_properties_set({"inst_name": "host2", "count": 3})
    assert "n.inst_name='host2'" in out
    assert "n.count=3" in out


@pytest.mark.parametrize("rows,deleted", [([[7]], True), ([], False)])
def test_conditional_delete_guards_identity_owner_and_heartbeat(rows, deleted):
    c = _client(FakeResultSet([("scalar", "deleted_id")], rows))
    instance = {"_id": 7, "model_id": "vmware_vm", "inst_uuid": "stable-id", "collect_task": "42", "collect_time": "2026-08-24T04:00:00+00:00"}
    assert c.delete_entity_if_unchanged("instance", instance) is deleted
    assert c._graph.last_params == {"id": 7, **{key: value for key, value in instance.items() if key != "_id"}}
    for field in ("model_id", "inst_uuid", "collect_task", "collect_time"):
        assert f"n.{field} = ${field}" in c._graph.last_query
    assert "DETACH DELETE n RETURN deleted_id" in c._graph.last_query
    assert "n._collect_sources IS NULL" in c._graph.last_query


def test_conditional_set_matches_collect_sources():
    c = _client(FakeResultSet([("node", "n")], []))
    c.set_entity_properties_if_sources(
        "instance",
        [7],
        {"port": "3306", "_collect_sources": "{}"},
        {"editable": {"port": "端口", "_collect_sources": "来源"}, "is_only": {}, "is_required": {}},
        [],
        expected_sources='{"fields":{}}',
    )
    assert "n._collect_sources = $expected_collect_sources" in c._graph.last_query
    assert c._graph.last_params["expected_collect_sources"] == '{"fields":{}}'


def test_lite_topology_reverse_path_uses_connection_and_preserves_association_name():
    nodes = [FakeNode(i, ["instance"], {"model_id": "host", "ip_addr": f"10.0.0.{i}"}) for i in range(1, 4)]
    edges = [FakeRelEdge(i, "connects", {"asst_name": "关联", "_id": 99}, src_node=nodes[i - 1], dest_node=nodes[i]) for i in (1, 2)]
    result = FakeResultSet([("path", "p")], [[FakeTopoElement(nodes, edges)]])

    tree = _client().format_topo_lite(3, result, entity_is_src=False, depth="2", exclude_ids=[3])

    child = tree["children"][0]
    assert (child["_id"], child["inst_name"], child["asst_name"]) == (2, "10.0.0.2", "关联")
    assert child["has_more"] is True


@pytest.mark.parametrize("method", ["create_node", "create_node_lite"])
def test_topology_children_keep_edge_order_and_first_duplicate_entity(method):
    root = {"_id": 1, "inst_name": "root"}
    entities = [root, {"_id": 2, "inst_name": "first"}, {"_id": 3, "inst_name": "other"}, {"_id": 2, "inst_name": "last"}]
    edges = [{"src_inst_id": 1, "dst_inst_id": i} for i in [3, 2, 3]]

    tree = getattr(_client(), method)(root, edges, entities)

    assert [child["inst_name"] for child in tree["children"]] == ["other", "first", "other"]


@pytest.mark.parametrize("method", ["full_text", "full_text_stats", "full_text_by_model"])
def test_fulltext_scope_and_case_sensitive_match_mode(patch_exclude, method):
    client = _client()
    bindings = {"allowed": [8], "label": "host-a"}
    options = {"model_id": "host", "include_count": False} if method == "full_text_by_model" else {}
    getattr(client, method)(
        "Host",
        permission_params="n.organization IN $allowed",
        inst_name_params="n.inst_name = $label",
        created="reader",
        case_sensitive=True,
        permission_params_dict=bindings,
        **options,
    )

    assert "(n.organization IN $allowed OR n.inst_name = $label) AND n._creator = $created_by" in client._graph.last_query
    expected = "CONTAINS $search_term" if method == "full_text" else "= $search_term"
    assert expected in client._graph.last_query
    assert client._graph.last_params["created_by"] == "reader"
    assert bindings == {"allowed": [8], "label": "host-a"}


def test_full_text_pages_count_and_fetch_use_same_scope(patch_exclude):
    calls = []

    def result(query, params):
        calls.append((query, params))
        if "COUNT(n)" in query:
            return FakeResultSet([("total", "total")], [[2]])
        return _entity_result([FakeNode(1, ["instance"], {"inst_name": "h1", "model_id": "host"})])

    out = _client(result).full_text("h", permission_params="n.team = $team", permission_params_dict={"team": 7}, page=2, page_size=1)
    assert out["count"] == 2 and out["items"][0]["inst_name"] == "h1"
    assert len(calls) == 2
    assert calls[0][0].split(" RETURN ")[0] == calls[1][0].split(" RETURN ")[0]
    assert calls[0][1] == calls[1][1] and calls[0][1]["team"] == 7
    assert "ORDER BY ID(n) SKIP 1 LIMIT 1" in calls[1][0]
