from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.opspilot.metis.llm.tools.elasticsearch.connection import get_es_client
from apps.opspilot.metis.llm.tools.elasticsearch.utils import build_success_response, run_es


@tool()
def es_cat_indices(index: str = "*", config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """获取 Elasticsearch cat indices 结果（结构化）。"""

    def _operation(client):
        return build_success_response(client.cat.indices(format="json", index=index), index=index)

    return run_es(config, instance_name, instance_id, get_es_client, _operation)


@tool()
def es_cat_shards(index: str = "*", config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """获取 Elasticsearch cat shards 结果（结构化）。"""

    def _operation(client):
        return build_success_response(client.cat.shards(format="json", index=index), index=index)

    return run_es(config, instance_name, instance_id, get_es_client, _operation)


@tool()
def es_cat_nodes(config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """获取 Elasticsearch cat nodes 结果（结构化）。"""

    return run_es(config, instance_name, instance_id, get_es_client, lambda client: build_success_response(client.cat.nodes(format="json")))


@tool()
def es_cat_aliases(name: str = "*", config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """获取 Elasticsearch cat aliases 结果（结构化）。"""

    def _operation(client):
        return build_success_response(client.cat.aliases(format="json", name=name), name=name)

    return run_es(config, instance_name, instance_id, get_es_client, _operation)


@tool()
def es_cat_allocation(config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """获取 Elasticsearch cat allocation 结果（结构化）。"""

    return run_es(config, instance_name, instance_id, get_es_client, lambda client: build_success_response(client.cat.allocation(format="json")))


@tool()
def es_cat_recovery(index: str = "*", config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """获取 Elasticsearch cat recovery 结果（结构化）。"""

    def _operation(client):
        return build_success_response(client.cat.recovery(format="json", index=index), index=index)

    return run_es(config, instance_name, instance_id, get_es_client, _operation)
