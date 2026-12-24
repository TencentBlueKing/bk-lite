# -*- coding: utf-8 -*-
"""
Host Collector 单元测试

测试内容：
1. build_script - 脚本拼接逻辑
2. parse_metrics_to_prometheus - JSON→Prometheus 转换
3. HostCollector._extract_stdout - 结果解析
4. HostCollector.collect - 完整采集流程（mock Ansible RPC）
"""

import asyncio
import importlib
import json
import os
import subprocess
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# 让 import 能找到 stargazer 根目录模块
sys.path.insert(0, str(Path(__file__).parent.parent))

from tasks.collectors.host_collector import (  # noqa: E402
    ANSIBLE_ADHOC_FAILED_LOG_TEMPLATE,
    HOST_REMOTE_CALLBACK_REQUEST_TIMEOUT,
    LINUX_SCRIPT_WRAPPER_EOF,
    LINUX_SCRIPT_WRAPPER_PREFIX,
    SCRIPTS_DIR,
    VALID_MODULES,
    HostCollector,
    _escape_prometheus_label_value,
    _extract_json_payload,
    build_script,
    classify_ansible_failure,
    encode_ansible_raw_module_args,
    extract_ansible_failure_summary,
    parse_metrics_to_prometheus,
)


def _load_nats_server_module(monkeypatch):
    import core.host_remote_callback as host_remote_callback_module
    import core.nats as core_nats

    class DummyNatsInstance:
        def __init__(self):
            self.handlers = {}
            self.handler_queues = {}
            self.service_name = host_remote_callback_module.get_stargazer_service_name()

        def register_handler(self, subject, queue=None):
            def decorator(handler):
                self.handlers[subject] = handler
                self.handler_queues[subject] = queue
                return handler

            return decorator

    monkeypatch.setattr(core_nats, "_nats_instance", DummyNatsInstance())
    collection_service_module = types.ModuleType("service.collection_service")
    collection_service_module.CollectionService = MagicMock()
    debug_service_module = types.ModuleType("service.debug.protocol_debug_service")
    debug_service_module.ProtocolDebugService = MagicMock()
    monkeypatch.setitem(sys.modules, "service.collection_service", collection_service_module)
    monkeypatch.setitem(sys.modules, "service.debug.protocol_debug_service", debug_service_module)
    influxdb_client_module = types.ModuleType("influxdb_client")
    influxdb_client_module.Point = MagicMock()
    influxdb_client_module.WritePrecision = MagicMock()
    monkeypatch.setitem(sys.modules, "influxdb_client", influxdb_client_module)
    monkeypatch.delitem(sys.modules, "service.nats_server", raising=False)
    return importlib.import_module("service.nats_server")


def _load_host_remote_runtime_module(monkeypatch):
    monkeypatch.delitem(sys.modules, "core.host_remote_runtime", raising=False)
    return importlib.import_module("core.host_remote_runtime")


def _load_monitor_handler_module(monkeypatch):
    monkeypatch.delitem(sys.modules, "tasks.handlers.monitor_handler", raising=False)
    return importlib.import_module("tasks.handlers.monitor_handler")


def _load_worker_module(monkeypatch):
    monkeypatch.delitem(sys.modules, "core.worker", raising=False)
    return importlib.import_module("core.worker")


def _load_task_queue_module(monkeypatch):
    monkeypatch.delitem(sys.modules, "core.task_queue", raising=False)
    return importlib.import_module("core.task_queue")


def _load_host_remote_handler_module(monkeypatch):
    monkeypatch.delitem(sys.modules, "tasks.handlers.host_remote_handler", raising=False)
    return importlib.import_module("tasks.handlers.host_remote_handler")


def _install_fake_host_remote_callback_store(monkeypatch):
    import core.collection.host_remote.callback as host_remote_callback_module

    callback_contexts = {}

    async def store_context(task_id, params, ctx=None):
        callback_contexts[str(task_id)] = {
            "task_id": str(task_id),
            "ctx": dict(ctx or {}),
            "params": dict(params or {}),
            "status": {"execution": "waiting_callback", "delivery": "not_ready"},
            "raw_callback": None,
            "callback_deadline_at": None,
            "publish_attempts": 0,
        }

    async def load_context(task_id):
        return callback_contexts.get(str(task_id))

    async def clear_context(task_id):
        return callback_contexts.pop(str(task_id), None)

    async def update_context(task_id, **updates):
        current = callback_contexts.get(str(task_id))
        if current is None:
            return None
        current = dict(current)
        status_updates = updates.pop("status", None)
        if isinstance(status_updates, dict):
            status = dict(current.get("status") or {})
            status.update(status_updates)
            current["status"] = status
        current.update(updates)
        callback_contexts[str(task_id)] = current
        return current

    async def record_callback_payload(task_id, payload):
        current = callback_contexts.get(str(task_id))
        if current is None:
            return None
        if current.get("raw_callback") is not None:
            return current
        current = dict(current)
        current["raw_callback"] = payload
        status = dict(current.get("status") or {})
        status.update({"execution": "execution_finished"})
        current["status"] = status
        callback_contexts[str(task_id)] = current
        return current

    async def mark_processing_enqueued(task_id, processing_job_id=None):
        current = callback_contexts.get(str(task_id))
        if current is None:
            return None
        current = dict(current)
        status = dict(current.get("status") or {})
        status.update({"delivery": "processing"})
        current["status"] = status
        current["processing_job_id"] = processing_job_id
        callback_contexts[str(task_id)] = current
        return current

    async def mark_processing_started(task_id):
        return await update_context(task_id, status={"delivery": "processing"})

    async def mark_processing_published(task_id):
        return await update_context(task_id, status={"delivery": "published"}, published_at=1)

    async def mark_processing_failed(task_id, error):
        return await update_context(task_id, status={"delivery": "delivery_failed"}, last_error=str(error))

    async def schedule_publish_retry(task_id, error):
        current = callback_contexts.get(str(task_id))
        if current is None:
            return {"retry_scheduled": False, "attempt": 0, "max_attempts": 0}
        attempts = int(current.get("publish_attempts") or 0) + 1
        current = dict(current)
        current["publish_attempts"] = attempts
        status = dict(current.get("status") or {})
        status.update({"delivery": "publish_pending"})
        current["status"] = status
        current["last_error"] = str(error)
        current["next_retry_at"] = attempts
        callback_contexts[str(task_id)] = current
        return {
            "retry_scheduled": True,
            "attempt": attempts,
            "max_attempts": 4,
            "delay_seconds": 15,
            "next_retry_at": attempts,
        }

    monkeypatch.setattr(
        host_remote_callback_module,
        "store_host_remote_callback_context",
        store_context,
    )
    monkeypatch.setattr(
        host_remote_callback_module,
        "load_host_remote_callback_context",
        load_context,
    )
    monkeypatch.setattr(
        host_remote_callback_module,
        "clear_host_remote_callback_context",
        clear_context,
    )
    monkeypatch.setattr(
        host_remote_callback_module,
        "update_host_remote_callback_context",
        update_context,
    )
    monkeypatch.setattr(
        host_remote_callback_module,
        "record_host_remote_callback_payload",
        record_callback_payload,
    )
    monkeypatch.setattr(
        host_remote_callback_module,
        "mark_host_remote_processing_enqueued",
        mark_processing_enqueued,
    )
    monkeypatch.setattr(
        host_remote_callback_module,
        "mark_host_remote_processing_started",
        mark_processing_started,
    )
    monkeypatch.setattr(
        host_remote_callback_module,
        "mark_host_remote_processing_published",
        mark_processing_published,
    )
    monkeypatch.setattr(
        host_remote_callback_module,
        "mark_host_remote_processing_failed",
        mark_processing_failed,
    )
    monkeypatch.setattr(
        host_remote_callback_module,
        "schedule_host_remote_publish_retry",
        schedule_publish_retry,
    )
    monkeypatch.setattr(
        host_remote_callback_module,
        "is_retryable_host_remote_publish_error",
        lambda error: "publish failed" in str(error).lower() or "timeout" in str(error).lower(),
    )
    monkeypatch.setattr(
        host_remote_callback_module,
        "log_host_remote_event",
        lambda *args, **kwargs: None,
    )
    return host_remote_callback_module, callback_contexts


def _install_fake_host_remote_callback_pool(monkeypatch):
    import core.host_remote_callback as host_remote_callback_module

    class FakeRedisPool:
        def __init__(self):
            self.values = {}
            self.last_set = None
            self.deleted_keys = []

        async def set(self, key, value, ex=None):
            self.last_set = (key, value, ex)
            self.values[key] = value

        async def get(self, key):
            return self.values.get(key)

        async def delete(self, key):
            self.deleted_keys.append(key)
            self.values.pop(key, None)

    fake_pool = FakeRedisPool()
    monkeypatch.setattr(host_remote_callback_module, "_host_remote_callback_pool", fake_pool)
    return fake_pool


def _build_host_params():
    return {
        "host": "10.0.0.9",
        "os_type": "linux",
        "username": "root",
        "password": "secret",
        "ansible_node_id": "region1",
        "metrics_modules": "cpu",
        "monitor_type": "host",
        "tags": {"instance_id": "region1_host_10.0.0.9"},
    }


