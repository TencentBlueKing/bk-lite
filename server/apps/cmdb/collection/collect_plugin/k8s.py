# -- coding: utf-8 --
# @File: k8s.py
# @Time: 2025/11/12 11:39
# @Author: windyzhao
import json
import time
from collections import Counter

from apps.cmdb.collection.collect_plugin.base import is_failed_vm_metric
from apps.cmdb.collection.collect_util import timestamp_gt_one_day_ago
from apps.cmdb.collection.constants import (
    ANNOTATIONS_METRICS,
    COLLECTION_METRICS,
    K8S_CRONJOB_ANNOTATIONS,
    K8S_DAEMONSET_ANNOTATIONS,
    K8S_DEPLOYMENT_ANNOTATIONS,
    K8S_DEPLOYMENT_REPLICAS,
    K8S_JOB_ANNOTATIONS,
    K8S_NODE_INFO,
    K8S_NODE_LABELS,
    K8S_NODE_ROLE,
    K8S_NODE_STATUS_CAPACITY,
    K8S_POD_CONTAINER_RESOURCE_LIMITS,
    K8S_POD_CONTAINER_RESOURCE_REQUESTS,
    K8S_POD_INFO,
    K8S_POD_LABELS,
    K8S_REPLICASET_ANNOTATIONS,
    K8S_REPLICASET_REPLICAS,
    K8S_STATEFULSET_ANNOTATIONS,
    K8S_STATEFULSET_REPLICAS,
    K8S_WORKLOAD_REPLICASET,
    K8S_WORKLOAD_REPLICASET_OWNER,
    LABEL_OBJECT_KEY,
    NAMESPACE_CLUSTER_RELATION,
    NODE_CLUSTER_RELATION,
    POD_NAMESPACE_RELATION,
    POD_NODE_RELATION,
    POD_WORKLOAD_RELATION,
    REPLICAS_KEY,
    REPLICAS_METRICS,
    WORKLOAD_NAME_DICT,
    WORKLOAD_NAMESPACE_RELATION,
    WORKLOAD_TYPE_DICT,
)
from apps.cmdb.collection.query_vm import Collection
from apps.cmdb.validators.field_validator import encode_collected_tag
from apps.core.logger import cmdb_logger as logger

_REPLICA_OBJECT_KEY = {
    K8S_STATEFULSET_REPLICAS: "statefulset",
    K8S_REPLICASET_REPLICAS: "replicaset",
    K8S_DEPLOYMENT_REPLICAS: "deployment",
}
_ANNOTATION_OBJECT_KEY = {
    K8S_STATEFULSET_ANNOTATIONS: "statefulset",
    K8S_REPLICASET_ANNOTATIONS: "replicaset",
    K8S_DEPLOYMENT_ANNOTATIONS: "deployment",
    K8S_DAEMONSET_ANNOTATIONS: "daemonset",
    K8S_JOB_ANNOTATIONS: "job_name",
    K8S_CRONJOB_ANNOTATIONS: "cronjob",
}


def _workload_values(rows, object_keys, value_field):
    """按对象类型、命名空间和对象名关联指标，避免同名工作负载串值。"""
    values = {}
    for row in rows:
        field = object_keys.get(row["index_key"])
        if not field or not row.get("namespace"):
            continue
        key = (row["namespace"], row[field])
        values.setdefault(field, {})[key] = row[value_field]
    return values


def _k8s_series_selector(metric_names, identity):
    """按指标名取并集。PromQL or 按标签对齐、忽略指标名，同标签的不同指标会被丢掉。"""
    names = "|".join(sorted(metric_names))
    return f'{{__name__=~"{names}",instance_id={identity}}}'


