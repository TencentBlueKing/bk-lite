"""有所有者的 ReplicaSet 按对象自身类型入库后的采集场景。

走 format_data 的真实分桶和格式化顺序：Pod 先按原始 owner 指标关联，再格式化工作负载。
副本数查询打桩为 kube-state-metrics 样本，其余解析逻辑跑真实代码。
"""
import json
import time

import pydantic.root_model  # noqa: F401

from apps.cmdb.collection.collect_plugin.k8s import CollectK8sMetrics
from apps.cmdb.collection.constants import (
    K8S_DEPLOYMENT_REPLICAS,
    K8S_POD_INFO,
    K8S_REPLICASET_ANNOTATIONS,
    K8S_REPLICASET_LABELS,
    K8S_REPLICASET_REPLICAS,
    K8S_WORKLOAD_REPLICASET,
    K8S_WORKLOAD_REPLICASET_OWNER,
    POD_NAMESPACE_RELATION,
    POD_WORKLOAD_RELATION,
    WORKLOAD_NAMESPACE_RELATION,
)
from apps.cmdb.collection.plugins.community.k8s.plugins import K8sClusterCollectionPlugin
from apps.cmdb.services.k8s_resource_overview import BUSINESS_WORKLOAD_KINDS, _matches_workload_kind

CLUSTER = "k8s-onedc-prd"
NAMESPACE = "sdops-im-prod"
DEPLOYMENT = "ops-im-admin"
ACTIVE_RS = "ops-im-admin-5743c8b4cd"
OLD_RS_A = "ops-im-admin-5c4fd8694"
OLD_RS_B = "ops-im-admin-5b699b43bc"


def _now():
    return time.time()


def _row(metric_name, value="1", **labels):
    return {"metric": {"__name__": metric_name, **labels}, "value": [_now(), str(value)]}


def _format(monkeypatch, resource_rows, replica_rows=()):
    def _query(self, sql, **kwargs):
        return {"data": {"result": list(replica_rows)}}

    monkeypatch.setattr("apps.cmdb.collection.collect_plugin.k8s.Collection.query", _query)
    runner = CollectK8sMetrics(cluster_name=CLUSTER)
    runner.format_data({"result": list(resource_rows)})
    return runner


def _owned_rs_rows(namespace, replicaset, owner_name, owner_kind="Deployment"):
    return [
        _row(K8S_WORKLOAD_REPLICASET, replicaset=replicaset, namespace=namespace, instance_id=CLUSTER),
        _row(
            K8S_WORKLOAD_REPLICASET_OWNER,
            replicaset=replicaset,
            namespace=namespace,
            owner_kind=owner_kind,
            owner_name=owner_name,
        ),
    ]


def _by_inst(rows):
    return {item["inst_name"]: item for item in rows}


