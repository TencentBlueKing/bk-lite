"""#5826：通过图存储边界验证真实收敛行为和查询规模。"""
from collections import Counter
from uuid import UUID

import pytest

from apps.cmdb.services import auto_relation_reconcile as mod
from apps.cmdb.services.auto_relation_reconcile import AUTO_RELATION_EDGE_RULE_ID_FIELD, AUTO_RELATION_EDGE_SOURCE, AUTO_RELATION_EDGE_SOURCE_FIELD
from apps.cmdb.services.auto_relation_reconcile import AutoRelationRuleReconcileService as SVC
from apps.cmdb.services.instance_identity import prepare_edge_endpoint_properties


def instance(i, model, key):
    return {"_id": i, "inst_uuid": str(UUID(int=i, version=4)), "model_id": model, "key": key, "unused_payload": "x" * 1024}


def association(name):
    return {
        "model_asst_id": name,
        "src_model_id": "source",
        "dst_model_id": "target",
        "mapping": "n:n",
        "auto_relation_rule": {
            "version": 1,
            "rules": [
                {
                    "rule_id": name,
                    "enabled": True,
                    "match_pairs": [{"src_field_id": "key", "dst_field_id": "key", "matching_rule": "exact"}],
                }
            ],
        },
    }


def _match_condition(row, condition):
    field, op, value = (condition[k] for k in ("field", "type", "value"))
    if op == "id[]":
        return row.get("_id") in value
    if op == "id>":
        return row.get("_id") > value
    if op in {"str[]", "int[]"}:
        field_value = row.get(field)
        if isinstance(field_value, (list, dict, tuple, set)):
            return False
        members = value if isinstance(value, list) else list(value)
        return field_value in members
    if op == "list_any[]":
        field_value = row.get(field)
        if not isinstance(field_value, list):
            return False
        members = value if isinstance(value, list) else [value]
        return any(item in field_value for item in members)
    return row.get(field) == value


class MemoryGraph:
    def __init__(self, instances):
        self.instances = instances
        self.edges = []
        self.queries = []
        self.edge_queries = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def query_entity(self, label, conditions, **kwargs):
        self.queries.append((conditions, kwargs))
        rows = self.instances
        for condition in conditions:
            rows = [row for row in rows if _match_condition(row, condition)]
        rows = sorted(rows, key=lambda row: row["_id"])
        total = len(rows)
        if kwargs.get("page"):
            rows = rows[: kwargs["page"]["limit"]]
        if kwargs.get("fields") is not None:
            rows = [{field: row.get(field) for field in ["_id", *kwargs["fields"]]} for row in rows]
        return rows, total

    def query_edge(self, label, conditions):
        self.edge_queries.append(list(conditions))
        return [edge for edge in self.edges if all(_match_condition(edge, condition) for condition in conditions)]

    def create_edge(self, label, src_id, src_label, dst_id, dst_label, data, *args):
        by_id = {row["_id"]: row for row in self.instances}
        edge = prepare_edge_endpoint_properties(
            data,
            src_inst_uuid=by_id[src_id]["inst_uuid"],
            dst_inst_uuid=by_id[dst_id]["inst_uuid"],
        )
        assert not any(
            all(old.get(key) == edge[key] for key in ("src_inst_uuid", "dst_inst_uuid", "model_asst_id")) for old in self.edges
        ), "duplicate edge"
        edge["_id"] = len(self.edges) + 1
        self.edges.append(edge)

    def delete_edge(self, edge_id):
        self.edges[:] = [edge for edge in self.edges if edge["_id"] != edge_id]


@pytest.fixture
def graph(monkeypatch):
    graph = MemoryGraph([instance(1, "source", "a"), instance(2, "source", "b"), instance(11, "target", "a"), instance(12, "target", "b")])
    monkeypatch.setattr(mod, "GraphClient", lambda: graph)
    monkeypatch.setattr(mod, "model_association_search", lambda model: [association("r1"), association("r2")])
    monkeypatch.setattr("apps.cmdb.services.instance.InstanceManage.check_asso_mapping", lambda data: None)
    return graph


