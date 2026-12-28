from typing import List, Optional

import numpy as np
from redis.commands.search.field import VectorField
from redis.commands.search.query import Query

try:
    from redis.commands.search.index_definition import IndexDefinition
except ImportError:
    from redis.commands.search.indexDefinition import IndexDefinition

from apps.opspilot.metis.llm.tools.redis.connection import build_redis_normalized_from_runnable, get_redis_connection_from_item
from apps.opspilot.metis.llm.tools.redis.utils import build_success_response, redis_tools

search_tool = redis_tools(
    lambda item: get_redis_connection_from_item(item),
    normalize=lambda *args: build_redis_normalized_from_runnable(*args),
)


@search_tool(error_type="unsupported_feature")
def redis_get_indexes(client):
    """获取 Redis 当前已有的搜索索引列表。"""
    return build_success_response(client.execute_command("FT._LIST"))


@search_tool(error_type="unsupported_feature")
def redis_get_index_info(client, index_name: str):
    """获取指定 Redis 搜索索引的详细信息。"""
    return build_success_response(client.ft(index_name).info())


@search_tool(error_type="unsupported_feature")
def redis_get_indexed_keys_number(client, index_name: str):
    """获取指定 Redis 搜索索引已索引的 key 数量。"""
    total = client.ft(index_name).search(Query("*")).total
    return build_success_response({"index_name": index_name, "total": total})


@search_tool(error_type="unsupported_feature")
def redis_create_vector_index_hash(
    client, index_name: str = "vector_index", prefix: str = "doc:", vector_field: str = "vector", dim: int = 1536, distance_metric: str = "COSINE"
):
    """为 Redis hash 创建 HNSW 向量索引。"""
    index_def = IndexDefinition(prefix=[prefix])
    schema = VectorField(vector_field, "HNSW", {"TYPE": "FLOAT32", "DIM": dim, "DISTANCE_METRIC": distance_metric})
    client.ft(index_name).create_index([schema], definition=index_def)
    return build_success_response({"index_name": index_name, "created": True})


@search_tool(error_type="unsupported_feature")
def redis_vector_search_hash(
    client,
    query_vector: List[float],
    index_name: str = "vector_index",
    vector_field: str = "vector",
    k: int = 5,
    return_fields: Optional[List[str]] = None,
):
    """对 Redis hash 向量索引执行 KNN 搜索。"""
    vector_blob = np.array(query_vector, dtype=np.float32).tobytes()
    query = (
        Query(f"*=>[KNN {k} @{vector_field} $vec_param AS score]")
        .sort_by("score")
        .paging(0, k)
        .return_fields("id", "score", *(return_fields or []))
        .dialect(2)
    )
    results = client.ft(index_name).search(query, query_params={"vec_param": vector_blob})
    return build_success_response([doc.__dict__ for doc in results.docs])


@search_tool(error_type="unsupported_feature")
def redis_hybrid_search(
    client,
    query_vector: List[float],
    filter_expression: str = "*",
    index_name: str = "vector_index",
    vector_field: str = "vector",
    k: int = 5,
    return_fields: Optional[List[str]] = None,
):
    """执行 Redis 混合检索：过滤表达式 + KNN 向量搜索。"""
    vector_blob = np.array(query_vector, dtype=np.float32).tobytes()
    query = (
        Query(f"({filter_expression})=>[KNN {k} @{vector_field} $vec_param AS score]")
        .sort_by("score")
        .paging(0, k)
        .return_fields("id", "score", *(return_fields or []))
        .dialect(2)
    )
    results = client.ft(index_name).search(query, query_params={"vec_param": vector_blob})
    return build_success_response([doc.__dict__ for doc in results.docs])
