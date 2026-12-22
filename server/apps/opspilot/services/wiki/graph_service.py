"""关系图谱(P5):由 PageRelation 装配图,做社区发现 + 基础洞察。

build_graph 以"连通分量"作为粗粒度聚类;analyze_graph 用 **4 信号加权 + 纯 Python Louvain
社区发现**(模块度贪心 + 多层聚合,无外部依赖、跨 DB 可用)。洞察含孤立节点、枢纽页等。
"""

import re
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations

from apps.opspilot.models import PageEvidence
from apps.opspilot.services.wiki.active_generation_query_service import (
    assert_read_scope_current,
    bind_read_scope,
    directory_scope_ids,
    page_queryset,
    page_snapshot,
    relation_queryset,
)
from apps.opspilot.services.wiki.relation_service import LINK_RE, normalize_wikilink_key
from apps.opspilot.services.wiki.title_service import canonical_title

# 4 信号关联度权重(共享资料 / 共享标签 / 正文引用 / 同类型)。
SIGNAL_WEIGHTS = {"shared_source": 1.0, "shared_tags": 0.6, "reference": 0.8, "same_type": 0.3}
ANALYSIS_EDGE_MAX_PER_NODE = 8
ANALYSIS_EDGE_MIN_WEIGHT = 0.0
ANALYSIS_EDGE_MAX_TOTAL = 2500


@dataclass(frozen=True)
class _GraphPage:
    identity: object
    snapshot: object

    @property
    def id(self):
        return self.identity.id

    @property
    def title(self):
        return self.snapshot.title

    @property
    def page_type(self):
        return self.snapshot.page_type

    @property
    def tags(self):
        return self.snapshot.tags

    @property
    def contribution(self):
        return self.snapshot.contribution

    @property
    def knowledge_base(self):
        return self.identity.knowledge_base

    @property
    def current_version(self):
        return self.snapshot.page_version

    @property
    def current_version_id(self):
        return self.snapshot.page_version_id

    @property
    def directory_id(self):
        return self.snapshot.directory_id

    @property
    def directory_key(self):
        return self.snapshot.directory_key

    @property
    def directory_breadcrumb(self):
        return list(self.snapshot.directory_breadcrumb)


def _read_graph_pages(
    knowledge_base,
    *,
    directory_id=None,
    include_descendants=False,
    read_scope=None,
):
    scope = read_scope or bind_read_scope(knowledge_base)
    directory_ids = directory_scope_ids(
        knowledge_base,
        directory_id=directory_id,
        include_descendants=include_descendants,
        read_scope=scope,
    )
    pages = []
    for page in page_queryset(
        knowledge_base,
        statuses=("active",),
        directory_ids=directory_ids,
        read_scope=scope,
    ).order_by("id"):
        pages.append(_GraphPage(page, page_snapshot(page, knowledge_base=knowledge_base)))
    return scope, pages


