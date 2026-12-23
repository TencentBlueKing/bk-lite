"""Kubernetes高级查询工具 - 类似kubectl get的功能"""

import json
from datetime import datetime, timezone

from kubernetes import client
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.opspilot.metis.llm.tools.kubernetes.instance_scope import prepare_point_instance
from apps.opspilot.metis.llm.tools.kubernetes.utils import list_resource_items, prepare_context


@tool()
def kubectl_get_resources(
    resource_type, namespace=None, label_selector=None, field_selector=None, output_format="json", config: RunnableConfig = None, instance_name=None
):
    """
    高级资源查询 - 类似kubectl get的灵活过滤

    **何时使用此工具：**
    - 用户说"查看带有标签app=nginx的Pod"（需要label selector）
    - "查看Running状态的Pod"（需要field selector）
    - 需要精确过滤资源，不是简单列表
    - 查询多种资源类型（支持别名，如po、svc、deploy）

    **工具能力：**
    - 支持20+资源类型（pods、services、deployments、nodes等）
    - Label Selector过滤（如app=nginx,env=prod）
    - Field Selector过滤（如status.phase=Running）
    - 支持kubectl别名（po→pods, svc→services, deploy→deployments）
    - 多种输出格式（json/table/yaml）

    **典型使用场景：**
    1. 按标签过滤：查找特定应用的所有Pod
       - label_selector="app=nginx"
    2. 按状态过滤：只看Running的Pod
       - field_selector="status.phase=Running"
    3. 组合过滤：特定应用的Running Pod
       - label_selector="app=nginx" + field_selector="status.phase=Running"

    **支持的资源类型：**
    - 工作负载: pods, deployments, replicasets, statefulsets, daemonsets, jobs
    - 网络: services, ingresses, endpoints
    - 配置: configmaps, secrets
    - 存储: persistentvolumes, persistentvolumeclaims
    - 集群: nodes, namespaces, events

    Args:
        resource_type (str): 资源类型（必填），支持完整名称和别名
            - "pods" 或 "po": Pod列表
            - "deployments" 或 "deploy": Deployment列表
            - "services" 或 "svc": Service列表
            - "nodes" 或 "no": Node列表
        namespace (str, optional): 命名空间，集群级资源（如nodes）可不填
        label_selector (str, optional): 标签选择器
            - "app=nginx": 单个标签
            - "app=nginx,version=v1": 多个标签（AND关系）
            - "app!=nginx": 排除标签
        field_selector (str, optional): 字段选择器
            - "status.phase=Running": Pod状态过滤
            - "spec.nodeName=node1": 特定节点的Pod
        output_format (str): 输出格式，默认json
            - "json": 结构化数据（推荐，便于LLM解析）
            - "table": 表格格式（人类可读）
            - "yaml": YAML格式
        config (RunnableConfig): 工具配置（自动传递）

    Returns:
        根据output_format返回：
        - json: {"items": [...], "total": N}
        - table: 格式化的表格文本
        - yaml: YAML格式文本

    **配合其他工具使用：**
    - 过滤后发现问题Pod → 使用 diagnose_kubernetes_pod_issues
    - 需要更新label → 使用kubectl命令行（超出SDK范围）
    - 按label批量操作 → 结合label_selector和相应操作工具

    **注意事项：**
    - label_selector和field_selector不是所有资源都支持
    - field_selector支持的字段有限（主要是status.phase、spec.nodeName等）
    - 复杂查询建议分步进行
    """
    config, instance_error = prepare_point_instance(config, instance_name)
    if instance_error:
        return instance_error

    return _query_resources_internal(resource_type, namespace, label_selector, field_selector, output_format, config)


