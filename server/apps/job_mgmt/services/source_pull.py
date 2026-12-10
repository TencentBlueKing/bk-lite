"""顺序拉取源主机（单作业最多一个在途读取），全部源结算后才进入目标写入。

Windows 跨 worker 的块存入对象存储，不把文件内容放进 Celery 消息或执行记录。
每次提交/查询交回槽位。执行行的任务 ID 拦截至少一次投递造成的重复推进。
"""

import time
from datetime import timedelta
from io import BytesIO
from tempfile import TemporaryFile
from uuid import uuid4

from asgiref.sync import async_to_sync
from django.core.files import File
from django.utils import timezone

from apps.job_mgmt.constants import ExecutionStatus, OSType
from apps.job_mgmt.models import DistributionFile, JobExecution
from apps.job_mgmt.services.execution_timeout_service import ExecutionTimeoutService
from apps.job_mgmt.services.source_distribution_plan import MAX_JOB_BYTES, SourceFileError, validate_source_path
from apps.job_mgmt.services.source_target_file import (
    LINUX_CHUNK_BYTES,
    WINDOWS_CHUNK_BYTES,
    chunk_command,
    decode_chunk,
    is_unresolved_source_file,
    linux_output,
    manifest_command,
    node_output,
    parse_manifest,
    windows_step,
)
from apps.job_mgmt.utils.team_authz import normalize_team
from apps.node_mgmt.utils.s3 import delete_s3_files, jetstream_connection, upload_file_to_s3


class JobByteLimit(SourceFileError):
    pass


def _store(execution, stream, name, key, *, temporary=False):
    # 先登记回收，即便上传中断也有持久化清理入口。中间块不作为用户上传文件授权。
    teams = sorted(normalize_team(execution.team))
    DistributionFile.objects.create(
        file_key=key,
        original_name=name,
        team=None if temporary or not teams else teams[0],
        expire_at=timezone.now() + timedelta(days=7),
    )
    try:
        async_to_sync(upload_file_to_s3)(File(stream, name=name), key)
    except Exception:
        _cleanup([key])
        raise


def _cleanup(keys):
    if not keys:
        return
    try:
        results = async_to_sync(delete_s3_files)(keys, max_concurrency=4)
    except Exception:
        # 现有回收任务接管暂时不可用的对象存储。
        DistributionFile.objects.filter(file_key__in=keys).update(expire_at=timezone.now())
    else:
        DistributionFile.objects.filter(file_key__in=[key for key, error in results.items() if not error]).delete()
        DistributionFile.objects.filter(file_key__in=[key for key, error in results.items() if error]).update(expire_at=timezone.now())


def _chunk_keys(state):
    return [f"{state['prefix']}/{offset}" for offset in range(0, state.get("offset", 0), WINDOWS_CHUNK_BYTES)]


async def _assemble(keys, stream):
    async with jetstream_connection() as store:
        for key in keys:
            data, _ = await store.get(key)
            stream.write(data)


def _persist_file(execution, marker, item, stream):
    key = f"job-files/source/{execution.id}/{uuid4().hex}"
    stream.seek(0)
    _store(execution, stream, item["name"], key)
    return {**marker, "file_key": key, "name": item["name"], "size": item["size"]}


def _budget(state, manifest):
    size = sum(f["size"] for f in manifest)
    if state["bytes"] + size > MAX_JOB_BYTES:
        raise JobByteLimit("作业拉取文件总大小超过 2GB")


def _linux(runner, execution, target, marker, path, state):
    manifest = parse_manifest(linux_output(runner, execution, target, manifest_command(path, False)), path, False)
    _budget(state, manifest)
    for item in manifest:
        with TemporaryFile() as stream:
            for offset in range(0, item["size"], LINUX_CHUNK_BYTES):
                if not JobExecution.objects.filter(pk=execution.id, status=ExecutionStatus.RUNNING).exists():
                    raise SourceFileError("任务已结束，停止拉取")
                length = min(LINUX_CHUNK_BYTES, item["size"] - offset)
                command = chunk_command(item["path"], offset, length, False)
                stream.write(decode_chunk(linux_output(runner, execution, target, command), length))
                state["bytes"] += length
            state["stored"].append(_persist_file(execution, marker, item, stream))


