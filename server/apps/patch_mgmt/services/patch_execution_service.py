"""补丁治理任务真实执行服务

负责把 GovernanceTask 拆分到每台 PatchTarget，并调用平台已有执行器：
- node_mgmt 目标 -> 节点上 nats-executor 本地执行（instance_id = node_id）
- manual Linux 目标 -> 云区域 nats-executor 代理 SSH 执行
- manual Windows 目标 -> 云区域 Ansible Executor 节点通过 WinRM 执行

当前覆盖：
- reboot：生成系统重启命令并立即下发。
- install / assess：生成对应平台的补丁命令并下发，安装时由目标主机从配置源下载。

所有执行结果回写到 GovernanceTaskHost（stage / exit_code / reason 等）。
"""

import re
import shlex
import time
import uuid
from datetime import timedelta
from typing import Any, Optional

from asgiref.sync import async_to_sync
from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.logger import patch_mgmt_logger as logger
from apps.core.mixinx import EncryptMixin
from apps.patch_mgmt.constants import (
    ComplianceStatus,
    GovernanceTaskStatus,
    GovernanceTaskType,
    OSType,
    PatchTargetSource,
    RequirementAssessmentStatus,
)
from apps.patch_mgmt.models import GovernanceTask, GovernanceTaskHost, HostBaselineBinding, HostComplianceSnapshot, Patch, PatchTarget
from apps.patch_mgmt.services.assess_parsers import assess_requirements, linux_assessment_host_error, linux_requirement_specs
from apps.patch_mgmt.services.compliance_evaluator import evaluate_linux_applicability
from apps.patch_mgmt.services.disk_budget import (
    apt_simulation_is_empty,
    cab_expansion_limit_bytes,
    linux_cache_path,
    linux_disk_probe_command,
    linux_disk_shortfall,
    manual_install_requirement_bytes,
    manual_stage_requirement_bytes,
    parse_apt_download_bytes,
    parse_apt_installed_bytes,
    parse_install_sizes,
    parse_linux_disk_probe,
    parse_windows_free_bytes,
    windows_disk_reserve_bytes,
    windows_disk_shortfall,
    windows_free_space_command,
)
from apps.patch_mgmt.services.linux_platform import linux_host_facts_command, parse_linux_host_facts, validate_linux_host_facts
from apps.patch_mgmt.services.offline_catalog import (
    OFFLINE_CATALOG_SERVICE_NAME,
    WINDOWS_OFFLINE_CATALOG_NAME,
    OfflineCatalogError,
    offline_catalog_is_available,
)
from apps.patch_mgmt.services.requirement_decision import boot_marker_changed, load_rebooted_install_host_ids
from apps.patch_mgmt.services.target_execution_route import TargetTransport, resolve_target_execution_route
from apps.patch_mgmt.services.target_node_context import is_container_target
from apps.patch_mgmt.services.windows_dotnet import parse_windows_dotnet_release, windows_dotnet_decision, windows_dotnet_release_command
from apps.patch_mgmt.services.windows_package_identity import WindowsPackageIdentityError, inspect_windows_update_package, package_sha256
from apps.patch_mgmt.utils.i18n import patch_message
from apps.rpc.ansible import AnsibleExecutor
from apps.rpc.executor import Executor
from apps.rpc.object_store import delete_s3_file, upload_file_to_s3
from config.components.nats import NATS_NAMESPACE

DEFAULT_TIMEOUT = 3600
WINDOWS_PATCH_STAGE_DIR = "C:/Windows/Temp/bk-lite-patches"
WINDOWS_OFFLINE_CATALOG_PATH = f"{WINDOWS_PATCH_STAGE_DIR}/{WINDOWS_OFFLINE_CATALOG_NAME}"
ANSIBLE_TASK_POLL_INTERVAL_SECONDS = 1
ANSIBLE_TASK_QUERY_TIMEOUT_SECONDS = 30
BOOT_MARKER_RETRY_INTERVAL_SECONDS = 5
ANSIBLE_ADHOC_MAX_TIMEOUT_SECONDS = 3600
# Linux 常见的单参数上限为 128 KiB；保留一半余量给执行器和系统环境差异。
LINUX_ASSESS_COMMAND_MAX_BYTES = 64 * 1024
DRY_RUN_TIMEOUT_SECONDS = 30


def _decrypt_password(password: Optional[str]) -> Optional[str]:
    if not password:
        return None
    data = {"password": password}
    EncryptMixin.decrypt_field("password", data)
    return data.get("password")


def _read_ssh_key(target: PatchTarget) -> Optional[str]:
    if not target.ssh_key_file:
        return None
    try:
        with target.ssh_key_file.open("r") as fh:
            return fh.read()
    except Exception as exc:  # noqa: BLE001
        logger.warning("读取目标 %s SSH 私钥失败: %s", target.id, exc)
        return None


def _extract_ansible_command_result(task_result: dict[str, Any], target_host: str) -> dict[str, Any]:
    """从 Ansible 异步任务结果中提取单主机命令结果。"""
    result_payload = task_result.get("result")
    if not isinstance(result_payload, dict):
        raise RuntimeError("Ansible 任务未返回有效的执行结果")
    if result_payload.get("output_truncated"):
        raise RuntimeError("Ansible 任务输出被截断，无法判定补丁结果")

    host_results = result_payload.get("result")
    if isinstance(host_results, dict):
        host_results = [host_results]
    if not isinstance(host_results, list):
        # 兼容过渡期执行器直接把命令结果放在任务结果层。
        if any(key in result_payload for key in ("stdout", "stderr", "exit_code")):
            return _normalize_result(result_payload)
        raise RuntimeError("Ansible 任务未返回主机执行结果")

    candidates = [item for item in host_results if isinstance(item, dict)]
    matched = [item for item in candidates if str(item.get("host") or "") == str(target_host)]
    if len(matched) == 1:
        host_result = matched[0]
    elif len(candidates) == 1:
        host_result = candidates[0]
    else:
        raise RuntimeError(f"Ansible 任务未返回目标主机 {target_host} 的唯一结果")

    if host_result.get("output_truncated"):
        raise RuntimeError("Ansible 主机输出被截断，无法判定补丁结果")
    status = str(host_result.get("status") or "")
    error = host_result.get("error_message") or host_result.get("error")
    exit_code = host_result.get("exit_code")
    if exit_code is None:
        exit_code = 0 if status == "success" and not error else 1
    normalized = {
        "stdout": str(host_result.get("stdout") or ""),
        "stderr": str(host_result.get("stderr") or ""),
        "exit_code": exit_code,
    }
    if error:
        normalized["error"] = str(error)
    # 主机连不上时执行器也会补 exit_code=1，单独标出来，避免和命令失败混淆。
    if str(host_result.get("raw_status") or "").upper().startswith("UNREACHABLE"):
        normalized["unreachable"] = True
    return normalized


def _wait_for_ansible_command(
    executor: AnsibleExecutor,
    task_id: str,
    *,
    target_host: str,
    timeout: int,
) -> dict[str, Any]:
    """等待 Ansible ad-hoc 任务进入终态，避免把 queued 受理回执当成执行成功。"""
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"Ansible 任务超时: {task_id}")
        query = executor.task_query(
            task_id,
            timeout=min(remaining, ANSIBLE_TASK_QUERY_TIMEOUT_SECONDS),
        )
        if not isinstance(query, dict):
            raise RuntimeError("Ansible 任务查询返回了无效结果")
        status = query.get("status")
        if status == "success":
            return _extract_ansible_command_result(query, target_host)
        if status in {"failed", "callback_failed"}:
            # win_shell 可能因外层 PowerShell rc 非零把任务包成 failed，
            # 但主机结果仍可能携带 Windows 安装协议。先返回可解析
            # 的单主机结果，由上层按 InstallResult 判定安装结果。
            try:
                return _extract_ansible_command_result(query, target_host)
            except RuntimeError:
                pass
            result_payload = query.get("result")
            nested_error = result_payload.get("error") if isinstance(result_payload, dict) else None
            detail = query.get("error") or nested_error or status
            raise RuntimeError(f"Ansible 任务执行失败: {detail}")
        time.sleep(min(ANSIBLE_TASK_POLL_INTERVAL_SECONDS, max(remaining, 0)))


def _execute_windows_manual(
    target: PatchTarget,
    command: str,
    *,
    timeout: int = DEFAULT_TIMEOUT,
    execution_id: Optional[str] = None,
    stream_log_topic: Optional[str] = None,
) -> dict[str, Any]:
    """按显式配置执行 Windows 命令；生产不得隐式降级为直连。"""
    mode = getattr(settings, "PATCH_MGMT_WINDOWS_EXECUTION_MODE", "executor")
    if mode == "direct_winrm":
        if not settings.DEBUG:
            raise RuntimeError("direct_winrm 仅允许在 DEBUG=True 的本地环境使用")
        return _execute_winrm_direct(target, command, timeout=timeout)
    if mode != "executor":
        raise RuntimeError(f"不支持的 Windows 执行模式: {mode}")

    route = resolve_target_execution_route(target)
    if route.transport != TargetTransport.ANSIBLE_WINRM:
        raise RuntimeError(f"Windows 手动目标路由异常: {route.transport}")
    executor = AnsibleExecutor(route.instance_id)
    password = _decrypt_password(target.winrm_password)
    host_credentials = [
        {
            "host": target.ip,
            "port": target.winrm_port,
            "user": target.winrm_user,
            "password": password,
            "connection": "winrm",
            "winrm_scheme": target.winrm_scheme,
            "winrm_transport": target.winrm_transport,
            "winrm_cert_validation": target.winrm_cert_validation,
        }
    ]
    task_id = f"patch-command-{target.id}-{uuid.uuid4().hex[:8]}"
    adhoc_timeout = min(max(int(timeout), 1), ANSIBLE_ADHOC_MAX_TIMEOUT_SECONDS)
    accepted = (
        executor.adhoc(
            host_credentials=host_credentials,
            module="win_shell",
            module_args=command,
            task_id=task_id,
            timeout=adhoc_timeout,
            execution_id=execution_id,
            stream_log_topic=stream_log_topic,
        )
        or {}
    )
    # 旧版执行器可能同步返回 stdout/exit_code，混合版本升级期继续兼容。
    if not isinstance(accepted, dict) or not (accepted.get("accepted") is True or accepted.get("status") in {"queued", "running"}):
        return _normalize_result(accepted)
    accepted_task_id = str(accepted.get("task_id") or task_id)
    return _wait_for_ansible_command(
        executor,
        accepted_task_id,
        target_host=target.ip,
        timeout=timeout,
    )


