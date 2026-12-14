"""源文件传输协议：只枚举一个目录，按已校验的清单读定长块。"""

import base64
import fnmatch
import ntpath
import posixpath
import shlex
from uuid import uuid4

from apps.job_mgmt.constants import CredentialSource, ExecutorDriver
from apps.job_mgmt.services.execution_base_service import call_target_executor
from apps.job_mgmt.services.source_distribution_plan import MAX_SOURCE_BYTES, MAX_SOURCE_FILES, SourceFileError
from apps.job_mgmt.utils.i18n import job_message
from apps.rpc.ansible import AnsibleExecutor
from apps.rpc.executor import Executor

LINUX_CHUNK_BYTES = 512 * 1024
WINDOWS_CHUNK_BYTES = 96 * 1024


def is_unresolved_source_file(item):
    return isinstance(item, dict) and item.get("source_kind") == "target" and not item.get("file_key") and not item.get("pull_error")


def manifest_command(path, windows):
    parent, leaf = (ntpath if windows else posixpath).split(path)
    if windows:
        # LiteralPath for exact paths. EnumerateFiles is lazy and never traverses descendants.
        return (
            "$ErrorActionPreference='Stop';"
            + _ps_path(path)
            + (
                "$items=[IO.Directory]::EnumerateFiles([IO.Path]::GetDirectoryName($p),[IO.Path]::GetFileName($p))"
                if "*" in leaf or "?" in leaf
                else "if ([IO.Directory]::Exists($p)) {'DIRECTORY';exit};$items=@($p)"
            )
            + ";$buf=New-Object Text.StringBuilder; $i=0; foreach ($f in $items) {"
            "$it=Get-Item -Force -LiteralPath $f;$fs=[IO.File]::OpenRead($f);"
            'try {[void]$buf.Append("$($fs.Length) $($it.Name)`0")} finally {$fs.Dispose()};'
            f"if ((++$i) -gt {MAX_SOURCE_FILES}) {{break}}}};"
            "'FILES:'+ [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($buf.ToString()))"
        )
    if "*" in leaf or "?" in leaf:
        pattern = leaf.replace("\\", "\\\\").replace("[", "\\[")
        query = f"find {shlex.quote(parent)} -mindepth 1 -maxdepth 1 -type f -name {shlex.quote(pattern)}"
    else:
        query = f"find -L {shlex.quote(path)} -maxdepth 0 -type f"
    return (
        f"if [ -d {shlex.quote(path)} ]; then echo DIRECTORY; exit; fi\n"
        f"printf 'FILES:'; {query} \\( -readable -printf '%s %f\\0' -o -printf 'DENIED %f\\0' \\) | head -z -n {MAX_SOURCE_FILES + 1} | base64 -w0"
    )


def parse_manifest(raw, path, windows):
    raw = raw.strip()
    if raw == "DIRECTORY":
        raise SourceFileError(job_message(None, "error.source_directory", "源路径是目录，请填写具体文件路径或单层通配符（如 /dir/*.log）"))
    if not raw.startswith("FILES:"):
        raise SourceFileError("源文件清单读取失败")
    data = base64.b64decode(raw[6:], validate=True).decode()
    entries = data.rstrip("\0").split("\0") if data else []
    if not entries:
        raise SourceFileError(job_message(None, "error.source_file_missing", "没有匹配文件: {path}", path=path))
    if len(entries) > MAX_SOURCE_FILES:
        raise SourceFileError("单个源主机命中文件超过 50 个")
    paths = ntpath if windows else posixpath
    parent, leaf = paths.split(path)
    pattern = leaf.replace("[", "[[]")
    files = []
    for entry in entries:
        length, _, name = entry.partition(" ")
        if length == "DENIED":
            raise SourceFileError(job_message(None, "error.source_file_denied", "源文件无读取权限: {path}", path=path))
        if (
            not length.isdecimal()
            or not name
            or name.endswith((".", " "))
            or any(token in name for token in ("{{", "{%", "{#"))
            or ntpath.basename(name) != name
            or any(ord(c) < 32 or c in '<>:"|?*' for c in name)
            or not fnmatch.fnmatchcase(name.casefold() if windows else name, pattern.casefold() if windows else pattern)
        ):
            raise SourceFileError("源文件清单包含无效文件名或大小")
        size = int(length)
        if size > MAX_SOURCE_BYTES:
            raise SourceFileError(job_message(None, "error.source_file_too_large", "源文件超过 500MB，不能分发: {path}", path=name))
        files.append({"name": name, "size": size, "path": paths.join(parent, name)})
    return sorted(files, key=lambda f: f["name"])


