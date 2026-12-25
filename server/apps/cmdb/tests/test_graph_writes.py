"""两个图驱动共用写入顺序，但各自解释唯一值的缺失。"""

import pytest

from apps.cmdb.graph.falkordb import FalkorDBClient
from apps.cmdb.graph.neo4j import Neo4jClient
from apps.core.exceptions.base_app_exception import BaseAppException


@pytest.mark.parametrize("driver", [Neo4jClient, FalkorDBClient])
def test_batch_create_checks_successful_rows_in_order_and_reports_partial_failure(driver, monkeypatch):
    def create(self, label, item, rules, existing, operator, attrs):
        self.check_unique_attr(item, rules["is_only"], existing)
        return {"name": item["name"], "_creator": operator}

    monkeypatch.setattr(driver, "_create_entity", create)
    client = object.__new__(driver)
    existing = []
    data = [{"name": "a"}, {"name": "a"}, {"name": "b"}]
    results = client.batch_create_entity("host", data, {"is_only": {"name": "名称"}}, existing, "user")
    assert existing == [{"name": "a", "_creator": "user"}, {"name": "b", "_creator": "user"}]
    assert results[0] == {"success": True, "data": existing[0], "message": ""}
    assert results[1]["data"] is data[1]
    assert results[1]["message"].startswith("article 2 data, ")
    assert results[1]["success"] is False
    assert results[2] == {"success": True, "data": existing[1], "message": ""}


@pytest.mark.parametrize("driver", [Neo4jClient, FalkorDBClient])
def test_missing_required_field_is_ignored_only_for_partial_update(driver):
    client = object.__new__(driver)
    required = {"count": "数量"}
    client.check_required_attr({}, required, is_update=True)
    with pytest.raises(BaseAppException, match="数量 is empty"):
        client.check_required_attr({}, required)
    with pytest.raises(BaseAppException, match="数量 is empty"):
        client.check_required_attr({"count": 0}, required, is_update=True)


def test_missing_unique_property_remains_driver_specific():
    FalkorDBClient.check_unique_attr({}, {"name": "名称"}, [{}])
    with pytest.raises(KeyError, match="name"):
        Neo4jClient.check_unique_attr({}, {"name": "名称"}, [{}])
