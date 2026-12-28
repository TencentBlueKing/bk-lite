"""console_mgmt 用户应用配置接口的生产规格测试。

规格要点（UserAppSetViewSet）：
- 标准 CRUD（list/create/retrieve/update/destroy）全部 405，强制走自定义动作；
- current_user_apps：无配置返回空列表；有配置则按 ID 回填当前可见卡片；
- configure_user_apps：只写入有序整数 ID；缺 app_config_list / 缺 id / 非法结构返回 400。
"""

from unittest.mock import patch

import pytest

from apps.console_mgmt.models import UserAppSet
from apps.console_mgmt.tests.conftest import seed_visible_apps
from apps.system_mgmt.models import App
from apps.system_mgmt.models.user import User as SystemUser

pytestmark = [pytest.mark.django_db, pytest.mark.integration]

BASE = "/api/v1/console_mgmt/user_app_sets/"


class TestDisabledCrud:
    @pytest.mark.parametrize(
        "method,path",
        [
            ("get", BASE),  # list
            ("post", BASE),  # create
            ("get", f"{BASE}1/"),  # retrieve
            ("put", f"{BASE}1/"),  # update
            ("patch", f"{BASE}1/"),  # partial_update
            ("delete", f"{BASE}1/"),  # destroy
        ],
    )
    def test_标准_crud_全部_405(self, user_client, method, path):
        _, client = user_client
        resp = getattr(client, method)(path)
        assert resp.status_code == 405