def _execute_winrm_direct(
    target: PatchTarget,
    command: str,
    *,
    timeout: int = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """pywinrm 直连执行 PowerShell（仅供 DEBUG 本地显式配置）。"""
    import winrm

    password = _decrypt_password(target.winrm_password)
    scheme = target.winrm_scheme or "http"
    port = target.winrm_port or 5985
    transport = target.winrm_transport or "basic"
    cert_validation = "ignore" if not target.winrm_cert_validation else "validate"

    endpoint = f"{scheme}://{target.ip}:{port}/wsman"
    session = winrm.Session(
        endpoint,
        auth=(target.winrm_user, password),
        transport=transport,
        server_cert_validation=cert_validation,
        operation_timeout_sec=min(timeout, 300),
        read_timeout_sec=min(timeout + 10, 310),
    )
    result = session.run_ps(command)
    return {
        "stdout": result.std_out.decode("utf-8", errors="replace") if result.std_out else "",
        "stderr": result.std_err.decode("utf-8", errors="replace") if result.std_err else "",
        "exit_code": result.status_code,
    }


def _windows_host_credentials(target: PatchTarget) -> list[dict[str, Any]]:
    return [
        {
            "host": target.ip,
            "port": target.winrm_port,
            "user": target.winrm_user,
            "password": _decrypt_password(target.winrm_password),
            "connection": "winrm",
            "winrm_scheme": target.winrm_scheme,
            "winrm_transport": target.winrm_transport,
            "winrm_cert_validation": target.winrm_cert_validation,
        }
    ]


def _short_lived_file_url(file_field) -> str:
    storage = file_field.storage
    client = storage.client if storage.same_endpoints else storage.client_external
    return client.presigned_get_object(
        bucket_name=storage.bucket,
        object_name=file_field.name,
        expires=timedelta(minutes=10),
    )


def _short_lived_package_url(detail) -> str:
    return _short_lived_file_url(detail.package_file)


def _stage_windows_package(target: PatchTarget, detail, *, timeout: int) -> str:
    """把私有桶中的手工补丁安全分发到目标机，返回目标机临时路径。"""
    filename = re.sub(r"[^A-Za-z0-9._-]", "_", detail.package_original_name or "")
    if not filename:
        filename = f"{detail.kb_number}{detail.package_extension}"
    return _stage_windows_file(
        target,
        file_field=detail.package_file,
        staged_filename=f"{detail.patch_id}-{filename}",
        relay_key_prefix=f"patch-packages/{detail.patch_id}",
        timeout=timeout,
    )


def _stage_windows_file(
    target: PatchTarget,
    *,
    file_field,
    staged_filename: str,
    relay_key_prefix: str,
    timeout: int,
) -> str:
    """把对象存储中的文件分发到 Windows 目标机的补丁暂存目录。

    文件长期在 MinIO。节点执行器和 Ansible Executor 都只读 NATS JetStream
    Object Store，所以两条路径都先做一次任务级中转，下载结束后删除。
    """
    staged_filename = re.sub(r"[^A-Za-z0-9._-]", "_", staged_filename) or "package.bin"
    staged_path = f"{WINDOWS_PATCH_STAGE_DIR}/{staged_filename}"

    if target.source_type == PatchTargetSource.NODE_MGMT and target.node_id:
        task_id = f"patch-file-{target.id}-{uuid.uuid4().hex[:8]}"
        nats_file_key = f"{relay_key_prefix}/{task_id}/{staged_filename}"
        relay_attempted = False
        try:
            mkdir_result = _execute_command(
                target,
                f"New-Item -ItemType Directory -Force -Path '{WINDOWS_PATCH_STAGE_DIR}' | Out-Null",
                timeout=min(timeout, 60),
            )
            if not _is_success(mkdir_result):
                raise RuntimeError(f"补丁暂存目录创建失败: {_result_reason(mkdir_result)}")
            relay_attempted = True
            try:
                async_to_sync(upload_file_to_s3)(file_field, nats_file_key)
            finally:
                file_field.close()
            result = Executor(target.node_id).download_to_local(
                bucket_name=NATS_NAMESPACE,
                file_key=nats_file_key,
                file_name=staged_filename,
                target_path=WINDOWS_PATCH_STAGE_DIR,
                timeout=timeout,
                overwrite=True,
            )
            if not _is_success(_normalize_result(result)):
                raise RuntimeError(f"补丁文件分发失败: {_result_reason(_normalize_result(result))}")
            return staged_path
        finally:
            if relay_attempted:
                try:
                    async_to_sync(delete_s3_file)(nats_file_key)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("清理补丁中转文件失败 key=%s: %s", nats_file_key, exc)

    mode = getattr(settings, "PATCH_MGMT_WINDOWS_EXECUTION_MODE", "executor")
    if mode == "direct_winrm":
        if not settings.DEBUG:
            raise RuntimeError("direct_winrm 仅允许在 DEBUG=True 的本地环境使用")
        url = _short_lived_file_url(file_field).replace("'", "''")
        command = (
            f"$dir='{WINDOWS_PATCH_STAGE_DIR}';$path='{staged_path}';"
            "New-Item -ItemType Directory -Path $dir -Force | Out-Null;"
            f"Invoke-WebRequest -Uri '{url}' -OutFile $path -UseBasicParsing;"
            "Write-Output 'package staged'"
        )
        result = _execute_winrm_direct(target, command, timeout=timeout)
        if not _is_success(result):
            raise RuntimeError(f"补丁文件下载失败: {_result_reason(result)}")
        return staged_path

    if mode != "executor":
        raise RuntimeError(f"不支持的 Windows 执行模式: {mode}")
    route = resolve_target_execution_route(target)
    if route.transport != TargetTransport.ANSIBLE_WINRM:
        raise RuntimeError(f"Windows 手动目标路由异常: {route.transport}")
    executor = AnsibleExecutor(route.instance_id)
    task_id = f"patch-file-{target.id}-{uuid.uuid4().hex[:8]}"
    # 补丁包长期保存在 MinIO，而 Ansible Executor 的文件分发协议只读取
    # NATS JetStream Object Store。使用任务级唯一 key 做有界中转，并在
    # Executor 已下载完成后立即清理，避免把 MinIO key 误当成 NATS key。
    nats_file_key = f"{relay_key_prefix}/{task_id}/{staged_filename}"
    relay_attempted = False
    try:
        relay_attempted = True
        try:
            async_to_sync(upload_file_to_s3)(file_field, nats_file_key)
        finally:
            file_field.close()
        accepted = executor.playbook(
            host_credentials=_windows_host_credentials(target),
            files=[{"file_key": nats_file_key, "name": staged_filename}],
            file_distribution={
                "bucket_name": NATS_NAMESPACE,
                "target_path": WINDOWS_PATCH_STAGE_DIR,
                "overwrite": True,
            },
            task_id=task_id,
            timeout=timeout,
        )
        accepted_task_id = (accepted.get("task_id") if isinstance(accepted, dict) else None) or task_id
        deadline = time.monotonic() + timeout
        while True:
            query = executor.task_query(accepted_task_id, timeout=min(timeout, 60))
            if isinstance(query, dict) and query.get("status") in {"success", "failed", "callback_failed"}:
                if query.get("status") != "success":
                    result_payload = query.get("result")
                    nested_error = result_payload.get("error") if isinstance(result_payload, dict) else None
                    detail_error = query.get("error") or nested_error or query.get("status")
                    raise RuntimeError(f"补丁文件分发失败: {detail_error}")
                return staged_path
            if time.monotonic() >= deadline:
                raise TimeoutError("补丁文件分发超时")
            time.sleep(1)
    finally:
        if relay_attempted:
            try:
                async_to_sync(delete_s3_file)(nats_file_key)
            except Exception as exc:  # noqa: BLE001
                logger.warning("清理补丁中转文件失败 key=%s: %s", nats_file_key, exc)


def _normalize_result(result: Any) -> dict[str, Any]:
    """把执行器返回归一化成字典。

    nats-executor 的 SSH/本地执行成功时，RPC 层可能直接返回 stdout 字符串；
    统一包装成 {'stdout': ..., 'stderr': '', 'exit_code': 0}，方便下游判断。
    """
    if isinstance(result, dict):
        return result
    return {"stdout": str(result) if result is not None else "", "stderr": "", "exit_code": 0}


def _mark_executor_receipt_failure(result: dict[str, Any]) -> dict[str, Any]:
    """with_status 失败回执没有 error 键。超时等没有非 0 退出码时，补上 error 以免被当成成功。"""
    if result.get("success") is not False or result.get("error"):
        return result
    exit_code = result.get("exit_code")
    if exit_code is not None and int(exit_code) != 0:
        return result
    marked = dict(result)
    marked["error"] = str(result.get("stderr") or result.get("code") or "executor failed")
    return marked


def _execute_command(
    target: PatchTarget,
    command: str,
    *,
    timeout: int = DEFAULT_TIMEOUT,
    shell: Optional[str] = None,
    execution_id: Optional[str] = None,
    stream_log_topic: Optional[str] = None,
) -> dict[str, Any]:
    """按目标来源和 OS 类型选择执行器并下发命令。"""
    if target.os_type == OSType.WINDOWS and target.source_type == PatchTargetSource.MANUAL:
        return _normalize_result(
            _execute_windows_manual(target, command, timeout=timeout, execution_id=execution_id, stream_log_topic=stream_log_topic)
        )

    route = resolve_target_execution_route(target)
    executor = Executor(route.instance_id)

    if route.transport == TargetTransport.NODE_EXECUTOR:
        # 执行器空 shell 默认 sh。Windows 节点没有 sh，评估、安装和重启都要显式用 powershell。
        local_shell = "powershell" if shell is None and target.os_type == OSType.WINDOWS else shell
        # Windows 安装结果写在 stdout 协议里。节点执行器在 PowerShell 退出码非 0 时
        # 默认会把回执收成异常，必须保留回执，才能按 InstallResult 判定成败。
        result = _normalize_result(
            executor.execute_local_stream(
                command,
                timeout=timeout,
                shell=local_shell,
                execution_id=execution_id,
                stream_log_topic=stream_log_topic,
                with_status=target.os_type == OSType.WINDOWS,
            )
        )
        if target.os_type == OSType.WINDOWS:
            return _mark_executor_receipt_failure(result)
        return result

    if route.transport != TargetTransport.NATS_SSH:
        raise RuntimeError(f"不支持的目标执行链路: {route.transport}")

    password = _decrypt_password(target.ssh_password)
    private_key = _read_ssh_key(target)
    passphrase = _decrypt_password(target.ssh_key_passphrase)
    return _normalize_result(
        executor.execute_ssh_stream(
            command,
            host=target.ip,
            username=target.ssh_user,
            password=password,
            private_key=private_key,
            passphrase=passphrase,
            port=target.ssh_port,
            timeout=timeout,
            execution_id=execution_id,
            stream_log_topic=stream_log_topic,
        )
    )


def _reboot_command(os_type: str) -> str:
    if os_type == OSType.WINDOWS:
        return "shutdown /r /t 0 /f"
    return "nohup shutdown -r +0 >/dev/null 2>&1 &"


_PKG_NAME_RE = re.compile(r"^[a-zA-Z0-9.+_-]+$")


WINDOWS_INSTALL_POLL_SECONDS = 5
WINDOWS_INSTALL_COMMAND_TIMEOUT = 60
_WINDOWS_JOB_TOKEN_RE = re.compile(r"^[0-9]+_[0-9]+$")


def _windows_job_token(task_id: int, target_id: int) -> str:
    return f"{int(task_id)}_{int(target_id)}"


def _windows_job_paths(task_name: str, script_stem: str) -> tuple[str, str, str]:
    return (
        task_name,
        f"C:\\Windows\\Temp\\{script_stem}.ps1",
        f"C:\\Windows\\Temp\\{script_stem}.txt",
    )


def _windows_start_job_command(task_name: str, script_path: str, result_path: str, inner_script: str) -> str:
    """启动 SYSTEM 安装任务。结果文件留给平台查询，这里不删除。"""
    return (
        "$ProgressPreference='SilentlyContinue';"
        f"$sp='{script_path}';"
        f"$rp='{result_path}';"
        f"$tn='{task_name}';"
        "if(Test-Path -LiteralPath $rp){Get-Content -LiteralPath $rp -Raw; exit 0};"
        "$existing=Get-ScheduledTask -TaskName $tn -ErrorAction SilentlyContinue;"
        "if($existing -and ($existing.State -eq 'Running' -or $existing.State -eq 'Queued')){Write-Output 'InstallJobRunning=True'; exit 0};"
        f"@'\n{inner_script}\n'@ -replace '__RP__',$rp | Out-File -LiteralPath $sp -Encoding utf8 -Force;"
        "$action=New-ScheduledTaskAction -Execute 'powershell.exe' "
        "-Argument ('-NoProfile -ExecutionPolicy Bypass -File \"{0}\"' -f $sp);"
        "$trigger=New-ScheduledTaskTrigger -Once -At (Get-Date).AddHours(1);"
        "$principal=New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest;"
        "Register-ScheduledTask -TaskName $tn -Action $action -Trigger $trigger -Principal $principal -Force | Out-Null;"
        "Start-ScheduledTask -TaskName $tn;"
        "Write-Output 'InstallJobStarted=True'"
    )


def _windows_query_job_command(task_name: str, script_path: str, result_path: str) -> str:
    return (
        "$ProgressPreference='SilentlyContinue';"
        f"$sp='{script_path}';"
        f"$rp='{result_path}';"
        f"$tn='{task_name}';"
        "if(Test-Path -LiteralPath $rp){Get-Content -LiteralPath $rp -Raw; exit 0};"
        "$running=$false;"
        "$task=Get-ScheduledTask -TaskName $tn -ErrorAction SilentlyContinue;"
        "if($task -and ($task.State -eq 'Running' -or $task.State -eq 'Queued')){$running=$true};"
        "if(-not $running){"
        "$proc=@(Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | "
        "Where-Object { $_.CommandLine -like ('*' + $sp + '*') });"
        "if($proc.Count -gt 0){$running=$true}"
        "};"
        "Write-Output ('InstallJobRunning={0}' -f $running)"
    )


def _windows_cancel_job_command(task_name: str, script_path: str) -> str:
    """结束安装进程树并删除计划任务。只删任务不会停止已经在跑的安装。"""
    return (
        "$ProgressPreference='SilentlyContinue';"
        f"$sp='{script_path}';"
        f"$tn='{task_name}';"
        "$procs=@(Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | "
        "Where-Object { $_.CommandLine -like ('*' + $sp + '*') });"
        "foreach($proc in $procs){ taskkill /PID $proc.ProcessId /T /F | Out-Null };"
        "Stop-ScheduledTask -TaskName $tn -ErrorAction SilentlyContinue;"
        "Unregister-ScheduledTask -TaskName $tn -Confirm:$false -ErrorAction SilentlyContinue;"
        "Write-Output 'InstallJobCancelled=True'"
    )


def _windows_cancel_manual_jobs_command(task_id: int, target_id: int) -> str:
    token = _windows_job_token(task_id, target_id)
    prefix = f"Manual_Patch_{token}_"
    script_prefix = f"manual_patch_{token}_"
    return (
        "$ProgressPreference='SilentlyContinue';"
        f"$prefix='{prefix}';"
        f"$scriptPrefix='{script_prefix}';"
        "$procs=@(Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | "
        "Where-Object { $_.CommandLine -like ('*' + $scriptPrefix + '*') });"
        "foreach($proc in $procs){ taskkill /PID $proc.ProcessId /T /F | Out-Null };"
        "Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object { $_.TaskName -like ($prefix + '*') } | ForEach-Object {"
        "Stop-ScheduledTask -TaskName $_.TaskName -ErrorAction SilentlyContinue;"
        "Unregister-ScheduledTask -TaskName $_.TaskName -Confirm:$false -ErrorAction SilentlyContinue"
        "};"
        "Write-Output 'InstallJobCancelled=True'"
    )


def _windows_cancel_offline_scan_command() -> str:
    return (
        "$ProgressPreference='SilentlyContinue';"
        "$procs=@(Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | "
        "Where-Object { $_.CommandLine -like '*BKLiteOfflineScan_*' });"
        "foreach($proc in $procs){ taskkill /PID $proc.ProcessId /T /F | Out-Null };"
        "Get-ScheduledTask -TaskName 'BKLiteOfflineScan_*' -ErrorAction SilentlyContinue | ForEach-Object {"
        "Stop-ScheduledTask -TaskName $_.TaskName -ErrorAction SilentlyContinue;"
        "Unregister-ScheduledTask -TaskName $_.TaskName -Confirm:$false -ErrorAction SilentlyContinue"
        "};"
        "Write-Output 'OfflineScanCancelled=True'"
    )


def _manual_windows_install_command(detail, staged_path: str, job_token: str = "0_0") -> str:
    """生成手工 MSU/CAB 的 SYSTEM 静默安装启动命令。"""
    if not _WINDOWS_JOB_TOKEN_RE.match(job_token) and job_token != "0_0":
        raise RuntimeError("Windows 安装作业标识无效")
    path = staged_path.replace("'", "''")
    expected_sha256 = (detail.package_sha256 or "").lower()
    patch_id = int(detail.patch_id)
    extract_dir = f"C:\\Windows\\Temp\\manual_patch_{job_token}_{patch_id}_cab"
    if detail.package_extension == ".cab":
        expansion_limit = cab_expansion_limit_bytes(detail.package_size)
        dism_arguments = f'/Online /Add-Package /PackagePath:"{staged_path}" /Quiet /NoRestart'.replace("'", "''")
        # 部分微软更新（如 KB5001716）的 CAB 仅是单个 MSI 的传输容器，
        # 不是 DISM servicing package。只允许单 MSI 容器走 msiexec，
        # 普通 CAB 保持 DISM 路径，多 MSI 容器 fail-closed。
        launch_installer = (
            f"$extractDir='{extract_dir}';"
            "New-Item -ItemType Directory -Path $extractDir -Force | Out-Null;"
            "$msiPath=Join-Path $extractDir 'payload.msi';"
            "$expand=Start-Process -FilePath 'expand.exe' "
            '-ArgumentList (\'"{0}" -F:*.msi "{1}"\' -f $path,$msiPath) -Wait -PassThru;'
            "$msiCandidates=@(Get-ChildItem -LiteralPath $extractDir -Filter '*.msi' -File -ErrorAction SilentlyContinue);"
            "if($msiCandidates.Count -eq 1){"
            "$msi=$msiCandidates[0];"
            f"if($msi.Length -gt {expansion_limit}){{throw 'MSI container exceeds expansion limit'}};"
            "$proc=Start-Process -FilePath 'msiexec.exe' "
            "-ArgumentList ('/i \"{0}\" /qn /norestart' -f $msi.FullName) -Wait -PassThru"
            "}elseif($msiCandidates.Count -eq 0){"
            f"$proc=Start-Process -FilePath 'dism.exe' -ArgumentList '{dism_arguments}' -Wait -PassThru"
            "}else{throw 'CAB contains multiple MSI payloads'};"
        )
        cleanup_extract_dir = "Remove-Item -LiteralPath $extractDir -Recurse -Force -ErrorAction SilentlyContinue;"
    else:
        arguments = f'"{staged_path}" /quiet /norestart'.replace("'", "''")
        launch_installer = f"$proc=Start-Process -FilePath 'wusa.exe' -ArgumentList '{arguments}' -Wait -PassThru;"
        cleanup_extract_dir = ""
    install_disk_bytes = manual_install_requirement_bytes([(detail.package_size, detail.package_extension)])
    task_name, script_path, result_path = _windows_job_paths(
        f"Manual_Patch_{job_token}_{patch_id}",
        f"manual_patch_{job_token}_{patch_id}",
    )
    inner_script = (
        "$ErrorActionPreference='Stop';"
        f"$path='{path}';"
        "try{"
        f"$actual=(Get-FileHash -Algorithm SHA256 -Path $path).Hash.ToLower();"
        f"if($actual -ne '{expected_sha256}'){{throw 'SHA256 mismatch'}};"
        "$osDisk=Get-CimInstance Win32_OperatingSystem;"
        "$freeDisk=Get-CimInstance Win32_LogicalDisk -Filter (\"DeviceID='{0}'\" -f $osDisk.SystemDrive);"
        f"if(-not $freeDisk -or [int64]$freeDisk.FreeSpace -lt {install_disk_bytes})"
        f"{{throw ('disk_insufficient free={{0}} required={install_disk_bytes}' -f $freeDisk.FreeSpace)}};"
        f"{launch_installer}"
        "$code=$proc.ExitCode;"
        "$pending=(Test-Path 'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Component Based Servicing\\RebootPending') -or "
        "(Test-Path 'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\WindowsUpdate\\Auto Update\\RebootRequired');"
        "if($code -in @(0,3010,1641,2359301,2359302)){"
        "$rr=($code -in @(3010,1641,2359301)) -or (($code -eq 2359302) -and $pending);"
        "(\"InstallResult=2 RebootRequired={0}\" -f $rr) | Out-File -FilePath '__RP__' -Encoding ascii -Force"
        "}else{(\"InstallError=installer exit code {0}\" -f $code) | Out-File -FilePath '__RP__' -Encoding ascii -Force}"
        "}catch{(\"InstallError={0}\" -f $_.Exception.Message) | Out-File -FilePath '__RP__' -Encoding ascii -Force}"
        f"finally{{{cleanup_extract_dir}Remove-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue}}"
    )
    return _windows_start_job_command(task_name, script_path, result_path, inner_script)


def _install_commands(
    patches: list[Patch],
    os_type: str,
    *,
    manual_paths: Optional[dict[int, str]] = None,
    linux_manager: str = "",
    job_token: str = "0_0",
) -> list[str]:
    """根据目标主机包管理器和包名生成安装命令。

    Linux 调用方必须先识别目标机的原生包管理器，并显式传入。命令内不再
    探测或跨包生态回退，避免 Ubuntu 因额外安装 dnf 而执行错误命令。

    Windows 同步补丁与手工补丁都通过 Task Scheduler 以 SYSTEM 身份执行，
    避免 WinRM admin token 调用 WUA/WUSA 时被拒绝。
    """
    if os_type == OSType.WINDOWS:
        manual_paths = manual_paths or {}
        manual_commands: list[str] = []
        kb_list = []
        for p in patches:
            try:
                detail = p.windows_detail
                if detail.package_file:
                    staged_path = manual_paths.get(p.pk)
                    if staged_path:
                        manual_commands.append(_manual_windows_install_command(detail, staged_path, job_token))
                    continue
                kb = (detail.kb_number or "").strip()
                if kb:
                    kb_list.append(kb)
            except Exception:
                pass
        if not kb_list:
            return manual_commands or ["Write-Output no KB to install"]
        kb_filter = ",".join([f"'{kb}'" for kb in kb_list])
        task_name, script_path, result_path = _windows_job_paths(
            f"WUA_Install_{job_token}",
            f"wua_install_{job_token}",
        )

        # 内层脚本：在 SYSTEM 身份下运行 WUA 安装，结果写入 result_path
        inner_script = (
            "$ErrorActionPreference='Stop';"
            "$ProgressPreference='SilentlyContinue';"
            "try{"
            "$s=New-Object -ComObject Microsoft.Update.Session;"
            "$sr=$s.CreateUpdateSearcher();"
            '$r=$sr.Search("IsInstalled=0");'
            "$c=New-Object -ComObject Microsoft.Update.UpdateColl;"
            f"$kbs=@({kb_filter});"
            "foreach($u in $r.Updates){"
            "$matched=$false;"
            "foreach($kb in $u.KBArticleNumbers){if($kbs -contains $kb){$matched=$true;break}};"
            'if(-not $matched -and $u.Title -match "KB(\\d+)"){if($kbs -contains ("KB"+$matches[1])){$matched=$true}};'
            "if($matched){[void]$c.Add($u)}"
            "}"
            "if($c.Count -gt 0){"
            "$need=0L;"
            "foreach($u in $c){"
            "$one=[int64]$u.MaxDownloadSize;"
            "$hint=[int64]$u.RecommendedHardDiskSpace * 1MB;"
            "if($hint -gt $one){$one=$hint};"
            "$need+=$one"
            "};"
            f"$need+={windows_disk_reserve_bytes()};"
            "$osDisk=Get-CimInstance Win32_OperatingSystem;"
            "$freeDisk=Get-CimInstance Win32_LogicalDisk -Filter (\"DeviceID='{0}'\" -f $osDisk.SystemDrive);"
            "if(-not $freeDisk -or [int64]$freeDisk.FreeSpace -lt $need){"
            "\"InstallError=disk_insufficient free=$($freeDisk.FreeSpace) required=$need\" | Out-File -FilePath '__RP__' -Encoding utf8 -Force"
            "}else{"
            "$d=$s.CreateUpdateDownloader();$d.Updates=$c;$d.Download();"
            "$i=$s.CreateUpdateInstaller();$i.Updates=$c;"
            "$res=$i.Install();"
            "\"InstallResult={0} RebootRequired={1}\" -f $res.ResultCode,$res.RebootRequired | Out-File -FilePath '__RP__' -Encoding utf8 -Force"
            "}"
            "}else{"
            "\"No matching updates found\" | Out-File -FilePath '__RP__' -Encoding utf8 -Force"
            "}"
            "}catch{"
            "\"InstallError=$($_.Exception.Message)\" | Out-File -FilePath '__RP__' -Encoding utf8 -Force"
            "}"
        )

        # 启动命令只负责拉起 SYSTEM 任务。等待、取消和读结果由平台轮询完成，
        # 避免单条远程命令被 10 分钟等待或执行通道上限截断。
        wua_command = _windows_start_job_command(task_name, script_path, result_path, inner_script)
        return [wua_command, *manual_commands]

    pkg_names: list[str] = []
    for p in patches:
        try:
            patch_pkg_names = p.linux_detail.package_names()
        except Exception:
            patch_pkg_names = []
        for pkg_name in patch_pkg_names:
            if not _PKG_NAME_RE.match(pkg_name) or pkg_name in pkg_names:
                continue
            pkg_names.append(pkg_name)

    if not pkg_names:
        return ["echo no installable package mapped"]

    quoted = " ".join(shlex.quote(p) for p in pkg_names)
    if linux_manager == "apt":
        return [f"DEBIAN_FRONTEND=noninteractive apt-get install -y --no-remove -- {quoted}"]
    if linux_manager == "dnf":
        return [f"dnf install -y -- {quoted}"]
    if linux_manager == "yum":
        return [f"yum install -y -- {quoted}"]
    return []


def _windows_install_jobs(
    patches: list[Patch],
    manual_paths: Optional[dict[int, str]],
    job_token: str,
) -> list[dict[str, str]]:
    """返回 Windows 安装作业的启动、查询和取消命令。"""
    jobs: list[dict[str, str]] = []
    manual_paths = manual_paths or {}
    kb_list = []
    for patch in patches:
        try:
            detail = patch.windows_detail
            if detail.package_file:
                staged_path = manual_paths.get(patch.pk)
                if staged_path:
                    task_name, script_path, result_path = _windows_job_paths(
                        f"Manual_Patch_{job_token}_{int(detail.patch_id)}",
                        f"manual_patch_{job_token}_{int(detail.patch_id)}",
                    )
                    jobs.append(
                        {
                            "start": _manual_windows_install_command(detail, staged_path, job_token),
                            "query": _windows_query_job_command(task_name, script_path, result_path),
                            "cancel": _windows_cancel_job_command(task_name, script_path),
                        }
                    )
                continue
            kb = (detail.kb_number or "").strip()
            if kb:
                kb_list.append(kb)
        except Exception:
            pass
    if kb_list:
        start_commands = _install_commands(patches, OSType.WINDOWS, manual_paths=manual_paths, job_token=job_token)
        task_name, script_path, result_path = _windows_job_paths(
            f"WUA_Install_{job_token}",
            f"wua_install_{job_token}",
        )
        jobs.insert(
            0,
            {
                "start": start_commands[0],
                "query": _windows_query_job_command(task_name, script_path, result_path),
                "cancel": _windows_cancel_job_command(task_name, script_path),
            },
        )
    return jobs


def _windows_command_text(result: dict[str, Any]) -> str:
    stdout = str(result.get("stdout") or "")
    stderr = str(result.get("stderr") or "")
    return "\n".join(part for part in (stdout, stderr) if part)


def _windows_output_has_install_result(stdout: str) -> bool:
    text = stdout or ""
    return "InstallResult=" in text or "InstallError=" in text or "No matching updates found" in text


def _windows_cleanup_install_files_command(task_id: int, target_id: int) -> str:
    token = _windows_job_token(task_id, target_id)
    return (
        "$ProgressPreference='SilentlyContinue';"
        f"$wua='WUA_Install_{token}';"
        "Stop-ScheduledTask -TaskName $wua -ErrorAction SilentlyContinue;"
        "Unregister-ScheduledTask -TaskName $wua -Confirm:$false -ErrorAction SilentlyContinue;"
        "Get-ScheduledTask -ErrorAction SilentlyContinue | "
        f"Where-Object {{ $_.TaskName -like 'Manual_Patch_{token}_*' }} | ForEach-Object {{"
        "Stop-ScheduledTask -TaskName $_.TaskName -ErrorAction SilentlyContinue;"
        "Unregister-ScheduledTask -TaskName $_.TaskName -Confirm:$false -ErrorAction SilentlyContinue"
        "};"
        f"Remove-Item -LiteralPath 'C:\\Windows\\Temp\\wua_install_{token}.ps1',"
        f"'C:\\Windows\\Temp\\wua_install_{token}.txt' -Force -ErrorAction SilentlyContinue;"
        f"Get-ChildItem -LiteralPath 'C:\\Windows\\Temp' -Filter 'manual_patch_{token}_*' "
        "-ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue;"
        "Write-Output 'InstallJobCleaned=True'"
    )


def _windows_read_install_results_command(task_id: int, target_id: int) -> str:
    token = _windows_job_token(task_id, target_id)
    return (
        "$ProgressPreference='SilentlyContinue';"
        "$parts=@();"
        f"$wua='C:\\Windows\\Temp\\wua_install_{token}.txt';"
        "if(Test-Path -LiteralPath $wua){$parts += (Get-Content -LiteralPath $wua -Raw)};"
        f"Get-ChildItem -LiteralPath 'C:\\Windows\\Temp' -Filter 'manual_patch_{token}_*.txt' -ErrorAction SilentlyContinue | "
        "ForEach-Object { $parts += (Get-Content -LiteralPath $_.FullName -Raw) };"
        "if($parts.Count -eq 0){'InstallJobResult=Missing'}else{$parts -join \"`n\"}"
    )


def _windows_expected_install_result_count(patches: list[Patch]) -> int:
    manual_count = 0
    has_wua = False
    for patch in patches:
        try:
            detail = patch.windows_detail
        except Exception:
            continue
        if getattr(detail, "package_file", None):
            manual_count += 1
            continue
        if (detail.kb_number or "").strip():
            has_wua = True
    return manual_count + (1 if has_wua else 0)


def _windows_result_file_count(stdout: str) -> int:
    text = stdout or ""
    return len(_INSTALL_RESULT_RE.findall(text)) + text.count("InstallError=") + text.count("No matching updates found")


def _windows_result_files_outcome(stdout: str, expected_count: int = 0) -> Optional[bool]:
    text = stdout or ""
    if "InstallJobResult=Missing" in text or "InstallJobResult=Incomplete" in text or not text.strip():
        return None
    if expected_count and _windows_result_file_count(text) < expected_count:
        return None
    if "InstallError=" in text or "No matching updates found" in text:
        return False
    codes = _INSTALL_RESULT_RE.findall(text)
    if not codes:
        return None
    if all(code in ("2", "3") for code in codes):
        return True
    return False


def cancel_windows_host_jobs(task_id: int, target_id: int, *, install: bool = False, scan: bool = False) -> None:
    """尽力停止 Windows 上仍在运行的安装或离线扫描。失败不阻断后续核验。"""
    target = PatchTarget.objects.filter(pk=target_id).first()
    if target is None or target.os_type != OSType.WINDOWS:
        return
    commands: list[str] = []
    if install:
        token = _windows_job_token(task_id, target_id)
        task_name, script_path, _result_path = _windows_job_paths(
            f"WUA_Install_{token}",
            f"wua_install_{token}",
        )
        commands.append(_windows_cancel_job_command(task_name, script_path))
        commands.append(_windows_cancel_manual_jobs_command(task_id, target_id))
    if scan:
        commands.append(_windows_cancel_offline_scan_command())
    for command in commands:
        try:
            _execute_command(
                target,
                command,
                timeout=WINDOWS_INSTALL_COMMAND_TIMEOUT,
                execution_id=f"cancel:{task_id}:{target_id}",
            )
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, SoftTimeLimitExceeded):
                raise
            logger.warning(
                "event=windows_job_cancel_failed task_id=%s target_id=%s error_type=%s",
                task_id,
                target_id,
                type(exc).__name__,
            )


