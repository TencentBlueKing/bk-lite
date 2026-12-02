"""NodeMgmtSyncService 采集/同步链路的容错性测试。

覆盖 P0 稳定性修复：
1. 编排端任意步骤异常时，运行记录必须标记为 FAILED 并写 finished_at，
   不能永久停留在 RUNNING（否则前端把失败伪装成进行中）。
2. 单个坏节点/坏采集任务不能中断整批同步/采集。
"""
import json
from types import SimpleNamespace
from unittest import mock

import pytest
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.cmdb.constants.constants import CollectRunStatusType
from apps.cmdb.models import NodeMgmtSyncConfig, NodeMgmtSyncRun
from apps.cmdb.models.collect_model import CollectModels
from apps.cmdb.services.node_mgmt_sync_service import NodeMgmtSyncService
from apps.cmdb.views.node_mgmt_sync import NodeMgmtSyncViewSet
from apps.core.utils.web_utils import WebUtils

SERVICE = "apps.cmdb.services.node_mgmt_sync_service"


@pytest.fixture(autouse=True)
def _enable_pull_sync_for_legacy_resilience_tests(monkeypatch):
    """本文件测同步容错内部路径，需临时关闭推送联动门闩。"""
    monkeypatch.setattr(
        "apps.cmdb.services.node_mgmt_sync_service.PUSH_LINKAGE_REPLACES_PULL_SYNC",
        False,
    )


@pytest.fixture
def sync_config(db):
    config = NodeMgmtSyncConfig.objects.create(name="节点管理同步", is_builtin=True)
    NodeMgmtSyncRun.objects.create(
        task=config,
        run_type=NodeMgmtSyncRun.RUN_TYPE_SYNC,
        status=NodeMgmtSyncRun.STATUS_SUCCESS,
        started_at=timezone.now(),
        finished_at=timezone.now(),
        detail_json={"config_version": config.version},
    )
    return config


def _collect_task(region_id):
    return CollectModels.objects.create(
        name=f"task-{region_id}",
        task_type="host",
        driver_type="job",
        model_id="host",
        cycle_value_type="cycle",
        access_point=[{"id": f"ap-{region_id}"}],
        system_code=f"{NodeMgmtSyncService.SYSTEM_TASK_PREFIX}{region_id}",
        is_system=True,
    )


@pytest.mark.django_db
def test_sync_hosts_marks_run_failed_when_fetch_raises(sync_config):
    with mock.patch.object(NodeMgmtSyncService, "_fetch_non_container_nodes", side_effect=RuntimeError("fetch boom")):
        with pytest.raises(RuntimeError, match="fetch boom"):
            NodeMgmtSyncService.sync_hosts()

    run = NodeMgmtSyncRun.objects.filter(run_type=NodeMgmtSyncRun.RUN_TYPE_SYNC).latest("created_at")
    assert run.status == NodeMgmtSyncRun.STATUS_FAILED
    assert run.finished_at is not None
    assert run.error_message == "节点管理同步失败：RuntimeError"
    assert "fetch boom" not in run.error_message


def test_fetch_node_mgmt_pages_RPC异常只暴露稳定码且日志不泄露敏感详情(mocker, caplog):
    rpc = mocker.MagicMock()
    rpc.node_list.side_effect = RuntimeError("secret-node-token=raw-sensitive-value")
    mocker.patch.object(NodeMgmtSyncService, "_node_mgmt_client", return_value=rpc)

    with pytest.raises(RuntimeError) as error:
        NodeMgmtSyncService._fetch_node_mgmt_pages({})

    assert str(error.value) == "NODE_QUERY_FAILED: RuntimeError"
    assert "raw-sensitive-value" not in caplog.text
    assert "raw-sensitive-value" not in str(error.value)
    assert len(str(error.value)) <= 255


@pytest.mark.django_db
def test_sync_hosts_节点源超预算时不进入持久化(sync_config, mocker):
    rpc = mocker.MagicMock()
    rpc.cloud_region_list.return_value = [{"id": 1, "name": "华东"}]
    rpc.node_list.return_value = {
        "count": 2,
        "nodes": [
            {"id": "n-1", "ip": "10.0.0.1", "cloud_region_id": 1},
            {"id": "n-2", "ip": "10.0.0.2", "cloud_region_id": 1},
        ],
    }
    mocker.patch.object(NodeMgmtSyncService, "MAX_NODE_COUNT", 1)
    mocker.patch.object(NodeMgmtSyncService, "_node_mgmt_client", return_value=rpc)
    persist_hosts = mocker.patch.object(NodeMgmtSyncService, "_persist_hosts")

    with pytest.raises(RuntimeError, match="^NODE_COUNT_LIMIT_EXCEEDED$"):
        NodeMgmtSyncService.sync_hosts()

    persist_hosts.assert_not_called()
    run = NodeMgmtSyncRun.objects.filter(run_type=NodeMgmtSyncRun.RUN_TYPE_SYNC).latest("created_at")
    assert run.status == NodeMgmtSyncRun.STATUS_FAILED
    assert run.active_scope is None
    assert run.reason_code == "NODE_COUNT_LIMIT_EXCEEDED"
    assert run.detail_json["source_pulled"] == 2
    assert run.detail_json["source_reported"] == 2
    assert run.error_message == "节点管理同步失败：NodeMgmtSyncError"


