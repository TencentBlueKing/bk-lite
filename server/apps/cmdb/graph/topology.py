"""两个图驱动共用的拓扑过滤与分层展开。路径解码和节点展示由驱动负责。"""


class GraphTopologyMixin:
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

    def _topology_parts(self, rows, start_id, exclude_ids=None):
        excluded = self._excluded_topology_ids(start_id, exclude_ids)
        entities, edge_map = self._topology_maps(rows)
        edges = [edge for edge in edge_map.values() if edge["src_inst_id"] != edge["dst_inst_id"]]
        if excluded:
            for node_id in excluded:
                entities.pop(node_id, None)
            edges = [edge for edge in edges if edge["src_inst_id"] not in excluded and edge["dst_inst_id"] not in excluded]
        return entities, edges

    def find_entity_by_id(self, entity_id, entities):
        for entity in entities:
            if entity["_id"] == entity_id:
                return entity
        return None

    def create_node_lite(self, entity, edges, entities, entity_is_src=True, level: int = 1, max_depth: int = 3):
        node = self._lite_node(entity)
        parent, child = ("src_inst_id", "dst_inst_id") if entity_is_src else ("dst_inst_id", "src_inst_id")
        if level >= max_depth:
            node["has_more"] = any(edge.get(parent) == node["_id"] for edge in edges)
            return node

        for edge in edges:
            if edge.get(parent) != node["_id"]:
                continue
            child_entity = self.find_entity_by_id(edge.get(child), entities)
            if child_entity:
                child_node = self.create_node_lite(child_entity, edges, entities, entity_is_src, level=level + 1, max_depth=max_depth)
                self._attach_association_fields(child_node, edge)
                node["children"].append(child_node)
        return node
