"""NodeService 真实行为测试：节点列表过滤、批量绑定/操作、默认配置创建、查询辅助。

仅 mock celery.apply_async、SystemMgmt RPC、Sidecar.get_cloud_region_envconfig 边界。
断言真实 DB 副作用与返回值。
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from django.utils import timezone as dj_timezone

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.node_mgmt.constants.controller import ControllerConstants
from apps.node_mgmt.models import Collector, Node
from apps.node_mgmt.models.action import CollectorActionTask, CollectorActionTaskNode
from apps.node_mgmt.models.cloud_region import CloudRegion
from apps.node_mgmt.models.sidecar import Action, ChildConfig, CollectorConfiguration, CollectorDispatchHold, NodeOrganization
from apps.node_mgmt.services.node import NodeService


@pytest.fixture
def setup(db):
    region = CloudRegion.objects.create(name="cr-node-svc")
    collector = Collector.objects.create(
        id="col-svc",
        name="Telegraf",
        service_type="svc",
        node_operating_system="linux",
        executable_path="/bin/telegraf",
        execute_parameters="-c",
    )
    node = Node.objects.create(
        id="node-svc-1",
        name="alpha",
        ip="10.1.1.1",
        operating_system="linux",
        collector_configuration_directory="/etc",
        cloud_region=region,
    )
    return region, collector, node


# --------------------------------------------------------------------------- #
# get_node_list
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
def test_get_node_list_fail_closed_without_permission_or_org(setup):
    result = NodeService.get_node_list(
        organization_ids=[],
        cloud_region_id=None,
        name=None,
        ip=None,
        os=None,
        page=1,
        page_size=10,
        is_active=None,
        is_manual=None,
        is_container=None,
    )
    assert result["count"] == 0
    assert result["nodes"] == []


@pytest.mark.django_db
def test_get_node_list_skip_permission_returns_nodes(setup):
    region, collector, node = setup
    result = NodeService.get_node_list(
        organization_ids=[],
        cloud_region_id=None,
        name=None,
        ip=None,
        os=None,
        page=1,
        page_size=10,
        is_active=None,
        is_manual=None,
        is_container=None,
        skip_permission=True,
    )
    assert result["count"] == 1
    assert result["nodes"][0]["id"] == node.id


@pytest.mark.django_db
def test_get_node_list_filters_by_name_ip_os(setup):
    region, collector, node = setup
    Node.objects.create(
        id="node-svc-2",
        name="beta",
        ip="192.168.0.9",
        operating_system="windows",
        collector_configuration_directory="/etc",
        cloud_region=region,
    )
    result = NodeService.get_node_list(
        organization_ids=[],
        cloud_region_id=None,
        name="alph",
        ip="10.1",
        os="linux",
        page=1,
        page_size=10,
        is_active=None,
        is_manual=None,
        is_container=None,
        skip_permission=True,
    )
    assert result["count"] == 1
    assert result["nodes"][0]["name"] == "alpha"


@pytest.mark.django_db
def test_get_nodes_by_ips_returns_exact_minimal_nodes_in_organization(setup):
    region, _collector, node = setup
    NodeOrganization.objects.create(node=node, organization=42)
    similarly_named = Node.objects.create(
        id="node-svc-similar",
        name="similar",
        ip="10.1.1.10",
        operating_system="linux",
        collector_configuration_directory="/etc",
        cloud_region=region,
    )
    NodeOrganization.objects.create(node=similarly_named, organization=42)
    other_organization = Node.objects.create(
        id="node-svc-other-org",
        name="other-org",
        ip="10.1.1.2",
        operating_system="windows",
        collector_configuration_directory="C:/collector",
        cloud_region=region,
    )
    NodeOrganization.objects.create(node=other_organization, organization=7)

    result = NodeService.get_nodes_by_ips(
        ["10.1.1.1", "10.1.1.2", "10.1.1.1"],
        organization_ids=[42],
        cloud_region_id=region.id,
    )

    assert result == {
        "nodes": [
            {
                "id": node.id,
                "ip": "10.1.1.1",
                "operating_system": "linux",
                "nats_executor_online": False,
            }
        ]
    }


def test_nats_executor_online_reads_running_collector():
    assert NodeService._nats_executor_online({"collectors": [{"collector_id": "natsexecutor_windows", "status": 0}]})
    assert NodeService._nats_executor_online({"collectors": [{"collector_id": "natsexecutor_linux", "status": 2}]}) is False
    assert NodeService._nats_executor_online({"collectors": [{"collector_id": "telegraf_linux", "status": 0}]}) is False
    assert NodeService._nats_executor_online({}) is False


@pytest.mark.django_db
def test_get_nodes_by_ips_reports_running_nats_executor(setup):
    region, _collector, node = setup
    node.status = {
        "collectors": [
            {"collector_id": "natsexecutor_linux", "status": 0, "message": "Running"},
            {"collector_id": "telegraf_linux", "status": 2},
        ]
    }
    node.save(update_fields=["status"])

    result = NodeService.get_nodes_by_ips(["10.1.1.1"], skip_permission=True)

    assert result["nodes"][0]["nats_executor_online"] is True


@pytest.mark.django_db
@pytest.mark.parametrize("ips", ["10.1.1.1", ["not-an-ip"], [None]])
def test_get_nodes_by_ips_rejects_invalid_input(ips):
    with pytest.raises(BaseAppException):
        NodeService.get_nodes_by_ips(ips, skip_permission=True)


@pytest.mark.django_db
def test_get_nodes_by_ips_rejects_oversized_batch(monkeypatch):
    monkeypatch.setattr(NodeService, "NODE_LIST_PAGE_SIZE_MAX", 2)

    with pytest.raises(BaseAppException, match="单次最多查询 2 个 IP"):
        NodeService.get_nodes_by_ips(
            ["10.0.0.1", "10.0.0.2", "10.0.0.3"],
            skip_permission=True,
        )


@pytest.mark.django_db
def test_get_nodes_by_ips_does_not_accept_truthy_skip_permission(setup):
    result = NodeService.get_nodes_by_ips(
        ["10.1.1.1"],
        skip_permission="true",
    )

    assert result == {"nodes": []}


def test_get_nodes_by_ips_nats_handler_forwards_bounded_query(monkeypatch):
    from apps.node_mgmt.nats import node as node_nats

    captured = {}

    def query(ips, **context):
        captured.update(ips=ips, context=context)
        return {"nodes": []}

    monkeypatch.setattr(NodeService, "get_nodes_by_ips", query)
    monkeypatch.setattr(node_nats, "_collect_task_organization_ids", lambda _task_id: [42])

    result = node_nats.get_nodes_by_ips(
        {
            "ips": ["10.0.0.1"],
            "collect_task_id": 91,
            "cloud_region_id": 7,
        }
    )

    assert result == {"nodes": []}
    assert captured == {
        "ips": ["10.0.0.1"],
        "context": {
            "organization_ids": [42],
            "cloud_region_id": 7,
        },
    }


def test_get_nodes_by_ips_nats_handler_rejects_non_object_query():
    from apps.node_mgmt.nats import node as node_nats

    with pytest.raises(BaseAppException, match="query_data 必须是对象"):
        node_nats.get_nodes_by_ips(["10.0.0.1"])


@pytest.mark.parametrize(
    "query",
    [
        {"ips": ["10.0.0.1"]},
        {"ips": ["10.0.0.1"], "collect_task_id": 91, "organization_ids": [42]},
        {"ips": ["10.0.0.1"], "collect_task_id": 91, "skip_permission": True},
        {"ips": ["10.0.0.1"], "collect_task_id": 91, "permission_data": {}},
        {"ips": ["10.0.0.1"], "collect_task_id": 91, "unexpected": True},
    ],
)
def test_get_nodes_by_ips_nats_handler_rejects_unscoped_or_privileged_query(query):
    from apps.node_mgmt.nats import node as node_nats

    with pytest.raises(BaseAppException):
        node_nats.get_nodes_by_ips(query)


def test_get_nodes_by_ips_nats_handler_rejects_unknown_collect_task(monkeypatch):
    from apps.node_mgmt.nats import node as node_nats

    def reject(_task_id):
        raise BaseAppException("Job 采集任务不存在")

    monkeypatch.setattr(node_nats, "_collect_task_organization_ids", reject)
    with pytest.raises(BaseAppException, match="Job 采集任务不存在"):
        node_nats.get_nodes_by_ips({"ips": ["10.0.0.1"], "collect_task_id": 999999})


def test_get_nodes_by_ips_nats_handler_rejects_oversized_input(monkeypatch):
    from apps.node_mgmt.nats import node as node_nats

    monkeypatch.setattr(NodeService, "NODE_LIST_PAGE_SIZE_MAX", 2)

    with pytest.raises(BaseAppException, match="单次必须查询 1 到 2 个 IP"):
        node_nats.get_nodes_by_ips(
            {
                "ips": ["10.0.0.1"] * 3,
                "collect_task_id": 91,
            }
        )


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("driver_type", "team", "error"),
    [
        ("job", [42], None),
        ("protocol", [42], "Job 采集任务不存在"),
        ("job", [], "Job 采集任务缺少组织范围"),
    ],
)
def test_collect_task_organization_scope_comes_from_trusted_task_record(driver_type, team, error):
    from apps.cmdb.models import CollectModels
    from apps.node_mgmt.nats import node as node_nats

    task = CollectModels.objects.create(
        name=f"node-info-scope-{driver_type}-{len(team)}",
        task_type="host",
        driver_type=driver_type,
        model_id="host",
        cycle_value_type="",
        team=team,
    )

    if error:
        with pytest.raises(BaseAppException, match=error):
            node_nats._collect_task_organization_ids(task.id)
    else:
        assert node_nats._collect_task_organization_ids(task.id) == [42]


@pytest.mark.django_db
def test_job_scope_prefers_collection_over_same_id_scan_and_never_falls_back_for_empty_team():
    from apps.cmdb.models import CollectModels
    from apps.cmdb.models.scan_model import ScanExecution, ScanTask
    from apps.node_mgmt.nats.node import _collect_task_organization_ids

    task = CollectModels.objects.create(name="job-scope", task_type="host", driver_type="job", model_id="host", cycle_value_type="", team=[42])
    scan = ScanTask.objects.create(name="scan-scope", team=[99])
    ScanExecution.objects.create(pk=task.pk, task=scan)

    assert _collect_task_organization_ids(str(task.pk)) == [42]
    CollectModels.objects.filter(pk=task.pk).update(team=[])
    with pytest.raises(BaseAppException, match="Job 采集任务缺少组织范围"):
        _collect_task_organization_ids(task.pk)
    CollectModels.objects.filter(pk=task.pk).update(driver_type="protocol")
    assert _collect_task_organization_ids(task.pk) == [99]


@pytest.mark.django_db
def test_get_nodes_by_ips_rejects_raw_oversized_input_before_deduplication(monkeypatch):
    monkeypatch.setattr(NodeService, "NODE_LIST_PAGE_SIZE_MAX", 2)

    with pytest.raises(BaseAppException, match="单次最多查询 2 个 IP"):
        NodeService.get_nodes_by_ips(["10.0.0.1"] * 3, skip_permission=True)


@pytest.mark.django_db
def test_get_nodes_with_child_config_returns_only_matching_assignments(setup):
    region, collector, node = setup
    other_node = Node.objects.create(
        id="node-svc-2",
        name="beta",
        ip="10.1.1.2",
        operating_system="linux",
        collector_configuration_directory="/etc",
        cloud_region=region,
    )
    host_config = CollectorConfiguration.objects.create(
        name="cfg-host",
        collector=collector,
        cloud_region=region,
    )
    host_config.nodes.add(node)
    ChildConfig.objects.create(
        id="child-host-cpu",
        collect_type="host",
        config_type="cpu",
        content="[[inputs.cpu]]",
        collector_config=host_config,
    )
    ChildConfig.objects.create(
        id="child-host-mem",
        collect_type="host",
        config_type="mem",
        content="[[inputs.mem]]",
        collector_config=host_config,
    )

    configured_node_ids = NodeService.get_nodes_with_child_config(
        [node.id, other_node.id],
        collector="Telegraf",
        collect_type="host",
    )
    assignments = NodeService.get_child_config_assignments(
        [node.id, other_node.id],
        collector="Telegraf",
        collect_type="host",
    )

    assert configured_node_ids == [node.id]
    assert assignments == [
        {"id": "child-host-cpu", "node_id": node.id},
        {"id": "child-host-mem", "node_id": node.id},
    ]


@pytest.mark.django_db
def test_get_nodes_with_child_config_rejects_oversized_batches():
    node_ids = [f"node-{index}" for index in range(NodeService.NODE_LIST_PAGE_SIZE_MAX + 1)]

    with pytest.raises(BaseAppException, match="单次最多查询"):
        NodeService.get_nodes_with_child_config(
            node_ids,
            collector="Telegraf",
            collect_type="host",
        )


@pytest.mark.django_db
def test_get_child_config_assignments_rejects_invalid_collector():
    with pytest.raises(BaseAppException, match="collector 非法"):
        NodeService.get_child_config_assignments(["node-1"], "", "host")


@pytest.mark.django_db
def test_get_node_list_page_size_all(setup):
    result = NodeService.get_node_list(
        organization_ids=[],
        cloud_region_id=None,
        name=None,
        ip=None,
        os=None,
        page=1,
        page_size=-1,
        is_active=None,
        is_manual=None,
        is_container=None,
        skip_permission=True,
    )
    assert result["count"] == 1


@pytest.mark.django_db
def test_get_node_list_page_size_all_is_capped(setup, monkeypatch):
    region, collector, node = setup
    Node.objects.create(
        id="node-svc-2",
        name="beta",
        ip="10.1.1.2",
        operating_system="linux",
        collector_configuration_directory="/etc",
        cloud_region=region,
    )
    Node.objects.create(
        id="node-svc-3",
        name="gamma",
        ip="10.1.1.3",
        operating_system="linux",
        collector_configuration_directory="/etc",
        cloud_region=region,
    )
    monkeypatch.setattr(NodeService, "NODE_LIST_PAGE_SIZE_MAX", 2)

    result = NodeService.get_node_list(
        organization_ids=[],
        cloud_region_id=None,
        name=None,
        ip=None,
        os=None,
        page=1,
        page_size=-1,
        is_active=None,
        is_manual=None,
        is_container=None,
        skip_permission=True,
    )

    assert result["count"] == 3
    assert len(result["nodes"]) == 2
    assert [item["id"] for item in result["nodes"]] == ["node-svc-1", "node-svc-2"]

    page_two = NodeService.get_node_list(
        organization_ids=[],
        cloud_region_id=None,
        name=None,
        ip=None,
        os=None,
        page=2,
        page_size=-1,
        is_active=None,
        is_manual=None,
        is_container=None,
        skip_permission=True,
    )
    assert [item["id"] for item in page_two["nodes"]] == ["node-svc-3"]


@pytest.mark.django_db
def test_get_node_list_page_size_above_limit_is_capped(setup, monkeypatch):
    region, collector, node = setup
    Node.objects.create(
        id="node-svc-2",
        name="beta",
        ip="10.1.1.2",
        operating_system="linux",
        collector_configuration_directory="/etc",
        cloud_region=region,
    )
    Node.objects.create(
        id="node-svc-3",
        name="gamma",
        ip="10.1.1.3",
        operating_system="linux",
        collector_configuration_directory="/etc",
        cloud_region=region,
    )
    monkeypatch.setattr(NodeService, "NODE_LIST_PAGE_SIZE_MAX", 2)

    result = NodeService.get_node_list(
        organization_ids=[],
        cloud_region_id=None,
        name=None,
        ip=None,
        os=None,
        page=1,
        page_size=999,
        is_active=None,
        is_manual=None,
        is_container=None,
        skip_permission=True,
    )

    assert result["count"] == 3
    assert len(result["nodes"]) == 2


@pytest.mark.django_db
def test_get_node_list_is_container_and_is_manual_filters(setup):
    region, collector, node = setup
    Node.objects.create(
        id="node-container",
        name="cont",
        ip="10.1.1.2",
        operating_system="linux",
        collector_configuration_directory="/etc",
        cloud_region=region,
        node_type=ControllerConstants.NODE_TYPE_CONTAINER,
        install_method=ControllerConstants.MANUAL,
    )
    container_only = NodeService.get_node_list(
        organization_ids=[],
        cloud_region_id=None,
        name=None,
        ip=None,
        os=None,
        page=1,
        page_size=10,
        is_active=None,
        is_manual=None,
        is_container=True,
        skip_permission=True,
    )
    assert container_only["count"] == 1
    manual_only = NodeService.get_node_list(
        organization_ids=[],
        cloud_region_id=None,
        name=None,
        ip=None,
        os=None,
        page=1,
        page_size=10,
        is_active=None,
        is_manual=True,
        is_container=None,
        skip_permission=True,
    )
    assert manual_only["count"] == 1


@pytest.mark.django_db
def test_get_node_list_is_active_filter(setup):
    region, collector, node = setup
    # 把 updated_at 设到 2 分钟前 -> is_active False
    old = dj_timezone.now() - timedelta(minutes=2)
    Node.objects.filter(id=node.id).update(updated_at=old)
    inactive = NodeService.get_node_list(
        organization_ids=[],
        cloud_region_id=None,
        name=None,
        ip=None,
        os=None,
        page=1,
        page_size=10,
        is_active=False,
        is_manual=None,
        is_container=None,
        skip_permission=True,
    )
    assert inactive["count"] == 1
    active = NodeService.get_node_list(
        organization_ids=[],
        cloud_region_id=None,
        name=None,
        ip=None,
        os=None,
        page=1,
        page_size=10,
        is_active=True,
        is_manual=None,
        is_container=None,
        skip_permission=True,
    )
    assert active["count"] == 0


# --------------------------------------------------------------------------- #
# batch_binding_node_configuration
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
def test_batch_binding_node_configuration_success(setup):
    region, collector, node = setup
    config = CollectorConfiguration.objects.create(name="cfg-bind", collector=collector, cloud_region=region)
    ok, msg = NodeService.batch_binding_node_configuration([node.id], config.id)
    assert ok is True
    assert config.nodes.filter(id=node.id).exists()


@pytest.mark.django_db
def test_batch_binding_node_configuration_not_found(setup):
    ok, msg = NodeService.batch_binding_node_configuration(["x"], "no-config")
    assert ok is False
    assert "不存在" in msg


@pytest.mark.django_db
def test_batch_binding_overrides_existing_config(setup):
    region, collector, node = setup
    old_config = CollectorConfiguration.objects.create(name="cfg-old", collector=collector, cloud_region=region)
    old_config.nodes.add(node)
    new_config = CollectorConfiguration.objects.create(name="cfg-new", collector=collector, cloud_region=region)
    ok, _ = NodeService.batch_binding_node_configuration([node.id], new_config.id)
    assert ok is True
    assert not old_config.nodes.filter(id=node.id).exists()
    assert new_config.nodes.filter(id=node.id).exists()


# --------------------------------------------------------------------------- #
# batch_operate_node_collector
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
def test_batch_operate_no_nodes_raises():
    with pytest.raises(BaseAppException) as exc:
        NodeService.batch_operate_node_collector(["nope"], "col", "start")
    assert "No valid nodes" in str(exc.value)


@pytest.mark.django_db
def test_batch_operate_stop_creates_task_and_actions(setup):
    region, collector, node = setup
    node.status = {"collectors": [{"collector_id": collector.id, "status": 0}]}
    node.save(update_fields=["status"])
    with patch("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async") as apply_mock:
        task_id = NodeService.batch_operate_node_collector([node.id], collector.id, "stop", created_by="tester")
    apply_mock.assert_called_once()
    task = CollectorActionTask.objects.get(id=task_id)
    assert task.action == "stop"
    assert task.total_count == 1
    # action 记录写入
    action = Action.objects.get(node=node)
    assert action.action[0]["collector_id"] == collector.id
    assert action.action[0]["properties"] == {"stop": True}
    # task_node 进入 running
    tn = CollectorActionTaskNode.objects.get(task=task, node=node)
    assert tn.status == "running"
    assert tn.result["overall_status"] == "running"
    assert not CollectorDispatchHold.objects.filter(node=node, collector=collector).exists()


@pytest.mark.django_db
def test_batch_operate_start_component_creates_default_config(setup):
    region, collector, node = setup
    node.status = {"collectors": [{"collector_id": collector.id, "status": 3}]}
    node.save(update_fields=["status"])
    collector.default_config = {"nats": "key = value"}
    collector.save()
    with patch("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async"), patch(
        "apps.node_mgmt.services.node.Sidecar.get_cloud_region_envconfig",
        return_value={"SIDECAR_INPUT_MODE": "nats"},
    ):
        NodeService.batch_operate_node_collector([node.id], collector.id, "start")
    assert not CollectorConfiguration.objects.filter(collector=collector, nodes=node).exists()
    with patch("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async"), patch(
        "apps.node_mgmt.services.node.Sidecar.get_cloud_region_envconfig",
        return_value={"SIDECAR_INPUT_MODE": "nats"},
    ):
        NodeService.batch_operate_node_collector([node.id], collector.id, "start_component")
    assert CollectorConfiguration.objects.filter(collector=collector, nodes=node).exists()


# --------------------------------------------------------------------------- #
# _create_collector_default_config
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
def test_create_default_config_no_default_config_skips(setup):
    region, collector, node = setup
    # collector.default_config 为空 -> 直接返回，不创建
    NodeService._create_collector_default_config(node, collector)
    assert not CollectorConfiguration.objects.filter(collector=collector).exists()


@pytest.mark.django_db
def test_create_default_config_no_template_for_mode_skips(setup):
    region, collector, node = setup
    collector.default_config = {"other_mode": "x"}
    collector.save()
    with patch(
        "apps.node_mgmt.services.node.Sidecar.get_cloud_region_envconfig",
        return_value={"SIDECAR_INPUT_MODE": "nats"},
    ):
        NodeService._create_collector_default_config(node, collector)
    assert not CollectorConfiguration.objects.filter(collector=collector).exists()


@pytest.mark.django_db
def test_create_default_config_renders_template(setup):
    region, collector, node = setup
    collector.default_config = {"nats": "url = {{ SERVER }}"}
    collector.save()
    with patch(
        "apps.node_mgmt.services.node.Sidecar.get_cloud_region_envconfig",
        return_value={"SIDECAR_INPUT_MODE": "nats", "SERVER": "host.local"},
    ):
        NodeService._create_collector_default_config(node, collector)
    cfg = CollectorConfiguration.objects.get(collector=collector)
    assert "host.local" in cfg.config_template
    assert cfg.is_pre is True


@pytest.mark.django_db
def test_create_default_config_container_appends_add_config(setup):
    region, collector, node = setup
    node.node_type = ControllerConstants.NODE_TYPE_CONTAINER
    node.save()
    collector.default_config = {"nats": "base", "add_config": "extra-line"}
    collector.save()
    with patch(
        "apps.node_mgmt.services.node.Sidecar.get_cloud_region_envconfig",
        return_value={"SIDECAR_INPUT_MODE": "nats"},
    ):
        NodeService._create_collector_default_config(node, collector)
    cfg = CollectorConfiguration.objects.get(collector=collector)
    assert "extra-line" in cfg.config_template


# --------------------------------------------------------------------------- #
# get_authorized_nodes_by_ids / get_node_names_by_ids / get_nodes_by_ids
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
def test_create_default_config_render_failure_raises_base_exception(setup):
    region, collector, node = setup
    collector.default_config = {"nats": "{% invalid jinja %}"}
    collector.save()
    with patch(
        "apps.node_mgmt.services.node.Sidecar.get_cloud_region_envconfig",
        return_value={"SIDECAR_INPUT_MODE": "nats"},
    ):
        with pytest.raises(BaseAppException):
            NodeService._create_collector_default_config(node, collector)


@pytest.mark.django_db
def test_get_authorized_nodes_empty_ids_returns_empty():
    assert NodeService.get_authorized_nodes_by_ids([]) == []
    assert NodeService.get_authorized_nodes_by_ids([None, ""]) == []


@pytest.mark.django_db
def test_get_authorized_nodes_no_permission_fails_closed(setup):
    region, collector, node = setup
    NodeOrganization.objects.create(node=node, organization=7)
    result = NodeService.get_authorized_nodes_by_ids([node.id])
    assert result == []


@pytest.mark.django_db
@pytest.mark.parametrize("authorized_teams,expected_count", [([1], 0), ([2], 0), ([1, 2], 1)])
def test_node_lookups_enforce_team_scope_even_with_instance_grant_and_skip_permission(setup, mocker, authorized_teams, expected_count):
    _, _, node = setup
    NodeOrganization.objects.create(node=node, organization=2)
    mocker.patch(
        "apps.node_mgmt.services.node.SystemMgmt.get_authorized_groups_scoped",
        return_value={"result": True, "data": authorized_teams},
    )
    mocker.patch("apps.node_mgmt.services.node.get_node_data_permission", return_value={"instance": [{"id": node.id}]})
    permission = {"username": "alice", "domain": "example.com", "current_team": 1, "include_children": True}
    options = {"organization_ids": [2], "permission_data": permission, "skip_permission": True}
    listed = NodeService.get_node_list(
        cloud_region_id=None, name=None, ip=None, os=None, page=1, page_size=10, is_active=None, is_manual=None, is_container=None, **options
    )
    assert listed["count"] == expected_count
    assert len(NodeService.get_nodes_by_ips([node.ip], **options)["nodes"]) == expected_count
    assert len(NodeService.get_authorized_nodes_by_ids([node.id], permission)) == expected_count


@pytest.mark.django_db
def test_get_node_names_by_ids(setup):
    region, collector, node = setup
    result = NodeService.get_node_names_by_ids([node.id, None])
    assert result == [{"id": node.id, "name": "alpha"}]


@pytest.mark.django_db
def test_get_node_names_by_ids_empty():
    assert NodeService.get_node_names_by_ids([]) == []


@pytest.mark.django_db
def test_get_nodes_by_ids_returns_full_info(setup):
    region, collector, node = setup
    NodeOrganization.objects.create(node=node, organization=3)
    result = NodeService.get_nodes_by_ids([node.id])
    assert len(result) == 1
    item = result[0]
    assert item["name"] == "alpha"
    assert item["ip"] == "10.1.1.1"
    assert item["cloud_region_name"] == "cr-node-svc"
    assert item["operating_system"] == "linux"
    assert 3 in item["organization_ids"]


@pytest.mark.django_db
def test_get_nodes_by_ids_empty():
    assert NodeService.get_nodes_by_ids([]) == []


# --------------------------------------------------------------------------- #
# process_node_data
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
def test_process_node_data_marks_active_and_collector_names(setup):
    region, collector, node = setup
    config = CollectorConfiguration.objects.create(name="cfg-process", collector=collector, cloud_region=region)
    config.nodes.add(node)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S%z")
    node_data = [
        {
            "id": node.id,
            "name": node.name,
            "updated_at": now_iso,
            "status": {"collectors": [{"collector_id": collector.id, "configuration_id": config.id, "status": 0}]},
        }
    ]
    result = NodeService.process_node_data(node_data)
    assert result[0]["active"] is True
    coll = result[0]["status"]["collectors"][0]
    assert coll["collector_name"] == "Telegraf"
    assert coll["configuration_id"] == config.id
    assert coll["configuration_name"] == "cfg-process"


@pytest.mark.django_db
def test_process_node_data_allows_missing_configuration_id(setup):
    """sidecar 心跳里的 collectors 常只有运行态字段，不一定带 configuration_id。"""
    region, collector, node = setup
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S%z")
    node_data = [
        {
            "id": node.id,
            "name": node.name,
            "updated_at": now_iso,
            "status": {
                "collectors": [
                    {
                        "status": 0,
                        "message": "Running",
                        "collector_id": collector.id,
                        "verbose_message": "",
                    }
                ]
            },
        }
    ]
    result = NodeService.process_node_data(node_data)
    coll = result[0]["status"]["collectors"][0]
    assert coll["collector_name"] == "Telegraf"
    assert coll["configuration_name"] is None


@pytest.mark.django_db
def test_process_node_data_fills_configuration_from_assignment_when_status_omits_id(setup):
    """配置绑定以服务端 assignment 为准，不依赖 sidecar status 是否上报 configuration_id。"""
    region, collector, node = setup
    config = CollectorConfiguration.objects.create(name="cfg-bound", collector=collector, cloud_region=region)
    config.nodes.add(node)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S%z")
    node_data = [
        {
            "id": node.id,
            "name": node.name,
            "updated_at": now_iso,
            "status": {
                "collectors": [
                    {
                        "status": 0,
                        "message": "Running",
                        "collector_id": collector.id,
                        "verbose_message": "",
                    }
                ]
            },
        }
    ]
    result = NodeService.process_node_data(node_data)
    coll = result[0]["status"]["collectors"][0]
    assert coll["configuration_id"] == config.id
    assert coll["configuration_name"] == "cfg-bound"


@pytest.mark.django_db
def test_process_node_data_supports_list_configuration_id(setup):
    region, collector, node = setup
    config = CollectorConfiguration.objects.create(name="cfg-list", collector=collector, cloud_region=region)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S%z")
    node_data = [
        {
            "id": node.id,
            "name": node.name,
            "updated_at": now_iso,
            "status": {"collectors": [{"collector_id": collector.id, "configuration_id": [config.id], "status": 0}]},
        }
    ]
    result = NodeService.process_node_data(node_data)
    coll = result[0]["status"]["collectors"][0]
    assert coll["configuration_name"] == "cfg-list"


@pytest.mark.django_db
def test_process_node_data_inactive_when_old(setup):
    region, collector, node = setup
    old_iso = (datetime.now(timezone.utc) - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S%z")
    node_data = [{"id": node.id, "name": node.name, "updated_at": old_iso, "status": {}}]
    result = NodeService.process_node_data(node_data)
    assert result[0]["active"] is False


@pytest.mark.django_db
def test_process_node_data_includes_install_status(setup):
    region, collector, node = setup
    from apps.node_mgmt.models.installer import NodeCollectorInstallStatus

    NodeCollectorInstallStatus.objects.create(node=node, collector=collector, status="success", result={"msg": "ok"})
    NodeCollectorInstallStatus.objects.create(node=node, collector=collector, status="error", result={"msg": "bad"})
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S%z")
    node_data = [{"id": node.id, "name": node.name, "updated_at": now_iso, "status": {}}]
    result = NodeService.process_node_data(node_data)
    installs = result[0]["status"]["collectors_install"]
    statuses = sorted(item["status"] for item in installs)
    assert statuses == [11, 12]
    assert all(item["collector_name"] == "Telegraf" for item in installs)


def test_build_scoped_permission_no_team_returns_empty():
    assert NodeService._build_scoped_permission({"username": "u", "domain": "d"}) == ({}, None)


def test_build_scoped_permission_invalid_team_returns_empty():
    assert NodeService._build_scoped_permission({"username": "u", "domain": "d", "current_team": "abc"}) == ({}, None)


@pytest.mark.parametrize("current_team", [True, 1.0, 0, -1, "01", "1.0"])
def test_build_scoped_permission_rejects_noncanonical_current_team(
    monkeypatch,
    current_team,
):
    class _EchoSystemMgmt:
        def __init__(self, *args, **kwargs):
            pass

        def get_authorized_groups_scoped(self, actor_context, include_children=False):
            return {"result": True, "data": [actor_context["current_team"]]}

    monkeypatch.setattr("apps.node_mgmt.services.node.SystemMgmt", _EchoSystemMgmt)
    monkeypatch.setattr(
        "apps.node_mgmt.services.node.get_node_data_permission",
        lambda *args, **kwargs: {"team": [1], "instance": []},
    )

    assert NodeService._build_scoped_permission(
        {
            "username": "u",
            "domain": "d",
            "current_team": current_team,
        }
    ) == ({}, None)


@pytest.mark.parametrize(
    "authorized_groups",
    [[True], [1.0], ["01"], [1, True], [1, None]],
)
def test_build_scoped_permission_rejects_noncanonical_authorized_groups(
    monkeypatch,
    authorized_groups,
):
    class _ScopedSystemMgmt:
        def __init__(self, *args, **kwargs):
            pass

        def get_authorized_groups_scoped(self, actor_context, include_children=False):
            return {"result": True, "data": authorized_groups}

    monkeypatch.setattr("apps.node_mgmt.services.node.SystemMgmt", _ScopedSystemMgmt)
    monkeypatch.setattr(
        "apps.node_mgmt.services.node.get_node_data_permission",
        lambda *args, **kwargs: {"team": [1], "instance": []},
    )

    assert NodeService._build_scoped_permission({"username": "u", "domain": "d", "current_team": 1}) == ({}, None)


@pytest.mark.parametrize("include_children", [False, 0, 1, "0", "true"])
def test_build_scoped_permission_does_not_enable_children_for_pseudo_true_values(
    monkeypatch,
    include_children,
):
    calls = []

    class _ScopedSystemMgmt:
        def __init__(self, *args, **kwargs):
            pass

        def get_authorized_groups_scoped(self, actor_context, include_children=False):
            calls.append(("scope", include_children))
            return {"result": True, "data": [1]}

    def get_permission_rules(*args, **kwargs):
        calls.append(("permission", kwargs["include_children"]))
        return {"team": [1], "instance": []}

    monkeypatch.setattr("apps.node_mgmt.services.node.SystemMgmt", _ScopedSystemMgmt)
    monkeypatch.setattr(
        "apps.node_mgmt.services.node.get_node_data_permission",
        get_permission_rules,
    )

    _, scope = NodeService._build_scoped_permission(
        {
            "username": "u",
            "domain": "d",
            "current_team": 1,
            "include_children": include_children,
        }
    )

    assert scope.include_children is False
    assert calls == [("scope", False), ("permission", False)]


@pytest.mark.parametrize("include_children", [True, "1"])
def test_build_scoped_permission_enables_children_only_for_explicit_values(
    monkeypatch,
    include_children,
):
    calls = []

    class _ScopedSystemMgmt:
        def __init__(self, *args, **kwargs):
            pass

        def get_authorized_groups_scoped(self, actor_context, include_children=False):
            calls.append(include_children)
            return {"result": True, "data": [1]}

    monkeypatch.setattr("apps.node_mgmt.services.node.SystemMgmt", _ScopedSystemMgmt)
    monkeypatch.setattr(
        "apps.node_mgmt.services.node.get_node_data_permission",
        lambda *args, **kwargs: {"team": [1], "instance": []},
    )

    _, scope = NodeService._build_scoped_permission(
        {
            "username": "u",
            "domain": "d",
            "current_team": 1,
            "include_children": include_children,
        }
    )

    assert scope.include_children is True
    assert calls == [True]