class TestBuildScript:
    """测试脚本拼接逻辑"""

    def test_linux_all_modules(self):
        script = build_script("linux", ["cpu", "mem", "disk", "net"])
        assert "#!/bin/bash" in script or "echo" in script
        # 应包含 header + 4 modules + footer
        assert script.count("\n") > 10

    def test_linux_script_is_wrapped_with_bash_heredoc(self):
        script = build_script("linux", ["cpu"])

        assert script.startswith(f"{LINUX_SCRIPT_WRAPPER_PREFIX} <<'{LINUX_SCRIPT_WRAPPER_EOF}'\n")
        assert script.endswith(f"{LINUX_SCRIPT_WRAPPER_EOF}\n")
        assert "--noprofile --norc" in script
        assert "LC_ALL=C" in script

    def test_aix_script_is_wrapped_with_ksh_heredoc(self):
        from tasks.collectors.aix_os_monitor import AIX_COLLECT_EOF, AIX_KSH_PREFIX

        script = build_script("aix", ["cpu"])

        assert script.startswith(f"{AIX_KSH_PREFIX} <<'{AIX_COLLECT_EOF}'\n")
        assert script.endswith(f"{AIX_COLLECT_EOF}\n")
        assert "ksh -c" not in script
        assert "PAGE_SIZE" in script

    def test_windows_all_modules(self):
        script = build_script("windows", ["cpu", "mem", "disk", "net"])
        # Windows 脚本应包含 PowerShell 相关内容
        assert "$" in script  # PowerShell 变量

    def test_single_module(self):
        script = build_script("linux", ["cpu"])
        # 应该只有 header + cpu + footer, 不含 mem/disk/net 内容
        assert script  # 非空即可

    def test_linux_cpu_script_uses_delta_sampling(self):
        script = build_script("linux", ["cpu"])

        assert "sleep 1" in script
        assert "cpu_user_1" in script
        assert "cpu_user_2" in script
        assert "used_delta" in script

    def test_monitor_linux_disk_script_leaves_filesystem_filtering_to_collector(self):
        script = build_script("linux", ["disk"], monitor_type="host")

        assert "df -PT -B1" in script
        assert " -x " not in script
        assert "overlay:*" not in script
        assert "/var/lib/docker/overlay2/" not in script
        assert "/data/lib/docker/overlay2/" not in script
        assert "/run/containerd/" not in script
        assert '\\"path\\":\\"$mount_json\\"' in script
        assert '\\"fstype\\":\\"$fstype_json\\"' in script

    def test_linux_header_script_provides_json_escape_helper(self):
        script = build_script("linux", ["disk"])

        assert "json_escape()" in script
        assert "python3 -c" not in script
        assert "awk" in script
        assert "set +e" in script

    def test_linux_disk_and_net_scripts_escape_string_fields(self):
        disk_script = build_script("linux", ["disk"])
        net_script = build_script("linux", ["net"])

        assert 'mount_json=$(json_escape "$mount")' in disk_script
        assert '\\"mount\\":\\"$mount_json\\"' in disk_script
        assert 'iface_json=$(json_escape "$iface")' in net_script
        assert '\\"interface\\":\\"$iface_json\\"' in net_script

    def test_linux_disk_script_normalizes_dash_inode_percent_to_valid_json(self, tmp_path):
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        fake_df = bin_dir / "df"
        fake_df.write_text(
            """#!/bin/sh
if [ "$1" = "-PT" ] && [ "$2" = "-B1" ]; then
  cat <<'DATA'
Filesystem Type 1B-blocks Used Available Capacity Mounted on
/dev/sda1 ext4 100 50 50 50% /
DATA
  exit 0
fi
if [ "$1" = "-Pi" ]; then
  cat <<'DATA'
Filesystem Inodes IUsed IFree IUse% Mounted on
/dev/sda1 100 50 50 - /
DATA
  exit 0
fi
exit 1
""",
            encoding="utf-8",
        )
        fake_df.chmod(0o755)
        env = {**os.environ, "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}"}

        result = subprocess.run(
            ["bash", "-c", build_script("linux", ["disk"], monitor_type="host")],
            check=True,
            env=env,
            capture_output=True,
            text=True,
        )

        payload = json.loads(result.stdout)
        assert payload["disk"][0]["inodes_used_percent"] == 0
        assert payload["disk"][0]["path"] == "/"
        assert payload["disk"][0]["fstype"] == "ext4"

    def test_linux_disk_script_escapes_mount_without_python3(self, tmp_path):
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        fake_df = bin_dir / "df"
        fake_df.write_text(
            """#!/bin/sh
if [ "$1" = "-PT" ] && [ "$2" = "-B1" ]; then
  cat <<'DATA'
Filesystem Type 1B-blocks Used Available Capacity Mounted on
/dev/sda1 ext4 100 50 50 50% /data/we"ird
DATA
  exit 0
fi
if [ "$1" = "-Pi" ]; then
  cat <<'DATA'
Filesystem Inodes IUsed IFree IUse% Mounted on
/dev/sda1 100 50 50 10% /data/we"ird
DATA
  exit 0
fi
exit 1
""",
            encoding="utf-8",
        )
        fake_df.chmod(0o755)
        fake_python = bin_dir / "python3"
        fake_python.write_text("#!/bin/sh\necho 'python3 should not be called' >&2\nexit 127\n", encoding="utf-8")
        fake_python.chmod(0o755)
        env = {**os.environ, "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}"}

        result = subprocess.run(
            ["bash", "-c", build_script("linux", ["disk"], monitor_type="host")],
            check=True,
            env=env,
            capture_output=True,
            text=True,
        )

        assert "python3 should not be called" not in result.stderr
        payload = json.loads(result.stdout)
        assert payload["disk"][0]["mount"] == '/data/we"ird'
        assert payload["disk"][0]["path"] == '/data/we"ird'

    def test_monitor_disk_metadata_is_isolated_from_generic_host_script(self):
        generic_script = build_script("linux", ["disk"])
        monitor_script = build_script("linux", ["disk"], monitor_type="host")

        assert "df -P -B1" in generic_script
        assert "df -PT -B1" not in generic_script
        assert "df -PT -B1" in monitor_script
        assert '\\"fstype\\":\\"$fstype_json\\"' in monitor_script

    def test_windows_monitor_disk_metadata_is_isolated_from_generic_host_script(self):
        generic_script = build_script("windows", ["disk"])
        monitor_script = build_script("windows", ["disk"], monitor_type="host")

        assert "fstype = $d.FileSystem" not in generic_script
        assert "fstype = $d.FileSystem" in monitor_script

    def test_linux_net_script_filters_virtual_interfaces(self):
        script = build_script("linux", ["net"])

        assert "docker0" in script
        assert "br-*" in script
        assert "veth*" in script
        assert "cni*" in script

    def test_empty_modules_still_has_header_footer(self):
        script = build_script("linux", [])
        # 即使无模块，也应有 header + footer
        assert script

    def test_invalid_module_ignored(self):
        """无效模块名的脚本文件不存在，应被跳过"""
        script = build_script("linux", ["cpu", "nonexistent"])
        # 不应报错，nonexistent 被跳过
        assert script

    def test_extended_module_scripts_exist(self):
        for mod in {"diskio", "processes", "system"}:
            assert (SCRIPTS_DIR / "linux" / f"{mod}.sh").exists(), f"Missing linux/{mod}.sh"
            assert (SCRIPTS_DIR / "windows" / f"{mod}.ps1").exists(), f"Missing windows/{mod}.ps1"

    def test_scripts_dir_exists(self):
        assert (SCRIPTS_DIR / "linux").is_dir()
        assert (SCRIPTS_DIR / "windows").is_dir()

    def test_all_expected_scripts_exist(self):
        for mod in VALID_MODULES:
            assert (SCRIPTS_DIR / "linux" / f"{mod}.sh").exists(), f"Missing linux/{mod}.sh"
            assert (SCRIPTS_DIR / "windows" / f"{mod}.ps1").exists(), f"Missing windows/{mod}.ps1"
        assert (SCRIPTS_DIR / "linux" / "header.sh").exists()
        assert (SCRIPTS_DIR / "linux" / "footer.sh").exists()
        assert (SCRIPTS_DIR / "windows" / "header.ps1").exists()
        assert (SCRIPTS_DIR / "windows" / "footer.ps1").exists()
        assert (SCRIPTS_DIR / "windows" / "service.ps1").exists()
        assert not (SCRIPTS_DIR / "linux" / "service.sh").exists()

    def test_windows_service_script_queries_win32_service_not_process(self):
        script = build_script("windows", ["service"])
        assert "Win32_Service" in script
        assert "Win32_Process" not in script
        linux_script = build_script("linux", ["cpu", "service"])
        assert "Win32_Service" not in linux_script

    def test_host_collector_adds_service_module_only_for_windows_scope(self):
        base = {
            "host": "10.0.0.1",
            "username": "administrator",
            "password": "secret",
            "ansible_node_id": "node-1",
            "metrics_modules": "cpu",
        }
        none_collector = HostCollector({**base, "os_type": "windows", "service_scope": "none"})
        assert "service" not in none_collector._resolve_modules()

        empty_collector = HostCollector({**base, "os_type": "windows"})
        assert "service" not in empty_collector._resolve_modules()

        names_empty = HostCollector({**base, "os_type": "windows", "service_scope": "names", "service_names": ""})
        assert "service" not in names_empty._resolve_modules()

        all_collector = HostCollector({**base, "os_type": "windows", "service_scope": "all"})
        assert "service" in all_collector._resolve_modules()

        named = HostCollector({**base, "os_type": "windows", "service_scope": "names", "service_names": "Spooler"})
        assert "service" in named._resolve_modules()

        linux = HostCollector({**base, "os_type": "linux", "service_scope": "all"})
        assert "service" not in linux._resolve_modules()
        linux_script = linux._resolve_execution_config()["module_args"]
        assert "Win32_Service" not in linux_script


class TestParseMetricsToPrometheus:
    """测试 JSON 指标数据到 Prometheus 格式转换"""

    def test_explicit_timestamp_is_used_when_provided(self):
        data = {
            "cpu": {
                "usage_percent": 45.2,
                "core_count": 4,
                "load_1m": 1.5,
                "load_5m": 1.2,
                "load_15m": 0.9,
            }
        }

        result = parse_metrics_to_prometheus(data, "test_instance", "linux", timestamp=1234567890000)

        assert "1234567890000" in result

    @patch("tasks.collectors.host_collector.time.time", return_value=1234.567)
    def test_timestamp_defaults_to_current_time_when_not_provided(self, _mock_time):
        data = {
            "cpu": {
                "usage_percent": 45.2,
                "core_count": 4,
                "load_1m": 1.5,
                "load_5m": 1.2,
                "load_15m": 0.9,
            }
        }

        result = parse_metrics_to_prometheus(data, "test_instance", "linux")

        assert "1234567" in result

    def test_windows_service_metrics_match_wmi_state_codes(self):
        data = {
            "cpu": {"usage_percent": 12.5, "core_count": 4},
            "service": [
                {"name": "Spooler", "state": "Running"},
                {"name": "W32Time", "state": "Stopped"},
                {"name": "wuauserv", "state": "Start Pending"},
                {"name": "bits", "state": "Paused"},
            ],
        }
        result = parse_metrics_to_prometheus(
            data,
            "inst1",
            "windows",
            timestamp=1700000000000,
            service_scope="names",
            service_names="spooler, Missing, W32Time, wuauserv, bits",
        )
        labels = 'instance_id="inst1",os_type="windows"'
        assert f'windows_service_state{{{labels},service="Spooler",service_scope="names"}} 1 1700000000000' in result
        assert f'windows_service_state{{{labels},service="W32Time",service_scope="names"}} 0 1700000000000' in result
        assert f'windows_service_state{{{labels},service="wuauserv",service_scope="names"}} 0 1700000000000' in result
        assert f'windows_service_state{{{labels},service="bits",service_scope="names"}} 0 1700000000000' in result
        assert f'windows_service_state{{{labels},service="Missing",service_scope="names"}} 0 1700000000000' in result
        assert "cpu_usage_total" in result

    def test_windows_service_metrics_skip_when_scope_is_none(self):
        data = {"service": [{"name": "Spooler", "state": "Running"}]}
        result = parse_metrics_to_prometheus(data, "inst1", "windows", timestamp=1)
        assert "windows_service_state" not in result
        named_empty = parse_metrics_to_prometheus(
            data,
            "inst1",
            "windows",
            timestamp=1,
            service_scope="names",
            service_names="",
        )
        assert "windows_service_state" not in named_empty

    def test_cpu_metrics(self):
        data = {
            "cpu": {
                "usage_percent": 45.2,
                "core_count": 4,
                "load_1m": 1.5,
                "load_5m": 1.2,
                "load_15m": 0.9,
            }
        }
        result = parse_metrics_to_prometheus(data, "test_instance", "linux")
        assert "host_cpu_usage_percent" in result
        assert "45.2" in result
        assert 'instance_id="test_instance"' in result
        assert 'os_type="linux"' in result
        assert "host_cpu_core_count" in result
        assert "host_cpu_load_1m" in result

    def test_memory_metrics(self):
        data = {
            "mem": {
                "total_bytes": 8589934592,
                "used_bytes": 4294967296,
                "available_bytes": 4294967296,
                "swap_total_bytes": 2147483648,
                "swap_used_bytes": 0,
            }
        }
        result = parse_metrics_to_prometheus(data, "inst1", "linux")
        assert "host_mem_total_bytes" in result
        assert "8589934592" in result
        assert "host_mem_swap_total_bytes" in result
        assert "host_mem_used_percent" in result

    def test_disk_metrics_with_dimensions(self):
        data = {
            "disk": [
                {
                    "mount": "/",
                    "total_bytes": 100000,
                    "used_bytes": 50000,
                    "used_percent": 50.0,
                },
                {
                    "mount": "/data",
                    "total_bytes": 200000,
                    "used_bytes": 100000,
                    "used_percent": 50.0,
                },
            ]
        }
        result = parse_metrics_to_prometheus(data, "inst1", "linux")
        assert 'mount="/"' in result
        assert 'mount="/data"' in result
        assert "host_disk_used_percent" in result

    def test_disk_metrics_filter_by_fstype_and_keep_path_labels(self):
        data = {
            "disk": [
                {
                    "mount": "/",
                    "path": "/",
                    "fstype": "ext4",
                    "total_bytes": 100,
                    "used_bytes": 50,
                    "used_percent": 50,
                },
                {
                    "mount": "/media/usb",
                    "path": "/media/usb",
                    "fstype": "vfat",
                    "total_bytes": 100,
                    "used_bytes": 50,
                    "used_percent": 50,
                },
                {
                    "mount": "/data",
                    "path": "/data",
                    "fstype": "xfs",
                    "total_bytes": 100,
                    "used_bytes": 50,
                    "used_percent": 50,
                },
            ]
        }

        result = parse_metrics_to_prometheus(
            data,
            "inst1",
            "linux",
            disk_include_fstypes=" ext4, vfat ",
            disk_exclude_fstypes="vfat",
        )

        assert 'path="/"' in result
        assert 'fstype="ext4"' in result
        assert "/media/usb" not in result
        assert "/data" not in result

    def test_disk_metrics_escape_prometheus_label_values(self):
        data = {
            "disk": [
                {
                    "mount": '/mnt/data"with\\chars\nline',
                    "total_bytes": 100000,
                    "used_bytes": 50000,
                    "used_percent": 50.0,
                },
            ]
        }

        result = parse_metrics_to_prometheus(data, "inst1", "linux")

        assert 'mount="/mnt/data\\"with\\\\chars\\nline"' in result

    def test_network_metrics_with_interface(self):
        data = {
            "net": [
                {
                    "interface": "eth0",
                    "rx_bytes": 1000,
                    "tx_bytes": 2000,
                    "rx_errors": 0,
                    "tx_errors": 0,
                },
            ]
        }
        result = parse_metrics_to_prometheus(data, "inst1", "windows")
        assert 'interface="eth0"' in result
        assert 'os_type="windows"' in result
        assert "host_net_rx_bytes" in result
        assert "host_net_tx_bytes" in result

    def test_telegraf_aligned_extended_metrics(self):
        data = {
            "cpu": {
                "usage_percent": 45.2,
                "usage_user_percent": 20.1,
                "usage_system_percent": 10.2,
                "usage_iowait_percent": 1.1,
                "usage_irq_percent": 0.2,
                "usage_steal_percent": 0.0,
                "core_count": 4,
                "load_1m": 1.5,
                "load_5m": 1.2,
                "load_15m": 0.9,
            },
            "mem": {
                "total_bytes": 8589934592,
                "used_bytes": 4294967296,
                "available_bytes": 4294967296,
                "swap_total_bytes": 2147483648,
                "swap_used_bytes": 1073741824,
                "swap_free_bytes": 1073741824,
                "cached_bytes": 100,
                "shared_bytes": 200,
                "buffered_bytes": 300,
            },
            "disk": [
                {
                    "mount": "/",
                    "total_bytes": 100000,
                    "free_bytes": 50000,
                    "used_bytes": 50000,
                    "used_percent": 50.0,
                    "inodes_used_percent": 12.5,
                }
            ],
            "net": [
                {
                    "interface": "eth0",
                    "rx_bytes": 1000,
                    "tx_bytes": 2000,
                    "rx_packets": 10,
                    "tx_packets": 20,
                    "rx_errors": 1,
                    "tx_errors": 2,
                    "rx_drops": 3,
                    "tx_drops": 4,
                }
            ],
            "diskio": [
                {
                    "device": "sda",
                    "reads": 10,
                    "writes": 20,
                    "read_bytes": 1024,
                    "write_bytes": 2048,
                    "io_time_ms": 30,
                    "read_time_ms": 40,
                    "write_time_ms": 50,
                }
            ],
            "processes": {
                "running": 2,
                "blocked": 1,
                "sleeping": 30,
                "zombies": 0,
            },
            "system": {
                "uptime_seconds": 12345,
                "load1": 1.5,
                "load5": 1.2,
                "load15": 0.9,
            },
        }

        result = parse_metrics_to_prometheus(data, "inst1", "linux", timestamp=123)

        # Telegraf-aligned names where semantics are stable.
        for metric in [
            "cpu_usage_total",
            "cpu_usage_user_total",
            "cpu_usage_system_total",
            "cpu_usage_iowait_total",
            "cpu_usage_irq_total",
            "cpu_usage_steal_total",
            "system_load1",
            "system_load5",
            "system_load15",
            "mem_total",
            "mem_available",
            "mem_used_percent",
            "mem_swap_free",
            "mem_cached",
            "mem_shared",
            "mem_buffered",
            "disk_total",
            "disk_free",
            "disk_used_percent",
            "disk_inodes_used_percent",
            "net_packets_recv_total",
            "net_packets_sent_total",
            "net_bytes_recv_total",
            "net_bytes_sent_total",
            "net_err_in_total",
            "net_err_out_total",
            "net_drop_in_total",
            "net_drop_out_total",
            "diskio_reads_total",
            "diskio_writes_total",
            "diskio_read_bytes_total",
            "diskio_write_bytes_total",
            "processes_running",
            "processes_blocked",
            "processes_zombies",
            "processes_sleeping",
            "system_uptime",
        ]:
            assert metric in result

        for metric in [
            "net_packets_recv",
            "net_packets_sent",
            "net_bytes_recv",
            "net_bytes_sent",
            "net_err_in",
            "net_err_out",
            "net_drop_in",
            "net_drop_out",
        ]:
            assert f"\n{metric}{{" in f"\n{result}"

    def test_network_metrics_escape_prometheus_label_values(self):
        data = {
            "net": [
                {
                    "interface": 'eth0"prod\\uplink\nline',
                    "rx_bytes": 1000,
                    "tx_bytes": 2000,
                    "rx_errors": 0,
                    "tx_errors": 0,
                },
            ]
        }

        result = parse_metrics_to_prometheus(data, "inst1", "linux")

        assert 'interface="eth0\\"prod\\\\uplink\\nline"' in result

    def test_empty_data(self):
        result = parse_metrics_to_prometheus({}, "inst1", "linux")
        # 空数据应只返回换行
        assert result == "\n"

    def test_all_modules_combined(self):
        data = {
            "cpu": {
                "usage_percent": 10,
                "core_count": 2,
                "load_1m": 0.5,
                "load_5m": 0.3,
                "load_15m": 0.1,
            },
            "mem": {
                "total_bytes": 1000,
                "used_bytes": 500,
                "available_bytes": 500,
                "swap_total_bytes": 0,
                "swap_used_bytes": 0,
            },
            "disk": [{"mount": "/", "total_bytes": 100, "used_bytes": 50, "used_percent": 50}],
            "net": [
                {
                    "interface": "lo",
                    "rx_bytes": 0,
                    "tx_bytes": 0,
                    "rx_errors": 0,
                    "tx_errors": 0,
                }
            ],
        }
        result = parse_metrics_to_prometheus(data, "full_test", "linux")
        assert "host_cpu" in result
        assert "host_mem" in result
        assert "host_disk" in result
        assert "host_net" in result


