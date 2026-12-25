from apps.opspilot.metis.llm.tools.elasticsearch.connection import get_es_client
from apps.opspilot.metis.llm.tools.elasticsearch.utils import build_success_response, es_tools

es_tool = es_tools(lambda **kwargs: get_es_client(**kwargs))


@es_tool(error_type="not_found")
def es_get_document(client, index: str, doc_id: str):
    """读取 Elasticsearch 单条文档。"""

    return build_success_response(client.get(index=index, id=doc_id), index=index, doc_id=doc_id)


@es_tool()
def es_index_document(
    client,
    index: str,
    document: dict,
    doc_id: str = None,
    refresh: bool = False,
):
    """写入 Elasticsearch 文档。"""

    return build_success_response(client.index(index=index, id=doc_id, body=document, refresh=refresh), index=index, doc_id=doc_id)


@es_tool(confirm="delete_document")
def es_delete_document(
    client,
    index: str,
    doc_id: str,
    confirm: bool = False,
    refresh: bool = False,
):
    """删除 Elasticsearch 文档，必须显式 confirm=True。"""

    return build_success_response(client.delete(index=index, id=doc_id, refresh=refresh), index=index, doc_id=doc_id)


@es_tool()
def es_update_document(client, index: str, doc_id: str, doc: dict, refresh: bool = False):
    """更新 Elasticsearch 文档。"""

    return build_success_response(client.update(index=index, id=doc_id, body={"doc": doc}, refresh=refresh), index=index, doc_id=doc_id)


@es_tool()
def es_multi_get(client, index: str, ids: list[str]):
    """批量获取 Elasticsearch 文档。"""

    return build_success_response(client.mget(index=index, body={"ids": ids}), index=index)


@es_tool(confirm="bulk")
def es_bulk(
    client,
    operations: list[dict],
    confirm: bool = False,
    refresh: bool = False,
):
    """执行 Elasticsearch bulk 操作。"""

    return build_success_response(client.bulk(body=operations, refresh=refresh))
