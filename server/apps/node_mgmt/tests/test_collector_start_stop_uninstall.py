"""采集器启动、停止和卸载的外部行为。"""

import json
import logging
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.core.cache import cache

from apps.node_mgmt.models import Collector, Node
from apps.node_mgmt.models.action import CollectorActionTask, CollectorActionTaskNode
from apps.node_mgmt.models.cloud_region import CloudRegion
from apps.node_mgmt.models.installer import CollectorTask, CollectorTaskNode, NodeCollectorInstallStatus
from apps.node_mgmt.models.node_version import NodeComponentVersion
from apps.node_mgmt.models.sidecar import Action, ChildConfig, CollectorConfiguration, CollectorDispatchHold
from apps.node_mgmt.serializers.node import NodeSerializer
from apps.node_mgmt.services.collector_dispatch import resolve_collector_package_path
from apps.node_mgmt.services.installer import InstallerService
from apps.node_mgmt.services.node import NodeService
from apps.node_mgmt.services.sidecar import Sidecar
from apps.node_mgmt.tasks.action_task import timeout_collector_action_task
from apps.node_mgmt.tasks.installer import _run_collector_uninstall
from apps.node_mgmt.views.node import NodeFilterHandler

pytestmark = pytest.mark.django_db
SECRET_SENTINEL = "password=UNINSTALL-SECRET-SENTINEL"


def _region():
    return CloudRegion.objects.create(name=f"cr-dispatch-{uuid.uuid4().hex[:8]}")


def _collector(region_name, **over):
    data = dict(
        id=f"col-{uuid.uuid4().hex[:8]}",
        name=region_name,
        service_type="svc",
        node_operating_system="linux",
        executable_path="/opt/fusion-collectors/bin/telegraf",
        execute_parameters="-c",
    )
    data.update(over)
    return Collector.objects.create(**data)


def _node(region, collector=None, **over):
    status = over.pop("status", None)
    if status is None and collector is not None:
        status = {"collectors": [{"collector_id": collector.id, "status": 0}]}
    data = dict(
        id=f"node-dispatch-{uuid.uuid4().hex[:8]}",
        name="n",
        ip="10.20.0.8",
        operating_system="linux",
        collector_configuration_directory="/opt/fusion-collectors",
        cloud_region=region,
        status=status or {},
    )
    data.update(over)
    return Node.objects.create(**data)


def _bind(region, collector, *nodes, name=None):
    config = CollectorConfiguration.objects.create(
        name=name or f"cfg-{uuid.uuid4().hex[:8]}",
        collector=collector,
        config_template="interval = 10",
        cloud_region=region,
    )
    config.nodes.add(*nodes)
    return config


def _heartbeat(node, collectors):
    return SimpleNamespace(
        headers={"If-None-Match": "etag-old"},
        META={},
        data={
            "node_name": node.name,
            "node_details": {
                "ip": node.ip,
                "operating_system": node.operating_system,
                "collector_configuration_directory": node.collector_configuration_directory,
                "metrics": {},
                "status": {"collectors": collectors},
                "log_file_list": [],
                "tags": [],
            },
        },
    )


def _assignments(response):
    payload = json.loads(response.content)
    return payload.get("assignments") or []


def _actions(response):
    payload = json.loads(response.content)
    return payload.get("actions") or []


def test_package_path_stays_inside_the_download_directory():
    assert resolve_collector_package_path("linux", "/opt/fusion-collectors/bin/telegraf") == "/opt/fusion-collectors/bin/telegraf"
    assert resolve_collector_package_path("linux", "/opt/fusion-collectors/bin/./vendor/telegraf") == ("/opt/fusion-collectors/bin/vendor/telegraf")
    assert resolve_collector_package_path("linux", "/opt/fusion-collectors/bin") is None
    assert resolve_collector_package_path("linux", "/opt/fusion-collectors/bin/../../etc/passwd") is None
    assert resolve_collector_package_path("linux", "/opt/fusion-collectors/binfoo") is None
    assert resolve_collector_package_path("windows", r"C:\fusion-collectors\bin\telegraf.exe") == r"C:\fusion-collectors\bin\telegraf.exe"
    assert resolve_collector_package_path("windows", r"C:\fusion-collectors\bin") is None
    assert resolve_collector_package_path("windows", r"C:\fusion-collectors\bin\..\Windows\System32") is None