class TestHostCollectorExtractStdout:
    """测试 Ansible 结果解析"""

    def setup_method(self):
        self.collector = HostCollector(
            {
                "host": "10.0.0.1",
                "username": "root",
                "password": "test",
                "ansible_node_id": "node1",
            }
        )

    def test_string_result(self):
        result = {"result": '{"cpu": {"usage_percent": 50}}'}
        assert self.collector._extract_stdout(result) == '{"cpu": {"usage_percent": 50}}'

    def test_dict_with_contacted(self):
        result = {"result": {"contacted": {"10.0.0.1": {"stdout": '{"cpu": {}}', "rc": 0}}}}
        assert self.collector._extract_stdout(result) == '{"cpu": {}}'

    def test_dict_without_contacted(self):
        result = {"result": {"10.0.0.1": {"stdout": '{"mem": {}}', "rc": 0}}}
        assert self.collector._extract_stdout(result) == '{"mem": {}}'

    def test_process_result_without_expected_host_raises(self):
        result = {
            "success": True,
            "result": [
                {
                    "host": "10.0.0.2",
                    "status": "success",
                    "stdout": '{"cpu": {"usage_percent": 91}}',
                }
            ],
        }

        with pytest.raises(RuntimeError, match="missing expected host 10.0.0.1"):
            self.collector.process_adhoc_result(result)

    def test_process_result_uses_expected_host_among_multiple_hosts(self):
        result = {
            "success": True,
            "result": [
                {"host": "10.0.0.2", "stdout": '{"cpu": {}}'},
                {"host": "10.0.0.1", "stdout": '{"mem": {}}'},
            ],
        }

        metrics = self.collector.process_adhoc_result(result)

        assert "host_mem_total_bytes" in metrics
        assert "host_cpu_usage_percent" not in metrics

    def test_process_result_with_empty_expected_host_stdout_raises(self):
        result = {
            "success": True,
            "result": [
                {"host": "10.0.0.1", "status": "success", "stdout": ""},
            ],
        }

        with pytest.raises(RuntimeError, match="missing expected host 10.0.0.1"):
            self.collector.process_adhoc_result(result)

    def test_locale_warning_prefix_still_parses_complete_json(self):
        result = {
            "success": True,
            "result": {
                "contacted": {
                    "10.0.0.1": {
                        "stdout": (
                            "/etc/profile.d/lang.sh: line 19: warning: setlocale: "
                            "LC_CTYPE: cannot change locale (C.UTF-8)\n"
                            '{"cpu":{"usage_percent":25.0,"core_count":4,"load_1m":0.5,"load_5m":0.3,"load_15m":0.1}}\n'
                        ),
                        "rc": 0,
                    }
                }
            },
        }

        metrics = self.collector.process_adhoc_result(result)

        assert "host_cpu_usage_percent" in metrics
        assert "25.0" in metrics

    def test_incomplete_json_after_locale_warning_reports_unclosed(self):
        result = {
            "success": True,
            "result": {
                "contacted": {
                    "10.0.0.1": {
                        "stdout": (
                            "/etc/profile.d/lang.sh: line 19: warning: setlocale: "
                            "LC_CTYPE: cannot change locale (C.UTF-8)\n"
                            '{\n"cpu":{"usage_percent":1.26}\n,\n"mem":{"total_bytes":8200810496'
                        ),
                        "rc": 0,
                    }
                }
            },
        }

        with pytest.raises(RuntimeError, match="incomplete JSON"):
            self.collector.process_adhoc_result(result)

    def test_empty_result(self):
        result = {"result": {}}
        # 空 dict 应返回 JSON 序列化
        stdout = self.collector._extract_stdout(result)
        assert stdout == "{}"


class TestAnsibleFailureSummary:
    SENTINEL_PASSWORD = "must-not-be-logged-password-xyz"

    def _collector(self):
        return HostCollector(
            {
                "host": "10.233.2.31",
                "os_type": "linux",
                "username": "root",
                "password": self.SENTINEL_PASSWORD,
                "ansible_node_id": "region1",
                "metrics_modules": "cpu",
                "tags": {"instance_id": "x"},
            }
        )

    def test_extracts_unreachable_stderr_without_full_payload(self, caplog):
        result = {
            "success": False,
            "error": "ansible adhoc failed with exit code 4",
            "result": [
                {
                    "host": "10.233.2.31",
                    "status": "failed",
                    "raw_status": "UNREACHABLE",
                    "exit_code": 4,
                    "stdout": "",
                    "stderr": "Failed to connect to the host via ssh: Connection timed out",
                    "error_message": "Failed to connect to the host via ssh: Connection timed out",
                    "password": self.SENTINEL_PASSWORD,
                }
            ],
        }

        with caplog.at_level("ERROR", logger="stargazer.host_collector"):
            with pytest.raises(RuntimeError) as exc_info:
                self._collector().process_adhoc_result(result)

        message = str(exc_info.value)
        assert "Host collection failed: ansible adhoc failed with exit code 4" in message
        assert "host_status=UNREACHABLE" in message
        assert "exit_code=4" in message
        assert "Connection timed out" in message
        assert self.SENTINEL_PASSWORD not in message
        records = [item for item in caplog.records if item.name == "stargazer.host_collector"]
        assert len(records) == 1
        record = records[0]
        assert record.msg == ANSIBLE_ADHOC_FAILED_LOG_TEMPLATE
        assert record.args == (
            "10.233.2.31",
            "ansible adhoc failed with exit code 4",
            "UNREACHABLE",
            "4",
            "Failed to connect to the host via ssh: Connection timed out",
            False,
            "target_unreachable",
        )
        assert record.getMessage().startswith("[Host Collector] event=ansible_adhoc_failed")
        assert "Connection timed out" in record.getMessage()
        assert self.SENTINEL_PASSWORD not in record.getMessage()
        assert self.SENTINEL_PASSWORD not in "".join(map(str, record.args))

    def test_omits_credential_assignment_from_stderr_and_logs(self, caplog):
        result = {
            "success": False,
            "error": "ansible adhoc failed with exit code 4",
            "result": [
                {
                    "host": "10.233.2.31",
                    "raw_status": "UNREACHABLE",
                    "exit_code": 4,
                    "stderr": f"password={self.SENTINEL_PASSWORD} Failed to connect",
                }
            ],
        }

        with caplog.at_level("ERROR", logger="stargazer.host_collector"):
            with pytest.raises(RuntimeError) as exc_info:
                self._collector().process_adhoc_result(result)

        assert self.SENTINEL_PASSWORD not in str(exc_info.value)
        assert "password=[omitted]" in str(exc_info.value)
        record = caplog.records[-1]
        assert record.msg == ANSIBLE_ADHOC_FAILED_LOG_TEMPLATE
        assert self.SENTINEL_PASSWORD not in record.getMessage()
        assert self.SENTINEL_PASSWORD not in "".join(map(str, record.args))

    def test_marks_missing_stderr_when_callback_has_only_exit_code(self):
        result = {
            "success": False,
            "error": "ansible adhoc failed with exit code 4",
            "result": [{"host": "10.233.2.31", "stdout": "", "stderr": ""}],
        }

        with pytest.raises(RuntimeError, match="stderr_missing=true"):
            self._collector().process_adhoc_result(result)

        summary = extract_ansible_failure_summary(result, "10.233.2.31")
        assert summary["stderr_missing"] is True
        assert classify_ansible_failure(summary) == "collection_failed"

    def test_reads_compacted_result_summary_when_per_host_stderr_wiped(self):
        result = {
            "success": False,
            "error": "ansible adhoc failed with exit code 4",
            "result": [
                {
                    "host": "10.233.2.31",
                    "status": "failed",
                    "stdout": "",
                    "stderr": "",
                    "error_message": "",
                }
            ],
            "result_summary": {
                "failure_host": "10.233.2.31",
                "failure_status": "UNREACHABLE",
                "failure_exit_code": 4,
                "failure_stderr": "Failed to connect to the host via ssh: No route to host",
            },
        }

        with pytest.raises(RuntimeError, match="No route to host"):
            self._collector().process_adhoc_result(result)

        summary = extract_ansible_failure_summary(result, "10.233.2.31")
        assert summary["host_status"] == "UNREACHABLE"
        assert summary["exit_code"] == "4"
        assert classify_ansible_failure(summary) == "target_unreachable"

    @pytest.mark.parametrize(
        ("stderr", "expected"),
        [
            (
                "Failed to connect to the host via ssh: Unable to negotiate with the host port 22: "
                "no matching key exchange method found. Their offer: gss-group1-sha1-toWM5Slw5",
                "ssh_algorithm_mismatch",
            ),
            (
                "Unable to negotiate with the host port 22: no matching host key type found. Their offer: ssh-rsa,ssh-dss",
                "ssh_algorithm_mismatch",
            ),
            (
                "Unable to negotiate with the host port 22: no matching cipher found. Their offer: aes128-cbc,3des-cbc",
                "ssh_algorithm_mismatch",
            ),
            (
                "Unable to negotiate with the host port 22: no matching MAC found. Their offer: hmac-sha1",
                "ssh_algorithm_mismatch",
            ),
            ("Failed to connect to the host via ssh: Connection timed out", "target_unreachable"),
            ("Failed to connect to the host via ssh: Connection refused", "target_unreachable"),
            ("Failed to connect to the host via ssh: No route to host", "target_unreachable"),
        ],
    )
    def test_algorithm_mismatch_wins_over_unreachable_status(self, stderr, expected):
        summary = {
            "error": "ansible adhoc failed with exit code 4",
            "host_status": "UNREACHABLE",
            "stderr": stderr,
        }

        assert classify_ansible_failure(summary) == expected

    def test_winrm_rejected_credentials_are_authentication_failed_even_if_unreachable(self):
        summary = {
            "error": "ansible adhoc failed with exit code 4",
            "host_status": "UNREACHABLE",
            "stderr": "basic: the specified credentials were rejected by the server",
        }

        assert classify_ansible_failure(summary) == "authentication_failed"

    def test_logs_ssh_algorithm_mismatch_without_rewriting_unreachable_status(self, caplog):
        stderr = (
            "Failed to connect to the host via ssh: Unable to negotiate with the host port 22: "
            "no matching key exchange method found. Their offer: gss-group1-sha1-toWM5Slw5"
        )
        result = {
            "success": False,
            "error": "ansible adhoc failed with exit code 4",
            "result": [
                {
                    "host": "10.233.2.31",
                    "raw_status": "UNREACHABLE",
                    "exit_code": 4,
                    "stderr": f"password={self.SENTINEL_PASSWORD} {stderr}",
                }
            ],
        }

        with caplog.at_level("ERROR", logger="stargazer.host_collector"):
            with pytest.raises(RuntimeError) as exc_info:
                self._collector().process_adhoc_result(result)

        message = str(exc_info.value)
        assert isinstance(exc_info.value, RuntimeError)
        assert message.startswith("Host collection failed: ansible adhoc failed with exit code 4")
        assert "host_status=UNREACHABLE" in message
        assert "no matching key exchange method found" in message
        assert self.SENTINEL_PASSWORD not in message
        summary = extract_ansible_failure_summary(result, "10.233.2.31")
        assert summary["host_status"] == "UNREACHABLE"
        assert classify_ansible_failure(summary) == "ssh_algorithm_mismatch"
        records = [item for item in caplog.records if item.name == "stargazer.host_collector"]
        assert len(records) == 1
        record = records[0]
        assert record.msg == ANSIBLE_ADHOC_FAILED_LOG_TEMPLATE
        assert record.args[2] == "UNREACHABLE"
        assert record.args[-1] == "ssh_algorithm_mismatch"
        rendered = record.getMessage()
        assert "error_type=ssh_algorithm_mismatch" in rendered
        assert "host_status=UNREACHABLE" in rendered
        assert self.SENTINEL_PASSWORD not in rendered
        assert self.SENTINEL_PASSWORD not in "".join(map(str, record.args))