def test_production_deployment_keeps_owned_replicasets_as_replicaset(monkeypatch):
    """现场形态：1 个 Deployment、3 个归属 ReplicaSet，副本 0/0/2，Pod 仍归到 Deployment。"""
    annotation = json.dumps({"spec": {"template": {"metadata": {"labels": {"app": "ops-im-admin"}}}}})
    resource_rows = [
        _row("prometheus_kube_namespace_labels", namespace=NAMESPACE),
        _row("prometheus_kube_deployment_created", deployment=DEPLOYMENT, namespace=NAMESPACE, instance_id=CLUSTER),
        _row(K8S_WORKLOAD_REPLICASET, replicaset=OLD_RS_A, namespace=NAMESPACE, instance_id=CLUSTER),
        _row(K8S_WORKLOAD_REPLICASET, replicaset=OLD_RS_B, namespace=NAMESPACE, instance_id=CLUSTER),
        _row(K8S_WORKLOAD_REPLICASET, replicaset=ACTIVE_RS, namespace=NAMESPACE, instance_id=CLUSTER),
        _row(
            K8S_REPLICASET_ANNOTATIONS,
            replicaset=ACTIVE_RS,
            namespace=NAMESPACE,
            annotation_kubectl_kubernetes_io_last_applied_configuration=annotation,
        ),
        _row(
            K8S_WORKLOAD_REPLICASET_OWNER,
            replicaset=OLD_RS_A,
            namespace=NAMESPACE,
            owner_kind="Deployment",
            owner_name=DEPLOYMENT,
        ),
        _row(
            K8S_WORKLOAD_REPLICASET_OWNER,
            replicaset=OLD_RS_B,
            namespace=NAMESPACE,
            owner_kind="Deployment",
            owner_name=DEPLOYMENT,
        ),
        _row(
            K8S_WORKLOAD_REPLICASET_OWNER,
            replicaset=ACTIVE_RS,
            namespace=NAMESPACE,
            owner_kind="Deployment",
            owner_name=DEPLOYMENT,
        ),
        # Label 行排在 owner 之后，采集仍应成功，Pod 仍归到 Deployment。
        _row(K8S_REPLICASET_LABELS, replicaset=ACTIVE_RS, namespace=NAMESPACE, label_app="ops-im-admin"),
        _row(
            K8S_POD_INFO,
            pod=f"{ACTIVE_RS}-abcde",
            namespace=NAMESPACE,
            created_by_kind="ReplicaSet",
            created_by_name=ACTIVE_RS,
            node="node-1",
            pod_ip="10.0.0.8",
        ),
        _row(
            K8S_POD_INFO,
            pod=f"{OLD_RS_A}-oldpod",
            namespace=NAMESPACE,
            created_by_kind="ReplicaSet",
            created_by_name=OLD_RS_A,
            node="node-1",
        ),
    ]
    replica_rows = [
        _row(K8S_DEPLOYMENT_REPLICAS, "2", deployment=DEPLOYMENT, namespace=NAMESPACE),
        _row(K8S_REPLICASET_REPLICAS, "0", replicaset=OLD_RS_A, namespace=NAMESPACE),
        _row(K8S_REPLICASET_REPLICAS, "0", replicaset=OLD_RS_B, namespace=NAMESPACE),
        _row(K8S_REPLICASET_REPLICAS, "2", replicaset=ACTIVE_RS, namespace=NAMESPACE),
    ]
    runner = _format(monkeypatch, resource_rows, replica_rows)
    workloads = _by_inst(runner.result["k8s_workload"])

    deployment = workloads[f"{DEPLOYMENT}({CLUSTER}/{NAMESPACE})"]
    assert deployment["name"] == DEPLOYMENT
    assert deployment["workload_type"] == "deployment"
    assert deployment["replicas"] == 2
    assert deployment["workload_type"] in BUSINESS_WORKLOAD_KINDS

    expected_rs = {OLD_RS_A: 0, OLD_RS_B: 0, ACTIVE_RS: 2}
    assert len(workloads) == 4
    for rs_name, replicas in expected_rs.items():
        row = workloads[f"{rs_name}({CLUSTER}/{DEPLOYMENT})"]
        assert row["name"] == rs_name
        assert row["workload_type"] == "replicaset"
        assert row["replicaset_name"] == rs_name
        assert row["replicas"] == replicas
        assert row["workload_type"] not in BUSINESS_WORKLOAD_KINDS
        assert row["assos"][0]["model_asst_id"] == WORKLOAD_NAMESPACE_RELATION
        assert row["assos"][0]["inst_name"] == f"{NAMESPACE}({CLUSTER})"

    active = workloads[f"{ACTIVE_RS}({CLUSTER}/{DEPLOYMENT})"]
    assert active["labels"] == "app=ops-im-admin"
    assert active["tag"] == ["app:ops-im-admin"]

    named_like_deployment = [item for item in runner.result["k8s_workload"] if item["name"] == DEPLOYMENT]
    assert [item["workload_type"] for item in named_like_deployment] == ["deployment"]
    assert [item["name"] for item in runner.result["k8s_workload"] if _matches_workload_kind(item, "deployment")] == [DEPLOYMENT]
    assert sorted(item["name"] for item in runner.result["k8s_workload"] if _matches_workload_kind(item, "other_workload")) == sorted(expected_rs)

    pods = _by_inst(runner.result["k8s_pod"])
    for pod_name in (f"{ACTIVE_RS}-abcde", f"{OLD_RS_A}-oldpod"):
        pod = pods[f"{pod_name}({CLUSTER}/{NAMESPACE})"]
        assert pod["k8s_workload"] == DEPLOYMENT
        workload_assos = [asso for asso in pod["assos"] if asso["model_asst_id"] == POD_WORKLOAD_RELATION]
        assert workload_assos[0]["inst_name"] == f"{DEPLOYMENT}({CLUSTER}/{NAMESPACE})"


