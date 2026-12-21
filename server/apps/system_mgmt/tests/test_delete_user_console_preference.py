import json
import types

import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.console_mgmt.models import UserPreference
from apps.console_mgmt.services.user_preference import ACTIVE_GROUP
from apps.system_mgmt.models import Group, GroupDataRule, User, UserRule
from apps.system_mgmt.viewset.user_viewset import UserViewSet

pytestmark = pytest.mark.django_db


def _actor(group):
    return types.SimpleNamespace(
        username="delete-admin",
        domain="domain.com",
        locale="en",
        is_superuser=False,
        is_authenticated=True,
        permission={"system-manager": {"user_group-Delete User"}},
        group_list=[{"id": group.id, "name": group.name}],
    )


def test_delete_user_removes_console_preferences():
    group = Group.objects.create(name="group-for-preference-delete")
    user = User.objects.create(
        username="pref-delete-user",
        display_name="偏好用户",
        email="pref-delete@example.com",
        password=make_password("password123"),
        group_list=[group.id],
    )
    other = User.objects.create(
        username="pref-keep-user",
        display_name="保留",
        email="pref-keep@example.com",
        password=make_password("password123"),
        group_list=[group.id],
    )
    rule = GroupDataRule.objects.create(
        name="pref-delete-rule",
        group_id=group.id,
        group_name=group.name,
        rules={},
        app="system_mgmt",
    )
    UserRule.objects.create(username=user.username, domain=user.domain, group_rule=rule)
    UserPreference.objects.create(
        username=user.username,
        domain=user.domain,
        key=ACTIVE_GROUP,
        content={"group_id": str(group.id)},
    )
    UserPreference.objects.create(
        username=other.username,
        domain=other.domain,
        key=ACTIVE_GROUP,
        content={"group_id": str(group.id)},
    )

    request = APIRequestFactory().post(
        "/system_mgmt/api/user/delete_user/",
        {"user_ids": [user.id]},
        format="json",
    )
    force_authenticate(request, user=_actor(group))
    response = UserViewSet.as_view({"post": "delete_user"})(request)

    assert response.status_code == 200
    assert json.loads(response.content) == {"result": True}
    assert UserPreference.objects.filter(username=user.username, domain=user.domain).count() == 0
    assert UserPreference.objects.filter(username=other.username, domain=other.domain).count() == 1