def _windows_wua_searcher_setup(offline_cab_path: str | None = None, catalog_sha256: str = "") -> str:
    """在线搜索用目标机当前更新服务；离线搜索只注册并使用已下发的目录。"""
    if not offline_cab_path:
        return "$s=New-Object -ComObject Microsoft.Update.Session;" "$sr=$s.CreateUpdateSearcher();"
    cab = offline_cab_path.replace("/", "\\").replace("'", "''")
    digest = catalog_sha256.lower()
    service_name = OFFLINE_CATALOG_SERVICE_NAME.replace("'", "''")
    return (
        "$s=New-Object -ComObject Microsoft.Update.Session;"
        "$sm=New-Object -ComObject Microsoft.Update.ServiceManager;"
        f"$cab='{cab}';"
        f"$expected='{digest}';"
        f"$serviceName='{service_name}';"
        "$svc=$null;"
        "foreach($item in @($sm.Services)){if($item.Name -eq $serviceName){$svc=$item;break}};"
        '$marker="$cab.sha256";'
        "$current='';"
        "if(Test-Path -LiteralPath $marker){$current=(Get-Content -LiteralPath $marker -Raw).Trim().ToLower()};"
        "$reuse=($null -ne $svc -and $current -eq $expected);"
        "if(-not $reuse -and $null -ne $svc){$sm.RemoveService($svc.ServiceID)|Out-Null;$svc=$null};"
        "if($null -eq $svc){"
        "$svc=$sm.AddScanPackageService($serviceName,$cab,1);"
        "Set-Content -LiteralPath $marker -Value $expected -Encoding ascii -Force"
        "};"
        "$sr=$s.CreateUpdateSearcher();"
        "$sr.ServerSelection=3;"
        "$sr.ServiceID=$svc.ServiceID;"
    )


def _windows_system_powershell(script_body: str, *, wait_seconds: int, task_prefix: str) -> str:
    """在 SYSTEM 计划任务中运行脚本。WinRM 管理员令牌不能注册离线扫描目录。"""
    if "'@" in script_body:
        raise RuntimeError("Windows 脚本不能包含 here-string 结束符")
    job_id = uuid.uuid4().hex[:12]
    script_path = f"C:\\Windows\\Temp\\{task_prefix}_{job_id}.ps1"
    result_path = f"C:\\Windows\\Temp\\{task_prefix}_{job_id}.txt"
    task_name = f"{task_prefix}_{job_id}"
    quoted_result = result_path.replace("'", "''")
    script = (
        "$ErrorActionPreference='Stop';"
        "try{"
        "$result=&{"
        f"{script_body}"
        "};"
        f"$result | Set-Content -LiteralPath '{quoted_result}' -Encoding UTF8"
        "}catch{"
        f"$_.Exception.Message | Set-Content -LiteralPath '{quoted_result}' -Encoding UTF8"
        "}"
    )
    return (
        "$ProgressPreference='SilentlyContinue';"
        f"$sp='{script_path}';"
        f"$rp='{result_path}';"
        f"$tn='{task_name}';"
        "if(Test-Path -LiteralPath $rp){Remove-Item -LiteralPath $rp -Force};"
        f"@'\n{script}\n'@ | Out-File -LiteralPath $sp -Encoding utf8 -Force;"
        "$action=New-ScheduledTaskAction -Execute 'powershell.exe' "
        "-Argument ('-NoProfile -ExecutionPolicy Bypass -File \"{0}\"' -f $sp);"
        "$trigger=New-ScheduledTaskTrigger -Once -At (Get-Date).AddHours(1);"
        "$principal=New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest;"
        "Register-ScheduledTask -TaskName $tn -Action $action -Trigger $trigger -Principal $principal -Force | Out-Null;"
        "Start-ScheduledTask -TaskName $tn;"
        f"$deadline=(Get-Date).AddSeconds({int(wait_seconds)});"
        "while(-not (Test-Path -LiteralPath $rp) -and (Get-Date) -lt $deadline){Start-Sleep -Seconds 2};"
        "if(-not (Test-Path -LiteralPath $rp)){"
        "$procs=@(Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | Where-Object { $_.CommandLine -like ('*' + $sp + '*') });"
        "foreach($proc in $procs){ taskkill /PID $proc.ProcessId /T /F | Out-Null };"
        "Stop-ScheduledTask -TaskName $tn -ErrorAction SilentlyContinue;"
        "Unregister-ScheduledTask -TaskName $tn -Confirm:$false -ErrorAction SilentlyContinue;"
        "Write-Output '离线目录扫描未完成';"
        "Remove-Item -LiteralPath $sp -Force -ErrorAction SilentlyContinue;"
        "exit 1"
        "};"
        "Unregister-ScheduledTask -TaskName $tn -Confirm:$false -ErrorAction SilentlyContinue;"
        "$text=Get-Content -LiteralPath $rp -Raw;"
        "Remove-Item -LiteralPath $sp,$rp -Force -ErrorAction SilentlyContinue;"
        "Write-Output $text;"
        "if($text -notmatch '===WUA==='){exit 1}"
    )


def _windows_assess_command(offline_cab_path: str | None = None, catalog_sha256: str = "") -> str:
    body = (
        '$ProgressPreference="SilentlyContinue";'
        "$os=Get-CimInstance Win32_OperatingSystem;"
        '$caption=([string]$os.Caption).Replace("|"," ");'
        '$arch=([string]$env:PROCESSOR_ARCHITECTURE).Replace("|"," ");'
        '"BKPATCH_HOST|WINDOWS|{0}|{1}|{2}|{3}" -f $caption,$os.Version,$os.BuildNumber,$arch;'
        "$rel=(Get-ItemProperty -Path 'HKLM:\\SOFTWARE\\Microsoft\\NET Framework Setup\\NDP\\v4\\Full' "
        "-Name Release -ErrorAction SilentlyContinue).Release;"
        "if($null -eq $rel){'BKPATCH_DOTNET|'}else{'BKPATCH_DOTNET|{0}' -f [int64]$rel};"
        f"{_windows_wua_searcher_setup(offline_cab_path, catalog_sha256)}"
        '$r=$sr.Search("IsInstalled=0");'
        '"===WUA===";'
        "foreach($u in $r.Updates){"
        "$kb=($u.KBArticleNumbers | Select-Object -First 1);"
        'if(-not $kb -and $u.Title -match "KB(\\d+)"){$kb="KB"+$matches[1]};'
        '"{0}|{1}|{2}" -f $kb,$u.MsrcSeverity,$u.Title'
        "}"
        '"===WUA_INSTALLED===";'
        '$ir=$sr.Search("IsInstalled=1");'
        "foreach($u in $ir.Updates){"
        "$kb=($u.KBArticleNumbers | Select-Object -First 1);"
        'if(-not $kb -and $u.Title -match "KB(\\d+)"){$kb="KB"+$matches[1]};'
        '"{0}|{1}|{2}" -f $kb,$u.MsrcSeverity,$u.Title'
        "}"
        '"===HOTFIX===";'
        "Get-HotFix | ForEach-Object { $_.HotFixID }"
    )
    if not offline_cab_path:
        return body
    return _windows_system_powershell(body, wait_seconds=1700, task_prefix="BKLiteOfflineScan")


def _linux_assess_package_commands(requirements: list | None = None) -> list[str]:
    package_requirements: list[tuple[int, int, str, str]] = []
    for requirement in requirements or []:
        try:
            detail = requirement.patch.linux_detail
            package_items = getattr(detail, "package_items", None)
            if callable(package_items):
                items = package_items()
            else:
                package_name = (getattr(detail, "pkg_name", "") or "").strip()
                items = (
                    [
                        {
                            "name": package_name,
                            "version": (getattr(detail, "pkg_version", "") or "").strip(),
                        }
                    ]
                    if package_name
                    else []
                )
        except Exception:  # noqa: BLE001
            items = []
        if not items:
            package_requirements.append((int(requirement.id), 0, "", ""))
            continue
        package_requirements.extend((int(requirement.id), spec_index, item["name"], item["version"]) for spec_index, item in enumerate(items))

    commands: list[str] = []
    for requirement_id, spec_index, package_name, required_version in package_requirements:
        if not package_name or not _PKG_NAME_RE.match(package_name):
            commands.append(f"printf 'BKPATCH_LINUX|{requirement_id}|{spec_index}||unknown|||invalid_package_name\\n'")
            continue
        package_q = shlex.quote(package_name)
        version_q = shlex.quote(required_version)
        commands.append(
            f"pkg={package_q}; required={version_q}; "
            'if [ -z "$required" ]; then '
            f"printf 'BKPATCH_LINUX|{requirement_id}|{spec_index}|{package_name}|unknown|||missing_required_version\\n'; "
            "elif [ \"$manager\" = 'apt' ]; then "
            "value=$(dpkg-query -W -f='${db:Status-Abbrev}|${Version}' -- \"$pkg\" 2>/dev/null); rc=$?; "
            "if [ $rc -ne 0 ]; then "
            f"printf 'BKPATCH_LINUX|{requirement_id}|{spec_index}|{package_name}|absent|||\\n'; "
            "else state=${value%%|*}; installed=${value#*|}; "
            "if [ \"$state\" != 'ii ' ]; then "
            f"printf 'BKPATCH_LINUX|{requirement_id}|{spec_index}|{package_name}|absent|%s||\\n' \"$installed\"; "
            'elif dpkg --compare-versions "$installed" ge "$required"; then '
            f"printf 'BKPATCH_LINUX|{requirement_id}|{spec_index}|{package_name}|installed|%s|0|\\n' \"$installed\"; "
            "else "
            f"printf 'BKPATCH_LINUX|{requirement_id}|{spec_index}|{package_name}|installed|%s|-1|\\n' \"$installed\"; fi; fi; "
            "elif [ \"$manager\" = 'dnf' ] || [ \"$manager\" = 'yum' ]; then "
            "installed=$(rpm -q --qf '%{EVR}' \"$pkg\" 2>/dev/null); rc=$?; "
            "if [ $rc -ne 0 ]; then "
            f"printf 'BKPATCH_LINUX|{requirement_id}|{spec_index}|{package_name}|absent|||\\n'; "
            'else comparison=$(env BKPATCH_INSTALLED="$installed" BKPATCH_REQUIRED="$required" '
            'rpm --eval \'%{lua: print(rpm.vercmp(os.getenv("BKPATCH_INSTALLED"), os.getenv("BKPATCH_REQUIRED")))}\' 2>/dev/null); compare_rc=$?; '
            "if [ $compare_rc -ne 0 ] || ! printf '%s' \"$comparison\" | grep -Eq '^-?[0-9]+$'; then "
            f"printf 'BKPATCH_LINUX|{requirement_id}|{spec_index}|{package_name}|unknown|%s||rpm_version_compare_failed\\n' \"$installed\"; "
            'elif [ "$comparison" -ge 0 ]; then '
            f"printf 'BKPATCH_LINUX|{requirement_id}|{spec_index}|{package_name}|installed|%s|0|\\n' \"$installed\"; "
            "else "
            f"printf 'BKPATCH_LINUX|{requirement_id}|{spec_index}|{package_name}|installed|%s|-1|\\n' \"$installed\"; fi; fi; "
            "else "
            f"printf 'BKPATCH_LINUX|{requirement_id}|{spec_index}|{package_name}|unknown|||unsupported_package_manager\\n'; fi"
        )
    return commands


def _build_linux_assess_command(package_commands: list[str]) -> str:
    if not package_commands:
        return "printf 'BKPATCH_COLLECTION_ERROR|no_linux_requirements\\n'"
    host_facts = linux_host_facts_command()
    return f"{host_facts}; {'; '.join(package_commands)}"


def _assess_command(os_type: str, requirements: list | None = None, offline_catalog: tuple[str, str] | None = None) -> str:
    if os_type == OSType.WINDOWS:
        if offline_catalog:
            return _windows_assess_command(offline_catalog[0], offline_catalog[1])
        return _windows_assess_command()
    return _build_linux_assess_command(_linux_assess_package_commands(requirements))


def _remote_file_sha256(target: PatchTarget, path: str, *, timeout: int) -> str:
    command = (
        "$ProgressPreference='SilentlyContinue';"
        f"$p='{path}';"
        "if(Test-Path -LiteralPath $p){(Get-FileHash -Algorithm SHA256 -LiteralPath $p).Hash.ToLower()}else{'missing'}"
    )
    result = _execute_command(target, command, timeout=min(timeout, 600), execution_id=f"offline-catalog-hash:{target.id}")
    if not _is_success(result):
        raise RuntimeError(f"离线目录校验失败: {_result_reason(result)}")
    lines = [line.strip().lower() for line in str(result.get("stdout") or "").splitlines() if line.strip()]
    return lines[-1] if lines else "missing"


def _windows_offline_catalog_for_assessment(target: PatchTarget, timeout: int) -> tuple[str, str] | None:
    """开关关闭时返回 None。开启但没有目录时失败，不回退到在线搜索。"""
    from apps.patch_mgmt.models import ScanSetting

    setting = ScanSetting.get_singleton()
    if not setting.offline_catalog_enabled:
        return None
    if not offline_catalog_is_available(setting):
        raise OfflineCatalogError("缺少离线目录")
    remote_sha = _remote_file_sha256(target, WINDOWS_OFFLINE_CATALOG_PATH, timeout=timeout)
    if remote_sha != setting.offline_catalog_sha256.lower():
        _stage_windows_file(
            target,
            file_field=setting.offline_catalog_file,
            staged_filename=WINDOWS_OFFLINE_CATALOG_NAME,
            relay_key_prefix=f"offline-catalog/{setting.pk}",
            timeout=timeout,
        )
    return WINDOWS_OFFLINE_CATALOG_PATH, setting.offline_catalog_sha256.lower()


def _assess_commands(os_type: str, requirements: list | None = None, offline_catalog: tuple[str, str] | None = None) -> list[str]:
    """生成有字节上限的评估命令，避免 shell -c 参数超过操作系统限制。"""
    if os_type == OSType.WINDOWS:
        if offline_catalog:
            return [_windows_assess_command(offline_catalog[0], offline_catalog[1])]
        return [_windows_assess_command()]

    package_commands = _linux_assess_package_commands(requirements)
    if not package_commands:
        return [_build_linux_assess_command([])]

    host_facts = linux_host_facts_command()
    command_prefix = f"{host_facts}; "
    prefix_bytes = len(command_prefix.encode("utf-8"))
    separator_bytes = len(b"; ")
    batches: list[list[str]] = []
    current_batch: list[str] = []
    current_bytes = prefix_bytes

    for package_command in package_commands:
        package_command_bytes = len(package_command.encode("utf-8"))
        next_bytes = current_bytes + package_command_bytes
        if current_batch:
            next_bytes += separator_bytes
        if current_batch and next_bytes > LINUX_ASSESS_COMMAND_MAX_BYTES:
            batches.append(current_batch)
            current_batch = []
            current_bytes = prefix_bytes
            next_bytes = current_bytes + package_command_bytes
        if next_bytes > LINUX_ASSESS_COMMAND_MAX_BYTES:
            raise ValueError("单个 Linux 评估命令超过安全字节上限")
        current_batch.append(package_command)
        current_bytes = next_bytes

    if current_batch:
        batches.append(current_batch)
    return [_build_linux_assess_command(batch) for batch in batches]


def _dry_run_command(package_manager: str, pkg_names: list[str]) -> str:
    """生成 dry-run 安装模拟命令，预览安装影响。"""
    if not pkg_names:
        return ""
    pkgs = " ".join(shlex.quote(name) for name in pkg_names if _PKG_NAME_RE.match(name))
    if not pkgs:
        return ""
    if package_manager == "apt":
        return f"LC_ALL=C apt-get -s install -- {pkgs}"
    if package_manager == "dnf":
        return f"LC_ALL=C dnf install --assumeno -- {pkgs}"
    if package_manager == "yum":
        return f"LC_ALL=C yum install --assumeno -- {pkgs}"
    return ""


