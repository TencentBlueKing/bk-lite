from unittest.mock import MagicMock, patch

import pytest
from rest_framework.test import APIClient

from apps.base.tests.factories import UserFactory
from apps.system_mgmt.models import App, Role
from apps.system_mgmt.models.user import User as SystemUser


@pytest.fixture
def make_client(db):
    """返回一个工厂：按 username 创建用户并返回其已认证的 APIClient。"""

    def _make(username, domain="domain.com", **kw):
        user = UserFactory(username=username, domain=domain, **kw)
        client = APIClient()
        client.force_authenticate(user=user)
        return user, client

    return _make


def seed_visible_apps(username, domain="domain.com", app_specs=None):
    """为 get_client 建同名 system_mgmt.User、角色和 App。返回已创建的 App 列表。"""
    created = []
    role_ids = []
    for spec in app_specs or []:
        app = App.objects.create(**spec)
        created.append(app)
        role = Role.objects.create(name=f"{username}-{app.name}", app=app.name, menu_list=[])
        role_ids.append(role.id)
    SystemUser.objects.create(
        username=username,
        password="x",
        display_name=username,
        email=f"{username}@example.com",
        domain=domain,
        role_list=role_ids,
        group_list=[],
    )
    return created


@pytest.fixture
def user_client(make_client):
    """默认用户 alice + 已认证 client。"""
    return make_client("alice")


@pytest.fixture
def passthrough_license():
    """企业版 license 过滤改为原样返回，避免无 license 时内置应用被摘掉。"""
    mock_mod = MagicMock()
    mock_mod.filter_clients_by_license.side_effect = lambda data: data
    with patch.dict("sys.modules", {"apps.core.enterprise.license_filter": mock_mod}):
        yield
