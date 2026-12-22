"""监控对节点采集配置的只读关联。仅在操作依赖节点时加载。"""

from collections import defaultdict

from apps.node_mgmt.models.sidecar import ChildConfig, CollectorConfiguration, NodeCollectorConfiguration


def _parents(child_ids):
    return dict(ChildConfig.objects.filter(id__in=child_ids).values_list("id", "collector_config_id"))


def _bindings(base_ids):
    return NodeCollectorConfiguration.objects.filter(collector_config_id__in=base_ids)


def nodes_by_config_id(child_ids, base_ids):
    """状态查询只返回仍存在的配置，直接配置优先于同 ID 的子配置。"""
    parents = _parents(child_ids)
    for config_id in CollectorConfiguration.objects.filter(id__in=base_ids).values_list("id", flat=True):
        parents[config_id] = config_id
    by_parent = defaultdict(set)
    for config_id, node_id in _bindings(set(parents.values())).values_list("collector_config_id", "node_id"):
        by_parent[config_id].add(node_id)
    return {key: by_parent[parent] for key, parent in parents.items() if parent}


def bound_node_ids(base_ids, child_ids=()):
    """实例关联和进程查找使用全部绑定，不重新排序或跨节点补齐。"""
    parents = [*base_ids, *_parents(child_ids).values()]
    return list(_bindings(parents).values_list("node_id", flat=True))


def first_bound_node(configs):
    """先按传入的配置顺序，再按各自绑定的主键顺序取首条。"""
    parents = _parents([key for key, is_child in configs if is_child])
    base_ids = [parents.get(key) if is_child else key for key, is_child in configs]
    first = {}
    for config_id, node_id in _bindings([key for key in base_ids if key]).order_by("pk").values_list("collector_config_id", "node_id"):
        first.setdefault(config_id, node_id)
    return next((first[key] for key in base_ids if first.get(key)), "")
