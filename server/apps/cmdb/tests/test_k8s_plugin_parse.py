"""CollectK8sMetrics 解析逻辑单元测试。

对照 apps/cmdb/collection/collect_plugin/k8s.py：node/pod/workload/namespace 四类指标
的格式化（inst_name 拼接、关联关系构建、资源单位换算、ReplicaSet 归属推导、注解解析）。

VM 查询边界（Collection.query）被打桩；其余全部跑真实解析逻辑并断言真实输出。
"""
import pydantic.root_model  # noqa: F401

from apps.cmdb.collection.collect_plugin.k8s import CollectK8sMetrics
from apps.cmdb.collection.constants import (
    K8S_NODE_INFO,
    K8S_NODE_ROLE,
    K8S_NODE_STATUS_CAPACITY,
    K8S_POD_CONTAINER_RESOURCE_LIMITS,
    K8S_POD_CONTAINER_RESOURCE_REQUESTS,
    K8S_POD_INFO,
    K8S_WORKLOAD_REPLICASET,
    K8S_WORKLOAD_REPLICASET_OWNER,
    NODE_CLUSTER_RELATION,
    POD_NODE_RELATION,
    POD_WORKLOAD_RELATION,
    REPLICAS_METRICS,
    WORKLOAD_NAMESPACE_RELATION,
)

CLUSTER = "prod-cluster"


def _runner(monkeypatch, replicas_map=None):
    """构造一个 runner，并打桩 search_replicas（避免真实 VM 查询）。"""
    monkeypatch.setattr(CollectK8sMetrics, "search_replicas", lambda self: replicas_map or {})
    return CollectK8sMetrics(cluster_name=CLUSTER)


# --------------------------------------------------------------------------
# collector_cluster_id 退化
# --------------------------------------------------------------------------
def test_collector_cluster_id_falls_back_to_cluster_name(monkeypatch):
    monkeypatch.setattr(CollectK8sMetrics, "search_replicas", lambda self: {})
    r = CollectK8sMetrics(cluster_name=CLUSTER)
    assert r.collector_cluster_id == CLUSTER


def test_collector_cluster_id_explicit(monkeypatch):
    monkeypatch.setattr(CollectK8sMetrics, "search_replicas", lambda self: {})
    r = CollectK8sMetrics(cluster_name=CLUSTER, collector_cluster_id="vm-id-123")
    assert r.collector_cluster_id == "vm-id-123"


def test_search_replicas_queries_metric_name_regex(monkeypatch):
    captured = {}

    def _query(self, sql, **kwargs):
        captured["sql"] = sql
        return {"data": {"result": []}}

    monkeypatch.setattr("apps.cmdb.collection.collect_plugin.k8s.Collection.query", _query)
    runner = CollectK8sMetrics(cluster_name=CLUSTER)
    assert runner.search_replicas() == {}
    sql = captured["sql"]
    assert "__name__=~" in sql
    assert " or " not in sql
    assert 'instance_id="prod-cluster"' in sql
    for name in REPLICAS_METRICS:
        assert name in sql


# --------------------------------------------------------------------------
# format_namespace_metrics
# --------------------------------------------------------------------------
def test_format_namespace_metrics(monkeypatch):
    r = _runner(monkeypatch)
    r.collection_metrics_dict["namespace"] = [{"namespace": "default"}, {"namespace": "kube-system"}]
    r.format_namespace_metrics()
    out = r.result["k8s_namespace"]
    names = sorted(i["name"] for i in out)
    assert names == ["default", "kube-system"]
    first = next(i for i in out if i["name"] == "default")
    assert first["inst_name"] == f"default({CLUSTER})"
    assert first["self_cluster"] == CLUSTER
    assert first["assos"][0]["model_id"] == "k8s_cluster"
    assert first["assos"][0]["inst_name"] == CLUSTER
    assert first["tag"] == []


