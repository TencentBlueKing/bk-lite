"""从目标管理里已有的一台目标读取源文件，再交给现有文件分发。

本地上传仍走 file_ids。这里只处理 files 里 source_kind=target 且还没有 file_key 的那一条。
源文件先读到对象存储，后续覆盖策略、超时和按目标推送都不改。
"""

import base64
import os
import time
from datetime import timedelta
from io import BytesIO

from asgiref.sync import async_to_sync
from django.utils import timezone
from nanoid import generate

from apps.core.logger import job_logger as logger
from apps.job_mgmt.constants import CredentialSource, ExecutionStatus, ExecutorDriver, OSType
from apps.job_mgmt.models import DistributionFile, JobExecution, Target
from apps.job_mgmt.services.execution_base_service import call_target_executor
from apps.job_mgmt.utils.i18n import job_message
from apps.job_mgmt.utils.team_authz import normalize_team
from apps.node_mgmt.utils.s3 import upload_file_to_s3
from apps.rpc.ansible import AnsibleExecutor
from apps.rpc.executor import Executor
from config.components.nats import NATS_NAMESPACE

SOURCE_KIND = "target"
MAX_SOURCE_BYTES = 500 * 1024 * 1024
LINUX_CHUNK_BYTES = 512 * 1024
WINDOWS_CHUNK_BYTES = 96 * 1024
_B64_ALPHABET = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=")


class SourceFileError(Exception):
    """源文件在写入任何接收目标之前就读失败。"""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def is_unresolved_source_file(item) -> bool:
    return isinstance(item, dict) and item.get("source_kind") == SOURCE_KIND and not item.get("file_key")


def source_file_marker(target: Target, source_path: str) -> dict:
    name = os.path.basename(source_path.rstrip("/\\")) or "source-file"
    return {
        "name": name[:255],
        "file_key": "",
        "source_kind": SOURCE_KIND,
        "source_target_id": target.id,
        "source_target_name": target.name,
        "source_target_ip": target.ip,
        "source_file_path": source_path,
    }


def destination_includes_source(target: Target, target_list: list) -> bool:
    """源目标也出现在接收列表里。按目标 id、节点 id 或 IP 认同一台。"""
    source_id = target.id
    source_node = str(target.node_id or "").strip()
    source_ip = str(target.ip or "").strip()
    for item in target_list or []:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("target_id")
        if raw_id not in (None, "") and int(raw_id) == source_id:
            return True
        node_id = str(item.get("node_id") or "").strip()
        if source_node and node_id and node_id == source_node:
            return True
        ip = str(item.get("ip") or "").strip()
        if source_ip and ip and ip == source_ip:
            return True
    return False


def source_also_destination_message() -> str:
    return job_message(
        None,
        "error.source_target_also_destination",
        "源目标不能同时作为接收目标，请先从接收目标中移除",
    )


def validate_source_path(path: str, os_type: str) -> str:
    normalized = str(path or "").strip()
    if not normalized:
        raise SourceFileError(job_message(None, "error.source_file_path_required", "请填写源文件路径"))
    if os_type == OSType.WINDOWS:
        drive = len(normalized) >= 3 and normalized[0].isalpha() and normalized[1] == ":" and normalized[2] in ("\\", "/")
        if not drive:
            raise SourceFileError(job_message(None, "error.source_file_path_absolute", "源文件路径必须是绝对路径"))
        return normalized
    if not normalized.startswith("/"):
        raise SourceFileError(job_message(None, "error.source_file_path_absolute", "源文件路径必须是绝对路径"))
    return normalized


def classify_probe_line(line: str, source_path: str) -> tuple[str, int]:
    text = (line or "").strip()
    if text == "MISSING":
        raise SourceFileError(job_message(None, "error.source_file_missing", "源文件不存在: {path}", path=source_path))
    if text == "NOTFILE":
        raise SourceFileError(job_message(None, "error.source_file_not_file", "源路径不是文件: {path}", path=source_path))
    if text == "DENIED":
        raise SourceFileError(job_message(None, "error.source_file_denied", "源文件无读取权限: {path}", path=source_path))
    if text.startswith("OK"):
        parts = text.split()
        if len(parts) != 2 or not parts[1].isdigit():
            raise SourceFileError(job_message(None, "error.source_file_read_failed", "读取源文件失败: {detail}", detail=text or "empty"))
        return "ok", int(parts[1])
    raise SourceFileError(job_message(None, "error.source_file_read_failed", "读取源文件失败: {detail}", detail=text or "empty"))


