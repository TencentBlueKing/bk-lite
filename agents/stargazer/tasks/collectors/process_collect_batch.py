"""同一目标主机上的进程采集请求合并成一次远程执行。

Telegraf 仍按进程实例分别请求。StarGazer 在短窗口内把同一主机、同一凭据的
请求收成一批，只登录一次并只扫描一次进程表，再按各自的 instance 标签回写指标。
合并状态放在 Redis，多个 Sanic worker 之间也能合成一批。
收批后立即释放批次锁，后到的请求另起一批，不排在上一批的远程执行后面。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
import uuid
from typing import Any, Awaitable, Callable, Mapping

from core.infra.redis_client import get_redis_client
from core.logger import logger

BATCH_WINDOW_SECONDS = 0.4
MAX_BATCH_ITEMS = 32
BATCH_ITEM_SLACK_SECONDS = 5
BATCH_WAIT_SLACK_SECONDS = 15
# ansible_adhoc 无 callback 时，等待上限是 execute_timeout + 30。
ANSIBLE_WAIT_SLACK_SECONDS = 30
_KEY_PREFIX = "stargazer:process-batch:"
_RESULT_TTL_SECONDS = 90
_LEADER_TTL_SECONDS = 30
_QUEUE_TTL_SECONDS = 120
_POLL_INITIAL_SECONDS = 0.1
_POLL_MAX_SECONDS = 1.0

ExecuteBatch = Callable[[list[dict[str, Any]]], Awaitable[list[dict[str, Any]]]]


def _batch_flag(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    return "1" if str(value or "").strip().lower() in {"1", "true", "yes", "on"} else "0"


def batch_execute_timeout(base_timeout: int, item_count: int) -> int:
    return int(base_timeout) + max(int(item_count) - 1, 0) * BATCH_ITEM_SLACK_SECONDS


def batch_wait_seconds(base_timeout: int) -> int:
    """跟随请求要能等到本键允许的最长一批执行完。"""
    return (
        batch_execute_timeout(base_timeout, MAX_BATCH_ITEMS) + ANSIBLE_WAIT_SLACK_SECONDS + BATCH_WAIT_SLACK_SECONDS + int(BATCH_WINDOW_SECONDS) + 1
    )


def process_batch_key(kind: str, params: Mapping[str, Any]) -> str:
    secret = "|".join(str(params.get(name) or "") for name in ("password", "private_key_content", "private_key_passphrase"))
    secret_digest = hashlib.sha256(secret.encode("utf-8")).hexdigest()
    raw = "|".join(
        [
            kind,
            str(params.get("host") or ""),
            str(params.get("port") or ""),
            str(params.get("os_type") or ""),
            str(params.get("username") or ""),
            str(params.get("ansible_node_id") or ""),
            str(params.get("auth_type") or ""),
            str(params.get("namespace") or ""),
            str(params.get("winrm_scheme") or ""),
            str(params.get("winrm_transport") or ""),
            _batch_flag(params.get("winrm_cert_validation")),
            secret_digest,
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _queue_key(batch_key: str) -> str:
    return f"{_KEY_PREFIX}{batch_key}:q"


def _leader_key(batch_key: str) -> str:
    return f"{_KEY_PREFIX}{batch_key}:leader"


def _result_key(batch_key: str, request_id: str) -> str:
    return f"{_KEY_PREFIX}{batch_key}:r:{request_id}"


async def collect_host_batch(
    kind: str,
    params: Mapping[str, Any],
    payload: dict[str, Any],
    execute_batch: ExecuteBatch,
    *,
    wait_seconds: float,
) -> dict[str, Any]:
    try:
        redis = await get_redis_client()
        await redis.ping()
    except Exception as error:  # noqa: BLE001 - Redis 不可用时退回单次采集
        logger.warning(
            "event=process_collect_batch_unavailable host=%s kind=%s failed_stage=redis error_type=%s",
            params.get("host"),
            kind,
            type(error).__name__,
        )
        results = await execute_batch([payload])
        return results[0]

    batch_key = process_batch_key(kind, params)
    request_id = uuid.uuid4().hex
    spec = json.dumps({"id": request_id, "payload": payload}, ensure_ascii=False, separators=(",", ":"))
    queue_key = _queue_key(batch_key)
    result_key = _result_key(batch_key, request_id)
    await redis.rpush(queue_key, spec)
    await redis.expire(queue_key, _QUEUE_TTL_SECONDS)

    deadline = time.monotonic() + max(wait_seconds, 1)
    delay = _POLL_INITIAL_SECONDS
    while time.monotonic() < deadline:
        cached = await redis.get(result_key)
        if cached:
            await redis.delete(result_key)
            return _decode_result(cached)

        items = await _claim_batch(redis, batch_key, request_id)
        if items:
            own = await _execute_batch(redis, kind, params, batch_key, request_id, items, execute_batch)
            if own is not None:
                return own
            delay = _POLL_INITIAL_SECONDS
            continue
        await asyncio.sleep(delay)
        delay = min(delay * 1.5, _POLL_MAX_SECONDS)

    raise TimeoutError("process collection batch timed out")


async def _claim_batch(redis, batch_key: str, request_id: str) -> list[dict[str, Any]]:
    leader_key = _leader_key(batch_key)
    if not await redis.set(leader_key, request_id, nx=True, ex=_LEADER_TTL_SECONDS):
        return []
    try:
        await asyncio.sleep(BATCH_WINDOW_SECONDS)
        async with redis.pipeline(transaction=True) as pipe:
            pipe.lrange(_queue_key(batch_key), 0, MAX_BATCH_ITEMS - 1)
            pipe.ltrim(_queue_key(batch_key), MAX_BATCH_ITEMS, -1)
            raw_items, _deleted = await pipe.execute()
    finally:
        if await redis.get(leader_key) == request_id:
            await redis.delete(leader_key)

    items = []
    for raw in raw_items or []:
        try:
            item = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict) and item.get("id") and isinstance(item.get("payload"), dict):
            items.append(item)
    return items


async def _execute_batch(
    redis,
    kind: str,
    params: Mapping[str, Any],
    batch_key: str,
    request_id: str,
    items: list[dict[str, Any]],
    execute_batch: ExecuteBatch,
) -> dict[str, Any] | None:
    logger.debug(
        "event=process_collect_batch host=%s kind=%s batch_size=%s",
        params.get("host"),
        kind,
        len(items),
    )
    try:
        results = await execute_batch([item["payload"] for item in items])
        if len(results) != len(items):
            raise RuntimeError("process collection batch result count mismatch")
    except Exception as error:
        encoded = json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False)
        await _store_results(redis, batch_key, [(item, encoded) for item in items if str(item["id"]) != request_id])
        if any(str(item["id"]) == request_id for item in items):
            raise
        return None

    own = None
    stored = []
    for item, result in zip(items, results):
        if str(item["id"]) == request_id:
            own = result
            continue
        stored.append((item, json.dumps({"ok": True, "result": result}, ensure_ascii=False)))
    await _store_results(redis, batch_key, stored)
    return own


async def _store_results(redis, batch_key: str, entries: list[tuple[dict[str, Any], str]]) -> None:
    if not entries:
        return
    async with redis.pipeline(transaction=False) as pipe:
        for item, encoded in entries:
            pipe.set(_result_key(batch_key, str(item["id"])), encoded, ex=_RESULT_TTL_SECONDS)
        await pipe.execute()


def _decode_result(raw: str) -> dict[str, Any]:
    data = json.loads(raw)
    if not isinstance(data, dict) or not data.get("ok"):
        raise RuntimeError(str((data or {}).get("error") or "process collection batch failed"))
    result = data.get("result")
    if not isinstance(result, dict):
        raise RuntimeError("process collection batch returned invalid result")
    return result