class TestHostCollectorHelpers:
    def test_extract_json_payload_returns_first_complete_json_object(self):
        stdout = '[WARNING]: interpreter issue\n{"cpu":{"usage_percent":1}}\ntrailing noise'

        assert _extract_json_payload(stdout) == '{"cpu":{"usage_percent":1}}'

    def test_extract_json_payload_skips_invalid_braced_text(self):
        stdout = 'prefix {not json} middle {"cpu":{"usage_percent":2}} suffix'

        assert _extract_json_payload(stdout) == '{"cpu":{"usage_percent":2}}'

    def test_escape_prometheus_label_value_escapes_special_chars(self):
        value = 'foo"bar\\baz\nqux'

        assert _escape_prometheus_label_value(value) == 'foo\\"bar\\\\baz\\nqux'

    def test_encode_ansible_raw_module_args_wraps_aix_heredoc_as_json_raw_params(self):
        command = build_script("aix", ["cpu"])
        encoded = encode_ansible_raw_module_args(command)

        assert encoded.startswith("{")
        assert encoded.endswith("}")
        parsed = json.loads(encoded)
        assert parsed["_raw_params"] == command
        assert "ksh -c" not in command


class TestHostCollectorCredentialDecoding:
    """前端对 encrypted 字段做了 encodeURIComponent，后端需在送往 SSH/WinRM 前解码还原。"""

    def test_linux_password_is_url_decoded(self):
        collector = HostCollector(
            {
                "host": "10.11.27.147",
                "os_type": "linux",
                "username": "root",
                "password": "CW%40roger1117!%40%23",  # encodeURIComponent('CW@roger1117!@#')
                "ansible_node_id": "node1",
            }
        )

        config = collector._resolve_execution_config()

        assert config["host_credentials"][0]["password"] == "CW@roger1117!@#"
        assert json.loads(config["module_args"])["_raw_params"].startswith(f"{LINUX_SCRIPT_WRAPPER_PREFIX} <<'{LINUX_SCRIPT_WRAPPER_EOF}'\n")

    def test_aix_password_is_url_decoded(self):
        collector = HostCollector(
            {
                "host": "10.53.0.150",
                "os_type": "aix",
                "username": "root",
                "password": "aix%40pass2021",
                "ansible_node_id": "node1",
            }
        )

        config = collector._resolve_execution_config()

        assert config["host_credentials"][0]["password"] == "aix@pass2021"
        assert config["module"] == "raw"
        encoded_args = json.loads(config["module_args"])
        assert encoded_args["_raw_params"].startswith("LC_ALL=C LANG=C /usr/bin/ksh <<'")
        assert "ksh -c" not in encoded_args["_raw_params"]

    def test_windows_password_is_url_decoded(self):
        collector = HostCollector(
            {
                "host": "10.11.27.147",
                "os_type": "windows",
                "username": "administrator",
                "password": "p%40ss%20word",  # encodeURIComponent('p@ss word')
                "ansible_node_id": "node1",
            }
        )

        config = collector._resolve_execution_config()

        assert config["host_credentials"][0]["password"] == "p@ss word"

    def test_private_key_content_and_passphrase_are_url_decoded(self):
        collector = HostCollector(
            {
                "host": "10.11.27.147",
                "os_type": "linux",
                "username": "root",
                "auth_type": "private_key",
                "private_key_content": "line1%0Aline2%2Bend",  # encodeURIComponent('line1\nline2+end')
                "private_key_passphrase": "pa%40ss",
                "ansible_node_id": "node1",
            }
        )

        config = collector._resolve_execution_config()
        cred = config["host_credentials"][0]

        assert cred["private_key_content"] == "line1\nline2+end"
        assert cred["private_key_passphrase"] == "pa@ss"

    def test_plain_password_without_encoding_is_unchanged(self):
        collector = HostCollector(
            {
                "host": "10.11.27.147",
                "os_type": "linux",
                "username": "root",
                "password": "simplepass123",
                "ansible_node_id": "node1",
            }
        )

        config = collector._resolve_execution_config()

        assert config["host_credentials"][0]["password"] == "simplepass123"

    def test_plain_credential_encoding_skips_url_decode_for_literal_percent_sequences(
        self,
    ):
        collector = HostCollector(
            {
                "host": "10.11.27.147",
                "os_type": "linux",
                "username": "root",
                "password": "literal%23password",
                "credential_encoding": "plain",
                "ansible_node_id": "node1",
            }
        )

        config = collector._resolve_execution_config()

        assert config["host_credentials"][0]["password"] == "literal%23password"


SOLARIS_LEGACY_SSH_EXTRA_ARGS = "-o KexAlgorithms=+diffie-hellman-group14-sha1 " "-o HostKeyAlgorithms=+ssh-rsa " "-o PubkeyAcceptedKeyTypes=+ssh-rsa"


class TestSolarisLegacySshArgs:
    def _collector(self, os_type, **extra):
        params = {
            "host": "10.1.1.1",
            "os_type": os_type,
            "username": "root",
            "password": "secret",
            "ansible_node_id": "node1",
        }
        params.update(extra)
        return HostCollector(params)

    def test_solaris_password_auth_carries_legacy_ssh_args_and_env_ksh(self):
        config = self._collector("solaris")._resolve_execution_config()
        credential = config["host_credentials"][0]

        assert credential["ssh_extra_args"] == SOLARIS_LEGACY_SSH_EXTRA_ARGS
        assert "+diffie-hellman-group14-sha1" in credential["ssh_extra_args"]
        assert "HostKeyAlgorithms=+ssh-rsa" in credential["ssh_extra_args"]
        assert "PubkeyAcceptedKeyTypes=+ssh-rsa" in credential["ssh_extra_args"]
        assert "diffie-hellman-group1-sha1" not in credential["ssh_extra_args"]
        assert "ssh-dss" not in credential["ssh_extra_args"]
        command = json.loads(config["module_args"])["_raw_params"]
        assert command.startswith("/usr/bin/env LC_ALL=C LANG=C /usr/bin/ksh <<'")

    def test_solaris_private_key_auth_carries_the_same_ssh_args(self):
        config = self._collector(
            "solaris",
            auth_type="private_key",
            private_key_content="line1%0Aline2",
            password="",
        )._resolve_execution_config()
        credential = config["host_credentials"][0]

        assert credential["ssh_extra_args"] == SOLARIS_LEGACY_SSH_EXTRA_ARGS
        assert "password" not in credential
        assert credential["private_key_content"] == "line1\nline2"

    @pytest.mark.parametrize("os_type", ["linux", "windows", "aix", "freebsd", "hpux"])
    def test_other_os_does_not_carry_solaris_ssh_args(self, os_type):
        credential = self._collector(os_type)._resolve_execution_config()["host_credentials"][0]

        assert "ssh_extra_args" not in credential


@pytest.mark.asyncio
class TestHostRemoteMonitorTask:
    async def test_collect_host_metrics_task_submits_callback_flow_and_returns_queued_status(self, monkeypatch):
        import core.host_remote_callback as host_remote_callback_module
        import tasks.collectors.host_collector as host_collector_module

        class UnexpectedNatsServerModule(types.ModuleType):
            def __getattr__(self, name):
                raise AssertionError("collect_host_metrics_task must not depend on service.nats_server")

        monkeypatch.setitem(
            sys.modules,
            "service.nats_server",
            UnexpectedNatsServerModule("service.nats_server"),
        )
        monitor_handler = _load_monitor_handler_module(monkeypatch)
        monkeypatch.setattr(monitor_handler.time, "time", lambda: 1234.567)
        accepted_response = {
            "success": True,
            "result": {
                "accepted": True,
                "status": "queued",
                "task_id": "collect-task-1",
            },
        }
        call_order = []

        async def submit_collection(task_id, callback_subject, callback_payload):
            call_order.append(("submit", task_id, callback_subject, callback_payload))
            return accepted_response

        submit_collection = AsyncMock(side_effect=submit_collection)
        collect = AsyncMock(side_effect=AssertionError("collect should not be called"))

        class FakeCollector:
            def __init__(self, params):
                self.params = params
                self.collect = collect
                self.submit_collection = submit_collection

        monkeypatch.setattr(host_collector_module, "HostCollector", FakeCollector)
        stored_callback_contexts = {}

        async def store_callback_context(task_id, callback_params, ctx):
            call_order.append(("store", task_id, callback_params, ctx))
            stored_callback_contexts[task_id] = {
                "callback_deadline_at": None,
            }

        store_callback_context = AsyncMock(side_effect=store_callback_context)

        async def mark_submit_accepted(task_id):
            stored_callback_contexts[task_id]["callback_deadline_at"] = (
                1234567 + host_remote_callback_module.HOST_REMOTE_CALLBACK_DEADLINE_SECONDS * 1000
            )

        monkeypatch.setattr(
            host_remote_callback_module,
            "store_host_remote_callback_context",
            store_callback_context,
        )
        monkeypatch.setattr(
            host_remote_callback_module,
            "mark_host_remote_submit_accepted",
            AsyncMock(side_effect=mark_submit_accepted),
        )

        nats_server = _load_nats_server_module(monkeypatch)
        params = _build_host_params()
        result = await monitor_handler.collect_host_metrics_task({}, params, "collect-task-1")
        callback_subject = host_remote_callback_module.get_host_remote_callback_subject()
        registered_service_name = nats_server.get_nats().service_name
        registered_subject = host_remote_callback_module.get_host_remote_callback_subject(registered_service_name)

        assert result["task_id"] == "collect-task-1"
        assert result["status"] == "queued"
        assert result["monitor_type"] == "host"
        assert result["accepted_task_id"] == "collect-task-1"
        assert result["defer_running_clear"] is True
        assert result["submitted_at"] == 1234567
        collect.assert_not_awaited()
        assert host_remote_callback_module.HOST_REMOTE_CALLBACK_HANDLER == "host_remote.callback"
        assert registered_service_name == host_remote_callback_module.get_stargazer_service_name()
        assert callback_subject == registered_subject
        assert nats_server.get_nats().handlers[host_remote_callback_module.HOST_REMOTE_CALLBACK_HANDLER] is nats_server.handle_host_remote_callback
        assert nats_server.get_nats().handler_queues[
            host_remote_callback_module.HOST_REMOTE_CALLBACK_HANDLER
        ] == host_remote_callback_module.get_host_remote_callback_queue(registered_service_name)
        submit_collection.assert_awaited_once_with(
            "collect-task-1",
            callback_subject,
            {
                "collect_task_id": "collect-task-1",
                "instance_id": "region1_host_10.0.0.9",
                "instance_name": "10.0.0.9",
                "model_id": "host",
            },
        )
        store_callback_context.assert_awaited_once_with(
            "collect-task-1",
            {
                "callback_timestamp": 1234567,
                "host": "10.0.0.9",
                "os_type": "linux",
                "monitor_type": "host",
                "tags": {"instance_id": "region1_host_10.0.0.9"},
            },
            {},
        )
        loaded_context = stored_callback_contexts["collect-task-1"]
        assert loaded_context["callback_deadline_at"] is not None
        assert loaded_context["callback_deadline_at"] >= (1234567 + host_remote_callback_module.HOST_REMOTE_CALLBACK_DEADLINE_SECONDS * 1000)
        assert [entry[0] for entry in call_order] == ["store", "submit"]

    async def test_collect_host_metrics_task_publishes_error_metrics_on_submission_failure(self, monkeypatch):
        import core.host_remote_callback as host_remote_callback_module
        import core.nats as core_nats
        import tasks.collectors.host_collector as host_collector_module
        from tasks.handlers import monitor_handler

        influxdb_client_module = types.ModuleType("influxdb_client")
        influxdb_client_module.Point = MagicMock()
        influxdb_client_module.WritePrecision = MagicMock()
        monkeypatch.setitem(sys.modules, "influxdb_client", influxdb_client_module)
        import tasks.utils.metrics_helper as metrics_helper_module
        import tasks.utils.nats_helper as nats_helper_module

        submit_collection = AsyncMock(side_effect=RuntimeError("submission failed"))
        publish_metrics = AsyncMock()
        error_metrics = 'monitor_collection_status{status="error"} 1 1\n'

        class FakeCollector:
            def __init__(self, params):
                self.submit_collection = submit_collection

        monkeypatch.setattr(host_collector_module, "HostCollector", FakeCollector)
        monkeypatch.setattr(
            core_nats,
            "get_nats",
            lambda: types.SimpleNamespace(service_name="stargazer-service"),
        )
        monkeypatch.setattr(
            host_remote_callback_module,
            "store_host_remote_callback_context",
            AsyncMock(),
        )
        monkeypatch.setattr(
            host_remote_callback_module,
            "clear_host_remote_callback_context",
            AsyncMock(),
        )
        monkeypatch.setattr(nats_helper_module, "publish_metrics_to_nats", publish_metrics)
        monkeypatch.setattr(
            metrics_helper_module,
            "generate_monitor_error_metrics",
            MagicMock(return_value=error_metrics),
        )

        params = _build_host_params()
        result = await monitor_handler.collect_host_metrics_task({"job": "ctx"}, params, "collect-task-2")

        assert result["status"] == "failed"
        assert result["error"] == "submission failed"
        publish_metrics.assert_awaited_once_with({"job": "ctx"}, error_metrics, params, "collect-task-2")

    async def test_collect_host_metrics_task_clears_pre_stored_context_when_submission_fails(self, monkeypatch):
        import core.host_remote_callback as host_remote_callback_module
        import core.nats as core_nats
        import tasks.collectors.host_collector as host_collector_module
        from tasks.handlers import monitor_handler

        influxdb_client_module = types.ModuleType("influxdb_client")
        influxdb_client_module.Point = MagicMock()
        influxdb_client_module.WritePrecision = MagicMock()
        monkeypatch.setitem(sys.modules, "influxdb_client", influxdb_client_module)
        import tasks.utils.metrics_helper as metrics_helper_module
        import tasks.utils.nats_helper as nats_helper_module

        call_order = []

        async def submit_collection(task_id, callback_subject, callback_payload):
            call_order.append(("submit", task_id, callback_subject, callback_payload))
            raise RuntimeError("submission failed")

        submit_collection = AsyncMock(side_effect=submit_collection)
        publish_metrics = AsyncMock()
        error_metrics = 'monitor_collection_status{status="error"} 1 1\n'

        class FakeCollector:
            def __init__(self, params):
                self.submit_collection = submit_collection

        async def store_callback_context(task_id, callback_params, ctx):
            call_order.append(("store", task_id, callback_params, ctx))

        store_callback_context = AsyncMock(side_effect=store_callback_context)

        async def clear_callback_context(task_id):
            call_order.append(("clear", task_id))

        clear_callback_context = AsyncMock(side_effect=clear_callback_context)

        monkeypatch.setattr(host_collector_module, "HostCollector", FakeCollector)
        monkeypatch.setattr(monitor_handler.time, "time", lambda: 1234.567)
        monkeypatch.setattr(
            core_nats,
            "get_nats",
            lambda: types.SimpleNamespace(service_name="stargazer-service"),
        )
        monkeypatch.setattr(
            host_remote_callback_module,
            "store_host_remote_callback_context",
            store_callback_context,
        )
        monkeypatch.setattr(
            host_remote_callback_module,
            "clear_host_remote_callback_context",
            clear_callback_context,
        )
        monkeypatch.setattr(nats_helper_module, "publish_metrics_to_nats", publish_metrics)
        monkeypatch.setattr(
            metrics_helper_module,
            "generate_monitor_error_metrics",
            MagicMock(return_value=error_metrics),
        )

        params = _build_host_params()
        result = await monitor_handler.collect_host_metrics_task({"job": "ctx"}, params, "collect-task-3")

        assert result["status"] == "failed"
        store_callback_context.assert_awaited_once_with(
            "collect-task-3",
            {
                "callback_timestamp": 1234567,
                "host": "10.0.0.9",
                "os_type": "linux",
                "monitor_type": "host",
                "tags": {"instance_id": "region1_host_10.0.0.9"},
            },
            {"job": "ctx"},
        )
        submit_collection.assert_awaited_once()
        clear_callback_context.assert_awaited_once_with("collect-task-3")
        assert [entry[0] for entry in call_order] == ["store", "submit", "clear"]


