"""监控对节点采集配置的只读关联。仅在操作依赖节点时加载。"""

from collections import defaultdict

from django.db.models import F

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


def child_template_candidates(marker, *, with_collector=False):
    """只取标签找回所需字段，不读取环境变量。仅挂回监控行时关联父采集器。"""
    rows = ChildConfig.objects.filter(content__contains=str(marker))
    fields = ["id", "collector_config_id", "config_type", "collect_type", "content"]
    if with_collector:
        rows = rows.annotate(collector_name=F("collector_config__collector__name"))
        fields.append("collector_name")
    return rows.values_list(*fields, named=True)


def base_template_candidates(marker):
    return CollectorConfiguration.objects.filter(config_template__contains=str(marker), collector_id__isnull=False).values_list("id", "collector__name", "config_template")


def process_candidates(node_ids, collector_names, *, host=None):
    """仅在关联节点上按采集器或地址匹配，不做全库地址扫描。"""
    if not node_ids or not (collector_names or host):
        return []
    rows = CollectorConfiguration.objects.filter(nodes__id__in=node_ids, collector_id__isnull=False)
    if host:
        rows = rows.filter(env_config__icontains=host)
    if collector_names:
        rows = rows.filter(collector__name__in=collector_names)
    return list(rows.select_related("collector").only("id", "collector__name", "config_template", "env_config").distinct())


def process_child_contents(base_ids):
    return ChildConfig.objects.filter(collector_config_id__in=base_ids).values_list("collector_config_id", "content")


def node_child_sources(node_ids, config_types, *, collect_type=None, exclude_base_ids=()):
    """在指定节点、模板类型范围内查找子配置。归属由监控侧判定。"""
    rows = ChildConfig.objects.filter(collector_config__nodes__id__in=node_ids, config_type__in=config_types)
    if collect_type:
        rows = rows.filter(collect_type=collect_type)
    if exclude_base_ids:
        rows = rows.exclude(collector_config_id__in=exclude_base_ids)
    return rows.values_list("id", "content", "env_config")
