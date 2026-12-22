import json
import tomllib
from datetime import timedelta

import pytest
from django.test import RequestFactory
from django.utils import timezone
from rest_framework.exceptions import Throttled

from apps.core.middlewares.app_exception_middleware import AppExceptionMiddleware
from apps.monitor.models import CollectDetectTask, MonitorObject, MonitorPlugin, MonitorPluginConfigTemplate
from apps.monitor.serializers.plugin import MonitorPluginSerializer
from apps.monitor.services.collect_detect import (
    AUTH_REJECTED_MESSAGE,
    EMPTY_METRICS_MESSAGE,
    HTTP_DEFAULT_TIMEOUT_SECONDS,
    MISSING_STARGAZER_URL_MESSAGE,
    NODE_DETECT_BUSY_MESSAGE,
    REGION_ENV_UNAVAILABLE_MESSAGE,
    STARGAZER_UNREACHABLE_MESSAGE,
    CollectDetectService,
    inflight_task_is_live,
    inject_stargazer_collect_detect_header,
    probe_timeout_message,
)
from apps.monitor.services.collect_detect_runtime import (
    build_telegraf_detect_execution,
    render_preflight_telegraf_config,
    sanitize_execution_result,
    stdout_has_influx_metrics,
)
from apps.monitor.services.plugin import MonitorPluginService
from apps.node_mgmt.models import CloudRegion, Collector, Node
from apps.rpc.exceptions import RpcTimeoutError
from apps.rpc.executor import EXECUTE_LOCAL_RPC_TIMEOUT_GRACE_SECONDS


class _RegionEnvState:
    def __init__(self):
        self.region = {}
        self.public = {}
        self.calls = []
        self.error = None


@pytest.fixture(autouse=True)
def collect_detect_region_env(monkeypatch):
    state = _RegionEnvState()

    class FakeNodeMgmt:
        def get_cloud_region_envconfig(self, cloud_region_id):
            state.calls.append(("env", cloud_region_id))
            if state.error is not None:
                raise state.error
            return dict(state.region)

        def get_cloud_region_public_config(self, cloud_region_id):
            state.calls.append(("public", cloud_region_id))
            if state.error is not None:
                raise state.error
            return dict(state.public)

    monkeypatch.setattr("apps.monitor.services.collect_detect.NodeMgmt", FakeNodeMgmt)
    return state


def create_collect_detect_node(
    *,
    node_id: str,
    operating_system: str,
    executable_path: str,
    create_collector: bool = True,
):
    cloud_region, _ = CloudRegion.objects.get_or_create(id=1, defaults={"name": "collect-detect-test"})
    node = Node.objects.create(
        id=node_id,
        name=node_id,
        ip="127.0.0.1",
        operating_system=operating_system,
        cpu_architecture="x86_64",
        collector_configuration_directory=(r"C:\fusion-collectors\etc\telegraf.d" if operating_system == "windows" else "/etc/telegraf/telegraf.d"),
        cloud_region=cloud_region,
    )
    if create_collector:
        Collector.objects.create(
            id=f"telegraf-{operating_system}-collect-detect",
            name="Telegraf",
            service_type="exec",
            node_operating_system=operating_system,
            cpu_architecture="x86_64",
            executable_path=executable_path,
            execute_parameters="--config %s",
        )
    return node


def create_collect_detect_case(*, node_id: str, collect_type: str = "cpu"):
    plugin = MonitorPlugin.objects.create(
        name=f"{collect_type}-{node_id}",
        collector="Telegraf",
        collect_type=collect_type,
        support_collect_detect=True,
    )
    MonitorPluginConfigTemplate.objects.create(
        plugin=plugin,
        type=collect_type,
        config_type=collect_type,
        file_type="toml",
        content=f"[[inputs.{collect_type}]]\n",
    )
    return CollectDetectTask.objects.create(
        status="pending",
        phase="validate",
        monitor_plugin_id=plugin.id,
        monitor_object_id=1,
        collector="Telegraf",
        collect_type=collect_type,
        node_id=node_id,
        request_fingerprint=f"fp-{node_id}",
        created_by="admin",
        organization=3,
    )


@pytest.mark.django_db
def test_monitor_plugin_defaults_collect_detect_disabled():
    monitor_object = MonitorObject.objects.create(name="Host")
    plugin = MonitorPlugin.objects.create(
        name="Host(Telegraf)",
        collector="Telegraf",
        collect_type="host",
    )
    plugin.monitor_object.add(monitor_object)

    assert plugin.support_collect_detect is False


def test_monitor_tasks_package_registers_collect_detect_task():
    from apps.monitor import tasks

    assert tasks.run_collect_detect_task.name == "apps.monitor.tasks.collect_detect.run_collect_detect_task"


@pytest.mark.django_db
def test_monitor_plugin_serializer_exposes_collect_detect_capability():
    plugin = MonitorPlugin.objects.create(
        name="Ping(Telegraf)",
        collector="Telegraf",
        collect_type="ping",
        support_collect_detect=True,
    )

    data = MonitorPluginSerializer(plugin).data

    assert data["support_collect_detect"] is True


@pytest.mark.django_db
def test_ui_template_by_params_exposes_collect_detect_capability():
    monitor_object = MonitorObject.objects.create(name="MySQL")
    plugin = MonitorPlugin.objects.create(
        name="MySQL",
        collector="Telegraf",
        collect_type="mysql",
        template_type="builtin",
        support_collect_detect=True,
    )
    plugin.monitor_object.add(monitor_object)
    MonitorPluginConfigTemplate.objects.create(
        plugin=plugin,
        type="mysql",
        config_type="mysql",
        file_type="toml",
        content="[[inputs.mysql]]\n",
    )
    from apps.monitor.models import MonitorPluginUITemplate

    MonitorPluginUITemplate.objects.create(
        plugin=plugin,
        content={"collector": "Telegraf", "collect_type": "mysql"},
    )

    data = MonitorPluginService.get_ui_template_by_params(
        "Telegraf",
        "mysql",
        monitor_object.id,
    )

    assert data["support_collect_detect"] is True


@pytest.mark.django_db
def test_plugin_import_persists_collect_detect_capability():
    MonitorPluginService.import_monitor_plugin(
        {
            "plugin": "HTTP",
            "plugin_desc": "HTTP check",
            "collector": "Telegraf",
            "collect_type": "http",
            "support_collect_detect": True,
            "name": "Website",
            "description": "Website",
            "metrics": [],
        }
    )

    plugin = MonitorPlugin.objects.get(name="HTTP")

    assert plugin.support_collect_detect is True


@pytest.mark.django_db
def test_collect_detect_task_stores_sanitized_execution_message():
    task = CollectDetectTask.objects.create(
        status="failed",
        phase="execute_once",
        monitor_plugin_id=1,
        monitor_object_id=2,
        collector="Telegraf",
        collect_type="snmp",
        node_id="node-1",
        instance_key="row-1",
        request_fingerprint="fp-1",
        created_by="admin",
        organization=3,
        result={
            "summary": "SNMP authentication failed",
            "stdout": "",
            "stderr": "authentication failed",
            "exit_code": 1,
            "duration_ms": 352,
        },
    )

    task.refresh_from_db()

    assert task.status == "failed"
    assert task.phase == "execute_once"
    assert task.result["stderr"] == "authentication failed"


def test_render_preflight_telegraf_config_replaces_real_outputs():
    template = """
[[inputs.mysql]]
  servers = ["{{ username }}:${PASSWORD__{{ config_id }}}@tcp({{ host }}:{{ port }})/"]

[[outputs.http]]
  url = "https://example.com/write"
"""

    rendered = render_preflight_telegraf_config(
        template,
        {
            "config_id": "detect-1",
            "username": "root",
            "host": "127.0.0.1",
            "port": 3306,
        },
    )

    assert "[[inputs.mysql]]" in rendered
    assert "[[outputs.http]]" not in rendered
    assert "[[outputs.file]]" in rendered
    assert 'files = ["stdout"]' in rendered


def test_build_telegraf_detect_execution_keeps_linux_behavior():
    command, shell = build_telegraf_detect_execution(
        operating_system="linux",
        executable_path="/opt/fusion-collectors/bin/telegraf",
        config_file_name="bklite-detect.toml",
        config_content="[[inputs.cpu]]\n",
    )

    assert shell == "sh"
    assert "/opt/fusion-collectors/bin/telegraf --once --config /tmp/bklite-detect.toml" in command
    assert "rm -f /tmp/bklite-detect.toml" in command


def test_build_telegraf_detect_execution_uses_powershell_on_windows():
    command, shell = build_telegraf_detect_execution(
        operating_system="windows",
        executable_path=r"C:\fusion-collectors\bin\telegraf.exe",
        config_file_name="bklite-detect.toml",
        config_content="[[inputs.win_perf_counters]]\n",
    )

    assert shell == "powershell"
    assert "$env:TEMP" in command
    assert r"C:\fusion-collectors\bin\telegraf.exe" in command
    assert "--once --config $configPath" in command
    assert "FromBase64String" in command
    assert "WriteAllBytes" in command
    assert "finally" in command
    assert "Remove-Item" in command
    assert "/tmp" not in command
    assert "trap" not in command
    assert "rm -f" not in command


def test_build_telegraf_detect_execution_rejects_unknown_operating_system():
    with pytest.raises(ValueError, match="不支持的节点操作系统: darwin"):
        build_telegraf_detect_execution(
            operating_system="darwin",
            executable_path="/opt/telegraf",
            config_file_name="bklite-detect.toml",
            config_content="[[inputs.cpu]]\n",
        )


