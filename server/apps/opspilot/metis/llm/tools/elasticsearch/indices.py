from apps.opspilot.metis.llm.tools.elasticsearch.connection import get_es_client
from apps.opspilot.metis.llm.tools.elasticsearch.utils import build_success_response, es_tools

es_tool = es_tools(lambda **kwargs: get_es_client(**kwargs))


@es_tool()
def es_list_indices(client):
    """列出 Elasticsearch 索引。"""

    return build_success_response(client.indices.get_alias(index="*"))


@es_tool(error_type="not_found")
def es_get_index(client, index: str):
    """获取指定索引的详细信息。"""

    return build_success_response(client.indices.get(index=index), index=index)


@es_tool()
def es_index_exists(client, index: str):
    """检查指定索引是否存在。"""

    return build_success_response({"index": index, "exists": client.indices.exists(index=index)})


@es_tool()
def es_create_index(client, index: str, body: dict = None):
    """创建 Elasticsearch 索引。"""

    return build_success_response(client.indices.create(index=index, body=body or {}), index=index)


@es_tool(confirm="delete_index")
def es_delete_index(client, index: str, confirm: bool = False):
    """删除 Elasticsearch 索引，必须显式 confirm=True。"""

    return build_success_response(client.indices.delete(index=index), index=index)


@es_tool()
def es_open_index(client, index: str):
    """打开已关闭的 Elasticsearch 索引。"""

    return build_success_response(client.indices.open(index=index), index=index)


@es_tool(confirm="close_index")
def es_close_index(client, index: str, confirm: bool = False):
    """关闭 Elasticsearch 索引，必须显式 confirm=True。"""

    return build_success_response(client.indices.close(index=index), index=index)


@es_tool()
def es_refresh_index(client, index: str):
    """刷新 Elasticsearch 索引。"""

    return build_success_response(client.indices.refresh(index=index), index=index)


@es_tool(confirm="forcemerge_index")
def es_forcemerge_index(client, index: str, max_num_segments: int = 1, confirm: bool = False):
    """对 Elasticsearch 索引执行 force merge。"""

    return build_success_response(client.indices.forcemerge(index=index, max_num_segments=max_num_segments), index=index)


@es_tool()
def es_index_stats(client, index: str):
    """获取 Elasticsearch 索引统计信息。"""

    return build_success_response(client.indices.stats(index=index), index=index)
