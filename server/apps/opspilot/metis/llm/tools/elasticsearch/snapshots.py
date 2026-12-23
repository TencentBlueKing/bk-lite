from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.opspilot.metis.llm.tools.elasticsearch.connection import get_es_client
from apps.opspilot.metis.llm.tools.elasticsearch.utils import build_success_response, require_confirm, run_es


@tool()
def es_get_snapshot_repositories(config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """获取 Elasticsearch snapshot repositories。"""

    return run_es(config, instance_name, instance_id, get_es_client, lambda client: build_success_response(client.snapshot.get_repository()))


@tool()
def es_create_snapshot_repository(repository: str, body: dict, config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """创建 Elasticsearch snapshot repository。"""

    def _operation(client):
        return build_success_response(client.snapshot.create_repository(repository=repository, body=body), repository=repository)

    return run_es(config, instance_name, instance_id, get_es_client, _operation)


@tool()
def es_get_snapshots(repository: str, snapshot: str = "*", config: RunnableConfig = None, instance_name: str = None, instance_id: str = None):
    """获取 Elasticsearch snapshots 列表。"""

    def _operation(client):
        return build_success_response(client.snapshot.get(repository=repository, snapshot=snapshot), repository=repository)

    return run_es(config, instance_name, instance_id, get_es_client, _operation)


@tool()
def es_create_snapshot(
    repository: str, snapshot: str, body: dict = None, config: RunnableConfig = None, instance_name: str = None, instance_id: str = None
):
    """创建 Elasticsearch snapshot。"""

    def _operation(client):
        return build_success_response(
            client.snapshot.create(repository=repository, snapshot=snapshot, body=body or {}), repository=repository, snapshot=snapshot
        )

    return run_es(config, instance_name, instance_id, get_es_client, _operation)


@tool()
def es_restore_snapshot(
    repository: str,
    snapshot: str,
    body: dict = None,
    confirm: bool = False,
    config: RunnableConfig = None,
    instance_name: str = None,
    instance_id: str = None,
):
    """恢复 Elasticsearch snapshot，必须显式 confirm=True。"""
    confirm_error = require_confirm(confirm, "restore_snapshot")
    if confirm_error:
        return confirm_error

    def _operation(client):
        return build_success_response(
            client.snapshot.restore(repository=repository, snapshot=snapshot, body=body or {}), repository=repository, snapshot=snapshot
        )

    return run_es(config, instance_name, instance_id, get_es_client, _operation)
