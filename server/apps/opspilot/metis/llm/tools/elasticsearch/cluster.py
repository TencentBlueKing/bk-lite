from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.opspilot.metis.llm.tools.elasticsearch.connection import get_es_client
from apps.opspilot.metis.llm.tools.elasticsearch.utils import build_success_response, run_es


@tool()
def es_ping(config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """检查 Elasticsearch 连通性。"""

    def _operation(client):
        return build_success_response({"pong": client.ping()})

    return run_es(config, instance_name, instance_id, get_es_client, _operation, error_type="connection_error")


@tool()
def es_info(config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """获取 Elasticsearch 基础信息。"""

    return run_es(config, instance_name, instance_id, get_es_client, lambda client: build_success_response(client.info()))


@tool()
def es_cluster_health(index: str = None, config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """获取 Elasticsearch 集群健康状态。"""

    def _operation(client):
        if index:
            return build_success_response(client.cluster.health(index=index), index=index)
        return build_success_response(client.cluster.health())

    return run_es(config, instance_name, instance_id, get_es_client, _operation)


@tool()
def es_cluster_stats(config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """获取 Elasticsearch 集群统计信息。"""

    return run_es(config, instance_name, instance_id, get_es_client, lambda client: build_success_response(client.cluster.stats()))


@tool()
def es_nodes_info(config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """获取 Elasticsearch 节点信息。"""

    return run_es(config, instance_name, instance_id, get_es_client, lambda client: build_success_response(client.nodes.info()))


@tool()
def es_nodes_stats(config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """获取 Elasticsearch 节点统计信息。"""

    return run_es(config, instance_name, instance_id, get_es_client, lambda client: build_success_response(client.nodes.stats()))