# --------------------------------------------------------------------------
# format_node_metrics
# --------------------------------------------------------------------------
def test_format_node_metrics_full(monkeypatch):
    r = _runner(monkeypatch)
    r.collection_metrics_dict["node"] = [
        {
            "index_key": K8S_NODE_INFO,
            "node": "node-1",
            "internal_ip": "10.0.0.5",
            "os_image": "Ubuntu 22.04",
            "kernel_version": "5.15",
            "kubelet_version": "v1.28",
            "container_runtime_version": "containerd://1.6",
            "pod_cidr": "10.244.0.0/24",
        },
        {"index_key": K8S_NODE_ROLE, "node": "node-1", "role": "master"},
        {"index_key": K8S_NODE_ROLE, "node": "node-1", "role": "worker"},
        {"index_key": K8S_NODE_STATUS_CAPACITY, "node": "node-1", "resource": "cpu", "index_value": "8"},
        {"index_key": K8S_NODE_STATUS_CAPACITY, "node": "node-1", "resource": "memory", "index_value": str(16 * 1024**3)},
        {"index_key": K8S_NODE_STATUS_CAPACITY, "node": "node-1", "resource": "ephemeral_storage", "index_value": str(100 * 1024**3)},
    ]
    r.format_node_metrics()
    out = r.result["k8s_node"]
    assert len(out) == 1
    node = out[0]
    assert node["inst_name"] == f"node-1({CLUSTER})"
    assert node["ip_addr"] == "10.0.0.5"
    assert node["cpu"] == 8
    assert node["memory"] == 16  # GiB 换算
    assert node["storage"] == 100
    assert node["role"] == "master,worker"
    assert node["assos"][0]["model_asst_id"] == NODE_CLUSTER_RELATION


def test_format_node_metrics_drops_falsy_fields(monkeypatch):
    r = _runner(monkeypatch)
    r.collection_metrics_dict["node"] = [
        {"index_key": K8S_NODE_INFO, "node": "n2", "internal_ip": "", "os_image": None},
    ]
    r.format_node_metrics()
    node = r.result["k8s_node"][0]
    # 空值字段被过滤
    assert "ip_addr" not in node
    assert "os_version" not in node
    assert "role" not in node
    assert node["name"] == "n2"


# --------------------------------------------------------------------------
# format_pod_metrics
# --------------------------------------------------------------------------
def test_format_pod_metrics_with_node_and_workload_assos(monkeypatch):
    r = _runner(monkeypatch)
    # Pod 关联只认 owner 指标，并按命名空间区分 ReplicaSet
    r.collection_metrics_dict["workload"] = [
        {
            "index_key": K8S_WORKLOAD_REPLICASET_OWNER,
            "namespace": "default",
            "replicaset": "web-rs-abc",
            "owner_name": "web-deploy",
        },
    ]
    r.collection_metrics_dict["pod"] = [
        {
            "index_key": K8S_POD_INFO,
            "pod": "web-rs-abc-x1",
            "namespace": "default",
            "pod_ip": "10.244.0.10",
            "node": "node-1",
            "created_by_kind": "ReplicaSet",
            "created_by_name": "web-rs-abc",
        },
        {"index_key": K8S_POD_CONTAINER_RESOURCE_LIMITS, "pod": "web-rs-abc-x1", "namespace": "default", "resource": "cpu", "index_value": "2"},
        {
            "index_key": K8S_POD_CONTAINER_RESOURCE_LIMITS,
            "pod": "web-rs-abc-x1",
            "namespace": "default",
            "resource": "memory",
            "index_value": str(2 * 1024**3),
        },
        {"index_key": K8S_POD_CONTAINER_RESOURCE_REQUESTS, "pod": "web-rs-abc-x1", "namespace": "default", "resource": "cpu", "index_value": "1"},
    ]
    r.format_pod_metrics()
    out = r.result["k8s_pod"]
    pod = out[0]
    assert pod["inst_name"] == f"web-rs-abc-x1({CLUSTER}/default)"
    assert pod["ip_addr"] == "10.244.0.10"
    assert pod["limit_cpu"] == 2.0
    assert pod["limit_memory"] == 2  # GiB
    assert pod["request_cpu"] == 1.0
    # ReplicaSet → 通过 workload index 找到 deployment
    assert pod["k8s_workload"] == "web-deploy"
    asso_models = {a["model_asst_id"] for a in pod["assos"]}
    assert POD_NODE_RELATION in asso_models
    assert POD_WORKLOAD_RELATION in asso_models