def test_pause_process_keeps_assignment_and_does_not_write_hold(settings):
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "collector-pause-etag",
        }
    }
    region = _region()
    collector = _collector("Telegraf")
    node = _node(region, collector)
    kept = _bind(region, collector, node)
    cache.set(f"node_etag_{node.id}", "etag-old", 60)

    with patch("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async"):
        task_id = NodeService.batch_operate_node_collector([node.id], collector.id, "stop", created_by="tester")

    assert CollectorActionTask.objects.get(id=task_id).action == "stop"
    assert not CollectorDispatchHold.objects.filter(node=node, collector=collector).exists()
    assert kept.nodes.filter(id=node.id).exists()
    assert cache.get(f"node_etag_{node.id}") is None
    queued = Action.objects.get(node=node).action
    assert any(item["collector_id"] == collector.id and item["properties"].get("stop") for item in queued)
    with patch("apps.node_mgmt.services.sidecar.Sidecar.trigger_converge_tasks_if_needed"):
        response = Sidecar.update_node_client(_heartbeat(node, [{"collector_id": collector.id, "status": 0}]), node.id)
    assignment_ids = {item["collector_id"] for item in _assignments(response)}
    assert collector.id in assignment_ids
    assert CollectorActionTask.objects.filter(collector=collector, action="stop_component").count() == 0
    assert CollectorActionTask.objects.filter(collector=collector, action="stop").count() == 1


def test_stop_component_removes_assignment_keeps_binding_and_invalidates_etag(settings):
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "collector-dispatch-etag",
        }
    }
    region = _region()
    collector = _collector("Telegraf")
    other = _collector("Vector", executable_path="/opt/fusion-collectors/bin/vector")
    node = _node(region, collector)
    kept = _bind(region, collector, node)
    _bind(region, other, node)
    Action.objects.create(
        node=node,
        action=[
            {"collector_id": collector.id, "properties": {"start": True}},
            {"collector_id": other.id, "properties": {"stop": True}},
        ],
    )
    cache.set(f"node_etag_{node.id}", "etag-old", 60)

    with patch("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async"):
        task_id = NodeService.batch_operate_node_collector([node.id], collector.id, "stop_component", created_by="tester")

    assert CollectorActionTask.objects.get(id=task_id).action == "stop_component"
    assert CollectorDispatchHold.objects.filter(node=node, collector=collector).exists()
    assert kept.nodes.filter(id=node.id).exists()
    assert cache.get(f"node_etag_{node.id}") is None
    queued = Action.objects.get(node=node).action
    assert not any(item["collector_id"] == collector.id and item["properties"].get("start") for item in queued)
    assert any(item["collector_id"] == other.id and item["properties"].get("stop") for item in queued)
    assert any(item["collector_id"] == collector.id and item["properties"].get("stop") for item in queued)

    with patch("apps.node_mgmt.services.sidecar.Sidecar.trigger_converge_tasks_if_needed"):
        response = Sidecar.update_node_client(_heartbeat(node, [{"collector_id": collector.id, "status": 3}]), node.id)
    assert response.status_code == 202
    assignment_ids = {item["collector_id"] for item in _assignments(response)}
    assert collector.id not in assignment_ids
    assert other.id in assignment_ids
    kept.refresh_from_db()
    assert kept.nodes.filter(id=node.id).exists()


def test_held_process_operations_fail_and_start_component_restores_assignment():
    region = _region()
    collector = _collector("Telegraf")
    node = _node(region, collector)
    other = _node(region, collector, ip="10.20.0.11")
    config = _bind(region, collector, node, other)
    CollectorDispatchHold.objects.create(node=node, collector=collector)

    with patch("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async"):
        for operation in ("start", "stop", "restart"):
            task_id = NodeService.batch_operate_node_collector([node.id, other.id], collector.id, operation)
            failed = CollectorActionTaskNode.objects.get(task_id=task_id, node=node)
            continued = CollectorActionTaskNode.objects.get(task_id=task_id, node=other)
            assert failed.status == "error"
            assert failed.result["final_message"] == "请先启动组件"
            assert continued.status == "running"
            assert CollectorDispatchHold.objects.filter(node=node, collector=collector).exists()
            assert not CollectorDispatchHold.objects.filter(node=other, collector=collector).exists()
            queued = Action.objects.filter(node=node).first()
            assert queued is None or not any(item.get("collector_id") == collector.id for item in (queued.action or []) if isinstance(item, dict))

    with patch("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async"):
        task_id = NodeService.batch_operate_node_collector([node.id], collector.id, "start_component")
    assert CollectorActionTask.objects.get(id=task_id).action == "start_component"
    assert not CollectorDispatchHold.objects.filter(node=node, collector=collector).exists()
    with patch("apps.node_mgmt.services.sidecar.Sidecar.trigger_converge_tasks_if_needed"):
        response = Sidecar.update_node_client(_heartbeat(node, [{"collector_id": collector.id, "status": 0}]), node.id)
    assert config.id in {item["configuration_id"] for item in _assignments(response)}


