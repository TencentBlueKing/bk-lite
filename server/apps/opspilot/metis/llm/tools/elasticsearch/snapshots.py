from apps.opspilot.metis.llm.tools.elasticsearch.connection import get_es_client
from apps.opspilot.metis.llm.tools.elasticsearch.utils import build_success_response, es_tools

es_tool = es_tools(lambda **kwargs: get_es_client(**kwargs))


@es_tool()
def es_get_snapshot_repositories(client):
    """获取 Elasticsearch snapshot repositories。"""

    return build_success_response(client.snapshot.get_repository())


@es_tool()
def es_create_snapshot_repository(client, repository: str, body: dict):
    """创建 Elasticsearch snapshot repository。"""

    return build_success_response(client.snapshot.create_repository(repository=repository, body=body), repository=repository)


@es_tool()
def es_get_snapshots(client, repository: str, snapshot: str = "*"):
    """获取 Elasticsearch snapshots 列表。"""

    return build_success_response(client.snapshot.get(repository=repository, snapshot=snapshot), repository=repository)


@es_tool()
def es_create_snapshot(client, repository: str, snapshot: str, body: dict = None):
    """创建 Elasticsearch snapshot。"""

    return build_success_response(
        client.snapshot.create(repository=repository, snapshot=snapshot, body=body or {}), repository=repository, snapshot=snapshot
    )


@es_tool(confirm="restore_snapshot")
def es_restore_snapshot(
    client,
    repository: str,
    snapshot: str,
    body: dict = None,
    confirm: bool = False,
):
    """恢复 Elasticsearch snapshot，必须显式 confirm=True。"""

    return build_success_response(
        client.snapshot.restore(repository=repository, snapshot=snapshot, body=body or {}), repository=repository, snapshot=snapshot
    )