def test_format_pod_metrics_replicaset_without_workload_falls_back_to_namespace(monkeypatch):
    r = _runner(monkeypatch)
    r.collection_metrics_dict["workload"] = []  # 无匹配 workload
    r.collection_metrics_dict["pod"] = [
        {
            "index_key": K8S_POD_INFO,
            "pod": "orphan-x",
            "namespace": "ns1",
            "created_by_kind": "ReplicaSet",
            "created_by_name": "missing-rs",
            "node": None,
        },
    ]
    r.format_pod_metrics()
    pod = r.result["k8s_pod"][0]
    # 回退到 namespace 关联，且无 node 关联
    asso_models = {a["model_asst_id"] for a in pod["assos"]}
    assert POD_NODE_RELATION not in asso_models
    from apps.cmdb.collection.constants import POD_NAMESPACE_RELATION

    assert POD_NAMESPACE_RELATION in asso_models


def test_format_pod_metrics_ignores_replicaset_rows_after_owner(monkeypatch):
    r = _runner(monkeypatch)
    r.collection_metrics_dict["workload"] = [
        {
            "index_key": K8S_WORKLOAD_REPLICASET_OWNER,
            "namespace": "default",
            "replicaset": "web-rs-abc",
            "owner_kind": "Deployment",
            "owner_name": "web-deploy",
        },
        {"index_key": K8S_WORKLOAD_REPLICASET, "namespace": "default", "replicaset": "web-rs-abc"},
        {"index_key": "prometheus_kube_replicaset_labels", "namespace": "default", "replicaset": "web-rs-abc", "label_app": "web"},
    ]
    r.collection_metrics_dict["pod"] = [
        {
            "index_key": K8S_POD_INFO,
            "pod": "web-rs-abc-x1",
            "namespace": "default",
            "created_by_kind": "ReplicaSet",
            "created_by_name": "web-rs-abc",
            "node": "node-1",
        },
    ]
    r.format_pod_metrics()
    pod = r.result["k8s_pod"][0]
    assert pod["k8s_workload"] == "web-deploy"
    assert any(asso["inst_name"] == f"web-deploy({CLUSTER}/default)" for asso in pod["assos"])


def test_format_pod_metrics_same_replicaset_name_stays_in_namespace(monkeypatch):
    r = _runner(monkeypatch)
    r.collection_metrics_dict["workload"] = [
        {
            "index_key": K8S_WORKLOAD_REPLICASET_OWNER,
            "namespace": "ns-a",
            "replicaset": "shared-rs",
            "owner_name": "deploy-a",
        },
        {
            "index_key": K8S_WORKLOAD_REPLICASET_OWNER,
            "namespace": "ns-b",
            "replicaset": "shared-rs",
            "owner_name": "deploy-b",
        },
    ]
    r.collection_metrics_dict["pod"] = [
        {
            "index_key": K8S_POD_INFO,
            "pod": "shared-rs-a",
            "namespace": "ns-a",
            "created_by_kind": "ReplicaSet",
            "created_by_name": "shared-rs",
        },
        {
            "index_key": K8S_POD_INFO,
            "pod": "shared-rs-b",
            "namespace": "ns-b",
            "created_by_kind": "ReplicaSet",
            "created_by_name": "shared-rs",
        },
    ]
    r.format_pod_metrics()
    pods = {pod["name"]: pod for pod in r.result["k8s_pod"]}
    assert pods["shared-rs-a"]["k8s_workload"] == "deploy-a"
    assert pods["shared-rs-b"]["k8s_workload"] == "deploy-b"
    assert any(asso["inst_name"] == f"deploy-a({CLUSTER}/ns-a)" for asso in pods["shared-rs-a"]["assos"])
    assert any(asso["inst_name"] == f"deploy-b({CLUSTER}/ns-b)" for asso in pods["shared-rs-b"]["assos"])


