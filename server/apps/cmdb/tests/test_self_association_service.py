"""同模型自关联列表：对端选取、边去重、返回真实端点。"""

from uuid import uuid4

from apps.cmdb.services.instance import InstanceManage


class _EdgeGraph:
    def __init__(self, edges):
        self.edges = edges

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def query_edge(self, label, params, return_entity=True):
        matched = []
        for item in self.edges:
            edge = item["edge"]
            if all(self._matches(edge, param) for param in params):
                matched.append(item if return_entity else edge)
        return matched

    @staticmethod
    def _matches(edge, param):
        value = edge.get(param["field"])
        if param["type"] == "str[]":
            return value in set(param["value"])
        return value == param["value"]


def _self_edge(edge_id, src_uuid, dst_uuid, src_name, dst_name):
    return {
        "edge": {
            "_id": edge_id,
            "model_asst_id": "application_relate_application",
            "src_inst_uuid": src_uuid,
            "dst_inst_uuid": dst_uuid,
            "src_model_id": "application",
            "dst_model_id": "application",
            "asst_id": "relate",
        },
        "src": {"inst_uuid": src_uuid, "model_id": "application", "inst_name": src_name},
        "dst": {"inst_uuid": dst_uuid, "model_id": "application", "inst_name": dst_name},
    }


def _cross_edge(edge_id, src_uuid, dst_uuid):
    return {
        "edge": {
            "_id": edge_id,
            "model_asst_id": "host_run_application",
            "src_inst_uuid": src_uuid,
            "dst_inst_uuid": dst_uuid,
            "src_model_id": "host",
            "dst_model_id": "application",
            "asst_id": "run",
        },
        "src": {"inst_uuid": src_uuid, "model_id": "host", "inst_name": "host-1"},
        "dst": {"inst_uuid": dst_uuid, "model_id": "application", "inst_name": "app-1"},
    }


def test_self_association_list_returns_peer_and_real_endpoints(monkeypatch):
    src_uuid = str(uuid4())
    dst_uuid = str(uuid4())
    graph = _EdgeGraph([_self_edge(11, src_uuid, dst_uuid, "app-A", "app-B")])
    monkeypatch.setattr("apps.cmdb.services.instance.GraphClient", lambda: graph)

    groups = InstanceManage.instance_association_instance_list_by_uuid("application", src_uuid)

    assert len(groups) == 1
    assert groups[0]["inst_count"] == 1
    peer = groups[0]["inst_list"][0]
    assert peer["inst_uuid"] == dst_uuid
    assert peer["inst_name"] == "app-B"
    assert peer["src_inst_uuid"] == src_uuid
    assert peer["dst_inst_uuid"] == dst_uuid


def test_self_association_list_from_target_returns_source_peer(monkeypatch):
    src_uuid = str(uuid4())
    dst_uuid = str(uuid4())
    graph = _EdgeGraph([_self_edge(12, src_uuid, dst_uuid, "app-A", "app-B")])
    monkeypatch.setattr("apps.cmdb.services.instance.GraphClient", lambda: graph)

    groups = InstanceManage.instance_association_instance_list_by_uuid("application", dst_uuid)

    assert groups[0]["inst_count"] == 1
    peer = groups[0]["inst_list"][0]
    assert peer["inst_uuid"] == src_uuid
    assert peer["inst_name"] == "app-A"
    assert peer["src_inst_uuid"] == src_uuid
    assert peer["dst_inst_uuid"] == dst_uuid


def test_self_loop_edge_is_listed_once(monkeypatch):
    inst_uuid = str(uuid4())
    graph = _EdgeGraph([_self_edge(13, inst_uuid, inst_uuid, "app-A", "app-A")])
    monkeypatch.setattr("apps.cmdb.services.instance.GraphClient", lambda: graph)

    groups = InstanceManage.instance_association_instance_list_by_uuid("application", inst_uuid)

    assert groups[0]["inst_count"] == 1
    assert len(groups[0]["inst_list"]) == 1


