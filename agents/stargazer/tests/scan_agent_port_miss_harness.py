"""端口未命中时的扫描发现链路。只替换 TCP、节点目录和 Agent/SSH 执行边界。"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from core.collection.application import CollectionApplication
from core.scan.events import MemoryScanPublisher

AGENT_HOST = "172.18.102.62"
SKIP_HOST = "172.18.102.63"
UNMANAGED_HOST = "172.18.102.64"
PORT_HIT_HOST = "172.18.102.65"
WINDOWS_HOST = "172.18.102.66"
MYSQL_LINE = "/usr/sbin/mysqld --datadir=/var/lib/mysql"
RUN_TIMEOUT_SECONDS = 8


def default_payload(**overrides: Any) -> dict[str, Any]:
    payload = {
        "execution_id": 1238,
        "ip_ranges": [{"begin": AGENT_HOST, "end": AGENT_HOST}],
        "port_fingerprints": [{"port": 3306, "target_type": "mysql"}],
        "process_fingerprints": [{"target_type": "mysql", "linux_process": r"mysqld|mariadbd"}],
        "host_login": {
            "pool": [{"credential_id": "agent", "port": 22}],
            "execution_id": 1238,
            "cloud_region": {"id": 1},
        },
        "collect_credentials": {"host": [{"credential_id": "agent", "port": 22}]},
        "credential_result_subject": "receive_scan_credential_result",
        "access_point": [{"id": "ap-1"}],
        "skip_hosts": [],
    }
    payload.update(overrides)
    return payload


def _linux_node(ip: str, node_id: str) -> dict[str, Any]:
    return {"id": node_id, "ip": ip, "operating_system": "linux"}


SCENARIOS: dict[str, dict[str, Any]] = {
    "port_miss_agent_mysql": {
        "payload": {},
        "nodes": [_linux_node(AGENT_HOST, "node-62")],
        "process_lines": {AGENT_HOST: [MYSQL_LINE]},
        "open_ports": set(),
    },
    "port_miss_agent_no_match": {
        "payload": {},
        "nodes": [_linux_node(AGENT_HOST, "node-62")],
        "process_lines": {AGENT_HOST: ["/usr/sbin/sshd"]},
        "open_ports": set(),
    },
    "port_miss_agent_empty_ps": {
        "payload": {},
        "nodes": [_linux_node(AGENT_HOST, "node-62")],
        "process_lines": {AGENT_HOST: []},
        "open_ports": set(),
    },
    "port_miss_no_agent": {
        "payload": {},
        "nodes": [],
        "process_lines": {},
        "open_ports": set(),
    },
    "port_miss_ssh_unmanaged": {
        "payload": {
            "host_login": {
                "pool": [{"credential_id": "cred-ssh", "username": "root", "password": "secret", "port": 22}],
                "execution_id": 1238,
                "cloud_region": {"id": 1},
            },
            "collect_credentials": {
                "host": [{"credential_id": "cred-ssh", "username": "root", "password": "secret", "port": 22}]
            },
        },
        "nodes": [],
        "process_lines": {},
        "open_ports": set(),
        "ssh_lines": {AGENT_HOST: [MYSQL_LINE]},
    },
    "mixed_subnet": {
        "payload": {
            "ip_ranges": [{"begin": AGENT_HOST, "end": PORT_HIT_HOST}],
            "skip_hosts": [SKIP_HOST],
        },
        "nodes": [
            _linux_node(AGENT_HOST, "node-62"),
            _linux_node(SKIP_HOST, "node-63"),
        ],
        "process_lines": {
            AGENT_HOST: [MYSQL_LINE],
            PORT_HIT_HOST: [MYSQL_LINE],
        },
        "open_ports": {(PORT_HIT_HOST, 3306)},
        "ssh_lines": {PORT_HIT_HOST: [MYSQL_LINE]},
    },
    "skip_host_agent": {
        "payload": {
            "ip_ranges": [{"begin": AGENT_HOST, "end": SKIP_HOST}],
            "skip_hosts": [SKIP_HOST],
        },
        "nodes": [
            _linux_node(AGENT_HOST, "node-62"),
            _linux_node(SKIP_HOST, "node-63"),
        ],
        "process_lines": {AGENT_HOST: [MYSQL_LINE], SKIP_HOST: [MYSQL_LINE]},
        "open_ports": set(),
    },
    "windows_agent": {
        "payload": {"ip_ranges": [{"begin": WINDOWS_HOST, "end": WINDOWS_HOST}]},
        "nodes": [{"id": "node-66", "ip": WINDOWS_HOST, "operating_system": "windows"}],
        "process_lines": {WINDOWS_HOST: [MYSQL_LINE]},
        "open_ports": set(),
    },
    "node_lookup_failure": {
        "payload": {},
        "nodes": [],
        "process_lines": {},
        "open_ports": {(AGENT_HOST, 3306)},
        "lookup_error": True,
    },
    "without_host_login": {
        "payload": {"host_login": None, "collect_credentials": {}},
        "nodes": [_linux_node(AGENT_HOST, "node-62")],
        "process_lines": {AGENT_HOST: [MYSQL_LINE]},
        "open_ports": set(),
    },
    "agent_exec_failure": {
        "payload": {},
        "nodes": [_linux_node(AGENT_HOST, "node-62")],
        "process_lines": {},
        "open_ports": set(),
        "agent_exec_success": False,
    },
    "ssh_fallback_on_port_hit": {
        "payload": {
            "ip_ranges": [{"begin": PORT_HIT_HOST, "end": PORT_HIT_HOST}],
            "host_login": {
                "pool": [{"credential_id": "cred-ssh", "username": "root", "password": "secret", "port": 22}],
                "execution_id": 1238,
                "cloud_region": {"id": 1},
            },
            "collect_credentials": {
                "host": [{"credential_id": "cred-ssh", "username": "root", "password": "secret", "port": 22}]
            },
        },
        "nodes": [],
        "process_lines": {},
        "open_ports": {(PORT_HIT_HOST, 3306)},
        "ssh_lines": {PORT_HIT_HOST: [MYSQL_LINE]},
    },
    "empty_collect_with_credentials": {
        "payload": {
            "collect_credentials": {
                "host": [{"credential_id": "agent", "port": 22}],
                "mysql": [{"credential_id": "db", "username": "u", "password": "p"}],
            }
        },
        "nodes": [_linux_node(AGENT_HOST, "node-62")],
        "process_lines": {AGENT_HOST: []},
        "open_ports": set(),
    },
}


class _DummyRedis:
    pass


class _DummyPublisher:
    async def publish(self, *args, **kwargs):
        del args, kwargs
        return None


class _FakeCollectionService:
    def __init__(self, params):
        self.params = params

    async def collect(self):
        host = str(self.params.get("host") or "")
        port = int(self.params.get("port") or 0)
        model_id = str(self.params.get("model_id") or "")
        data = {"hostname": f"host-{host}", "version": "8.0"} if model_id == "mysql" else {"hostname": f"host-{host}"}
        return SimpleNamespace(error="", data=data, host=host, port=port)


def _merge_payload(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    payload = default_payload()
    scenario = dict(base or {})
    server = dict(override or {})
    if server:
        payload.update(server)
    payload.update(scenario)
    if server:
        for key in (
            "execution_id",
            "port_fingerprints",
            "process_fingerprints",
            "credential_result_subject",
            "access_point",
        ):
            if key in server:
                payload[key] = server[key]
        if "host_login" not in scenario and "host_login" in server:
            payload["host_login"] = server["host_login"]
        if "collect_credentials" not in scenario and "collect_credentials" in server:
            payload["collect_credentials"] = server["collect_credentials"]
        if "ip_ranges" not in scenario and "ip_ranges" in server:
            payload["ip_ranges"] = server["ip_ranges"]
        if "skip_hosts" not in scenario and "skip_hosts" in server:
            payload["skip_hosts"] = server["skip_hosts"]
    if payload.get("host_login") is None:
        payload.pop("host_login", None)
    execution_id = payload.get("execution_id")
    host_login = payload.get("host_login")
    if isinstance(host_login, dict):
        host_login = dict(host_login)
        host_login["execution_id"] = execution_id
        payload["host_login"] = host_login
    return payload


async def run_scenario(name: str, payload_override: dict[str, Any] | None = None) -> dict[str, Any]:
    if name not in SCENARIOS:
        raise KeyError(name)
    spec = SCENARIOS[name]
    payload = _merge_payload(spec.get("payload") or {}, payload_override or {})
    publisher = MemoryScanPublisher()
    subjects: list[str] = []
    listed_hosts: list[str] = []
    collected: list[dict[str, Any]] = []
    scheduled: list[asyncio.Task] = []

    open_ports = {(str(host), int(port)) for host, port in (spec.get("open_ports") or set())}

    class _OpenWriter:
        def close(self):
            return None

        async def wait_closed(self):
            return None

    async def fake_open_connection(host, port):
        if (str(host), int(port)) in open_ports:
            return object(), _OpenWriter()
        raise ConnectionRefusedError(f"{host}:{port}")

    async def fake_load_node_infos(ips, *, collect_task_id=None, cloud_region_id=None, timeout_seconds=10.0):
        del collect_task_id, cloud_region_id, timeout_seconds
        if spec.get("lookup_error"):
            raise RuntimeError("node directory unavailable")
        wanted = {str(ip).strip() for ip in ips}
        return [dict(node) for node in spec.get("nodes") or [] if str(node.get("ip") or "").strip() in wanted]

    async def fake_nats_request(subject, request_payload, timeout=30.0):
        del timeout
        subjects.append(str(subject))
        body = json.loads(request_payload.decode())
        args = (body.get("args") or [{}])[0]
        if str(subject).startswith("local.execute."):
            node_id = str(subject).split(".", 2)[-1]
            host = next(
                (str(node.get("ip")) for node in spec.get("nodes") or [] if str(node.get("id")) == node_id),
                "",
            )
            listed_hosts.append(host)
            if spec.get("agent_exec_success") is False:
                return {"success": False, "result": ""}
            lines = (spec.get("process_lines") or {}).get(host) or []
            return {"success": True, "result": "\n".join(lines)}
        if str(subject).startswith("ssh.execute."):
            host = str(args.get("host") or "")
            listed_hosts.append(host)
            lines = (spec.get("ssh_lines") or {}).get(host) or []
            return {"success": True, "result": "\n".join(lines)}
        raise AssertionError(f"unexpected nats subject: {subject}")

    class RecordingCollectionService(_FakeCollectionService):
        async def collect(self):
            collected.append(
                {
                    "host": self.params.get("host"),
                    "port": self.params.get("port"),
                    "model_id": self.params.get("model_id"),
                    "plugin_name": self.params.get("plugin_name"),
                }
            )
            return await super().collect()

    def schedule(coroutine, *, name):
        task = asyncio.create_task(coroutine, name=name)
        scheduled.append(task)
        return task

    application = CollectionApplication(
        redis_client=_DummyRedis(),
        schedule=schedule,
        owner_id="scan-port-miss",
        plugin_factory=SimpleNamespace(),
        preflight=SimpleNamespace(),
        publisher=_DummyPublisher(),
        resource_sampler=SimpleNamespace(),
    )
    application._scan_publisher = publisher

    error_type = ""
    with (
        patch("core.scan.tcp_probe.asyncio.open_connection", fake_open_connection),
        patch("service.node_info_loader.load_node_infos", fake_load_node_infos),
        patch("core.infra.nats_utils.nats_request", fake_nats_request),
        patch("service.collection_service.CollectionService", RecordingCollectionService),
    ):
        submission = await application.submit_scan(payload)
        try:
            await asyncio.wait_for(asyncio.gather(*scheduled), timeout=RUN_TIMEOUT_SECONDS)
        except Exception as exc:
            error_type = type(exc).__name__
            if not scheduled:
                raise
            for task in scheduled:
                if task.done() and task.exception() is not None:
                    error_type = type(task.exception()).__name__
        finally:
            await application._scheduler.shutdown()

    return {
        "scenario": name,
        "submission_status": submission.status.value,
        "target_count": submission.summary.get("target_count"),
        "events": publisher.events,
        "subjects": subjects,
        "listed_hosts": listed_hosts,
        "collected": collected,
        "error_type": error_type,
        "payload": payload,
    }


async def run_all(payload_override: dict[str, Any] | None = None) -> dict[str, Any]:
    results = {}
    for name in SCENARIOS:
        results[name] = await run_scenario(name, payload_override)
    return results


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", default="")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--payload", default="")
    parser.add_argument("--payload-file", default="")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])
    payload = {}
    if args.payload_file:
        with open(args.payload_file, encoding="utf-8") as handle:
            payload = json.load(handle)
    elif args.payload:
        payload = json.loads(args.payload)
    if args.all:
        result = asyncio.run(run_all(payload))
    elif args.scenario:
        result = asyncio.run(run_scenario(args.scenario, payload))
    else:
        raise SystemExit("scenario or --all is required")
    json.dump(result, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