def build_graph(
    knowledge_base,
    *,
    directory_id=None,
    include_descendants=False,
    read_scope=None,
):
    """返回 generation-scoped {nodes, edges, clusters, insights}。"""
    scope, pages = _read_graph_pages(
        knowledge_base,
        directory_id=directory_id,
        include_descendants=include_descendants,
        read_scope=read_scope,
    )
    graph_nodes = _canonical_graph_nodes(knowledge_base, pages, include_contribution=True)
    node_ids = {node["id"] for node in graph_nodes["nodes"]}
    nodes = graph_nodes["nodes"]
    raw_to_node = graph_nodes["raw_to_node"]

    rels = relation_queryset(knowledge_base, read_scope=scope)
    edge_map, adj, degree = {}, defaultdict(set), defaultdict(int)
    for r in rels.values("from_page_id", "to_page_id", "relation_type", "weight"):
        a = raw_to_node.get(r["from_page_id"])
        b = raw_to_node.get(r["to_page_id"])
        if not a or not b or a == b:
            continue
        key = (a, b, r["relation_type"])
        if key not in edge_map:
            edge_map[key] = {"from": a, "to": b, "relation_type": r["relation_type"], "weight": 0.0}
        edge_map[key]["weight"] += float(r["weight"] or 0)

    edges = list(edge_map.values())
    for edge in edges:
        edge["weight"] = round(edge["weight"], 3)
        a, b = edge["from"], edge["to"]
        if a in node_ids and b in node_ids and a != b:
            adj[a].add(b)
            adj[b].add(a)
            degree[a] += 1
            degree[b] += 1

    clusters = _connected_components(node_ids, adj)
    cluster_of = {nid: idx for idx, comp in enumerate(clusters) for nid in comp}
    for n in nodes:
        n["cluster"] = cluster_of.get(n["id"], -1)
        n["degree"] = degree[n["id"]]

    isolated = sorted(nid for nid in node_ids if degree[nid] == 0)
    hubs = sorted(
        ({"id": nid, "degree": degree[nid]} for nid in node_ids if degree[nid] > 0),
        key=lambda x: x["degree"],
        reverse=True,
    )[:5]
    insights = {
        "node_count": len(node_ids),
        "edge_count": len(edges),
        "cluster_count": len(clusters),
        "isolated": isolated,
        "largest_cluster": max((len(c) for c in clusters), default=0),
        "hubs": hubs,
    }
    result = {
        "generation_id": scope.generation_id,
        "nodes": nodes,
        "edges": edges,
        "clusters": [sorted(component) for component in clusters],
        "insights": insights,
    }
    assert_read_scope_current(scope)
    return result


def _canonical_graph_nodes(knowledge_base, pages, include_contribution=False):
    groups = defaultdict(list)
    canonical_titles = {}
    for page in sorted(pages, key=lambda item: item.id):
        canonical = (canonical_title(knowledge_base, page.title) or page.title or "").strip()
        key = canonical.lower() or f"__page_{page.id}"
        groups[key].append(page)
        canonical_titles.setdefault(key, canonical or page.title or "")

    nodes = []
    raw_to_node = {}
    for key, group in groups.items():
        display_title = canonical_titles[key]
        representative = _canonical_representative(group, display_title)
        page_ids = sorted(page.id for page in group)
        for page_id in page_ids:
            raw_to_node[page_id] = representative.id
        node = {
            "id": representative.id,
            "title": display_title,
            "page_type": representative.page_type,
            "page_ids": page_ids,
            "aliases": _canonical_alias_titles(group, display_title),
            "directory_id": representative.directory_id,
            "directory_key": representative.directory_key,
            "directory_breadcrumb": representative.directory_breadcrumb,
        }
        if include_contribution:
            node["contribution"] = representative.contribution
        nodes.append(node)

    return {
        "nodes": sorted(nodes, key=lambda item: item["id"]),
        "raw_to_node": raw_to_node,
    }


def _canonical_representative(pages, display_title):
    exact = [page for page in pages if (page.title or "").strip() == display_title]
    return min(exact or pages, key=lambda item: item.id)


def _canonical_alias_titles(pages, display_title):
    aliases = []
    seen = set()
    for page in sorted(pages, key=lambda item: item.id):
        title = (page.title or "").strip()
        if not title or title == display_title or title in seen:
            continue
        aliases.append(title)
        seen.add(title)
    return aliases


def _connected_components(node_ids, adj):
    node_ids = set(node_ids)
    seen, comps = set(), []
    for start in sorted(node_ids):
        if start in seen:
            continue
        stack, comp = [start], set()
        while stack:
            n = stack.pop()
            if n in seen:
                continue
            seen.add(n)
            comp.add(n)
            stack.extend((adj[n] & node_ids) - seen)
        comps.append(comp)
    return comps