def _parse_dry_run_output(stdout: str) -> dict:
    """解析 dry-run 输出，提取安装影响信息。

    支持两种格式：
    - apt-get -s install: 含 "Inst pkg (new_ver)" 行和 "N upgraded, M newly installed" 摘要
    - dnf/yum update --assumeno: 含 "Upgrading:" / "Installing:" 段落和 "Upgrade N Package" 摘要
    """
    upgrade = []
    install = []
    remove = []
    summary = ""

    lines = stdout.splitlines()

    # 优先尝试 apt 格式：Inst 行
    apt_inst_pattern = re.compile(r"^Inst\s+(\S+)\s+\[?([^\s\]]*)\]?\s*\(([^)]+)\)")
    apt_summary_pattern = re.compile(r"(\d+)\s+upgraded.*?(\d+)\s+newly installed.*?(\d+)\s+to remove")
    has_apt = False
    for line in lines:
        m = apt_inst_pattern.match(line)
        if m:
            has_apt = True
            pkg = m.group(1)
            old_ver = m.group(2).strip()
            new_ver = m.group(3).strip()
            if old_ver:
                upgrade.append(f"{pkg} ({old_ver} -> {new_ver})")
            else:
                install.append(f"{pkg} ({new_ver})")
        m2 = apt_summary_pattern.search(line)
        if m2:
            summary = line.strip()
            has_apt = True

    if has_apt:
        return {
            "upgrade": upgrade,
            "install": install,
            "remove": remove,
            "summary": summary or f"{len(upgrade)} 个升级, {len(install)} 个新安装, {len(remove)} 个移除",
            "raw_output": stdout[:2000],
        }

    # 尝试 yum/dnf 格式：段落式
    current_section = None
    yum_pkg_pattern = re.compile(r"^\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)")
    for line in lines:
        low = line.strip().lower()
        if low == "upgrading:":
            current_section = "upgrade"
            continue
        elif low == "installing:":
            current_section = "install"
            continue
        elif low == "removing:":
            current_section = "remove"
            continue
        elif low.startswith("transaction summary"):
            current_section = None
            continue

        if current_section and not line.startswith("="):
            m = yum_pkg_pattern.match(line)
            if m:
                pkg_name = m.group(1)
                version = m.group(3)
                if current_section == "upgrade":
                    upgrade.append(f"{pkg_name} ({version})")
                elif current_section == "install":
                    install.append(f"{pkg_name} ({version})")
                elif current_section == "remove":
                    remove.append(f"{pkg_name} ({version})")

        if "upgrade" in low and "package" in low:
            summary = line.strip()
        elif "install" in low and "package" in low:
            summary = line.strip()

    if upgrade or install or remove:
        if not summary:
            summary = f"{len(upgrade)} 个升级, {len(install)} 个新安装, {len(remove)} 个移除"
        return {
            "upgrade": upgrade,
            "install": install,
            "remove": remove,
            "summary": summary,
            "raw_output": stdout[:2000],
        }

    # 无法解析时返回原始输出
    return {
        "upgrade": [],
        "install": [],
        "remove": [],
        "summary": "",
        "raw_output": stdout[:2000],
    }


def _requirement_pkg_names(requirement) -> list[str]:
    pkg_names: list[str] = []
    try:
        for pkg_name in requirement.patch.linux_detail.package_names():
            if _PKG_NAME_RE.match(pkg_name) and pkg_name not in pkg_names:
                pkg_names.append(pkg_name)
    except Exception:  # noqa: BLE001
        return []
    return pkg_names


def _impact_item_pkg_name(item: str) -> str:
    return str(item).split(" ", 1)[0]


def _project_install_impact(impact: dict, pkg_names: list[str]) -> dict:
    pkg_set = set(pkg_names)
    projected = {
        "upgrade": [item for item in impact.get("upgrade", []) if _impact_item_pkg_name(item) in pkg_set],
        "install": [item for item in impact.get("install", []) if _impact_item_pkg_name(item) in pkg_set],
        "remove": [item for item in impact.get("remove", []) if _impact_item_pkg_name(item) in pkg_set],
        "summary": impact.get("summary", ""),
        "raw_output": impact.get("raw_output", ""),
    }
    if "error" in impact:
        projected["error"] = impact["error"]
    return projected


def _collect_install_impact(
    target: PatchTarget,
    missing_requirements: list,
    execution_id: str,
    package_manager: str,
    remaining_timeout: int | None = None,
) -> dict[int, dict]:
    """对缺失的补丁跑一次合并 dry-run，再按包名投影安装影响。

    Returns: {requirement_id: install_impact_dict}
    """
    if target.os_type == OSType.WINDOWS:
        return {}

    timeout = DRY_RUN_TIMEOUT_SECONDS
    if remaining_timeout is not None:
        timeout = min(DRY_RUN_TIMEOUT_SECONDS, remaining_timeout)

    impacts: dict[int, dict] = {}
    req_pkg_names: dict[int, list[str]] = {}
    batched_pkg_names: list[str] = []
    batched_reqs = []
    generate_error = {
        "raw_output": "",
        "summary": "",
        "error": patch_message(
            None,
            "error.dry_run_command_unavailable",
            "Unable to generate a native package-manager dry-run command",
        ),
    }

    for req in missing_requirements:
        pkg_names = _requirement_pkg_names(req)
        req_pkg_names[req.id] = pkg_names
        if not pkg_names:
            impacts[req.id] = dict(generate_error)
            continue
        batched_reqs.append(req)
        for pkg_name in pkg_names:
            if pkg_name not in batched_pkg_names:
                batched_pkg_names.append(pkg_name)

    if not batched_reqs:
        return impacts

    command = _dry_run_command(package_manager, batched_pkg_names)
    if not command:
        for req in batched_reqs:
            impacts[req.id] = dict(generate_error)
        return impacts

    try:
        result = _execute_command(target, command, timeout=timeout, execution_id=execution_id)
        stdout = str(result.get("stdout") or "")
        stderr = str(result.get("stderr") or "")
        impact = _parse_dry_run_output("\n".join(value for value in (stdout, stderr) if value))
        exit_code = result.get("exit_code")
        if result.get("error") or (exit_code is not None and int(exit_code) != 0 and not impact.get("summary")):
            impact["error"] = _result_reason(result)[:200]
    except Exception as exc:  # noqa: BLE001
        error_text = str(exc)
        dry_run_output = error_text.partition("| Output:")[2].lstrip() or error_text
        impact = _parse_dry_run_output(dry_run_output)
        expected_rpm_abort = (
            package_manager in {"dnf", "yum"}
            and "Dependencies resolved." in dry_run_output
            and re.search(r"(?m)^Operation aborted\.$", dry_run_output) is not None
            and bool(impact.get("summary"))
        )
        if not expected_rpm_abort:
            logger.warning(
                "dry-run 失败 target=%s requirement_count=%s: %s",
                target.id,
                len(batched_reqs),
                exc,
            )
            error_impact = {"raw_output": "", "summary": "", "error": error_text[:200]}
            for req in batched_reqs:
                impacts[req.id] = dict(error_impact)
            return impacts

    for req in batched_reqs:
        impacts[req.id] = _project_install_impact(impact, req_pkg_names[req.id])
    return impacts


def _record_host_start(host: GovernanceTaskHost, stage: str) -> bool:
    from apps.patch_mgmt.config import get_stage_timeout

    now = timezone.now()
    filters = {"pk": host.pk, "stage": host.stage}
    if host.execution_token:
        filters["execution_token"] = host.execution_token
    updated = GovernanceTaskHost.objects.filter(**filters).update(
        stage=stage,
        stage_color="processing",
        started_at=host.started_at or now,
        stage_started_at=now,
        stage_deadline_at=now + timedelta(seconds=get_stage_timeout(host.task.task_type)),
        last_heartbeat_at=now,
        updated_at=now,
    )
    host.refresh_from_db()
    return bool(updated)


def _claim_waiting_host(host: GovernanceTaskHost, stage: str) -> bool:
    """原子领取待执行主机，避免与取消操作竞态。"""
    from apps.patch_mgmt.config import get_stage_timeout

    now = timezone.now()
    execution_token = uuid.uuid4().hex
    claimed = GovernanceTaskHost.objects.filter(pk=host.pk, stage="waiting").update(
        stage=stage,
        stage_color="processing",
        started_at=now,
        stage_started_at=now,
        stage_deadline_at=now + timedelta(seconds=get_stage_timeout(host.task.task_type)),
        last_heartbeat_at=now,
        execution_token=execution_token,
        updated_at=now,
    )
    if claimed:
        host.refresh_from_db()
    return bool(claimed)


def _record_host_result(
    host: GovernanceTaskHost,
    *,
    stage: str,
    stage_color: str,
    exit_code: Optional[int] = None,
    reason: str = "",
    failed_stage: str = "",
    error_code: str = "",
    can_retry: bool = False,
) -> bool:
    filters = {"pk": host.pk, "stage": host.stage}
    if host.execution_token:
        filters["execution_token"] = host.execution_token
    updated = GovernanceTaskHost.objects.filter(**filters).update(
        stage=stage,
        stage_color=stage_color,
        exit_code=exit_code,
        reason=reason,
        failed_stage=failed_stage,
        error_code=error_code,
        can_retry=can_retry,
        updated_at=timezone.now(),
    )
    host.refresh_from_db()
    if not updated:
        logger.warning(
            "event=patch_execution_stale_result_ignored task_id=%s target_id=%s current_stage=%s",
            host.task_id,
            host.target_id,
            host.stage,
        )
    return bool(updated)


_TRUNCATED_MARK = "... [truncated] ..."
_DEFAULT_LOG_ENTRY_MAX_CHARS = 8 * 1024
_DEFAULT_LOG_TOTAL_MAX_CHARS = 64 * 1024


def _truncate_keep_ends(text: str, max_chars: int) -> str:
    """超限时保留首尾并插入 truncated 标记，保证返回长度不超过上限。"""
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    mark = _TRUNCATED_MARK
    if max_chars <= len(mark):
        return text[:max_chars]
    keep = max_chars - len(mark)
    head = keep // 2
    tail = keep - head
    clipped = f'{text[:head]}{mark}{text[-tail:] if tail else ""}'
    return clipped[:max_chars]


def _host_execution_log_limits() -> tuple[int, int]:
    from apps.patch_mgmt import config as patch_config

    entry_limit = patch_config.HOST_EXECUTION_LOG_ENTRY_MAX_CHARS
    total_limit = patch_config.HOST_EXECUTION_LOG_TOTAL_MAX_CHARS
    if entry_limit <= 0:
        entry_limit = _DEFAULT_LOG_ENTRY_MAX_CHARS
    if total_limit <= 0:
        total_limit = _DEFAULT_LOG_TOTAL_MAX_CHARS
    return entry_limit, total_limit


def _format_log_entry(command: str, result: Any) -> tuple[str, bool]:
    """把单条命令及其执行结果格式化成文本日志，超限时截断 command/stdout/stderr/error。"""
    entry_limit, _ = _host_execution_log_limits()
    ts = timezone.now().strftime("%Y-%m-%d %H:%M:%S")
    truncated = False

    def clip(value: Any, budget: int) -> str:
        nonlocal truncated
        text = "" if value is None else str(value)
        bounded = _truncate_keep_ends(text, budget)
        if bounded != text:
            truncated = True
        return bounded

    command_text = clip(command, entry_limit)
    lines = [f"[{ts}] $ {command_text}"]
    exit_line = None
    if isinstance(result, dict):
        if result.get("stdout"):
            lines.append(f'[{ts}] stdout:\n{clip(result["stdout"], entry_limit)}')
        if result.get("stderr"):
            lines.append(f'[{ts}] stderr:\n{clip(result["stderr"], entry_limit)}')
        if result.get("error"):
            lines.append(f'[{ts}] error: {clip(result["error"], entry_limit)}')
        exit_line = f'[{ts}] exit_code: {result.get("exit_code")}'
        lines.append(exit_line)
    else:
        lines.append(f"[{ts}] result:\n{clip(result, entry_limit)}")
    entry = "\n".join(lines) + "\n"
    if len(entry) <= entry_limit:
        return entry, truncated

    truncated = True
    if exit_line is None:
        return _truncate_keep_ends(entry.rstrip("\n"), entry_limit) + "\n", True

    command_line = f"[{ts}] $ {command_text}"
    body_budget = max(0, entry_limit - len(exit_line) - 2)
    rebuilt = [command_line]
    leftover = max(0, body_budget - len(command_line) - 1)
    if isinstance(result, dict) and result.get("stdout"):
        prefix = f"[{ts}] stdout:\n"
        stdout_budget = max(0, leftover - len(prefix) - 1)
        rebuilt.append(prefix + _truncate_keep_ends(str(result["stdout"]), stdout_budget))
    body = "\n".join(rebuilt)
    if len(body) > body_budget:
        body = _truncate_keep_ends(body, body_budget)
    return f"{body}\n{exit_line}\n", True


def _append_host_log(host: GovernanceTaskHost, command: str, result: Any) -> None:
    """追加命令执行日志到 GovernanceTaskHost.log，遵守单条和总额上限。"""
    entry_limit, total_limit = _host_execution_log_limits()
    entry, truncated = _format_log_entry(command, result)
    combined = f'{host.log or ""}\n{entry}'.strip()
    if len(combined) > total_limit:
        combined = _truncate_keep_ends(combined, total_limit)
        truncated = True
    host.log = combined
    host.save(update_fields=["log", "updated_at"])
    if truncated:
        logger.warning(
            "event=patch_host_execution_log_truncated task_id=%s target_id=%s entry_chars=%s total_chars=%s entry_limit=%s total_limit=%s",
            host.task_id,
            host.target_id,
            len(entry),
            len(combined),
            entry_limit,
            total_limit,
        )


def _is_assess_success(result: dict[str, Any]) -> bool:
    """判断 assess 命令是否成功。

    yum/dnf check-update 在有可用更新时返回 100，这属于正常结果而非失败；
    apt-get -s upgrade 成功返回 0。因此 exit_code 为 0 或 100 均视为成功，
    前提是没有执行器层面的 error。
    """
    if not isinstance(result, dict):
        return False
    if result.get("error"):
        return False
    code = result.get("exit_code")
    if code is not None and int(code) not in (0, 100):
        return False
    return True


def _merge_assess_results(results: list[dict[str, Any]]) -> dict[str, Any]:
    """合并多批评估输出，供后续解析器一次性计算合规结果。"""
    merged = dict(results[-1])
    merged["stdout"] = "\n".join(str(result.get("stdout") or "") for result in results if result.get("stdout"))
    merged["stderr"] = "\n".join(str(result.get("stderr") or "") for result in results if result.get("stderr"))
    merged["exit_code"] = 0
    merged.pop("error", None)
    return merged


def _execute_assessment_commands(
    target: PatchTarget,
    requirements: list,
    *,
    timeout: int,
    execution_id: str,
    host: GovernanceTaskHost | None = None,
) -> dict[str, Any]:
    """分批执行评估命令；任一批失败即停止，全部成功后合并输出。"""
    try:
        offline_catalog = _windows_offline_catalog_for_assessment(target, timeout) if target.os_type == OSType.WINDOWS else None
        commands = _assess_commands(target.os_type, requirements, offline_catalog)
    except Exception as exc:  # noqa: BLE001
        if host is not None:
            _append_host_log(
                host,
                "<generate assess commands>",
                {"error": str(exc), "exit_code": None},
            )
        raise

    results: list[dict[str, Any]] = []
    deadline = time.monotonic() + timeout
    for command in commands:
        command_timeout = timeout
        if len(commands) > 1:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                exc = TimeoutError("评估命令分批执行超时")
                if host is not None:
                    _append_host_log(host, command, {"error": str(exc), "exit_code": None})
                raise exc
            command_timeout = max(1, int(remaining))
        try:
            result = _execute_command(
                target,
                command,
                timeout=command_timeout,
                execution_id=execution_id,
            )
        except Exception as exc:  # noqa: BLE001
            if host is not None:
                _append_host_log(host, command, {"error": str(exc), "exit_code": None})
            raise
        if host is not None:
            _append_host_log(host, command, result)
        if not _is_assess_success(result):
            return result
        results.append(result)

    return _merge_assess_results(results)


def _persist_verification_snapshot(
    task: GovernanceTask | None,
    target: PatchTarget,
    *,
    evaluated_at,
    requirements=None,
    assessments=None,
    failure_reason: str = "",
) -> None:
    """把 verify 的主机-补丁结果冻结在当次任务。"""
    if task is None or task.task_type != GovernanceTaskType.VERIFY:
        return
    items = [item for item in (task.risk_snapshot or []) if int(item.get("host_id") or 0) == target.id]
    if not items:
        return
    assessment_by_patch = {}
    if requirements is not None and assessments is not None:
        for requirement in requirements:
            assessment = assessments.get(requirement.id)
            if assessment is not None:
                assessment_by_patch[int(requirement.patch_id)] = assessment

    entries = []
    for item in items:
        patch_id = int(item.get("patch_id") or 0)
        assessment = assessment_by_patch.get(patch_id)
        if failure_reason or assessment is None:
            entries.append(
                {
                    "risk_item_id": str(item.get("id") or ""),
                    "host_id": target.id,
                    "patch_id": patch_id,
                    "status": "failed",
                    "satisfied": None,
                    "reason": failure_reason or "未获取到该补丁的验证结果",
                    "evidence": {},
                    "evaluated_at": evaluated_at.isoformat(),
                }
            )
            continue
        entries.append(
            {
                "risk_item_id": str(item.get("id") or ""),
                "host_id": target.id,
                "patch_id": patch_id,
                "status": "completed",
                "satisfied": bool(assessment.satisfied),
                "assessment_status": assessment.status,
                "reason": assessment.reason or "",
                "evidence": dict(assessment.evidence or {}),
                "evaluated_at": evaluated_at.isoformat(),
            }
        )

    # 同一 verify 任务的多台主机可并行回写，必须加锁合并，避免 JSON 覆盖。
    with transaction.atomic():
        locked = GovernanceTask.objects.select_for_update().get(pk=task.pk)
        item_ids = {entry["risk_item_id"] for entry in entries}
        merged = [entry for entry in (locked.result_snapshot or []) if str(entry.get("risk_item_id") or "") not in item_ids]
        merged.extend(entries)
        locked.result_snapshot = merged
        locked.save(update_fields=["result_snapshot", "updated_at"])
    task.result_snapshot = merged


