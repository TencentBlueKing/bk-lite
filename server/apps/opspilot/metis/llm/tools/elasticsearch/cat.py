from apps.opspilot.metis.llm.tools.elasticsearch.connection import get_es_client
from apps.opspilot.metis.llm.tools.elasticsearch.utils import build_success_response, es_tools

es_tool = es_tools(lambda **kwargs: get_es_client(**kwargs))


@es_tool()
def es_cat_indices(client, index: str = "*"):
    """获取 Elasticsearch cat indices 结果（结构化）。"""

    return build_success_response(client.cat.indices(format="json", index=index), index=index)


@es_tool()
def es_cat_shards(client, index: str = "*"):
    """获取 Elasticsearch cat shards 结果（结构化）。"""

    return build_success_response(client.cat.shards(format="json", index=index), index=index)


@es_tool()
def es_cat_nodes(client):
    """获取 Elasticsearch cat nodes 结果（结构化）。"""

    return build_success_response(client.cat.nodes(format="json"))


@es_tool()
def es_cat_aliases(client, name: str = "*"):
    """获取 Elasticsearch cat aliases 结果（结构化）。"""

    return build_success_response(client.cat.aliases(format="json", name=name), name=name)


@es_tool()
def es_cat_allocation(client):
    """获取 Elasticsearch cat allocation 结果（结构化）。"""

    return build_success_response(client.cat.allocation(format="json"))


@es_tool()
def es_cat_recovery(client, index: str = "*"):
    """获取 Elasticsearch cat recovery 结果（结构化）。"""

    return build_success_response(client.cat.recovery(format="json", index=index), index=index)