class TestCurrentUserApps:
    def test_无配置返回空列表(self, user_client):
        _, client = user_client
        resp = client.get(f"{BASE}current_user_apps/")
        body = resp.json()
        assert body["result"] is True
        assert body["data"] == []

    def test_按保存顺序回填可见应用卡片(self, make_client, passthrough_license):
        alice, ac = make_client("alice")
        apps = seed_visible_apps(
            "alice",
            app_specs=[
                {"name": "monitor", "display_name": "Monitor", "url": "/monitor/", "is_build_in": True},
                {"name": "cmdb", "display_name": "CMDB", "url": "/cmdb/", "is_build_in": True},
            ],
        )
        UserAppSet.objects.create(
            username="alice",
            domain="domain.com",
            app_config_list=[apps[1].id, apps[0].id],
        )
        resp = ac.get(f"{BASE}current_user_apps/")
        data = resp.json()["data"]
        assert [item["name"] for item in data] == ["cmdb", "monitor"]
        assert [item["index"] for item in data] == [0, 1]
        assert data[0]["id"] == apps[1].id
        assert data[1]["url"] == "/monitor/"

    def test_旧整卡按id回填最新字段且不回写(self, make_client, passthrough_license):
        user, client = make_client("alice")
        apps = seed_visible_apps(
            "alice",
            app_specs=[
                {
                    "name": "portal-new",
                    "display_name": "Portal Next",
                    "description": "new description",
                    "url": "/portal/new",
                    "icon": "new-icon",
                    "is_build_in": False,
                    "tags": ["new-tag"],
                },
            ],
        )
        snapshot = [
            {
                "id": apps[0].id,
                "name": "portal-old",
                "is_build_in": False,
                "display_name": "stale",
                "description": "old",
                "url": "/portal/old",
                "icon": "old-icon",
                "tags": ["stale"],
            }
        ]
        obj = UserAppSet.objects.create(
            username="alice",
            domain="domain.com",
            app_config_list=snapshot,
        )
        resp = client.get(f"{BASE}current_user_apps/")
        item = resp.json()["data"][0]
        assert item["id"] == apps[0].id
        assert item["name"] == "portal-new"
        assert item["display_name"] == "Portal Next"
        assert item["description"] == "new description"
        assert item["url"] == "/portal/new"
        assert item["icon"] == "new-icon"
        assert item["tags"] == ["new-tag"]
        obj.refresh_from_db()
        assert obj.app_config_list == snapshot

    def test_旧整卡缺少或无法解析id时跳过该项(self, make_client):
        _, client = make_client("alice")
        missing, invalid, kept = seed_visible_apps(
            "alice",
            app_specs=[
                {"name": "missing-id", "display_name": "Missing", "url": "/missing/", "is_build_in": False},
                {"name": "invalid-id", "display_name": "Invalid", "url": "/invalid/", "is_build_in": False},
                {"name": "kept", "display_name": "Kept", "url": "/kept/", "is_build_in": False},
            ],
        )
        UserAppSet.objects.create(
            username="alice",
            domain="domain.com",
            app_config_list=[
                {"name": missing.name},
                {"id": "not-an-id", "name": invalid.name},
                {"id": kept.id, "name": kept.name},
            ],
        )
        resp = client.get(f"{BASE}current_user_apps/")
        body = resp.json()
        assert body["result"] is True
        assert [(item["id"], item["index"]) for item in body["data"]] == [(kept.id, 0)]

    def test_自定义应用回填最新url(self, make_client):
        user, client = make_client("alice")
        apps = seed_visible_apps(
            "alice",
            app_specs=[
                {
                    "name": "test",
                    "display_name": "Test",
                    "url": "/custom/new",
                    "is_build_in": False,
                }
            ],
        )
        UserAppSet.objects.create(
            username="alice",
            domain="domain.com",
            app_config_list=[
                {
                    "id": apps[0].id,
                    "name": "test",
                    "is_build_in": False,
                    "url": "/custom/old",
                }
            ],
        )
        resp = client.get(f"{BASE}current_user_apps/")
        item = resp.json()["data"][0]
        assert item["name"] == "test"
        assert item["url"] == "/custom/new"
        assert item["is_build_in"] is False

    def test_不可见ID不返回(self, make_client, passthrough_license):
        user, client = make_client("alice")
        visible = seed_visible_apps(
            "alice",
            app_specs=[{"name": "cmdb", "display_name": "CMDB", "url": "/cmdb/", "is_build_in": True}],
        )
        hidden = App.objects.create(name="monitor", display_name="Monitor", url="/monitor/", is_build_in=True)
        UserAppSet.objects.create(
            username="alice",
            domain="domain.com",
            app_config_list=[hidden.id, visible[0].id],
        )
        resp = client.get(f"{BASE}current_user_apps/")
        data = resp.json()["data"]
        assert [item["name"] for item in data] == ["cmdb"]
        assert hidden.id not in {item["id"] for item in data}

    def test_过滤后只剩ops_console返回该卡片(self, make_client):
        user, client = make_client("alice")
        console = App.objects.create(name="ops-console", display_name="Console", url="/ops-console/home", is_build_in=True)
        hidden = App.objects.create(name="cmdb", display_name="CMDB", url="/cmdb/", is_build_in=True)
        SystemUser.objects.create(
            username="alice",
            password="x",
            display_name="alice",
            email="alice@example.com",
            domain="domain.com",
            role_list=[],
            group_list=[],
        )
        UserAppSet.objects.create(
            username="alice",
            domain="domain.com",
            app_config_list=[hidden.id, console.id],
        )
        resp = client.get(f"{BASE}current_user_apps/")
        data = resp.json()["data"]
        assert len(data) == 1
        assert data[0]["name"] == "ops-console"
        assert data[0]["index"] == 0

    def test_get_client失败时接口失败(self, make_client):
        user, client = make_client("alice")
        App.objects.create(name="monitor", display_name="Monitor", url="/monitor/", is_build_in=True)
        UserAppSet.objects.create(
            username="alice",
            domain="domain.com",
            app_config_list=[1],
        )
        resp = client.get(f"{BASE}current_user_apps/")
        body = resp.json()
        assert body["result"] is False
        assert body.get("data") != []
        assert "User not found" in str(body.get("message", ""))

    def test_社区版无license过滤模块时加载成功(self, make_client):
        user, client = make_client("alice")
        apps = seed_visible_apps(
            "alice",
            app_specs=[{"name": "monitor", "display_name": "Monitor", "url": "/monitor/", "is_build_in": True}],
        )
        UserAppSet.objects.create(
            username="alice",
            domain="domain.com",
            app_config_list=[apps[0].id],
        )
        with patch.dict("sys.modules", {"apps.core.enterprise.license_filter": None}):
            resp = client.get(f"{BASE}current_user_apps/")
        body = resp.json()
        assert body["result"] is True
        assert body["data"][0]["name"] == "monitor"