def _bridge_nodes(node_ids, wadj, by_id, limit=10):
    """Return articulation-like nodes that connect otherwise separate graph areas."""
    node_ids = set(node_ids)
    if len(node_ids) < 3:
        return []
    adj = _weighted_adjacency_sets(wadj)
    base_components = len(_connected_components(node_ids, adj))
    bridges = []
    for node_id in sorted(node_ids):
        degree = len(adj[node_id])
        if degree < 2:
            continue
        components_after_removal = len(_connected_components(node_ids - {node_id}, adj))
        if components_after_removal <= base_components:
            continue
        page = by_id.get(node_id)
        bridges.append(
            {
                "id": node_id,
                "title": page.title if page else "",
                "degree": degree,
                "component_count_after_removal": components_after_removal,
            }
        )
    return sorted(bridges, key=lambda item: (-item["degree"], item["title"], item["id"]))[:limit]


def _weighted_adjacency_sets(wadj):
    adj = defaultdict(set)
    for source, targets in wadj.items():
        for target, weight in targets.items():
            if weight <= 0:
                continue
            adj[source].add(target)
            adj[target].add(source)
    return adj


def _sparse_communities(node_ids, wadj, by_id, min_size=4, max_density=0.5, limit=10):
    """Return connected graph areas that are large enough but weakly linked."""
    node_ids = set(node_ids)
    if len(node_ids) < min_size:
        return []
    adj = _weighted_adjacency_sets(wadj)
    sparse = []
    for component in _connected_components(node_ids, adj):
        size = len(component)
        if size < min_size:
            continue
        possible_edges = size * (size - 1) // 2
        edge_count = sum(1 for source in component for target in adj[source] if target in component and source < target)
        density = round(edge_count / possible_edges, 3) if possible_edges else 0
        if density > max_density:
            continue
        page_ids = sorted(component)
        sparse.append(
            {
                "page_ids": page_ids,
                "titles": [by_id[page_id].title for page_id in page_ids if page_id in by_id],
                "size": size,
                "edge_count": edge_count,
                "possible_edges": possible_edges,
                "density": density,
            }
        )
    return sorted(sparse, key=lambda item: (item["density"], -item["size"], item["page_ids"]))[:limit]


def _cross_community_edges(edges, community_of, by_id, min_weight=1.0, limit=10, *, surprise_only=False):
    strong_edges = []
    for edge in edges:
        source = edge["from"]
        target = edge["to"]
        source_community = community_of.get(source, -1)
        target_community = community_of.get(target, -1)
        if source_community < 0 or target_community < 0 or source_community == target_community:
            continue
        weight = float(edge.get("weight") or 0)
        if weight < min_weight:
            continue
        source_page = by_id.get(source)
        target_page = by_id.get(target)
        if surprise_only:
            if not source_page or not target_page:
                continue
            if not source_page.title.strip() or not target_page.title.strip():
                continue
            if _shared_significant_words(source_page.title, target_page.title) > 0:
                continue
        strong_edges.append(
            {
                "from": source,
                "to": target,
                "from_title": source_page.title if source_page else "",
                "to_title": target_page.title if target_page else "",
                "weight": round(weight, 3),
                "signals": dict(edge.get("signals") or {}),
                "from_community": source_community,
                "to_community": target_community,
            }
        )
    return sorted(strong_edges, key=lambda item: (-item["weight"], item["from_title"], item["to_title"]))[:limit]


def _surprise_links(edges, community_of, by_id, min_weight=2.0, limit=10):
    """惊奇连接只保留两侧标题没有共享显著词的跨社区强边。"""
    return _cross_community_edges(edges, community_of, by_id, min_weight, limit, surprise_only=True)


_STOPWORDS = {
    # 中文常见虚词/连接词
    "的",
    "是",
    "在",
    "和",
    "与",
    "或",
    "及",
    "了",
    "也",
    "都",
    "就",
    "但",
    "而",
    "为",
    "对",
    "以",
    "从",
    "到",
    "由",
    "之",
    "其",
    "各",
    "本",
    "此",
    # 英文常见停用词
    "the",
    "a",
    "an",
    "of",
    "for",
    "in",
    "on",
    "to",
    "and",
    "or",
    "is",
    "are",
    "with",
    "by",
    "as",
    "at",
    "be",
    "this",
    "that",
    "it",
    "from",
    "into",
}