def extract_base64_payload(text: str) -> str:
    chunks = []
    for line in str(text or "").splitlines():
        stripped = line.strip()
        if stripped and all(char in _B64_ALPHABET for char in stripped):
            chunks.append(stripped)
    return "".join(chunks)


def materialize_source_files(runner, execution: JobExecution, files: list) -> list:
    resolved = []
    for item in files:
        if not is_unresolved_source_file(item):
            resolved.append(item)
            continue
        resolved.append(_read_source_into_store(runner, execution, item))
    return resolved


def _read_source_into_store(runner, execution: JobExecution, marker: dict) -> dict:
    target_id = marker.get("source_target_id")
    source_path = str(marker.get("source_file_path") or "")
    if not target_id or not source_path:
        raise SourceFileError(job_message(None, "error.source_file_read_failed", "读取源文件失败: {detail}", detail="missing source"))
    target = runner._load_manual_targets_for_execution(execution, [int(target_id)])[0]
    source_path = validate_source_path(source_path, target.os_type)
    if runner.is_cancelled(execution.id):
        raise SourceFileError(job_message(None, "error.cancelled_skip_distribute", "任务已取消，跳过分发"))

    content = _read_target_file(runner, execution, target, source_path)
    file_name = os.path.basename(source_path.rstrip("/\\")) or marker.get("name") or "source-file"
    file_key = _store_distribution_bytes(content, file_name, execution, target)
    stored = dict(marker)
    stored["name"] = file_name[:255]
    stored["file_key"] = file_key
    stored["size"] = len(content)
    return stored


def _store_distribution_bytes(content: bytes, file_name: str, execution: JobExecution, target: Target) -> str:
    ext = ""
    if "." in file_name:
        ext = "." + file_name.rsplit(".", 1)[-1]
    now = timezone.now()
    file_key = f"job-files/{now.year}/{now.month:02d}/{now.day:02d}/{generate(size=21)}{ext}"
    payload = BytesIO(content)
    payload.name = file_name
    async_to_sync(upload_file_to_s3)(payload, file_key)
    teams = sorted(normalize_team(execution.team) or normalize_team(target.team))
    DistributionFile.objects.create(
        original_name=file_name[:255],
        file_key=file_key,
        expire_at=timezone.now() + timedelta(days=7),
        team=teams[0] if teams else None,
    )
    return file_key


def _read_target_file(runner, execution: JobExecution, target: Target, source_path: str) -> bytes:
    if target.os_type == OSType.WINDOWS:
        return _read_windows_file(runner, execution, target, source_path)
    return _read_linux_file(runner, execution, target, source_path)


def _read_linux_file(runner, execution: JobExecution, target: Target, source_path: str) -> bytes:
    probe = _linux_command_output(runner, execution, target, _linux_probe_command(source_path))
    line = _probe_line(probe)
    _, size = classify_probe_line(line, source_path)
    _ensure_size(size, source_path)
    if size == 0:
        return b""
    chunks = []
    offset = 0
    index = 0
    while offset < size:
        if runner.is_cancelled(execution.id):
            raise SourceFileError(job_message(None, "error.cancelled_skip_distribute", "任务已取消，跳过分发"))
        raw = _linux_command_output(runner, execution, target, _linux_chunk_command(source_path, index))
        piece = base64.b64decode(extract_base64_payload(raw), validate=False)
        if not piece:
            raise SourceFileError(job_message(None, "error.source_file_read_failed", "读取源文件失败: {detail}", detail=source_path))
        chunks.append(piece)
        offset += len(piece)
        index += 1
        if offset > size:
            break
    content = b"".join(chunks)
    if len(content) < size:
        raise SourceFileError(job_message(None, "error.source_file_read_failed", "读取源文件失败: {detail}", detail=source_path))
    return content[:size]