def test_sanitize_execution_result_redacts_and_truncates_output():
    result = sanitize_execution_result(
        {
            "success": False,
            "result": "password=top-secret\n" + ("x" * 9000),
            "error": "token=abc123",
            "code": "execution_failure",
        },
        sensitive_values=["top-secret", "abc123"],
        output_limit=120,
    )

    assert result["success"] is False
    assert result["exit_code"] == 1
    assert "top-secret" not in result["stdout"]
    assert "abc123" not in result["stderr"]
    assert result["stdout_truncated"] is True


def test_sanitize_execution_result_accepts_string_stdout():
    result = sanitize_execution_result("cpu,host=node usage_idle=99")

    assert result["success"] is True
    assert result["stdout"] == "cpu,host=node usage_idle=99"
    assert result["stderr"] == ""
    assert result["exit_code"] == 0


@pytest.mark.django_db
def test_create_collect_detect_task_requires_supported_plugin():
    plugin = MonitorPlugin.objects.create(
        name="JMX",
        collector="JMX",
        collect_type="jmx",
        support_collect_detect=False,
    )

    with pytest.raises(ValueError, match="不支持采集检测"):
        CollectDetectService.create_task(
            {
                "monitor_plugin_id": plugin.id,
                "monitor_object_id": 1,
                "node_id": "node-1",
                "instance": {"host": "127.0.0.1"},
                "env": {},
            },
            user=type("User", (), {"username": "admin"})(),
            organization=3,
        )


@pytest.mark.django_db
def test_create_collect_detect_task_stores_sanitized_snapshot_and_dispatches(monkeypatch):
    plugin = MonitorPlugin.objects.create(
        name="MySQL",
        collector="Telegraf",
        collect_type="mysql",
        support_collect_detect=True,
    )
    dispatched = {}
    monkeypatch.setattr(
        "apps.monitor.tasks.collect_detect.run_collect_detect_task.delay",
        lambda task_id, runtime_payload: dispatched.update(task_id=task_id, runtime_payload=runtime_payload),
    )

    task = CollectDetectService.create_task(
        {
            "monitor_plugin_id": plugin.id,
            "monitor_object_id": 1,
            "node_id": "node-1",
            "instance_key": "mysql-1",
            "instance": {"host": "127.0.0.1", "password": "top-secret"},
            "env": {"PASSWORD__detect": "top-secret"},
        },
        user=type("User", (), {"username": "admin"})(),
        organization=3,
    )

    assert task.status == "pending"
    assert task.request_snapshot["instance"]["password"] == "***"
    assert dispatched["task_id"] == task.id
    assert dispatched["runtime_payload"]["instance"]["password"] == "top-secret"
    assert "top-secret" not in str(task.request_snapshot)


@pytest.mark.django_db
def test_run_collect_detect_task_executes_telegraf_once(monkeypatch):
    create_collect_detect_node(
        node_id="node-1",
        operating_system="linux",
        executable_path="/opt/fusion-collectors/bin/telegraf",
    )
    plugin = MonitorPlugin.objects.create(
        name="MySQL",
        collector="Telegraf",
        collect_type="mysql",
        support_collect_detect=True,
    )
    MonitorPluginConfigTemplate.objects.create(
        plugin=plugin,
        type="mysql",
        config_type="mysql",
        file_type="toml",
        content='[[inputs.mysql]]\n  servers = ["{{ username }}:${PASSWORD__{{ config_id }}}@tcp({{ host }}:{{ port }})/"]\n',
    )
    task = CollectDetectTask.objects.create(
        status="pending",
        phase="validate",
        monitor_plugin_id=plugin.id,
        monitor_object_id=1,
        collector="Telegraf",
        collect_type="mysql",
        node_id="node-1",
        request_fingerprint="fp-1",
        created_by="admin",
        organization=3,
    )
    executed = {}

    class FakeExecutor:
        def __init__(self, node_id):
            executed["node_id"] = node_id

        def execute_local(self, command, timeout=60, shell=None, env=None):
            executed.update(command=command, timeout=timeout, shell=shell, env=env)
            return {"success": True, "result": "mysql_up value=1", "error": ""}

    monkeypatch.setattr("apps.monitor.services.collect_detect.Executor", FakeExecutor)

    result = CollectDetectService.run_task(
        task.id,
        {
            "instance": {
                "config_id": "detect",
                "username": "root",
                "host": "127.0.0.1",
                "port": 3306,
            },
            "env": {"PASSWORD__detect": "top-secret"},
            "timeout": 30,
        },
    )

    task.refresh_from_db()
    assert result["success"] is True
    assert task.status == "success"
    assert "telegraf --once --config" in executed["command"]
    assert "[[outputs.file]]" in executed["command"]
    assert executed["env"] == {"PASSWORD__detect": "top-secret"}
    assert "top-secret" not in str(task.result)


@pytest.mark.django_db
def test_run_collect_detect_task_derives_sensitive_instance_env(monkeypatch):
    create_collect_detect_node(
        node_id="node-1",
        operating_system="linux",
        executable_path="/opt/fusion-collectors/bin/telegraf",
    )
    plugin = MonitorPlugin.objects.create(
        name="MySQL",
        collector="Telegraf",
        collect_type="mysql",
        support_collect_detect=True,
    )
    MonitorPluginConfigTemplate.objects.create(
        plugin=plugin,
        type="mysql",
        config_type="mysql",
        file_type="toml",
        content='[[inputs.mysql]]\n  servers = ["root:${PASSWORD__{{ config_id }}}@tcp({{ host }}:3306)/"]\n',
    )
    task = CollectDetectTask.objects.create(
        status="pending",
        phase="validate",
        monitor_plugin_id=plugin.id,
        monitor_object_id=1,
        collector="Telegraf",
        collect_type="mysql",
        node_id="node-1",
        request_fingerprint="fp-1",
        created_by="admin",
        organization=3,
    )
    executed = {}

    class FakeExecutor:
        def __init__(self, node_id):
            executed["node_id"] = node_id

        def execute_local(self, command, timeout=60, shell=None, env=None):
            executed.update(command=command, env=env)
            return {"success": True, "result": "mysql_up value=1", "error": ""}

    monkeypatch.setattr("apps.monitor.services.collect_detect.Executor", FakeExecutor)

    CollectDetectService.run_task(
        task.id,
        {
            "instance": {
                "config_id": "detect",
                "host": "127.0.0.1",
                "password": "top-secret",
            },
            "env": {},
        },
    )

    assert executed["env"] == {"PASSWORD__detect": "top-secret"}
    assert "top-secret" not in executed["command"]


@pytest.mark.django_db
def test_run_collect_detect_task_renders_selected_config_templates(monkeypatch):
    create_collect_detect_node(
        node_id="node-1",
        operating_system="linux",
        executable_path="/opt/fusion-collectors/bin/telegraf",
    )
    plugin = MonitorPlugin.objects.create(
        name="Host",
        collector="Telegraf",
        collect_type="host",
        support_collect_detect=True,
    )
    MonitorPluginConfigTemplate.objects.create(
        plugin=plugin,
        type="cpu",
        config_type="cpu",
        file_type="toml",
        content="[[inputs.cpu]]\n  percpu = true\n",
    )
    MonitorPluginConfigTemplate.objects.create(
        plugin=plugin,
        type="mem",
        config_type="mem",
        file_type="toml",
        content="[[inputs.mem]]\n",
    )
    task = CollectDetectTask.objects.create(
        status="pending",
        phase="validate",
        monitor_plugin_id=plugin.id,
        monitor_object_id=1,
        collector="Telegraf",
        collect_type="host",
        node_id="node-1",
        request_fingerprint="fp-1",
        created_by="admin",
        organization=3,
    )
    executed = {}

    class FakeExecutor:
        def __init__(self, node_id):
            executed["node_id"] = node_id

        def execute_local(self, command, timeout=60, shell=None, env=None):
            executed.update(command=command)
            return {"success": True, "result": "cpu value=1\nmem value=1", "error": ""}

    monkeypatch.setattr("apps.monitor.services.collect_detect.Executor", FakeExecutor)

    CollectDetectService.run_task(
        task.id,
        {
            "instance": {
                "config_id": "detect",
                "metric_type": ["cpu", "mem"],
            },
            "env": {},
        },
    )

    assert "[[inputs.cpu]]" in executed["command"]
    assert "[[inputs.mem]]" in executed["command"]
    assert executed["command"].count("[[outputs.file]]") == 1


@pytest.mark.django_db
def test_run_collect_detect_task_uses_windows_collector_and_powershell(monkeypatch):
    create_collect_detect_node(
        node_id="node-win",
        operating_system="windows",
        executable_path=r"C:\fusion-collectors\bin\telegraf.exe",
    )
    task = create_collect_detect_case(node_id="node-win")
    executed = {}

    class FakeExecutor:
        def __init__(self, node_id):
            executed["node_id"] = node_id

        def execute_local(self, command, timeout=60, shell=None, env=None):
            executed.update(command=command, shell=shell, env=env)
            return {"success": True, "result": "win_cpu value=1", "error": ""}

    monkeypatch.setattr("apps.monitor.services.collect_detect.Executor", FakeExecutor)
    result = CollectDetectService.run_task(task.id, {"instance": {}, "env": {}, "timeout": 30})

    assert result["success"] is True
    assert executed["node_id"] == "node-win"
    assert executed["shell"] == "powershell"
    assert r"C:\fusion-collectors\bin\telegraf.exe" in executed["command"]
    assert "/opt/fusion-collectors/bin/telegraf" not in executed["command"]


