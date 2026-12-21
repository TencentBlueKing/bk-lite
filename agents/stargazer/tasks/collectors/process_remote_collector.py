"""通过现有 SSH / WinRM 远程链路采集目标机进程指标。"""

from __future__ import annotations

import asyncio
import base64
import logging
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
from .process_metrics import build_process_payload, decode_remote_json, process_result_to_prometheus

logger = logging.getLogger("stargazer.process_remote")

SCRIPTS_DIR = Path(__file__).parent / "scripts"
PROCESS_EXECUTE_TIMEOUT = 60


def _b64_text(value: str) -> str:
    return base64.b64encode(str(value).encode("utf-8")).decode("ascii")


def build_linux_process_command(payload: dict[str, Any]) -> str:
    script = (SCRIPTS_DIR / "linux" / "process_monitor.sh").read_text(encoding="utf-8")
    ports = ",".join(payload.get("ports") or [])
    prefix = (
        f"BK_PROCESS_PATTERN_B64='{_b64_text(payload['pattern'])}' "
        f"BK_PROCESS_PROBE_B64='{_b64_text(payload['probe_address'])}' "
        f"BK_PROCESS_PORTS='{ports}' "
        f"{LINUX_SCRIPT_WRAPPER_PREFIX} <<'{LINUX_SCRIPT_WRAPPER_EOF}'\n"
    )
    return f"{prefix}{script}\n{LINUX_SCRIPT_WRAPPER_EOF}\n"


def build_windows_process_command(payload: dict[str, Any]) -> str:
    script = (SCRIPTS_DIR / "windows" / "process_monitor.ps1").read_text(encoding="utf-8")
    ports = ",".join(payload.get("ports") or [])
    encoded_payload = base64.b64encode(
        (
            '{"pattern":%s,"process_name":%s,"ports":[%s],"probe_address":%s}'
            % (
                _json_string(payload["pattern"]),
                _json_string(payload["process_name"]),
                ",".join(_json_string(port) for port in (payload.get("ports") or [])),
                _json_string(payload["probe_address"]),
            )
        ).encode("utf-8")
    ).decode("ascii")
    return f"$env:BK_PROCESS_PAYLOAD_B64='{encoded_payload}'; " f"$env:BK_PROCESS_PORTS='{ports}'; " f"{script}"


def _json_string(value: Any) -> str:
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


class ProcessRemoteCollector(BaseCollector):
    def _payload(self) -> dict[str, Any]:
        return build_process_payload(
            pattern=self.params.get("pattern"),
            process_name=self.params.get("process_name"),
            ports=self.params.get("ports"),
            probe_address=self.params.get("probe_address"),
        )

    def _resolve_execution_config(self) -> dict[str, Any]:
        host = self.params["host"]
        os_type = str(self.params.get("os_type", "linux") or "linux").strip().lower()
        if os_type not in {"linux", "windows"}:
            raise ValueError(f"unsupported os_type: {os_type}")
        username = self.params["username"]
        raw_port = self.params.get("port")
        ssh_like = os_type == "linux"
        port = int(raw_port) if raw_port not in (None, "") else (22 if ssh_like else 5986)
        ansible_node_id = self.params.get("ansible_node_id")
        if not ansible_node_id:
            raise ValueError("missing ansible_node_id")
        credential_encoding = self.params.get("credential_encoding") or self.params.get("credentials_encoding") or "url"
        payload = self._payload()
        command = build_linux_process_command(payload) if ssh_like else build_windows_process_command(payload)
        module = "raw" if ssh_like else "win_shell"
        module_args = encode_ansible_raw_module_args(command) if ssh_like else command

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
            "ansible_node_id": ansible_node_id,
            "host_credentials": [host_credential],
            "module": module,
            "module_args": module_args,
            "execute_timeout": int(self.params.get("timeout") or PROCESS_EXECUTE_TIMEOUT),
            "payload": payload,
        }

    async def collect(self) -> str:
        from core.infra.ansible_rpc import ansible_adhoc

        config = await asyncio.to_thread(self._resolve_execution_config)
        result = await ansible_adhoc(
            ansible_node_id=config["ansible_node_id"],
            host_credentials=config["host_credentials"],
            module=config["module"],
            module_args=config["module_args"],
            execute_timeout=config["execute_timeout"],
        )
        return await asyncio.to_thread(self._process_result, result, config["payload"])

    def _process_result(self, result: dict[str, Any], payload: dict[str, Any]) -> str:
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
        data = decode_remote_json(stdout)
        ports = data.get("ports")
        if isinstance(ports, dict):
            data["ports"] = [ports]
        tags = self.params.get("tags") or {}
        return process_result_to_prometheus(
            data,
            tags=tags,
            process_name=payload["process_name"],
            pattern=payload["pattern"],
        )