def _query_resources_internal(resource_type, namespace=None, label_selector=None, field_selector=None, output_format="json", config=None):
    """内部资源查询函数，供多个工具复用"""
    try:
        prepare_context(config)

        resource_type = resource_type.lower()

        # 处理资源类型的复数形式和别名
        resource_aliases = {
            "po": "pods",
            "pod": "pods",
            "svc": "services",
            "service": "services",
            "deploy": "deployments",
            "deployment": "deployments",
            "rs": "replicasets",
            "replicaset": "replicasets",
            "ds": "daemonsets",
            "daemonset": "daemonsets",
            "sts": "statefulsets",
            "statefulset": "statefulsets",
            "cm": "configmaps",
            "configmap": "configmaps",
            "ns": "namespaces",
            "namespace": "namespaces",
            "no": "nodes",
            "node": "nodes",
            "pv": "persistentvolumes",
            "pvc": "persistentvolumeclaims",
            "ing": "ingresses",
            "ingress": "ingresses",
            "ep": "endpoints",
            "endpoint": "endpoints",
            "events": "events",
            "event": "events",
        }

        resource_type = resource_aliases.get(resource_type, resource_type)

        if resource_type == "pods":
            return _get_pods(namespace, label_selector, field_selector, output_format)
        if resource_type == "nodes":
            items = client.CoreV1Api().list_node(label_selector=label_selector).items
            return _render_items(items, _project_node, output_format, _format_nodes_table)
        if resource_type == "namespaces":
            items = client.CoreV1Api().list_namespace(label_selector=label_selector).items
            return _render_items(items, _project_namespace, output_format)
        if resource_type == "persistentvolumes":
            items = client.CoreV1Api().list_persistent_volume().items
            return _render_items(items, _project_persistent_volume, output_format)

        resources = {
            "deployments": (client.AppsV1Api, "deployment", _project_deployment, _format_deployments_table),
            "services": (client.CoreV1Api, "service", _project_service, _format_services_table),
            "configmaps": (client.CoreV1Api, "config_map", _project_configmap, None),
            "secrets": (client.CoreV1Api, "secret", _project_secret, None),
            "persistentvolumeclaims": (client.CoreV1Api, "persistent_volume_claim", _project_persistent_volume_claim, None),
            "events": (client.CoreV1Api, "event", _project_event, None),
            "replicasets": (client.AppsV1Api, "replica_set", _project_replicaset, None),
            "daemonsets": (client.AppsV1Api, "daemon_set", _project_daemonset, None),
            "statefulsets": (client.AppsV1Api, "stateful_set", _project_statefulset, None),
        }
        if resource_type not in resources:
            return json.dumps(
                {
                    "error": f"暂不支持的资源类型: {resource_type}",
                    "supported_types": list(set(resource_aliases.values())),
                    "aliases": resource_aliases,
                }
            )

        api, kind, project, table = resources[resource_type]
        items = list_resource_items(api(), kind, namespace, label_selector=label_selector)
        return _render_items(items, project, output_format, table)
    except Exception as e:
        return json.dumps({"error": f"查询资源失败: {str(e)}", "resource_type": resource_type, "namespace": namespace})


def _render_items(items, project, output_format, table_formatter=None):
    if output_format == "table" and table_formatter:
        return table_formatter(items)
    rows = [project(item) for item in items]
    return json.dumps({"items": rows, "total": len(rows)})


def _project_pod(pod):
    return {
        "name": pod.metadata.name,
        "namespace": pod.metadata.namespace,
        "ready": _get_pod_ready_status(pod),
        "status": pod.status.phase,
        "restarts": _get_pod_restart_count(pod),
        "age": _calculate_age(pod.metadata.creation_timestamp),
        "ip": pod.status.pod_ip,
        "node": pod.spec.node_name,
    }


def _project_deployment(deployment):
    return {
        "name": deployment.metadata.name,
        "namespace": deployment.metadata.namespace,
        "ready": f"{deployment.status.ready_replicas or 0}/{deployment.spec.replicas or 0}",
        "up_to_date": deployment.status.updated_replicas or 0,
        "available": deployment.status.available_replicas or 0,
        "age": _calculate_age(deployment.metadata.creation_timestamp),
    }


def _project_service(service):
    ports = []
    if service.spec.ports:
        for port in service.spec.ports:
            port_str = f"{port.port}"
            if port.target_port:
                port_str += f":{port.target_port}"
            if port.protocol != "TCP":
                port_str += f"/{port.protocol}"
            ports.append(port_str)
    return {
        "name": service.metadata.name,
        "namespace": service.metadata.namespace,
        "type": service.spec.type,
        "cluster_ip": service.spec.cluster_ip,
        "external_ip": _get_external_ip(service),
        "ports": ports,
        "age": _calculate_age(service.metadata.creation_timestamp),
    }