def _ps_path(path):
    token = base64.b64encode(path.encode()).decode()
    return f"$p=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{token}'));"


def chunk_command(path, offset, length, windows):
    if windows:
        return (
            "$ErrorActionPreference='Stop';"
            + _ps_path(path)
            + f"$fs=[IO.File]::OpenRead($p);try {{$fs.Position={offset};$buf=New-Object byte[] {length};"
            "$n=$fs.Read($buf,0,$buf.Length);[Convert]::ToBase64String($buf,0,$n)}finally{$fs.Dispose()}"
        )
    return f"dd if={shlex.quote(path)} iflag=skip_bytes,count_bytes skip={offset} count={length} status=none | base64 -w0"


def decode_chunk(raw, length):
    piece = base64.b64decode(raw.strip(), validate=True)
    if len(piece) != length:
        raise SourceFileError("源文件在读取期间发生变化或读取不完整")
    return piece


def node_output(node_id, command, timeout, windows):
    """在节点管理的节点上本地执行，返回命令标准输出。"""
    result = Executor(node_id).execute_local(
        command,
        timeout=min(int(timeout or 120), 120),
        shell="powershell" if windows else "sh",
    )
    if isinstance(result, str):
        return result
    if isinstance(result, dict) and result.get("success") is not False:
        return result.get("result") or result.get("stdout") or ""
    raise SourceFileError("源主机命令失败，请检查路径及读取权限")


def linux_output(runner, execution, target, command):
    creds = runner._build_ssh_credentials(target, execution=execution)
    node = runner._get_ansible_node(target.cloud_region_id) if target.driver == ExecutorDriver.ANSIBLE else creds.get("node_id")
    if not node:
        raise SourceFileError("源主机缺少执行器")
    result = call_target_executor(
        Executor(node).execute_ssh,
        command,
        creds["host"],
        creds["username"],
        password=creds.get("password"),
        private_key=creds.get("private_key"),
        passphrase=creds.get("passphrase"),
        port=int(creds.get("port") or 22),
        timeout=min(execution.timeout, 120),
        protect_errors=bool(creds.get("vault")),
    )
    if isinstance(result, str):
        return result
    if isinstance(result, dict) and result.get("success") is not False:
        return result.get("result") or result.get("stdout") or ""
    raise SourceFileError("源主机命令失败，请检查路径及读取权限")


def windows_step(runner, execution, target, command, pending):
    """一次调用最多发一个 RPC。返回 (远程任务 ID, None) 表示需要延时续调。"""
    node = pending["node"] if pending else runner._get_ansible_node(target.cloud_region_id)
    executor = AnsibleExecutor(node)
    protected = target.credential_source == CredentialSource.CREDENTIAL
    if not pending:
        task_id = f"source-{execution.id}-{target.id}-{uuid4().hex}"
        response = call_target_executor(
            executor.adhoc,
            host_credentials=runner._build_host_credentials([target], execution=execution),
            module="win_shell",
            module_args=command,
            task_id=task_id,
            timeout=min(execution.timeout, 120),
            protect_errors=protected,
        )
        if not isinstance(response, dict) or response.get("success") is False:
            raise SourceFileError("源主机拒绝拉取任务")
        return {"node": node, "task_id": response.get("task_id") or task_id}, None
    result = call_target_executor(executor.task_query, pending["task_id"], timeout=min(execution.timeout, 10), protect_errors=protected)
    if isinstance(result, dict):
        if result.get("status") in {"queued", "pending", "running", "accepted"}:
            return pending, None
        if result.get("status") == "success":
            rows = (result.get("result") or {}).get("result") or []
            if len(rows) == 1 and rows[0].get("status") == "success":
                return None, str(rows[0].get("stdout") or "")
    raise SourceFileError("源主机读取失败，请检查路径及读取权限")
