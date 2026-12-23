"""公开工具的模型参数、实例注入和连接前确认。全程只使用本地替身。"""

import json
from unittest.mock import MagicMock, patch

import pytest
from langchain_core.tools import StructuredTool

from apps.opspilot.metis.llm.tools import elasticsearch, mysql, oracle, redis
from apps.opspilot.metis.llm.tools.elasticsearch import documents
from apps.opspilot.metis.llm.tools.redis import string

pytestmark = pytest.mark.unit


def test_ordered_catalog_keeps_helpers_but_does_not_publish_batch_operations():
    assert mysql.__all__[:3] == ["CONSTRUCTOR_PARAMS", "get_current_database_info", "list_mysql_databases"]
    assert "calculate_percentage" in mysql.__all__
    assert not hasattr(mysql, "execute_safe_select_batch")
    for module in (mysql, redis, elasticsearch):
        exposed = {name for name, value in vars(module).items() if isinstance(value, StructuredTool)}
        assert exposed == {name for name in module.__all__ if isinstance(getattr(module, name), StructuredTool)}


def test_binary_tool_routes_injected_config_without_exposing_client_to_model():
    assert list(redis.redis_get.args) == ["key", "instance_name", "instance_id"]
    instances = [{"name": "a", "url": "redis://first.invalid"}, {"name": "b", "url": "redis://second.invalid"}]
    config = {"configurable": {"redis_instances": instances}}
    with patch.object(string, "get_binary_redis_connection_from_item") as connect:
        connect.return_value.get.return_value = b"\xff"
        response = redis.redis_get.invoke({"key": "k", "instance_name": "b"}, config=config)
    connect.assert_called_once()
    assert connect.call_args.args[0]["config"]["host"] == "second.invalid"
    assert response["data"] == {"key": "k", "value": "ff", "encoding": "hex", "is_binary": True, "byte_length": 1}


def test_document_delete_checks_confirmation_before_opening_client():
    payload = {"index": "sample", "doc_id": "42"}
    with patch.object(documents, "get_es_client") as connect:
        result = elasticsearch.es_delete_document.invoke(payload)
        assert result["error_type"] == "confirmation_required"
        connect.assert_not_called()
        connect.return_value.delete.return_value = {"result": "deleted"}
        result = elasticsearch.es_delete_document.invoke({**payload, "confirm": True, "instance_id": "one"})
        assert connect.call_args.kwargs["instance_id"] == "one"
        connect.return_value.delete.assert_called_once_with(index="sample", id="42", refresh=False)
        assert result["data"] == {"result": "deleted"}


def test_mysql_table_metrics_uses_each_instances_default_database_and_closes_both_connections():
    assert list(mysql.get_table_metrics.args) == ["database", "instance_name", "instance_id"]
    instances = [{"name": name, "host": f"{name}.invalid", "database": name} for name in ("east", "west")]
    config = {"configurable": {"mysql_instances": instances}}
    east, west = MagicMock(), MagicMock()
    with (
        patch.object(mysql.utils, "get_mysql_connection_from_item", side_effect=[east, west]),
        patch.object(mysql.monitoring, "execute_readonly_query", return_value=[]) as read,
    ):
        result = json.loads(mysql.get_table_metrics.invoke({}, config=config))
    assert [(call.args[0], call.args[2]) for call in read.call_args_list] == [(east, ("east",)), (west, ("west",))]
    assert [row["data"]["database"] for row in result["results"]] == ["east", "west"]
    east.close.assert_called_once_with()
    west.close.assert_called_once_with()


def test_oracle_tables_keep_positional_schema_and_target_and_release_connection_on_error():
    assert list(oracle.list_oracle_tables.args) == ["db_schema", "instance_name", "instance_id"]
    instances = [{"id": name, "host": f"{name}.invalid"} for name in ("east", "west")]
    config = {"configurable": {"oracle_instances": instances}}
    failure = RuntimeError("offline")
    with (
        patch.object(oracle.utils, "get_oracle_connection_from_item") as connect,
        patch.object(oracle.resources, "execute_readonly_query", side_effect=failure),
        pytest.raises(RuntimeError) as raised,
    ):
        oracle.list_oracle_tables.func("sales", None, "west", config)
    assert raised.value is failure
    assert connect.call_args.args[0]["config"]["host"] == "west.invalid"
    connect.return_value.close.assert_called_once_with()
