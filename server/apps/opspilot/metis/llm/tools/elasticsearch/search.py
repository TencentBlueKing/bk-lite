from apps.opspilot.metis.llm.tools.elasticsearch.connection import get_es_client
from apps.opspilot.metis.llm.tools.elasticsearch.utils import build_success_response, es_tools

es_tool = es_tools(lambda **kwargs: get_es_client(**kwargs))


@es_tool()
def es_search(client, index: str, query: dict, size: int = 10, from_: int = 0):
    """执行 Elasticsearch 搜索查询。"""

    response = client.search(index=index, body={"query": query}, size=size, from_=from_)
    hits = response.get("hits", {})
    total = hits.get("total", {})
    total_value = total.get("value") if isinstance(total, dict) else total
    return build_success_response(
        {
            "took": response.get("took"),
            "timed_out": response.get("timed_out"),
            "total": total_value,
            "hits": hits.get("hits", []),
            "aggregations": response.get("aggregations"),
        },
        index=index,
    )


@es_tool()
def es_count(client, index: str, query: dict = None):
    """统计满足条件的文档数量。"""

    return build_success_response(client.count(index=index, body={"query": query or {"match_all": {}}}), index=index)


@es_tool()
def es_validate_query(client, index: str, query: dict, explain: bool = False):
    """校验 Elasticsearch 查询是否合法。"""

    return build_success_response(client.indices.validate_query(index=index, body={"query": query}, explain=explain), index=index)


@es_tool()
def es_multi_search(client, searches: list[dict]):
    """执行 Elasticsearch msearch。"""

    return build_success_response(client.msearch(body=searches))


@es_tool()
def es_explain(client, index: str, doc_id: str, query: dict):
    """解释指定文档为何匹配查询。"""

    return build_success_response(client.explain(index=index, id=doc_id, body={"query": query}), index=index, doc_id=doc_id)


@es_tool()
def es_search_template(client, index: str, source: dict, params: dict = None):
    """执行 Elasticsearch search template。"""

    return build_success_response(client.search_template(index=index, body={"source": source, "params": params or {}}), index=index)


@es_tool()
def es_knn_search(client, index: str, knn: dict, source: list[str] = None):
    """执行 Elasticsearch kNN 搜索。"""

    return build_success_response(client.search(index=index, body={"knn": knn, "_source": source or True}), index=index)
