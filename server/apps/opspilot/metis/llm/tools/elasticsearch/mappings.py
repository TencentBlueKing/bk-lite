from apps.opspilot.metis.llm.tools.elasticsearch.connection import get_es_client
from apps.opspilot.metis.llm.tools.elasticsearch.utils import build_success_response, es_tools

es_tool = es_tools(lambda **kwargs: get_es_client(**kwargs))


@es_tool()
def es_get_mapping(client, index: str):
    """获取 Elasticsearch 索引 mapping。"""

    return build_success_response(client.indices.get_mapping(index=index), index=index)


@es_tool()
def es_get_settings(client, index: str):
    """获取 Elasticsearch 索引 settings。"""

    return build_success_response(client.indices.get_settings(index=index), index=index)


@es_tool()
def es_put_mapping(client, index: str, body: dict):
    """更新 Elasticsearch 索引 mapping。"""

    return build_success_response(client.indices.put_mapping(index=index, body=body), index=index)


@es_tool()
def es_put_settings(client, index: str, body: dict):
    """更新 Elasticsearch 索引 settings。"""

    return build_success_response(client.indices.put_settings(index=index, body=body), index=index)


@es_tool()
def es_field_caps(client, index: str, fields: list[str]):
    """获取 Elasticsearch 字段能力信息。"""

    return build_success_response(client.field_caps(index=index, fields=fields), index=index)