class TestMonitorPublishFailureHandling:
    def test_collect_vmware_metrics_task_skips_synthetic_error_metrics_when_delivery_detected(self, monkeypatch):
        influxdb_client_module = types.ModuleType("influxdb_client")
        influxdb_client_module.Point = MagicMock()
        influxdb_client_module.WritePrecision = MagicMock()
        monkeypatch.setitem(sys.modules, "influxdb_client", influxdb_client_module)

        import tasks.collectors.vmware_collector as vmware_collector_module
        import tasks.utils.metrics_helper as metrics_helper_module
        import tasks.utils.nats_helper as nats_helper_module
        from tasks.utils.nats_helper import MetricsPublishError

        monitor_handler = _load_monitor_handler_module(monkeypatch)
        publish_calls = []
        error_metrics_factory = MagicMock(return_value="synthetic-error-metrics")

        class FakeCollector:
            def __init__(self, params):
                self.params = params

            async def collect(self):
                return "vmware_real_metrics"

        async def fake_publish_metrics_to_nats(ctx, metrics_data, params, task_id):
            publish_calls.append(metrics_data)
            if metrics_data == "vmware_real_metrics":
                raise MetricsPublishError(
                    task_id=task_id,
                    subject="metrics.vmware",
                    total_lines=1,
                    success_count=0,
                    delivery_detected=True,
                    attempts=1,
                    reason="flush failed after writes",
                )
            return 1

        monkeypatch.setattr(vmware_collector_module, "VmwareCollector", FakeCollector)
        monkeypatch.setattr(nats_helper_module, "publish_metrics_to_nats", fake_publish_metrics_to_nats)
        monkeypatch.setattr(
            metrics_helper_module,
            "generate_monitor_error_metrics",
            error_metrics_factory,
        )

        result = asyncio.run(
            monitor_handler.collect_vmware_metrics_task(
                {"job": "ctx"},
                {"host": "10.0.0.10", "monitor_type": "vmware_vc"},
                "vmware-task-1",
            )
        )

        assert result["status"] == "failed"
        assert publish_calls == ["vmware_real_metrics"]
        error_metrics_factory.assert_not_called()

    def test_collect_vmware_metrics_task_publishes_synthetic_error_metrics_when_delivery_not_detected(self, monkeypatch):
        influxdb_client_module = types.ModuleType("influxdb_client")
        influxdb_client_module.Point = MagicMock()
        influxdb_client_module.WritePrecision = MagicMock()
        monkeypatch.setitem(sys.modules, "influxdb_client", influxdb_client_module)

        import tasks.collectors.vmware_collector as vmware_collector_module
        import tasks.utils.metrics_helper as metrics_helper_module
        import tasks.utils.nats_helper as nats_helper_module
        from tasks.utils.nats_helper import MetricsPublishError

        monitor_handler = _load_monitor_handler_module(monkeypatch)
        publish_calls = []
        error_metrics_factory = MagicMock(return_value="synthetic-error-metrics")

        class FakeCollector:
            def __init__(self, params):
                self.params = params

            async def collect(self):
                return "vmware_real_metrics"

        async def fake_publish_metrics_to_nats(ctx, metrics_data, params, task_id):
            publish_calls.append(metrics_data)
            if metrics_data == "vmware_real_metrics":
                raise MetricsPublishError(
                    task_id=task_id,
                    subject="metrics.vmware",
                    total_lines=1,
                    success_count=0,
                    delivery_detected=False,
                    attempts=2,
                    reason="delivery never confirmed",
                )
            return 1

        monkeypatch.setattr(vmware_collector_module, "VmwareCollector", FakeCollector)
        monkeypatch.setattr(nats_helper_module, "publish_metrics_to_nats", fake_publish_metrics_to_nats)
        monkeypatch.setattr(
            metrics_helper_module,
            "generate_monitor_error_metrics",
            error_metrics_factory,
        )

        result = asyncio.run(
            monitor_handler.collect_vmware_metrics_task(
                {"job": "ctx"},
                {"host": "10.0.0.10", "monitor_type": "vmware_vc"},
                "vmware-task-2",
            )
        )

        assert result["status"] == "failed"
        assert publish_calls == ["vmware_real_metrics", "synthetic-error-metrics"]
        error_metrics_factory.assert_called_once()


