"""Redis index + MinIO object store for RUM session replay."""

from __future__ import annotations

import json
from typing import Any, Protocol

import redis
from django.conf import settings

from apps.core.logger import rum_logger as logger

READY = "ready"
PENDING = "pending"
TOMBSTONE = "tombstone"
RETENTION_DAYS = 14
REPLAY_BUCKET = "rum-replay"


class ObjectStore(Protocol):
    def get_bytes(self, object_key: str) -> bytes | None:
        ...


class NullObjectStore:
    def get_bytes(self, object_key: str) -> bytes | None:
        return None


class MinioObjectStore:
    """Read replay segments through django-minio-backend and the platform credentials."""

    def __init__(self, storage):
        self._storage = storage

    def get_bytes(self, object_key: str) -> bytes | None:
        key = (object_key or "").strip()
        if not key:
            return None
        try:
            opened = self._storage.open(key, "rb")
            try:
                return opened.read()
            finally:
                opened.close()
        except Exception as exc:
            logger.debug(
                "rum replay object get failed object_key=%s error_type=%s",
                key[:120],
                type(exc).__name__,
            )
            return None


def connect_redis(url: str):
    return redis.Redis.from_url(url, decode_responses=True)


def connect_minio_store() -> ObjectStore:
    """Replay reads use the same MinIO identity as the other Django apps."""
    endpoint = (getattr(settings, "MINIO_ENDPOINT", "") or "").strip()
    access = (getattr(settings, "MINIO_ACCESS_KEY", "") or "").strip()
    secret = (getattr(settings, "MINIO_SECRET_KEY", "") or "").strip()
    if not endpoint or not access or not secret:
        return NullObjectStore()
    from django_minio_backend import MinioBackend

    return MinioObjectStore(MinioBackend(bucket_name=REPLAY_BUCKET))


def session_set_key(application: str, session_id: str) -> str:
    return f"ops:rum:v2:replay:sess:{application}:{session_id}"


class RedisReplayIndex:
    """Product read path over the collector's Redis replay index contract."""

    def __init__(self, client, object_store: ObjectStore | None = None):
        self._client = client
        self._objects = object_store or NullObjectStore()

    def available(self) -> bool:
        return True

    def has_ready(self, application: str, session_id: str) -> bool:
        _indexed, rows = self._rows(application, session_id)
        return any((row.get("Status") or "") == READY for row in rows)

    def ready_sessions(self, pairs: list[tuple[str, str]]) -> set[tuple[str, str]]:
        wanted = [(app.strip(), sid.strip()) for app, sid in pairs if (app or "").strip() and (sid or "").strip()]
        if not wanted:
            return set()
        try:
            pipe = self._client.pipeline(transaction=False)
        except Exception as exc:  # noqa: BLE001 — older clients fall back to one lookup each
            logger.warning(
                "rum replay index pipeline unavailable failed_stage=ready_sessions error_type=%s sessions=%s",
                type(exc).__name__,
                len(wanted),
            )
            return {(app, sid) for app, sid in wanted if self.has_ready(app, sid)}
        for app, sid in wanted:
            pipe.smembers(session_set_key(app, sid))
        try:
            member_sets = pipe.execute()
        except Exception as exc:  # noqa: BLE001 — index read must not fail the sessions page
            logger.warning(
                "rum replay index batch failed failed_stage=ready_sessions error_type=%s sessions=%s",
                type(exc).__name__,
                len(wanted),
            )
            return set()
        flat: list[str] = []
        spans: list[tuple[int, int]] = []
        for members in member_sets or []:
            keys = [str(key) for key in (members or []) if key]
            spans.append((len(flat), len(flat) + len(keys)))
            flat.extend(keys)
        if not flat:
            return set()
        try:
            raws = self._client.mget(flat)
        except Exception as exc:  # noqa: BLE001 — same boundary as a single mget
            logger.warning(
                "rum replay index mget failed failed_stage=ready_sessions error_type=%s sessions=%s",
                type(exc).__name__,
                len(wanted),
            )
            return set()
        ready: set[tuple[str, str]] = set()
        values = list(raws or [])
        for (app, sid), (begin, end) in zip(wanted, spans):
            for raw in values[begin:end]:
                row = _decode_index_row(raw)
                if row is not None and (row.get("Status") or "") == READY:
                    ready.add((app, sid))
                    break
        return ready

    def replay_manifest(self, tenant_id: str, application: str, session_id: str) -> dict:
        del tenant_id  # tenant is enforced at admission write-time; index rows are app-scoped.
        indexed, rows = self._rows(application, session_id)
        usable = [row for row in rows if (row.get("Status") or "") in {READY, PENDING}]
        if not usable:
            # 集合里还有条目，但没有可播或待写入的片段：录过，现在找不到。
            state = "missing" if indexed else "not-recorded"
            return {"state": state, "retentionDays": RETENTION_DAYS, "recordings": []}
        ready_rows = [row for row in usable if row.get("Status") == READY]
        state = "ready" if ready_rows else "pending"
        source = ready_rows or usable
        recordings: dict[str, dict[str, Any]] = {}
        for row in source:
            recording_id = (row.get("RecordingId") or "").strip() or "recording"
            page_id = (row.get("PageId") or "").strip() or recording_id
            bucket = recordings.setdefault(
                recording_id,
                {"recordingId": recording_id, "pageId": page_id, "segments": []},
            )
            bucket["segments"].append(
                {
                    "sequence": int(row.get("Sequence") or 0),
                    "startedAt": row.get("StartTime") or "",
                    "endedAt": row.get("EndTime") or "",
                    "eventCount": int(row.get("EventCount") or 0),
                    "compressedBytes": int(row.get("CompressedBytes") or 0),
                    "uncompressedBytes": int(row.get("UncompressedBytes") or 0),
                    "hasFullSnapshot": bool(int(row.get("HasFullSnapshot") or 0)),
                    "objectKey": row.get("ObjectKey") or "",
                    "ref": "",
                }
            )
        out = []
        for recording in recordings.values():
            recording["segments"].sort(key=lambda item: item["sequence"])
            out.append(recording)
        out.sort(key=lambda item: item["recordingId"])
        return {"state": state, "retentionDays": RETENTION_DAYS, "recordings": out}

    def segment_blob(self, object_key: str) -> bytes | None:
        return self._objects.get_bytes(object_key)

    def _rows(self, application: str, session_id: str) -> tuple[bool, list[dict]]:
        application = (application or "").strip()
        session_id = (session_id or "").strip()
        if not application or not session_id:
            return False, []
        try:
            keys = list(self._client.smembers(session_set_key(application, session_id)))
        except Exception as exc:
            logger.warning(
                "rum replay index smembers failed application=%s error_type=%s",
                application,
                type(exc).__name__,
            )
            return False, []
        if not keys:
            return False, []
        try:
            values = self._client.mget(keys)
        except Exception as exc:
            logger.warning(
                "rum replay index mget failed application=%s error_type=%s",
                application,
                type(exc).__name__,
            )
            return False, []
        rows: list[dict] = []
        for raw in values or []:
            row = _decode_index_row(raw)
            if row is not None:
                rows.append(row)
        return True, rows


def _decode_index_row(raw) -> dict | None:
    if not raw:
        return None
    try:
        row = json.loads(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    if isinstance(row, dict):
        return row
    return None