def _node_status(node):
    for condition in node.status.conditions or []:
        if condition.type == "Ready":
            return "Ready" if condition.status == "True" else "NotReady"
    return "Unknown"


def _node_roles(node):
    prefix = "node-role.kubernetes.io/"
    roles = []
    for label in node.metadata.labels or {}:
        if label.startswith(prefix):
            role = label[len(prefix) :]
            if role:
                roles.append(role)
    return roles or ["<none>"]


def _project_node(node):
    return {
        "name": node.metadata.name,
        "status": _node_status(node),
        "roles": _node_roles(node),
        "age": _calculate_age(node.metadata.creation_timestamp),
        "version": node.status.node_info.kubelet_version if node.status.node_info else "",
        "internal_ip": _get_node_internal_ip(node),
        "external_ip": _get_node_external_ip(node),
    }


def _project_namespace(ns):
    return {"name": ns.metadata.name, "status": ns.status.phase, "age": _calculate_age(ns.metadata.creation_timestamp)}


def _project_configmap(cm):
    return {
        "name": cm.metadata.name,
        "namespace": cm.metadata.namespace,
        "data_keys": len(cm.data) if cm.data else 0,
        "age": _calculate_age(cm.metadata.creation_timestamp),
    }


def _project_secret(secret):
    return {
        "name": secret.metadata.name,
        "namespace": secret.metadata.namespace,
        "type": secret.type,
        "data_keys": len(secret.data) if secret.data else 0,
        "age": _calculate_age(secret.metadata.creation_timestamp),
    }


def _project_persistent_volume(pv):
    capacity = ""
    if pv.spec.capacity and "storage" in pv.spec.capacity:
        capacity = pv.spec.capacity["storage"]
    return {
        "name": pv.metadata.name,
        "capacity": capacity,
        "access_modes": pv.spec.access_modes or [],
        "reclaim_policy": pv.spec.persistent_volume_reclaim_policy,
        "status": pv.status.phase,
        "claim": _get_pv_claim(pv),
        "storage_class": pv.spec.storage_class_name or "",
        "age": _calculate_age(pv.metadata.creation_timestamp),
    }


def _project_persistent_volume_claim(pvc):
    capacity = ""
    if pvc.status.capacity and "storage" in pvc.status.capacity:
        capacity = pvc.status.capacity["storage"]
    return {
        "name": pvc.metadata.name,
        "namespace": pvc.metadata.namespace,
        "status": pvc.status.phase,
        "volume": pvc.spec.volume_name or "",
        "capacity": capacity,
        "access_modes": pvc.spec.access_modes or [],
        "storage_class": pvc.spec.storage_class_name or "",
        "age": _calculate_age(pvc.metadata.creation_timestamp),
    }


def _project_event(event):
    return {
        "name": event.metadata.name,
        "namespace": event.metadata.namespace,
        "type": event.type,
        "reason": event.reason,
        "message": event.message,
        "source": event.source.component if event.source else "",
        "first_timestamp": event.first_timestamp.isoformat() if event.first_timestamp else "",
        "last_timestamp": event.last_timestamp.isoformat() if event.last_timestamp else "",
        "count": event.count or 1,
        "age": _calculate_age(event.metadata.creation_timestamp),
    }


def _project_replicaset(rs):
    return {
        "name": rs.metadata.name,
        "namespace": rs.metadata.namespace,
        "desired": rs.spec.replicas or 0,
        "current": rs.status.replicas or 0,
        "ready": rs.status.ready_replicas or 0,
        "age": _calculate_age(rs.metadata.creation_timestamp),
    }


def _project_daemonset(ds):
    return {
        "name": ds.metadata.name,
        "namespace": ds.metadata.namespace,
        "desired": ds.status.desired_number_scheduled or 0,
        "current": ds.status.current_number_scheduled or 0,
        "ready": ds.status.number_ready or 0,
        "up_to_date": ds.status.updated_number_scheduled or 0,
        "available": ds.status.number_available or 0,
        "age": _calculate_age(ds.metadata.creation_timestamp),
    }


def _project_statefulset(sts):
    return {
        "name": sts.metadata.name,
        "namespace": sts.metadata.namespace,
        "ready": f"{sts.status.ready_replicas or 0}/{sts.spec.replicas or 0}",
        "age": _calculate_age(sts.metadata.creation_timestamp),
    }


