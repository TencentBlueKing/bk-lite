from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.opspilot.metis.llm.tools.elasticsearch.connection import get_es_client
from apps.opspilot.metis.llm.tools.elasticsearch.utils import build_success_response, run_es


@tool()
def es_get_mapping(index: str, config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """获取 Elasticsearch 索引 mapping。"""

    def _operation(client):
        return build_success_response(client.indices.get_mapping(index=index), index=index)

    return run_es(config, instance_name, instance_id, get_es_client, _operation)


@tool()
def es_get_settings(index: str, config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """获取 Elasticsearch 索引 settings。"""

    def _operation(client):
        return build_success_response(client.indices.get_settings(index=index), index=index)

    return run_es(config, instance_name, instance_id, get_es_client, _operation)


@tool()
def es_put_mapping(index: str, body: dict, config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """更新 Elasticsearch 索引 mapping。"""

    def _operation(client):
        return build_success_response(client.indices.put_mapping(index=index, body=body), index=index)

    return run_es(config, instance_name, instance_id, get_es_client, _operation)


@tool()
def es_put_settings(index: str, body: dict, config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """更新 Elasticsearch 索引 settings。"""

    def _operation(client):
        return build_success_response(client.indices.put_settings(index=index, body=body), index=index)

    return run_es(config, instance_name, instance_id, get_es_client, _operation)


@tool()
def es_field_caps(index: str, fields: list[str], config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """获取 Elasticsearch 字段能力信息。"""

    def _operation(client):
        return build_success_response(client.field_caps(index=index, fields=fields), index=index)

    return run_es(config, instance_name, instance_id, get_es_client, _operation)