def _significant_words(title):
    """从标题提取显著词(中文按 2-gram 切,英文按空格切;去停用词)。"""
    if not title:
        return set()
    words = set()
    text = title.strip()
    # 英文/数字部分:按非字母数字字符切
    for token in re.findall(r"[A-Za-z0-9]+", text):
        if token.lower() not in _STOPWORDS and len(token) > 1:
            words.add(token.lower())
    # 中文部分:剔除非中文字符后 2-gram 切(避免单字噪音)
    chinese = re.sub(r"[^一-鿿]+", "", text)
    for i in range(len(chinese) - 1):
        gram = chinese[i : i + 2]
        if gram not in _STOPWORDS:
            words.add(gram)
    return words


def _shared_significant_words(title_a, title_b):
    """两个标题的共有显著词数量(0 表示语义上明显不同)。"""
    return len(_significant_words(title_a) & _significant_words(title_b))


def _add_shared_signals(signals, name, memberships):
    """同一资料或标签内按页面去重，只在组内配对。"""
    groups = defaultdict(set)
    for page_id, value in memberships:
        groups[value].add(page_id)
    for group in groups.values():
        for pair in combinations(sorted(group), 2):
            edge = signals[pair]
            edge[name] = edge.get(name, 0) + 1


def _analysis_edges(knowledge_base, scope, by_id):
    """只给真实共享资料、标签或引用的页面对计分。同类型只能给已有边加分。"""
    signals = defaultdict(dict)
    references = set()
    if scope.generation_id is None:
        evidence = PageEvidence.objects.filter(page_id__in=by_id).values_list("page_id", "material_id")
        _add_shared_signals(signals, "shared_source", evidence)
    else:
        for relation in relation_queryset(knowledge_base, read_scope=scope).values("from_page_id", "to_page_id", "relation_type", "weight"):
            source, target = relation["from_page_id"], relation["to_page_id"]
            if source == target or source not in by_id or target not in by_id:
                continue
            if relation["relation_type"] == "shared_source":
                signals[tuple(sorted((source, target)))]["shared_source"] = max(1, round(float(relation["weight"] or 0)))
            elif relation["relation_type"] == "reference":
                references.add((source, target))

    _add_shared_signals(signals, "shared_tags", ((page.id, tag) for page in by_id.values() for tag in page.tags or []))
    for source, target in references | _reference_pairs(by_id.values()):
        signals[tuple(sorted((source, target)))]["reference"] = 1

    # 保持原始页面 ID 对顺序，保证合并同义标题后同权边的排序和展示剪枝稳定。
    for left, right in sorted(signals):
        values = signals.pop((left, right))
        if by_id[left].page_type == by_id[right].page_type:
            values["same_type"] = 1
        weight = sum(SIGNAL_WEIGHTS[name] * count for name, count in values.items())
        if weight > 0:
            yield {"from": left, "to": right, "weight": round(weight, 3), "signals": values}