def _get_pods(namespace, label_selector, field_selector, output_format):
    """获取Pod列表"""
    items = list_resource_items(client.CoreV1Api(), "pod", namespace, label_selector=label_selector, field_selector=field_selector)
    return _render_items(items, _project_pod, output_format, _format_pods_table)


def _get_pod_ready_status(pod):
    """获取Pod的就绪状态"""
    if not pod.status.container_statuses:
        return "0/0"

    total = len(pod.status.container_statuses)
    ready = sum(1 for container in pod.status.container_statuses if container.ready)
    return f"{ready}/{total}"


def _get_pod_restart_count(pod):
    """获取Pod的重启次数"""
    if not pod.status.container_statuses:
        return 0

    return sum(container.restart_count for container in pod.status.container_statuses)


def _get_external_ip(service):
    """获取Service的外部IP"""
    if service.spec.type == "LoadBalancer" and service.status.load_balancer:
        if service.status.load_balancer.ingress:
            for ingress in service.status.load_balancer.ingress:
                if ingress.ip:
                    return ingress.ip
                elif ingress.hostname:
                    return ingress.hostname
    elif service.spec.type == "NodePort":
        return "<nodes>"
    elif service.spec.external_i_ps:
        return ",".join(service.spec.external_i_ps)
    return "<none>"


def _get_node_internal_ip(node):
    """获取节点内部IP"""
    if node.status.addresses:
        for address in node.status.addresses:
            if address.type == "InternalIP":
                return address.address
    return "<none>"


def _get_node_external_ip(node):
    """获取节点外部IP"""
    if node.status.addresses:
        for address in node.status.addresses:
            if address.type == "ExternalIP":
                return address.address
    return "<none>"


def _get_pv_claim(pv):
    """获取PV的绑定Claim"""
    if pv.spec.claim_ref:
        return f"{pv.spec.claim_ref.namespace}/{pv.spec.claim_ref.name}"
    return ""


def _calculate_age(creation_timestamp):
    """计算资源的年龄"""
    if not creation_timestamp:
        return "unknown"

    now = datetime.now(timezone.utc)
    age = now - creation_timestamp

    days = age.days
    hours, remainder = divmod(age.seconds, 3600)
    minutes, _ = divmod(remainder, 60)

    if days > 0:
        return f"{days}d"
    elif hours > 0:
        return f"{hours}h"
    else:
        return f"{minutes}m"


def _format_pods_table(pods):
    """格式化Pod表格输出"""
    table = "NAME                    READY   STATUS    RESTARTS   AGE   IP           NODE\n"
    for pod in pods:
        ready = _get_pod_ready_status(pod)
        restarts = _get_pod_restart_count(pod)
        age = _calculate_age(pod.metadata.creation_timestamp)
        ip = pod.status.pod_ip or "<none>"
        node = pod.spec.node_name or "<none>"

        table += f"{pod.metadata.name:<23} {ready:<7} {pod.status.phase:<9} {restarts:<10} {age:<5} {ip:<12} {node}\n"

    return table


def _format_deployments_table(deployments):
    """格式化Deployment表格输出"""
    table = "NAME                    READY   UP-TO-DATE   AVAILABLE   AGE\n"
    for deployment in deployments:
        ready_replicas = deployment.status.ready_replicas or 0
        total_replicas = deployment.spec.replicas or 0
        updated = deployment.status.updated_replicas or 0
        available = deployment.status.available_replicas or 0
        age = _calculate_age(deployment.metadata.creation_timestamp)

        table += f"{deployment.metadata.name:<23} {ready_replicas}/{total_replicas:<7} {updated:<12} {available:<11} {age}\n"

    return table


def _format_services_table(services):
    """格式化Service表格输出"""
    table = "NAME                    TYPE           CLUSTER-IP      EXTERNAL-IP   PORT(S)                  AGE\n"
    for service in services:
        external_ip = _get_external_ip(service)
        ports = []
        if service.spec.ports:
            for port in service.spec.ports:
                port_str = f"{port.port}"
                if port.node_port and service.spec.type == "NodePort":
                    port_str += f":{port.node_port}"
                if port.protocol != "TCP":
                    port_str += f"/{port.protocol}"
                ports.append(port_str)
        ports_str = ",".join(ports) if ports else "<none>"
        age = _calculate_age(service.metadata.creation_timestamp)

        table += f"{service.metadata.name:<23} {service.spec.type:<14} {service.spec.cluster_ip:<15} {external_ip:<13} {ports_str:<24} {age}\n"

    return table


