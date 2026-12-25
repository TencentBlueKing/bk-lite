"""两个图驱动共用的拓扑过滤与分层展开。路径解码和节点展示由驱动负责。"""


class GraphTopologyMixin:
    def _configured_topology_match(self, model_id, edge_type, params_str, default_match, *, validator):
        topo_path = self.get_topo_config().get(model_id)
        edge_list = topo_path and topo_path.get(edge_type)
        if not edge_list:
            return default_match

        cypher_parts = []
        node_aliases = {}
        rep_alias = ""
        for i, relation in enumerate(edge_list):
            self_obj = relation["self_obj"]
            target_obj = relation["target_obj"]
            assoc = relation["assoc"]
            if validator is not None:
                self_obj = validator.validate_field(self_obj)
                target_obj = validator.validate_field(target_obj)
                assoc = validator.validate_relation(assoc)

            self_alias = node_aliases.setdefault(self_obj, f"v{i}")
            if i == 0:
                if edge_type == "src":
                    rep_alias = self_alias
                cypher_parts.append(f"({self_alias}:instance {{model_id: '{self_obj}'}})")

            target_alias = node_aliases.setdefault(target_obj, f"v{i + 1}")
            if edge_type == "dst":
                rep_alias = target_alias
            cypher_parts.append(f"-[:{assoc}]->({target_alias}:instance {{model_id: '{target_obj}'}})")

        match_path = "".join(cypher_parts)
        where_clause = f"WHERE 1=1 {params_str.replace('n', rep_alias)}"
        return f"MATCH p={match_path}\n{where_clause}\nRETURN p"

    @staticmethod
    def _excluded_topology_ids(start_id, exclude_ids):
        excluded = set()
        for value in exclude_ids or []:
            try:
                excluded.add(int(value))
            except (TypeError, ValueError):
                continue
        excluded.discard(start_id)
        return excluded

    def _topology_parts(self, rows, start_id, entity_is_src, exclude_ids=None):
        excluded = self._excluded_topology_ids(start_id, exclude_ids)
        entities, edge_map = self._topology_maps(rows)
        edges = [edge for edge in edge_map.values() if edge["src_inst_id"] != edge["dst_inst_id"]]
        if excluded:
            for node_id in excluded:
                entities.pop(node_id, None)
            edges = [edge for edge in edges if edge["src_inst_id"] not in excluded and edge["dst_inst_id"] not in excluded]
        return entities, self._edges_by_parent(edges, entity_is_src)

    @staticmethod
    def _edges_by_parent(edges, entity_is_src):
        """按输入顺序索引邻边，平行边不去重。"""
        parent = "src_inst_id" if entity_is_src else "dst_inst_id"
        index = {}
        for edge in edges:
            try:
                index.setdefault(edge.get(parent), []).append(edge)
            except TypeError:
                # 旧边可能含非标量端点，沿用列表匹配。
                return edges
        return index

    @staticmethod
    def _edges_for(edges, parent_id):
        return edges.get(parent_id, ()) if isinstance(edges, dict) else edges

    def find_entity_by_id(self, entity_id, entities):
        if isinstance(entities, dict):
            try:
                return entities.get(entity_id)
            except TypeError:
                entities = entities.values()
        # 直接调用建树接口仍可传列表，重复 ID 取第一次出现的实体。
        for entity in entities:
            if entity["_id"] == entity_id:
                return entity
        return None

    def create_node_lite(self, entity, edges, entities, entity_is_src=True, level: int = 1, max_depth: int = 3):
        node = self._lite_node(entity)
        parent, child = ("src_inst_id", "dst_inst_id") if entity_is_src else ("dst_inst_id", "src_inst_id")
        candidates = self._edges_for(edges, node["_id"])
        if level >= max_depth:
            node["has_more"] = any(edge.get(parent) == node["_id"] for edge in candidates)
            return node

        for edge in candidates:
            if edge.get(parent) != node["_id"]:
                continue
            child_entity = self.find_entity_by_id(edge.get(child), entities)
            if child_entity:
                child_node = self.create_node_lite(child_entity, edges, entities, entity_is_src, level=level + 1, max_depth=max_depth)
                self._attach_association_fields(child_node, edge)
                node["children"].append(child_node)
        return node