def test_persisted_uuid_edges_are_idempotent_and_stale_owned_edges_are_deleted(graph):
    assert SVC.reconcile_for_instances([1, 2])["created"] == 4
    second = SVC.reconcile_for_instances([1, 2])
    assert (second["created"], second["skipped"], second["failed"]) == (0, 4, [])
    graph.edges[0]["association_source"] = "manual"
    graph.instances[0]["key"] = "no-match"
    third = SVC.reconcile_for_instances([1])
    assert third["deleted"] == 1
    assert len(graph.edges) == 3
    assert graph.edges[0]["association_source"] == "manual"


def test_batch_reuses_target_snapshot_and_projects_only_matching_fields(graph, monkeypatch):
    reads = Counter()

    def associations(model):
        reads[model] += 1
        return [association("r1"), association("r2")]

    monkeypatch.setattr(mod, "model_association_search", associations)
    result = SVC.reconcile_for_instances([1, 2])
    assert result["created"] == 4
    target_queries = [kwargs for conditions, kwargs in graph.queries if conditions[0].get("value") == "target"]
    assert len(target_queries) == 1
    assert set(target_queries[0]["fields"]) == {"inst_uuid", "model_id", "key"}
    assert reads["source"] <= 2  # 每模型一次出向、一次入向查询


def test_exact_matching_does_not_scan_all_targets_per_source(graph, monkeypatch):
    graph.instances = [instance(i, "source", str(i)) for i in range(1, 101)] + [instance(1000 + i, "target", str(i)) for i in range(1, 1001)]
    matches = []
    original = SVC._matches_pair

    def match(src, dst, pair):
        matches.append(1)
        return original(src, dst, pair)

    monkeypatch.setattr(SVC, "_matches_pair", staticmethod(match))
    result = SVC.reconcile_for_instances(list(range(1, 101)))
    assert result["created"] == 200
    assert len(matches) <= 200


def test_tag_exact_matching_queries_membership_not_all_targets(graph, monkeypatch):
    sources = []
    for i in range(1, 6):
        row = instance(i, "source", str(i))
        row["app_id"] = "privileged" if i == 1 else f"APP-{i}"
        sources.append(row)
    dests = []
    for i in range(1, 51):
        row = instance(1000 + i, "target", str(i))
        row["tag"] = ["mode:privileged"] if i <= 3 else ["mode:other"]
        dests.append(row)
    graph.instances = sources + dests
    assoc = association("application_run_k8s_workload")
    assoc["auto_relation_rule"]["rules"][0]["match_pairs"] = [
        {"src_field_id": "app_id", "dst_field_id": "tag", "matching_rule": "exact", "dst_tag_key": "mode"}
    ]
    monkeypatch.setattr(mod, "model_association_search", lambda model: [assoc] if model == "source" else [])
    result = SVC.reconcile_for_instances([1])
    assert result["created"] == 3
    target_queries = [conditions for conditions, _kwargs in graph.queries if any(c.get("value") == "target" for c in conditions)]
    assert target_queries
    assert any(c.get("type") == "list_any[]" and "mode:privileged" in (c.get("value") or []) for conditions in target_queries for c in conditions)
    loaded_ids = []
    for conditions, kwargs in graph.queries:
        if any(c.get("type") == "list_any[]" for c in conditions):
            rows, _ = MemoryGraph(graph.instances).query_entity("instance", conditions, **kwargs)
            loaded_ids.extend(row["_id"] for row in rows)
    assert set(loaded_ids) == {1001, 1002, 1003}


@pytest.mark.parametrize(
    "matching,src,targets",
    [
        ("exact", 0, [False, 0, "0", None, [], 1]),
        ("exact", [1], [[1], [2], None]),
        ("exact", {"a": 1}, [{"a": 1}, {}, None]),
        ("exact", frozenset({1}), [{1}, frozenset({1}), {2}]),
        ("iexact", " A ", ["a", " A ", "ab", None]),
        ("contains", "a", ["cat", "A", "b", None]),
        ("exact", "", ["", None, "a"]),
    ],
)
def test_index_keeps_original_match_semantics(matching, src, targets):
    from apps.cmdb.services.auto_relation_rule import AutoRelationMatchPair, AutoRelationRule
    from apps.cmdb.services.auto_relation_targets import TargetSnapshot

    pair = AutoRelationMatchPair("key", "key", matching)
    rule = AutoRelationRule("r", True, [pair])
    rows = [instance(i + 1, "target", value) for i, value in enumerate(targets)]
    expected = set() if SVC._is_empty_value(src) else {row["_id"] for row in rows if SVC._matches_pair(src, row["key"], pair)}
    assert SVC._calculate_desired_target_ids({"key": src}, {}, [rule], TargetSnapshot(rows)) == expected


