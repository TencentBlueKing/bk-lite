"""通过现有 SSH / WinRM 远程链路采集目标机进程指标。"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import shlex
from pathlib import Path
from typing import Any

from .base_collector import BaseCollector
from .host_collector import (
    LINUX_SCRIPT_WRAPPER_EOF,
    LINUX_SCRIPT_WRAPPER_PREFIX,
    HostCollector,
    _as_bool,
    _url_decode_secret,
    classify_ansible_failure,
    encode_ansible_raw_module_args,
    extract_ansible_failure_summary,
    format_ansible_failure_message,
)
from .process_collect_batch import batch_execute_timeout, batch_wait_seconds, collect_host_batch
from .process_metrics import build_process_payload, decode_remote_results, process_result_to_prometheus, python_regex_to_dotnet, python_regex_to_ere

logger = logging.getLogger("stargazer.process_remote")

SCRIPTS_DIR = Path(__file__).parent / "scripts"
PROCESS_EXECUTE_TIMEOUT = 60


def build_linux_process_command(payloads: list[dict[str, Any]]) -> str:
    script = (SCRIPTS_DIR / "linux" / "process_monitor.sh").read_text(encoding="utf-8")
    assignments = ["BK_PROCESS_COLLECTOR=1", f"BK_PROCESS_COUNT={len(payloads)}"]
    for index, payload in enumerate(payloads):
        assignments.append(f"BK_PROCESS_RE_{index}={shlex.quote(payload['ere'])}")
        assignments.append(f"BK_PROCESS_NOCASE_{index}={'1' if payload['nocase'] else '0'}")
        assignments.append(f"BK_PROCESS_UTF8_{index}={'1' if payload.get('utf8') else '0'}")
        assignments.append(f"BK_PROCESS_PROBE_{index}={shlex.quote(payload['probe_address'])}")
        assignments.append(f"BK_PROCESS_PORTS_{index}={shlex.quote(','.join(payload.get('ports') or []))}")
    prefix = " ".join(assignments)
    return f"{prefix} {LINUX_SCRIPT_WRAPPER_PREFIX} <<'{LINUX_SCRIPT_WRAPPER_EOF}'\n{script}\n{LINUX_SCRIPT_WRAPPER_EOF}\n"


def build_windows_process_command(payloads: list[dict[str, Any]]) -> str:
    script = (SCRIPTS_DIR / "windows" / "process_monitor.ps1").read_text(encoding="utf-8")
    items = [{**payload, "pattern": payload["dotnet_pattern"]} for payload in payloads]
    encoded_payload = base64.b64encode(json.dumps({"items": items}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).decode("ascii")
    return f"$env:BK_PROCESS_PAYLOAD_B64='{encoded_payload}'; {script}"


class ProcessRemoteCollector(BaseCollector):
    def _os_type(self) -> str:
        os_type = str(self.params.get("os_type", "linux") or "linux").strip().lower()
        if os_type not in {"linux", "windows"}:
            raise ValueError(f"unsupported os_type: {os_type}")
        return os_type

    def _payload(self) -> dict[str, Any]:
        payload = build_process_payload(
            pattern=self.params.get("pattern"),
            process_name=self.params.get("process_name"),
            ports=self.params.get("ports"),
            probe_address=self.params.get("probe_address"),
        )
        if self._os_type() == "linux":
            payload["ere"], payload["nocase"] = python_regex_to_ere(payload["pattern"])
            payload["utf8"] = ("\\p" in str(self.params.get("pattern") or "")) or any(ord(char) > 127 for char in payload["ere"])
        else:
            payload["dotnet_pattern"] = python_regex_to_dotnet(payload["pattern"])
        return payload

    def _resolve_connection(self) -> dict[str, Any]:
        host = self.params["host"]
        os_type = self._os_type()
        username = self.params["username"]
        raw_port = self.params.get("port")
        ssh_like = os_type == "linux"
        port = int(raw_port) if raw_port not in (None, "") else (22 if ssh_like else 5986)
        ansible_node_id = self.params.get("ansible_node_id")
        if not ansible_node_id:
            raise ValueError("missing ansible_node_id")
        credential_encoding = self.params.get("credential_encoding") or self.params.get("credentials_encoding") or "url"

        host_credential: dict[str, Any] = {
            "host": host,
            "user": username,
            "connection": "ssh" if ssh_like else "winrm",
            "port": port,
        }
        if ssh_like:
            auth_type = self.params.get("auth_type", "password") or "password"
            if auth_type == "private_key":
                private_key_content = self.params.get("private_key_content")
                if private_key_content:
                    host_credential["private_key_content"] = _url_decode_secret(private_key_content, credential_encoding)
                private_key_passphrase = self.params.get("private_key_passphrase")
                if private_key_passphrase:
                    host_credential["private_key_passphrase"] = _url_decode_secret(private_key_passphrase, credential_encoding)
            else:
                host_credential["password"] = _url_decode_secret(self.params.get("password", ""), credential_encoding)
        else:
            host_credential["password"] = _url_decode_secret(self.params.get("password", ""), credential_encoding)
            host_credential["winrm_scheme"] = self.params.get("winrm_scheme") or "https"
            host_credential["winrm_transport"] = self.params.get("winrm_transport") or "ntlm"
            host_credential["winrm_cert_validation"] = _as_bool(self.params.get("winrm_cert_validation"), default=False)

        return {
            "host": host,
            "os_type": os_type,
            "ssh_like": ssh_like,
            "ansible_node_id": ansible_node_id,
            "host_credentials": [host_credential],
            "execute_timeout": int(self.params.get("timeout") or PROCESS_EXECUTE_TIMEOUT),
        }

    async def collect(self) -> str:
        payload = self._payload()
        timeout = int(self.params.get("timeout") or PROCESS_EXECUTE_TIMEOUT)
        result = await collect_host_batch(
            "process-remote",
            self.params,
            payload,
            self._execute_batch,
            wait_seconds=batch_wait_seconds(timeout),
        )
        tags = self.params.get("tags") or {}
        return process_result_to_prometheus(
            result,
            tags=tags,
            process_name=payload["process_name"],
            pattern=payload["pattern"],
        )

    async def _execute_batch(self, payloads: list[dict[str, Any]]) -> list[dict[str, Any]]:
        from core.infra.ansible_rpc import ansible_adhoc

        config = await asyncio.to_thread(self._resolve_connection)
        command = build_linux_process_command(payloads) if config["ssh_like"] else build_windows_process_command(payloads)
        module = "raw" if config["ssh_like"] else "win_shell"
        module_args = encode_ansible_raw_module_args(command) if config["ssh_like"] else command
        timeout = batch_execute_timeout(config["execute_timeout"], len(payloads))
        result = await ansible_adhoc(
            ansible_node_id=config["ansible_node_id"],
            host_credentials=config["host_credentials"],
            module=module,
            module_args=module_args,
            execute_timeout=timeout,
        )
        return await asyncio.to_thread(self._process_batch_result, result, len(payloads))

    def _process_batch_result(self, result: dict[str, Any], expected: int) -> list[dict[str, Any]]:
        host = self.params["host"]
        if not result.get("success"):
            summary = extract_ansible_failure_summary(result, host)
            error_type = classify_ansible_failure(summary)
            logger.error(
                "event=process_remote_collect_failed host=%s error=%s failed_stage=ansible error_type=%s",
                host,
                summary.get("error"),
                error_type,
            )
            raise RuntimeError(format_ansible_failure_message(summary))

        stdout = HostCollector(self.params)._extract_stdout(result)
        return decode_remote_results(stdout, expected)
