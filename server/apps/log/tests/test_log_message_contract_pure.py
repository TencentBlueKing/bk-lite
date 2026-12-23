import json
from pathlib import Path

import pytest
import yaml

import apps.log.services.log_event_contract as log_event_contract
from apps.log.services.log_event_contract import (
    normalize_user_logsql_query,
    quote_logsql_field,
    to_logical_event,
    to_logical_field,
    to_logical_json_line,
    to_public_logical_field,
    to_storage_field,
    to_storage_query,
)
from apps.log.services.log_extractor.compiler import compile_system_vector_config

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
PLUGIN_ROOT = REPOSITORY_ROOT / "server/apps/log/support-files/plugins"
LEGACY_MESSAGE_FIELDS = {"_msg", "log_message", "raw_message", "trap_message"}


@pytest.mark.unit
def test_all_builtin_collect_types_declare_one_canonical_message_field():
    collect_type_files = sorted(PLUGIN_ROOT.glob("*/*/collect_type.json"))

    assert len(collect_type_files) == 19
    names = {json.loads(path.read_text())["name"] for path in collect_type_files}
    assert "kafka_subscribe" in names
    for path in collect_type_files:
        attrs = json.loads(path.read_text())["attrs"]
        assert attrs.count("message") == 1, path
        assert LEGACY_MESSAGE_FIELDS.isdisjoint(attrs), path


@pytest.mark.unit
def test_all_builtin_collect_types_declare_server_and_upstream_timestamp_fields():
    collect_type_files = sorted(PLUGIN_ROOT.glob("*/*/collect_type.json"))

    assert len(collect_type_files) == 19
    for path in collect_type_files:
        attrs = json.loads(path.read_text())["attrs"]
        assert attrs.count("timestamp") == 1, path
        assert attrs.count("collect_timestamp") == 1, path


@pytest.mark.unit
def test_builtin_collectors_do_not_emit_legacy_full_message_copies():
    paths = [
        REPOSITORY_ROOT / "agents/webhookd/bk-lite-log-collector.yaml",
        REPOSITORY_ROOT / "deploy/dist/bk-lite-kubernetes-collector/bk-lite-log-collector.yaml",
        REPOSITORY_ROOT / "server/apps/node_mgmt/support-files/collectors/Auditbeat.json",
        REPOSITORY_ROOT / "server/apps/node_mgmt/support-files/collectors/Packetbeat.json",
        REPOSITORY_ROOT / "server/apps/node_mgmt/support-files/collectors/Vector.json",
        REPOSITORY_ROOT / "server/apps/node_mgmt/support-files/collectors/Winlogbeat.json",
        *PLUGIN_ROOT.glob("*/*/*.j2"),
    ]
    forbidden_snippets = (
        ".log_message = .message",
        ".trap_message =",
        "event.Put('_msg'",
        "JSON.stringify(evt)",
        '_msg: ""',
    )

    for path in paths:
        content = path.read_text()
        for snippet in forbidden_snippets:
            assert snippet not in content, f"{path}: {snippet}"


@pytest.mark.unit
def test_system_vector_moves_message_at_the_victoria_logs_adapter_seam():
    config = yaml.safe_load(compile_system_vector_config([]))

    assert list(config["transforms"]) == ["normalize_event", "log_extractors", "prepare_victoria_logs"]
    assert config["transforms"]["log_extractors"]["inputs"] == ["normalize_event"]
    assert config["transforms"]["prepare_victoria_logs"]["inputs"] == ["log_extractors"]
    assert "._msg = del(.message)" in config["transforms"]["prepare_victoria_logs"]["source"]
    assert config["sinks"]["victoria_logs"]["inputs"] == ["prepare_victoria_logs"]


@pytest.mark.unit
def test_system_vector_normalizer_supports_mixed_collector_versions_without_retaining_aliases():
    config = yaml.safe_load(compile_system_vector_config([]))
    source = config["transforms"]["normalize_event"]["source"]

    assert ".message = del(._msg)" in source
    assert ".message = del(.trap_message)" in source
    assert ".source_type = %vector.source_type" in source
    assert ".subject = %nats.subject" in source
    for field in LEGACY_MESSAGE_FIELDS:
        assert f"del(.{field})" in source
    assert "encode_json(.)" not in source