@pytest.mark.django_db
def test_run_collect_detect_task_fails_when_windows_collector_is_missing(monkeypatch):
    create_collect_detect_node(
        node_id="node-win-missing",
        operating_system="windows",
        executable_path=r"C:\fusion-collectors\bin\telegraf.exe",
        create_collector=False,
    )
    task = create_collect_detect_case(node_id="node-win-missing")
    executor_called = False

    class FakeExecutor:
        def __init__(self, node_id):
            nonlocal executor_called
            executor_called = True

    monkeypatch.setattr("apps.monitor.services.collect_detect.Executor", FakeExecutor)
    result = CollectDetectService.run_task(task.id, {"instance": {}, "env": {}})

    assert result["success"] is False
    assert "未找到适用的 Telegraf 采集器" in result["stderr"]
    assert executor_called is False


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("node_id", "operating_system", "expected_error"),
    [
        ("node-missing", None, "采集节点不存在"),
        ("node-unsupported", "darwin", "不支持的节点操作系统: darwin"),
    ],
)
def test_run_collect_detect_task_rejects_missing_or_unsupported_node(
    monkeypatch,
    node_id,
    operating_system,
    expected_error,
):
    if operating_system:
        create_collect_detect_node(
            node_id=node_id,
            operating_system=operating_system,
            executable_path="/opt/telegraf",
            create_collector=False,
        )
    task = create_collect_detect_case(node_id=node_id)
    executor_called = False

    class FakeExecutor:
        def __init__(self, executor_node_id):
            nonlocal executor_called
            executor_called = True

    monkeypatch.setattr("apps.monitor.services.collect_detect.Executor", FakeExecutor)
    result = CollectDetectService.run_task(task.id, {"instance": {}, "env": {}})

    assert result["success"] is False
    assert expected_error in result["stderr"]
    assert executor_called is False


@pytest.mark.django_db
def test_collect_detect_viewset_create_returns_task(monkeypatch):
    from apps.monitor.views.collect_detect import CollectDetectViewSet

    created = type(
        "Task",
        (),
        {
            "id": 9,
            "status": "pending",
            "monitor_plugin_id": 1,
            "monitor_object_id": 2,
            "collector": "Telegraf",
            "collect_type": "cpu",
            "node_id": "node-1",
        },
    )()
    calls = []

    def ensure_access(request, payload):
        calls.append(("access", payload["node_id"]))
        return {"current_team": 3}

    def create_task(payload, user, organization):
        calls.append(("create", payload["node_id"]))
        return created

    monkeypatch.setattr(
        "apps.monitor.views.collect_detect._ensure_collect_detect_access",
        ensure_access,
        raising=False,
    )
    monkeypatch.setattr(
        "apps.monitor.views.collect_detect.CollectDetectService.create_task",
        create_task,
    )
    request = RequestFactory().post(
        "/monitor/api/collect_detect/",
        data={"monitor_plugin_id": 1, "monitor_object_id": 2, "node_id": "node-1"},
        content_type="application/json",
    )
    request.user = type("User", (), {"username": "admin", "domain": "default", "is_superuser": True, "group_list": []})()
    request.COOKIES["current_team"] = "3"
    monkeypatch.setattr("apps.monitor.views.collect_detect.WebUtils.response_success", staticmethod(lambda data=None: data))
    monkeypatch.setattr("apps.monitor.views.collect_detect.log_operation", lambda *args, **kwargs: None)

    response = CollectDetectViewSet().create(request)

    assert response == {"task_id": 9, "status": "pending"}
    assert calls == [("access", "node-1"), ("create", "node-1")]


@pytest.mark.django_db
def test_create_collect_detect_task_caps_timeout(monkeypatch):
    plugin = MonitorPlugin.objects.create(
        name="MySQL",
        collector="Telegraf",
        collect_type="mysql",
        support_collect_detect=True,
    )
    dispatched = {}
    monkeypatch.setattr(
        "apps.monitor.tasks.collect_detect.run_collect_detect_task.delay",
        lambda task_id, runtime_payload: dispatched.update(task_id=task_id, runtime_payload=runtime_payload),
    )

    CollectDetectService.create_task(
        {
            "monitor_plugin_id": plugin.id,
            "monitor_object_id": 1,
            "node_id": "node-1",
            "timeout": 9999,
            "instance": {"host": "127.0.0.1"},
        },
        user=type("User", (), {"username": "admin"})(),
        organization=3,
    )

    assert dispatched["runtime_payload"]["timeout"] == 600


@pytest.mark.django_db
def test_collect_detect_viewset_retrieve_returns_task_result(monkeypatch):
    from apps.monitor.views.collect_detect import CollectDetectViewSet
    from apps.system_mgmt.models import Group

    team = Group.objects.create(name="collect-detect-retrieve", parent_id=0)

    task = CollectDetectTask.objects.create(
        status="failed",
        phase="execute_once",
        monitor_plugin_id=1,
        monitor_object_id=2,
        collector="Telegraf",
        collect_type="mysql",
        node_id="node-1",
        request_fingerprint="fp-1",
        created_by="admin",
        organization=team.id,
        result={"success": False, "stdout": "", "stderr": "authentication failed", "exit_code": 1},
    )
    request = RequestFactory().get(f"/monitor/api/collect_detect/{task.id}/")
    request.user = type("User", (), {"username": "admin", "domain": "default", "is_superuser": True, "group_list": []})()
    request.COOKIES["current_team"] = str(team.id)
    monkeypatch.setattr(
        "apps.core.utils.current_team_scope.SystemMgmt.get_authorized_groups_scoped",
        lambda *args, **kwargs: {"result": True, "data": [team.id]},
    )
    monkeypatch.setattr("apps.monitor.views.collect_detect.WebUtils.response_success", staticmethod(lambda data=None: data))

    response = CollectDetectViewSet().retrieve(request, pk=task.id)

    assert response["id"] == task.id
    assert response["status"] == "failed"
    assert response["result"]["stderr"] == "authentication failed"


@pytest.mark.django_db
def test_collect_detect_viewset_retrieve_hides_other_user_task(monkeypatch):
    from apps.monitor.views.collect_detect import CollectDetectViewSet
    from apps.system_mgmt.models import Group

    team = Group.objects.create(name="collect-detect-hide", parent_id=0)

    task = CollectDetectTask.objects.create(
        status="failed",
        phase="execute_once",
        monitor_plugin_id=1,
        monitor_object_id=2,
        collector="Telegraf",
        collect_type="mysql",
        node_id="node-1",
        request_fingerprint="fp-1",
        created_by="other",
        organization=team.id,
        result={"success": False, "stdout": "", "stderr": "authentication failed", "exit_code": 1},
    )
    request = RequestFactory().get(f"/monitor/api/collect_detect/{task.id}/")
    request.user = type("User", (), {"username": "admin", "domain": "default", "is_superuser": False, "group_list": []})()
    request.COOKIES["current_team"] = str(team.id)
    monkeypatch.setattr(
        "apps.core.utils.current_team_scope.SystemMgmt.get_authorized_groups_scoped",
        lambda *args, **kwargs: {"result": True, "data": [team.id]},
    )
    monkeypatch.setattr(
        "apps.monitor.views.collect_detect.WebUtils.response_error",
        staticmethod(lambda message, status_code=400: {"message": message, "status_code": status_code}),
    )

    response = CollectDetectViewSet().retrieve(request, pk=task.id)

    assert response == {"message": "任务不存在或无权访问", "status_code": 404}


def _detect_task(**kwargs):
    payload = {
        "status": "success",
        "phase": "parse_output",
        "monitor_plugin_id": 1,
        "monitor_object_id": 1,
        "collector": "Telegraf",
        "collect_type": "cpu",
        "node_id": "n1",
        "request_fingerprint": kwargs.pop("request_fingerprint", "fp-detect"),
        "created_by": "admin",
        "organization": 1,
        "finished_at": timezone.now(),
    }
    payload.update(kwargs)
    return CollectDetectTask.objects.create(**payload)


@pytest.mark.django_db
def test_purge_deletes_old_terminal_tasks_and_keeps_active_ones():
    from datetime import timedelta

    from django.utils import timezone

    now = timezone.now()
    stale = now - timedelta(days=31)
    fresh = now - timedelta(hours=1)
    stale_success = _detect_task(status="success", finished_at=stale, request_fingerprint="stale-success")
    stale_failed = _detect_task(status="failed", finished_at=stale, request_fingerprint="stale-failed")
    fresh_success = _detect_task(status="success", finished_at=fresh, request_fingerprint="fresh-success")
    running = _detect_task(status="running", finished_at=stale, request_fingerprint="running")
    pending = _detect_task(status="pending", finished_at=None, request_fingerprint="pending")

    deleted = CollectDetectService.purge_terminal_tasks(now=now)

    assert deleted == 2
    remaining = set(CollectDetectTask.objects.values_list("id", flat=True))
    assert remaining == {fresh_success.id, running.id, pending.id}
    assert stale_success.id not in remaining
    assert stale_failed.id not in remaining