def analyze_graph(
    knowledge_base,
    *,
    directory_id=None,
    include_descendants=False,
    read_scope=None,
):
    """4 信号关联度加权 + Louvain 社区发现(P5 增强,纯 Python 无外部依赖)。

    对每对页面综合确定性信号计算关联权重:共享资料、共享标签、正文 [[引用]];
    same_type 仅在已有上述结构信号时加分,不单独成边。Louvain 用完整分析边;
    返回给前端的 edges 再按每节点 Top-K / 全局上限剪枝。
    """
    scope, pages = _read_graph_pages(
        knowledge_base,
        directory_id=directory_id,
        include_descendants=include_descendants,
        read_scope=read_scope,
    )
    by_id = {p.id: p for p in pages}
    graph_nodes = _canonical_graph_nodes(knowledge_base, pages)
    nodes = graph_nodes["nodes"]
    node_ids = {node["id"] for node in nodes}
    analysis_edges = _collapse_analysis_edges(_analysis_edges(knowledge_base, scope, by_id), graph_nodes["raw_to_node"])
    wadj = _weighted_adjacency(analysis_edges)

    communities = _louvain(node_ids, wadj)
    community_of = {nid: idx for idx, c in enumerate(communities) for nid in c}
    for n in nodes:
        n["community"] = community_of.get(n["id"], -1)

    # 社区/洞察用完整分析边;返回给前端的边再 Top-K 剪枝以控制渲染成本
    display_edges = _prune_display_edges(
        analysis_edges,
        max_per_node=ANALYSIS_EDGE_MAX_PER_NODE,
        min_weight=ANALYSIS_EDGE_MIN_WEIGHT,
        max_total=ANALYSIS_EDGE_MAX_TOTAL,
    )

    insights = {
        "node_count": len(node_ids),
        "edge_count": len(display_edges),
        "analysis_edge_count": len(analysis_edges),
        "community_count": len(communities),
        "largest_community": max((len(c) for c in communities), default=0),
        "strongest_edges": sorted(analysis_edges, key=lambda e: e["weight"], reverse=True)[:5],
        "bridge_nodes": _bridge_nodes(node_ids, wadj, by_id),
        "sparse_communities": _sparse_communities(node_ids, wadj, by_id),
        "cross_community_edges": _cross_community_edges(analysis_edges, community_of, by_id),
        "surprise_links": _surprise_links(analysis_edges, community_of, by_id),
        "signal_weights": SIGNAL_WEIGHTS,
        "edge_prune": {
            "max_per_node": ANALYSIS_EDGE_MAX_PER_NODE,
            "min_weight": ANALYSIS_EDGE_MIN_WEIGHT,
            "max_total": ANALYSIS_EDGE_MAX_TOTAL,
            "drop_pure_same_type": True,
        },
    }
    result = {
        "generation_id": scope.generation_id,
        "nodes": nodes,
        "edges": display_edges,
        "communities": [sorted(community) for community in communities],
        "insights": insights,
    }
    assert_read_scope_current(scope)
    return result


def _prune_display_edges(
    edges,
    *,
    max_per_node=ANALYSIS_EDGE_MAX_PER_NODE,
    min_weight=ANALYSIS_EDGE_MIN_WEIGHT,
    max_total=ANALYSIS_EDGE_MAX_TOTAL,
):
    """按权重保留每节点 Top-K 邻边,并可选施加全局上限,控制前端渲染规模。"""
    if max_per_node <= 0:
        return []
    candidates = [edge for edge in edges if float(edge.get("weight") or 0) >= min_weight]
    if not candidates:
        return []

    by_node = defaultdict(list)
    for edge in candidates:
        by_node[edge["from"]].append(edge)
        by_node[edge["to"]].append(edge)

    keep_keys = set()
    for incident in by_node.values():
        for edge in sorted(incident, key=lambda item: float(item.get("weight") or 0), reverse=True)[:max_per_node]:
            keep_keys.add(tuple(sorted((edge["from"], edge["to"]))))

    pruned = [edge for edge in candidates if tuple(sorted((edge["from"], edge["to"]))) in keep_keys]
    if max_total and len(pruned) > max_total:
        pruned = sorted(pruned, key=lambda item: float(item.get("weight") or 0), reverse=True)[:max_total]
    return pruned


def _collapse_analysis_edges(edges, raw_to_node):
    # 页面边已按 ID 排序且每对唯一，没有别名折叠时可以直接使用。
    if all(raw and raw == node for raw, node in raw_to_node.items()):
        return list(edges)

    collapsed = {}
    for edge in edges:
        a = raw_to_node.get(edge["from"])
        b = raw_to_node.get(edge["to"])
        if not a or not b or a == b:
            continue
        source, target = sorted((a, b))
        key = (source, target)
        if key not in collapsed:
            collapsed[key] = {"from": source, "to": target, "weight": 0.0, "signals": defaultdict(int)}
        collapsed[key]["weight"] += float(edge["weight"] or 0)
        for signal, value in (edge.get("signals") or {}).items():
            collapsed[key]["signals"][signal] += value
    for edge in collapsed.values():
        edge["weight"] = round(edge["weight"], 3)
        edge["signals"] = dict(edge["signals"])
    return list(collapsed.values())