class CollectK8sMetrics:
    _MODEL_ID = "k8s_cluster"

    def __init__(self, cluster_name, *args, **kwargs):
        self.cluster_name = cluster_name
        # collector_cluster_id 是采集器上报使用的 VM 查询身份；如未单独提供则退化为 cluster_name（旧任务兼容）
        self.collector_cluster_id = kwargs.get("collector_cluster_id") or cluster_name
        self.round_ts = kwargs.get("round_ts")
        self.round_completed_at = kwargs.get("round_completed_at")
        self.snapshot_complete = kwargs.get("snapshot_complete")
        self.metrics = self.get_metrics()
        self.collection_metrics_dict = {i: [] for i in COLLECTION_METRICS.keys()}
        self.timestamp_gt = False
        self.result = {}
        self.raw_data = []

    @property
    def collect_data(self):
        """采集数据"""
        data = {
            "k8s_node": self.collection_metrics_dict["node"],
            "k8s_pod": self.collection_metrics_dict["pod"],
            "k8s_workload": self.collection_metrics_dict["workload"],
            "k8s_namespace": self.collection_metrics_dict["namespace"],
        }
        return data

    @property
    def collect_params(self):
        params = {
            "node": "k8s_node",
            "pod": "k8s_pod",
            "namespace": "k8s_namespace",
            "workload": "k8s_workload",
        }
        return params

    @staticmethod
    def get_metrics():
        metrics = []
        metrics.extend(COLLECTION_METRICS["namespace"])
        metrics.extend(COLLECTION_METRICS["workload"])
        metrics.extend(COLLECTION_METRICS["node"])
        metrics.extend(COLLECTION_METRICS["pod"])
        return metrics

    def query_data(self):
        """按同一次完整 KSM 抓取对账；旧采集器仅允许非破坏性同步。"""
        collection = Collection()
        identity = json.dumps(self.collector_cluster_id)
        selector = f'prometheus_cmdb_k8s_snapshot_timestamp{{instance_id={identity},snapshot_contract_version="1"}}'
        now = time.time()
        markers = collection.query(selector, min_timestamp=now - 600, max_timestamp=now)
        marker_rows = (markers.get("data") or {}).get("result") or []
        metric_names = set(self.get_metrics()) | set(REPLICAS_METRICS)
        sql = _k8s_series_selector(metric_names, identity)
        self.snapshot_complete = False
        self._snapshot_rows = None
        if not marker_rows:
            data = collection.query(sql, min_timestamp=self.round_ts, max_timestamp=self.round_completed_at)
        else:
            latest = max(float(row["value"][1]) for row in marker_rows)
            snapshot_sql = _k8s_series_selector(metric_names | {"prometheus_cmdb_k8s_snapshot_count"}, identity)
            data = collection.query(snapshot_sql, min_timestamp=latest, max_timestamp=latest)
            all_rows = (data.get("data") or {}).get("result") or []
            current = [row for row in all_rows if row["metric"]["__name__"] == "prometheus_cmdb_k8s_snapshot_count"]
            rows = [row for row in all_rows if row["metric"]["__name__"] in metric_names]
            data = {"data": {"result": rows}}
            expected = {}
            for row in current:
                name = "prometheus_" + row["metric"].get("resource_metric", "")
                try:
                    count = float(row["value"][1])
                    if count < 0 or not count.is_integer() or name in expected:
                        break
                    expected[name] = int(count)
                except (ValueError, TypeError):
                    break
            else:
                actual = Counter(row["metric"]["__name__"] for row in rows)
                self.snapshot_complete = set(expected) == metric_names and all(actual[name] == expected[name] for name in metric_names)
            self.round_ts = self.round_completed_at = latest
            self._snapshot_rows = rows
        self.raw_data = (data.get("data") or {}).get("result") or []
        return {"result": self.raw_data}

    def format_data(self, data):
        """格式化数据"""

        for index_data in data["result"]:
            metric_name = index_data["metric"]["__name__"]
            value = index_data["value"]
            _time, value = value[0], value[1]
            if not self.timestamp_gt:
                if timestamp_gt_one_day_ago(_time):
                    break
                else:
                    self.timestamp_gt = True

            index_dict = dict(
                index_key=metric_name,
                index_value=value,
                # index_time=index_data["TimeUnix"],
                **index_data["metric"],
            )
            if metric_name in COLLECTION_METRICS["namespace"]:
                self.collection_metrics_dict["namespace"].append(index_dict)
            elif metric_name in COLLECTION_METRICS["workload"]:
                self.collection_metrics_dict["workload"].append(index_dict)
            elif metric_name in COLLECTION_METRICS["node"]:
                self.collection_metrics_dict["node"].append(index_dict)
            elif metric_name in COLLECTION_METRICS["pod"]:
                self.collection_metrics_dict["pod"].append(index_dict)

        self.format_namespace_metrics()
        self.format_pod_metrics()
        self.format_node_metrics()
        self.format_workload_metrics()

    def format_namespace_metrics(self):
        """格式化namespace namespace.inst_name={namespace.name}（{cluster.inst_name}）"""
        result = []
        for index_data in self.collection_metrics_dict["namespace"]:
            result.append(
                dict(
                    inst_name=f"{index_data['namespace']}({self.cluster_name})",
                    self_cluster=self.cluster_name,
                    name=index_data["namespace"],
                    # 这条样本就是 namespace 的 labels 指标；没有 label_* 表示标签已被清空。
                    tag=self.collected_tag_values(index_data),
                    assos=[
                        {
                            "self_cluster": self.cluster_name,
                            "model_id": "k8s_cluster",
                            "inst_name": self.cluster_name,
                            "asst_id": "belong",
                            "model_asst_id": NAMESPACE_CLUSTER_RELATION,
                        }
                    ],
                )
            )
        self.collection_metrics_dict["namespace"] = result
        self.result["k8s_namespace"] = result

    def search_replicas(self):
        """查询副本数量"""
        replicas_metrics = []
        sql = _k8s_series_selector(REPLICAS_METRICS, json.dumps(self.collector_cluster_id))
        snapshot_rows = getattr(self, "_snapshot_rows", None)
        if snapshot_rows is not None:
            replicas_data = {"result": [row for row in snapshot_rows if row["metric"]["__name__"] in REPLICAS_METRICS]}
        else:
            data = Collection().query(sql, min_timestamp=self.round_ts, max_timestamp=self.round_completed_at)
            replicas_data = data.get("data", {})
        for index_data in replicas_data["result"]:
            metric_name = index_data["metric"]["__name__"]
            value = index_data["value"]
            _time, value = value[0], value[1]
            if timestamp_gt_one_day_ago(_time):
                break
            index_dict = dict(
                index_key=metric_name,
                index_value=value,
                **index_data["metric"],
            )
            replicas_metrics.append(index_dict)

        # 构建副本数量映射关系
        return _workload_values(replicas_metrics, _REPLICA_OBJECT_KEY, "index_value")

    @staticmethod
    def format_annotation_metrics(metrics):
        """格式化注解指标"""
        labels = ""
        metric_key = "annotation_kubectl_kubernetes_io_last_applied_configuration"
        if metric_key not in metrics:
            return labels

        annotation = metrics[metric_key]
        try:
            annotation = json.loads(annotation.replace(r"\n", ""))
        except (json.JSONDecodeError, TypeError, ValueError):
            return labels

        try:
            if annotation["spec"]["template"]["metadata"].get("labels", False):
                labels_list = []
                for k, v in annotation["spec"]["template"]["metadata"]["labels"].items():
                    labels_list.append(f"{k}={v}")

                labels = ",".join(labels_list)
        except (KeyError, TypeError):
            pass
        return labels

    @staticmethod
    def collected_tag_values(metric):
        """kube-state-metrics 把对象 Label 放在 label_* 上。空列表表示这次看到的对象没有标签。"""
        tags = []
        for key, value in metric.items():
            if not isinstance(key, str) or not key.startswith("label_"):
                continue
            encoded = encode_collected_tag(key[len("label_") :], "" if value is None else str(value))
            if encoded:
                tags.append(encoded)
        return sorted(set(tags))

    def format_workload_metrics(self):
        """格式化workload，优化关联关系处理和数据完整性"""
        # 用于存储ReplicaSet的所有者信息
        replicaset_owner_dict = {}
        # 分别存储ReplicaSet和其他workload的指标
        replicaset_metrics = []
        workload_metrics = []
        annotations_metrics = []
        label_rows = []

        # 首先对指标进行分类
        for index_data in self.collection_metrics_dict["workload"]:
            if index_data["index_key"] == K8S_WORKLOAD_REPLICASET:
                replicaset_metrics.append(index_data)
            elif index_data["index_key"] == K8S_WORKLOAD_REPLICASET_OWNER:
                # 使用(namespace, replicaset)作为键存储所有者信息
                key = (index_data["namespace"], index_data["replicaset"])
                replicaset_owner_dict[key] = {"owner_kind": index_data["owner_kind"].lower(), "owner_name": index_data["owner_name"]}
            elif index_data["index_key"] in LABEL_OBJECT_KEY:
                label_rows.append(index_data)
            elif index_data["index_key"] in ANNOTATIONS_METRICS:
                # 单独存储注解指标
                index_data.update(_annotation=self.format_annotation_metrics(index_data))
                annotations_metrics.append(index_data)
            else:
                workload_metrics.append(index_data)

        # 构建注解映射关系
        annotations_map = _workload_values(annotations_metrics, _ANNOTATION_OBJECT_KEY, "_annotation")
        tag_map = {}
        for label_info in label_rows:
            object_key = LABEL_OBJECT_KEY[label_info["index_key"]]
            namespace = label_info.get("namespace")
            name = label_info.get(object_key)
            if not namespace or not name:
                continue
            tag_map.setdefault(object_key, {})[(namespace, name)] = self.collected_tag_values(label_info)

        replicas_map = self.search_replicas()
        result = []

        def append_workload(payload, object_key, metric_key):
            replicas = replicas_map.get(object_key, {}).get(metric_key, 0) if object_key in REPLICAS_KEY else 0
            payload["self_cluster"] = self.cluster_name
            payload["replicas"] = int(replicas)
            payload["assos"] = [
                {
                    "model_id": "k8s_namespace",
                    "inst_name": f"{metric_key[0]}({self.cluster_name})",
                    "asst_id": "belong",
                    "model_asst_id": WORKLOAD_NAMESPACE_RELATION,
                }
            ]
            tags = tag_map.get(object_key, {}).get(metric_key)
            if tags is not None:
                payload["tag"] = tags
            result.append(payload)

        # 常规工作负载先于 ReplicaSet 输出，保持各自的实例标识和字段顺序。
        for row in workload_metrics:
            field = WORKLOAD_NAME_DICT[row["index_key"]]
            namespace = f"{row['instance_id']}/{row['namespace']}"
            key = (row["namespace"], row[field])
            payload = {
                "inst_name": f"{row[field]}({self.cluster_name}/{row['namespace']})",
                "name": row[field],
                "workload_type": WORKLOAD_TYPE_DICT[row["index_key"]],
                "self_ns": namespace,
                "labels": annotations_map.get(field, {}).get(key, ""),
            }
            append_workload(payload, field, key)

        for rs_info in replicaset_metrics:
            field = WORKLOAD_NAME_DICT[rs_info["index_key"]]
            namespace = f"{rs_info['instance_id']}/{rs_info['namespace']}"
            key = (rs_info["namespace"], rs_info["replicaset"])
            owner = replicaset_owner_dict.get(key)
            if owner and owner["owner_kind"] in WORKLOAD_TYPE_DICT.values():
                inst_name = f"{rs_info[field]}({self.cluster_name}/{owner['owner_name']})"
                workload_type = owner["owner_kind"]
                name = owner["owner_name"]
            else:
                logger.warning(f"ReplicaSet {rs_info['replicaset']} 在命名空间 {rs_info['namespace']} 中没有有效的所有者信息，将作为独立workload处理")

                inst_name = f"{rs_info[field]}({self.cluster_name}/{rs_info['namespace']})"
                workload_type = "replicaset"
                name = rs_info["replicaset"]
            payload = {
                "inst_name": inst_name,
                "name": name,
                "labels": annotations_map.get(field, {}).get(key, ""),
                "workload_type": workload_type,
                "k8s_namespace": namespace,
                "replicaset_name": rs_info["replicaset"],
                "self_ns": namespace,
            }
            append_workload(payload, field, key)

        self.collection_metrics_dict["workload"] = result
        self.result["k8s_workload"] = result

    def format_pod_metrics(self):
        """按命名空间和 Pod 名合并标签、资源配额与归属。"""
        pod_info = []
        resources = {K8S_POD_CONTAINER_RESOURCE_LIMITS: {}, K8S_POD_CONTAINER_RESOURCE_REQUESTS: {}}
        pod_tags = {}

        for index_data in self.collection_metrics_dict["pod"]:
            if index_data["index_key"] == K8S_POD_INFO:
                pod_info.append(index_data)
            elif index_data["index_key"] == K8S_POD_LABELS:
                namespace = index_data.get("namespace")
                pod_name = index_data.get("pod")
                if namespace and pod_name:
                    pod_tags[(namespace, pod_name)] = self.collected_tag_values(index_data)
            elif index_data["index_key"] in resources:
                namespace = index_data.get("namespace")
                if namespace:
                    key = (namespace, index_data["pod"], index_data["resource"])
                    resources[index_data["index_key"]][key] = index_data["index_value"]

        # Pod 在工作负载格式化前处理，这里读取的是原始 ReplicaSet 指标。
        workload_index = {row["replicaset"]: row for row in self.collection_metrics_dict["workload"] if "replicaset" in row}
        quotas = (("limit", resources[K8S_POD_CONTAINER_RESOURCE_LIMITS]), ("request", resources[K8S_POD_CONTAINER_RESOURCE_REQUESTS]))
        result = []
        for pod in pod_info:
            namespace = f"{pod['namespace']}/({self.cluster_name})"

            # pod.inst_name={pod.name}({cluster.inst_name or namespace.self_cluster}/{namespace.name})
            pod_data = {
                "inst_name": f"{pod['pod']}({self.cluster_name}/{pod['namespace']})",
                "name": pod["pod"],
                "ip_addr": pod.get("pod_ip", ""),
                "namespace": pod["namespace"],
                "node": pod.get("node"),
                "created_by_kind": pod.get("created_by_kind", "").lower(),
                "created_by_name": pod.get("created_by_name"),
                "self_ns": namespace,
                "self_cluster": self.cluster_name,
            }
            tags = pod_tags.get((pod["namespace"], pod["pod"]))
            if tags is not None:
                pod_data["tag"] = tags

            for resource_type in ("cpu", "memory"):
                key = (pod["namespace"], pod["pod"], resource_type)
                for prefix, values in quotas:
                    value = values.get(key)
                    if value:
                        pod_data[f"{prefix}_{resource_type}"] = int(float(value) / 1024**3) if resource_type == "memory" else float(value)

            associations = []

            # 添加Node关联
            if pod_data["node"]:
                associations.append(
                    {
                        "model_id": "k8s_node",
                        "inst_name": f"{pod_data['node']}({self.cluster_name})",
                        "asst_id": "run",
                        "model_asst_id": POD_NODE_RELATION,
                    }
                )

            kind = pod_data["created_by_kind"]
            creator = pod_data["created_by_name"]
            if kind == "replicaset":
                workload = workload_index.get(creator)
                if workload:
                    pod_data["k8s_workload"] = workload["owner_name"]
            elif kind in WORKLOAD_TYPE_DICT.values():
                pod_data["k8s_workload"] = creator

            if "k8s_workload" in pod_data:
                associations.append(
                    {
                        "model_id": "k8s_workload",
                        "inst_name": f"{pod_data['k8s_workload']}({self.cluster_name}/{pod_data['namespace']})",
                        "asst_id": "group",
                        "model_asst_id": POD_WORKLOAD_RELATION,
                    }
                )
            else:
                # 未找到 ReplicaSet 时的命名空间关联沿用不带斜线的实例名。
                pod_data["k8s_namespace"] = namespace
                target = f"{pod_data['namespace']}({self.cluster_name})" if kind == "replicaset" else namespace
                associations.append({"model_id": "k8s_namespace", "inst_name": target, "asst_id": "group", "model_asst_id": POD_NAMESPACE_RELATION})

            pod_data["assos"] = associations
            result.append(pod_data)

        self.collection_metrics_dict["pod"] = result
        self.result["k8s_pod"] = result

    def format_node_metrics(self):
        """格式化node"""
        inst_index_info_list, inst_resource_dict, inst_role_dict, node_tags = [], {}, {}, {}
        for index_data in self.collection_metrics_dict["node"]:
            if index_data["index_key"] == K8S_NODE_INFO:
                inst_index_info_list.append(index_data)
            elif index_data["index_key"] == K8S_NODE_LABELS:
                if index_data.get("node"):
                    node_tags[index_data["node"]] = self.collected_tag_values(index_data)
            elif index_data["index_key"] == K8S_NODE_ROLE:
                if index_data["node"] not in inst_role_dict:
                    inst_role_dict[index_data["node"]] = []
                inst_role_dict[index_data["node"]].append(index_data["role"])
            elif index_data["index_key"] == K8S_NODE_STATUS_CAPACITY:
                inst_resource_dict[(index_data["node"], index_data["resource"])] = index_data["index_value"]
        result = []
        for inst_index_info in inst_index_info_list:
            # node.inst_name={node.name}({cluster.inst_name})
            info = dict(
                inst_name=f"{inst_index_info['node']}({self.cluster_name})",
                name=inst_index_info["node"],
                ip_addr=inst_index_info.get("internal_ip"),
                os_version=inst_index_info.get("os_image"),
                kernel_version=inst_index_info.get("kernel_version"),
                kubelet_version=inst_index_info.get("kubelet_version"),
                container_runtime_version=inst_index_info.get("container_runtime_version"),
                pod_cidr=inst_index_info.get("pod_cidr"),
                self_cluster=self.cluster_name,
                assos=[
                    {
                        "model_id": "k8s_cluster",
                        "inst_name": self.cluster_name,
                        "asst_id": "group",
                        "model_asst_id": NODE_CLUSTER_RELATION,
                    }
                ],
            )
            info = {k: v for k, v in info.items() if v}
            tags = node_tags.get(inst_index_info["node"])
            if tags is not None:
                info["tag"] = tags
            cpu = inst_resource_dict.get((inst_index_info["node"], "cpu"))
            if cpu:
                info.update(cpu=int(cpu))
            memory = inst_resource_dict.get((inst_index_info["node"], "memory"))
            if memory:
                info.update(memory=int(float(memory) / 1024**3))
            disk = inst_resource_dict.get((inst_index_info["node"], "ephemeral_storage"))
            if disk:
                info.update(storage=int(float(disk) / 1024**3))
            role = ",".join(inst_role_dict.get(inst_index_info["node"], []))
            if role:
                info.update(role=role)
            result.append(info)
        self.collection_metrics_dict["node"] = result
        self.result["k8s_node"] = result

    def run(self):
        """执行"""
        data = self.query_data()
        self.raw_data = list(data.get("result", []))
        if any(is_failed_vm_metric(row) for row in self.raw_data):
            self.snapshot_complete = False
        self.format_data({**data, "result": [row for row in self.raw_data if not is_failed_vm_metric(row)]})
        return self.result