@pytest.mark.django_db
def test_purge_respects_batch_size(settings):
    from datetime import timedelta

    from django.utils import timezone

    now = timezone.now()
    stale = now - timedelta(days=31)
    first = _detect_task(status="success", finished_at=stale, request_fingerprint="batch-1")
    second = _detect_task(status="failed", finished_at=stale, request_fingerprint="batch-2")
    settings.COLLECT_DETECT_TASK_CLEANUP_BATCH_SIZE = 1

    deleted = CollectDetectService.purge_terminal_tasks(now=now)

    assert deleted == 1
    assert CollectDetectTask.objects.filter(id__in=[first.id, second.id]).count() == 1


@pytest.mark.django_db
def test_purge_can_be_disabled(settings):
    from datetime import timedelta

    from django.utils import timezone

    now = timezone.now()
    stale = now - timedelta(days=31)
    task = _detect_task(status="success", finished_at=stale, request_fingerprint="disabled")
    settings.COLLECT_DETECT_TASK_CLEANUP_ENABLED = False

    deleted = CollectDetectService.purge_terminal_tasks(now=now)

    assert deleted == 0
    assert CollectDetectTask.objects.filter(id=task.id).exists()


def test_stdout_has_influx_metrics_skips_comments_and_accepts_windows_counters():
    assert stdout_has_influx_metrics("") is False
    assert stdout_has_influx_metrics("\n# comment\n\n") is False
    assert stdout_has_influx_metrics("not a metric line") is False
    assert stdout_has_influx_metrics("cpu,host=node usage_idle=99.1 1710000000") is True
    assert stdout_has_influx_metrics("ping,url=down result_code=4i,average_response_ms=0") is True
    assert stdout_has_influx_metrics("procstat,process_name=nginx running=0i") is True
    windows = r"win_perf_counters,objectname=Network\ Interface Bytes\ Received/sec=12i"
    assert stdout_has_influx_metrics(windows) is True


def test_inject_formal_config_vars_sets_node_id_and_default_interval():
    class _Objects:
        def all(self):
            return self

        def order_by(self, *_args):
            return self

        def first(self):
            return None

    plugin = type(
        "Plugin",
        (),
        {
            "id": 7,
            "template_id": "",
            "template_type": "builtin",
            "collect_type": "http",
            "collector": "Telegraf",
            "monitor_object": _Objects(),
        },
    )()
    node = type("Node", (), {"id": "node-9", "operating_system": "linux"})()

    context = CollectDetectService._inject_formal_config_vars(plugin, {"host": "10.0.0.8"}, node=node)

    assert context["node_id"] == "node-9"
    assert context["interval"] == 60


class _FakeExecutor:
    def __init__(self, node_id, executed, result=None, error=None):
        executed["node_id"] = node_id
        self._executed = executed
        self._result = result
        self._error = error

    def execute_local(self, command, timeout=60, shell=None, env=None):
        self._executed.update(command=command, timeout=timeout, shell=shell, env=env, called=True)
        if self._error is not None:
            raise self._error
        return self._result


def _bind_executor(monkeypatch, executed, result=None, error=None):
    def factory(node_id):
        return _FakeExecutor(node_id, executed, result=result, error=error)

    monkeypatch.setattr("apps.monitor.services.collect_detect.Executor", factory)


def _prepare_detect_task(*, node_id, plugin_name, collect_type, templates, task_fingerprint):
    create_collect_detect_node(
        node_id=node_id,
        operating_system="linux",
        executable_path="/opt/fusion-collectors/bin/telegraf",
    )
    plugin = MonitorPlugin.objects.create(
        name=plugin_name,
        collector="Telegraf",
        collect_type=collect_type,
        support_collect_detect=True,
    )
    for config_type, content in templates:
        MonitorPluginConfigTemplate.objects.create(
            plugin=plugin,
            type=config_type,
            config_type=config_type,
            file_type="toml",
            content=content,
        )
    task = CollectDetectTask.objects.create(
        status="pending",
        phase="validate",
        monitor_plugin_id=plugin.id,
        monitor_object_id=1,
        collector="Telegraf",
        collect_type=collect_type,
        node_id=node_id,
        request_fingerprint=task_fingerprint,
        created_by="admin",
        organization=3,
        request_snapshot={"env": {}, "instance": {}},
    )
    return plugin, task


@pytest.mark.django_db
def test_collect_detect_injects_only_referenced_region_env_and_redacts_secrets(monkeypatch, collect_detect_region_env):
    collect_detect_region_env.region = {
        "STARGAZER_URL": "http://stargazer.internal",
        "SECRET_TOKEN": "region-secret-xyz",
        "REGION_NAME": "ap-guangzhou",
        "FLAG": "1",
        "NODE_SERVER_URL": "http://public.example",
        "NULLY": "bad\x00value",
        "OPAQUE_CRED": "opaque-region-secret",
        "SWITCH": "1",
    }
    collect_detect_region_env.public = {
        "NODE_SERVER_URL": "http://public.example",
        "REGION_NAME": "ap-guangzhou",
        "FLAG": "1",
    }
    _plugin, task = _prepare_detect_task(
        node_id="node-region",
        plugin_name="HostRemote",
        collect_type="http",
        templates=[
            (
                "host",
                "\n".join(
                    [
                        "[[inputs.prometheus]]",
                        '  urls = ["${STARGAZER_URL}/api"]',
                        '  token = "${SECRET_TOKEN}"',
                        '  opaque = "${OPAQUE_CRED}"',
                        '  flag = "${FLAG}"',
                        '  switch = "${SWITCH}"',
                        '  broken = "${NULLY}"',
                        "",
                    ]
                ),
            )
        ],
        task_fingerprint="fp-region",
    )
    executed = {"called": False}
    stdout = "up,region=ap-guangzhou value=1,switch=1\nnote region-secret-xyz opaque-region-secret http://public.example"
    _bind_executor(monkeypatch, executed, result={"success": True, "result": stdout, "error": ""})

    result = CollectDetectService.run_task(
        task.id,
        {
            "instance": {"config_id": "detect"},
            "env": {
                "STARGAZER_URL": "http://evil.example",
                "FLAG": "from-request",
                "CUSTOM": "kept",
            },
            "timeout": 30,
        },
    )

    task.refresh_from_db()
    assert executed["called"] is True
    assert executed["env"]["STARGAZER_URL"] == "http://stargazer.internal"
    assert executed["env"]["FLAG"] == "1"
    assert executed["env"]["SECRET_TOKEN"] == "region-secret-xyz"
    assert executed["env"]["CUSTOM"] == "kept"
    assert "NULLY" not in executed["env"]
    assert "REGION_NAME" not in executed["env"]
    assert "NODE_SERVER_URL" not in executed["env"]
    assert executed["env"]["OPAQUE_CRED"] == "opaque-region-secret"
    assert executed["env"]["SWITCH"] == "1"
    assert "region-secret-xyz" not in result["stdout"]
    assert "opaque-region-secret" not in result["stdout"]
    assert "ap-guangzhou" in result["stdout"]
    assert "value=1" in result["stdout"]
    assert "switch=1" in result["stdout"]
    assert "http://public.example" in result["stdout"]
    assert result["has_metrics"] is True
    assert "warning_code" not in result
    assert "region-secret-xyz" not in str(task.request_snapshot)
    assert "http://stargazer.internal" not in str(task.request_snapshot)
    assert collect_detect_region_env.calls


@pytest.mark.django_db
def test_collect_detect_blocks_missing_stargazer_before_execute(monkeypatch, collect_detect_region_env):
    collect_detect_region_env.region = {"FLAG": "1"}
    collect_detect_region_env.public = {"FLAG": "1"}
    _plugin, task = _prepare_detect_task(
        node_id="node-missing-sg",
        plugin_name="NeedsStargazer",
        collect_type="http",
        templates=[("host", 'urls = ["${STARGAZER_URL}/metrics"]\n')],
        task_fingerprint="fp-missing-sg",
    )
    executed = {"called": False}
    _bind_executor(monkeypatch, executed, result={"success": True, "result": "up value=1", "error": ""})

    result = CollectDetectService.run_task(
        task.id,
        {"instance": {"config_id": "detect"}, "env": {"STARGAZER_URL": "http://evil.example"}, "timeout": 30},
    )

    task.refresh_from_db()
    assert executed["called"] is False
    assert result["success"] is False
    assert task.status == "failed"
    assert task.error_message == MISSING_STARGAZER_URL_MESSAGE


@pytest.mark.django_db
def test_collect_detect_treats_blank_stargazer_url_as_missing(monkeypatch, collect_detect_region_env):
    collect_detect_region_env.region = {"STARGAZER_URL": "   "}
    collect_detect_region_env.public = {}
    _plugin, task = _prepare_detect_task(
        node_id="node-blank-sg",
        plugin_name="BlankStargazer",
        collect_type="http",
        templates=[("host", 'urls = ["${STARGAZER_URL}/metrics"]\n')],
        task_fingerprint="fp-blank-sg",
    )
    executed = {"called": False}
    _bind_executor(monkeypatch, executed, result={"success": True, "result": "up value=1", "error": ""})

    result = CollectDetectService.run_task(task.id, {"instance": {"config_id": "detect"}, "env": {}, "timeout": 30})

    task.refresh_from_db()
    assert executed["called"] is False
    assert result["success"] is False
    assert task.error_message == MISSING_STARGAZER_URL_MESSAGE