def test_format_pod_metrics_empty_owner_falls_back_to_namespace(monkeypatch):
    r = _runner(monkeypatch)
    r.collection_metrics_dict["workload"] = [
        {
            "index_key": K8S_WORKLOAD_REPLICASET_OWNER,
            "namespace": "default",
            "replicaset": "lonely-rs",
            "owner_kind": "",
            "owner_name": "",
        },
    ]
    r.collection_metrics_dict["pod"] = [
        {
            "index_key": K8S_POD_INFO,
            "pod": "lonely-rs-x",
            "namespace": "default",
            "created_by_kind": "ReplicaSet",
            "created_by_name": "lonely-rs",
        },
    ]
    r.format_pod_metrics()
    pod = r.result["k8s_pod"][0]
    assert "k8s_workload" not in pod
    from apps.cmdb.collection.constants import POD_NAMESPACE_RELATION

    assert any(asso["model_asst_id"] == POD_NAMESPACE_RELATION for asso in pod["assos"])


def test_format_pod_metrics_direct_workload_kind(monkeypatch):
    r = _runner(monkeypatch)
    r.collection_metrics_dict["workload"] = []
    r.collection_metrics_dict["pod"] = [
        {
            "index_key": K8S_POD_INFO,
            "pod": "ds-pod",
            "namespace": "ns1",
            "created_by_kind": "DaemonSet",
            "created_by_name": "my-ds",
            "node": "node-9",
        },
    ]
    r.format_pod_metrics()
    pod = r.result["k8s_pod"][0]
    assert pod["k8s_workload"] == "my-ds"
    asso_models = {a["model_asst_id"] for a in pod["assos"]}
    assert POD_WORKLOAD_RELATION in asso_models


# --------------------------------------------------------------------------
# format_workload_metrics
# --------------------------------------------------------------------------
def test_format_workload_metrics_deployment_with_replicas(monkeypatch):
    r = _runner(monkeypatch, replicas_map={"deployment": {("default", "web-deploy"): "3"}})
    r.collection_metrics_dict["workload"] = [
        {
            "index_key": "prometheus_kube_deployment_created",
            "deployment": "web-deploy",
            "namespace": "default",
            "instance_id": "vm-1",
        },
    ]
    r.format_workload_metrics()
    out = r.result["k8s_workload"]
    wl = out[0]
    assert wl["name"] == "web-deploy"
    assert wl["workload_type"] == "deployment"
    assert wl["replicas"] == 3
    assert wl["inst_name"] == f"web-deploy({CLUSTER}/default)"
    assert wl["assos"][0]["model_asst_id"] == WORKLOAD_NAMESPACE_RELATION


def test_format_workload_metrics_replicaset_with_owner(monkeypatch):
    r = _runner(monkeypatch, replicas_map={})
    r.collection_metrics_dict["workload"] = [
        {
            "index_key": K8S_WORKLOAD_REPLICASET,
            "replicaset": "web-rs",
            "namespace": "default",
            "instance_id": "vm-1",
        },
        {
            "index_key": K8S_WORKLOAD_REPLICASET_OWNER,
            "replicaset": "web-rs",
            "namespace": "default",
            "owner_kind": "Deployment",
            "owner_name": "web-deploy",
        },
    ]
    r.format_workload_metrics()
    out = r.result["k8s_workload"]
    wl = out[0]
    # 有有效 owner 时仍是 ReplicaSet 自身；实例名保留所有者，便于按原实例更新
    assert wl["workload_type"] == "replicaset"
    assert wl["name"] == "web-rs"
    assert wl["replicaset_name"] == "web-rs"
    assert wl["inst_name"] == f"web-rs({CLUSTER}/web-deploy)"


