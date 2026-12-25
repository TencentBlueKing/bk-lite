from apps.operation_analysis.services.application3d.relations import project_application_hosts, project_system_applications


class _FakeGraph:
    def __init__(self, edges):
        self._edges = edges

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def query_edge(self, _label, params, return_entity=True):
        field = next(item["field"] for item in params if item["field"] in {"src_inst_uuid", "dst_inst_uuid"})
        values = set(next(item["value"] for item in params if item["field"] == field))
        asst = next(item["value"] for item in params if item["field"] == "model_asst_id")
        matched = []
        for edge in self._edges:
            if edge.get("model_asst_id") != asst:
                continue
            if edge.get(field) in values:
                # Mirror GraphClient return_entity=True shape when requested.
                if return_entity:
                    matched.append(
                        {
                            "edge": edge,
                            "src": {
                                "inst_uuid": edge.get("src_inst_uuid"),
                                "model_id": edge.get("src_model_id"),
                            },
                            "dst": {
                                "inst_uuid": edge.get("dst_inst_uuid"),
                                "model_id": edge.get("dst_model_id"),
                            },
                        }
                    )
                else:
                    matched.append(edge)
        return matched


def test_project_application_hosts_exact_asst_and_direction(monkeypatch):
    edges = [
        {
            "model_asst_id": "application_run_host",
            "src_model_id": "application",
            "dst_model_id": "host",
            "src_inst_uuid": "app-1",
            "dst_inst_uuid": "host-1",
        },
        {
            "model_asst_id": "application_run_host",
            "src_model_id": "application",
            "dst_model_id": "host",
            "src_inst_uuid": "app-1",
            "dst_inst_uuid": "host-1",
        },
        {
            "model_asst_id": "application_run_host",
            "src_model_id": "application",
            "dst_model_id": "mysql",
            "src_inst_uuid": "app-2",
            "dst_inst_uuid": "db-1",
        },
        {
            "model_asst_id": "other_asst",
            "src_model_id": "application",
            "dst_model_id": "host",
            "src_inst_uuid": "app-1",
            "dst_inst_uuid": "host-x",
        },
    ]
    monkeypatch.setattr(
        "apps.module_link.services.application_relations.GraphClient",
        lambda: _FakeGraph(edges),
    )

    mapping = project_application_hosts(["app-1", "app-2"])
    assert mapping["app-1"] == ["host-1"]
    assert mapping["app-2"] == []


def test_project_system_applications_contains(monkeypatch):
    edges = [
        {
            "model_asst_id": "system_contains_application",
            "src_model_id": "system",
            "dst_model_id": "application",
            "src_inst_uuid": "sys-1",
            "dst_inst_uuid": "app-1",
        },
        {
            "model_asst_id": "system_contains_application",
            "src_model_id": "system",
            "dst_model_id": "application",
            "src_inst_uuid": "sys-1",
            "dst_inst_uuid": "app-1",
        },
        {
            "model_asst_id": "system_contains_application",
            "src_model_id": "system",
            "dst_model_id": "host",
            "src_inst_uuid": "sys-1",
            "dst_inst_uuid": "host-1",
        },
        {
            "model_asst_id": "other_asst",
            "src_model_id": "system",
            "dst_model_id": "application",
            "src_inst_uuid": "sys-1",
            "dst_inst_uuid": "app-x",
        },
    ]
    monkeypatch.setattr(
        "apps.module_link.services.application_relations.GraphClient",
        lambda: _FakeGraph(edges),
    )
    mapping = project_system_applications(["sys-1", "sys-empty"])
    assert mapping["sys-1"] == ["app-1"]
    assert mapping["sys-empty"] == []


def test_project_system_applications_fills_model_from_entities(monkeypatch):
    edges = [
        {
            "model_asst_id": "system_contains_application",
            "src_inst_uuid": "sys-1",
            "dst_inst_uuid": "app-1",
        }
    ]

    class _EntityGraph(_FakeGraph):
        def query_edge(self, _label, params, return_entity=True):
            field = next(item["field"] for item in params if item["field"] in {"src_inst_uuid", "dst_inst_uuid"})
            values = set(next(item["value"] for item in params if item["field"] == field))
            asst = next(item["value"] for item in params if item["field"] == "model_asst_id")
            matched = []
            for edge in self._edges:
                if edge.get("model_asst_id") != asst or edge.get(field) not in values:
                    continue
                matched.append(
                    {
                        "edge": edge,
                        "src": {"inst_uuid": "sys-1", "model_id": "system"},
                        "dst": {"inst_uuid": "app-1", "model_id": "application"},
                    }
                )
            return matched

    monkeypatch.setattr(
        "apps.module_link.services.application_relations.GraphClient",
        lambda: _EntityGraph(edges),
    )
    mapping = project_system_applications(["sys-1"])
    assert mapping["sys-1"] == ["app-1"]


def test_application_hosts_keeps_batch_order_and_missing_model_fallback(monkeypatch):
    calls = []

    class Graph(_FakeGraph):
        def query_edge(self, _label, params, return_entity=True):
            calls.append((params[1]["field"], list(params[1]["value"])))
            return [
                {
                    "edge": {"src_inst_uuid": "a", "dst_model_id": "host"},
                    "src": {"model_id": "application"},
                    "dst": {"inst_uuid": "h"},
                }
            ]

    monkeypatch.setattr("apps.module_link.services.application_relations.GraphClient", lambda: Graph([]))
    ids = ["a"] * 100 + ["b"]
    assert project_application_hosts(ids) == {"a": ["h"], "b": []}
    assert calls == [(side, batch) for batch in (ids[:100], ids[100:]) for side in ("src_inst_uuid", "dst_inst_uuid")]