def test_start_component_after_stop_when_heartbeat_drops_the_collector():
    region = _region()
    collector = _collector("Telegraf")
    node = _node(region, collector)
    _bind(region, collector, node)

    with patch("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async"):
        NodeService.batch_operate_node_collector([node.id], collector.id, "stop_component")
    node.status = {"collectors": []}
    node.save(update_fields=["status"])

    with patch("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async"):
        task_id = NodeService.batch_operate_node_collector([node.id], collector.id, "start_component")

    task_node = CollectorActionTaskNode.objects.get(task_id=task_id, node=node)
    assert task_node.status == "running"
    assert task_node.result["final_message"] != "未安装"
    assert not CollectorDispatchHold.objects.filter(node=node, collector=collector).exists()
    queued = Action.objects.get(node=node).action
    assert any(item.get("collector_id") == collector.id and item.get("properties", {}).get("start") for item in queued)


def test_uninstalled_node_fails_without_default_config_or_action():
    region = _region()
    collector = _collector("Telegraf", default_config={"nats": "interval = 10"})
    node = _node(region, status={})
    with (
        patch("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async") as apply_mock,
        patch("apps.node_mgmt.services.node.Sidecar.get_cloud_region_envconfig", return_value={"SIDECAR_INPUT_MODE": "nats"}),
    ):
        task_id = NodeService.batch_operate_node_collector([node.id], collector.id, "start_component")
    apply_mock.assert_not_called()
    task_node = CollectorActionTaskNode.objects.get(task_id=task_id, node=node)
    assert task_node.status == "error"
    assert task_node.result["final_message"] == "未安装"
    assert not CollectorConfiguration.objects.filter(collector=collector).exists()
    assert not Action.objects.filter(node=node).exists()


def test_mixed_batch_continues_after_one_node_is_not_installed():
    region = _region()
    collector = _collector("Telegraf")
    ready = _node(region, collector)
    missing = _node(region, status={})
    with patch("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async"):
        task_id = NodeService.batch_operate_node_collector([ready.id, missing.id], collector.id, "stop_component")
    assert CollectorActionTaskNode.objects.get(task_id=task_id, node=ready).status == "running"
    failed = CollectorActionTaskNode.objects.get(task_id=task_id, node=missing)
    assert failed.status == "error"
    assert failed.result["final_message"] == "未安装"
    assert CollectorDispatchHold.objects.filter(node=ready, collector=collector).exists()
    assert not CollectorDispatchHold.objects.filter(node=missing, collector=collector).exists()


def test_stop_timeout_keeps_hold_and_another_stop_can_be_queued():
    region = _region()
    collector = _collector("Telegraf")
    node = _node(region, collector)
    with patch("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async"):
        task_id = NodeService.batch_operate_node_collector([node.id], collector.id, "stop_component")
    timeout_collector_action_task(task_id)
    assert CollectorDispatchHold.objects.filter(node=node, collector=collector).exists()
    task_node = CollectorActionTaskNode.objects.get(task_id=task_id, node=node)
    assert task_node.status == "error"
    with patch("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async"):
        NodeService.batch_operate_node_collector([node.id], collector.id, "stop_component")
    queued = [item for item in Action.objects.get(node=node).action if item["collector_id"] == collector.id and item["properties"].get("stop")]
    assert len(queued) == 2


