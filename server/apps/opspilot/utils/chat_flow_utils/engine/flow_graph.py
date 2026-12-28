"""
流程图 / 拓扑 / 路由 协作器 (FlowGraphMixin)

F026: 从 ChatFlowEngine 这个超大“上帝类”中拆出与流程图结构、拓扑校验、
节点查找、agents 节点 BFS 定位、意图路由以及边路由决策相关的纯结构逻辑。

这些方法不依赖任何需要在测试中被 patch 的模块级 ORM 名称
（WorkFlowTaskResult / WorkFlowTaskNodeResult / WorkFlowConversationHistory），
因此可以安全地拆分为 mixin，由 ChatFlowEngine 继承后绑定到同一个 self，
对外行为与导入路径完全不变（ChatFlowEngine 仍是公开门面）。

F031: 路由决策方法（_get_next_nodes）通过
NodeResult 兼容读取节点结果，保持路由判定逻辑与历史完全一致。
"""
from collections import deque
from graphlib import TopologicalSorter
from typing import Any, Dict, List, Optional

from apps.core.logger import opspilot_logger as logger

from .core.node_result import NodeResult


class FlowGraphMixin:
    """流程图结构与路由决策协作器。

    依赖宿主类提供的属性：nodes / edges / _node_map / _outgoing_edges / execution_id。
    """

    # ---- 解析与拓扑 ----
    @staticmethod
    def _is_valid_graph_id(value: Any) -> bool:
        return isinstance(value, str) and bool(value.strip())

    @classmethod
    def _normalize_flow_structure(cls, flow_json: Any) -> tuple[List[str], Dict[str, List[Dict[str, Any]]]]:
        """返回结构错误和可安全建图的执行视图，不改写持久化配置。"""
        if not isinstance(flow_json, dict):
            return ["流程数据必须是对象"], {"nodes": [], "edges": []}

        errors: List[str] = []
        raw_nodes = flow_json.get("nodes", [])
        raw_edges = flow_json.get("edges", [])

        if not isinstance(raw_nodes, list):
            errors.append("nodes 必须是数组")
            raw_nodes = []
        if not isinstance(raw_edges, list):
            errors.append("edges 必须是数组")
            raw_edges = []

        nodes = []
        node_ids = set()
        for index, node in enumerate(raw_nodes, start=1):
            if not isinstance(node, dict):
                errors.append(f"节点 {index} 必须是对象")
                continue
            node_id = node.get("id")
            if not cls._is_valid_graph_id(node_id):
                errors.append(f"节点 {index} 缺少有效 id")
                continue
            node_type = node.get("type")
            if not isinstance(node_type, str):
                errors.append(f"节点 {index} 的 type 必须是字符串")
                continue
            if not node_type.strip():
                errors.append(f"节点 {index} 缺少有效 type")
                continue
            if node_id in node_ids:
                errors.append(f"节点 {index} 的 id 重复: {node_id}")
                continue
            node_ids.add(node_id)
            nodes.append(node)

        edges = []
        for index, edge in enumerate(raw_edges, start=1):
            if not isinstance(edge, dict):
                errors.append(f"边 {index} 必须是对象")
                continue
            source = edge.get("source")
            target = edge.get("target")
            if not cls._is_valid_graph_id(source):
                errors.append(f"边 {index} 缺少有效 source")
                continue
            if not cls._is_valid_graph_id(target):
                errors.append(f"边 {index} 缺少有效 target")
                continue
            if source not in node_ids:
                errors.append(f"边 {index} 的 source 未引用现有节点: {source}")
                continue
            if target not in node_ids:
                errors.append(f"边 {index} 的 target 未引用现有节点: {target}")
                continue
            edges.append(edge)

        return errors, {"nodes": nodes, "edges": edges}

    def _parse_nodes(self, flow_json: Dict[str, Any]) -> List[Dict[str, Any]]:
        """解析节点定义"""
        return flow_json.get("nodes", [])

    def _parse_edges(self, flow_json: Dict[str, Any]) -> List[Dict[str, Any]]:
        """解析边定义"""
        return flow_json.get("edges", [])

    def _identify_entry_nodes(self) -> List[str]:
        """识别入口节点（没有输入边的节点）"""
        all_nodes = {node["id"] for node in self.nodes}
        target_nodes = {edge["target"] for edge in self.edges}
        return list(all_nodes - target_nodes)

    def _build_topology(self) -> TopologicalSorter:
        """构建拓扑排序器用于检测循环依赖"""
        topology = TopologicalSorter()

        # 添加所有节点
        for node in self.nodes:
            topology.add(node["id"])

        # 添加依赖关系
        for edge in self.edges:
            topology.add(edge["target"], edge["source"])

        return topology

    def _get_node_by_id(self, node_id: str) -> Optional[Dict[str, Any]]:
        """根据ID获取节点（O(1) 复杂度）"""
        return self._node_map.get(node_id)

    # ---- agents 节点定位 / 意图路由 ----
    def _find_agent_node_via_bfs(self, start_node):
        """使用BFS查找从起始节点可达的第一个agents节点

        注意：如果路径中包含意图分类节点（intent_classification），此方法只会找到
        意图分类节点并将其加入前置节点列表。实际的目标agents节点需要在执行完意图分类
        节点后，根据intent_result动态确定。
        """
        start_id = start_node.get("id")
        queue = deque([start_id])
        visited = {start_id}
        path_nodes = []
        while queue:
            for edge in self._outgoing_edges.get(queue.popleft(), ()):
                node_id = edge["target"]
                if node_id in visited:
                    continue
                visited.add(node_id)
                node = self._get_node_by_id(node_id)
                if not node:
                    continue
                if node.get("type") == "agents":
                    return node, path_nodes
                path_nodes.append(node)
                if node.get("type") == "intent_classification":
                    return None, path_nodes
                queue.append(node_id)

        logger.debug("Workflow agent unreachable execution_id=%s", self.execution_id)
        return None, []

    def _find_agent_by_intent(self, intent_node_id: str, intent_result: str) -> dict[str, Any] | None:
        """按原始边顺序返回首个匹配目标。"""
        for edge in self._outgoing_edges.get(intent_node_id, ()):
            if edge.get("sourceHandle") == intent_result:
                node = self._get_node_by_id(edge["target"])
                if node:
                    return node

        logger.debug("Workflow intent unmatched execution_id=%s", self.execution_id)
        return None

    def _get_next_nodes(self, node_id: str, node_result: dict[str, Any]) -> list[str]:
        """意图命中优先于条件分支。无意图时仅分支节点的 true/false 边需要条件值。"""
        output = NodeResult.from_dict(node_result).output
        output = output if isinstance(output, dict) else {}
        intent = output.get("intent_result")
        source = self._get_node_by_id(node_id)
        is_branch = source and source.get("type") in ("condition", "branch")

        targets = []
        for edge in self._outgoing_edges.get(node_id, ()):
            handle = edge.get("sourceHandle", "")
            if intent:
                if not handle or handle != intent:
                    continue
            elif is_branch and handle.lower() in ("true", "false"):
                condition = output.get("condition_result")
                if condition is None:
                    logger.warning("Workflow branch condition missing execution_id=%s", self.execution_id)
                    continue
                if (handle.lower() == "true") != bool(condition):
                    continue
            targets.append(edge["target"])

        # 保留对目标配置的读取顺序，日志只输出计数，不暴露节点名称或意图。
        named_targets = 0
        for target_id in targets:
            node = self._get_node_by_id(target_id)
            if node and node.get("data", {}).get("config", {}).get("agentName", ""):
                named_targets += 1
        logger.debug("Workflow route execution_id=%s targets=%s named_targets=%s", self.execution_id, len(targets), named_targets)
        return targets