class TestConfigureUserApps:
    def test_缺少参数返回_400(self, user_client):
        _, client = user_client
        resp = client.post(f"{BASE}configure_user_apps/", data={}, format="json")
        assert resp.status_code == 400

    def test_保存整卡后库里只有整数ID列表(self, make_client):
        alice, ac = make_client("alice")
        monitor = App.objects.create(name="cmdb", display_name="CMDB", url="/cmdb/")
        other = App.objects.create(name="monitor", display_name="Monitor", url="/monitor/")
        resp = ac.post(
            f"{BASE}configure_user_apps/",
            data={
                "app_config_list": [
                    {"id": monitor.id, "name": "cmdb", "url": "/cmdb/"},
                    {"id": other.id, "name": "monitor"},
                ]
            },
            format="json",
        )
        assert resp.json()["result"] is True
        obj = UserAppSet.objects.get(username="alice", domain="domain.com")
        assert obj.app_config_list == [monitor.id, other.id]

        ac.post(
            f"{BASE}configure_user_apps/",
            data={"app_config_list": [{"id": other.id, "name": "monitor"}]},
            format="json",
        )
        assert UserAppSet.objects.filter(username="alice", domain="domain.com").count() == 1
        obj.refresh_from_db()
        assert obj.app_config_list == [other.id]

    def test_字符串ID保存为整数(self, make_client):
        alice, ac = make_client("alice")
        app = App.objects.create(name="monitor", display_name="Monitor", url="/monitor/")
        resp = ac.post(
            f"{BASE}configure_user_apps/",
            data={"app_config_list": [{"id": str(app.id), "name": "monitor"}]},
            format="json",
        )
        assert resp.status_code == 200
        obj = UserAppSet.objects.get(username="alice", domain="domain.com")
        assert obj.app_config_list == [app.id]
        assert isinstance(obj.app_config_list[0], int)

    def test_重复ID只保留先出现的(self, make_client):
        alice, ac = make_client("alice")
        first = App.objects.create(name="cmdb", display_name="CMDB", url="/cmdb/")
        second = App.objects.create(name="monitor", display_name="Monitor", url="/monitor/")
        ac.post(
            f"{BASE}configure_user_apps/",
            data={
                "app_config_list": [
                    {"id": first.id},
                    {"id": second.id},
                    {"id": first.id},
                ]
            },
            format="json",
        )
        obj = UserAppSet.objects.get(username="alice", domain="domain.com")
        assert obj.app_config_list == [first.id, second.id]

    def test_空列表允许写入(self, make_client):
        alice, ac = make_client("alice")
        resp = ac.post(
            f"{BASE}configure_user_apps/",
            data={"app_config_list": []},
            format="json",
        )
        assert resp.status_code == 200
        obj = UserAppSet.objects.get(username="alice", domain="domain.com")
        assert obj.app_config_list == []

    def test_缺少id返回_400(self, user_client):
        _, client = user_client
        resp = client.post(
            f"{BASE}configure_user_apps/",
            data={"app_config_list": [{"name": "monitor", "is_build_in": True}]},
            format="json",
        )
        assert resp.status_code == 400
        body = resp.json()
        assert body["result"] is False
        assert UserAppSet.objects.filter(username="alice").count() == 0

    def test_id无法解析返回_400(self, user_client):
        _, client = user_client
        resp = client.post(
            f"{BASE}configure_user_apps/",
            data={"app_config_list": [{"id": "not-an-id"}]},
            format="json",
        )
        assert resp.status_code == 400
        assert UserAppSet.objects.filter(username="alice").count() == 0

    def test_非列表类型_app_config_list_返回_400(self, user_client):
        _, client = user_client
        resp = client.post(
            f"{BASE}configure_user_apps/",
            data={"app_config_list": {"id": 1}},
            format="json",
        )
        assert resp.status_code == 400
        assert UserAppSet.objects.filter(username="alice").count() == 0

    def test_条目为非字典类型时返回_400(self, user_client):
        _, client = user_client
        resp = client.post(
            f"{BASE}configure_user_apps/",
            data={"app_config_list": ["not-a-dict", 42]},
            format="json",
        )
        assert resp.status_code == 400
        assert UserAppSet.objects.filter(username="alice").count() == 0

    def test_合法载荷通过校验后正常写库(self, make_client):
        alice, ac = make_client("alice")
        app = App.objects.create(name="monitor", display_name="Monitor", url="/monitor/")
        valid_item = {
            "id": app.id,
            "name": "monitor",
            "is_build_in": True,
            "visible": True,
            "order": 1,
            "description": "监控平台",
            "tags": ["tag.ops"],
            "url": "/monitor/",
            "logo": "monitor.png",
        }
        resp = ac.post(
            f"{BASE}configure_user_apps/",
            data={"app_config_list": [valid_item]},
            format="json",
        )
        assert resp.status_code == 200
        assert resp.json()["result"] is True
        obj = UserAppSet.objects.get(username="alice", domain="domain.com")
        assert obj.app_config_list == [app.id]