def test_binding_a_held_node_does_not_clear_the_hold_or_restore_assignment():
    region = _region()
    collector = _collector("Telegraf")
    node = _node(region, collector)
    CollectorDispatchHold.objects.create(node=node, collector=collector)
    config = _bind(region, collector, node)
    ok, _message = NodeService.batch_binding_node_configuration([node.id], config.id)
    assert ok is True
    assert CollectorDispatchHold.objects.filter(node=node, collector=collector).exists()
    assert config.nodes.filter(id=node.id).exists()
    with patch("apps.node_mgmt.services.sidecar.Sidecar.trigger_converge_tasks_if_needed"):
        response = Sidecar.update_node_client(_heartbeat(node, [{"collector_id": collector.id, "status": 3}]), node.id)
    assert all(item["collector_id"] != collector.id for item in _assignments(response))


def test_running_hold_supplements_one_stop_and_skips_an_in_progress_stop(settings):
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "collector-dispatch-supplement",
        }
    }
    region = _region()
    collector = _collector("Telegraf")
    node = _node(region, collector)
    CollectorDispatchHold.objects.create(node=node, collector=collector)
    cache.set(f"node_etag_{node.id}", "etag-old", 60)
    with (
        patch("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async"),
        patch("apps.node_mgmt.services.sidecar.Sidecar.trigger_converge_tasks_if_needed"),
    ):
        response = Sidecar.update_node_client(_heartbeat(node, [{"collector_id": collector.id, "status": 0}]), node.id)
    assert response.status_code == 202
    assert any(item.get("properties", {}).get("stop") for item in _actions(response))
    assert CollectorActionTask.objects.filter(collector=collector, action="stop_component").count() == 1

    waiting = CollectorActionTask.objects.create(collector=collector, action="stop_component", status="running")
    CollectorActionTaskNode.objects.create(task=waiting, node=node, status="running", result={})
    Action.objects.create(node=node, action=[{"collector_id": collector.id, "properties": {"stop": True}, "task_id": waiting.id}])
    with (
        patch("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async"),
        patch("apps.node_mgmt.services.sidecar.Sidecar.trigger_converge_tasks_if_needed"),
    ):
        Sidecar.update_node_client(_heartbeat(node, [{"collector_id": collector.id, "status": 2}]), node.id)
    assert CollectorActionTask.objects.filter(collector=collector, action="stop_component").count() == 2


def test_list_marks_dispatch_stopped_separately_from_process_stop():
    region = _region()
    collector = _collector("Telegraf")
    held = _node(region, collector)
    reported_stop = _node(region, status={"collectors": [{"collector_id": collector.id, "status": 3}]})
    CollectorDispatchHold.objects.create(node=held, collector=collector)
    rows = [
        {
            "id": held.id,
            "updated_at": "2026-12-07T09:15:14+0000",
            "status": {"collectors": [{"collector_id": collector.id, "status": 0}]},
        },
        {
            "id": reported_stop.id,
            "updated_at": "2026-12-07T09:15:14+0000",
            "status": {"collectors": [{"collector_id": collector.id, "status": 3}]},
        },
    ]
    NodeService.process_node_data(rows)
    assert rows[0]["status"]["collectors"][0]["status"] == 0
    assert rows[0]["status"]["collectors"][0]["dispatch_stopped"] is True
    assert rows[1]["status"]["collectors"][0]["dispatch_stopped"] is False

    held_ids = set(
        NodeFilterHandler.apply_filters(
            Node.objects.all(),
            {"dispatch_stopped": [{"lookup_expr": "in", "value": ["true"]}]},
        ).values_list("id", flat=True)
    )
    stopped_ids = set(
        NodeFilterHandler.apply_filters(
            Node.objects.all(),
            {"collector_status": [{"lookup_expr": "in", "value": ["3"]}]},
        ).values_list("id", flat=True)
    )
    assert held.id in held_ids
    assert reported_stop.id not in held_ids
    assert reported_stop.id in stopped_ids
    assert held.id not in stopped_ids


def _uninstall(collector, *nodes):
    task_id = InstallerService.uninstall_collector(collector.id, [node.id for node in nodes])
    with patch("apps.node_mgmt.tasks.installer.exec_command_to_local", return_value={"success": True}) as command:
        _run_collector_uninstall(task_id)
    return task_id, command