def test_tag_key_snapshot_indexes_extracted_value_not_whole_list():
    from apps.cmdb.services.auto_relation_rule import AutoRelationMatchPair, AutoRelationRule
    from apps.cmdb.services.auto_relation_targets import TargetSnapshot

    pair = AutoRelationMatchPair("inst_name", "tag", "exact", dst_tag_key="app")
    rule = AutoRelationRule("r", True, [pair])
    rows = [
        {"_id": 1, "tag": ["app:order-api", "env:prod"]},
        {"_id": 2, "tag": ["app:payment-api"]},
        {"_id": 3, "tag": ["env:prod"]},
    ]
    src = {"inst_name": "order-api"}
    assert SVC._calculate_desired_target_ids(src, {}, [rule], TargetSnapshot(rows)) == {1}

    snap = TargetSnapshot(rows)
    candidate_ids = [row["_id"] for row in snap.candidates(src, rule)]
    assert candidate_ids == [1]
    index_id = ("tag", "exact", "app")
    assert index_id in snap._indexes
    index, unhashable = snap._indexes[index_id]
    assert unhashable == []
    assert [row["_id"] for row in index.get("order-api", ())] == [1]


def test_index_checks_all_pairs_and_unions_rules():
    from apps.cmdb.services.auto_relation_rule import AutoRelationMatchPair as Pair
    from apps.cmdb.services.auto_relation_rule import AutoRelationRule as Rule
    from apps.cmdb.services.auto_relation_targets import TargetSnapshot

    rows = [{"_id": 1, "key": "a", "name": "match"}, {"_id": 2, "key": "a", "name": "other"}, {"_id": 3, "key": "b"}]
    rules = [Rule("r1", True, [Pair("key", "key"), Pair("name", "name", "contains")]), Rule("r2", True, [Pair("other", "key")])]
    assert SVC._calculate_desired_target_ids({"key": "a", "name": "mat", "other": "b"}, {}, rules, TargetSnapshot(rows)) == {1, 3}


def test_snapshot_pages_past_database_result_limit(graph, monkeypatch):
    monkeypatch.setattr(mod, "AUTO_RELATION_BATCH_SIZE", 2)
    graph.instances = [instance(i, "target", str(i)) for i in range(5)]
    rows = SVC._query_instances_by_model("target", fields=["inst_uuid", "key"])
    assert [row["_id"] for row in rows] == list(range(5))
    assert len(graph.queries) == 3
    assert "unused_payload" not in rows[0]


def test_failed_snapshot_never_deletes_existing_edges(graph, monkeypatch):
    SVC.reconcile_for_instances([1, 2])
    graph.instances[0]["key"] = "no-match"
    previous = list(graph.edges)
    original = graph.query_entity

    def fail(label, conditions, **kwargs):
        if any(c.get("field") == "model_id" and c.get("value") == "target" for c in conditions):
            raise RuntimeError("target page unavailable")
        return original(label, conditions, **kwargs)

    monkeypatch.setattr(mod, "AUTO_RELATION_BATCH_SIZE", 1)
    monkeypatch.setattr(graph, "query_entity", fail)
    with pytest.raises(RuntimeError, match="target page unavailable"):
        SVC.reconcile_for_instances([1])
    assert graph.edges == previous


@pytest.mark.django_db
def test_large_schedule_records_every_instance_once():
    from apps.cmdb.models.auto_relation_pending import AutoRelationPending

    mod.schedule_instance_auto_relation_reconcile(list(range(1, 10002)))
    assert AutoRelationPending.objects.filter(instance_id__isnull=False).count() == 10001


@pytest.mark.django_db
def test_schedule_records_instances_without_building_edges(graph):
    from apps.cmdb.models.auto_relation_pending import AutoRelationPending

    mod.schedule_instance_auto_relation_reconcile([1, 2])
    assert graph.edges == []
    assert list(AutoRelationPending.objects.order_by("instance_id").values_list("instance_id", flat=True)) == [1, 2]


