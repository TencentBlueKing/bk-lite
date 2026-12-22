from unittest.mock import patch

import pytest

from apps.system_mgmt.services.notification_recipients import get_users_by_organizations


@pytest.mark.parametrize("ids", [None, "", " , ", "invalid", [0], [-1], [False], {"id": 7}])
def test_invalid_scope_stops_before_access_lookup(ids):
    with patch("apps.system_mgmt.services.notification_recipients.SystemMgmt") as client:
        assert get_users_by_organizations({"current_team": 7}, ids) == []
        client.assert_not_called()


@pytest.mark.parametrize(
    "result",
    [None, {}, {"result": False, "data": [7]}, {"result": True, "data": ["bad"]}, {"result": True, "data": [9]}],
)
def test_failed_or_disjoint_access_lookup_never_queries_users(result):
    actor = {"current_team": 7, "username": "test"}
    with patch("apps.system_mgmt.services.notification_recipients.SystemMgmt") as client:
        lookup = client.return_value.get_assignable_groups
        lookup.return_value = result
        assert get_users_by_organizations(actor, "7,8") == []
        lookup.assert_called_once_with(actor)