def _read_windows_file(runner, execution: JobExecution, target: Target, source_path: str) -> bytes:
    if not target.cloud_region_id:
        raise SourceFileError(job_message(None, "error.source_file_read_failed", "读取源文件失败: {detail}", detail="missing cloud region"))
    probe = _windows_command_output(runner, execution, target, _windows_probe_command(source_path), source_path)
    _, size = classify_probe_line(_probe_line(probe), source_path)
    _ensure_size(size, source_path)
    if size == 0:
        return b""
    chunks = []
    offset = 0
    while offset < size:
        if runner.is_cancelled(execution.id):
            raise SourceFileError(job_message(None, "error.cancelled_skip_distribute", "任务已取消，跳过分发"))
        length = min(WINDOWS_CHUNK_BYTES, size - offset)
        raw = _windows_command_output(runner, execution, target, _windows_chunk_command(source_path, offset, length), source_path)
        piece = base64.b64decode(extract_base64_payload(raw), validate=False)
        if not piece:
            raise SourceFileError(job_message(None, "error.source_file_read_failed", "读取源文件失败: {detail}", detail=source_path))
        chunks.append(piece)
        offset += len(piece)
    return b"".join(chunks)[:size]


def _ensure_size(size: int, source_path: str) -> None:
    if size > MAX_SOURCE_BYTES:
        raise SourceFileError(
            job_message(None, "error.source_file_too_large", "源文件超过 500MB，不能分发: {path}", path=source_path)
        )


def _probe_line(text: str) -> str:
    for line in reversed(str(text or "").splitlines()):
        stripped = line.strip()
        if stripped in {"MISSING", "NOTFILE", "DENIED"} or stripped.startswith("OK"):
            return stripped
    return str(text or "").strip()


def _path_token(path: str) -> str:
    return base64.b64encode(path.encode("utf-8")).decode("ascii")


def _linux_probe_command(path: str) -> str:
    token = _path_token(path)
    return (
        f"p=$(printf '%s' '{token}' | base64 -d)\n"
        'if [ ! -e "$p" ]; then echo MISSING; exit 0; fi\n'
        'if [ ! -f "$p" ]; then echo NOTFILE; exit 0; fi\n'
        'if [ ! -r "$p" ]; then echo DENIED; exit 0; fi\n'
        "echo OK $(wc -c < \"$p\" | tr -d ' ')\n"
    )


def _linux_chunk_command(path: str, index: int) -> str:
    token = _path_token(path)
    return (
        f"p=$(printf '%s' '{token}' | base64 -d)\n"
        f"dd if=\"$p\" bs={LINUX_CHUNK_BYTES} skip={int(index)} count=1 status=none 2>/dev/null | base64 | tr -d '\\n'\n"
    )


def _windows_probe_command(path: str) -> str:
    token = _path_token(path)
    return (
        f"$p = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{token}')); "
        "if (-not (Test-Path -LiteralPath $p)) { 'MISSING'; exit 0 }; "
        "$item = Get-Item -LiteralPath $p; "
        "if ($item.PSIsContainer) { 'NOTFILE'; exit 0 }; "
        "try { $fs = [IO.File]::Open($p, 'Open', 'Read', 'Read'); $len = $fs.Length; $fs.Close(); \"OK $len\" } "
        "catch { 'DENIED' }"
    )


def _windows_chunk_command(path: str, offset: int, length: int) -> str:
    token = _path_token(path)
    return (
        f"$p = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{token}')); "
        f"$fs = [IO.File]::Open($p, 'Open', 'Read', 'Read'); "
        f"$fs.Seek({int(offset)}, 'Begin') | Out-Null; "
        f"$buf = New-Object byte[] {int(length)}; "
        "$n = $fs.Read($buf, 0, $buf.Length); $fs.Close(); "
        "if ($n -le 0) { '' } else { [Convert]::ToBase64String($buf, 0, $n) }"
    )