def test_full_sync_uuid_idempotency(graph, monkeypatch):
    monkeypatch.setattr(mod, "model_association_info_search", lambda key: association(key))
    assert SVC.full_sync_rule("r1")["created"] == 2
    repeat = SVC.full_sync_rule("r1")
    assert (repeat["created"], repeat["skipped"], repeat["conflicts"]) == (0, 2, 0)


def test_shared_target_projection_unions_fields_across_source_models(graph, monkeypatch):
    graph.instances[1]["model_id"] = "other-source"
    graph.instances[1]["other"] = "c"
    graph.instances[3]["other"] = "c"
    first, second = association("r1"), association("r2")
    second["src_model_id"] = "other-source"
    second["auto_relation_rule"]["rules"][0]["match_pairs"][0].update(src_field_id="other", dst_field_id="other")
    monkeypatch.setattr(mod, "model_association_search", lambda model: [first, second])
    result = SVC.reconcile_for_instances([1, 2])
    assert result["created"] == 2
    target_queries = [kwargs for conditions, kwargs in graph.queries if conditions[0]["value"] == "target"]
    assert len(target_queries) == 1
    assert set(target_queries[0]["fields"]) == {"model_id", "inst_uuid", "key", "other"}


def test_reconcile_reports_failed_instance_and_continues_other_sources(graph, monkeypatch):
    original = graph.create_edge

    def fail_first_source(label, src_id, *args, **kwargs):
        if src_id == graph.instances[0]["_id"]:
            raise RuntimeError("graph unavailable")
        return original(label, src_id, *args, **kwargs)

    monkeypatch.setattr(graph, "create_edge", fail_first_source)
    result = SVC.reconcile_for_instances([1, 2])
    assert result["success"] is False
    assert result["failed"] == [{"instance_id": 1, "error": "graph unavailable"}]
    assert result["created"] == 2
    assert all(edge["src_inst_uuid"] == graph.instances[1]["inst_uuid"] for edge in graph.edges)


def node(i, model, **fields):
    row = {"_id": i, "inst_uuid": str(UUID(int=i, version=4)), "model_id": model}
    row.update(fields)
    return row


def constrained_association(mapping, src_field):
    return {
        "model_asst_id": "r-constrained",
        "src_model_id": "source",
        "dst_model_id": "target",
        "mapping": mapping,
        "asst_id": "link",
        "auto_relation_rule": {
            "version": 1,
            "rules": [
                {
                    "rule_id": "r-constrained",
                    "enabled": True,
                    "match_pairs": [{"src_field_id": src_field, "dst_field_id": "key", "matching_rule": "exact"}],
                }
            ],
        },
    }


def edge_pairs(graph):
    return {(edge["src_inst_uuid"], edge["dst_inst_uuid"]) for edge in graph.edges}


def wire_real_mapping_check(monkeypatch, graph, association):
    """让约束校验和全量同步读同一张内存图，不把 check_asso_mapping 换成空实现。"""
    monkeypatch.setattr(mod, "GraphClient", lambda: graph)
    monkeypatch.setattr("apps.cmdb.services.instance.GraphClient", lambda: graph)
    monkeypatch.setattr(mod, "model_association_info_search", lambda _key: association)
    monkeypatch.setattr("apps.cmdb.services.instance.ModelManage.model_association_info_search", lambda _model_asst_id: association)


def owned_auto_edge(association, src_uuid, dst_uuid, edge_id=1):
    return {
        "_id": edge_id,
        "model_asst_id": association["model_asst_id"],
        "src_inst_uuid": src_uuid,
        "dst_inst_uuid": dst_uuid,
        AUTO_RELATION_EDGE_SOURCE_FIELD: AUTO_RELATION_EDGE_SOURCE,
        AUTO_RELATION_EDGE_RULE_ID_FIELD: association["model_asst_id"],
    }