def _update_binding_after_assess(  # noqa: C901
    target: PatchTarget,
    success: bool,
    result: dict[str, Any],
    execution_id: str = "",
) -> None:
    """评估完成后把结果写回 HostBaselineBinding 与 HostComplianceSnapshot。"""
    binding = getattr(target, "baseline_binding", None)
    try:
        task_id = int(str(execution_id).split(":", 1)[0])
    except (TypeError, ValueError):
        task_id = 0
    task = GovernanceTask.objects.filter(pk=task_id).first() if task_id else None
    now = timezone.now()
    if binding is None:
        _persist_verification_snapshot(
            task,
            target,
            evaluated_at=now,
            failure_reason="主机未绑定基线，无法验证",
        )
        return
    if task and task.status == GovernanceTaskStatus.CANCELLED:
        logger.info("忽略已取消评估结果 task=%s target=%s", task.id, target.id)
        return
    if task and task.task_type == GovernanceTaskType.ASSESS and task.risk_snapshot:
        snapshot = task.risk_snapshot[0]
        expected_baseline_id = int(snapshot.get("baseline_id") or 0)
        expected_signature = str(snapshot.get("requirements_signature") or "")
        expected_bindings_signature = str(snapshot.get("bindings_signature") or "")
        binding.refresh_from_db(fields=["baseline_id"])
        current_requirements = binding.baseline.requirements.order_by("id").values_list("id", "patch_id", "updated_at")
        current_signature = "|".join(
            f"{requirement_id}:{patch_id}:{updated_at.isoformat()}" for requirement_id, patch_id, updated_at in current_requirements
        )
        current_bindings_signature = "|".join(
            f"{binding_id}:{target_id}" for binding_id, target_id in binding.baseline.host_bindings.order_by("id").values_list("id", "target_id")
        )
        if (
            binding.baseline_id != expected_baseline_id
            or (expected_signature and current_signature != expected_signature)
            or (expected_bindings_signature and current_bindings_signature != expected_bindings_signature)
        ):
            logger.info(
                "忽略已失效评估结果 task=%s target=%s baseline=%s",
                task.id,
                target.id,
                expected_baseline_id,
            )
            return
    binding.last_evaluated_at = now

    if not success:
        _persist_verification_snapshot(
            task,
            target,
            evaluated_at=now,
            failure_reason=_result_reason(result) or "验证命令执行失败",
        )
        if task and task.task_type == GovernanceTaskType.VERIFY:
            # 验证本身失败时保留上一次合规事实，风险状态由 verify
            # 执行结果标记为治理失败，避免风险项因 binding=failed 消失。
            return
        binding.compliance_status = ComplianceStatus.FAILED
        binding.missing_count = 0
        binding.save(update_fields=["compliance_status", "missing_count", "last_evaluated_at", "updated_at"])
        return

    stdout = result.get("stdout") or "" if isinstance(result, dict) else str(result)
    if target.os_type == OSType.LINUX:
        host_error = linux_assessment_host_error(stdout)
        if host_error:
            _persist_verification_snapshot(
                task,
                target,
                evaluated_at=now,
                failure_reason=host_error,
            )
            if task and task.task_type == GovernanceTaskType.VERIFY:
                return
            binding.compliance_status = ComplianceStatus.FAILED
            binding.missing_count = 0
            binding.save(update_fields=["compliance_status", "missing_count", "last_evaluated_at", "updated_at"])
            return
    try:
        requirements = list(
            binding.baseline.requirements.select_related("patch__linux_detail", "patch__windows_detail").prefetch_related("patch__sources")
        )
        assessments = assess_requirements(target.os_type, stdout, requirements)
    except Exception as exc:  # noqa: BLE001
        logger.exception("解析目标 %s 评估输出失败: %s", target.id, exc)
        _persist_verification_snapshot(
            task,
            target,
            evaluated_at=now,
            failure_reason=f"验证结果解析失败: {exc}",
        )
        if task and task.task_type == GovernanceTaskType.VERIFY:
            return
        binding.compliance_status = ComplianceStatus.FAILED
        binding.missing_count = 0
        binding.save(update_fields=["compliance_status", "missing_count", "last_evaluated_at", "updated_at"])
        return

    HostComplianceSnapshot.objects.filter(binding=binding).delete()
    snapshots = []
    missing_count = 0
    unknown_count = 0
    not_applicable_count = 0
    satisfied_count = 0
    missing_reqs = []
    for req in requirements:
        assessment = assessments.get(req.id)
        if assessment is None:
            continue
        if assessment.status == RequirementAssessmentStatus.MISSING:
            missing_count += 1
            missing_reqs.append(req)
        elif assessment.status == RequirementAssessmentStatus.UNKNOWN:
            unknown_count += 1
        elif assessment.status == RequirementAssessmentStatus.NOT_APPLICABLE:
            not_applicable_count += 1
        elif assessment.status == RequirementAssessmentStatus.SATISFIED:
            satisfied_count += 1

    # 对缺失补丁跑 dry-run，收集安装影响
    install_impacts = {}
    if missing_reqs and success:
        try:
            install_impacts = _collect_install_impact(
                target,
                missing_reqs,
                execution_id,
                parse_linux_host_facts(stdout).package_manager,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("收集安装影响失败 target=%s: %s", target.id, exc)

    for req in requirements:
        assessment = assessments.get(req.id)
        if assessment is None:
            continue
        evidence = dict(assessment.evidence) if assessment.evidence else {}
        if req.id in install_impacts:
            evidence["install_impact"] = install_impacts[req.id]
        snapshots.append(
            HostComplianceSnapshot(
                binding=binding,
                requirement=req,
                satisfied=assessment.satisfied,
                status=assessment.status,
                evidence=evidence,
                reason=assessment.reason,
                evaluated_at=now,
            )
        )
    HostComplianceSnapshot.objects.bulk_create(snapshots)
    _persist_verification_snapshot(
        task,
        target,
        evaluated_at=now,
        requirements=requirements,
        assessments=assessments,
    )

    binding.missing_count = missing_count
    if missing_count:
        binding.compliance_status = ComplianceStatus.NON_COMPLIANT
    elif unknown_count:
        binding.compliance_status = ComplianceStatus.UNKNOWN
    elif satisfied_count:
        binding.compliance_status = ComplianceStatus.COMPLIANT
    elif not_applicable_count:
        binding.compliance_status = ComplianceStatus.NOT_APPLICABLE
    else:
        binding.compliance_status = ComplianceStatus.UNKNOWN
    binding.save(update_fields=["compliance_status", "missing_count", "last_evaluated_at", "updated_at"])
    from apps.patch_mgmt.services.requirement_decision import apply_binding_decision_overlay

    apply_binding_decision_overlay(binding)


def _is_success(result: dict[str, Any]) -> bool:
    """粗略判断执行器返回是否成功。"""
    if not isinstance(result, dict):
        return False
    if result.get("error"):
        return False
    code = result.get("exit_code")
    if code is not None and int(code) != 0:
        return False
    return True


def _rewrite_verify_success_reason(host: GovernanceTaskHost, target: PatchTarget, execution_id: str) -> None:
    """验证成功后把主机原因改成评估结论，扫描原文留在日志。"""
    try:
        task_id = int(str(execution_id).split(":", 1)[0])
    except (TypeError, ValueError):
        return
    task = GovernanceTask.objects.filter(pk=task_id, task_type=GovernanceTaskType.VERIFY).first()
    if task is None:
        return
    reasons = []
    seen = set()
    for entry in task.result_snapshot or []:
        if int(entry.get("host_id") or 0) != target.id:
            continue
        text = str(entry.get("reason") or "").strip()
        if text and text not in seen:
            seen.add(text)
            reasons.append(text)
    if not reasons:
        return
    reason = "；".join(reasons)
    if host.reason == reason:
        return
    GovernanceTaskHost.objects.filter(pk=host.pk, stage="completed").update(reason=reason, updated_at=timezone.now())
    host.reason = reason


def _result_reason(result: dict[str, Any]) -> str:
    if not isinstance(result, dict):
        return str(result)[:512]
    if result.get("error"):
        return str(result["error"])[:512]
    stderr = result.get("stderr") or ""
    stdout = result.get("stdout") or ""
    return (stderr or stdout or str(result))[:512]


def _is_timeout_value(value: Any) -> bool:
    text = str(value or "").lower()
    return any(hint in text for hint in ("timed out", "timeout", "time limit exceeded"))


def _is_timeout_result(result: Any) -> bool:
    if not isinstance(result, dict):
        return False
    return any(_is_timeout_value(result.get(key)) for key in ("error", "stderr", "stdout"))


_INSTALL_RESULT_RE = re.compile(r"InstallResult=(\d)")
_REBOOT_REQUIRED_RE = re.compile(r"RebootRequired=(True|False)")
_LINUX_REBOOT_REQUIRED_RE = re.compile(r"RebootRequired=(True|False|Unknown)")
_REBOOT_METHOD_RE = re.compile(r"RebootMethod=([^\r\n]+)")
_REBOOT_DETAIL_RE = re.compile(r"RebootDetail=([^\r\n]+)")

_INSTALL_RESULT_MESSAGES = {
    "0": "安装未启动",
    "1": "安装进行中（未完成）",
    "4": "WUA 安装失败",
    "5": "WUA 安装已中止",
}
_INSTALLER_EXIT_MESSAGES = {
    5: "安装程序拒绝访问，请确认目标主机以管理员权限执行",
    87: "安装程序参数无效",
    1602: "安装已被取消",
    1603: "安装过程中发生致命错误",
    1618: "另一项安装正在进行，请稍后重试",
    1619: "无法打开安装包",
    1620: "安装包无效或已损坏",
    1633: "该安装包不支持当前系统或架构",
    1638: "已安装同一产品的另一版本",
    1642: "安装程序找不到要升级的补丁",
    3010: "安装完成，需要重启",
    2147942405: "安装程序拒绝访问，请确认目标主机以管理员权限执行",
    2147944003: "安装过程中发生致命错误",
    2148468770: "组件存储安装失败，请检查磁盘空间和系统文件后重试",
    2149842967: "该补丁不适用于这台主机",
    2149842978: "Windows Update 未能安装该补丁",
    2359303: "该补丁已安装或不适用于这台主机",
}


def _normalize_installer_exit_code(code: int) -> int:
    return code + 2**32 if code < 0 else code


def describe_windows_install_error(message: str) -> str:
    text = str(message or "").strip()
    match = re.search(r"installer exit code (-?\d+)", text)
    if not match:
        return text
    raw_code = int(match.group(1))
    mapped = _INSTALLER_EXIT_MESSAGES.get(raw_code) or _INSTALLER_EXIT_MESSAGES.get(_normalize_installer_exit_code(raw_code))
    hex_code = f"0x{_normalize_installer_exit_code(raw_code):08X}"
    if mapped:
        return f"{mapped}（错误码 {raw_code} / {hex_code}）"
    return f"安装程序失败（错误码 {raw_code} / {hex_code}）"


CONTAINER_REBOOT_SKIPPED_REASON = "安装完成；当前目标为容器节点，已跳过主机重启。" "如需重新加载运行进程，请通过容器平台重启或重新部署"


def _parse_windows_install_result(result: dict[str, Any]) -> tuple[bool, str, Optional[bool]]:
    """解析 Windows WUA 安装命令输出。

    返回 (是否成功, 原因, 是否需要重启)。
    仅当 InstallResult 为 2 或 3 时认为安装成功；其它码值、空值、
    stderr 异常或无法识别的输出均视为失败。
    """
    if not isinstance(result, dict):
        return False, str(result)[:512], False

    stdout = str(result.get("stdout") or "")
    stderr = str(result.get("stderr") or "")
    combined_output = "\n".join(part for part in (stdout, stderr) if part)

    if "No matching updates found" in combined_output:
        return False, "未在 Windows Update 中找到该补丁。目录外补丁请先在补丁库上传 MSU 或 CAB，再重新安装", False

    install_error_match = re.search(r"InstallError=(.+)", combined_output)
    if install_error_match:
        detail = describe_windows_install_error(install_error_match.group(1)[:256])
        return False, f"WUA 安装异常：{detail}", False

    # Ansible 可能在外层 rc 非零时把 PowerShell 输出放入 stderr；
    # 只要有明确的 InstallResult 协议，就以该协议为准。
    match = _INSTALL_RESULT_RE.search(combined_output)
    if match:
        code = match.group(1)
        if code in ("2", "3"):
            reboot_match = _REBOOT_REQUIRED_RE.search(combined_output)
            reboot_required = None if reboot_match is None else reboot_match.group(1) == "True"
            reason = "安装成功完成" if code == "2" else "安装完成（含非关键错误）"
            return True, reason, reboot_required
        reason = _INSTALL_RESULT_MESSAGES.get(code, f"WUA 返回未知结果码 {code}")
        return False, reason, False

    # stdout 没有明确 InstallResult，回退到 stderr 检查
    if "Access is denied" in stderr:
        return False, f"权限不足：{stderr[:256]}", False

    if stderr.strip():
        return False, f"安装异常：{stderr[:256]}", False

    return False, f"WUA 输出异常，无法解析 InstallResult：{stdout[:256]}", False


def _linux_reboot_check_command(package_manager: str) -> str:
    """生成 Linux 安装后重启需求探测命令。

    输出统一的 RebootRequired/RebootMethod/RebootDetail 三行协议，并始终以
    退出码 0 返回，避免把“需要重启”(needs-restarting rc=1)误判为执行失败。
    """
    if package_manager == "dnf":
        return (
            "if ! dnf -q needs-restarting --help >/dev/null 2>&1; then "
            'printf "RebootRequired=Unknown\\nRebootMethod=dnf\\nRebootDetail=needs-restarting unavailable\\n"; '
            'else out="$(dnf -q needs-restarting -r 2>&1)"; rc=$?; '
            'printf "%s\\n" "$out"; '
            'if [ "$rc" -eq 0 ]; then printf "RebootRequired=False\\nRebootMethod=dnf\\n"; '
            'elif [ "$rc" -eq 1 ]; then printf "RebootRequired=True\\nRebootMethod=dnf\\n"; '
            'else printf "RebootRequired=Unknown\\nRebootMethod=dnf\\nRebootDetail=exit code %s\\n" "$rc"; fi; fi; '
            "exit 0"
        )
    if package_manager == "yum":
        return (
            "if command -v needs-restarting >/dev/null 2>&1; then "
            'out="$(needs-restarting -r 2>&1)"; rc=$?; '
            "elif yum -q needs-restarting --help >/dev/null 2>&1; then "
            'out="$(yum -q needs-restarting -r 2>&1)"; rc=$?; '
            'else printf "RebootRequired=Unknown\\nRebootMethod=yum\\nRebootDetail=needs-restarting unavailable\\n"; exit 0; fi; '
            'printf "%s\\n" "$out"; '
            'if [ "$rc" -eq 0 ]; then printf "RebootRequired=False\\nRebootMethod=yum\\n"; '
            'elif [ "$rc" -eq 1 ]; then printf "RebootRequired=True\\nRebootMethod=yum\\n"; '
            'else printf "RebootRequired=Unknown\\nRebootMethod=yum\\nRebootDetail=exit code %s\\n" "$rc"; fi; '
            "exit 0"
        )
    if package_manager == "apt":
        return (
            "if [ -e /run/reboot-required ] || [ -e /var/run/reboot-required ]; then "
            'printf "RebootRequired=True\\nRebootMethod=apt\\n"; '
            "elif [ -x /usr/share/update-notifier/notify-reboot-required ]; then "
            'printf "RebootRequired=False\\nRebootMethod=apt\\n"; '
            'else printf "RebootRequired=Unknown\\nRebootMethod=apt\\nRebootDetail=update-notifier unavailable\\n"; fi; '
            "exit 0"
        )
    return 'printf "RebootRequired=Unknown\\nRebootMethod=unknown\\n' 'RebootDetail=unsupported package manager\\n"; exit 0'


def _windows_reboot_check_command() -> str:
    """生成 Windows 只读重启需求探测命令。"""
    return (
        "$p=$false;"
        'if(Test-Path "HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Component Based Servicing\\RebootPending"){$p=$true};'
        'if(Test-Path "HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\WindowsUpdate\\Auto Update\\RebootRequired"){$p=$true};'
        '$s=Get-ItemProperty "HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Session Manager" '
        "-Name PendingFileRenameOperations -ErrorAction SilentlyContinue;"
        "if($null -ne $s){$p=$true};"
        '"RebootRequired={0}`nRebootMethod=windows" -f $p'
    )


def _install_activity_command(os_type: str, task_id: Optional[int] = None, target_id: Optional[int] = None) -> str:
    """返回仅查询安装进程状态的只读命令。"""
    if os_type == OSType.WINDOWS:
        if task_id is not None and target_id is not None:
            token = _windows_job_token(task_id, target_id)
            return (
                "$ProgressPreference='SilentlyContinue';"
                "$running=$false;"
                "$tasks=@(Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object {"
                f"$_.TaskName -eq 'WUA_Install_{token}' -or $_.TaskName -like 'Manual_Patch_{token}_*'"
                "});"
                "if(@($tasks | Where-Object { $_.State -eq 'Running' -or $_.State -eq 'Queued' }).Count -gt 0)"
                "{$running=$true};"
                "if(-not $running){"
                "$procs=@(Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | "
                f"Where-Object {{ $_.CommandLine -like '*wua_install_{token}*' -or $_.CommandLine -like '*manual_patch_{token}_*' }});"
                "if($procs.Count -gt 0){$running=$true}"
                "};"
                '"InstallProcessRunning={0}" -f $running'
            )
        return (
            '$running=Get-ScheduledTask -TaskName "WUA_Install_*" -ErrorAction SilentlyContinue '
            '| Where-Object {$_.State -eq "Running"};'
            '"InstallProcessRunning={0}" -f [bool]$running'
        )
    return (
        "if pgrep -x dnf >/dev/null || pgrep -x yum >/dev/null || "
        "pgrep -x apt-get >/dev/null || pgrep -x dpkg >/dev/null || "
        "pgrep -x rpm >/dev/null; then echo InstallProcessRunning=True; "
        "else echo InstallProcessRunning=False; fi"
    )


def _parse_install_activity(result: dict[str, Any]) -> Optional[bool]:
    if not _is_success(result):
        return None
    match = re.search(r"InstallProcessRunning=(True|False)", str(result.get("stdout") or ""))
    return None if match is None else match.group(1) == "True"


def _boot_marker_command(os_type: str) -> str:
    if os_type == OSType.WINDOWS:
        return '(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToUniversalTime().ToString("o")'
    return "cat /proc/sys/kernel/random/boot_id"


def _probe_boot_marker(
    target: PatchTarget,
    execution_id: str,
    timeout: int = 30,
) -> tuple[str, str]:
    """读取启动标识，并区分执行链路不可用与标识读不到。"""
    command = _boot_marker_command(target.os_type)
    try:
        result = _execute_command(
            target,
            command,
            timeout=timeout,
            execution_id=execution_id,
        )
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, SoftTimeLimitExceeded):
            raise
        logger.warning("读取启动标识失败 target=%s: %s", target.id, exc)
        return "", "unreachable"
    if not isinstance(result, dict) or result.get("unreachable"):
        return "", "unreachable"
    stdout = str(result.get("stdout") or "").strip()
    exit_code = result.get("exit_code")
    command_failed = exit_code is not None and int(exit_code) != 0
    if result.get("error") and not stdout and not command_failed:
        return "", "unreachable"
    if not _is_success(result):
        return "", "marker_unreadable"
    lines = str(result.get("stdout") or "").strip().splitlines()
    marker = lines[0][:128] if lines else ""
    if not marker:
        return "", "marker_unreadable"
    return marker, "ok"


def _read_boot_marker(
    target: PatchTarget,
    execution_id: str,
    timeout: int = 30,
) -> str:
    """读取目标机当前启动标识；失败返回空串，不执行任何写操作。"""
    marker, _status = _probe_boot_marker(target, execution_id=execution_id, timeout=timeout)
    return marker


def _store_host_boot_marker(host: GovernanceTaskHost, execution_id: str, attempts: int = 1, mark_missing: bool = False) -> None:
    """把当前启动标识写到主机记录，供之后判断是否已经重启。"""
    target = PatchTarget.objects.filter(pk=host.target_id).first()
    if target is None:
        return
    marker = _read_boot_marker(target, execution_id)
    for attempt in range(2, attempts + 1):
        if marker:
            break
        time.sleep(BOOT_MARKER_RETRY_INTERVAL_SECONDS)
        marker = _read_boot_marker(target, f"{execution_id}:{attempt}")
    if not marker:
        # 读不到标识时仍记下这次安装在等重启，避免之后评估把它当成没装过。
        if mark_missing:
            GovernanceTaskHost.objects.filter(pk=host.pk, error_code="").update(
                error_code="install_boot_marker_unavailable",
                updated_at=timezone.now(),
            )
            if not host.error_code:
                host.error_code = "install_boot_marker_unavailable"
        return
    GovernanceTaskHost.objects.filter(pk=host.pk).update(boot_marker_before=marker, updated_at=timezone.now())
    host.boot_marker_before = marker