def test_orphan_and_unknown_owner_replicasets_stay_independent(monkeypatch):
    resource_rows = [
        _row(K8S_WORKLOAD_REPLICASET, replicaset="lonely-rs", namespace=NAMESPACE, instance_id=CLUSTER),
        *_owned_rs_rows(NAMESPACE, "rollout-rs", "ops-im-rollout", owner_kind="Rollout"),
    ]
    runner = _format(monkeypatch, resource_rows)
    workloads = _by_inst(runner.result["k8s_workload"])

    lonely = workloads[f"lonely-rs({CLUSTER}/{NAMESPACE})"]
    rollout = workloads[f"rollout-rs({CLUSTER}/{NAMESPACE})"]
    assert lonely["name"] == "lonely-rs"
    assert lonely["workload_type"] == "replicaset"
    assert rollout["name"] == "rollout-rs"
    assert rollout["workload_type"] == "replicaset"
    assert len(workloads) == 2


def test_other_workload_kinds_keep_own_identity(monkeypatch):
    resource_rows = [
        _row("prometheus_kube_deployment_created", deployment="solo-deploy", namespace=NAMESPACE, instance_id=CLUSTER),
        _row("prometheus_kube_daemonset_created", daemonset="node-agent", namespace=NAMESPACE, instance_id=CLUSTER),
        _row("prometheus_kube_statefulset_created", statefulset="ops-im-db", namespace=NAMESPACE, instance_id=CLUSTER),
        _row("prometheus_kube_job_info", job_name="ops-im-migrate", namespace=NAMESPACE, instance_id=CLUSTER),
        _row("prometheus_kube_cronjob_info", cronjob="ops-im-cron", namespace=NAMESPACE, instance_id=CLUSTER),
        _row(
            K8S_POD_INFO,
            pod="node-agent-xyz",
            namespace=NAMESPACE,
            created_by_kind="DaemonSet",
            created_by_name="node-agent",
            node="node-1",
        ),
    ]
    runner = _format(monkeypatch, resource_rows)
    workloads = _by_inst(runner.result["k8s_workload"])
    expected = {
        f"solo-deploy({CLUSTER}/{NAMESPACE})": ("solo-deploy", "deployment"),
        f"node-agent({CLUSTER}/{NAMESPACE})": ("node-agent", "daemonset"),
        f"ops-im-db({CLUSTER}/{NAMESPACE})": ("ops-im-db", "statefulset"),
        f"ops-im-migrate({CLUSTER}/{NAMESPACE})": ("ops-im-migrate", "job"),
        f"ops-im-cron({CLUSTER}/{NAMESPACE})": ("ops-im-cron", "cronjob"),
    }
    assert set(workloads) == set(expected)
    for inst_name, (name, workload_type) in expected.items():
        assert workloads[inst_name]["name"] == name
        assert workloads[inst_name]["workload_type"] == workload_type

    pod = runner.result["k8s_pod"][0]
    assert pod["k8s_workload"] == "node-agent"
    assert any(asso["inst_name"] == f"node-agent({CLUSTER}/{NAMESPACE})" for asso in pod["assos"])


