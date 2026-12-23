"""公开工具的模型参数、实例注入和连接前确认。全程只使用本地替身。"""

from unittest.mock import patch

import pytest
from langchain_core.tools import StructuredTool

from apps.opspilot.metis.llm.tools import elasticsearch, mysql, redis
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