def inspect_reboot_recovery(
    target: PatchTarget,
    host: GovernanceTaskHost,
    execution_id: str,
) -> tuple[str, str]:
    """沿真实执行链路判断重启后是否恢复，返回 (结果, 用户可见原因)。"""
    current_marker, probe_status = _probe_boot_marker(target, execution_id=execution_id)
    if probe_status == "unreachable":
        return "unreachable", "重启后执行链路不可用，继续等待主机恢复"
    if probe_status == "marker_unreadable" or not current_marker:
        return "marker_unreadable", "重启后启动标识不可用，继续等待主机恢复"
    if not host.boot_marker_before:
        return "marker_unreadable", "重启后启动标识不可用，继续等待主机恢复"
    if not boot_marker_changed(host.boot_marker_before, current_marker):
        return "marker_unchanged", "主机执行链路已恢复，但启动标识未变化，继续等待"
    return "recovered", "主机已恢复"


def _parse_linux_reboot_check_result(result: dict[str, Any]) -> tuple[Optional[bool], str]:
    """解析 Linux 重启探测协议，返回 (是否需要重启, 说明)。"""
    if not isinstance(result, dict):
        return None, str(result)[:512]
    if result.get("error") or int(result.get("exit_code") or 0) != 0:
        return None, _result_reason(result)

    stdout = str(result.get("stdout") or "")
    match = _LINUX_REBOOT_REQUIRED_RE.search(stdout)
    method_match = _REBOOT_METHOD_RE.search(stdout)
    detail_match = _REBOOT_DETAIL_RE.search(stdout)
    method = method_match.group(1).strip() if method_match else "unknown"
    detail = detail_match.group(1).strip() if detail_match else ""
    if not match:
        return None, f"{method} 重启探测输出无法解析：{stdout[:256]}"

    value = match.group(1)
    reason = f"{method}: {detail}" if detail else method
    if value == "True":
        return True, reason
    if value == "False":
        return False, reason
    return None, reason


def _execute_reboot(target: PatchTarget, host: GovernanceTaskHost, execution_id: str, timeout: int) -> None:
    if is_container_target(target):
        _record_host_result(
            host,
            stage="failed",
            stage_color="error",
            reason="当前目标为容器节点，不支持执行主机重启；请通过容器平台重启或重新部署",
            failed_stage="reboot",
            error_code="container_reboot_unsupported",
            can_retry=False,
        )
        return
    if not _record_host_start(host, "rebooting"):
        return
    host.boot_marker_before = _read_boot_marker(target, execution_id)
    host.save(update_fields=["boot_marker_before", "updated_at"])
    if not host.boot_marker_before:
        _record_host_result(
            host,
            stage="reboot_failed",
            stage_color="error",
            reason="重启前未能读取启动标识，未下发重启命令",
            failed_stage="reboot",
            error_code="boot_marker_unavailable",
            can_retry=True,
        )
        return
    command = _reboot_command(target.os_type)
    try:
        result = _execute_command(
            target,
            command,
            timeout=timeout,
            execution_id=execution_id,
        )
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, SoftTimeLimitExceeded):
            raise
        if _is_timeout_value(exc):
            handle_host_execution_timeout(host.task_id, target.id)
            _append_host_log(host, command, {"error": str(exc), "exit_code": None})
            return
        logger.exception("任务 %s 目标 %s 重启执行异常", host.task_id, target.id)
        _record_host_result(
            host,
            stage="reboot_failed",
            stage_color="error",
            reason=f"执行器调用异常: {exc}",
            failed_stage="reboot",
            can_retry=True,
        )
        _append_host_log(host, command, {"error": str(exc), "exit_code": None})
        return

    _append_host_log(host, command, result)

    if _is_timeout_result(result):
        handle_host_execution_timeout(host.task_id, target.id)
        return

    if _is_success(result):
        _record_host_result(
            host,
            stage="pending_reboot",
            stage_color="warning",
            exit_code=result.get("exit_code") or 0,
            reason="重启命令已下发，等待主机恢复",
        )
    else:
        _record_host_result(
            host,
            stage="reboot_failed",
            stage_color="error",
            exit_code=result.get("exit_code"),
            reason=_result_reason(result),
            failed_stage="reboot",
            can_retry=True,
        )


def _manual_package_specs(patches: list[Patch]) -> list[tuple[int, str]]:
    specs = []
    for patch in patches:
        try:
            detail = patch.windows_detail
        except Exception:  # noqa: BLE001
            continue
        if getattr(detail, "package_file", None):
            specs.append((int(detail.package_size or 0), detail.package_extension or ""))
    return specs


def _stored_package_bytes(detail) -> bytes:
    from apps.patch_mgmt.config import PATCH_MGMT_MAX_PACKAGE_SIZE_MB

    limit = PATCH_MGMT_MAX_PACKAGE_SIZE_MB * 1024 * 1024
    handle = detail.package_file.open("rb")
    try:
        payload = handle.read(limit + 1)
    finally:
        handle.close()
    if len(payload) > limit:
        raise WindowsPackageIdentityError(
            "package_too_large",
            "The patch package cannot exceed {limit} MB",
            limit=PATCH_MGMT_MAX_PACKAGE_SIZE_MB,
        )
    return payload


def _windows_manual_identity_reason(patches: list[Patch]) -> str:
    """安装前重读手工包。签名或 KB 对不上时返回原因，调用方不得下发文件。"""
    for patch in patches:
        try:
            detail = patch.windows_detail
        except Exception:  # noqa: BLE001
            continue
        if not getattr(detail, "package_file", None):
            continue
        try:
            payload = _stored_package_bytes(detail)
            if package_sha256(payload) != (detail.package_sha256 or "").lower():
                changed = patch_message(
                    None,
                    "error.package_content_changed",
                    "The patch package content does not match the uploaded file",
                )
                return f"{patch.title}: {changed}"
            inspect_windows_update_package(
                payload,
                expected_kb=detail.kb_number,
                file_name=detail.package_original_name,
                declared_dotnet_version=detail.package_dotnet_version,
            )
        except WindowsPackageIdentityError as exc:
            reason = patch_message(None, f"error.{exc.code}", exc.default, **exc.params)
            return f"{patch.title}: {reason}"
        except Exception:  # noqa: BLE001
            unreadable = patch_message(None, "error.package_unreadable", "The patch package could not be read")
            return f"{patch.title}: {unreadable}"
    return ""


def _windows_manual_dotnet_reason(
    target: PatchTarget,
    patches: list[Patch],
    *,
    timeout: int,
    execution_id: str,
) -> str:
    marked = []
    for patch in patches:
        try:
            detail = patch.windows_detail
        except Exception:  # noqa: BLE001
            continue
        if getattr(detail, "package_file", None) and detail.package_dotnet_version:
            marked.append((patch, detail))
    if not marked:
        return ""
    command = windows_dotnet_release_command()
    try:
        result = _execute_command(target, command, timeout=min(timeout, 120), execution_id=execution_id)
    except Exception:  # noqa: BLE001
        result = None
    release = parse_windows_dotnet_release((result or {}).get("stdout") or "") if result and _is_success(result) else None
    for patch, detail in marked:
        status, reason = windows_dotnet_decision(detail.package_dotnet_version, release, detail.kb_number)
        if status:
            return f"{patch.title}: {reason}"
    return ""


def _fail_install_preflight(host: GovernanceTaskHost, reason: str, error_code: str) -> None:
    _record_host_result(
        host,
        stage="failed",
        stage_color="error",
        reason=reason[:1024],
        failed_stage="install_preflight",
        error_code=error_code,
        can_retry=True,
    )


def _read_windows_free_bytes(target: PatchTarget, *, timeout: int, execution_id: str) -> int | None:
    command = windows_free_space_command()
    try:
        result = _execute_command(
            target,
            command,
            timeout=min(timeout, 120),
            execution_id=execution_id,
        )
    except Exception:  # noqa: BLE001
        return None
    if not _is_success(result):
        return None
    return parse_windows_free_bytes(result.get("stdout") or "")


def _cleanup_staged_windows_packages(
    target: PatchTarget,
    paths: list[str],
    *,
    timeout: int,
    execution_id: str,
) -> None:
    if not paths:
        return
    quoted = ",".join("'" + path.replace("'", "''") + "'" for path in paths)
    command = f"Remove-Item -LiteralPath @({quoted}) -Force -ErrorAction SilentlyContinue"
    try:
        _execute_command(target, command, timeout=min(timeout, 120), execution_id=execution_id)
    except Exception:  # noqa: BLE001
        logger.warning("安装前磁盘检查未通过后清理暂存补丁失败 target=%s count=%s", target.id, len(paths))


def _linux_install_package_names(patches: list[Patch]) -> list[str]:
    pkg_names: list[str] = []
    for patch in patches:
        try:
            names = patch.linux_detail.package_names()
        except Exception:  # noqa: BLE001
            names = []
        for name in names:
            if _PKG_NAME_RE.match(name) and name not in pkg_names:
                pkg_names.append(name)
    return pkg_names


def _command_text(result: dict[str, Any]) -> str:
    return "\n".join(str(result.get(key) or "") for key in ("stdout", "stderr"))


def _run_disk_command(target: PatchTarget, command: str, *, timeout: int, execution_id: str) -> dict[str, Any] | None:
    try:
        return _execute_command(target, command, timeout=timeout, execution_id=execution_id)
    except Exception:  # noqa: BLE001
        return None


def _apt_install_sizes(
    target: PatchTarget,
    pkg_names: list[str],
    *,
    timeout: int,
    execution_id: str,
) -> tuple[int, int] | None:
    dry_command = _dry_run_command("apt", pkg_names)
    if not dry_command:
        return None
    dry_result = _run_disk_command(
        target,
        dry_command,
        timeout=min(timeout, DRY_RUN_TIMEOUT_SECONDS),
        execution_id=execution_id,
    )
    if dry_result is None:
        return None
    dry_text = _command_text(dry_result)
    if apt_simulation_is_empty(dry_text):
        return 0, 0
    quoted = " ".join(shlex.quote(name) for name in pkg_names)
    uri_result = _run_disk_command(
        target,
        f"LC_ALL=C apt-get --print-uris -qq install -- {quoted}",
        timeout=min(timeout, DRY_RUN_TIMEOUT_SECONDS),
        execution_id=execution_id,
    )
    cache_result = _run_disk_command(
        target,
        f"LC_ALL=C apt-cache show -- {quoted}",
        timeout=min(timeout, DRY_RUN_TIMEOUT_SECONDS),
        execution_id=execution_id,
    )
    if uri_result is None or cache_result is None:
        return None
    download = parse_apt_download_bytes(_command_text(uri_result))
    growth = parse_apt_installed_bytes(_command_text(cache_result))
    if download is None or growth is None:
        return None
    return download, growth


def _rpm_install_sizes(
    target: PatchTarget,
    package_manager: str,
    pkg_names: list[str],
    *,
    timeout: int,
    execution_id: str,
) -> tuple[int, int] | None:
    dry_command = _dry_run_command(package_manager, pkg_names)
    if not dry_command:
        return None
    dry_result = _run_disk_command(
        target,
        dry_command,
        timeout=min(timeout, DRY_RUN_TIMEOUT_SECONDS),
        execution_id=execution_id,
    )
    if dry_result is None:
        return None
    text = _command_text(dry_result)
    if re.search(r"nothing to do", text, re.IGNORECASE):
        return 0, 0
    return parse_install_sizes(text)


def _linux_install_disk_reason(
    target: PatchTarget,
    package_manager: str,
    pkg_names: list[str],
    *,
    timeout: int,
    execution_id: str,
) -> tuple[str, str]:
    if package_manager == "apt":
        sizes = _apt_install_sizes(target, pkg_names, timeout=timeout, execution_id=execution_id)
    else:
        sizes = _rpm_install_sizes(
            target,
            package_manager,
            pkg_names,
            timeout=timeout,
            execution_id=execution_id,
        )
    if sizes is None:
        return (
            "disk_probe_failed",
            patch_message(
                None,
                "error.disk_linux_undetermined",
                "Unable to determine the disk space required before installation",
            ),
        )
    probe_command = linux_disk_probe_command(linux_cache_path(package_manager))
    probe_result = _run_disk_command(
        target,
        probe_command,
        timeout=min(timeout, 120),
        execution_id=execution_id,
    )
    if probe_result is None or not _is_success(probe_result):
        return (
            "disk_probe_failed",
            patch_message(None, "error.disk_linux_unreadable", "Unable to read the target disk free space"),
        )
    return linux_disk_shortfall(
        parse_linux_disk_probe(probe_result.get("stdout") or ""),
        sizes[0],
        sizes[1],
    )


def _touch_install_heartbeat(host: GovernanceTaskHost) -> None:
    filters = {"pk": host.pk, "stage": "installing"}
    if host.execution_token:
        filters["execution_token"] = host.execution_token
    GovernanceTaskHost.objects.filter(**filters).update(last_heartbeat_at=timezone.now(), updated_at=timezone.now())


def _begin_windows_install_reconcile(host: GovernanceTaskHost, target: PatchTarget, reason: str) -> None:
    from apps.patch_mgmt.config import RECONCILE_TIMEOUT
    from apps.patch_mgmt.tasks import reconcile_governance_host

    cancel_windows_host_jobs(host.task_id, target.id, install=True)
    now = timezone.now()
    filters = {"pk": host.pk, "stage": "installing"}
    if host.execution_token:
        filters["execution_token"] = host.execution_token
    updated = GovernanceTaskHost.objects.filter(**filters).update(
        stage="reconciling",
        stage_color="processing",
        reason=reason,
        timeout_reason=reason,
        error_code="install_timeout_unknown",
        failed_stage="install",
        reconcile_deadline_at=now + timedelta(seconds=RECONCILE_TIMEOUT),
        can_retry=False,
        last_heartbeat_at=now,
        updated_at=now,
    )
    host.refresh_from_db()
    if updated:
        reconcile_governance_host.apply_async(args=[host.task_id, target.id])


def _poll_windows_install_job(
    target: PatchTarget,
    host: GovernanceTaskHost,
    job: dict[str, str],
    *,
    deadline: float,
    execution_id: str,
) -> tuple[Optional[dict[str, Any]], str]:
    """启动并轮询一个 Windows 安装作业。

    返回 (结果, 状态)。状态为 done / reconcile / timeout。
    """
    remaining = max(1, int(deadline - time.monotonic()))
    start_timeout = min(WINDOWS_INSTALL_COMMAND_TIMEOUT, remaining)
    try:
        result = _execute_command(
            target,
            job["start"],
            timeout=start_timeout,
            execution_id=execution_id,
        )
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, SoftTimeLimitExceeded):
            raise
        if _is_timeout_value(exc):
            return None, "timeout"
        logger.exception("任务 %s 目标 %s 安装启动异常", host.task_id, target.id)
        return {"error": str(exc), "exit_code": None}, "done"
    _append_host_log(host, job["start"], result)
    if _is_timeout_result(result):
        return None, "timeout"
    stdout = _windows_command_text(result)
    if (
        _windows_output_has_install_result(stdout)
        or result.get("error")
        or ("InstallJobStarted=True" not in stdout and "InstallJobRunning=True" not in stdout)
    ):
        return result, "done"

    while time.monotonic() < deadline:
        time.sleep(min(WINDOWS_INSTALL_POLL_SECONDS, max(deadline - time.monotonic(), 0)))
        if time.monotonic() >= deadline:
            break
        _touch_install_heartbeat(host)
        query_timeout = min(WINDOWS_INSTALL_COMMAND_TIMEOUT, max(1, int(deadline - time.monotonic())))
        try:
            result = _execute_command(
                target,
                job["query"],
                timeout=query_timeout,
                execution_id=execution_id,
            )
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, SoftTimeLimitExceeded):
                raise
            if _is_timeout_value(exc):
                return None, "timeout"
            logger.warning(
                "event=windows_install_query_failed task_id=%s target_id=%s error_type=%s",
                host.task_id,
                target.id,
                type(exc).__name__,
            )
            continue
        if _is_timeout_result(result):
            return None, "timeout"
        stdout = _windows_command_text(result)
        if _windows_output_has_install_result(stdout):
            _append_host_log(host, job["query"], result)
            return result, "done"
        if "InstallJobRunning=False" in stdout:
            _append_host_log(host, job["query"], result)
            return result, "reconcile"
    return result if isinstance(result, dict) else {}, "reconcile"