def _weighted_adjacency(edges):
    wadj = defaultdict(dict)
    for edge in edges:
        source, target, weight = edge["from"], edge["to"], edge["weight"]
        wadj[source][target] = weight
        wadj[target][source] = weight
    return wadj


def _reference_keys(knowledge_base, title):
    canonical = canonical_title(knowledge_base, title)
    return {normalize_wikilink_key(title), normalize_wikilink_key(canonical)} - {""}


def _reference_pairs(pages):
    """正文 [[标题]] 先精确匹配，只有不存在同名页时才匹配别名。排除自身后仍有歧义则不连边。"""
    by_title = defaultdict(set)
    by_key = defaultdict(set)
    for page in pages:
        by_title[(page.title or "").strip()].add(page.id)
        for key in _reference_keys(page.knowledge_base, page.title):
            by_key[key].add(page.id)

    pairs = set()
    for page in pages:
        body = page.current_version.body if page.current_version_id else ""
        for match in LINK_RE.finditer(body or ""):
            title = match.group(1).strip()
            candidates = by_title.get(title)
            if not candidates:
                keys = _reference_keys(page.knowledge_base, title)
                candidates = {target for key in keys for target in by_key.get(key, ())}
            targets = candidates - {page.id}
            if len(targets) == 1:
                target = targets.pop()
                if target:
                    pairs.add((page.id, target))
    return pairs


def _louvain(node_ids, wadj, max_passes=20):
    """纯 Python Louvain 社区发现(模块度贪心 + 多层聚合),无外部依赖。确定性遍历。

    返回原始节点 id 的社区划分 list[set]。孤立节点(无边)自成一社区。
    """
    nodes = sorted(node_ids)
    adj = {n: dict(wadj[n]) for n in nodes}
    node_to_super = {n: n for n in nodes}
    super_nodes = list(nodes)

    for _ in range(max_passes):
        comm, improved = _louvain_one_level(super_nodes, adj)
        if not improved or len(set(comm.values())) == len(super_nodes):
            break
        for orig, sup in node_to_super.items():
            node_to_super[orig] = comm[sup]
        agg = defaultdict(lambda: defaultdict(float))
        for u in super_nodes:
            cu = comm[u]
            # 触碰 agg[cu],避免无边社区在聚合层丢失导致下层 remapping KeyError
            agg[cu]
            for v, w in adj[u].items():
                agg[cu][comm[v]] += w
        adj = {k: dict(v) for k, v in agg.items()}
        super_nodes = sorted(adj.keys())

    groups = defaultdict(set)
    for orig, sup in node_to_super.items():
        groups[sup].add(orig)
    return [g for g in groups.values()]


def _louvain_one_level(nodes, adj):
    """单层模块度优化:返回 ({node: 社区代表}, 是否有提升)。"""
    k = {u: sum(adj[u].values()) for u in nodes}
    m2 = sum(k.values())  # = 2m
    if m2 == 0:
        return {u: u for u in nodes}, False
    comm = {u: u for u in nodes}
    sigma_tot = {u: k[u] for u in nodes}
    improved = changed = True
    while changed:
        changed = False
        for u in nodes:
            cu = comm[u]
            sigma_tot[cu] -= k[u]
            nbr = defaultdict(float)
            for v, w in adj[u].items():
                if v != u:
                    nbr[comm[v]] += w
            # ΔQ(移入社区 c) ∝ w_in(u,c) - sigma_tot[c]*k[u]/2m;留在原社区为基线
            stay = nbr.get(cu, 0.0) - sigma_tot[cu] * k[u] / m2
            best_c, best_gain = cu, stay
            for c, w_in in sorted(nbr.items()):
                gain = w_in - sigma_tot[c] * k[u] / m2
                if gain > best_gain:
                    best_gain, best_c = gain, c
            comm[u] = best_c
            sigma_tot[best_c] += k[u]
            if best_c != cu:
                changed = True
                improved = True
    members = defaultdict(list)
    for u in nodes:
        members[comm[u]].append(u)
    relabel = {c: min(ms) for c, ms in members.items()}
    return {u: relabel[comm[u]] for u in nodes}, improved