def _windows(runner, execution, target, marker, path, state):
    """返回 (完成源, 续调延迟)。只在真正的进度推进时重置远程步骤的截止时间。"""
    item = state["manifest"][0] if state.get("manifest") else None
    offset = state.get("offset", 0)
    length = min(WINDOWS_CHUNK_BYTES, item["size"] - offset) if item else 0
    if not item or length:
        command = chunk_command(item["path"], offset, length, True) if item else manifest_command(path, True)
        if time.time() >= state.setdefault("deadline", time.time() + execution.timeout):
            raise SourceFileError("等待 Windows 源主机读取超时")
        pending, raw = windows_step(runner, execution, target, command, state.get("pending"))
        if pending:
            state["pending"] = pending
            return False, 1
        state.pop("pending", None)
        state.pop("deadline", None)
        if not item:
            state["manifest"] = parse_manifest(raw, path, True)
            _budget(state, state["manifest"])
            return False, 0
        data = decode_chunk(raw, length)
        state["bytes"] += length
        prefix = state.setdefault("prefix", f"job-files/source-tmp/{uuid4().hex}")
        _store(execution, BytesIO(data), "source-part", f"{prefix}/{offset}", temporary=True)
        state["offset"] = offset + length
        if state["offset"] < item["size"]:
            return False, 0
    with TemporaryFile() as stream:
        keys = _chunk_keys(state)
        if keys:
            async_to_sync(_assemble)(keys, stream)
        state["stored"].append(_persist_file(execution, marker, item, stream))
        _cleanup(keys)
    state.pop("prefix", None)
    state.pop("offset", None)
    state["manifest"].pop(0)
    return not state["manifest"], 0


def _pull_local_node(execution, node_id, marker, path, state, windows):
    manifest = parse_manifest(node_output(node_id, manifest_command(path, windows), execution.timeout, windows), path, windows)
    _budget(state, manifest)
    step = WINDOWS_CHUNK_BYTES if windows else LINUX_CHUNK_BYTES
    for item in manifest:
        with TemporaryFile() as stream:
            for offset in range(0, item["size"], step):
                if not JobExecution.objects.filter(pk=execution.id, status=ExecutionStatus.RUNNING).exists():
                    raise SourceFileError("任务已结束，停止拉取")
                length = min(step, item["size"] - offset)
                command = chunk_command(item["path"], offset, length, windows)
                stream.write(decode_chunk(node_output(node_id, command, execution.timeout, windows), length))
                state["bytes"] += length
            state["stored"].append(_persist_file(execution, marker, item, stream))


def schedule(execution, state=None, delay=0):
    from apps.job_mgmt.tasks import advance_source_pull

    token = uuid4().hex
    if not JobExecution.objects.filter(pk=execution.pk, status=ExecutionStatus.RUNNING).update(celery_task_id=token):
        return False
    advance_source_pull.apply_async(args=[execution.pk, token, state or {"bytes": 0, "stored": []}], task_id=token, countdown=delay)
    return True


def advance(runner, token, state):
    running = JobExecution.objects.filter(pk=runner.execution_id, status=ExecutionStatus.RUNNING)
    if not running.filter(celery_task_id=token).update(celery_task_id=""):
        return
    execution = running.first()
    if execution is None:
        return
    files = execution.files
    index = next(i for i, f in enumerate(files) if is_unresolved_source_file(f))
    marker = files[index]
    fatal = False
    done, delay = True, 0
    try:
        node_id = marker.get("source_node_id")
        if node_id:
            windows = str(marker.get("source_os") or "").lower() == OSType.WINDOWS
            path = validate_source_path(marker["source_file_path"], OSType.WINDOWS if windows else OSType.LINUX)
            _pull_local_node(execution, node_id, marker, path, state, windows)
            done, delay = True, 0
        else:
            target = runner._load_manual_targets_for_execution(execution, [marker["source_target_id"]])[0]
            path = validate_source_path(marker["source_file_path"], target.os_type)
            if target.os_type == OSType.WINDOWS:
                done, delay = _windows(runner, execution, target, marker, path, state)
            else:
                _linux(runner, execution, target, marker, path, state)
        if done:
            files[index : index + 1] = state["stored"]
    except Exception as exc:
        fatal = isinstance(exc, JobByteLimit)
        _cleanup(_chunk_keys(state) + [f["file_key"] for f in state["stored"]])
        error = str(exc) if isinstance(exc, SourceFileError) else "源文件拉取失败，请检查连接、凭据和读取权限"
        files[index] = {**marker, "pull_error": error}
    if not done:
        if not delay:
            ExecutionTimeoutService.renew_running(execution.id)
        if not schedule(execution, state, delay):
            _cleanup(_chunk_keys(state) + [f["file_key"] for f in state["stored"]])
        return
    if not running.update(files=files):
        _cleanup([f["file_key"] for f in state["stored"]])
        return
    if not fatal and any(is_unresolved_source_file(f) for f in files):
        schedule(execution, {"bytes": state["bytes"], "stored": []})
        return
    if fatal or not any(f.get("file_key") for f in files):
        runner.fail_source_pull(execution)
        return
    ExecutionTimeoutService.renew_running(execution.id, work_units=len(files))
    runner.write_files(execution, execution.target_list, files)