def _execute_install(  # noqa: C901
    target: PatchTarget,
    host: GovernanceTaskHost,
    patch_ids: list[int],
    execution_id: str,
    timeout: int,
) -> None:
    if not _record_host_start(host, "installing"):
        return
    patches = list(Patch.objects.filter(pk__in=patch_ids).select_related("windows_detail", "linux_detail"))
    linux_manager = ""
    if target.os_type == OSType.LINUX:
        facts_command = linux_host_facts_command()
        try:
            facts_result = _execute_command(
                target,
                facts_command,
                timeout=timeout,
                execution_id=execution_id,
            )
            _append_host_log(host, facts_command, facts_result)
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, SoftTimeLimitExceeded):
                raise
            _append_host_log(host, facts_command, {"error": str(exc), "exit_code": None})
            _record_host_result(
                host,
                stage="failed",
                stage_color="error",
                reason=f"安装前主机事实探测失败: {exc}",
                failed_stage="install_preflight",
                can_retry=True,
            )
            return
        if not _is_success(facts_result):
            _record_host_result(
                host,
                stage="failed",
                stage_color="error",
                exit_code=facts_result.get("exit_code"),
                reason=f"安装前主机事实探测失败: {_result_reason(facts_result)}",
                failed_stage="install_preflight",
                can_retry=True,
            )
            return
        linux_facts = parse_linux_host_facts(facts_result.get("stdout") or "")
        facts_error = validate_linux_host_facts(linux_facts)
        if facts_error:
            _record_host_result(
                host,
                stage="failed",
                stage_color="error",
                reason=f"安装前主机事实校验失败: {facts_error}",
                failed_stage="install_preflight",
                can_retry=True,
            )
            return

        binding = getattr(target, "baseline_binding", None)
        requirements = (
            list(
                binding.baseline.requirements.filter(patch_id__in=patch_ids).select_related("patch__linux_detail").prefetch_related("patch__sources")
            )
            if binding
            else []
        )
        specs_by_requirement = linux_requirement_specs(requirements)
        covered_patch_ids = {requirement.patch_id for requirement in requirements}
        preflight_errors = [f"补丁 {patch_id} 已不在主机当前基线中" for patch_id in patch_ids if patch_id not in covered_patch_ids]
        for requirement in requirements:
            for spec in specs_by_requirement.get(requirement.id, []):
                applicability, reason = evaluate_linux_applicability(spec, linux_facts)
                if applicability != RequirementAssessmentStatus.SATISFIED:
                    preflight_errors.append(f"{requirement.patch.title}: {reason}")
                    break
        if preflight_errors:
            _record_host_result(
                host,
                stage="failed",
                stage_color="error",
                reason=("安装前适用性复核未通过: " + "; ".join(preflight_errors))[:1024],
                failed_stage="install_preflight",
                error_code="linux_patch_not_applicable",
                can_retry=True,
            )
            return
        linux_manager = linux_facts.package_manager
        pkg_names = _linux_install_package_names(patches)
        if pkg_names:
            disk_code, disk_reason = _linux_install_disk_reason(
                target,
                linux_manager,
                pkg_names,
                timeout=timeout,
                execution_id=execution_id,
            )
            if disk_reason:
                _fail_install_preflight(host, disk_reason, disk_code)
                return

    manual_paths: dict[int, str] = {}
    staging_errors: list[str] = []
    if target.os_type == OSType.WINDOWS:
        identity_reason = _windows_manual_identity_reason(patches)
        if identity_reason:
            _fail_install_preflight(host, identity_reason, "windows_package_invalid")
            return
        dotnet_reason = _windows_manual_dotnet_reason(
            target,
            patches,
            timeout=timeout,
            execution_id=execution_id,
        )
        if dotnet_reason:
            _fail_install_preflight(host, dotnet_reason, "dotnet_not_applicable")
            return
        manual_specs = _manual_package_specs(patches)
        if manual_specs:
            free_bytes = _read_windows_free_bytes(target, timeout=timeout, execution_id=execution_id)
            disk_code, disk_reason = windows_disk_shortfall(
                free_bytes,
                manual_stage_requirement_bytes(manual_specs),
                action="stage",
            )
            if disk_reason:
                _fail_install_preflight(host, disk_reason, disk_code)
                return
        for patch in patches:
            try:
                detail = patch.windows_detail
                if detail.package_file:
                    manual_paths[patch.id] = _stage_windows_package(target, detail, timeout=timeout)
            except Exception as exc:  # noqa: BLE001
                logger.exception(
                    "任务 %s 目标 %s 手工补丁 %s 分发失败",
                    host.task_id,
                    target.id,
                    patch.id,
                )
                reason = f"{patch.title} 分发失败: {exc}"
                staging_errors.append(reason)
                _append_host_log(
                    host,
                    f"分发手工补丁 {patch.title}",
                    {"error": str(exc), "exit_code": None},
                )
        staged_specs = [
            (int(patch.windows_detail.package_size or 0), patch.windows_detail.package_extension or "")
            for patch in patches
            if patch.id in manual_paths
        ]
        if staged_specs:
            free_bytes = _read_windows_free_bytes(target, timeout=timeout, execution_id=execution_id)
            disk_code, disk_reason = windows_disk_shortfall(
                free_bytes,
                manual_install_requirement_bytes(staged_specs),
                action="install",
            )
            if disk_reason:
                _cleanup_staged_windows_packages(
                    target,
                    list(manual_paths.values()),
                    timeout=timeout,
                    execution_id=execution_id,
                )
                _fail_install_preflight(host, disk_reason, disk_code)
                return
    job_token = _windows_job_token(host.task_id, target.id) if target.os_type == OSType.WINDOWS else "0_0"
    commands = _install_commands(
        patches,
        target.os_type,
        manual_paths=manual_paths if target.os_type == OSType.WINDOWS else None,
        linux_manager=linux_manager,
        job_token=job_token,
    )
    if staging_errors and commands == ["Write-Output no KB to install"]:
        commands = []
    if (staging_errors and not commands) or (target.os_type == OSType.LINUX and not commands):
        _record_host_result(
            host,
            stage="failed",
            stage_color="error",
            reason="; ".join(staging_errors)[:1024] or "没有可安全安装的 Linux 软件包",
            failed_stage="install",
            can_retry=True,
        )
        return

    last_result = {}
    overall_reasons: list[str] = list(staging_errors)
    windows_results: list[tuple[bool, str, Optional[bool]]] = []
    execution_failed = bool(staging_errors)
    if target.os_type == OSType.WINDOWS and commands and commands != ["Write-Output no KB to install"]:
        jobs = _windows_install_jobs(patches, manual_paths, job_token)
        deadline = time.monotonic() + max(int(timeout), 1)
        for job in jobs:
            last_result, status = _poll_windows_install_job(
                target,
                host,
                job,
                deadline=deadline,
                execution_id=execution_id,
            )
            if status == "timeout":
                handle_host_execution_timeout(host.task_id, target.id)
                return
            if status == "reconcile":
                _begin_windows_install_reconcile(
                    host,
                    target,
                    "安装结果尚未返回，已停止空等并转入结果核验",
                )
                return
            if not isinstance(last_result, dict):
                last_result = {"error": str(last_result), "exit_code": None}
            if last_result.get("error") and not _windows_output_has_install_result(_windows_command_text(last_result)):
                overall_reasons.append(f"执行器异常: {last_result.get('error')}")
                execution_failed = True
                windows_results.append((False, f"执行器异常: {last_result.get('error')}", False))
                continue
            parsed_result = _parse_windows_install_result(last_result)
            windows_results.append(parsed_result)
            overall_reasons.append(parsed_result[1])
            if not parsed_result[0]:
                execution_failed = True
        try:
            cleanup = _windows_cleanup_install_files_command(host.task_id, target.id)
            _execute_command(
                target,
                cleanup,
                timeout=WINDOWS_INSTALL_COMMAND_TIMEOUT,
                execution_id=execution_id,
            )
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, SoftTimeLimitExceeded):
                raise
            logger.warning(
                "event=windows_install_cleanup_failed task_id=%s target_id=%s error_type=%s",
                host.task_id,
                target.id,
                type(exc).__name__,
            )
        commands = []
    for command in commands:
        try:
            last_result = _execute_command(
                target,
                command,
                timeout=timeout,
                execution_id=execution_id,
            )
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, SoftTimeLimitExceeded):
                raise
            if _is_timeout_value(exc):
                handle_host_execution_timeout(host.task_id, target.id)
                _append_host_log(host, command, {"error": str(exc), "exit_code": None})
                return
            logger.exception("任务 %s 目标 %s 安装执行异常", host.task_id, target.id)
            overall_reasons.append(f"执行器异常: {exc}")
            execution_failed = True
            _append_host_log(host, command, {"error": str(exc), "exit_code": None})
            continue
        _append_host_log(host, command, last_result)
        if _is_timeout_result(last_result):
            handle_host_execution_timeout(host.task_id, target.id)
            return
        overall_reasons.append(_result_reason(last_result))
        if target.os_type == OSType.WINDOWS:
            # SYSTEM 计划任务的安装结果由 stdout 协议返回；外层 WinRM
            # 可能保留非零退出码，不能先于协议结果判定失败。
            parsed_result = _parse_windows_install_result(last_result)
            windows_results.append(parsed_result)
            if not parsed_result[0]:
                execution_failed = True
            continue
        if not _is_success(last_result):
            execution_failed = True
            break

    if target.os_type == OSType.WINDOWS:
        failed_results = [item for item in windows_results if not item[0]]
        if execution_failed or failed_results or not windows_results:
            reasons = [item[1] for item in failed_results] or overall_reasons
            reason = "; ".join(reasons)[:1024] or "Windows 补丁安装失败"
            disk_failure = bool(failed_results) and all("disk_insufficient" in item[1] for item in failed_results)
            _record_host_result(
                host,
                stage="failed",
                stage_color="error",
                exit_code=last_result.get("exit_code") if isinstance(last_result, dict) else None,
                reason=reason,
                failed_stage="install_preflight" if disk_failure else "install",
                error_code="disk_insufficient" if disk_failure else "",
                can_retry=True,
            )
            return
        reboot_values = [item[2] for item in windows_results]
        reboot_required = True if True in reboot_values else (None if None in reboot_values else False)
        if is_container_target(target):
            _record_host_result(
                host,
                stage="completed",
                stage_color="success",
                exit_code=0,
                reason=CONTAINER_REBOOT_SKIPPED_REASON,
                error_code="container_reboot_skipped",
            )
            return
        _record_install_reboot_result(
            host,
            reboot_required,
            "; ".join(item[1] for item in windows_results),
            0,
        )
        return

    if _is_success(last_result):
        if target.os_type != OSType.WINDOWS:
            if is_container_target(target):
                _record_host_result(
                    host,
                    stage="completed",
                    stage_color="success",
                    exit_code=last_result.get("exit_code") or 0,
                    reason=CONTAINER_REBOOT_SKIPPED_REASON,
                    error_code="container_reboot_skipped",
                )
                return
            check_command = _linux_reboot_check_command(linux_manager)
            try:
                check_result = _execute_command(
                    target,
                    check_command,
                    timeout=min(timeout, 300),
                    execution_id=execution_id,
                )
                _append_host_log(host, check_command, check_result)
                reboot_required, check_reason = _parse_linux_reboot_check_result(check_result)
            except Exception as exc:  # noqa: BLE001
                if isinstance(exc, SoftTimeLimitExceeded):
                    raise
                logger.exception("任务 %s 目标 %s 重启需求探测异常", host.task_id, target.id)
                _append_host_log(host, check_command, {"error": str(exc), "exit_code": None})
                reboot_required, check_reason = None, f"执行器调用异常: {exc}"
            _record_install_reboot_result(
                host,
                reboot_required,
                check_reason,
                last_result.get("exit_code") or 0,
            )
    else:
        _record_host_result(
            host,
            stage="failed",
            stage_color="error",
            exit_code=last_result.get("exit_code") if isinstance(last_result, dict) else None,
            reason="; ".join(overall_reasons)[:1024],
            failed_stage="install",
            can_retry=True,
        )


def _record_install_reboot_result(
    host: GovernanceTaskHost,
    reboot_required: Optional[bool],
    check_reason: str,
    exit_code: int,
) -> None:
    """按安装后的重启探测三态回写主机阶段。"""
    if reboot_required is True:
        if _record_host_result(
            host,
            stage="pending_reboot",
            stage_color="warning",
            exit_code=exit_code,
            reason=f"安装完成，检测到需要重启（{check_reason}）",
        ):
            _store_host_boot_marker(host, f"install-marker:{host.task_id}:{host.target_id}", attempts=3, mark_missing=True)
        return
    if reboot_required is False:
        _record_host_result(
            host,
            stage="completed",
            stage_color="success",
            exit_code=exit_code,
            reason=f"安装完成，无需重启（{check_reason}）",
        )
        return
    if _record_host_result(
        host,
        stage="pending_reboot",
        stage_color="warning",
        exit_code=exit_code,
        reason=f"安装完成，但无法判断是否需要重启，已转为待重启（{check_reason}）",
        failed_stage="reboot_check",
        error_code="reboot_requirement_unknown",
    ):
        _store_host_boot_marker(host, f"install-marker:{host.task_id}:{host.target_id}", attempts=3, mark_missing=True)


def _execute_assess(target: PatchTarget, host: GovernanceTaskHost, execution_id: str, timeout: int) -> None:
    if not _record_host_start(host, "scanning"):
        return
    binding = getattr(target, "baseline_binding", None)
    requirements = list(binding.baseline.requirements.select_related("patch__linux_detail", "patch__windows_detail")) if binding else []
    try:
        result = _execute_assessment_commands(
            target,
            requirements,
            timeout=timeout,
            execution_id=execution_id,
            host=host,
        )
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, SoftTimeLimitExceeded):
            raise
        if not isinstance(exc, OfflineCatalogError):
            logger.exception("任务 %s 目标 %s 评估执行异常", host.task_id, target.id)
        reason = exc.message if isinstance(exc, OfflineCatalogError) else f"执行器调用异常: {exc}"
        written = _record_host_result(
            host,
            stage="failed",
            stage_color="error",
            reason=reason,
            failed_stage="assess",
            can_retry=True,
        )
        if written:
            _update_binding_after_assess(target, success=False, result={}, execution_id=execution_id)
        return

    host_facts_error = (
        linux_assessment_host_error(str(result.get("stdout") or "")) if target.os_type == OSType.LINUX and _is_assess_success(result) else ""
    )
    if host_facts_error:
        written = _record_host_result(
            host,
            stage="failed",
            stage_color="error",
            exit_code=result.get("exit_code") or 0,
            reason=host_facts_error,
            failed_stage="assess",
            error_code="linux_host_facts_unavailable",
            can_retry=True,
        )
        if written:
            _update_binding_after_assess(
                target,
                success=False,
                result={**result, "error": host_facts_error},
                execution_id=execution_id,
            )
    elif _is_assess_success(result):
        # 只有还在等重启的主机才需要多探测一次，用来识别平台外的重启；须先于合规汇总写入。
        awaiting_hosts = list(
            GovernanceTaskHost.objects.filter(
                target_id=target.id,
                stage="pending_reboot",
                task__task_type=GovernanceTaskType.INSTALL,
            ).filter(Q(boot_marker_before__gt="") | Q(error_code__in=("install_boot_marker_unavailable", "reboot_requirement_unknown")))
        )
        if len(load_rebooted_install_host_ids(awaiting_hosts)) < len(awaiting_hosts):
            _store_host_boot_marker(host, execution_id)
        written = _record_host_result(
            host,
            stage="completed",
            stage_color="success",
            exit_code=result.get("exit_code") or 0,
            reason=_result_reason(result),
        )
        if written:
            _update_binding_after_assess(target, success=True, result=result, execution_id=execution_id)
            _rewrite_verify_success_reason(host, target, execution_id)
    else:
        written = _record_host_result(
            host,
            stage="failed",
            stage_color="error",
            exit_code=result.get("exit_code"),
            reason=_result_reason(result),
            failed_stage="assess",
            can_retry=True,
        )
        if written:
            _update_binding_after_assess(target, success=False, result=result, execution_id=execution_id)


