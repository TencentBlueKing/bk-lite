"""分阶段耗时：默认不记，打开后 tree / auth / db 能被压测脚本读到。"""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from apps.core.utils.permission_utils import get_permission_rules
from apps.core.utils.request_stages import begin_stages, end_stages, note_auth, server_timing_header, stage
from apps.system_mgmt.utils.group_utils import GroupUtils

pytestmark = pytest.mark.unit

_BENCH_PATH = Path(__file__).resolve().parents[3] / "scripts" / "perf" / "org_scope_bench.py"


def _bench():
    spec = importlib.util.spec_from_file_location("org_scope_bench", _BENCH_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class _Rows:
    def values_list(self, *args):
        return [(1, None), (2, 1)]


def test_stage_is_noop_until_a_request_starts():
    with stage("tree"):
        note_auth(hit=False)
    assert server_timing_header() == ""


def test_auth_miss_stays_miss():
    token = begin_stages()
    try:
        with stage("auth"):
            note_auth(hit=False)
            note_auth(hit=True)
        header = server_timing_header()
    finally:
        end_stages(token)
    assert 'desc="miss"' in header


def test_descendant_walk_records_tree(monkeypatch):
    monkeypatch.setattr(GroupUtils, "_group_relation_queryset", staticmethod(lambda include_deleted=False: _Rows()))
    token = begin_stages()
    try:
        ids = GroupUtils.get_group_with_descendants(1)
        header = server_timing_header()
    finally:
        end_stages(token)
    assert set(ids) == {1, 2}
    assert header.startswith("tree;dur=")


def test_permission_cache_hit_keeps_rules_and_marks_hit(monkeypatch):
    rules = {"instance": [1474]}
    monkeypatch.setattr("apps.core.utils.permission_utils.get_user_permission_version", lambda *args, **kwargs: 1)
    monkeypatch.setattr("apps.core.utils.permission_utils.get_cached_permission_rules", lambda **kwargs: rules)
    user = SimpleNamespace(username="perf_scope_user", domain="domain.com")
    token = begin_stages()
    try:
        loaded = get_permission_rules(user, 1474, "alarm", "Alarms-View", include_children=True)
        header = server_timing_header()
    finally:
        end_stages(token)
    assert loaded is rules
    assert "auth;dur=" in header
    assert 'desc="hit"' in header


def test_permission_cache_miss_marks_miss(monkeypatch):
    stored = {"instance": [1474]}

    class _Client:
        def get_user_rules_by_app(self, *args, **kwargs):
            return stored

    monkeypatch.setattr("apps.core.utils.permission_utils.get_user_permission_version", lambda *args, **kwargs: 1)
    monkeypatch.setattr("apps.core.utils.permission_utils.get_cached_permission_rules", lambda **kwargs: None)
    monkeypatch.setattr(
        "apps.core.utils.permission_utils.set_rules_module_params",
        lambda *args, **kwargs: ("alarm", "", _Client(), "Alarms-View"),
    )
    monkeypatch.setattr("apps.core.utils.permission_utils.set_cached_permission_rules", lambda **kwargs: True)
    user = SimpleNamespace(username="perf_scope_user", domain="domain.com")
    token = begin_stages()
    try:
        loaded = get_permission_rules(user, 1474, "alarm", "Alarms-View")
        header = server_timing_header()
    finally:
        end_stages(token)
    assert loaded == stored
    assert 'desc="miss"' in header


def test_bench_parser_reads_stage_header():
    parsed = _bench().parse_server_timing('tree;dur=1.5, auth;dur=2.0;desc="miss", db;dur=3.0;desc="q=4"')
    assert parsed.durations["tree"] == 1.5
    assert parsed.durations["auth"] == 2.0
    assert parsed.durations["db"] == 3.0
    assert parsed.db_count == 4
