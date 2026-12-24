# -*- coding: utf-8 -*-
"""
SSH 脚本执行器插件
用于统一处理所有基于脚本的采集任务
"""

import asyncio
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List

from core.collection.contracts import AccessProbeResult, AccessProbeStatus
from core.infra.nats_utils import nats_request
from core.logger import logger

_EXIT_CODE_RE = re.compile(r"(?:exit code|exit status|with status)\s+(\d+)", re.IGNORECASE)
_SECRET_RE = re.compile(r"(?i)(password|passwd|token|secret|private key)\s*[:=]")
_STACK_RE = re.compile(r"Traceback \(most recent call last\)|\b[A-Za-z_][A-Za-z0-9_]*(?:Error|Exception)\b")
_OUTPUT_LIMIT = 80


def _output_excerpt(text: str) -> str:
    collapsed = " ".join(str(text or "").split())
    collapsed = "".join(char for char in collapsed if char.isprintable())
    if not collapsed or _SECRET_RE.search(collapsed) or _STACK_RE.search(collapsed):
        return ""
    if len(collapsed) > _OUTPUT_LIMIT:
        return collapsed[:_OUTPUT_LIMIT] + "…"
    return collapsed


def _with_output(sentence: str, output: str) -> str:
    excerpt = _output_excerpt(output)
    if not excerpt:
        return sentence
    return f"{sentence}。脚本输出：{excerpt}"


def _unparsed_output_message(output: str) -> str:
    return _with_output("脚本输出不符合解析条件，无法解析", output)


def _exit_code_message(error: str, output: str) -> str:
    match = _EXIT_CODE_RE.search(str(error or ""))
    if not match:
        return ""
    code = int(match.group(1))
    if code <= 0:
        return ""
    return _with_output(f"脚本退出码为 {code}", output)