def _page_nodes(page, page_size):
    start = (page - 1) * page_size
    return [
        {
            "id": f"n-{idx}",
            "ip": f"10.8.0.{idx}",
            "name": f"host-{idx}",
            "cloud_region_id": 1,
        }
        for idx in range(start + 1, start + 1 + page_size)
    ]


def _install_multi_page_source(mocker, *, page_size, remote_count):
    pages = []

    def node_list(payload):
        assert payload["page_size"] == page_size
        assert payload["is_container"] is False
        assert payload["skip_permission"] is True
        assert payload["legacy_callsite"] == "cmdb.node_sync"
        page = payload["page"]
        pages.append(page)
        return {"count": remote_count, "nodes": _page_nodes(page, page_size)}

    rpc = mocker.MagicMock()
    rpc.cloud_region_list.return_value = [{"id": 1, "name": "华东"}]
    rpc.node_list.side_effect = node_list
    mocker.patch.object(NodeMgmtSyncService, "NODE_MGMT_SYNC_PAGE_SIZE", page_size)
    mocker.patch.object(NodeMgmtSyncService, "_node_mgmt_client", return_value=rpc)
    return pages


def _read_sync_api(action):
    user = SimpleNamespace(
        username="operator",
        is_superuser=False,
        is_authenticated=True,
        is_active=True,
        permission={"cmdb": {"auto_collection-View"}},
        locale="zh",
        group_list=[{"id": 7}],
    )
    request = APIRequestFactory().get(f"/api/v1/cmdb/api/node_mgmt_sync/{action}/")
    force_authenticate(request, user=user)
    return NodeMgmtSyncViewSet.as_view({"get": action})(request)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("reason_code", "limit_attr", "limit_value", "remote_count", "pulled"),
    [
        ("NODE_COUNT_LIMIT_EXCEEDED", "MAX_NODE_COUNT", 5, 8, 6),
        ("NODE_PAGE_LIMIT_EXCEEDED", "MAX_NODE_PAGES", 3, 20, 6),
    ],
)
def test_sync_hosts_多页超限时停在越界页并沿接口返回已读台数(
    sync_config,
    mocker,
    reason_code,
    limit_attr,
    limit_value,
    remote_count,
    pulled,
):
    pages = _install_multi_page_source(mocker, page_size=2, remote_count=remote_count)
    mocker.patch.object(NodeMgmtSyncService, limit_attr, limit_value)
    persist_hosts = mocker.patch.object(NodeMgmtSyncService, "_persist_hosts")

    with pytest.raises(RuntimeError, match=f"^{reason_code}$"):
        NodeMgmtSyncService.sync_hosts()

    assert pages == [1, 2, 3]
    persist_hosts.assert_not_called()
    run = NodeMgmtSyncRun.objects.filter(run_type=NodeMgmtSyncRun.RUN_TYPE_SYNC).latest("created_at")
    assert run.status == NodeMgmtSyncRun.STATUS_FAILED
    assert run.reason_code == reason_code
    assert run.detail_json == {"source_pulled": pulled, "source_reported": remote_count}
    assert "10.8.0." not in json.dumps(run.detail_json)

    display = NodeMgmtSyncService.get_display_payload()
    assert display["display_source"] == NodeMgmtSyncService.DISPLAY_SOURCE_SYNC_FALLBACK
    assert display["run"]["id"] == run.id
    assert display["run"]["reason_code"] == reason_code
    assert display["detail"]["source_pulled"] == pulled
    assert display["detail"]["source_reported"] == remote_count
    assert display["run"]["detail"]["source_pulled"] == pulled
    assert display["run"]["detail"]["source_reported"] == remote_count

    latest = json.loads(_read_sync_api("latest_run").content)["data"]
    projected = json.loads(_read_sync_api("display").content)["data"]
    assert latest["reason_code"] == reason_code
    assert latest["detail"]["source_pulled"] == pulled
    assert latest["detail"]["source_reported"] == remote_count
    assert latest["error_message"] == ""
    assert projected["run"]["reason_code"] == reason_code
    assert projected["detail"]["source_pulled"] == pulled
    assert projected["detail"]["source_reported"] == remote_count
    body = json.dumps({"latest": latest, "display": projected})
    assert "10.8.0." not in body
    assert "host-" not in body


