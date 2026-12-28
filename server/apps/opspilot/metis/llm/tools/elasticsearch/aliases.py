from apps.opspilot.metis.llm.tools.elasticsearch.connection import get_es_client
from apps.opspilot.metis.llm.tools.elasticsearch.utils import build_success_response, es_tools

es_tool = es_tools(lambda **kwargs: get_es_client(**kwargs))


@es_tool()
def es_get_alias(client, name: str = None, index: str = None):
    """获取 Elasticsearch alias 信息。"""

    return build_success_response(client.indices.get_alias(name=name, index=index))


@es_tool()
def es_alias_exists(client, name: str, index: str = None):
    """检查 alias 是否存在。"""

    return build_success_response({"name": name, "exists": client.indices.exists_alias(name=name, index=index)})


@es_tool()
def es_update_aliases(client, actions: list[dict]):
    """批量更新 Elasticsearch aliases。"""

    return build_success_response(client.indices.update_aliases(body={"actions": actions}))