@pytest.mark.parametrize("mapping", ["1:n", "1:1"])
@pytest.mark.parametrize("source_a_id,source_b_id", [(1, 2), (2, 1)])
def test_full_sync_replaces_constrained_source_in_one_pass(monkeypatch, mapping, source_a_id, source_b_id):
    source_a = node(source_a_id, "source", legacy="other", current="match")
    source_b = node(source_b_id, "source", legacy="match", current="other")
    target = node(11, "target", key="match")
    graph = MemoryGraph([source_a, source_b, target])
    association = constrained_association(mapping, "legacy")
    wire_real_mapping_check(monkeypatch, graph, association)

    first = SVC.full_sync_rule(association["model_asst_id"])
    assert first["conflicts"] == 0
    assert edge_pairs(graph) == {(source_b["inst_uuid"], target["inst_uuid"])}
    assert graph.edges[0][AUTO_RELATION_EDGE_SOURCE_FIELD] == AUTO_RELATION_EDGE_SOURCE

    association["auto_relation_rule"]["rules"][0]["match_pairs"][0]["src_field_id"] = "current"
    second = SVC.full_sync_rule(association["model_asst_id"])
    assert edge_pairs(graph) == {(source_a["inst_uuid"], target["inst_uuid"])}
    assert second["conflicts"] == 0
    assert graph.edges[0][AUTO_RELATION_EDGE_SOURCE_FIELD] == AUTO_RELATION_EDGE_SOURCE


@pytest.mark.parametrize("mapping", ["1:n", "1:1"])
def test_full_sync_keeps_manual_edge_and_conflicts(monkeypatch, mapping):
    source_a = node(1, "source", key="match")
    source_b = node(2, "source", key="other")
    target = node(11, "target", key="match")
    graph = MemoryGraph([source_a, source_b, target])
    association = constrained_association(mapping, "key")
    wire_real_mapping_check(monkeypatch, graph, association)
    manual = {
        "_id": 1,
        "model_asst_id": association["model_asst_id"],
        "src_inst_uuid": source_b["inst_uuid"],
        "dst_inst_uuid": target["inst_uuid"],
        "association_source": "manual",
    }
    graph.edges.append(manual)

    result = SVC.full_sync_rule(association["model_asst_id"])
    assert graph.edges == [manual]
    assert result["created"] == 0
    assert result["deleted"] == 0
    assert result["conflicts"] == 1


@pytest.mark.parametrize("failed_model", ["source", "target"])
def test_full_sync_failed_snapshot_never_deletes_existing_edges(monkeypatch, failed_model):
    source_a = node(1, "source", legacy="other", current="match")
    source_b = node(2, "source", legacy="match", current="other")
    target = node(11, "target", key="match")
    spare = node(12, "target", key="spare")
    graph = MemoryGraph([source_a, source_b, target, spare])
    association = constrained_association("1:n", "legacy")
    wire_real_mapping_check(monkeypatch, graph, association)
    assert SVC.full_sync_rule(association["model_asst_id"])["created"] == 1
    previous = list(graph.edges)
    association["auto_relation_rule"]["rules"][0]["match_pairs"][0]["src_field_id"] = "current"
    original = graph.query_entity

    def fail(label, conditions, **kwargs):
        model_id = next(condition["value"] for condition in conditions if condition["field"] == "model_id")
        paged = any(condition.get("type") == "id>" for condition in conditions)
        exact_page = any(condition.get("type") in {"str[]", "int[]"} for condition in conditions)
        if model_id == failed_model and (paged or exact_page):
            raise RuntimeError(f"{failed_model} snapshot unavailable")
        return original(label, conditions, **kwargs)

    monkeypatch.setattr(mod, "AUTO_RELATION_BATCH_SIZE", 1)
    monkeypatch.setattr(graph, "query_entity", fail)
    with pytest.raises(RuntimeError, match=f"{failed_model} snapshot unavailable"):
        SVC.full_sync_rule(association["model_asst_id"])
    assert graph.edges == previous


@pytest.mark.parametrize("mapping", ["1:n", "1:1"])
def test_full_sync_keeps_later_matching_auto_edge_as_conflict(monkeypatch, mapping):
    early = node(1, "source", key="match")
    late = node(2, "source", key="match")
    target = node(11, "target", key="match")
    graph = MemoryGraph([early, late, target])
    association = constrained_association(mapping, "key")
    wire_real_mapping_check(monkeypatch, graph, association)
    graph.edges.append(owned_auto_edge(association, late["inst_uuid"], target["inst_uuid"]))

    result = SVC.full_sync_rule(association["model_asst_id"])
    assert edge_pairs(graph) == {(late["inst_uuid"], target["inst_uuid"])}
    assert graph.edges[0][AUTO_RELATION_EDGE_SOURCE_FIELD] == AUTO_RELATION_EDGE_SOURCE
    assert result["created"] == 0
    assert result["deleted"] == 0
    assert result["conflicts"] >= 1