def test_uninstall_deletes_exclusive_config_and_keeps_shared_config(caplog):
    region = _region()
    collector = _collector("Telegraf")
    node = _node(region, collector)
    other = _node(region, collector, ip="10.20.0.9")
    exclusive = _bind(region, collector, node, name="exclusive-cfg")
    child = ChildConfig.objects.create(collector_config=exclusive, collect_type="metrics", config_type="toml", content="secret")
    shared = _bind(region, collector, node, other, name="shared-cfg")
    NodeCollectorInstallStatus.objects.create(node=node, collector=collector, status="success", result={})
    NodeComponentVersion.objects.create(node=node, component_type="collector", component_id=collector.id, version="1.2.3")

    caplog.set_level(logging.WARNING, logger="node")
    task_id, command = _uninstall(collector, node)
    command.assert_called_once()
    assert "rm -rf -- /opt/fusion-collectors/bin/telegraf" in command.call_args.args[1]
    assert not CollectorConfiguration.objects.filter(id=exclusive.id).exists()
    assert not ChildConfig.objects.filter(id=child.id).exists()
    assert CollectorConfiguration.objects.filter(id=shared.id).exists()
    assert not shared.nodes.filter(id=node.id).exists()
    assert shared.nodes.filter(id=other.id).exists()
    assert not NodeCollectorInstallStatus.objects.filter(node=node, collector=collector).exists()
    assert not NodeComponentVersion.objects.filter(node=node, component_type="collector", component_id=collector.id).exists()
    assert not CollectorDispatchHold.objects.filter(node=node, collector=collector).exists()
    task_node = CollectorTaskNode.objects.get(task_id=task_id, node=node)
    assert task_node.status == "success"
    assert CollectorTask.objects.filter(id=task_id).exists()


def test_uninstall_failure_keeps_hold_install_status_and_omits_command_output(caplog):
    region = _region()
    collector = _collector("Telegraf")
    node = _node(region, collector)
    config = _bind(region, collector, node)
    NodeCollectorInstallStatus.objects.create(node=node, collector=collector, status="success", result={})
    NodeComponentVersion.objects.create(node=node, component_type="collector", component_id=collector.id, version="1.2.3")
    caplog.set_level(logging.DEBUG, logger="node")

    task_id = InstallerService.uninstall_collector(collector.id, [node.id])
    with patch(
        "apps.node_mgmt.tasks.installer.exec_command_to_local",
        side_effect=RuntimeError(SECRET_SENTINEL),
    ):
        _run_collector_uninstall(task_id)

    task_node = CollectorTaskNode.objects.get(task_id=task_id, node=node)
    assert task_node.status == "error"
    assert task_node.result["final_message"] == "删除采集器程序失败"
    assert SECRET_SENTINEL not in task_node.result["final_message"]
    assert CollectorDispatchHold.objects.filter(node=node, collector=collector).exists()
    assert NodeCollectorInstallStatus.objects.filter(node=node, collector=collector, status="success").exists()
    assert NodeComponentVersion.objects.filter(node=node, component_id=collector.id).exists()
    assert config.nodes.filter(id=node.id).exists()
    assert SECRET_SENTINEL not in caplog.text


def test_unsafe_path_and_nats_executor_do_not_delete_files():
    region = _region()
    unsafe = _collector("Telegraf", executable_path="/bin/telegraf")
    node = _node(region, unsafe)
    NodeCollectorInstallStatus.objects.create(node=node, collector=unsafe, status="success", result={})
    with patch("apps.node_mgmt.tasks.installer.exec_command_to_local") as command:
        task_id = InstallerService.uninstall_collector(unsafe.id, [node.id])
        _run_collector_uninstall(task_id)
    command.assert_not_called()
    failed = CollectorTaskNode.objects.get(task_id=task_id, node=node)
    assert failed.result["final_message"] == "路径不在采集器下发目录内"
    assert CollectorDispatchHold.objects.filter(node=node, collector=unsafe).exists()
    assert NodeCollectorInstallStatus.objects.filter(node=node, collector=unsafe).exists()

    executor = _collector(
        "NATS-Executor",
        node_operating_system="linux",
        executable_path="/opt/fusion-collectors/bin/nats-executor",
    )
    executor_node = _node(region, executor, ip="10.20.0.10")
    NodeCollectorInstallStatus.objects.create(node=executor_node, collector=executor, status="success", result={})
    with patch("apps.node_mgmt.tasks.installer.exec_command_to_local") as command:
        task_id = InstallerService.uninstall_collector(executor.id, [executor_node.id])
        _run_collector_uninstall(task_id)
    command.assert_not_called()
    assert CollectorTaskNode.objects.get(task_id=task_id, node=executor_node).result["final_message"] == "NATS Executor 不能卸载"
    assert not CollectorDispatchHold.objects.filter(node=executor_node, collector=executor).exists()
    assert NodeCollectorInstallStatus.objects.filter(node=executor_node, collector=executor).exists()


