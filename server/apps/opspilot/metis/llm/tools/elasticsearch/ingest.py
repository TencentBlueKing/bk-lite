from apps.opspilot.metis.llm.tools.elasticsearch.connection import get_es_client
from apps.opspilot.metis.llm.tools.elasticsearch.utils import build_success_response, es_tools

es_tool = es_tools(lambda **kwargs: get_es_client(**kwargs))


@es_tool()
def es_get_pipeline(client, pipeline_id: str = None):
    """获取 Elasticsearch ingest pipeline。"""

    return build_success_response(client.ingest.get_pipeline(id=pipeline_id))


@es_tool()
def es_put_pipeline(client, pipeline_id: str, body: dict):
    """创建或更新 Elasticsearch ingest pipeline。"""

    return build_success_response(client.ingest.put_pipeline(id=pipeline_id, body=body), pipeline_id=pipeline_id)


@es_tool(confirm="delete_pipeline")
def es_delete_pipeline(client, pipeline_id: str, confirm: bool = False):
    """删除 Elasticsearch ingest pipeline，必须显式 confirm=True。"""

    return build_success_response(client.ingest.delete_pipeline(id=pipeline_id), pipeline_id=pipeline_id)


@es_tool()
def es_simulate_pipeline(client, body: dict, pipeline_id: str = None):
    """模拟执行 Elasticsearch ingest pipeline。"""

    return build_success_response(client.ingest.simulate(id=pipeline_id, body=body), pipeline_id=pipeline_id)