@pytest.mark.django_db
def test_collect_detect_blocks_when_region_env_cannot_be_read(monkeypatch, collect_detect_region_env):
    collect_detect_region_env.error = RuntimeError("nats down region-secret-xyz")
    _plugin, task = _prepare_detect_task(
        node_id="node-region-down",
        plugin_name="RegionDown",
        collect_type="http",
        templates=[("host", 'urls = ["${STARGAZER_URL}/metrics"]\n')],
        task_fingerprint="fp-region-down",
    )
    executed = {"called": False}
    _bind_executor(monkeypatch, executed)

    result = CollectDetectService.run_task(task.id, {"instance": {}, "env": {}, "timeout": 30})

    assert executed["called"] is False
    assert result["stderr"] == REGION_ENV_UNAVAILABLE_MESSAGE
    assert "region-secret-xyz" not in result["stderr"]


@pytest.mark.django_db
def test_collect_detect_except_branch_redacts_region_and_instance_secrets(monkeypatch, collect_detect_region_env):
    collect_detect_region_env.region = {
        "STARGAZER_URL": "http://stargazer.internal",
        "SECRET_TOKEN": "region-secret-xyz",
    }
    collect_detect_region_env.public = {}
    _plugin, task = _prepare_detect_task(
        node_id="node-except",
        plugin_name="ExceptRedact",
        collect_type="http",
        templates=[("host", 'urls = ["${STARGAZER_URL}"]\n  token = "${SECRET_TOKEN}"\n')],
        task_fingerprint="fp-except",
    )
    executed = {"called": False}
    _bind_executor(
        monkeypatch,
        executed,
        error=RuntimeError("boom region-secret-xyz and top-secret"),
    )

    result = CollectDetectService.run_task(
        task.id,
        {
            "instance": {"config_id": "detect", "password": "top-secret"},
            "env": {},
            "timeout": 30,
        },
    )

    task.refresh_from_db()
    assert executed["called"] is True
    assert "region-secret-xyz" not in result["stderr"]
    assert "top-secret" not in result["stderr"]
    assert "region-secret-xyz" not in task.error_message
    assert "top-secret" not in task.error_message
    assert task.status == "failed"


@pytest.mark.django_db
def test_collect_detect_passes_all_env_prefix_fields_and_redacts_sensitive_ones(monkeypatch, collect_detect_region_env):
    collect_detect_region_env.region = {}
    collect_detect_region_env.public = {}
    _plugin, task = _prepare_detect_task(
        node_id="node-env",
        plugin_name="EnvPass",
        collect_type="cpu",
        templates=[("cpu", '[[inputs.cpu]]\n  interval = "{{ interval }}s"\n')],
        task_fingerprint="fp-env",
    )
    executed = {"called": False}
    _bind_executor(
        monkeypatch,
        executed,
        result={
            "success": True,
            "result": "cpu,region=ap-guangzhou usage=1",
            "error": "leak ak-secret-value community-secret",
        },
    )

    result = CollectDetectService.run_task(
        task.id,
        {
            "instance": {
                "config_id": "detect",
                "ENV_API_KEY": "ak-secret-value",
                "ENV_REGION": "ap-guangzhou",
                "ENV_COMMUNITY": "community-secret",
            },
            "env": {},
            "timeout": 30,
        },
    )

    assert executed["env"]["API_KEY__detect"] == "ak-secret-value"
    assert executed["env"]["REGION__detect"] == "ap-guangzhou"
    assert executed["env"]["COMMUNITY__detect"] == "community-secret"
    assert "ak-secret-value" not in result["stderr"]
    assert "community-secret" not in result["stderr"]
    assert "ap-guangzhou" in result["stdout"]
    assert 'interval = "60s"' in executed["command"]
    assert 'interval = "s"' not in executed["command"]


@pytest.mark.django_db
def test_collect_detect_renders_every_selected_metric_type(monkeypatch):
    _plugin, task = _prepare_detect_task(
        node_id="node-metrics",
        plugin_name="MultiMetric",
        collect_type="host",
        templates=[
            ("cpu", "[[inputs.cpu]]\n"),
            ("mem", "[[inputs.mem]]\n"),
            ("disk", "[[inputs.disk]]\n"),
        ],
        task_fingerprint="fp-metrics",
    )
    executed = {"called": False}
    _bind_executor(
        monkeypatch,
        executed,
        result={"success": True, "result": "cpu value=1\nmem value=1", "error": ""},
    )

    CollectDetectService.run_task(
        task.id,
        {"instance": {"config_id": "detect", "metric_type": ["cpu", "mem"]}, "env": {}},
    )

    assert "[[inputs.cpu]]" in executed["command"]
    assert "[[inputs.mem]]" in executed["command"]
    assert "[[inputs.disk]]" not in executed["command"]
    assert 'ansible_node_id = "node-metrics"' not in executed["command"]


@pytest.mark.django_db
def test_collect_detect_node_id_and_probe_metrics_stay_success(monkeypatch, collect_detect_region_env):
    collect_detect_region_env.region = {"STARGAZER_URL": "http://stargazer.internal"}
    collect_detect_region_env.public = {}
    _plugin, task = _prepare_detect_task(
        node_id="node-remote",
        plugin_name="RemoteHost",
        collect_type="http",
        templates=[
            (
                "host",
                '[[inputs.prometheus]]\n  urls = ["${STARGAZER_URL}/api"]\n  ansible_node_id = "{{ node_id }}"\n',
            )
        ],
        task_fingerprint="fp-node",
    )
    executed = {"called": False}
    _bind_executor(
        monkeypatch,
        executed,
        result={"success": True, "result": "ping,url=down result_code=4i", "error": ""},
    )

    result = CollectDetectService.run_task(task.id, {"instance": {"config_id": "detect"}, "env": {}, "timeout": 30})

    task.refresh_from_db()
    assert 'ansible_node_id = "node-remote"' in executed["command"]
    assert result["has_metrics"] is True
    assert task.status == "success"
    assert task.error_message == ""
    assert "warning_code" not in result


@pytest.mark.django_db
def test_collect_detect_empty_metrics_stays_success_with_warning(monkeypatch):
    _plugin, task = _prepare_detect_task(
        node_id="node-empty",
        plugin_name="EmptyMetrics",
        collect_type="cpu",
        templates=[("cpu", "[[inputs.cpu]]\n")],
        task_fingerprint="fp-empty",
    )
    executed = {"called": False}
    _bind_executor(monkeypatch, executed, result={"success": True, "result": "\n# no metrics\n", "error": "", "exit_code": 0})

    result = CollectDetectService.run_task(task.id, {"instance": {}, "env": {}, "timeout": 30})

    task.refresh_from_db()
    assert task.status == "success"
    assert result["has_metrics"] is False
    assert result["warning_code"] == "empty_metrics"
    assert task.error_message == EMPTY_METRICS_MESSAGE
    windows_task = CollectDetectTask.objects.create(
        status="pending",
        phase="validate",
        monitor_plugin_id=task.monitor_plugin_id,
        monitor_object_id=1,
        collector="Telegraf",
        collect_type="cpu",
        node_id="node-empty",
        request_fingerprint="fp-win",
        created_by="admin",
        organization=3,
    )
    windows_line = "win_perf_counters,objectname=Network\\ Interface Bytes\\ Received/sec=12i"
    _bind_executor(monkeypatch, executed, result={"success": True, "result": windows_line, "error": ""})
    windows_result = CollectDetectService.run_task(windows_task.id, {"instance": {}, "env": {}, "timeout": 30})
    assert windows_result["has_metrics"] is True
    assert "warning_code" not in windows_result


@pytest.mark.django_db
def test_collect_detect_maps_auth_unreachable_and_nats_timeout(monkeypatch, collect_detect_region_env):
    collect_detect_region_env.region = {"STARGAZER_URL": "http://stargazer.internal"}
    _plugin, auth_task = _prepare_detect_task(
        node_id="node-auth",
        plugin_name="AuthHttp",
        collect_type="http",
        templates=[("host", 'urls = ["${STARGAZER_URL}/metrics"]\n')],
        task_fingerprint="fp-auth",
    )
    executed = {"called": False}
    _bind_executor(
        monkeypatch,
        executed,
        result={"success": False, "result": "", "error": "HTTP/1.1 401 Unauthorized", "exit_code": 1},
    )
    auth_result = CollectDetectService.run_task(auth_task.id, {"instance": {}, "env": {}, "timeout": 45})
    auth_task.refresh_from_db()
    assert auth_task.status == "failed"
    assert auth_result["stderr"]
    assert auth_task.error_message == AUTH_REJECTED_MESSAGE

    unreachable_task = CollectDetectTask.objects.create(
        status="pending",
        phase="validate",
        monitor_plugin_id=auth_task.monitor_plugin_id,
        monitor_object_id=1,
        collector="Telegraf",
        collect_type="http",
        node_id="node-auth",
        request_fingerprint="fp-unreachable",
        created_by="admin",
        organization=3,
    )
    _bind_executor(
        monkeypatch,
        executed,
        result={"success": False, "result": "", "error": "dial tcp 10.0.0.8:443: connection refused", "exit_code": 1},
    )
    CollectDetectService.run_task(unreachable_task.id, {"instance": {}, "env": {}, "timeout": 45})
    unreachable_task.refresh_from_db()
    assert unreachable_task.error_message == STARGAZER_UNREACHABLE_MESSAGE
    assert unreachable_task.status == "failed"

    timeout_task = CollectDetectTask.objects.create(
        status="pending",
        phase="validate",
        monitor_plugin_id=auth_task.monitor_plugin_id,
        monitor_object_id=1,
        collector="Telegraf",
        collect_type="http",
        node_id="node-auth",
        request_fingerprint="fp-timeout",
        created_by="admin",
        organization=3,
    )
    _bind_executor(monkeypatch, executed, error=RpcTimeoutError("local.execute", "execute", 45))
    timeout_result = CollectDetectService.run_task(timeout_task.id, {"instance": {}, "env": {}, "timeout": 45})
    timeout_task.refresh_from_db()
    assert timeout_task.status == "failed"
    assert timeout_task.error_message == probe_timeout_message(45)
    assert timeout_result["stderr"] == probe_timeout_message(45)
    assert "rpc.request_timeout" not in timeout_result["stderr"]

    probe_task = CollectDetectTask.objects.create(
        status="pending",
        phase="validate",
        monitor_plugin_id=auth_task.monitor_plugin_id,
        monitor_object_id=1,
        collector="Telegraf",
        collect_type="http",
        node_id="node-auth",
        request_fingerprint="fp-probe-auth",
        created_by="admin",
        organization=3,
    )
    probe_plugin = MonitorPlugin.objects.create(
        name="WebsiteProbe",
        collector="Telegraf",
        collect_type="web",
        support_collect_detect=True,
    )
    MonitorPluginConfigTemplate.objects.create(
        plugin=probe_plugin,
        type="web",
        config_type="web",
        file_type="toml",
        content="[[inputs.http_response]]\n",
    )
    probe_task.monitor_plugin_id = probe_plugin.id
    probe_task.collect_type = "web"
    probe_task.save(update_fields=["monitor_plugin_id", "collect_type", "updated_at"])
    _bind_executor(
        monkeypatch,
        executed,
        result={
            "success": True,
            "result": "http_response,server=example result_code=0i",
            "error": "HTTP/1.1 401 Unauthorized",
            "exit_code": 0,
        },
    )
    probe_result = CollectDetectService.run_task(probe_task.id, {"instance": {}, "env": {}, "timeout": 30})
    probe_task.refresh_from_db()
    assert probe_result["has_metrics"] is True
    assert probe_task.status == "success"
    assert probe_task.error_message == ""
    assert "warning_code" not in probe_result