class SSHPlugin:
    """
    SSH 脚本执行插件

    用于执行基于脚本的采集任务，支持：
    1. 自动判断本地执行还是 SSH 远程执行
    2. 从指定路径读取脚本
    3. 通过 NATS 执行脚本
    """

    def __init__(self, params: Dict[str, Any]):
        """
        初始化 SSH 插件

        Args:
            params: 参数字典，包含：
                - node_id: 节点 ID
                - host: 主机 IP
                - script_path: 脚本路径（必需）
                - username: SSH 用户名（可选）
                - password: SSH 密码（可选）
                - port: SSH 端口（默认 22）
                - execute_timeout: 超时时间（默认 60）
                - node_info: 节点信息（可选，用于判断本地执行）
        """
        # CMDB/监控侧偶发传 ansible_node_id；配置采集 header 为 cmdbnode_id→node_id
        self.node_id = str(params.get("node_id") or params.get("ansible_node_id") or "").strip()
        if not self.node_id:
            raise ValueError("node_id is required for SSHPlugin")
        self.host = params.get("host", "")
        self.connect_ip = params.get("connect_ip") or self.host
        script_path = params.get("script_path")
        self.username = params.get("username")
        self.password = params.get("password")
        self.service_username = params.get("service_username")
        self.service_password = params.get("service_password")
        self.auth_source = params.get("auth_source")
        self.private_key = params.get("private_key")
        self.passphrase = params.get("passphrase")
        # header 常把缺省 port 打成 ""；params.get("port", 22) 无法回落到默认值
        self.port = self._coerce_port(params.get("port"), default=22)
        # 默认 60 秒。自定义脚本可传入 execute_timeout，上限 600 秒。
        self.execute_timeout = self._coerce_positive_int(params.get("execute_timeout"), default=60)
        self.execute_timeout = min(self.execute_timeout, 600)
        self.probe_timeout = self._coerce_positive_float(params.get("timeout"), default=5.0)
        self.node_info = params.get("node_info", {})
        self.model_id = params.get("model_id")
        self.collection_task_id = params.get("collection_task_id") or params.get("task_id") or ""

        # NATS 请求超时 = 脚本执行超时 × 最大并发数
        # 原因：nats-executor 串行处理请求，排在队列后面的任务需要等待前面的任务完成
        # execute_timeout 仅控制单个脚本的执行时间，nats_timeout 需要覆盖排队等待时间
        max_jobs = int(os.getenv("TASK_MAX_JOBS", "10"))
        self.nats_timeout = self.execute_timeout * max_jobs

        self.script_content = params.get("script_content")
        self.shell = str(params.get("shell") or "").strip()
        if not script_path and not self.script_content:
            raise ValueError("script_path is required for SSHPlugin")
        self.script_path = script_path or ""

    @staticmethod
    def _coerce_port(raw, *, default: int = 22) -> int:
        if raw in (None, ""):
            return default
        port = int(raw)
        if not 1 <= port <= 65535:
            raise ValueError("port must be between 1 and 65535")
        return port

    @staticmethod
    def _coerce_positive_int(raw, *, default: int) -> int:
        if raw in (None, ""):
            return default
        value = int(raw)
        if value <= 0:
            raise ValueError("timeout must be positive")
        return value

    @staticmethod
    def _coerce_positive_float(raw, *, default: float) -> float:
        if raw in (None, ""):
            return default
        value = float(raw)
        if value <= 0:
            raise ValueError("timeout must be positive")
        return value

    @property
    def namespace(self):
        """NATS 命名空间"""
        return os.getenv("NATS_NAMESPACE", "bklite")

    def _get_shell_type(self) -> str:
        """
        根据脚本文件扩展名判断脚本类型

        Returns:
            脚本类型，支持: "sh"(默认), "bash", "bat", "cmd", "powershell", "pwsh"
        """
        if self.shell:
            return self.shell
        path = Path(self.script_path)
        ext = path.suffix.lower()

        # 扩展名到 shell 类型的映射
        ext_to_shell = {
            ".sh": "bash",
            ".bash": "bash",
            ".bat": "bat",
            ".cmd": "cmd",
            ".ps1": "powershell",
            ".psm1": "powershell",
        }

        return ext_to_shell.get(ext, "sh")  # 默认返回 sh

    def _read_script(self) -> str:
        """读取脚本内容"""
        if self.script_content:
            content = self.script_content
            host_innerip = str(self.connect_ip or self.host or "").strip()
            if host_innerip:
                content = content.replace("{{bk_host_innerip}}", host_innerip)
            return content

        path = Path(self.script_path)

        # 如果是相对路径，转换为基于项目根目录的绝对路径
        if not path.is_absolute():
            # 获取当前文件所在目录的父目录的父目录（项目根目录）
            project_root = Path(__file__).parent.parent
            path = project_root / self.script_path

        if not path.exists():
            raise FileNotFoundError(f"Script not found: {path} (original: {self.script_path})")

        with open(path, "r", encoding="utf-8") as f:
            content = f.read()

        host_innerip = str(self.connect_ip or self.host or "").strip()
        if host_innerip:
            content = content.replace("{{bk_host_innerip}}", host_innerip)

        logger.debug(
            "event=ssh_script_loaded bytes=%s host=%s model_id=%s task_id=%s",
            len(content),
            self.host,
            self.model_id,
            self.collection_task_id,
        )
        return content

    def _build_exec_params(self, script_content: str) -> Dict[str, Any]:
        """构建执行参数"""
        exec_params = {
            "command": script_content,
            "execute_timeout": self.execute_timeout,
        }

        # 如果不是本地执行，需要 SSH 凭据
        if not self.node_info:
            exec_params.update(
                {
                    "host": self.connect_ip,
                    "user": self.username,
                    "username": self.username,
                    "password": self.password,
                    "port": self.port,
                    "connection_test": True,
                }
            )
            # 私钥认证（可选）：与密码路径互斥由上层任务参数保证
            if self.private_key:
                exec_params["private_key"] = self.private_key
            if self.passphrase:
                exec_params["passphrase"] = self.passphrase
        else:
            shell_type = self._get_shell_type()
            exec_params["shell"] = shell_type
            logger.debug(
                "event=ssh_local_execution shell=%s host=%s model_id=%s task_id=%s",
                shell_type,
                self.host,
                self.model_id,
                self.collection_task_id,
            )

        service_env = self._service_execution_env()
        if service_env:
            exec_params["env"] = service_env
        return exec_params

    @staticmethod
    def _usable_secret(value) -> str:
        secret = str(value or "")
        if not secret.strip():
            return ""
        if secret.startswith("${") and secret.endswith("}"):
            return ""
        return secret

    def _service_execution_env(self) -> Dict[str, str]:
        """把服务凭据映射成脚本进程环境。SSH 登录口令不参与这次映射。"""
        model_id = str(self.model_id or "").strip().lower()
        if model_id in {"redis", "redis_sentinel"}:
            env = {}
            secret = self._usable_secret(self.service_password)
            if secret:
                env["REDISCLI_AUTH"] = secret
            username = self._usable_secret(self.service_username)
            if username:
                env["REDIS_USER"] = username
            return env
        if model_id == "mongodb":
            username = self._usable_secret(self.service_username)
            secret = self._usable_secret(self.service_password)
            if not username or not secret:
                return {}
            auth_source = self._usable_secret(self.auth_source) or "admin"
            return {
                "MONGO_USER": username,
                "MONGO_PASSWORD": secret,
                "MONGO_AUTH_DB": auth_source,
            }
        return {}

    def _ssh_material_present(self) -> bool:
        return any(str(value or "").strip() for value in (self.username, self.password, self.private_key))

    @staticmethod
    def _is_nats_transport_error(error: BaseException) -> bool:
        if isinstance(error, TimeoutError):
            return True
        return type(error).__name__ in {"NoRespondersError", "ConnectionClosedError", "TimeoutError"}

    async def _request_execute(self, script_content: str, *, local: bool) -> Dict[str, Any]:
        saved_node_info = self.node_info
        if not local:
            self.node_info = {}
        try:
            exec_params = self._build_exec_params(script_content)
        finally:
            self.node_info = saved_node_info
        if local:
            subject = f"local.execute.{saved_node_info['id']}"
        else:
            subject = f"ssh.execute.{self.node_id}"
        payload = json.dumps({"args": [exec_params], "kwargs": {}}).encode()
        return await nats_request(subject, payload=payload, timeout=self.nats_timeout)

    def _parse_collect_output(self, collect_output: str) -> List[Dict[str, Any]]:
        if not collect_output:
            return []
        try:
            parsed = json.loads(collect_output)
            if isinstance(parsed, list):
                return [item for item in parsed if isinstance(item, dict)]
            if isinstance(parsed, dict):
                return [parsed]
        except Exception:
            pass
        records: List[Dict[str, Any]] = []
        for line in collect_output.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            try:
                parsed_line = json.loads(stripped)
                if isinstance(parsed_line, dict):
                    records.append(parsed_line)
            except Exception:
                continue
        return records

    @staticmethod
    def _is_json_container(collect_output: str) -> bool:
        try:
            parsed = json.loads(collect_output)
        except Exception:
            return False
        return isinstance(parsed, (dict, list))

    def _generic_probe_script(self) -> str:
        shell = self._get_shell_type()
        if shell in {"powershell", "pwsh"}:
            return "Write-Output ok"
        if shell in {"bat", "cmd"}:
            return "echo ok"
        return "true"

    def _probe_response_text(self, response: Dict[str, Any]) -> str:
        return " ".join(str(response.get(key) or "") for key in ("error", "result", "output", "message")).lower()

    def _classify_probe_response(self, response: Dict[str, Any]) -> AccessProbeResult:
        error = self._probe_response_text(response)
        auth_failed = any(
            marker in error
            for marker in (
                "permission denied",
                "authentication failed",
                "unauthorized",
                "noauth",
                "authentication required",
                "wrongpass",
            )
        )
        if response.get("success"):
            if auth_failed:
                return AccessProbeResult(status=AccessProbeStatus.AUTH_FAILED, error_code="authentication_failed")
            return AccessProbeResult(status=AccessProbeStatus.READY)
        if auth_failed:
            return AccessProbeResult(status=AccessProbeStatus.AUTH_FAILED, error_code="authentication_failed")
        if any(marker in error for marker in ("no route", "connection refused", "host is down")):
            return AccessProbeResult(status=AccessProbeStatus.TARGET_UNREACHABLE, error_code="target_unreachable")
        if "timed out" in error or "timeout" in error:
            return AccessProbeResult(status=AccessProbeStatus.NO_RESPONSE, error_code="protocol_probe_no_response")
        return AccessProbeResult(status=AccessProbeStatus.SERVICE_UNAVAILABLE, error_code="remote_probe_failed")

    async def _probe_execute(self, script_content: str, *, local: bool) -> AccessProbeResult:
        saved_node_info = self.node_info
        if not local:
            self.node_info = {}
        try:
            exec_params = self._build_exec_params(script_content)
        finally:
            self.node_info = saved_node_info
        subject = f"local.execute.{saved_node_info['id']}" if local else f"ssh.execute.{self.node_id}"
        payload = json.dumps({"args": [exec_params], "kwargs": {}}).encode()
        try:
            response = await nats_request(subject, payload=payload, timeout=self.probe_timeout)
        except TimeoutError:
            if local and self._ssh_material_present():
                raise
            return AccessProbeResult(status=AccessProbeStatus.NO_RESPONSE, error_code="protocol_probe_no_response")
        except Exception as error:
            if local and self._is_nats_transport_error(error):
                raise
            return AccessProbeResult(status=AccessProbeStatus.SERVICE_UNAVAILABLE, error_code="remote_probe_failed")
        return self._classify_probe_response(response if isinstance(response, dict) else {})

    async def _probe_service_credentials(self, *, local: bool) -> AccessProbeResult | None:
        model_id = str(self.model_id or "").strip().lower()
        env = self._service_execution_env()
        if model_id in {"redis", "redis_sentinel"}:
            if not env:
                return None
            script = "redis-cli PING"
        elif model_id == "mongodb":
            if not env:
                return None
            script = (
                "if command -v mongosh >/dev/null 2>&1; then client=mongosh; "
                "elif command -v mongo >/dev/null 2>&1; then client=mongo; else exit 2; fi; "
                '"$client" --quiet --eval \'db.getSiblingDB(process.env.MONGO_AUTH_DB || "admin").'
                "auth(process.env.MONGO_USER, process.env.MONGO_PASSWORD)'"
            )
        else:
            return None
        result = await self._probe_execute(script, local=local)
        if result.status == AccessProbeStatus.READY:
            return result
        if result.status == AccessProbeStatus.AUTH_FAILED:
            return AccessProbeResult(status=AccessProbeStatus.AUTH_FAILED, error_code="service_credential_rejected")
        return result

    async def probe(self) -> AccessProbeResult:
        script = self._generic_probe_script()
        if self.node_info:
            try:
                local_result = await self._probe_execute(script, local=True)
            except Exception as error:
                if not (self._is_nats_transport_error(error) and self._ssh_material_present()):
                    return AccessProbeResult(status=AccessProbeStatus.NO_RESPONSE, error_code="protocol_probe_no_response")
                local_result = None
            if local_result is not None and local_result.status == AccessProbeStatus.READY:
                service = await self._probe_service_credentials(local=True)
                if service is not None and service.status != AccessProbeStatus.READY:
                    return service
                return AccessProbeResult(status=AccessProbeStatus.READY, error_code="local_channel_ok")
            if local_result is not None and not self._ssh_material_present():
                return local_result
        host_result = await self._probe_execute(script, local=False)
        if host_result.status != AccessProbeStatus.READY:
            return host_result
        service = await self._probe_service_credentials(local=False)
        if service is not None and service.status != AccessProbeStatus.READY:
            return service
        return host_result

    async def list_all_resources(self, need_raw=False) -> Dict[str, Any]:
        """
        执行脚本采集

        Returns:
            采集结果，格式：{"success": True, "result": "..."}
            need_raw： 是否需要原始结果
        """
        try:
            # 1. 读取脚本内容
            script_content = await asyncio.to_thread(self._read_script)

            execution_mode = "local" if self.node_info else "ssh"
            logger.debug(
                "event=ssh_script_execute mode=%s host=%s model_id=%s task_id=%s",
                execution_mode,
                self.host,
                self.model_id,
                self.collection_task_id,
            )
            try:
                response = await self._request_execute(script_content, local=bool(self.node_info))
            except Exception as error:
                if not (self.node_info and self._is_nats_transport_error(error) and self._ssh_material_present()):
                    raise
                logger.warning(
                    "event=ssh_script_local_fallback host=%s model_id=%s task_id=%s error_type=%s",
                    self.host,
                    self.model_id,
                    self.collection_task_id,
                    type(error).__name__,
                )
                response = await self._request_execute(script_content, local=False)
            if response.get("success"):
                if need_raw:
                    return response
                collect_data = response["result"]
                parsed_payload = self._parse_collect_output(collect_data)
                if parsed_payload:
                    result = {
                        "result": {self.model_id: parsed_payload},
                        "success": True,
                    }
                elif not str(collect_data or "").strip() or self._is_json_container(str(collect_data)):
                    result = {"result": {}, "success": True}
                else:
                    result = {
                        "result": {"cmdb_collect_error": _unparsed_output_message(str(collect_data))},
                        "success": False,
                    }
                logger.info(
                    "event=ssh_script_completed success=%s host=%s model_id=%s task_id=%s",
                    result["success"],
                    self.host,
                    self.model_id,
                    self.collection_task_id,
                )
            else:
                # nats-executor 的错误信息在 "error" 字段，"result" 字段是命令输出（探测失败时为空）
                raw_error = str(response.get("error") or "")
                raw_output = response.get("result")
                raw_output = raw_output if isinstance(raw_output, str) else ""
                error_msg = _exit_code_message(raw_error, raw_output) or raw_error or raw_output or "Unknown error"
                result = {
                    "result": {"cmdb_collect_error": error_msg},
                    "success": False,
                }
                logger.warning(
                    "event=ssh_script_completed success=%s host=%s model_id=%s task_id=%s failed_stage=%s",
                    False,
                    self.host,
                    self.model_id,
                    self.collection_task_id,
                    "nats_execute",
                )
            return result
        except Exception as e:
            logger.exception(
                "event=ssh_script_failed host=%s model_id=%s task_id=%s failed_stage=%s error_type=%s",
                self.host,
                self.model_id,
                self.collection_task_id,
                "ssh_script_execute",
                type(e).__name__,
            )
            return {"result": {"cmdb_collect_error": str(e)}, "success": False}


# if __name__ == '__main__':
#     import os
#     os.environ["NATS_URLS"] = ""
#     os.environ["NATS_TLS_ENABLED"] = "true"
#     os.environ["NATS_TLS_CA_FILE"] = ""
#     params = {
#         "node_id": "",
#         "host": "172.30.112.1",
#         "script_path": "plugins/inputs/host/host_windows_discover.ps1",
#         "model_id": "host",
#         "node_info": {"name": 1}
#     }
#     plugin = SSHPlugin(params=params)
#     import asyncio
#
#     asyncio.run(plugin.list_all_resources())