def _target_queries(graph):
    return [
        conditions
        for conditions, _kwargs in graph.queries
        if any(condition.get("field") == "model_id" and condition.get("value") == "target" for condition in conditions)
    ]


def test_exact_instance_reconcile_queries_targets_by_value_in(graph):
    graph.instances.append(instance(99, "target", "unrelated"))
    result = SVC.reconcile_for_instances([1, 2])
    assert result["created"] == 4
    in_values = [condition["value"] for conditions in _target_queries(graph) for condition in conditions if condition.get("type") == "str[]"]
    assert in_values
    assert set(in_values[0]) == {"a", "b"}
    assert "unrelated" not in in_values[0]


def test_stale_auto_edge_deleted_when_no_target_matches_in_query(graph):
    first = SVC.reconcile_for_instances([1])
    assert first["created"] == 2
    graph.instances[0]["key"] = "gone"
    second = SVC.reconcile_for_instances([1])
    assert second["deleted"] == 2
    assert second["created"] == 0
    assert all(edge["src_inst_uuid"] != graph.instances[0]["inst_uuid"] for edge in graph.edges)


def test_instance_batch_queries_existing_edges_once_with_in(graph):
    result = SVC.reconcile_for_instances([1, 2])
    assert result["created"] == 4
    assert len(graph.edge_queries) == 1
    conditions = graph.edge_queries[0]
    src = next(condition for condition in conditions if condition["field"] == "src_inst_uuid")
    rules = next(condition for condition in conditions if condition["field"] == "model_asst_id")
    assert src["type"] == "str[]"
    assert set(src["value"]) == {graph.instances[0]["inst_uuid"], graph.instances[1]["inst_uuid"]}
    assert rules["type"] == "str[]"
    assert set(rules["value"]) == {"r1", "r2"}


def test_contains_rule_still_loads_all_destination_instances(graph, monkeypatch):
    assoc = association("r-contains")
    assoc["auto_relation_rule"]["rules"][0]["match_pairs"][0]["matching_rule"] = "contains"
    monkeypatch.setattr(mod, "model_association_search", lambda _model: [assoc])
    graph.instances.append(instance(99, "target", "zzz"))
    result = SVC.reconcile_for_instances([1])
    assert result["created"] == 1
    target_ops = {condition.get("type") for conditions in _target_queries(graph) for condition in conditions}
    assert "str[]" not in target_ops


def test_exact_in_target_query_pages_all_matches(graph, monkeypatch):
    monkeypatch.setattr(mod, "AUTO_RELATION_BATCH_SIZE", 2)
    monkeypatch.setattr(mod, "model_association_search", lambda _model: [association("r1")])
    graph.instances = [instance(1, "source", "a")] + [instance(10 + i, "target", "a") for i in range(5)]
    result = SVC.reconcile_for_instances([1])
    assert result["created"] == 5
    in_queries = [conditions for conditions in _target_queries(graph) if any(condition.get("type") == "str[]" for condition in conditions)]
    assert len(in_queries) >= 3


def test_full_sync_exact_page_queries_existing_edges_once(graph, monkeypatch):
    monkeypatch.setattr(mod, "model_association_info_search", lambda key: association(key))
    result = SVC.full_sync_rule("r1")
    assert result["created"] == 2
    # delete 相位 + create 相位各一批，不再按源实例逐条查边。
    assert len(graph.edge_queries) == 2
    for conditions in graph.edge_queries:
        src = next(condition for condition in conditions if condition["field"] == "src_inst_uuid")
        assert src["type"] == "str[]"
        assert set(src["value"]) == {graph.instances[0]["inst_uuid"], graph.instances[1]["inst_uuid"]}