def test_statefulset_job_and_cronjob_pods_keep_direct_workload(monkeypatch):
    resource_rows = [
        _row("prometheus_kube_statefulset_created", statefulset="ops-im-db", namespace=NAMESPACE, instance_id=CLUSTER),
        _row("prometheus_kube_job_info", job_name="ops-im-migrate", namespace=NAMESPACE, instance_id=CLUSTER),
        _row("prometheus_kube_cronjob_info", cronjob="ops-im-cron", namespace=NAMESPACE, instance_id=CLUSTER),
        _row(
            K8S_POD_INFO,
            pod="ops-im-db-0",
            namespace=NAMESPACE,
            created_by_kind="StatefulSet",
            created_by_name="ops-im-db",
            node="node-1",
        ),
        _row(
            K8S_POD_INFO,
            pod="ops-im-migrate-abc",
            namespace=NAMESPACE,
            created_by_kind="Job",
            created_by_name="ops-im-migrate",
            node="node-1",
        ),
        _row(
            K8S_POD_INFO,
            pod="ops-im-cron-xyz",
            namespace=NAMESPACE,
            created_by_kind="CronJob",
            created_by_name="ops-im-cron",
            node="node-1",
        ),
    ]
    runner = _format(monkeypatch, resource_rows)
    pods = {item["name"]: item for item in runner.result["k8s_pod"]}
    assert pods["ops-im-db-0"]["k8s_workload"] == "ops-im-db"
    assert pods["ops-im-migrate-abc"]["k8s_workload"] == "ops-im-migrate"
    assert pods["ops-im-cron-xyz"]["k8s_workload"] == "ops-im-cron"
    for name, owner in (
        ("ops-im-db-0", "ops-im-db"),
        ("ops-im-migrate-abc", "ops-im-migrate"),
        ("ops-im-cron-xyz", "ops-im-cron"),
    ):
        assert any(asso["inst_name"] == f"{owner}({CLUSTER}/{NAMESPACE})" for asso in pods[name]["assos"])


def test_ksm_owner_before_labels_still_associates_pods(monkeypatch):
    resource_rows = [
        _row(
            K8S_WORKLOAD_REPLICASET_OWNER,
            replicaset=ACTIVE_RS,
            namespace=NAMESPACE,
            owner_kind="Deployment",
            owner_name=DEPLOYMENT,
        ),
        _row("prometheus_kube_deployment_created", deployment=DEPLOYMENT, namespace=NAMESPACE, instance_id=CLUSTER),
        _row(K8S_WORKLOAD_REPLICASET, replicaset=ACTIVE_RS, namespace=NAMESPACE, instance_id=CLUSTER),
        _row(K8S_REPLICASET_LABELS, replicaset=ACTIVE_RS, namespace=NAMESPACE, label_app="ops-im-admin"),
        _row(
            K8S_POD_INFO,
            pod=f"{ACTIVE_RS}-abcde",
            namespace=NAMESPACE,
            created_by_kind="ReplicaSet",
            created_by_name=ACTIVE_RS,
            node="node-1",
        ),
    ]
    runner = _format(monkeypatch, resource_rows)
    pod = runner.result["k8s_pod"][0]
    workload = next(item for item in runner.result["k8s_workload"] if item["name"] == ACTIVE_RS)
    assert pod["k8s_workload"] == DEPLOYMENT
    assert workload["workload_type"] == "replicaset"
    assert workload["tag"] == ["app:ops-im-admin"]


def test_empty_owner_in_format_data_falls_back_to_namespace(monkeypatch):
    resource_rows = [
        _row(K8S_WORKLOAD_REPLICASET, replicaset=ACTIVE_RS, namespace=NAMESPACE, instance_id=CLUSTER),
        _row(
            K8S_WORKLOAD_REPLICASET_OWNER,
            replicaset=ACTIVE_RS,
            namespace=NAMESPACE,
            owner_kind="Deployment",
            owner_name="",
        ),
        _row(
            K8S_POD_INFO,
            pod=f"{ACTIVE_RS}-abcde",
            namespace=NAMESPACE,
            created_by_kind="ReplicaSet",
            created_by_name=ACTIVE_RS,
            node="node-1",
        ),
    ]
    runner = _format(monkeypatch, resource_rows)
    pod = runner.result["k8s_pod"][0]
    assert "k8s_workload" not in pod
    assert any(asso["model_asst_id"] == POD_NAMESPACE_RELATION for asso in pod["assos"])