@pytest.mark.asyncio
class TestHostCollectorCollect:
    """测试完整采集流程（mock Ansible RPC）"""

    @patch("core.ansible_rpc.ansible_adhoc", new_callable=AsyncMock)
    async def test_submit_collection_passes_callback_and_returns_accepted_response(self, mock_adhoc):
        mock_adhoc.return_value = {
            "success": True,
            "result": {
                "accepted": True,
                "status": "queued",
                "task_id": "collect-123",
            },
        }

        collector = HostCollector(
            {
                "host": "10.0.0.1",
                "os_type": "linux",
                "username": "root",
                "password": "secret",
                "port": "22",
                "ansible_node_id": "region1",
                "metrics_modules": "cpu",
                "tags": {"instance_id": "region1_host_10.0.0.1"},
            }
        )

        result = await collector.submit_collection(
            "collect-123",
            "stargazer.host.callback",
            {
                "collect_task_id": "collect-123",
                "instance_id": "region1_host_10.0.0.1",
                "instance_name": "10.0.0.1",
                "model_id": "host",
            },
        )

        assert result["result"]["accepted"] is True
        assert result["result"]["status"] == "queued"
        assert result["result"]["task_id"] == "collect-123"

        mock_adhoc.assert_called_once()
        call_kwargs = mock_adhoc.call_args[1]
        assert call_kwargs["ansible_node_id"] == "region1"
        assert call_kwargs["module"] == "raw"
        assert call_kwargs["host_credentials"][0]["connection"] == "ssh"
        assert call_kwargs["task_id"] == "collect-123"
        assert call_kwargs["callback"] == {
            "collect_task_id": "collect-123",
            "instance_id": "region1_host_10.0.0.1",
            "instance_name": "10.0.0.1",
            "model_id": "host",
            "subject": "stargazer.host.callback",
            "timeout": HOST_REMOTE_CALLBACK_REQUEST_TIMEOUT,
        }

    @patch("core.ansible_rpc.ansible_adhoc", new_callable=AsyncMock)
    async def test_submit_collection_uses_configured_callback_timeout(self, mock_adhoc):
        mock_adhoc.return_value = {
            "success": True,
            "result": {"accepted": True, "status": "queued"},
        }

        collector = HostCollector(
            {
                "host": "10.0.0.1",
                "os_type": "linux",
                "username": "root",
                "password": "secret",
                "port": "22",
                "ansible_node_id": "region1",
                "metrics_modules": "cpu",
                "host_remote_callback_timeout": 90,
                "tags": {"instance_id": "region1_host_10.0.0.1"},
            }
        )

        await collector.submit_collection(
            "collect-123",
            "stargazer.host.callback",
            {"collect_task_id": "collect-123"},
        )

        assert mock_adhoc.call_args[1]["callback"]["timeout"] == 90

    async def test_process_adhoc_result_returns_prometheus_metrics(self):
        collector = HostCollector(
            {
                "host": "10.0.0.1",
                "os_type": "linux",
                "username": "root",
                "password": "secret",
                "ansible_node_id": "region1",
                "metrics_modules": "cpu",
                "tags": {"instance_id": "region1_host_10.0.0.1"},
            }
        )

        result = {
            "success": True,
            "result": {
                "contacted": {
                    "10.0.0.1": {
                        "stdout": json.dumps(
                            {
                                "cpu": {
                                    "usage_percent": 25.0,
                                    "core_count": 4,
                                    "load_1m": 0.5,
                                    "load_5m": 0.3,
                                    "load_15m": 0.1,
                                }
                            }
                        ),
                        "rc": 0,
                    }
                }
            },
        }

        metrics = collector.process_adhoc_result(result)

        assert "host_cpu_usage_percent" in metrics
        assert 'instance_id="region1_host_10.0.0.1"' in metrics

    async def test_process_adhoc_result_supports_callback_result_list(self):
        collector = HostCollector(
            {
                "host": "10.0.0.8",
                "os_type": "linux",
                "username": "root",
                "password": "secret",
                "ansible_node_id": "region1",
                "metrics_modules": "cpu",
                "tags": {"instance_id": "region1_host_10.0.0.8"},
            }
        )

        result = {
            "task_id": "task-123",
            "success": True,
            "result": [
                {
                    "host": "10.0.0.8",
                    "status": "success",
                    "stdout": json.dumps(
                        {
                            "cpu": {
                                "usage_percent": 25.0,
                                "core_count": 4,
                                "load_1m": 0.5,
                                "load_5m": 0.3,
                                "load_15m": 0.1,
                            }
                        }
                    ),
                    "stderr": "",
                    "exit_code": 0,
                }
            ],
        }

        metrics = collector.process_adhoc_result(result)

        assert "host_cpu_usage_percent" in metrics
        assert 'instance_id="region1_host_10.0.0.8"' in metrics

    async def test_process_adhoc_result_uses_stored_callback_timestamp(self):
        collector = HostCollector(
            {
                "host": "10.0.0.8",
                "os_type": "linux",
                "username": "root",
                "password": "secret",
                "ansible_node_id": "region1",
                "metrics_modules": "cpu",
                "callback_timestamp": 1234567890000,
                "tags": {"instance_id": "region1_host_10.0.0.8"},
            }
        )

        result = {
            "task_id": "task-123",
            "success": True,
            "result": [
                {
                    "host": "10.0.0.8",
                    "status": "success",
                    "stdout": json.dumps(
                        {
                            "cpu": {
                                "usage_percent": 25.0,
                                "core_count": 4,
                                "load_1m": 0.5,
                                "load_5m": 0.3,
                                "load_15m": 0.1,
                            }
                        }
                    ),
                    "stderr": "",
                    "exit_code": 0,
                }
            ],
        }

        metrics = collector.process_adhoc_result(result)

        assert "1234567890000" in metrics

    async def test_process_adhoc_result_reuses_stored_callback_timestamp_on_retry(self):
        collector = HostCollector(
            {
                "host": "10.0.0.8",
                "os_type": "linux",
                "username": "root",
                "password": "secret",
                "ansible_node_id": "region1",
                "metrics_modules": "cpu",
                "callback_timestamp": 1234567890000,
                "tags": {"instance_id": "region1_host_10.0.0.8"},
            }
        )

        result = {
            "task_id": "task-123",
            "success": True,
            "result": [
                {
                    "host": "10.0.0.8",
                    "status": "success",
                    "stdout": json.dumps(
                        {
                            "cpu": {
                                "usage_percent": 25.0,
                                "core_count": 4,
                                "load_1m": 0.5,
                                "load_5m": 0.3,
                                "load_15m": 0.1,
                            }
                        }
                    ),
                    "stderr": "",
                    "exit_code": 0,
                }
            ],
        }

        first_metrics = collector.process_adhoc_result(result)
        second_metrics = collector.process_adhoc_result(result)

        assert first_metrics == second_metrics

    @patch("tasks.collectors.host_collector.time.time", return_value=1234.567)
    async def test_process_adhoc_result_without_callback_timestamp_uses_current_time(self, _mock_time):
        collector = HostCollector(
            {
                "host": "10.0.0.8",
                "os_type": "linux",
                "username": "root",
                "password": "secret",
                "ansible_node_id": "region1",
                "metrics_modules": "cpu",
                "tags": {"instance_id": "region1_host_10.0.0.8"},
            }
        )

        result = {
            "task_id": "task-123",
            "success": True,
            "result": [
                {
                    "host": "10.0.0.8",
                    "status": "success",
                    "stdout": json.dumps(
                        {
                            "cpu": {
                                "usage_percent": 25.0,
                                "core_count": 4,
                                "load_1m": 0.5,
                                "load_5m": 0.3,
                                "load_15m": 0.1,
                            }
                        }
                    ),
                    "stderr": "",
                    "exit_code": 0,
                }
            ],
        }

        metrics = collector.process_adhoc_result(result)

        assert "1234567" in metrics

    @patch("core.ansible_rpc.ansible_adhoc", new_callable=AsyncMock)
    async def test_successful_collect_linux(self, mock_adhoc):
        mock_adhoc.return_value = {
            "success": True,
            "result": {
                "contacted": {
                    "10.0.0.1": {
                        "stdout": json.dumps(
                            {
                                "cpu": {
                                    "usage_percent": 25.0,
                                    "core_count": 4,
                                    "load_1m": 0.5,
                                    "load_5m": 0.3,
                                    "load_15m": 0.1,
                                },
                                "mem": {
                                    "total_bytes": 8000000000,
                                    "used_bytes": 4000000000,
                                    "available_bytes": 4000000000,
                                    "swap_total_bytes": 0,
                                    "swap_used_bytes": 0,
                                },
                            }
                        ),
                        "rc": 0,
                    }
                }
            },
        }

        collector = HostCollector(
            {
                "host": "10.0.0.1",
                "os_type": "linux",
                "username": "root",
                "password": "secret",
                "port": "22",
                "ansible_node_id": "region1",
                "metrics_modules": "cpu,mem",
                "tags": {"instance_id": "region1_host_10.0.0.1"},
            }
        )

        result = await collector.collect()
        assert "host_cpu_usage_percent" in result
        assert "host_mem_total_bytes" in result
        assert 'instance_id="region1_host_10.0.0.1"' in result

        # 验证 adhoc 调用参数
        mock_adhoc.assert_called_once()
        call_kwargs = mock_adhoc.call_args[1]
        assert call_kwargs["ansible_node_id"] == "region1"
        assert call_kwargs["module"] == "raw"
        assert call_kwargs["host_credentials"][0]["connection"] == "ssh"

    @patch("core.ansible_rpc.ansible_adhoc", new_callable=AsyncMock)
    async def test_successful_collect_windows(self, mock_adhoc):
        mock_adhoc.return_value = {
            "success": True,
            "result": {
                "contacted": {
                    "10.0.0.2": {
                        "stdout": json.dumps(
                            {
                                "cpu": {
                                    "usage_percent": 60.0,
                                    "core_count": 8,
                                    "load_1m": 0,
                                    "load_5m": 0,
                                    "load_15m": 0,
                                },
                            }
                        ),
                        "rc": 0,
                    }
                }
            },
        }

        collector = HostCollector(
            {
                "host": "10.0.0.2",
                "os_type": "windows",
                "username": "Administrator",
                "password": "secret",
                "port": "5986",
                "ansible_node_id": "region1",
                "metrics_modules": "cpu",
                "tags": {"instance_id": "region1_host_10.0.0.2"},
            }
        )

        result = await collector.collect()
        assert "host_cpu_usage_percent" in result

        call_kwargs = mock_adhoc.call_args[1]
        assert call_kwargs["module"] == "win_shell"
        assert call_kwargs["host_credentials"][0]["connection"] == "winrm"
        assert call_kwargs["host_credentials"][0]["port"] == 5986
        assert call_kwargs["host_credentials"][0]["winrm_scheme"] == "https"
        assert call_kwargs["host_credentials"][0]["winrm_transport"] == "ntlm"
        assert call_kwargs["host_credentials"][0]["winrm_cert_validation"] is False

    @patch("core.ansible_rpc.ansible_adhoc", new_callable=AsyncMock)
    async def test_successful_collect_windows_passes_explicit_winrm_options(self, mock_adhoc):
        mock_adhoc.return_value = {
            "success": True,
            "result": {
                "contacted": {
                    "10.0.0.2": {
                        "stdout": json.dumps(
                            {
                                "cpu": {
                                    "usage_percent": 60.0,
                                    "core_count": 8,
                                    "load_1m": 0,
                                    "load_5m": 0,
                                    "load_15m": 0,
                                },
                            }
                        ),
                        "rc": 0,
                    }
                }
            },
        }

        collector = HostCollector(
            {
                "host": "10.0.0.2",
                "os_type": "windows",
                "username": "Administrator",
                "password": "secret",
                "port": "5985",
                "winrm_scheme": "http",
                "winrm_transport": "basic",
                "winrm_cert_validation": "true",
                "ansible_node_id": "region1",
                "metrics_modules": ["cpu"],
                "tags": {"instance_id": "region1_host_10.0.0.2"},
            }
        )

        await collector.collect()

        host_cred = mock_adhoc.call_args[1]["host_credentials"][0]
        assert host_cred["port"] == 5985
        assert host_cred["winrm_scheme"] == "http"
        assert host_cred["winrm_transport"] == "basic"
        assert host_cred["winrm_cert_validation"] is True

    @patch("core.ansible_rpc.ansible_adhoc", new_callable=AsyncMock)
    async def test_successful_collect_linux_private_key_credentials(self, mock_adhoc):
        mock_adhoc.return_value = {
            "success": True,
            "result": {
                "contacted": {
                    "10.0.0.1": {
                        "stdout": json.dumps(
                            {
                                "cpu": {
                                    "usage_percent": 25.0,
                                    "core_count": 4,
                                    "load_1m": 0.5,
                                    "load_5m": 0.3,
                                    "load_15m": 0.1,
                                },
                            }
                        ),
                        "rc": 0,
                    }
                }
            },
        }

        collector = HostCollector(
            {
                "host": "10.0.0.1",
                "os_type": "linux",
                "username": "root",
                "auth_type": "private_key",
                "private_key_content": "-----BEGIN PRIVATE KEY-----\nsecret\n-----END PRIVATE KEY-----",
                "private_key_passphrase": "key-pass",
                "port": "22",
                "ansible_node_id": "region1",
                "metrics_modules": ["cpu", "system"],
                "tags": {"instance_id": "region1_host_10.0.0.1"},
            }
        )

        await collector.collect()

        call_kwargs = mock_adhoc.call_args[1]
        host_cred = call_kwargs["host_credentials"][0]
        assert host_cred["connection"] == "ssh"
        assert "password" not in host_cred
        assert host_cred["private_key_content"].startswith("-----BEGIN PRIVATE KEY-----")
        assert host_cred["private_key_passphrase"] == "key-pass"
        assert "system" in call_kwargs["module_args"]

    @patch("core.ansible_rpc.ansible_adhoc", new_callable=AsyncMock)
    async def test_adhoc_failure_raises(self, mock_adhoc):
        mock_adhoc.return_value = {
            "success": False,
            "error": "Connection refused",
        }

        collector = HostCollector(
            {
                "host": "10.0.0.3",
                "os_type": "linux",
                "username": "root",
                "password": "secret",
                "ansible_node_id": "region1",
                "metrics_modules": "cpu",
                "tags": {"instance_id": "x"},
            }
        )

        with pytest.raises(RuntimeError, match="Host collection failed"):
            await collector.collect()

    @patch("core.ansible_rpc.ansible_adhoc", new_callable=AsyncMock)
    async def test_invalid_json_raises(self, mock_adhoc):
        mock_adhoc.return_value = {
            "success": True,
            "result": {"contacted": {"10.0.0.1": {"stdout": "not json at all", "rc": 0}}},
        }

        collector = HostCollector(
            {
                "host": "10.0.0.1",
                "os_type": "linux",
                "username": "root",
                "password": "secret",
                "ansible_node_id": "region1",
                "metrics_modules": "cpu",
                "tags": {"instance_id": "x"},
            }
        )

        with pytest.raises(RuntimeError, match="Failed to parse metrics JSON"):
            await collector.collect()

    @patch("core.ansible_rpc.ansible_adhoc", new_callable=AsyncMock)
    async def test_process_adhoc_result_extracts_json_from_warning_polluted_stdout(self, mock_adhoc):
        warning_stdout = (
            "[WARNING]: Platform linux on host 10.0.0.1 is using the discovered Python interpreter\n"
            '{"cpu":{"usage_percent":25.0,"core_count":4,"load_1m":0.5,"load_5m":0.3,"load_15m":0.1}}\n'
            "shared connection closed\n"
        )
        mock_adhoc.return_value = {
            "success": True,
            "result": {"contacted": {"10.0.0.1": {"stdout": warning_stdout, "rc": 0}}},
        }

        collector = HostCollector(
            {
                "host": "10.0.0.1",
                "os_type": "linux",
                "username": "root",
                "password": "secret",
                "ansible_node_id": "region1",
                "metrics_modules": "cpu",
                "tags": {"instance_id": "x"},
            }
        )

        result = await collector.collect()

        assert "host_cpu_usage_percent" in result
        assert "25.0" in result

    @patch("core.infra.ansible_rpc.ansible_adhoc", new_callable=AsyncMock)
    async def test_successful_collect_linux_uses_bash_wrapped_script(self, mock_adhoc):
        mock_adhoc.return_value = {
            "success": True,
            "result": {
                "contacted": {
                    "10.0.0.1": {
                        "stdout": json.dumps(
                            {
                                "cpu": {
                                    "usage_percent": 25.0,
                                    "core_count": 4,
                                    "load_1m": 0.5,
                                    "load_5m": 0.3,
                                    "load_15m": 0.1,
                                },
                            }
                        ),
                        "rc": 0,
                    }
                }
            },
        }

        collector = HostCollector(
            {
                "host": "10.0.0.1",
                "os_type": "linux",
                "username": "root",
                "password": "secret",
                "port": "22",
                "ansible_node_id": "region1",
                "metrics_modules": "cpu",
                "tags": {"instance_id": "region1_host_10.0.0.1"},
            }
        )

        await collector.collect()

        call_kwargs = mock_adhoc.call_args[1]
        assert json.loads(call_kwargs["module_args"])["_raw_params"].startswith(f"{LINUX_SCRIPT_WRAPPER_PREFIX} <<'{LINUX_SCRIPT_WRAPPER_EOF}'\n")

    @patch("core.ansible_rpc.ansible_adhoc", new_callable=AsyncMock)
    async def test_default_modules_when_invalid(self, mock_adhoc):
        """当 metrics_modules 全部无效时，应使用所有默认模块"""
        mock_adhoc.return_value = {
            "success": True,
            "result": {
                "contacted": {
                    "10.0.0.1": {
                        "stdout": '{"cpu": {"usage_percent": 1, "core_count": 1, "load_1m": 0, "load_5m": 0, "load_15m": 0}}',
                        "rc": 0,
                    }
                }
            },
        }

        collector = HostCollector(
            {
                "host": "10.0.0.1",
                "os_type": "linux",
                "username": "root",
                "password": "secret",
                "ansible_node_id": "region1",
                "metrics_modules": "invalid1,invalid2",
                "tags": {"instance_id": "x"},
            }
        )

        result = await collector.collect()
        # 应该正常完成（使用全部模块的脚本）
        assert "host_cpu" in result


class TestHostRemoteCallbackHelper:
    def test_get_host_remote_callback_subject_uses_service_name(self):
        import core.host_remote_callback as host_remote_callback_module

        assert host_remote_callback_module.get_host_remote_callback_subject("stargazer-service") == ("stargazer-service.host_remote.callback")

    def test_get_host_remote_callback_queue_uses_service_name(self):
        import core.host_remote_callback as host_remote_callback_module

        assert host_remote_callback_module.get_host_remote_callback_queue("stargazer-service") == ("stargazer-service.host_remote.callback")

    @pytest.mark.asyncio
    async def test_store_load_and_clear_host_remote_callback_context_with_fake_redis_pool(self, monkeypatch):
        import core.host_remote_callback as host_remote_callback_module

        fake_pool = _install_fake_host_remote_callback_pool(monkeypatch)
        params = {"host": "10.0.0.9"}
        ctx = {"trace_id": "abc"}

        await host_remote_callback_module.store_host_remote_callback_context(
            "task-redis",
            params,
            ctx,
            ttl_seconds=123,
        )

        loaded = await host_remote_callback_module.load_host_remote_callback_context("task-redis")
        cleared = await host_remote_callback_module.clear_host_remote_callback_context("task-redis")

        stored = json.loads(fake_pool.last_set[1])
        assert fake_pool.last_set[0] == "host_remote:callback_context:task-redis"
        assert fake_pool.last_set[2] == 123
        assert stored["ctx"] == ctx
        assert stored["params"] == params
        assert stored["callback_deadline_at"] is None
        assert loaded["ctx"] == ctx
        assert loaded["params"] == params
        assert loaded["callback_deadline_at"] is None
        assert cleared["ctx"] == ctx
        assert cleared["params"] == params
        assert cleared["callback_deadline_at"] is None
        assert fake_pool.deleted_keys == ["host_remote:callback_context:task-redis"]

    @pytest.mark.asyncio
    async def test_store_host_remote_callback_context_does_not_start_deadline_until_submit_accepted(self, monkeypatch):
        import core.host_remote_callback as host_remote_callback_module

        fake_pool = _install_fake_host_remote_callback_pool(monkeypatch)
        monkeypatch.setattr(host_remote_callback_module, "_now_ms", lambda: 1000)

        await host_remote_callback_module.store_host_remote_callback_context("task-deadline", {"host": "10.0.0.9"})

        stored = json.loads(fake_pool.last_set[1])
        assert stored["callback_deadline_at"] is None

    @pytest.mark.asyncio
    async def test_mark_host_remote_submit_accepted_sets_deadline_from_accept_time(self, monkeypatch):
        import core.host_remote_callback as host_remote_callback_module

        _install_fake_host_remote_callback_pool(monkeypatch)
        log_events = []
        monkeypatch.setattr(
            host_remote_callback_module,
            "log_host_remote_event",
            lambda event, task_id, level="info", **fields: log_events.append((event, task_id, fields)),
        )
        monkeypatch.setattr(host_remote_callback_module, "_now_ms", lambda: 1000)

        await host_remote_callback_module.store_host_remote_callback_context("task-deadline", {"host": "10.0.0.9"})
        monkeypatch.setattr(host_remote_callback_module, "_now_ms", lambda: 5000)

        updated = await host_remote_callback_module.mark_host_remote_submit_accepted("task-deadline")

        assert updated["callback_deadline_at"] == 5000 + host_remote_callback_module.HOST_REMOTE_CALLBACK_DEADLINE_SECONDS * 1000
        assert any(event == "callback_deadline_started" for event, _task_id, _fields in log_events)


