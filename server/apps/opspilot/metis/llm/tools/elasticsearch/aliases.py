from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.opspilot.metis.llm.tools.elasticsearch.connection import get_es_client
from apps.opspilot.metis.llm.tools.elasticsearch.utils import build_success_response, run_es


@tool()
def es_get_alias(name: str = None, index: str = None, config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """获取 Elasticsearch alias 信息。"""

    def _operation(client):
        return build_success_response(client.indices.get_alias(name=name, index=index))

    return run_es(config, instance_name, instance_id, get_es_client, _operation)


@tool()
def es_alias_exists(name: str, index: str = None, config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """检查 alias 是否存在。"""

    def _operation(client):
        return build_success_response({"name": name, "exists": client.indices.exists_alias(name=name, index=index)})

    return run_es(config, instance_name, instance_id, get_es_client, _operation)


@tool()
def es_update_aliases(actions: list[dict], config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """批量更新 Elasticsearch aliases。"""

    def _operation(client):
        return build_success_response(client.indices.update_aliases(body={"actions": actions}))

    return run_es(config, instance_name, instance_id, get_es_client, _operation)
