import pytest

from apps.alerts.open_api.auth import AlertsOpenAPIContext
from apps.base.tests.factories import UserFactory
from apps.cmdb.open_api.auth import CMDBOpenAPIContext
from apps.system_mgmt.models import Group


@pytest.mark.django_db
def test_cmdb_and_alerts_gateway_auth_accept_expanded_org_list():
    parent = Group.objects.create(name="expanded-parent", parent_id=0)
    child = Group.objects.create(name="expanded-child", parent_id=parent.id)
    user = UserFactory(group_list=[parent.id, child.id])
    user_info = {"user": user.username, "domain": user.domain, "include_children": True}
    team_ids = [parent.id, child.id]

    cmdb = CMDBOpenAPIContext.from_gateway(user_info=user_info, team_ids=team_ids)
    alerts = AlertsOpenAPIContext.from_gateway(user_info=user_info, team_ids=team_ids)

    assert cmdb.team_id == parent.id
    assert cmdb.org_ids == (parent.id, child.id)
    assert cmdb.include_children is True
    assert alerts.team_id == parent.id
    assert alerts.org_ids == (parent.id, child.id)
    assert alerts.include_children is True