def test_uninstall_retry_finishes_cleanup_when_the_package_is_already_gone():
    region = _region()
    collector = _collector("Telegraf")
    node = _node(region, collector)
    config = _bind(region, collector, node)
    NodeCollectorInstallStatus.objects.create(node=node, collector=collector, status="success", result={})
    task_id = InstallerService.uninstall_collector(collector.id, [node.id])
    with patch(
        "apps.node_mgmt.tasks.installer.exec_command_to_local",
        side_effect=RuntimeError("gone"),
    ):
        _run_collector_uninstall(task_id)
    assert config.nodes.filter(id=node.id).exists()

    with patch("apps.node_mgmt.tasks.installer.exec_command_to_local", return_value={"success": True}):
        _run_collector_uninstall(task_id)
    assert not config.nodes.filter(id=node.id).exists()
    assert not NodeCollectorInstallStatus.objects.filter(node=node, collector=collector).exists()
    assert CollectorTaskNode.objects.get(task_id=task_id, node=node).status == "success"


def test_start_component_fills_missing_config_and_process_start_does_not():
    region = _region()
    collector = _collector("Telegraf", default_config={"nats": "interval = 10"})
    node = _node(region, collector)
    with (
        patch("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async"),
        patch("apps.node_mgmt.services.node.Sidecar.get_cloud_region_envconfig", return_value={"SIDECAR_INPUT_MODE": "nats"}),
    ):
        NodeService.batch_operate_node_collector([node.id], collector.id, "start")
    assert not CollectorConfiguration.objects.filter(collector=collector, nodes=node).exists()
    with (
        patch("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async"),
        patch("apps.node_mgmt.services.node.Sidecar.get_cloud_region_envconfig", return_value={"SIDECAR_INPUT_MODE": "nats"}),
    ):
        task_id = NodeService.batch_operate_node_collector([node.id], collector.id, "start_component")
    assert CollectorActionTask.objects.get(id=task_id).action == "start_component"
    assert CollectorConfiguration.objects.filter(collector=collector, nodes=node).exists()


def _finished_collector_task(node, collector, task_type, *, node_status="success"):
    task = CollectorTask.objects.create(type=task_type, collector_id=collector.id, status="finished")
    CollectorTaskNode.objects.create(task=task, node=node, status=node_status, result={})
    return task


def _roster_ids(node):
    row = NodeSerializer(node).data
    NodeService.process_node_data([row])
    status = row.get("status") or {}
    collectors = list(status.get("collectors") or [])
    installed = list(status.get("collectors_install") or [])
    seen = {item.get("collector_id") for item in collectors}
    merged = collectors + [item for item in installed if item.get("collector_id") not in seen]
    versions = {item.get("component_id"): item.get("version") for item in row.get("versions") or [] if item.get("component_type") == "collector"}
    return [item.get("collector_id") for item in merged], versions


def test_uninstall_success_drops_the_card_until_a_later_install_writes_the_version():
    region = _region()
    collector = _collector("Telegraf")
    node = _node(region, collector)
    node.status = {
        **(node.status or {}),
        "collectors_install": [{"collector_id": collector.id, "status": 11}],
    }
    node.save(update_fields=["status"])
    _finished_collector_task(node, collector, "uninstall")
    ids, _versions = _roster_ids(node)
    assert collector.id not in ids

    _finished_collector_task(node, collector, "install")
    NodeCollectorInstallStatus.objects.create(node=node, collector=collector, status="success", result={})
    NodeComponentVersion.objects.create(node=node, component_type="collector", component_id=collector.id, version="3.1.4")
    ids, versions = _roster_ids(node)
    assert collector.id in ids
    assert versions[collector.id] == "3.1.4"


def test_uninstall_failure_keeps_the_card_while_heartbeat_still_reports_it():
    region = _region()
    collector = _collector("Telegraf")
    node = _node(region, collector)
    NodeCollectorInstallStatus.objects.create(node=node, collector=collector, status="success", result={})
    _finished_collector_task(node, collector, "install")
    _finished_collector_task(node, collector, "uninstall", node_status="error")
    ids, _versions = _roster_ids(node)
    assert collector.id in ids
