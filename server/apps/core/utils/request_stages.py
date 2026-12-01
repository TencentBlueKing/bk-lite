import os
import time
from contextlib import contextmanager
from contextvars import ContextVar

_state: ContextVar = ContextVar("request_stage_state", default=None)


class _StageState:
    def __init__(self):
        self.durations = {}
        self.auth = None
        self.db_seconds = 0.0
        self.db_count = 0


def stage_timing_enabled():
    return os.getenv("REQUEST_STAGE_TIMING", "").strip().lower() in {"1", "true", "yes"}


def begin_stages():
    return _state.set(_StageState())


def end_stages(token):
    _state.reset(token)


def _current():
    return _state.get()


@contextmanager
def stage(name):
    state = _current()
    if state is None:
        yield
        return
    started = time.perf_counter()
    try:
        yield
    finally:
        state.durations[name] = state.durations.get(name, 0.0) + (time.perf_counter() - started)


def note_auth(hit):
    state = _current()
    if state is None or state.auth == "miss":
        return
    state.auth = "hit" if hit else "miss"


def record_query(seconds):
    state = _current()
    if state is None:
        return
    state.db_count += 1
    state.db_seconds += seconds


def server_timing_header():
    state = _current()
    if state is None:
        return ""
    parts = []
    if "tree" in state.durations:
        parts.append(f"tree;dur={state.durations['tree'] * 1000:.1f}")
    if "auth" in state.durations:
        desc = f';desc="{state.auth}"' if state.auth else ""
        parts.append(f"auth;dur={state.durations['auth'] * 1000:.1f}{desc}")
    parts.append(f'db;dur={state.db_seconds * 1000:.1f};desc="q={state.db_count}"')
    return ", ".join(parts)


def stage_log_text():
    state = _current()
    if state is None:
        return ""
    pieces = []
    if "tree" in state.durations:
        pieces.append(f"tree={state.durations['tree'] * 1000:.1f}")
    if "auth" in state.durations:
        pieces.append(f"auth={state.durations['auth'] * 1000:.1f};{state.auth or ''}")
    pieces.append(f"db={state.db_seconds * 1000:.1f};q={state.db_count}")
    return ",".join(pieces)