def test_owner_metric_missing_namespace_does_not_associate_pod(monkeypatch):
    resource_rows = [
        _row(K8S_WORKLOAD_REPLICASET, replicaset=ACTIVE_RS, namespace=NAMESPACE, instance_id=CLUSTER),
        _row(
            K8S_WORKLOAD_REPLICASET_OWNER,
            replicaset=ACTIVE_RS,
            owner_kind="Deployment",
            owner_name=DEPLOYMENT,
        ),
        _row(
            K8S_POD_INFO,
            pod=f"{ACTIVE_RS}-abcde",
            namespace=NAMESPACE,
            created_by_kind="ReplicaSet",
            created_by_name=ACTIVE_RS,
            node="node-1",
        ),
    ]
    runner = _format(monkeypatch, resource_rows)
    pod = runner.result["k8s_pod"][0]
    assert "k8s_workload" not in pod
    assert any(asso["model_asst_id"] == POD_NAMESPACE_RELATION for asso in pod["assos"])


def test_same_names_in_two_namespaces_do_not_cross_owners(monkeypatch):
    resource_rows = [
        _row("prometheus_kube_deployment_created", deployment=DEPLOYMENT, namespace="ns-a", instance_id=CLUSTER),
        _row("prometheus_kube_deployment_created", deployment=DEPLOYMENT, namespace="ns-b", instance_id=CLUSTER),
        *_owned_rs_rows("ns-a", "shared-rs", DEPLOYMENT),
        *_owned_rs_rows("ns-b", "shared-rs", "other-admin"),
        _row(
            K8S_POD_INFO,
            pod="shared-rs-a",
            namespace="ns-a",
            created_by_kind="ReplicaSet",
            created_by_name="shared-rs",
        ),
        _row(
            K8S_POD_INFO,
            pod="shared-rs-b",
            namespace="ns-b",
            created_by_kind="ReplicaSet",
            created_by_name="shared-rs",
        ),
    ]
    runner = _format(monkeypatch, resource_rows)
    workloads = _by_inst(runner.result["k8s_workload"])

    rs_a = workloads[f"shared-rs({CLUSTER}/{DEPLOYMENT})"]
    rs_b = workloads[f"shared-rs({CLUSTER}/other-admin)"]
    assert rs_a["name"] == "shared-rs"
    assert rs_a["workload_type"] == "replicaset"
    assert rs_a["assos"][0]["inst_name"] == f"ns-a({CLUSTER})"
    assert rs_b["name"] == "shared-rs"
    assert rs_b["workload_type"] == "replicaset"
    assert rs_b["assos"][0]["inst_name"] == f"ns-b({CLUSTER})"
    assert workloads[f"{DEPLOYMENT}({CLUSTER}/ns-a)"]["workload_type"] == "deployment"
    assert workloads[f"{DEPLOYMENT}({CLUSTER}/ns-b)"]["workload_type"] == "deployment"
    assert workloads[f"{DEPLOYMENT}({CLUSTER}/ns-a)"]["name"] == DEPLOYMENT
    assert workloads[f"{DEPLOYMENT}({CLUSTER}/ns-b)"]["name"] == DEPLOYMENT

    pods = _by_inst(runner.result["k8s_pod"])
    assert pods[f"shared-rs-a({CLUSTER}/ns-a)"]["k8s_workload"] == DEPLOYMENT
    assert pods[f"shared-rs-b({CLUSTER}/ns-b)"]["k8s_workload"] == "other-admin"
    assert any(asso["inst_name"] == f"{DEPLOYMENT}({CLUSTER}/ns-a)" for asso in pods[f"shared-rs-a({CLUSTER}/ns-a)"]["assos"])
    assert any(asso["inst_name"] == f"other-admin({CLUSTER}/ns-b)" for asso in pods[f"shared-rs-b({CLUSTER}/ns-b)"]["assos"])


def test_owner_metric_without_replicaset_does_not_create_workload(monkeypatch):
    resource_rows = [
        _row("prometheus_kube_deployment_created", deployment=DEPLOYMENT, namespace=NAMESPACE, instance_id=CLUSTER),
        _row(
            K8S_WORKLOAD_REPLICASET_OWNER,
            replicaset="missing-rs",
            namespace=NAMESPACE,
            owner_kind="Deployment",
            owner_name=DEPLOYMENT,
        ),
    ]
    runner = _format(monkeypatch, resource_rows)
    workloads = runner.result["k8s_workload"]
    assert len(workloads) == 1
    assert workloads[0]["name"] == DEPLOYMENT
    assert workloads[0]["workload_type"] == "deployment"
    assert workloads[0]["inst_name"] == f"{DEPLOYMENT}({CLUSTER}/{NAMESPACE})"