def _format_nodes_table(nodes):
    """格式化Node表格输出"""
    table = "NAME                    STATUS   ROLES    AGE     VERSION\n"
    for node in nodes:
        status = _node_status(node)
        roles_str = ",".join(_node_roles(node))
        age = _calculate_age(node.metadata.creation_timestamp)
        version = node.status.node_info.kubelet_version if node.status.node_info else ""

        table += f"{node.metadata.name:<23} {status:<8} {roles_str:<8} {age:<7} {version}\n"

    return table


@tool()
def kubectl_get_all_resources(namespace=None, config: RunnableConfig = None, instance_name=None):
    """
    查看命名空间的所有主要资源 - 全景视图

    **何时使用此工具：**
    - 用户说"查看所有资源"、"给我看看整体情况"
    - 新接手一个命名空间，需要了解全貌
    - 快速评估命名空间的资源规模
    - 排查问题前的整体扫描

    **工具能力：**
    - 一次性获取8种主要资源类型
    - 统计每种资源的数量
    - 类似 kubectl get all 的效果
    - 提供资源概览和数量统计

    **查询的资源类型：**
    1. pods - 运行的应用实例
    2. services - 服务暴露
    3. deployments - 无状态应用
    4. replicasets - 副本集（Deployment管理）
    5. daemonsets - 节点守护进程
    6. statefulsets - 有状态应用
    7. configmaps - 配置数据
    8. secrets - 敏感信息（数量，不显示内容）

    **与kubectl get all的区别：**
    - kubectl get all: 不包括ConfigMap和Secret
    - 本工具: 额外包含ConfigMap和Secret统计

    Args:
        namespace (str, optional): 命名空间，None=所有命名空间
            - None: 查看整个集群的资源（数据量大）
            - "default": 只看default命名空间
            - "prod": 只看生产环境
        config (RunnableConfig): 工具配置（自动传递）

    Returns:
        JSON格式，包含所有资源分类：
        - namespace: 查询的命名空间
        - timestamp: 查询时间
        - resources: 各类型资源
          - pods: {count: N, items: [...]}
          - services: {count: N, items: [...]}
          - deployments: {count: N, items: [...]}
          - ... （其他类型）

    **配合其他工具使用：**
    - 发现问题资源 → 使用对应的诊断工具（diagnose_pod_issues等）
    - 查看具体资源详情 → 使用 kubectl_get_resources 精确查询
    - 清理无用资源 → 使用 get_kubernetes_orphaned_resources

    **注意事项：**
    - 查询所有命名空间时数据量可能很大
    - 建议先查询单个命名空间
    - 此工具适合快速概览，不适合深度分析
    """
    config, instance_error = prepare_point_instance(config, instance_name)
    if instance_error:
        return instance_error

    try:
        prepare_context(config)

        result = {"namespace": namespace or "所有命名空间", "timestamp": "查询时间", "resources": {}}

        # 查询各种资源类型 - 按照kubectl get all的标准顺序
        resource_types = ["pods", "services", "deployments", "replicasets", "daemonsets", "statefulsets", "configmaps", "secrets"]

        for resource_type in resource_types:
            try:
                resource_data = _query_resources_internal(resource_type, namespace, config=config)
                if resource_data and not resource_data.startswith('{"error"'):
                    resource_json = json.loads(resource_data)
                    result["resources"][resource_type] = {"count": resource_json.get("total", 0), "items": resource_json.get("items", [])}
                else:
                    result["resources"][resource_type] = {"count": 0, "error": "查询失败"}
            except Exception as e:
                result["resources"][resource_type] = {"count": 0, "error": str(e)}

        return json.dumps(result, ensure_ascii=False, indent=2)

    except Exception as e:
        return json.dumps({"error": f"获取资源概览失败: {str(e)}", "namespace": namespace})
