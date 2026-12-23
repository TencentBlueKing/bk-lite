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
        replicas_map = {}
        for replicas_info in replicas_metrics:
            if replicas_info["index_key"] == K8S_STATEFULSET_REPLICAS:
                replicas_key = "statefulset"
            elif replicas_info["index_key"] == K8S_REPLICASET_REPLICAS:
                replicas_key = "replicaset"
            elif replicas_info["index_key"] == K8S_DEPLOYMENT_REPLICAS:
                replicas_key = "deployment"
            else:
                continue

            namespace = replicas_info.get("namespace")
            if not namespace:
                continue
            replicas_key_name = replicas_info[replicas_key]
            replicas_map.setdefault(replicas_key, {})[(namespace, replicas_key_name)] = replicas_info["index_value"]

        return replicas_map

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
                namespace = index_data.get("namespace")
                replicaset = index_data.get("replicaset")
                owner_kind = index_data.get("owner_kind")
                if not namespace or not replicaset or not owner_kind:
                    continue
                key = (namespace, replicaset)
                replicaset_owner_dict[key] = {"owner_kind": owner_kind.lower(), "owner_name": index_data.get("owner_name") or ""}
            elif index_data["index_key"] in LABEL_OBJECT_KEY:
                label_rows.append(index_data)
            elif index_data["index_key"] in ANNOTATIONS_METRICS:
                # 单独存储注解指标
                index_data.update(_annotation=self.format_annotation_metrics(index_data))
                annotations_metrics.append(index_data)
            else:
                workload_metrics.append(index_data)

        # 构建注解映射关系
        annotations_map = {}
        for annotations_info in annotations_metrics:
            if annotations_info["index_key"] == K8S_STATEFULSET_ANNOTATIONS:
                replicas_key = "statefulset"
            elif annotations_info["index_key"] == K8S_REPLICASET_ANNOTATIONS:
                replicas_key = "replicaset"
            elif annotations_info["index_key"] == K8S_DEPLOYMENT_ANNOTATIONS:
                replicas_key = "deployment"
            elif annotations_info["index_key"] == K8S_DAEMONSET_ANNOTATIONS:
                replicas_key = "daemonset"
            elif annotations_info["index_key"] == K8S_JOB_ANNOTATIONS:
                replicas_key = "job_name"
            elif annotations_info["index_key"] == K8S_CRONJOB_ANNOTATIONS:
                replicas_key = "cronjob"
            else:
                continue

            namespace = annotations_info.get("namespace")
            if not namespace:
                continue
            annotations_key_name = annotations_info[replicas_key]
            annotations_map.setdefault(replicas_key, {})[(namespace, annotations_key_name)] = annotations_info["_annotation"]

        tag_map = {}
        for label_info in label_rows:
            object_key = LABEL_OBJECT_KEY[label_info["index_key"]]
            namespace = label_info.get("namespace")
            name = label_info.get(object_key)
            if not namespace or not name:
                continue
            tag_map.setdefault(object_key, {})[(namespace, name)] = self.collected_tag_values(label_info)

        def attach_tag(payload, object_key, metric_key):
            tags = tag_map.get(object_key, {}).get(metric_key)
            if tags is not None:
                payload["tag"] = tags
            return payload

        replicas_map = self.search_replicas()
        result = []
        # 处理非ReplicaSet的workload
        for workload_info in workload_metrics:
            inst_name_key = WORKLOAD_NAME_DICT[workload_info["index_key"]]
            namespace = f"{workload_info['instance_id']}/{workload_info['namespace']}"

            metric_key = (workload_info["namespace"], workload_info[inst_name_key])
            replicas = 0
            if inst_name_key in REPLICAS_KEY:
                replicas = replicas_map.get(inst_name_key, {}).get(metric_key, 0)

            inst_name = f"{workload_info[inst_name_key]}({self.cluster_name}/{workload_info['namespace']})"
            workload_type = WORKLOAD_TYPE_DICT[workload_info["index_key"]]
            name = workload_info[inst_name_key]
            result.append(
                attach_tag(
                    {
                        "inst_name": inst_name,
                        "name": name,
                        "workload_type": workload_type,
                        "self_ns": namespace,
                        "labels": annotations_map.get(inst_name_key, {}).get(metric_key, ""),
                        "self_cluster": self.cluster_name,
                        "replicas": int(replicas),
                        "assos": [
                            {
                                "model_id": "k8s_namespace",
                                "inst_name": f"{workload_info['namespace']}({self.cluster_name})",
                                "asst_id": "belong",
                                "model_asst_id": WORKLOAD_NAMESPACE_RELATION,
                            }
                        ],
                    },
                    inst_name_key,
                    metric_key,
                )
            )

        # 处理ReplicaSet
        for rs_info in replicaset_metrics:
            inst_name_key = WORKLOAD_NAME_DICT[rs_info["index_key"]]
            namespace = f"{rs_info['instance_id']}/{rs_info['namespace']}"
            key = (rs_info["namespace"], rs_info["replicaset"])
            owner = replicaset_owner_dict.get(key)

            metric_key = (rs_info["namespace"], rs_info[inst_name_key])
            replicas = replicas_map.get(inst_name_key, {}).get(metric_key, 0)

            if owner and owner["owner_kind"] in WORKLOAD_TYPE_DICT.values():
                # 有有效所有者的ReplicaSet
                inst_name = f"{rs_info[inst_name_key]}({self.cluster_name}/{owner['owner_name']})"
                workload_type = WORKLOAD_TYPE_DICT[rs_info["index_key"]]
                name = rs_info[inst_name_key]

                result.append(
                    attach_tag(
                        {
                            "inst_name": inst_name,
                            "name": name,
                            "labels": annotations_map.get(inst_name_key, {}).get(metric_key, ""),
                            "workload_type": workload_type,
                            "k8s_namespace": namespace,
                            "replicaset_name": rs_info["replicaset"],
                            "self_ns": namespace,
                            "self_cluster": self.cluster_name,
                            "replicas": int(replicas),
                            "assos": [
                                {
                                    "model_id": "k8s_namespace",
                                    "inst_name": f"{rs_info['namespace']}({self.cluster_name})",
                                    "asst_id": "belong",
                                    "model_asst_id": WORKLOAD_NAMESPACE_RELATION,
                                }
                            ],
                        },
                        inst_name_key,
                        metric_key,
                    )
                )
            else:
                # 没有有效所有者的ReplicaSet，作为独立workload处理
                logger.warning(f"ReplicaSet {rs_info['replicaset']} 在命名空间 {rs_info['namespace']} 中没有有效的所有者信息，将作为独立workload处理")

                inst_name = f"{rs_info[inst_name_key]}({self.cluster_name}/{rs_info['namespace']})"
                workload_type = "replicaset"  # 明确标记为replicaset类型
                name = rs_info["replicaset"]

                result.append(
                    attach_tag(
                        {
                            "inst_name": inst_name,
                            "name": name,
                            "labels": annotations_map.get(inst_name_key, {}).get(metric_key, ""),
                            "workload_type": workload_type,
                            "k8s_namespace": namespace,
                            "replicaset_name": rs_info["replicaset"],
                            "self_ns": namespace,
                            "self_cluster": self.cluster_name,
                            "replicas": int(replicas),
                            "assos": [
                                {
                                    "model_id": "k8s_namespace",
                                    "inst_name": f"{rs_info['namespace']}({self.cluster_name})",
                                    "asst_id": "belong",
                                    "model_asst_id": WORKLOAD_NAMESPACE_RELATION,
                                }
                            ],
                        },
                        inst_name_key,
                        metric_key,
                    )
                )

        self.collection_metrics_dict["workload"] = result
        self.result["k8s_workload"] = result

    def format_pod_metrics(self):
        """
        格式化pod信息，优化关联关系处理
        主要改进：
        1. 简化资源信息处理逻辑
        2. 优化关联关系的建立
        3. 增加通过ReplicaSet关联Deployment的逻辑
        """
        # 用于存储不同类型的Pod信息
        pod_info = []
        resource_limits = {}
        resource_requests = {}
        pod_tags = {}

        # 1. 分类处理Pod相关指标
        for index_data in self.collection_metrics_dict["pod"]:
            if index_data["index_key"] == K8S_POD_INFO:
                pod_info.append(index_data)
            elif index_data["index_key"] == K8S_POD_LABELS:
                namespace = index_data.get("namespace")
                pod_name = index_data.get("pod")
                if namespace and pod_name:
                    pod_tags[(namespace, pod_name)] = self.collected_tag_values(index_data)
            elif index_data["index_key"] == K8S_POD_CONTAINER_RESOURCE_LIMITS:
                namespace = index_data.get("namespace")
                if namespace:
                    resource_limits[(namespace, index_data["pod"], index_data["resource"])] = index_data["index_value"]
            elif index_data["index_key"] == K8S_POD_CONTAINER_RESOURCE_REQUESTS:
                namespace = index_data.get("namespace")
                if namespace:
                    resource_requests[(namespace, index_data["pod"], index_data["resource"])] = index_data["index_value"]

        # 2. 只用 ReplicaSet owner 指标建索引，按命名空间区分同名 ReplicaSet
        workload_index = {}
        for workload in self.collection_metrics_dict["workload"]:
            if workload.get("index_key") != K8S_WORKLOAD_REPLICASET_OWNER:
                continue
            namespace = workload.get("namespace")
            replicaset = workload.get("replicaset")
            owner_name = workload.get("owner_name")
            if namespace and replicaset and owner_name:
                workload_index[(namespace, replicaset)] = owner_name

        result = []
        for pod in pod_info:
            namespace = f"{pod['namespace']}/({self.cluster_name})"

            # 3. 构建基础Pod信息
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

            # 4. 处理资源配额信息
            for resource_type in ["cpu", "memory"]:
                # 处理限制资源
                limit_value = resource_limits.get((pod["namespace"], pod["pod"], resource_type))
                if limit_value:
                    if resource_type == "memory":
                        limit_value = int(float(limit_value) / 1024**3)
                    else:
                        limit_value = float(limit_value)
                    pod_data[f"limit_{resource_type}"] = limit_value

                # 处理请求资源
                request_value = resource_requests.get((pod["namespace"], pod["pod"], resource_type))
                if request_value:
                    if resource_type == "memory":
                        request_value = int(float(request_value) / 1024**3)
                    else:
                        request_value = float(request_value)
                    pod_data[f"request_{resource_type}"] = request_value

            # 5. 建立关联关系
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

            # 处理工作负载关联
            if pod_data["created_by_kind"] == "replicaset":
                # 通过本命名空间的 ReplicaSet owner 找到对应的 Deployment
                owner_name = workload_index.get((pod["namespace"], pod_data["created_by_name"]))
                if owner_name:
                    pod_data["k8s_workload"] = owner_name
                    associations.append(
                        {
                            "model_id": "k8s_workload",
                            "inst_name": f"{owner_name}({self.cluster_name}/{pod_data['namespace']})",
                            "asst_id": "group",
                            "model_asst_id": POD_WORKLOAD_RELATION,
                        }
                    )
                else:
                    # 如果找不到对应的Deployment，关联到命名空间
                    pod_data["k8s_namespace"] = namespace
                    associations.append(
                        {
                            "model_id": "k8s_namespace",
                            "inst_name": f"{pod_data['namespace']}({self.cluster_name})",
                            "asst_id": "group",
                            "model_asst_id": POD_NAMESPACE_RELATION,
                        }
                    )
            elif pod_data["created_by_kind"] in WORKLOAD_TYPE_DICT.values():
                # 直接关联到其他类型的工作负载
                pod_data["k8s_workload"] = pod_data["created_by_name"]
                associations.append(
                    {
                        "model_id": "k8s_workload",
                        "inst_name": f"{pod_data['created_by_name']}({self.cluster_name}/{pod_data['namespace']})",
                        "asst_id": "group",
                        "model_asst_id": POD_WORKLOAD_RELATION,
                    }
                )
            else:
                # 其他情况关联到命名空间
                pod_data["k8s_namespace"] = namespace
                associations.append(
                    {"model_id": "k8s_namespace", "inst_name": namespace, "asst_id": "group", "model_asst_id": POD_NAMESPACE_RELATION}
                )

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