@pytest.mark.django_db
def test_sync_hosts_continues_past_single_node_failure(sync_config):
    nodes = [
        {"ip": "10.0.0.1", "cloud_region_id": 1, "organization_ids": []},
        {"ip": "10.0.0.2", "cloud_region_id": 1, "organization_ids": []},
    ]
    payloads = {
        "10.0.0.1": {"ip_addr": "10.0.0.1", "cloud": 1, "organization": [], "node_id": "n1"},
        "10.0.0.2": {"ip_addr": "10.0.0.2", "cloud": 1, "organization": [], "node_id": "n2"},
    }

    with mock.patch.object(NodeMgmtSyncService, "_fetch_non_container_nodes", return_value=nodes), mock.patch.object(
        NodeMgmtSyncService, "_group_nodes_by_region", return_value={1: nodes}
    ), mock.patch.object(NodeMgmtSyncService, "_pick_access_point", return_value={"id": "ap-1"}), mock.patch.object(
        NodeMgmtSyncService, "_normalize_org_ids", return_value=[]
    ), mock.patch.object(
        NodeMgmtSyncService, "_load_existing_host_map", return_value={}
    ), mock.patch.object(
        NodeMgmtSyncService, "_host_attr_map", return_value={}
    ), mock.patch.object(
        NodeMgmtSyncService, "_build_host_instance_payload", side_effect=lambda node, collect_task_id=0, **kwargs: payloads[node["ip"]]
    ), mock.patch.object(
        NodeMgmtSyncService, "_query_region_host_instances", return_value=[]
    ), mock.patch.object(
        NodeMgmtSyncService, "_ensure_region_collect_task", return_value=mock.MagicMock()
    ), mock.patch.object(
        NodeMgmtSyncService, "_ensure_host_node_id_attr"
    ), mock.patch.object(
        NodeMgmtSyncService, "_backfill_node_cmdb_id"
    ), mock.patch(
        f"{SERVICE}.InstanceManage.instance_create", side_effect=[RuntimeError("node boom"), {"_id": "h2"}]
    ):
        result = NodeMgmtSyncService.sync_hosts()

    run = NodeMgmtSyncRun.objects.filter(run_type=NodeMgmtSyncRun.RUN_TYPE_SYNC).latest("created_at")
    # 整批没有被单点异常中断：第二个节点仍然成功落库
    assert run.status == NodeMgmtSyncRun.STATUS_PARTIAL_SUCCESS
    assert run.finished_at is not None
    assert run.summary_json["add"] == 1
    assert run.summary_json["add_error"] == 1
    assert result["status"] == NodeMgmtSyncRun.STATUS_PARTIAL_SUCCESS


@pytest.mark.django_db
def test_collect_hosts_marks_run_failed_when_listing_raises(sync_config):
    with mock.patch.object(
        NodeMgmtSyncService, "_fetch_non_container_nodes", return_value=[{"ip": "10.0.0.1", "cloud_region_id": 1}]
    ), mock.patch.object(NodeMgmtSyncService, "_load_existing_host_map", return_value={}), mock.patch.object(
        NodeMgmtSyncService, "_refresh_region_collect_tasks_from_source", return_value=False
    ), mock.patch.object(
        NodeMgmtSyncService, "_list_region_collect_tasks", side_effect=RuntimeError("list boom")
    ):
        with pytest.raises(RuntimeError, match="list boom"):
            NodeMgmtSyncService.collect_hosts()

    run = NodeMgmtSyncRun.objects.filter(run_type=NodeMgmtSyncRun.RUN_TYPE_COLLECT).latest("created_at")
    assert run.status == NodeMgmtSyncRun.STATUS_FAILED
    assert run.finished_at is not None
    assert run.error_message == "节点管理采集失败：RuntimeError"
    assert "list boom" not in run.error_message


@pytest.mark.django_db
def test_collect_hosts_continues_past_single_task_failure(sync_config):
    task_bad = _collect_task(1)
    task_ok = _collect_task(2)

    def accept(task, operator):
        task.task_id = "execution-ok"
        task.exec_status = CollectRunStatusType.RUNNING
        task.save(update_fields=["task_id", "exec_status", "updated_at"])
        return WebUtils.response_success({"id": task.pk, "execution_id": "execution-ok"})

    with mock.patch.object(
        NodeMgmtSyncService, "_fetch_non_container_nodes", return_value=[{"ip": "10.0.0.1", "cloud_region_id": 1}]
    ), mock.patch.object(NodeMgmtSyncService, "_load_existing_host_map", return_value={}), mock.patch.object(
        NodeMgmtSyncService, "_refresh_region_collect_tasks_from_source", return_value=False
    ), mock.patch.object(
        NodeMgmtSyncService, "_list_region_collect_tasks", return_value=[task_bad, task_ok]
    ), mock.patch.object(
        NodeMgmtSyncService, "_execute_collect_task", side_effect=[RuntimeError("exec boom"), accept(task_ok, "system")]
    ):
        NodeMgmtSyncService.collect_hosts()

    run = NodeMgmtSyncRun.objects.filter(run_type=NodeMgmtSyncRun.RUN_TYPE_COLLECT).latest("created_at")
    assert run.status == NodeMgmtSyncRun.STATUS_SUBMITTED
    assert run.finished_at is None
    # 坏任务不阻断好任务
    executed_ids = [item["task_id"] for item in run.detail_json.get("executed", [])]
    failed_ids = [item["task_id"] for item in run.detail_json.get("failed", [])]
    assert executed_ids == [task_ok.id]
    assert failed_ids == [task_bad.id]
    assert run.region_states.get(collect_task=task_bad).status == "blocked"
    assert run.region_states.get(collect_task=task_ok).status == "submitted"