@pytest.mark.django_db
def test_create_collect_detect_task_limits_inflight_per_node(monkeypatch):
    plugin = MonitorPlugin.objects.create(
        name="BusyNode",
        collector="Telegraf",
        collect_type="cpu",
        support_collect_detect=True,
    )
    monkeypatch.setattr(
        "apps.monitor.tasks.collect_detect.run_collect_detect_task.delay",
        lambda task_id, runtime_payload: None,
    )
    for index in range(2):
        CollectDetectTask.objects.create(
            status="running" if index else "pending",
            phase="execute_once",
            monitor_plugin_id=plugin.id,
            monitor_object_id=1,
            collector="Telegraf",
            collect_type="cpu",
            node_id="node-busy",
            request_fingerprint=f"fp-busy-{index}",
            created_by="admin",
            organization=3,
        )

    with pytest.raises(Throttled, match="2 个") as raised:
        CollectDetectService.create_task(
            {
                "monitor_plugin_id": plugin.id,
                "monitor_object_id": 1,
                "node_id": "node-busy",
                "instance": {"host": "127.0.0.1"},
            },
            user=type("User", (), {"username": "admin"})(),
            organization=3,
        )
    assert raised.value.status_code == 429
    assert str(raised.value.detail) == NODE_DETECT_BUSY_MESSAGE


def _detect_user():
    return type("User", (), {"username": "admin"})()


def _silence_detect_dispatch(monkeypatch):
    monkeypatch.setattr(
        "apps.monitor.tasks.collect_detect.run_collect_detect_task.delay",
        lambda task_id, runtime_payload: None,
    )


def _create_cpu_plugin(name):
    return MonitorPlugin.objects.create(
        name=name,
        collector="Telegraf",
        collect_type="cpu",
        support_collect_detect=True,
    )


@pytest.mark.django_db
def test_node_detect_lock_contention_retries_then_creates(monkeypatch):
    plugin = _create_cpu_plugin("LockRetry")
    _silence_detect_dispatch(monkeypatch)
    calls = {"n": 0}

    def add(key, value, timeout=None):
        calls["n"] += 1
        return calls["n"] >= 2

    sleeps = []
    monkeypatch.setattr("apps.monitor.services.collect_detect.cache.add", add)
    monkeypatch.setattr(
        "apps.monitor.services.collect_detect._lock_retry_sleep",
        lambda seconds: sleeps.append(seconds),
    )

    task = CollectDetectService.create_task(
        {
            "monitor_plugin_id": plugin.id,
            "monitor_object_id": 1,
            "node_id": "node-lock-retry",
            "instance": {"host": "10.1.0.1"},
        },
        user=_detect_user(),
        organization=3,
    )

    assert task.status == "pending"
    assert calls["n"] == 2
    assert sleeps == [0.05]


@pytest.mark.django_db
def test_node_detect_lock_contention_falls_back_without_false_busy(monkeypatch):
    plugin = _create_cpu_plugin("LockFallback")
    _silence_detect_dispatch(monkeypatch)
    calls = {"n": 0}

    def add(key, value, timeout=None):
        calls["n"] += 1
        return False

    monkeypatch.setattr("apps.monitor.services.collect_detect.cache.add", add)
    monkeypatch.setattr("apps.monitor.services.collect_detect._lock_retry_sleep", lambda seconds: None)
    CollectDetectTask.objects.create(
        status="running",
        phase="execute_once",
        monitor_plugin_id=plugin.id,
        monitor_object_id=1,
        collector="Telegraf",
        collect_type="cpu",
        node_id="node-lock-fallback",
        request_fingerprint="fp-live",
        created_by="admin",
        organization=3,
        request_snapshot={"timeout": 60},
    )

    task = CollectDetectService.create_task(
        {
            "monitor_plugin_id": plugin.id,
            "monitor_object_id": 1,
            "node_id": "node-lock-fallback",
            "instance": {"host": "10.1.0.2"},
        },
        user=_detect_user(),
        organization=3,
    )

    assert task.id
    assert calls["n"] == 4


@pytest.mark.django_db
def test_node_detect_lock_fallback_still_rejects_real_capacity(monkeypatch):
    plugin = _create_cpu_plugin("LockFull")
    _silence_detect_dispatch(monkeypatch)
    monkeypatch.setattr("apps.monitor.services.collect_detect.cache.add", lambda *args, **kwargs: False)
    monkeypatch.setattr("apps.monitor.services.collect_detect._lock_retry_sleep", lambda seconds: None)
    for index in range(2):
        CollectDetectTask.objects.create(
            status="pending",
            phase="validate",
            monitor_plugin_id=plugin.id,
            monitor_object_id=1,
            collector="Telegraf",
            collect_type="cpu",
            node_id="node-lock-full",
            request_fingerprint=f"fp-full-{index}",
            created_by="admin",
            organization=3,
            request_snapshot={"timeout": 60},
        )

    with pytest.raises(Throttled) as raised:
        CollectDetectService.create_task(
            {
                "monitor_plugin_id": plugin.id,
                "monitor_object_id": 1,
                "node_id": "node-lock-full",
                "instance": {"host": "10.1.0.4"},
            },
            user=_detect_user(),
            organization=3,
        )
    assert raised.value.status_code == 429


def test_node_detect_busy_response_status_is_429():
    request = RequestFactory().post("/monitor/api/collect_detect/")
    response = AppExceptionMiddleware(lambda req: None).process_exception(
        request,
        Throttled(detail=NODE_DETECT_BUSY_MESSAGE),
    )
    assert response.status_code == 429
    assert json.loads(response.content)["message"] == NODE_DETECT_BUSY_MESSAGE


@pytest.mark.django_db
def test_inflight_count_ignores_tasks_past_timeout_grace(monkeypatch):
    plugin = _create_cpu_plugin("StaleInflight")
    _silence_detect_dispatch(monkeypatch)
    node_id = "node-stale"
    fresh = CollectDetectTask.objects.create(
        status="running",
        phase="execute_once",
        monitor_plugin_id=plugin.id,
        monitor_object_id=1,
        collector="Telegraf",
        collect_type="cpu",
        node_id=node_id,
        request_fingerprint="fp-fresh",
        created_by="admin",
        organization=3,
        request_snapshot={"timeout": 60},
    )
    stale = CollectDetectTask.objects.create(
        status="running",
        phase="execute_once",
        monitor_plugin_id=plugin.id,
        monitor_object_id=1,
        collector="Telegraf",
        collect_type="cpu",
        node_id=node_id,
        request_fingerprint="fp-stale",
        created_by="admin",
        organization=3,
        request_snapshot={"timeout": 60},
    )
    expired = timezone.now() - timedelta(seconds=60 + 8 + 5)
    CollectDetectTask.objects.filter(id=stale.id).update(created_at=expired, started_at=expired)

    created = CollectDetectService.create_task(
        {
            "monitor_plugin_id": plugin.id,
            "monitor_object_id": 1,
            "node_id": node_id,
            "instance": {"host": "10.2.0.1"},
        },
        user=_detect_user(),
        organization=3,
    )
    assert created.status == "pending"
    fresh.refresh_from_db()
    assert fresh.status == "running"
    with pytest.raises(Throttled):
        CollectDetectService.create_task(
            {
                "monitor_plugin_id": plugin.id,
                "monitor_object_id": 1,
                "node_id": node_id,
                "instance": {"host": "10.2.0.2"},
            },
            user=_detect_user(),
            organization=3,
        )