def test_format_workload_metrics_replicaset_without_owner(monkeypatch):
    r = _runner(monkeypatch, replicas_map={})
    r.collection_metrics_dict["workload"] = [
        {
            "index_key": K8S_WORKLOAD_REPLICASET,
            "replicaset": "lonely-rs",
            "namespace": "default",
            "instance_id": "vm-1",
        },
    ]
    r.format_workload_metrics()
    wl = r.result["k8s_workload"][0]
    # 无 owner → 独立 replicaset
    assert wl["workload_type"] == "replicaset"
    assert wl["name"] == "lonely-rs"


def test_owned_replicasets_keep_their_own_workload_type(monkeypatch):
    """k8s-onedc-prd / sdops-im-prod：1 个 Deployment 与 3 个归属它的 ReplicaSet。

    列表应保留 4 条，工作负载类型分别是对象自身类型，Deployment 单独一条。
    副本数沿用现场核对结果：三条 ReplicaSet 为 0、0、2，Deployment 期望副本为 2。
    """
    cluster = "k8s-onedc-prd"
    namespace = "sdops-im-prod"
    deployment = "ops-im-admin"
    replicasets = (
        ("ops-im-admin-5c4fd8694", 0),
        ("ops-im-admin-5b699b43bc", 0),
        ("ops-im-admin-5743c8b4cd", 2),
    )
    replicas_map = {
        "deployment": {(namespace, deployment): 2},
        "replicaset": {(namespace, name): replicas for name, replicas in replicasets},
    }
    monkeypatch.setattr(CollectK8sMetrics, "search_replicas", lambda self: replicas_map)
    runner = CollectK8sMetrics(cluster_name=cluster)
    rows = [
        {
            "index_key": "prometheus_kube_deployment_created",
            "deployment": deployment,
            "namespace": namespace,
            "instance_id": cluster,
        }
    ]
    for name, _replicas in replicasets:
        rows.append(
            {
                "index_key": K8S_WORKLOAD_REPLICASET,
                "replicaset": name,
                "namespace": namespace,
                "instance_id": cluster,
            }
        )
        rows.append(
            {
                "index_key": K8S_WORKLOAD_REPLICASET_OWNER,
                "replicaset": name,
                "namespace": namespace,
                "owner_kind": "Deployment",
                "owner_name": deployment,
            }
        )
    runner.collection_metrics_dict["workload"] = rows
    runner.format_workload_metrics()

    actual = sorted(
        (item["name"], item["workload_type"], item.get("replicaset_name", ""), item["replicas"]) for item in runner.result["k8s_workload"]
    )
    expected = sorted([(deployment, "deployment", "", 2)] + [(name, "replicaset", name, replicas) for name, replicas in replicasets])
    assert actual == expected


# --------------------------------------------------------------------------
# format_annotation_metrics
# --------------------------------------------------------------------------
def test_namespace_labels_overwrite_tag_and_keep_colons(monkeypatch):
    r = _runner(monkeypatch)
    r.collection_metrics_dict["namespace"] = [
        {"namespace": "default", "label_env": "prod", "label_owner": "acme:net"},
        {"namespace": "empty"},
    ]
    r.format_namespace_metrics()
    tagged = next(item for item in r.result["k8s_namespace"] if item["name"] == "default")
    cleared = next(item for item in r.result["k8s_namespace"] if item["name"] == "empty")
    assert tagged["tag"] == ["env:prod", "owner:acme%3Anet"]
    assert cleared["tag"] == []