@pytest.mark.asyncio
class TestHostRemoteCallbackHandler:
    async def test_host_remote_callback_handler_registration_uses_queue_group(self, monkeypatch):
        nats_server = _load_nats_server_module(monkeypatch)
        service_name = nats_server.get_nats().service_name

        assert nats_server.get_nats().handler_queues[
            nats_server.host_remote_callback.HOST_REMOTE_CALLBACK_HANDLER
        ] == nats_server.host_remote_callback.get_host_remote_callback_queue(service_name)

    async def test_host_remote_callback_handler_reads_context_via_shared_helper(self, monkeypatch):
        nats_server = _load_nats_server_module(monkeypatch)
        params = _build_host_params()
        callback_payload = {
            "task_id": "task-122",
            "success": True,
            "result": [
                {
                    "host": "10.0.0.9",
                    "status": "success",
                    "stdout": json.dumps(
                        {
                            "cpu": {
                                "usage_percent": 42.0,
                                "core_count": 4,
                                "load_1m": 0.2,
                                "load_5m": 0.1,
                                "load_15m": 0.05,
                            }
                        }
                    ),
                    "stderr": "",
                    "exit_code": 0,
                }
            ],
        }
        load_context = AsyncMock(return_value={"ctx": {}, "params": params})
        record_callback_payload = AsyncMock(return_value={"ctx": {}, "params": params, "raw_callback": callback_payload})
        mark_processing_enqueued = AsyncMock()
        enqueue_processing = AsyncMock(
            return_value={
                "task_id": "task-122",
                "job_id": "process_host_remote_callback:task-122",
                "status": "queued",
            }
        )
        monkeypatch.setattr(
            nats_server.host_remote_callback,
            "load_host_remote_callback_context",
            load_context,
        )
        monkeypatch.setattr(
            nats_server.host_remote_callback,
            "record_host_remote_callback_payload",
            record_callback_payload,
        )
        monkeypatch.setattr(
            nats_server.host_remote_callback,
            "mark_host_remote_processing_enqueued",
            mark_processing_enqueued,
        )
        clear_running_flag = AsyncMock()
        monkeypatch.setattr(
            nats_server.host_remote_callback,
            "clear_host_remote_running_flag",
            clear_running_flag,
        )
        monkeypatch.setattr(
            nats_server,
            "get_task_queue",
            lambda: types.SimpleNamespace(enqueue_host_remote_processing_task=enqueue_processing),
        )

        result = await nats_server.handle_host_remote_callback({"args": [callback_payload], "kwargs": {}})

        assert result["status"] == "accepted"
        load_context.assert_awaited_once_with("task-122")
        record_callback_payload.assert_awaited_once_with("task-122", callback_payload)
        clear_running_flag.assert_awaited_once_with("task-122")
        enqueue_processing.assert_awaited_once_with("task-122")
        mark_processing_enqueued.assert_awaited_once_with("task-122", processing_job_id="process_host_remote_callback:task-122")

    async def test_host_remote_callback_handler_stores_payload_and_enqueues_processing(self, monkeypatch):
        nats_server = _load_nats_server_module(monkeypatch)
        _, callback_contexts = _install_fake_host_remote_callback_store(monkeypatch)
        params = _build_host_params()
        callback_payload = {
            "task_id": "task-123",
            "success": True,
            "result": [
                {
                    "host": "10.0.0.9",
                    "status": "success",
                    "stdout": json.dumps(
                        {
                            "cpu": {
                                "usage_percent": 42.0,
                                "core_count": 4,
                                "load_1m": 0.2,
                                "load_5m": 0.1,
                                "load_15m": 0.05,
                            }
                        }
                    ),
                    "stderr": "",
                    "exit_code": 0,
                }
            ],
        }
        clear_running_flag = AsyncMock()
        enqueue_processing = AsyncMock(
            return_value={
                "task_id": "task-123",
                "job_id": "process_host_remote_callback:task-123",
                "status": "queued",
            }
        )
        monkeypatch.setattr(
            nats_server,
            "get_task_queue",
            lambda: types.SimpleNamespace(enqueue_host_remote_processing_task=enqueue_processing),
        )
        monkeypatch.setattr(
            nats_server.host_remote_callback,
            "clear_host_remote_running_flag",
            clear_running_flag,
        )

        await nats_server.host_remote_callback.store_host_remote_callback_context("task-123", params)

        result = await nats_server.handle_host_remote_callback({"args": [callback_payload], "kwargs": {}})

        assert result["status"] == "accepted"
        enqueue_processing.assert_awaited_once_with("task-123")
        clear_running_flag.assert_awaited_once_with("task-123")
        assert callback_contexts["task-123"]["raw_callback"] == callback_payload
        assert callback_contexts["task-123"]["processing_job_id"] == "process_host_remote_callback:task-123"
        assert callback_contexts["task-123"]["status"]["delivery"] == "processing"

    async def test_host_remote_callback_handler_keeps_context_when_enqueue_processing_fails(self, monkeypatch):
        nats_server = _load_nats_server_module(monkeypatch)
        _, callback_contexts = _install_fake_host_remote_callback_store(monkeypatch)
        params = _build_host_params()
        callback_payload = {
            "task_id": "task-456",
            "success": False,
            "error": "Connection refused",
        }
        clear_running_flag = AsyncMock()
        enqueue_processing = AsyncMock(side_effect=RuntimeError("enqueue failed"))
        monkeypatch.setattr(
            nats_server,
            "get_task_queue",
            lambda: types.SimpleNamespace(enqueue_host_remote_processing_task=enqueue_processing),
        )
        monkeypatch.setattr(
            nats_server.host_remote_callback,
            "clear_host_remote_running_flag",
            clear_running_flag,
        )

        await nats_server.host_remote_callback.store_host_remote_callback_context("task-456", params)

        with pytest.raises(RuntimeError, match="enqueue failed"):
            await nats_server.handle_host_remote_callback({"args": [callback_payload], "kwargs": {}})

        clear_running_flag.assert_awaited_once_with("task-456")
        assert callback_contexts["task-456"]["raw_callback"] == callback_payload
        assert callback_contexts["task-456"]["status"]["delivery"] == "not_ready"

    async def test_host_remote_callback_handler_raises_for_missing_context(self, monkeypatch):
        nats_server = _load_nats_server_module(monkeypatch)
        _install_fake_host_remote_callback_store(monkeypatch)

        with pytest.raises(
            RuntimeError,
            match="Missing Host Remote callback context for task_id=task-missing",
        ):
            await nats_server.handle_host_remote_callback(
                {
                    "args": [{"task_id": "task-missing", "success": True, "result": []}],
                    "kwargs": {},
                }
            )


@pytest.mark.asyncio
class TestHostRemoteProcessWorker:
    async def test_process_host_remote_callback_task_publishes_metrics_and_clears_context(self, monkeypatch):
        handler = _load_host_remote_handler_module(monkeypatch)
        _, callback_contexts = _install_fake_host_remote_callback_store(monkeypatch)
        influxdb_client_module = types.ModuleType("influxdb_client")
        influxdb_client_module.Point = MagicMock()
        influxdb_client_module.WritePrecision = MagicMock()
        monkeypatch.setitem(sys.modules, "influxdb_client", influxdb_client_module)
        import tasks.utils.nats_helper as nats_helper_module

        params = _build_host_params()
        callback_payload = {
            "task_id": "task-process-1",
            "success": True,
            "result": [
                {
                    "host": "10.0.0.9",
                    "status": "success",
                    "stdout": json.dumps(
                        {
                            "cpu": {
                                "usage_percent": 42.0,
                                "core_count": 4,
                                "load_1m": 0.2,
                                "load_5m": 0.1,
                                "load_15m": 0.05,
                            }
                        }
                    ),
                    "stderr": "",
                    "exit_code": 0,
                }
            ],
        }
        callback_contexts["task-process-1"] = {
            "ctx": {},
            "params": params,
            "raw_callback": callback_payload,
            "status": {"execution": "execution_finished", "delivery": "processing"},
        }
        publish_metrics = AsyncMock()
        monkeypatch.setattr(nats_helper_module, "publish_metrics_to_nats", publish_metrics)

        result = await handler.process_host_remote_callback_task({}, {}, "task-process-1")

        assert result["status"] == "success"
        assert publish_metrics.await_count == 2
        publish_args = publish_metrics.await_args_list[0].args
        assert publish_args[2] == params
        assert publish_args[3] == "task-process-1"
        assert "host_cpu_usage_percent" in publish_args[1]
        state_args = publish_metrics.await_args_list[1].args
        assert "host_remote_state" in state_args[1]
        assert callback_contexts.get("task-process-1") is None

    async def test_process_host_remote_callback_task_publishes_error_metrics_on_processing_failure(self, monkeypatch, caplog):
        handler = _load_host_remote_handler_module(monkeypatch)
        _, callback_contexts = _install_fake_host_remote_callback_store(monkeypatch)
        influxdb_client_module = types.ModuleType("influxdb_client")
        influxdb_client_module.Point = MagicMock()
        influxdb_client_module.WritePrecision = MagicMock()
        monkeypatch.setitem(sys.modules, "influxdb_client", influxdb_client_module)
        import tasks.utils.metrics_helper as metrics_helper_module
        import tasks.utils.nats_helper as nats_helper_module

        sentinel_password = "must-not-be-logged-password-xyz"
        params = _build_host_params()
        callback_contexts["task-process-2"] = {
            "ctx": {},
            "params": params,
            "raw_callback": {
                "task_id": "task-process-2",
                "success": False,
                "error": "ansible adhoc failed with exit code 4",
                "result": [
                    {
                        "host": "10.0.0.9",
                        "status": "failed",
                        "raw_status": "UNREACHABLE",
                        "exit_code": 4,
                        "stderr": f"password={sentinel_password} Connection refused",
                    }
                ],
                "result_summary": {
                    "failure_host": "10.0.0.9",
                    "failure_status": "UNREACHABLE",
                    "failure_exit_code": 4,
                    "failure_stderr": "password=[omitted] Connection refused",
                },
            },
            "status": {"execution": "execution_finished", "delivery": "processing"},
        }
        publish_metrics = AsyncMock()
        error_metrics = 'monitor_collection_status{status="error"} 1 1\n'
        monkeypatch.setattr(nats_helper_module, "publish_metrics_to_nats", publish_metrics)
        monkeypatch.setattr(
            metrics_helper_module,
            "generate_monitor_error_metrics",
            MagicMock(return_value=error_metrics),
        )

        with caplog.at_level("ERROR"):
            result = await handler.process_host_remote_callback_task({}, {}, "task-process-2")

        assert result["status"] == "failed"
        assert result["error"].startswith("Host collection failed:")
        assert result["error"].count("Host collection failed:") == 1
        assert "Connection refused" in result["error"]
        assert sentinel_password not in result["error"]
        assert publish_metrics.await_count == 2
        publish_metrics.assert_any_await({}, error_metrics, params, "task-process-2")
        assert "host_remote_state" in publish_metrics.await_args_list[1].args[1]
        assert callback_contexts["task-process-2"]["status"]["delivery"] == "delivery_failed"

        collector_records = [item for item in caplog.records if item.name == "stargazer.host_collector"]
        assert len(collector_records) == 1
        assert collector_records[0].msg == ANSIBLE_ADHOC_FAILED_LOG_TEMPLATE
        assert collector_records[0].exc_info is None
        assert "Connection refused" in collector_records[0].getMessage()
        assert sentinel_password not in collector_records[0].getMessage()

        handler_records = [item for item in caplog.records if isinstance(item.msg, str) and "event=callback_process_failed" in item.msg]
        assert len(handler_records) == 1
        handler_record = handler_records[0]
        assert handler_record.exc_info is None
        assert handler_record.args[0] == "task-process-2"
        handler_error = str(handler_record.args[1])
        assert "Host collection failed" in handler_error
        assert "Connection refused" in handler_error
        assert sentinel_password not in handler_error
        assert sentinel_password not in handler_record.getMessage()
        traceback_owners = [item for item in caplog.records if item.exc_info]
        assert traceback_owners == []

    async def test_process_host_remote_callback_task_marks_failure_when_publish_fails(self, monkeypatch):
        handler = _load_host_remote_handler_module(monkeypatch)
        _, callback_contexts = _install_fake_host_remote_callback_store(monkeypatch)
        influxdb_client_module = types.ModuleType("influxdb_client")
        influxdb_client_module.Point = MagicMock()
        influxdb_client_module.WritePrecision = MagicMock()
        monkeypatch.setitem(sys.modules, "influxdb_client", influxdb_client_module)
        import tasks.utils.nats_helper as nats_helper_module

        params = _build_host_params()
        callback_payload = {
            "task_id": "task-process-3",
            "success": True,
            "result": [
                {
                    "host": "10.0.0.9",
                    "status": "success",
                    "stdout": json.dumps(
                        {
                            "cpu": {
                                "usage_percent": 42.0,
                                "core_count": 4,
                                "load_1m": 0.2,
                                "load_5m": 0.1,
                                "load_15m": 0.05,
                            }
                        }
                    ),
                    "stderr": "",
                    "exit_code": 0,
                }
            ],
        }
        callback_contexts["task-process-3"] = {
            "ctx": {},
            "params": params,
            "raw_callback": callback_payload,
            "status": {"execution": "execution_finished", "delivery": "processing"},
        }
        monkeypatch.setattr(
            nats_helper_module,
            "publish_metrics_to_nats",
            AsyncMock(side_effect=RuntimeError("publish failed")),
        )

        result = await handler.process_host_remote_callback_task({}, {}, "task-process-3")

        assert result["status"] == "retry_scheduled"
        assert callback_contexts["task-process-3"]["status"]["delivery"] == "publish_pending"
        assert callback_contexts["task-process-3"]["publish_attempts"] == 1