def test_list_exact_source_value_keeps_matching_auto_edge_without_scalar_in(monkeypatch):
    source = node(1, "source", ip_addr=["10.0.0.1"])
    target = node(11, "target", ip_addr=["10.0.0.1"])
    graph = MemoryGraph([source, target])
    assoc = association("r-list")
    assoc["auto_relation_rule"]["rules"][0]["match_pairs"][0].update(src_field_id="ip_addr", dst_field_id="ip_addr")
    monkeypatch.setattr(mod, "GraphClient", lambda: graph)
    monkeypatch.setattr(mod, "model_association_search", lambda _model: [assoc])
    monkeypatch.setattr("apps.cmdb.services.instance.InstanceManage.check_asso_mapping", lambda data: None)
    graph.edges.append(owned_auto_edge(assoc, source["inst_uuid"], target["inst_uuid"]))

    result = SVC.reconcile_for_instances([1])

    assert result["deleted"] == 0
    assert result["skipped"] == 1
    assert edge_pairs(graph) == {(source["inst_uuid"], target["inst_uuid"])}
    target_ops = {condition.get("type") for conditions in _target_queries(graph) for condition in conditions}
    assert "str[]" not in target_ops
    assert "int[]" not in target_ops


def test_int_exact_match_queries_targets_with_int_in(monkeypatch):
    source = node(1, "source", port=8080)
    target = node(11, "target", port=8080)
    spare = node(12, "target", port=80)
    graph = MemoryGraph([source, target, spare])
    assoc = association("r-port")
    assoc["auto_relation_rule"]["rules"][0]["match_pairs"][0].update(src_field_id="port", dst_field_id="port")
    monkeypatch.setattr(mod, "GraphClient", lambda: graph)
    monkeypatch.setattr(mod, "model_association_search", lambda _model: [assoc])
    monkeypatch.setattr("apps.cmdb.services.instance.InstanceManage.check_asso_mapping", lambda data: None)

    result = SVC.reconcile_for_instances([1])

    assert result["created"] == 1
    assert edge_pairs(graph) == {(source["inst_uuid"], target["inst_uuid"])}
    in_ops = [condition for conditions in _target_queries(graph) for condition in conditions if condition.get("type") in {"str[]", "int[]"}]
    assert in_ops
    assert in_ops[0]["type"] == "int[]"
    assert in_ops[0]["value"] == [8080]


def test_missing_source_uuid_still_deletes_stale_auto_edge(monkeypatch):
    source = node(1, "source", key="gone")
    source["inst_uuid"] = ""
    target = node(11, "target", key="match")
    graph = MemoryGraph([source, target])
    assoc = association("r-missing-uuid")
    monkeypatch.setattr(mod, "GraphClient", lambda: graph)
    monkeypatch.setattr(mod, "model_association_search", lambda _model: [assoc])
    monkeypatch.setattr("apps.cmdb.services.instance.InstanceManage.check_asso_mapping", lambda data: None)
    graph.edges.append(owned_auto_edge(assoc, "", target["inst_uuid"]))

    result = SVC.reconcile_for_instances([1])

    assert result["deleted"] == 1
    assert graph.edges == []
    assert any(
        any(condition.get("field") == "src_inst_uuid" and condition.get("type") == "str=" for condition in conditions)
        for conditions in graph.edge_queries
    )


def test_batch_edge_query_chunks_source_uuids(monkeypatch):
    monkeypatch.setattr(mod, "AUTO_RELATION_BATCH_SIZE", 2)
    monkeypatch.setattr(mod, "model_association_search", lambda _model: [association("r1")])
    sources = [instance(index, "source", "a") for index in range(1, 6)]
    graph = MemoryGraph(sources + [instance(11, "target", "a")])
    monkeypatch.setattr(mod, "GraphClient", lambda: graph)
    monkeypatch.setattr("apps.cmdb.services.instance.InstanceManage.check_asso_mapping", lambda data: None)

    result = SVC.reconcile_for_instances([source["_id"] for source in sources])

    assert result["created"] == 5
    src_chunks = []
    for conditions in graph.edge_queries:
        src = next(condition for condition in conditions if condition["field"] == "src_inst_uuid")
        assert src["type"] == "str[]"
        assert len(src["value"]) <= 2
        src_chunks.append(list(src["value"]))
    assert len(src_chunks) >= 3
    assert {uuid for chunk in src_chunks for uuid in chunk} == {source["inst_uuid"] for source in sources}