def reconcile_install_host(  # noqa: C901
    task: GovernanceTask,
    host: GovernanceTaskHost,
    target: PatchTarget,
) -> str:
    """只读核验安装结果，返回 installed/running/not_installed/unknown。"""
    from apps.patch_mgmt.config import get_stage_timeout

    execution_id = f"reconcile:{task.id}:{target.id}"
    binding = getattr(target, "baseline_binding", None)
    if binding is None:
        return "unknown"
    requirements = list(
        binding.baseline.requirements.filter(patch_id__in=task.patch_list or []).select_related("patch__linux_detail", "patch__windows_detail")
    )
    if not requirements:
        return "unknown"

    windows_file_outcome = None
    if target.os_type == OSType.WINDOWS:
        selected_patch_ids = [
            int(item["patch_id"]) for item in (task.risk_snapshot or []) if int(item.get("host_id") or 0) == target.id and item.get("patch_id")
        ]
        selected_patch_ids = list(dict.fromkeys(selected_patch_ids))
        expected_patch_ids = selected_patch_ids if selected_patch_ids else (task.patch_list or [])
        patches = list(Patch.objects.filter(pk__in=expected_patch_ids).select_related("windows_detail"))
        expected_count = _windows_expected_install_result_count(patches)
        result_command = _windows_read_install_results_command(task.id, target.id)
        try:
            result_file = _execute_command(
                target,
                result_command,
                timeout=WINDOWS_INSTALL_COMMAND_TIMEOUT,
                execution_id=execution_id,
            )
            _append_host_log(host, result_command, result_file)
            windows_file_outcome = _windows_result_files_outcome(
                _windows_command_text(result_file),
                expected_count=expected_count,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("安装结果文件核验失败 task=%s target=%s: %s", task.id, target.id, exc)
            windows_file_outcome = None
        if windows_file_outcome is True:
            reboot_command = _windows_reboot_check_command()
            try:
                reboot_result = _execute_command(
                    target,
                    reboot_command,
                    timeout=300,
                    execution_id=execution_id,
                )
                _append_host_log(host, reboot_command, reboot_result)
                reboot_required, reboot_reason = _parse_linux_reboot_check_result(reboot_result)
            except Exception as exc:  # noqa: BLE001
                logger.warning("安装结果核验重启判断失败 task=%s target=%s: %s", task.id, target.id, exc)
                reboot_required, reboot_reason = None, f"执行器调用异常: {exc}"
            _record_install_reboot_result(host, reboot_required, reboot_reason, 0)
            try:
                _execute_command(
                    target,
                    _windows_cleanup_install_files_command(task.id, target.id),
                    timeout=WINDOWS_INSTALL_COMMAND_TIMEOUT,
                    execution_id=execution_id,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("安装结果文件清理失败 task=%s target=%s: %s", task.id, target.id, exc)
            return "installed"

    assess_timeout = get_stage_timeout("assess") if target.os_type == OSType.WINDOWS else 300
    try:
        assess_result = _execute_assessment_commands(
            target,
            requirements,
            timeout=assess_timeout,
            execution_id=execution_id,
            host=host,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("安装结果核验评估失败 task=%s target=%s: %s", task.id, target.id, exc)
        return "unknown"

    if not _is_assess_success(assess_result):
        return "unknown"

    try:
        assessments = assess_requirements(
            target.os_type,
            str(assess_result.get("stdout") or ""),
            requirements,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("安装结果核验解析失败 task=%s target=%s: %s", task.id, target.id, exc)
        return "unknown"

    if all(assessments.get(req.id) and assessments[req.id].satisfied for req in requirements):
        reboot_command = (
            _windows_reboot_check_command()
            if target.os_type == OSType.WINDOWS
            else _linux_reboot_check_command(parse_linux_host_facts(str(assess_result.get("stdout") or "")).package_manager)
        )
        try:
            reboot_result = _execute_command(
                target,
                reboot_command,
                timeout=300,
                execution_id=execution_id,
            )
            _append_host_log(host, reboot_command, reboot_result)
            reboot_required, reboot_reason = _parse_linux_reboot_check_result(reboot_result)
        except Exception as exc:  # noqa: BLE001
            logger.warning("安装结果核验重启判断失败 task=%s target=%s: %s", task.id, target.id, exc)
            reboot_required, reboot_reason = None, f"执行器调用异常: {exc}"
        _record_install_reboot_result(host, reboot_required, reboot_reason, 0)
        if target.os_type == OSType.WINDOWS:
            try:
                _execute_command(
                    target,
                    _windows_cleanup_install_files_command(task.id, target.id),
                    timeout=WINDOWS_INSTALL_COMMAND_TIMEOUT,
                    execution_id=execution_id,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("安装结果文件清理失败 task=%s target=%s: %s", task.id, target.id, exc)
        return "installed"

    activity_command = _install_activity_command(target.os_type, task.id, target.id)
    try:
        activity_result = _execute_command(
            target,
            activity_command,
            timeout=30,
            execution_id=execution_id,
        )
        _append_host_log(host, activity_command, activity_result)
        activity = _parse_install_activity(activity_result)
    except Exception as exc:  # noqa: BLE001
        logger.warning("安装进程核验失败 task=%s target=%s: %s", task.id, target.id, exc)
        activity = None

    if activity is True:
        return "running"
    if target.os_type == OSType.WINDOWS:
        # 停掉调用脚本后，WUA 仍可能继续安装。评估尚未满足时不能立刻判未安装。
        if windows_file_outcome is False and activity is False:
            try:
                _execute_command(
                    target,
                    _windows_cleanup_install_files_command(task.id, target.id),
                    timeout=WINDOWS_INSTALL_COMMAND_TIMEOUT,
                    execution_id=execution_id,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("安装结果文件清理失败 task=%s target=%s: %s", task.id, target.id, exc)
            return "not_installed"
        return "unknown"
    if activity is False:
        return "not_installed"
    return "unknown"


def reconcile_reboot_host(
    task: GovernanceTask,
    host: GovernanceTaskHost,
    target: PatchTarget,
) -> str:
    """只读核验重启结果，绝不再次下发重启命令。"""
    status, reason = inspect_reboot_recovery(
        target,
        host,
        execution_id=f"reconcile-reboot:{task.id}:{target.id}",
    )
    if status != "recovered":
        if host.reason != reason:
            GovernanceTaskHost.objects.filter(pk=host.pk, stage="reconciling").update(reason=reason)
        if status == "unreachable":
            return "running"
        return "unknown" if status == "marker_unreadable" else "running"
    _record_host_result(
        host,
        stage="pending_reboot",
        stage_color="warning",
        reason="重启超时核验确认启动标识已变化，等待自动验证",
        can_retry=False,
    )
    return "rebooted"


def reconcile_host_result(task_id: int, target_id: int) -> None:
    """编排单台主机超时结果核验；只读探测，不重复安装或重启。"""
    from apps.patch_mgmt.config import RECONCILE_INTERVAL
    from apps.patch_mgmt.tasks import reconcile_governance_host

    try:
        task = GovernanceTask.objects.get(pk=task_id)
    except GovernanceTask.DoesNotExist:
        logger.warning("结果核验对象不存在 task=%s target=%s", task_id, target_id)
        return
    try:
        target = PatchTarget.objects.get(pk=target_id)
    except PatchTarget.DoesNotExist:
        host = GovernanceTaskHost.objects.filter(task=task, target_id=target_id, stage="reconciling").first()
        if host is not None and task.task_type == GovernanceTaskType.REBOOT:
            _record_host_result(
                host,
                stage="reboot_failed",
                stage_color="error",
                reason="重启后目标主机已不存在，无法确认恢复",
                failed_stage="reboot",
                can_retry=True,
            )
            if _finalize_task_status(task):
                _run_terminal_followups(task)
            return
        logger.warning("结果核验对象不存在 task=%s target=%s", task_id, target_id)
        return

    with transaction.atomic():
        host = (
            GovernanceTaskHost.objects.select_for_update()
            .filter(
                task=task,
                target_id=target_id,
            )
            .first()
        )
        if host is None or host.stage != "reconciling":
            return
        host.reconcile_attempts += 1
        host.last_heartbeat_at = timezone.now()
        host.save(update_fields=["reconcile_attempts", "last_heartbeat_at", "updated_at"])

    if task.task_type == GovernanceTaskType.INSTALL:
        result = reconcile_install_host(task, host, target)
    elif task.task_type == GovernanceTaskType.REBOOT:
        result = reconcile_reboot_host(task, host, target)
    else:
        result = "unknown"

    host.refresh_from_db()
    if host.stage != "reconciling":
        if _finalize_task_status(task):
            _run_terminal_followups(task)
        return

    now = timezone.now()
    if result == "not_installed":
        _record_host_result(
            host,
            stage="failed",
            stage_color="error",
            reason="超时核验确认补丁未安装，且未检测到安装进程",
            failed_stage="install",
            error_code="install_not_completed",
            can_retry=True,
        )
    elif result in {"running", "unknown"} and host.reconcile_deadline_at and now < host.reconcile_deadline_at:
        reconcile_governance_host.apply_async(
            args=[task.id, target_id],
            countdown=RECONCILE_INTERVAL,
        )
        return
    else:
        _record_host_result(
            host,
            stage="pending_confirmation",
            stage_color="warning",
            reason="结果核验窗口已结束，仍无法确认实际执行结果，请人工确认",
            failed_stage=task.task_type,
            error_code=f"{task.task_type}_result_unknown",
            # 重启结果不明按失败展示，要留重试入口；安装可能已生效，不能直接重装。
            can_retry=task.task_type == GovernanceTaskType.REBOOT,
        )

    if _finalize_task_status(task):
        _run_terminal_followups(task)


def handle_host_execution_timeout(task_id: int, target_id: int) -> None:
    """收口 Celery soft limit；有副作用阶段转核验，无副作用阶段转可重试失败。"""
    from apps.patch_mgmt.config import RECONCILE_TIMEOUT
    from apps.patch_mgmt.tasks import reconcile_governance_host

    now = timezone.now()
    with transaction.atomic():
        host = (
            GovernanceTaskHost.objects.select_for_update()
            .select_related("task")
            .filter(
                task_id=task_id,
                target_id=target_id,
            )
            .first()
        )
        if host is None or host.stage not in {"scanning", "installing", "rebooting"}:
            return
        task = host.task
        host.timeout_reason = f"{task.get_task_type_display()}任务触发执行器软超时"
        host.reason = host.timeout_reason
        host.last_heartbeat_at = now
        if task.task_type in (GovernanceTaskType.INSTALL, GovernanceTaskType.REBOOT):
            host.stage = "reconciling"
            host.stage_color = "processing"
            host.error_code = f"{task.task_type}_timeout_unknown"
            host.reconcile_deadline_at = now + timedelta(seconds=RECONCILE_TIMEOUT)
            host.can_retry = False
            should_reconcile = True
        else:
            host.stage = "failed"
            host.stage_color = "error"
            host.error_code = f"{task.task_type}_timeout"
            host.can_retry = True
            should_reconcile = False
        host.failed_stage = task.task_type
        host.save(
            update_fields=[
                "stage",
                "stage_color",
                "error_code",
                "failed_stage",
                "reason",
                "timeout_reason",
                "reconcile_deadline_at",
                "can_retry",
                "last_heartbeat_at",
                "updated_at",
            ]
        )
        timeout_task_type = task.task_type

    if timeout_task_type == GovernanceTaskType.INSTALL:
        cancel_windows_host_jobs(task_id, target_id, install=True)
    elif timeout_task_type == GovernanceTaskType.ASSESS:
        cancel_windows_host_jobs(task_id, target_id, scan=True)
    if should_reconcile:
        reconcile_governance_host.apply_async(args=[task_id, target_id])
    finalize_governance_task(task.id)


def _finalize_task_status(task: GovernanceTask) -> bool:
    """根据所有主机结果汇总任务状态，返回是否首次进入终态。"""
    failure_stages = {"failed", "reboot_failed"}

    with transaction.atomic():
        locked_task = GovernanceTask.objects.select_for_update().get(pk=task.pk)
        if locked_task.status in GovernanceTaskStatus.TERMINAL_STATES:
            task.refresh_from_db()
            return False

        success_stages = {"completed", "reboot_scheduled"}
        if locked_task.task_type != GovernanceTaskType.REBOOT:
            success_stages.add("pending_reboot")
        terminal_host_stages = success_stages | failure_stages | {"cancelled", "pending_confirmation"}

        hosts = list(locked_task.host_results.all())
        if not hosts:
            final_status = GovernanceTaskStatus.COMPLETED
        elif any(host.stage not in terminal_host_stages for host in hosts):
            locked_task.status = GovernanceTaskStatus.RUNNING
            locked_task.finished_at = None
            locked_task.save(update_fields=["status", "finished_at", "updated_at"])
            task.refresh_from_db()
            return False
        else:
            cancelled_hosts = [host for host in hosts if host.stage == "cancelled"]
            if len(cancelled_hosts) == len(hosts):
                final_status = GovernanceTaskStatus.CANCELLED
            elif cancelled_hosts:
                final_status = GovernanceTaskStatus.PARTIAL_CANCELLED
            elif all(host.stage == "completed" for host in hosts):
                final_status = GovernanceTaskStatus.COMPLETED
            elif any(host.stage in success_stages for host in hosts) and not any(host.stage in failure_stages for host in hosts):
                final_status = GovernanceTaskStatus.COMPLETED
            elif any(host.stage in success_stages for host in hosts) and any(host.stage in failure_stages for host in hosts):
                final_status = GovernanceTaskStatus.PARTIAL_SUCCESS
            else:
                final_status = GovernanceTaskStatus.FAILED

        locked_task.status = final_status
        locked_task.finished_at = timezone.now()
        locked_task.save(update_fields=["status", "finished_at", "updated_at"])

    task.refresh_from_db()
    return True


def _schedule_post_reboot_verify(reboot_task: GovernanceTask) -> None:
    """重启任务成功后，不立即创建验证任务。

    主机保持 pending_reboot 状态，由 verify_pending_reboot_hosts 定时任务
    探测主机恢复后自动创建验证任务。
    """
    pending_count = reboot_task.host_results.filter(stage="pending_reboot").count()
    if pending_count:
        logger.info(
            "[post_reboot_verify] reboot_task=%s %s 台主机等待恢复，由定时任务自动验证",
            reboot_task.id,
            pending_count,
        )


def is_chain_overdue(task: GovernanceTask, now=None) -> bool:
    """判断连续治理链路是否超期，并首次记录超期时间。"""
    if task.chain_deadline_at is None:
        return False
    current = now or timezone.now()
    if current <= task.chain_deadline_at:
        return False
    if task.overdue_at is None:
        GovernanceTask.objects.filter(pk=task.pk, overdue_at__isnull=True).update(
            overdue_at=current,
            updated_at=current,
        )
        task.overdue_at = current
    return True


def _schedule_auto_reboot(install_task: GovernanceTask) -> None:
    """install 任务开启自动重启时，为安装成功的主机创建 reboot 任务。"""
    if is_chain_overdue(install_task):
        reason = "治理链路已超过时限，未自动重启。请手动重启后再验证。"
        install_task.host_results.filter(stage="pending_reboot").exclude(
            error_code="reboot_requirement_unknown",
        ).update(
            error_code="chain_overdue",
            reason=reason,
            updated_at=timezone.now(),
        )
        logger.warning(
            "[auto_reboot] install_task=%s 治理链路已超期，不再创建新的自动重启任务",
            install_task.id,
        )
        return
    successful_target_ids = [
        h.target_id
        for h in install_task.host_results.filter(stage="pending_reboot").exclude(
            error_code="reboot_requirement_unknown",
        )
    ]
    # 这台主机已经有未结束的重启时，不再另建一次。
    successful_target_ids = [
        target_id
        for target_id in successful_target_ids
        if not GovernanceTaskHost.objects.filter(
            target_id=target_id,
            task__status__in=GovernanceTaskStatus.ACTIVE_STATES,
            task__task_type=GovernanceTaskType.REBOOT,
        )
        .exclude(stage__in=("completed", "failed", "cancelled", "reboot_failed", "pending_confirmation"))
        .exists()
    ]
    if not successful_target_ids:
        return

    reboot_task = GovernanceTask.objects.create(
        name=f"自动重启 · {len(successful_target_ids)} 台 · {timezone.now().strftime('%m-%d %H:%M')}",
        task_type=GovernanceTaskType.REBOOT,
        execution_mode="now",
        status=GovernanceTaskStatus.PENDING,
        target_list=successful_target_ids,
        patch_list=list(
            dict.fromkeys(
                int(item["patch_id"])
                for item in (install_task.risk_snapshot or [])
                if int(item.get("host_id") or 0) in successful_target_ids and item.get("patch_id")
            )
        ),
        risk_snapshot=[item for item in (install_task.risk_snapshot or []) if int(item.get("host_id") or 0) in successful_target_ids],
        team=install_task.team or [],
        created_by=install_task.created_by,
        timeout=install_task.timeout or DEFAULT_TIMEOUT,
        parent_task=install_task,
        chain_started_at=install_task.chain_started_at,
        chain_deadline_at=install_task.chain_deadline_at,
    )

    targets = {t.id: t for t in PatchTarget.objects.filter(pk__in=successful_target_ids)}
    for tid in successful_target_ids:
        target = targets.get(tid)
        GovernanceTaskHost.objects.create(
            task=reboot_task,
            target_id=tid,
            target_name=target.name if target else "",
            target_ip=target.ip if target else "",
            stage="waiting",
            stage_color="default",
        )

    try:
        from apps.patch_mgmt.tasks import execute_governance_task

        execute_governance_task.delay(reboot_task.id)
        logger.info(
            "[auto_reboot] install_task=%s 已创建自动重启任务 reboot_task=%s targets=%s",
            install_task.id,
            reboot_task.id,
            successful_target_ids,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "[auto_reboot] 触发自动重启任务失败 install_task=%s reboot_task=%s: %s",
            install_task.id,
            reboot_task.id,
            exc,
        )


def _schedule_post_install_verify(install_task: GovernanceTask) -> None:
    """仅无需重启且安装成功的主机直接进入验证。"""
    verify_hosts = list(install_task.host_results.filter(stage="completed"))
    if not verify_hosts:
        return

    target_ids = [host.target_id for host in verify_hosts]
    verify_task = GovernanceTask.objects.create(
        name=f"安装后自动验证 · {len(target_ids)} 台 · {timezone.now().strftime('%m-%d %H:%M')}",
        task_type=GovernanceTaskType.VERIFY,
        execution_mode="now",
        status=GovernanceTaskStatus.PENDING,
        target_list=target_ids,
        patch_list=install_task.patch_list or [],
        risk_snapshot=[item for item in (install_task.risk_snapshot or []) if int(item.get("host_id") or 0) in target_ids],
        team=install_task.team or [],
        created_by=install_task.created_by,
        timeout=install_task.timeout or DEFAULT_TIMEOUT,
        parent_task=install_task,
        chain_started_at=install_task.chain_started_at,
        chain_deadline_at=install_task.chain_deadline_at,
    )
    for host in verify_hosts:
        GovernanceTaskHost.objects.create(
            task=verify_task,
            target_id=host.target_id,
            target_name=host.target_name,
            target_ip=host.target_ip,
            stage="waiting",
            stage_color="default",
        )

    try:
        from apps.patch_mgmt.tasks import execute_governance_task

        execute_governance_task.delay(verify_task.id)
        logger.info(
            "[post_install_verify] install_task=%s 已创建验证任务 verify_task=%s targets=%s",
            install_task.id,
            verify_task.id,
            target_ids,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "[post_install_verify] 触发验证任务失败 install_task=%s verify_task=%s: %s",
            install_task.id,
            verify_task.id,
            exc,
        )


def _run_terminal_followups(task: GovernanceTask) -> None:
    """任务首次进入终态后触发后续治理链路。"""
    if task.task_type == GovernanceTaskType.ASSESS and task.trigger_source == "periodic_scan":
        try:
            from apps.patch_mgmt.services.assessment_notification import reconcile_periodic_assessment_notification_intent

            reconcile_periodic_assessment_notification_intent(task)
        except Exception:  # noqa: BLE001
            logger.exception("周期评估通知意图生成失败 task=%s", task.id)

    if task.task_type == GovernanceTaskType.INSTALL and task.auto_reboot:
        _schedule_auto_reboot(task)

    if task.task_type == GovernanceTaskType.INSTALL:
        _schedule_post_install_verify(task)

    if task.task_type == GovernanceTaskType.REBOOT and task.status in (
        GovernanceTaskStatus.COMPLETED,
        GovernanceTaskStatus.PARTIAL_SUCCESS,
        GovernanceTaskStatus.PARTIAL_CANCELLED,
    ):
        _schedule_post_reboot_verify(task)


def finalize_governance_task(task_id: int) -> None:
    """幂等汇总父任务；用于主机子任务 finally 兜底。"""
    task = GovernanceTask.objects.filter(pk=task_id).first()
    if task is not None and _finalize_task_status(task):
        _run_terminal_followups(task)


def run_governance_host(task: GovernanceTask, target_id: int) -> None:
    """只执行治理任务中的一台主机，并并发安全地汇总父任务状态。"""
    target = PatchTarget.objects.filter(pk=target_id).first()
    host = GovernanceTaskHost.objects.filter(task=task, target_id=target_id).first()

    if host is None:
        host = GovernanceTaskHost.objects.create(
            task=task,
            target_id=target_id,
            target_name=target.name if target else "",
            target_ip=target.ip if target else "",
            stage="waiting",
            stage_color="default",
        )

    if target is None:
        if host.stage == "waiting":
            _record_host_result(
                host,
                stage="failed",
                stage_color="error",
                reason=patch_message(None, "error.target_missing", "The target does not exist or has been deleted"),
                failed_stage="dispatch",
                can_retry=False,
            )
        if _finalize_task_status(task):
            _run_terminal_followups(task)
        logger.warning("[run_governance_host] 目标 %s 不存在，已标记主机失败", target_id)
        return

    running_stage = {
        GovernanceTaskType.REBOOT: "rebooting",
        GovernanceTaskType.INSTALL: "installing",
        GovernanceTaskType.ASSESS: "scanning",
        GovernanceTaskType.VERIFY: "scanning",
    }.get(task.task_type, "running")
    if not _claim_waiting_host(host, running_stage):
        host.refresh_from_db()
        logger.info(
            "[run_governance_host] 跳过非等待主机 task_id=%s target_id=%s stage=%s",
            task.id,
            target_id,
            host.stage,
        )
        return
    from apps.patch_mgmt.tasks import host_execution_blocked

    if host_execution_blocked(task, target_id):
        GovernanceTaskHost.objects.filter(pk=host.pk, stage=running_stage, execution_token=host.execution_token).update(
            stage="waiting",
            stage_color="default",
            started_at=None,
            stage_started_at=None,
            stage_deadline_at=None,
            execution_token="",
            updated_at=timezone.now(),
        )
        logger.info(
            "[run_governance_host] 领取后发现主机忙，退回等待 task_id=%s target_id=%s",
            task.id,
            target_id,
        )
        return

    from apps.patch_mgmt.config import get_stage_timeout

    execution_id = f"{task.id}:{target_id}"
    timeout = get_stage_timeout(task.task_type)
    if task.task_type == GovernanceTaskType.REBOOT:
        _execute_reboot(target, host, execution_id, timeout)
    elif task.task_type == GovernanceTaskType.INSTALL:
        selected_patch_ids = [
            int(item["patch_id"]) for item in (task.risk_snapshot or []) if int(item.get("host_id") or 0) == target_id and item.get("patch_id")
        ]
        selected_patch_ids = list(dict.fromkeys(selected_patch_ids))
        if task.risk_snapshot:
            binding = HostBaselineBinding.objects.filter(target_id=target_id).first()
            expected_baseline_ids = {int(item.get("baseline_id") or 0) for item in task.risk_snapshot if int(item.get("host_id") or 0) == target_id}
            remediable_patch_ids = set()
            if binding and expected_baseline_ids == {binding.baseline_id}:
                remediable_patch_ids = set(
                    HostComplianceSnapshot.objects.filter(
                        binding=binding,
                        requirement__baseline_id=binding.baseline_id,
                        requirement__patch_id__in=selected_patch_ids,
                        status=RequirementAssessmentStatus.MISSING,
                    ).values_list("requirement__patch_id", flat=True)
                )
                from apps.patch_mgmt.services.requirement_decision import remediable_unknown_pairs

                remediable_patch_ids.update(
                    patch_id for host_id, patch_id in remediable_unknown_pairs({target_id: binding}, selected_patch_ids) if host_id == target_id
                )
            if not selected_patch_ids or remediable_patch_ids != set(selected_patch_ids):
                _record_host_result(
                    host,
                    stage="failed",
                    stage_color="error",
                    reason="补丁已不在最新评估的待治理范围内，请重新评估后再治理",
                    failed_stage="preflight",
                    error_code="assessment_stale",
                    can_retry=False,
                )
                if _finalize_task_status(task):
                    _run_terminal_followups(task)
                return
        _execute_install(
            target,
            host,
            selected_patch_ids if selected_patch_ids else task.patch_list or [],
            execution_id,
            timeout,
        )
    elif task.task_type in (GovernanceTaskType.ASSESS, GovernanceTaskType.VERIFY):
        _execute_assess(target, host, execution_id, timeout)
    else:
        _record_host_result(
            host,
            stage="failed",
            stage_color="error",
            reason=f"暂不支持的任务类型: {task.task_type}",
            failed_stage="dispatch",
        )

    if _finalize_task_status(task):
        _run_terminal_followups(task)


def run_governance_task(task: GovernanceTask) -> None:
    """兼容同步调用：逐台调用主机执行入口；Celery 生产入口按主机拆分。"""
    logger.info(
        "[run_governance_task] 开始 task_id=%s type=%s targets=%s",
        task.id,
        task.task_type,
        len(task.target_list or []),
    )
    targets = {target.id: target for target in PatchTarget.objects.filter(pk__in=task.target_list or [])}
    existing_target_ids = set(GovernanceTaskHost.objects.filter(task=task).values_list("target_id", flat=True))
    GovernanceTaskHost.objects.bulk_create(
        [
            GovernanceTaskHost(
                task=task,
                target_id=target_id,
                target_name=targets[target_id].name if target_id in targets else "",
                target_ip=targets[target_id].ip if target_id in targets else "",
                stage="waiting",
                stage_color="default",
            )
            for target_id in task.target_list or []
            if target_id not in existing_target_ids
        ]
    )
    for target_id in task.target_list or []:
        run_governance_host(task, target_id)

    if not (task.target_list or []) and _finalize_task_status(task):
        _run_terminal_followups(task)

    logger.info(
        "[run_governance_task] 结束 task_id=%s status=%s",
        task.id,
        task.status,
    )