def test_workload_labels_overwrite_tag_only_when_labels_metric_exists(monkeypatch):
    from apps.cmdb.collection.constants import K8S_DEPLOYMENT_LABELS

    r = _runner(monkeypatch, replicas_map={})
    r.collection_metrics_dict["workload"] = [
        {
            "index_key": "prometheus_kube_deployment_created",
            "deployment": "web",
            "namespace": "default",
            "instance_id": "vm-1",
        },
        {
            "index_key": "prometheus_kube_deployment_created",
            "deployment": "bare",
            "namespace": "default",
            "instance_id": "vm-1",
        },
        {
            "index_key": K8S_DEPLOYMENT_LABELS,
            "deployment": "web",
            "namespace": "default",
            "label_app": "shop",
            "label_tier": "",
        },
    ]
    r.format_workload_metrics()
    by_name = {item["name"]: item for item in r.result["k8s_workload"]}
    assert by_name["web"]["tag"] == ["app:shop", "tier:"]
    assert "tag" not in by_name["bare"]


def test_pod_and_node_labels_overwrite_tag(monkeypatch):
    from apps.cmdb.collection.constants import K8S_NODE_LABELS, K8S_POD_LABELS

    r = _runner(monkeypatch)
    r.collection_metrics_dict["pod"] = [
        {"index_key": K8S_POD_INFO, "pod": "api-0", "namespace": "default", "node": "node-1"},
        {"index_key": K8S_POD_LABELS, "pod": "api-0", "namespace": "default", "label_app": "api"},
    ]
    r.collection_metrics_dict["node"] = [
        {"index_key": K8S_NODE_INFO, "node": "node-1", "internal_ip": "10.0.0.5"},
        {"index_key": K8S_NODE_LABELS, "node": "node-1"},
    ]
    r.format_pod_metrics()
    r.format_node_metrics()
    assert r.result["k8s_pod"][0]["tag"] == ["app:api"]
    assert r.result["k8s_node"][0]["tag"] == []


def test_format_annotation_metrics_extracts_labels():
    import json

    annotation = {"spec": {"template": {"metadata": {"labels": {"app": "web", "tier": "frontend"}}}}}
    metrics = {"annotation_kubectl_kubernetes_io_last_applied_configuration": json.dumps(annotation)}
    labels = CollectK8sMetrics.format_annotation_metrics(metrics)
    assert "app=web" in labels
    assert "tier=frontend" in labels


def test_format_annotation_metrics_missing_key():
    assert CollectK8sMetrics.format_annotation_metrics({}) == ""


def test_format_annotation_metrics_invalid_json():
    metrics = {"annotation_kubectl_kubernetes_io_last_applied_configuration": "{not json"}
    assert CollectK8sMetrics.format_annotation_metrics(metrics) == ""


def test_format_annotation_metrics_no_labels_in_spec():
    import json

    annotation = {"spec": {"template": {"metadata": {}}}}
    metrics = {"annotation_kubectl_kubernetes_io_last_applied_configuration": json.dumps(annotation)}
    assert CollectK8sMetrics.format_annotation_metrics(metrics) == ""


# --------------------------------------------------------------------------
# get_metrics / collect_data / collect_params
# --------------------------------------------------------------------------
def test_get_metrics_aggregates_all_categories():
    metrics = CollectK8sMetrics.get_metrics()
    assert K8S_NODE_INFO in metrics
    assert K8S_POD_INFO in metrics
    assert "prometheus_kube_namespace_labels" in metrics


def test_collect_data_and_params(monkeypatch):
    r = _runner(monkeypatch)
    r.collection_metrics_dict["node"] = [{"x": 1}]
    data = r.collect_data
    assert set(data.keys()) == {"k8s_node", "k8s_pod", "k8s_workload", "k8s_namespace"}
    assert data["k8s_node"] == [{"x": 1}]
    assert r.collect_params["node"] == "k8s_node"