def test_owner_metric_missing_replicaset_does_not_associate_pod(monkeypatch):
    resource_rows = [
        _row(K8S_WORKLOAD_REPLICASET, replicaset=ACTIVE_RS, namespace=NAMESPACE, instance_id=CLUSTER),
        _row(
            K8S_WORKLOAD_REPLICASET_OWNER,
            namespace=NAMESPACE,
            owner_kind="Deployment",
            owner_name=DEPLOYMENT,
        ),
        _row(
            K8S_POD_INFO,
            pod=f"{ACTIVE_RS}-abcde",
            namespace=NAMESPACE,
            created_by_kind="ReplicaSet",
            created_by_name=ACTIVE_RS,
            node="node-1",
        ),
    ]
    runner = _format(monkeypatch, resource_rows)
    pod = runner.result["k8s_pod"][0]
    workload = runner.result["k8s_workload"][0]
    assert "k8s_workload" not in pod
    assert any(asso["model_asst_id"] == POD_NAMESPACE_RELATION for asso in pod["assos"])
    assert workload["name"] == ACTIVE_RS
    assert workload["workload_type"] == "replicaset"
    assert workload["inst_name"] == f"{ACTIVE_RS}({CLUSTER}/{NAMESPACE})"


def test_owner_metric_missing_owner_kind_keeps_replicaset_independent(monkeypatch):
    resource_rows = [
        _row(K8S_WORKLOAD_REPLICASET, replicaset=ACTIVE_RS, namespace=NAMESPACE, instance_id=CLUSTER),
        _row(
            K8S_WORKLOAD_REPLICASET_OWNER,
            replicaset=ACTIVE_RS,
            namespace=NAMESPACE,
            owner_name=DEPLOYMENT,
        ),
        _row(
            K8S_POD_INFO,
            pod=f"{ACTIVE_RS}-abcde",
            namespace=NAMESPACE,
            created_by_kind="ReplicaSet",
            created_by_name=ACTIVE_RS,
            node="node-1",
        ),
    ]
    runner = _format(monkeypatch, resource_rows)
    workload = runner.result["k8s_workload"][0]
    pod = runner.result["k8s_pod"][0]
    assert workload["name"] == ACTIVE_RS
    assert workload["workload_type"] == "replicaset"
    assert workload["inst_name"] == f"{ACTIVE_RS}({CLUSTER}/{NAMESPACE})"
    assert pod["k8s_workload"] == DEPLOYMENT
    assert any(asso["inst_name"] == f"{DEPLOYMENT}({CLUSTER}/{NAMESPACE})" for asso in pod["assos"])


def test_rollout_owner_still_associates_pod_to_owner_name(monkeypatch):
    resource_rows = [
        *_owned_rs_rows(NAMESPACE, "rollout-rs", "ops-im-rollout", owner_kind="Rollout"),
        _row(
            K8S_POD_INFO,
            pod="rollout-rs-abcde",
            namespace=NAMESPACE,
            created_by_kind="ReplicaSet",
            created_by_name="rollout-rs",
            node="node-1",
        ),
    ]
    runner = _format(monkeypatch, resource_rows)
    workload = runner.result["k8s_workload"][0]
    pod = runner.result["k8s_pod"][0]
    assert workload["name"] == "rollout-rs"
    assert workload["workload_type"] == "replicaset"
    assert workload["inst_name"] == f"rollout-rs({CLUSTER}/{NAMESPACE})"
    assert pod["k8s_workload"] == "ops-im-rollout"
    assert any(asso["inst_name"] == f"ops-im-rollout({CLUSTER}/{NAMESPACE})" for asso in pod["assos"])


def test_k8s_cluster_plugin_uses_collect_k8s_metrics():
    assert issubclass(K8sClusterCollectionPlugin, CollectK8sMetrics)
    assert K8sClusterCollectionPlugin.supported_model_id == "k8s_cluster"