def test_cross_model_association_list_keeps_direction(monkeypatch):
    host_uuid = str(uuid4())
    app_uuid = str(uuid4())
    graph = _EdgeGraph([_cross_edge(21, host_uuid, app_uuid)])
    monkeypatch.setattr("apps.cmdb.services.instance.GraphClient", lambda: graph)

    host_groups = InstanceManage.instance_association_instance_list_by_uuid("host", host_uuid)
    app_groups = InstanceManage.instance_association_instance_list_by_uuid("application", app_uuid)

    assert host_groups[0]["inst_list"][0]["inst_uuid"] == app_uuid
    assert host_groups[0]["inst_list"][0]["src_inst_uuid"] == host_uuid
    assert host_groups[0]["inst_list"][0]["dst_inst_uuid"] == app_uuid
    assert app_groups[0]["inst_list"][0]["inst_uuid"] == host_uuid
    assert app_groups[0]["inst_count"] == 1


def test_self_association_raw_edges_are_deduped(monkeypatch):
    src_uuid = str(uuid4())
    dst_uuid = str(uuid4())
    entity = _self_edge(31, src_uuid, dst_uuid, "app-A", "app-B")
    graph = _EdgeGraph([entity])
    monkeypatch.setattr("apps.cmdb.services.instance.GraphClient", lambda: graph)

    edges = InstanceManage.instance_association_by_uuid("application", src_uuid)

    assert len(edges) == 1
    assert edges[0]["_id"] == 31
    assert edges[0]["src_inst_uuid"] == src_uuid
    assert edges[0]["dst_inst_uuid"] == dst_uuid


def test_self_loop_raw_edges_are_deduped(monkeypatch):
    inst_uuid = str(uuid4())
    graph = _EdgeGraph([_self_edge(32, inst_uuid, inst_uuid, "app-A", "app-A")])
    monkeypatch.setattr("apps.cmdb.services.instance.GraphClient", lambda: graph)

    edges = InstanceManage.instance_association_by_uuid("application", inst_uuid)

    assert len(edges) == 1
    assert edges[0]["_id"] == 32


def test_self_association_nn_lists_both_peers(monkeypatch):
    src_uuid = str(uuid4())
    dst_b = str(uuid4())
    dst_c = str(uuid4())
    graph = _EdgeGraph(
        [
            _self_edge(41, src_uuid, dst_b, "app-A", "app-B"),
            _self_edge(42, src_uuid, dst_c, "app-A", "app-C"),
        ]
    )
    monkeypatch.setattr("apps.cmdb.services.instance.GraphClient", lambda: graph)

    groups = InstanceManage.instance_association_instance_list_by_uuid("application", src_uuid)

    assert groups[0]["inst_count"] == 2
    peers = {item["inst_uuid"] for item in groups[0]["inst_list"]}
    assert peers == {dst_b, dst_c}
    endpoints = {(item["src_inst_uuid"], item["dst_inst_uuid"]) for item in groups[0]["inst_list"]}
    assert endpoints == {(src_uuid, dst_b), (src_uuid, dst_c)}


def test_self_association_endpoints_only_returns_real_edge_ends(monkeypatch):
    src_uuid = str(uuid4())
    dst_uuid = str(uuid4())
    graph = _EdgeGraph([_self_edge(51, src_uuid, dst_uuid, "app-A", "app-B")])
    monkeypatch.setattr("apps.cmdb.services.instance.GraphClient", lambda: graph)

    groups = InstanceManage.instance_association_instance_list_by_uuid(
        "application",
        src_uuid,
        endpoints_only=True,
    )

    assert groups[0]["inst_count"] == 1
    peer = groups[0]["inst_list"][0]
    assert peer["src_inst_uuid"] == src_uuid
    assert peer["dst_inst_uuid"] == dst_uuid