# --------------------------------------------------------------------------
# query_data（VM 边界打桩）
# --------------------------------------------------------------------------
def test_run_collects_owned_replicaset_with_replica_query(monkeypatch):
    import time

    now_ts = time.time()

    def _metric(name, value="1", **labels):
        return {"metric": {"__name__": name, **labels}, "value": [now_ts, str(value)]}

    resource_rows = [
        _metric("prometheus_kube_namespace_labels", namespace="sdops-im-prod"),
        _metric("prometheus_kube_deployment_created", deployment="ops-im-admin", namespace="sdops-im-prod", instance_id="k8s-onedc-prd"),
        _metric("prometheus_kube_replicaset_created", replicaset="ops-im-admin-5743c8b4cd", namespace="sdops-im-prod", instance_id="k8s-onedc-prd"),
        _metric(
            "prometheus_kube_replicaset_owner",
            replicaset="ops-im-admin-5743c8b4cd",
            namespace="sdops-im-prod",
            owner_kind="Deployment",
            owner_name="ops-im-admin",
        ),
        _metric(
            K8S_POD_INFO,
            pod="ops-im-admin-5743c8b4cd-abcde",
            namespace="sdops-im-prod",
            created_by_kind="ReplicaSet",
            created_by_name="ops-im-admin-5743c8b4cd",
            node="node-1",
        ),
        _metric("prometheus_kube_node_info", node="node-1", internal_ip="10.0.0.8"),
    ]
    replica_rows = [
        _metric("prometheus_kube_deployment_spec_replicas", "2", deployment="ops-im-admin", namespace="sdops-im-prod"),
        _metric("prometheus_kube_replicaset_spec_replicas", "2", replicaset="ops-im-admin-5743c8b4cd", namespace="sdops-im-prod"),
    ]

    def _query(self, sql, **kwargs):
        if "snapshot_timestamp" in sql:
            return {"data": {"result": []}}
        replica_only = ("spec_replicas" in sql or "statefulset_replicas" in sql) and "kube_pod_info" not in sql
        return {"data": {"result": replica_rows if replica_only else resource_rows}}

    monkeypatch.setattr("apps.cmdb.collection.query_vm.Collection.query", _query)
    runner = CollectK8sMetrics(cluster_name="k8s-onedc-prd", collector_cluster_id="k8s-onedc-prd")
    result = runner.run()
    workloads = {item["name"]: item for item in result["k8s_workload"]}
    assert workloads["ops-im-admin"]["workload_type"] == "deployment"
    assert workloads["ops-im-admin"]["replicas"] == 2
    assert workloads["ops-im-admin-5743c8b4cd"]["workload_type"] == "replicaset"
    assert workloads["ops-im-admin-5743c8b4cd"]["replicas"] == 2
    assert result["k8s_pod"][0]["k8s_workload"] == "ops-im-admin"


def test_query_data_parses_vm_response(monkeypatch):
    r = _runner(monkeypatch)
    vm_resp = {"data": {"result": [{"metric": {"__name__": "x"}, "value": [1, "2"]}]}}
    monkeypatch.setattr(
        "apps.cmdb.collection.query_vm.Collection.query",
        lambda self, sql, **kw: {"data": {"result": []}} if "snapshot_timestamp" in sql else vm_resp,
    )
    out = r.query_data()
    assert out == vm_resp["data"]
    assert r.raw_data == vm_resp["data"]["result"]