@pytest.mark.django_db
def test_http_collect_detect_defaults_to_120_seconds(monkeypatch):
    http_plugin = MonitorPlugin.objects.create(
        name="HttpCloud",
        collector="Telegraf",
        collect_type="http",
        support_collect_detect=True,
    )
    cpu_plugin = MonitorPlugin.objects.create(
        name="CpuLocal",
        collector="Telegraf",
        collect_type="cpu",
        support_collect_detect=True,
    )
    dispatched = []
    monkeypatch.setattr(
        "apps.monitor.tasks.collect_detect.run_collect_detect_task.delay",
        lambda task_id, runtime_payload: dispatched.append(runtime_payload["timeout"]),
    )
    user = type("User", (), {"username": "admin"})()
    CollectDetectService.create_task(
        {"monitor_plugin_id": http_plugin.id, "monitor_object_id": 1, "node_id": "node-http", "instance": {"host": "10.0.0.1"}},
        user=user,
        organization=3,
    )
    CollectDetectService.create_task(
        {"monitor_plugin_id": cpu_plugin.id, "monitor_object_id": 1, "node_id": "node-cpu", "instance": {"host": "10.0.0.2"}},
        user=user,
        organization=3,
    )
    CollectDetectService.create_task(
        {
            "monitor_plugin_id": http_plugin.id,
            "monitor_object_id": 1,
            "node_id": "node-http-cap",
            "timeout": 9999,
            "instance": {"host": "10.0.0.3"},
        },
        user=user,
        organization=3,
    )

    assert dispatched == [HTTP_DEFAULT_TIMEOUT_SECONDS, 60, 600]


def _telegraf_detect_config(command: str) -> str:
    marker = "BK_LITE_TELEGRAF_PREFLIGHT_EOF"
    start = command.index(f"<<'{marker}'\n") + len(f"<<'{marker}'\n")
    end = command.index(f"\n{marker}\n", start)
    return command[start:end]


def _assert_detect_header(config: str):
    parsed = tomllib.loads(config)
    prometheus = parsed["inputs"]["prometheus"]
    assert prometheus[0]["http_headers"]["X-Collect-Detect"] == "true"
    return parsed


def test_inject_stargazer_collect_detect_header_covers_monitor_url_shapes():
    subtable = """[[inputs.prometheus]]
    urls = ["${STARGAZER_URL}/api/monitor/vmware/metrics"]
    [inputs.prometheus.http_headers]
        username = "collector"
        password = "${PASSWORD__cfg}"
"""
    inline = """[[inputs.prometheus]]
    urls = ["${STARGAZER_URL}/api/enterprise/monitor/db/metrics"]
    http_headers = { username = "collector", password = "secret" }
"""
    missing = """[[inputs.prometheus]]
    urls = ["${STARGAZER_URL}/api/enterprise/monitor/host/metrics"]
    interval = "60s"
[[inputs.cpu]]
    percpu = false
"""
    dotted = """[[inputs.prometheus]]
    urls = ["${STARGAZER_URL}/api/monitor/qcloud/metrics"]
    http_headers.username = "collector"
"""
    multiline = """[[inputs.prometheus]]
    urls = ["${STARGAZER_URL}/api/monitor/host/metrics"]
    http_headers = {
        host = "10.0.0.8",
    }
"""

    subtable_once = inject_stargazer_collect_detect_header(subtable)
    subtable_parsed = _assert_detect_header(subtable_once)
    assert subtable_parsed["inputs"]["prometheus"][0]["http_headers"]["username"] == "collector"
    assert subtable_parsed["inputs"]["prometheus"][0]["http_headers"]["password"] == "${PASSWORD__cfg}"
    assert inject_stargazer_collect_detect_header(subtable_once) == subtable_once

    inline_parsed = _assert_detect_header(inject_stargazer_collect_detect_header(inline))
    assert inline_parsed["inputs"]["prometheus"][0]["http_headers"]["password"] == "secret"

    missing_text = inject_stargazer_collect_detect_header(missing)
    missing_parsed = _assert_detect_header(missing_text)
    assert missing_parsed["inputs"]["cpu"][0]["percpu"] is False
    assert "X-Collect-Detect" not in missing_text.split("[[inputs.cpu]]", 1)[1]

    dotted_parsed = tomllib.loads(inject_stargazer_collect_detect_header(dotted))
    assert dotted_parsed["inputs"]["prometheus"][0]["http_headers"]["X-Collect-Detect"] == "true"
    assert dotted_parsed["inputs"]["prometheus"][0]["http_headers"]["username"] == "collector"

    multiline_parsed = _assert_detect_header(inject_stargazer_collect_detect_header(multiline))
    assert multiline_parsed["inputs"]["prometheus"][0]["http_headers"]["host"] == "10.0.0.8"


def test_inject_stargazer_collect_detect_header_skips_non_stargazer_templates():
    cpu = "[[inputs.cpu]]\n  percpu = true\n"
    exporter = '[[inputs.prometheus]]\n  urls = ["http://127.0.0.1:9100/metrics"]\n'
    other_stargazer = '[[inputs.prometheus]]\n  urls = ["${STARGAZER_URL}/api"]\n'
    assert inject_stargazer_collect_detect_header(cpu) == cpu
    assert inject_stargazer_collect_detect_header(exporter) == exporter
    assert inject_stargazer_collect_detect_header(other_stargazer) == other_stargazer
    assert "X-Collect-Detect" not in inject_stargazer_collect_detect_header(cpu + "\n" + exporter)


@pytest.mark.django_db
def test_collect_detect_run_injects_header_only_for_stargazer_monitor_templates(monkeypatch, collect_detect_region_env):
    collect_detect_region_env.region = {"STARGAZER_URL": "http://stargazer.internal"}
    collect_detect_region_env.public = {}
    _plugin, monitor_task = _prepare_detect_task(
        node_id="node-sg-header",
        plugin_name="StargazerVmware",
        collect_type="http",
        templates=[
            (
                "vmware",
                "\n".join(
                    [
                        "[[inputs.prometheus]]",
                        '  urls = ["${STARGAZER_URL}/api/monitor/vmware/metrics"]',
                        "  [inputs.prometheus.http_headers]",
                        '    host = "{{ host }}"',
                        "",
                    ]
                ),
            )
        ],
        task_fingerprint="fp-sg-header",
    )
    executed = {"called": False}
    _bind_executor(monkeypatch, executed, result={"success": True, "result": "vmware_up value=1", "error": ""})

    CollectDetectService.run_task(
        monitor_task.id,
        {"instance": {"config_id": "detect", "host": "vcenter.local"}, "env": {}, "timeout": 30},
    )

    command = executed["command"]
    config = _telegraf_detect_config(command)
    parsed = tomllib.loads(config)
    headers = parsed["inputs"]["prometheus"][0]["http_headers"]
    assert headers["X-Collect-Detect"] == "true"
    assert headers["host"] == "vcenter.local"
    assert "${STARGAZER_URL}/api/monitor/vmware/metrics" in config

    enterprise_task = CollectDetectTask.objects.create(
        status="pending",
        phase="validate",
        monitor_plugin_id=monitor_task.monitor_plugin_id,
        monitor_object_id=1,
        collector="Telegraf",
        collect_type="http",
        node_id="node-sg-header",
        request_fingerprint="fp-sg-enterprise",
        created_by="admin",
        organization=3,
    )
    MonitorPluginConfigTemplate.objects.filter(plugin_id=monitor_task.monitor_plugin_id).update(
        content='[[inputs.prometheus]]\n  urls = ["${STARGAZER_URL}/api/enterprise/monitor/db/metrics"]\n'
    )
    CollectDetectService.run_task(enterprise_task.id, {"instance": {"config_id": "detect"}, "env": {}, "timeout": 30})
    enterprise_config = _telegraf_detect_config(executed["command"])
    enterprise_parsed = tomllib.loads(enterprise_config)
    assert enterprise_parsed["inputs"]["prometheus"][0]["http_headers"]["X-Collect-Detect"] == "true"

    cpu_task = CollectDetectTask.objects.create(
        status="pending",
        phase="validate",
        monitor_plugin_id=monitor_task.monitor_plugin_id,
        monitor_object_id=1,
        collector="Telegraf",
        collect_type="http",
        node_id="node-sg-header",
        request_fingerprint="fp-sg-cpu",
        created_by="admin",
        organization=3,
    )
    MonitorPluginConfigTemplate.objects.filter(plugin_id=monitor_task.monitor_plugin_id).update(content="[[inputs.cpu]]\n  percpu = true\n")
    CollectDetectService.run_task(cpu_task.id, {"instance": {"config_id": "detect"}, "env": {}, "timeout": 30})
    assert "X-Collect-Detect" not in executed["command"]


def _capture_detect_dispatch(monkeypatch):
    dispatched = {}

    def delay(task_id, runtime_payload):
        dispatched["task_id"] = task_id
        dispatched["runtime_payload"] = runtime_payload

    monkeypatch.setattr("apps.monitor.tasks.collect_detect.run_collect_detect_task.delay", delay)
    return dispatched


class _RecordingExecutor:
    def __init__(self, bucket):
        self.bucket = bucket

    def __call__(self, node_id):
        self.bucket["node_id"] = node_id
        return self

    def execute_local(self, command, timeout=60, shell=None, env=None):
        self.bucket.update(command=command, timeout=timeout, shell=shell, env=env)
        return {"success": True, "result": "up value=1", "error": ""}