def _linux_command_output(runner, execution: JobExecution, target: Target, command: str) -> str:
    creds = runner._build_ssh_credentials(target, execution=execution)
    if not creds:
        raise SourceFileError(job_message(None, "error.source_file_read_failed", "读取源文件失败: {detail}", detail="missing credentials"))
    if target.driver == ExecutorDriver.ANSIBLE:
        if not target.cloud_region_id:
            raise SourceFileError(job_message(None, "error.source_file_read_failed", "读取源文件失败: {detail}", detail="missing cloud region"))
        instance_id = runner._get_ansible_node(target.cloud_region_id)
    else:
        instance_id = creds.get("node_id")
    if not instance_id:
        raise SourceFileError(job_message(None, "error.source_file_read_failed", "读取源文件失败: {detail}", detail="missing executor"))
    executor = Executor(instance_id)
    result = call_target_executor(
        executor.execute_ssh,
        command,
        creds["host"],
        creds["username"],
        password=creds.get("password"),
        private_key=creds.get("private_key"),
        passphrase=creds.get("passphrase"),
        timeout=min(int(execution.timeout or 120), 120),
        port=int(creds.get("port") or 22),
        protect_errors=bool(creds.get("vault")),
    )
    return _command_text(result, target.ip)


def _windows_command_output(runner, execution: JobExecution, target: Target, command: str, source_path: str) -> str:
    ansible_node_id = runner._get_ansible_node(target.cloud_region_id)
    executor = AnsibleExecutor(ansible_node_id)
    host_credentials = runner._build_host_credentials([target], execution=execution)
    protected = target.credential_source == CredentialSource.CREDENTIAL
    task_id = f"source-file-{target.id}-{os.urandom(4).hex()}"
    accepted = call_target_executor(
        executor.adhoc,
        host_credentials=host_credentials,
        hosts="all",
        module="win_shell",
        module_args=command,
        task_id=task_id,
        timeout=min(int(execution.timeout or 120), 120),
        protect_errors=protected,
    )
    accepted_task_id = (accepted.get("task_id") if isinstance(accepted, dict) else None) or task_id
    query_result = _poll_ansible(runner, executor, accepted_task_id, execution, protected)
    rows = []
    result = query_result.get("result") if isinstance(query_result, dict) else None
    if isinstance(result, dict) and isinstance(result.get("result"), list):
        rows = result["result"]
    if not rows:
        detail = ""
        if isinstance(result, dict):
            detail = str(result.get("error") or "")
        raise SourceFileError(job_message(None, "error.source_file_read_failed", "读取源文件失败: {detail}", detail=detail or "empty"))
    row = rows[0] if isinstance(rows[0], dict) else {}
    if row.get("status") not in (None, "success", ExecutionStatus.SUCCESS):
        detail = str(row.get("error_message") or row.get("stderr") or "")
        lowered = detail.lower()
        if "denied" in lowered or "access" in lowered or "拒绝" in detail:
            raise SourceFileError(job_message(None, "error.source_file_denied", "源文件无读取权限: {path}", path=source_path))
        raise SourceFileError(job_message(None, "error.source_file_read_failed", "读取源文件失败: {detail}", detail=detail or "failed"))
    return str(row.get("stdout") or "")


def _poll_ansible(runner, executor: AnsibleExecutor, task_id: str, execution: JobExecution, protected: bool) -> dict:
    deadline = time.monotonic() + max(int(execution.timeout or 60), 1)
    while True:
        if runner.is_cancelled(execution.id):
            raise SourceFileError(job_message(None, "error.cancelled_skip_distribute", "任务已取消，跳过分发"))
        query_result = call_target_executor(executor.task_query, task_id, timeout=10, protect_errors=protected)
        if not isinstance(query_result, dict):
            raise SourceFileError(job_message(None, "error.source_file_read_failed", "读取源文件失败: {detail}", detail="bad ansible result"))
        if query_result.get("status") in {"success", "failed", "callback_failed"}:
            return query_result
        if time.monotonic() >= deadline:
            raise SourceFileError(job_message(None, "error.source_file_read_failed", "读取源文件失败: {detail}", detail="timeout"))
        time.sleep(1)


def _command_text(result, host: str) -> str:
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        if result.get("success") is False:
            detail = str(result.get("error") or result.get("result") or "failed")
            raise SourceFileError(job_message(None, "error.source_file_read_failed", "读取源文件失败: {detail}", detail=detail))
        return str(result.get("result") or result.get("stdout") or "")
    logger.warning("源文件读取返回了无法识别的结果: host=%s", host)
    raise SourceFileError(job_message(None, "error.source_file_read_failed", "读取源文件失败: {detail}", detail="bad response"))