@pytest.mark.asyncio
class TestHostRemoteRuntime:
    async def test_sweeper_marks_waiting_callback_timeout(self, monkeypatch):
        runtime_module = _load_host_remote_runtime_module(monkeypatch)

        _, callback_contexts = _install_fake_host_remote_callback_store(monkeypatch)
        callback_contexts["task-timeout"] = {
            "task_id": "task-timeout",
            "ctx": {},
            "params": _build_host_params(),
            "status": {"execution": "waiting_callback", "delivery": "not_ready"},
            "callback_deadline_at": 1,
        }
        monkeypatch.setattr(
            runtime_module.host_remote_callback,
            "list_host_remote_callback_contexts",
            AsyncMock(return_value=[callback_contexts["task-timeout"]]),
        )
        monkeypatch.setattr(
            runtime_module.host_remote_callback,
            "_now_ms",
            lambda: 100,
        )
        clear_running_flag = AsyncMock()
        monkeypatch.setattr(
            runtime_module.host_remote_callback,
            "clear_host_remote_running_flag",
            clear_running_flag,
        )

        await runtime_module.sweep_host_remote_callback_contexts()

        assert callback_contexts["task-timeout"]["status"]["execution"] == "callback_timeout"
        clear_running_flag.assert_awaited_once_with("task-timeout")

    async def test_sweeper_reenqueues_publish_pending_retry(self, monkeypatch):
        runtime_module = _load_host_remote_runtime_module(monkeypatch)

        _, callback_contexts = _install_fake_host_remote_callback_store(monkeypatch)
        callback_contexts["task-retry"] = {
            "task_id": "task-retry",
            "ctx": {},
            "params": _build_host_params(),
            "status": {
                "execution": "execution_finished",
                "delivery": "publish_pending",
            },
            "next_retry_at": 1,
        }
        monkeypatch.setattr(
            runtime_module.host_remote_callback,
            "list_host_remote_callback_contexts",
            AsyncMock(return_value=[callback_contexts["task-retry"]]),
        )
        monkeypatch.setattr(runtime_module.host_remote_callback, "_now_ms", lambda: 100)
        enqueue_processing = AsyncMock(
            return_value={
                "task_id": "task-retry",
                "job_id": "process_host_remote_callback:task-retry",
            }
        )
        monkeypatch.setattr(
            runtime_module,
            "get_task_queue",
            lambda: types.SimpleNamespace(enqueue_host_remote_processing_task=enqueue_processing),
        )

        await runtime_module.sweep_host_remote_callback_contexts()

        enqueue_processing.assert_awaited_once_with("task-retry")
        assert callback_contexts["task-retry"]["status"]["delivery"] == "processing"

    def test_validate_host_remote_runtime_config_warns_on_nats_mismatch(self, monkeypatch):
        runtime_module = _load_host_remote_runtime_module(monkeypatch)

        warnings = []
        monkeypatch.setenv("NATS_URLS", "tls://nats-a:4222")
        monkeypatch.setenv("NATS_SERVERS", "tls://nats-b:4222")
        monkeypatch.setenv("TASK_JOB_TIMEOUT", "300")
        monkeypatch.setattr(runtime_module.logger, "warning", lambda message: warnings.append(message))

        runtime_module.validate_host_remote_runtime_config()

        assert any("NATS_URLS and NATS_SERVERS differ" in message for message in warnings)

    def test_validate_host_remote_runtime_config_warns_when_submit_accept_timeout_overlaps_job_timeout(self, monkeypatch):
        runtime_module = _load_host_remote_runtime_module(monkeypatch)

        warnings = []
        monkeypatch.setenv("TASK_JOB_TIMEOUT", "300")
        monkeypatch.setattr(runtime_module.logger, "warning", lambda message: warnings.append(message))
        monkeypatch.setattr(
            runtime_module.host_remote_callback,
            "HOST_REMOTE_SUBMIT_ACCEPT_TIMEOUT_SECONDS",
            300,
        )

        runtime_module.validate_host_remote_runtime_config()

        assert any("HOST_REMOTE_SUBMIT_ACCEPT_TIMEOUT_SECONDS >= TASK_JOB_TIMEOUT" in message for message in warnings)

    async def test_sweeper_marks_pre_accept_waiting_context_timeout(self, monkeypatch):
        runtime_module = _load_host_remote_runtime_module(monkeypatch)

        _, callback_contexts = _install_fake_host_remote_callback_store(monkeypatch)
        callback_contexts["task-submit-timeout"] = {
            "task_id": "task-submit-timeout",
            "ctx": {},
            "params": _build_host_params(),
            "status": {"execution": "waiting_callback", "delivery": "not_ready"},
            "created_at": 1,
            "callback_deadline_at": None,
        }
        monkeypatch.setattr(
            runtime_module.host_remote_callback,
            "list_host_remote_callback_contexts",
            AsyncMock(return_value=[callback_contexts["task-submit-timeout"]]),
        )
        monkeypatch.setattr(runtime_module.host_remote_callback, "_now_ms", lambda: 400_000)
        monkeypatch.setattr(
            runtime_module.host_remote_callback,
            "HOST_REMOTE_SUBMIT_ACCEPT_TIMEOUT_SECONDS",
            300,
        )
        clear_running_flag = AsyncMock()
        monkeypatch.setattr(
            runtime_module.host_remote_callback,
            "clear_host_remote_running_flag",
            clear_running_flag,
        )

        await runtime_module.sweep_host_remote_callback_contexts()

        assert callback_contexts["task-submit-timeout"]["status"]["execution"] == "callback_timeout"
        assert callback_contexts["task-submit-timeout"]["last_error"] == "submit accept timeout"
        clear_running_flag.assert_awaited_once_with("task-submit-timeout")


@pytest.mark.asyncio
class TestPublishMetricsToNats:
    async def test_publish_metrics_to_nats_raises_when_any_line_publish_fails(self, monkeypatch):
        influxdb_client_module = types.ModuleType("influxdb_client")
        influxdb_client_module.Point = MagicMock()
        influxdb_client_module.WritePrecision = MagicMock()
        monkeypatch.setitem(sys.modules, "influxdb_client", influxdb_client_module)
        import tasks.utils.nats_helper as nats_helper_module

        published = []

        class FakeNatsConnection:
            is_closed = False

            async def publish(self, subject, payload):
                published.append((subject, payload))
                if len(published) == 2:
                    raise RuntimeError("line publish failed")

        class FakeNatsClient:
            def __init__(self, config):
                self.nc = FakeNatsConnection()
                self.is_connected = True

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

        monkeypatch.setattr(
            nats_helper_module,
            "_iter_metrics_to_influx",
            MagicMock(return_value=["metric value=1 1", "metric value=2 2"]),
        )

        async def fake_publish_lines(subject, lines):
            for line in lines:
                await FakeNatsConnection().publish(subject, line.encode("utf-8"))
            return len(lines)

        monkeypatch.setattr(nats_helper_module, "nats_publish_lines", fake_publish_lines)

        with pytest.raises(nats_helper_module.MetricsPublishError, match="RuntimeError"):
            await nats_helper_module.publish_metrics_to_nats({}, "ignored", {"monitor_type": "host"}, "task-900")

        assert len(published) == 2


@pytest.mark.asyncio
class TestWorkerRunningFlag:
    def test_host_running_flag_ttl_covers_callback_deadline(self, monkeypatch):
        task_queue_module = _load_task_queue_module(monkeypatch)

        monkeypatch.setenv("TASK_JOB_TIMEOUT", "600")
        monkeypatch.setenv("HOST_REMOTE_CALLBACK_DEADLINE_SECONDS", "1200")
        monkeypatch.setenv("HOST_REMOTE_SUBMIT_ACCEPT_TIMEOUT_SECONDS", "300")

        ttl = task_queue_module._resolve_running_flag_ttl({"monitor_type": "host"})

        assert ttl == 1260

    def test_non_host_running_flag_ttl_uses_job_timeout(self, monkeypatch):
        task_queue_module = _load_task_queue_module(monkeypatch)

        monkeypatch.setenv("TASK_JOB_TIMEOUT", "600")
        monkeypatch.setenv("HOST_REMOTE_CALLBACK_DEADLINE_SECONDS", "1200")

        ttl = task_queue_module._resolve_running_flag_ttl({"monitor_type": "vmware"})

        assert ttl == 660

    async def test_collect_task_does_not_clear_running_flag_when_handler_defers_cleanup(self, monkeypatch):
        worker = _load_worker_module(monkeypatch)
        clear_running_flag = AsyncMock()
        handler = AsyncMock(
            return_value={
                "task_id": "collect-task-worker",
                "status": "queued",
                "defer_running_clear": True,
            }
        )

        monitor_handler_module = types.ModuleType("tasks.handlers.monitor_handler")
        monitor_handler_module.collect_host_metrics_task = handler
        monkeypatch.setitem(sys.modules, "tasks.handlers.monitor_handler", monitor_handler_module)
        monkeypatch.setattr(worker, "_clear_running_flag", clear_running_flag)

        result = await worker.collect_task({}, {"monitor_type": "host"}, "collect-task-worker")

        assert result["defer_running_clear"] is True
        clear_running_flag.assert_not_awaited()

    async def test_collect_task_clears_dedupe_key_when_handler_completes(self, monkeypatch):
        worker = _load_worker_module(monkeypatch)
        deleted_keys = []

        class FakePool:
            async def get(self, key):
                return None

            async def delete(self, key):
                deleted_keys.append(key)

            async def close(self):
                return None

        async def fake_create_pool(_settings):
            return FakePool()

        handler = AsyncMock(
            return_value={
                "task_id": "collect-task-worker",
                "status": "success",
            }
        )
        monitor_handler_module = types.ModuleType("tasks.handlers.monitor_handler")
        monitor_handler_module.collect_windows_wmi_metrics_task = handler
        monkeypatch.setitem(sys.modules, "tasks.handlers.monitor_handler", monitor_handler_module)
        monkeypatch.setattr(worker, "create_pool", fake_create_pool)

        params = {
            "monitor_type": "windows_wmi",
            "host": "10.0.0.8",
            "tags": {"instance_id": "cmdb_host_1"},
            "collect_type": "http",
        }
        result = await worker.collect_task({}, params, "collect-wmi-worker")

        task_queue_module = _load_task_queue_module(monkeypatch)
        dedupe_key = task_queue_module.generate_dedupe_key(params)
        assert result["status"] == "success"
        assert f"task:dedupe:{dedupe_key}" in deleted_keys
        assert "task:running:collect-wmi-worker" in deleted_keys

    async def test_process_host_remote_callback_worker_routes_to_handler(self, monkeypatch):
        worker = _load_worker_module(monkeypatch)
        handler = AsyncMock(return_value={"task_id": "task-worker-2", "status": "success"})
        host_remote_handler_module = types.ModuleType("tasks.handlers.host_remote_handler")
        host_remote_handler_module.process_host_remote_callback_task = handler
        monkeypatch.setitem(
            sys.modules,
            "tasks.handlers.host_remote_handler",
            host_remote_handler_module,
        )

        result = await worker.process_host_remote_callback_task({}, {}, "task-worker-2")

        assert result["status"] == "success"
        handler.assert_awaited_once_with({}, {}, "task-worker-2")


def test_config_file_callback_payload_uses_periodic_identity_without_execution_id():
    from plugins.inputs.config_file.config_file_info import ConfigFileInfo

    plugin = ConfigFileInfo.__new__(ConfigFileInfo)
    plugin.params = {
        "collect_task_id": 10,
        "protocol_version": "2",
        "target_instance_uuid": "123e4567-e89b-42d3-a456-426614174000",
        "host": "10.0.0.1",
        "target_model_id": "host",
        "config_file_path": "/etc/app.conf",
    }

    payload = plugin._build_callback_payload(
        {
            "status": "file_not_found",
            "error_type": "file_not_found",
            "error": "文件不存在",
        }
    )

    assert "execution_id" not in payload
    assert payload["instance_uuid"] == "123e4567-e89b-42d3-a456-426614174000"
    assert "instance_id" not in payload


def test_plugin_failure_result_preserves_execution_id():
    from tasks.handlers.plugin_handler import _build_credential_execution_result

    result = _build_credential_execution_result(
        {
            "collect_task_id": 10,
            "execution_id": "execution-current",
            "host": "10.0.0.1",
        },
        None,
        RuntimeError("boom"),
    )

    assert result["execution_id"] == "execution-current"