@pytest.mark.django_db
def test_nonscript_collect_detect_reuses_form_timeout(monkeypatch):
    dispatched = _capture_detect_dispatch(monkeypatch)
    cases = [
        ("ping", {"timeout": 45, "instance": {"timeout": 60, "interval": 300}}, 45),
        ("http", {"timeout": 9999, "instance": {"interval": 300, "timeout": 60}}, 600),
        ("ping", {"timeout": "", "instance": {"timeout": 60}}, 70),
        ("ping", {"instance": {"timeout": 60}}, 70),
        ("ping", {"instance": {"timeout": 10}}, 20),
        ("ping", {"instance": {"timeout": "10"}}, 20),
        ("ping", {"instance": {"timeout": 1}}, 15),
        ("ping", {"instance": {"timeout": "1s"}}, 15),
        ("ping", {"instance": {"timeout": "60s"}}, 70),
        ("ping", {"instance": {"timeout": " 60S "}}, 70),
        ("snmp", {"instance": {"timeout": "2m"}}, 130),
        ("snmp", {"instance": {"timeout": "2M"}}, 130),
        ("ping", {"instance": {"timeout": 60.5}}, 70),
        ("ping", {"instance": {"timeout": 1000}}, 600),
        ("ping", {"instance": {"timeout": "20m"}}, 600),
        ("http", {"instance": {"interval": 300}}, 300),
        ("http", {"instance": {"interval": "300s"}}, 300),
        ("http", {"instance": {"interval": "300S"}}, 300),
        ("http", {"instance": {"interval": "5m"}}, 300),
        ("http", {"instance": {"interval": 10}}, 15),
        ("http", {"instance": {"interval": 900}}, 600),
        ("http", {"instance": {"timeout": "nope", "interval": 300}}, 300),
        ("http", {"instance": {"timeout": 0, "interval": 300}}, 300),
        ("http", {"instance": {"timeout": -1, "interval": "300s"}}, 300),
        ("http", {"instance": {"timeout": "", "interval": 300}}, 300),
        ("http", {"instance": {"timeout": True, "interval": 300}}, 300),
        ("http", {"instance": {"host": "10.0.0.8"}}, HTTP_DEFAULT_TIMEOUT_SECONDS),
        ("ping", {"instance": {"interval": 300}}, 60),
        ("ping", {"instance": {"host": "10.0.0.9"}}, 60),
        ("cpu", {"instance": {"timeout": "abc"}}, 60),
        ("http", {"timeout": 0, "instance": {"interval": 300, "timeout": 60}}, HTTP_DEFAULT_TIMEOUT_SECONDS),
        ("ping", {"timeout": "bad", "instance": {"timeout": 60}}, 60),
    ]
    user = _detect_user()
    for index, (collect_type, payload, expected) in enumerate(cases):
        plugin = MonitorPlugin.objects.create(
            name=f"FormTimeout{index}{collect_type}",
            collector="Telegraf",
            collect_type=collect_type,
            support_collect_detect=True,
        )
        task = CollectDetectService.create_task(
            {
                "monitor_plugin_id": plugin.id,
                "monitor_object_id": 1,
                "node_id": f"node-form-timeout-{index}",
                **payload,
            },
            user=user,
            organization=3,
        )
        assert task.request_snapshot["timeout"] == expected, (index, collect_type, payload)
        assert dispatched["runtime_payload"]["timeout"] == expected, (index, collect_type, payload)
        form_timeout = (payload.get("instance") or {}).get("timeout")
        if form_timeout not in (None, "") and not isinstance(form_timeout, bool):
            assert task.request_snapshot["instance"]["timeout"] == form_timeout


@pytest.mark.django_db
def test_http_interval_timeout_is_shared_by_create_run_and_inflight_window(monkeypatch):
    node_id = "node-http-interval"
    create_collect_detect_node(
        node_id=node_id,
        operating_system="linux",
        executable_path="/opt/fusion-collectors/bin/telegraf",
    )
    plugin = MonitorPlugin.objects.create(
        name="HttpIntervalTimeout",
        collector="Telegraf",
        collect_type="http",
        support_collect_detect=True,
    )
    MonitorPluginConfigTemplate.objects.create(
        plugin=plugin,
        type="http",
        config_type="http",
        file_type="toml",
        content="[[inputs.http]]\n  urls = [\"http://example\"]\n",
    )
    dispatched = _capture_detect_dispatch(monkeypatch)
    user = _detect_user()
    payload = {
        "monitor_plugin_id": plugin.id,
        "monitor_object_id": 1,
        "node_id": node_id,
        "instance": {"interval": 300, "host": "cloud.example"},
    }
    first = CollectDetectService.create_task(payload, user=user, organization=3)
    first_payload = dict(dispatched["runtime_payload"])
    second = CollectDetectService.create_task(
        {**payload, "instance": {"interval": "300s", "host": "cloud-2.example"}},
        user=user,
        organization=3,
    )

    assert first.request_snapshot["timeout"] == 300
    assert first_payload["timeout"] == 300
    assert first_payload["instance"]["interval"] == 300
    assert second.request_snapshot["timeout"] == 300

    grace = EXECUTE_LOCAL_RPC_TIMEOUT_GRACE_SECONDS
    still_live = timezone.now() - timedelta(seconds=200)
    CollectDetectTask.objects.filter(id__in=[first.id, second.id]).update(created_at=still_live)
    first.refresh_from_db()
    assert inflight_task_is_live(first) is True
    with pytest.raises(Throttled) as raised:
        CollectDetectService.create_task(
            {**payload, "instance": {"interval": 300, "host": "cloud-3.example"}},
            user=user,
            organization=3,
        )
    assert raised.value.status_code == 429

    expired = timezone.now() - timedelta(seconds=300 + grace + 5)
    CollectDetectTask.objects.filter(id__in=[first.id, second.id]).update(created_at=expired)
    first.refresh_from_db()
    assert inflight_task_is_live(first) is False
    followed = CollectDetectService.create_task(
        {**payload, "instance": {"interval": 300, "host": "cloud-4.example"}},
        user=user,
        organization=3,
    )
    assert followed.request_snapshot["timeout"] == 300

    executed = {}
    monkeypatch.setattr("apps.monitor.services.collect_detect.Executor", _RecordingExecutor(executed))
    CollectDetectService.run_task(first.id, first_payload)
    assert executed["timeout"] == first.request_snapshot["timeout"] == 300


@pytest.mark.django_db
def test_script_collect_detect_timeout_stays_on_interval(monkeypatch):
    node_id = "node-script-timeout"
    create_collect_detect_node(
        node_id=node_id,
        operating_system="linux",
        executable_path="/opt/fusion-collectors/bin/telegraf",
    )
    monitor_object = MonitorObject.objects.create(name="ScriptTimeoutHost")
    plugin = MonitorPlugin.objects.create(
        name="ScriptTimeoutDetect",
        collector="Telegraf",
        collect_type="script",
        template_type="script",
        support_collect_detect=True,
    )
    plugin.monitor_object.add(monitor_object)
    dispatched = _capture_detect_dispatch(monkeypatch)
    task = CollectDetectService.create_task(
        {
            "monitor_plugin_id": plugin.id,
            "monitor_object_id": 1,
            "node_id": node_id,
            "timeout": 30,
            "instance": {"interval": 60, "timeout": 10, "script": "echo ok", "instance_id": "script-1"},
        },
        user=_detect_user(),
        organization=3,
    )
    runtime_payload = dict(dispatched["runtime_payload"])
    assert task.request_snapshot["timeout"] == 69
    assert runtime_payload["timeout"] == 69
    assert "timeout" not in task.request_snapshot["instance"]
    assert "timeout" not in runtime_payload["instance"]

    grace = EXECUTE_LOCAL_RPC_TIMEOUT_GRACE_SECONDS
    # 70s 落在默认 60s 窗口之外、interval 推导出的 69s 窗口之内。
    CollectDetectTask.objects.filter(id=task.id).update(created_at=timezone.now() - timedelta(seconds=70))
    task.refresh_from_db()
    assert inflight_task_is_live(task) is True
    CollectDetectTask.objects.filter(id=task.id).update(created_at=timezone.now() - timedelta(seconds=69 + grace + 5))
    task.refresh_from_db()
    assert inflight_task_is_live(task) is False

    executed = {}
    monkeypatch.setattr("apps.monitor.services.collect_detect.Executor", _RecordingExecutor(executed))
    CollectDetectService.run_task(task.id, runtime_payload)
    assert executed["timeout"] == 69


@pytest.mark.parametrize(
    ("line", "has_metric", "values"),
    [
        (r'cpu\ load,host=dc\,1 avg\=use=0i,detail="a,b c" -17', True, []),
        (r'prometheus,__name__=ConnectStatus,host=dc\ 1 detail="a\" b,c",value=1u 12', True, [1.0]),
        (r'ConnectStatus tag="abc\",def",gauge=0i,value=1i', True, [0.0]),
        ('ConnectStatus_gauge{tag="a,b"} 1', False, [1.0]),
        ('ConnectStatus gauge=1i,', False, [1.0]),
        ('ConnectStatus gauge=0i,detail="unfinished 99', False, [0.0]),
        (r'ConnectStatus value\=0', False, []),
        ('# ConnectStatus value=1', False, []),
    ],
)
def test_detect_output_preserves_escaped_and_quoted_influx_values(line, has_metric, values):
    from apps.monitor.services.collect_detect_runtime import connect_status_all_down, connect_status_values

    assert stdout_has_influx_metrics(line) is has_metric
    assert connect_status_values(line) == values
    assert connect_status_all_down(line) is (bool(values) and not any(values))
