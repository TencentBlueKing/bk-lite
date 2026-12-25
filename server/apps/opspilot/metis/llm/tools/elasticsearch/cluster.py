from apps.opspilot.metis.llm.tools.elasticsearch.connection import get_es_client
from apps.opspilot.metis.llm.tools.elasticsearch.utils import build_success_response, es_tools

es_tool = es_tools(lambda **kwargs: get_es_client(**kwargs))


@es_tool(error_type="connection_error")
def es_ping(client):
    """检查 Elasticsearch 连通性。"""

    return build_success_response({"pong": client.ping()})


@es_tool()
def es_info(client):
    """获取 Elasticsearch 基础信息。"""

    return build_success_response(client.info())


@es_tool()
def es_cluster_health(client, index: str = None):
    """获取 Elasticsearch 集群健康状态。"""

    if index:
        return build_success_response(client.cluster.health(index=index), index=index)
    return build_success_response(client.cluster.health())


@es_tool()
def es_cluster_stats(client):
    """获取 Elasticsearch 集群统计信息。"""

    return build_success_response(client.cluster.stats())


@es_tool()
def es_nodes_info(client):
    """获取 Elasticsearch 节点信息。"""

    return build_success_response(client.nodes.info())


@es_tool()
def es_nodes_stats(client):
    """获取 Elasticsearch 节点统计信息。"""

    return build_success_response(client.nodes.stats())