@pytest.mark.unit
def test_victoria_logs_adapter_hides_physical_message_field_without_copying_it():
    assert to_storage_field("message") == "_msg"
    assert to_storage_field("host") == "host"
    assert to_logical_field("_msg") == "message"
    assert to_public_logical_field("_msg") == "message"
    assert to_public_logical_field("@timestamp") is None
    assert to_public_logical_field("_stream_id") is None
    assert to_public_logical_field("_stream") is None
    assert to_public_logical_field("_time") is None
    assert to_public_logical_field("host") == "host"
    assert to_logical_event({"_msg": "hello", "host": "node-1"}) == {"message": "hello", "host": "node-1"}


@pytest.mark.unit
def test_logical_message_wins_during_read_compatibility():
    assert to_logical_event({"message": "canonical", "_msg": "legacy", "log_message": "canonical"}) == {"message": "canonical"}
    assert to_logical_event({"message": None, "_msg": "legacy"}) == {"message": "legacy"}
    assert to_logical_event({"collect_type": "snmp_trap", "message": "raw", "trap_message": "parsed"}) == {
        "collect_type": "snmp_trap",
        "message": "parsed",
    }


@pytest.mark.unit
def test_tail_line_exposes_logical_message_and_preserves_non_json_lines():
    assert json.loads(to_logical_json_line('{"_msg":"hello","host":"node-1"}')) == {"message": "hello", "host": "node-1"}
    assert to_logical_json_line("not-json") == "not-json"


@pytest.mark.unit
def test_query_adapter_maps_only_top_level_logical_message_field_filters():
    query = (
        'message:"error" AND nginx.error.message:* AND note:"message:value" '
        '| extract "<value>" from message | fields _time, message, nginx.error.message'
    )

    assert to_storage_query(query) == (
        '_msg:"error" AND nginx.error.message:* AND note:"message:value" ' '| extract "<value>" from _msg | fields _time, _msg, nginx.error.message'
    )
    assert to_storage_query("message error") == "message error"


@pytest.mark.unit
def test_quote_logsql_field_only_quotes_special_names():
    assert quote_logsql_field("agent.name") == "agent.name"
    assert quote_logsql_field("_msg") == "_msg"
    assert quote_logsql_field("@metadata.beat") == '"@metadata.beat"'


@pytest.mark.unit
def test_normalize_user_logsql_query_completes_empty_filters_and_quotes_special_fields():
    assert normalize_user_logsql_query("agent.name:") == "agent.name:*"
    assert normalize_user_logsql_query("message:") == "message:*"
    assert normalize_user_logsql_query("@metadata.beat:") == '"@metadata.beat":*'
    assert normalize_user_logsql_query('@metadata.beat:"packetbeat"') == '"@metadata.beat":"packetbeat"'
    assert normalize_user_logsql_query("host:web AND agent.name:") == "host:web AND agent.name:*"
    assert normalize_user_logsql_query('message:"Packetbeat network flow"') == 'message:"Packetbeat network flow"'
    assert normalize_user_logsql_query("_stream_id:") == "_stream_id:"
    assert normalize_user_logsql_query("_stream:") == "_stream:"


@pytest.mark.unit
def test_bare_severity_query_also_matches_level_field():
    assert normalize_user_logsql_query("ERROR") == "(level:ERROR OR ERROR)"
    assert normalize_user_logsql_query("error") == "(level:ERROR OR error)"
    assert normalize_user_logsql_query("level:ERROR") == "level:ERROR"
    assert normalize_user_logsql_query("ERROR timeout") == "ERROR timeout"
    assert normalize_user_logsql_query("*") == "*"
    assert normalize_user_logsql_query("host:web") == "host:web"


@pytest.mark.unit
def test_normalize_user_logsql_query_matches_colonless_word_once(monkeypatch):
    assert normalize_user_logsql_query("host:web") == "host:web"
    assert normalize_user_logsql_query('message:"a|b"') == 'message:"a|b"'
    assert normalize_user_logsql_query("agent.name:") == "agent.name:*"

    word = "a" * 4000
    calls = {"count": 0}
    pattern = log_event_contract.UNQUOTED_LOGSQL_FIELD

    class _CountingPattern:
        def match(self, *args, **kwargs):
            calls["count"] += 1
            return pattern.match(*args, **kwargs)

    monkeypatch.setattr(log_event_contract, "UNQUOTED_LOGSQL_FIELD", _CountingPattern())

    assert normalize_user_logsql_query(word) == word
    assert calls["count"] == 1