# --------------------------------------------------------------------------
# format_data 编排（含一天前时间戳短路）
# --------------------------------------------------------------------------
def test_format_data_routes_metrics_into_buckets(monkeypatch):
    import time

    now_ts = int(time.time())
    r = _runner(monkeypatch)
    # 桩掉子格式化方法以隔离路由逻辑
    monkeypatch.setattr(CollectK8sMetrics, "format_namespace_metrics", lambda self: None)
    monkeypatch.setattr(CollectK8sMetrics, "format_pod_metrics", lambda self: None)
    monkeypatch.setattr(CollectK8sMetrics, "format_node_metrics", lambda self: None)
    monkeypatch.setattr(CollectK8sMetrics, "format_workload_metrics", lambda self: None)
    data = {
        "result": [
            {"metric": {"__name__": "prometheus_kube_namespace_labels", "namespace": "default"}, "value": [now_ts, "1"]},
            {"metric": {"__name__": K8S_NODE_INFO, "node": "n1"}, "value": [now_ts, "1"]},
            {"metric": {"__name__": K8S_POD_INFO, "pod": "p1"}, "value": [now_ts, "1"]},
        ]
    }
    r.format_data(data)
    assert len(r.collection_metrics_dict["namespace"]) == 1
    assert len(r.collection_metrics_dict["node"]) == 1
    assert len(r.collection_metrics_dict["pod"]) == 1


def test_format_data_breaks_on_old_timestamp(monkeypatch):
    r = _runner(monkeypatch)
    monkeypatch.setattr(CollectK8sMetrics, "format_namespace_metrics", lambda self: None)
    monkeypatch.setattr(CollectK8sMetrics, "format_pod_metrics", lambda self: None)
    monkeypatch.setattr(CollectK8sMetrics, "format_node_metrics", lambda self: None)
    monkeypatch.setattr(CollectK8sMetrics, "format_workload_metrics", lambda self: None)
    # 第一条时间戳为 0（远早于一天前）→ 整个循环 break，桶为空
    data = {"result": [{"metric": {"__name__": K8S_NODE_INFO, "node": "n1"}, "value": [0, "1"]}]}
    r.format_data(data)
    assert r.collection_metrics_dict["node"] == []


def test_workload_annotation_and_replica_lookup_preserves_kind_namespace_and_order(monkeypatch):
    import json

    from apps.cmdb.collection.constants import K8S_JOB_ANNOTATIONS, K8S_REPLICASET_ANNOTATIONS, K8S_REPLICASET_REPLICAS

    runner = CollectK8sMetrics(CLUSTER)
    monkeypatch.setattr("apps.cmdb.collection.collect_plugin.k8s.timestamp_gt_one_day_ago", lambda ts: False)

    def annotation(metric, label, **identity):
        value = {"spec": {"template": {"metadata": {"labels": {"tier": label}}}}}
        return {"index_key": metric, "annotation_kubectl_kubernetes_io_last_applied_configuration": json.dumps(value), **identity}

    rs = {"namespace": "a", "replicaset": "work"}
    runner._snapshot_rows = [
        {"metric": {"__name__": K8S_REPLICASET_REPLICAS, **rs}, "value": [1, "4"]},
        {"metric": {"__name__": K8S_REPLICASET_REPLICAS, "replicaset": "work", "namespace": "b"}, "value": [1, "7"]},
    ]
    runner.collection_metrics_dict["workload"] = [
        {"index_key": K8S_WORKLOAD_REPLICASET, "instance_id": "vm", **rs},
        {"index_key": K8S_WORKLOAD_REPLICASET_OWNER, "owner_kind": "Deployment", "owner_name": "web", **rs},
        {"index_key": "prometheus_kube_job_info", "instance_id": "vm", "namespace": "a", "job_name": "work"},
        annotation(K8S_REPLICASET_ANNOTATIONS, "web", **rs),
        annotation(K8S_REPLICASET_ANNOTATIONS, "other", namespace="b", replicaset="work"),
        annotation(K8S_JOB_ANNOTATIONS, "job", namespace="a", job_name="work"),
    ]
    runner.format_workload_metrics()

    job, replica_set = runner.result["k8s_workload"]
    assert (job["name"], job["labels"], job["replicas"]) == ("work", "tier=job", 0)
    assert (replica_set["name"], replica_set["labels"], replica_set["replicas"]) == ("work", "tier=web", 4)
    assert "replicaset_name" not in job
    assert replica_set["replicaset_name"] == "work"
    assert replica_set["inst_name"] == f"work({CLUSTER}/web)"
