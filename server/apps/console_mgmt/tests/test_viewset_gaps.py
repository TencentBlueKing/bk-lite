"""console_mgmt viewset / serializer 覆盖补缺。

补已存在 URL 测试未覆盖的分支：
- NotificationViewSet.mark_batch_as_read（空/有 ids、混合新旧行）；
- destroy 软删除返回 {"result": True}；
- NotificationSerializer.get_is_read 从 annotate 取值 / 缺省 False；
- UserAppSetViewSet.current_user_apps 内置应用翻译 description/tags 分支。
"""
import pydantic.root_model  # noqa
import pytest

from apps.console_mgmt.models import Notification, NotificationRead, UserAppSet
from apps.console_mgmt.serializers import NotificationSerializer
from apps.console_mgmt.tests.conftest import seed_visible_apps
from apps.console_mgmt.tests.factories import NotificationFactory

pytestmark = [pytest.mark.django_db, pytest.mark.integration]

BASE = "/api/v1/console_mgmt/notifications/"
APP_BASE = "/api/v1/console_mgmt/user_app_sets/"


def _data(resp):
    return resp.json().get("data", resp.json())


class TestMarkBatchAsRead:
    def test_空ids返回400(self, user_client):
        _, client = user_client
        resp = client.post(f"{BASE}mark_batch_as_read/", data={"ids": []}, format="json")
        assert resp.status_code == 400
        assert resp.json()["result"] is False

    def test_批量标记新通知为已读(self, user_client):
        user, client = user_client
        n1 = NotificationFactory()
        n2 = NotificationFactory()
        resp = client.post(f"{BASE}mark_batch_as_read/", data={"ids": [n1.id, n2.id]}, format="json")
        assert resp.status_code == 200
        assert resp.json()["result"] is True
        assert NotificationRead.objects.filter(user=user, notification_id=n1.id, is_read=True).exists()
        assert NotificationRead.objects.filter(user=user, notification_id=n2.id, is_read=True).exists()

    def test_批量标记混合既有未读行与新行(self, user_client):
        user, client = user_client
        n_existing = NotificationFactory()
        n_new = NotificationFactory()
        # 预置一条 is_read=False 的已存在行
        NotificationRead.objects.create(notification=n_existing, user=user, is_read=False)
        resp = client.post(f"{BASE}mark_batch_as_read/", data={"ids": [n_existing.id, n_new.id]}, format="json")
        assert resp.status_code == 200
        existing = NotificationRead.objects.get(user=user, notification_id=n_existing.id)
        assert existing.is_read is True
        assert NotificationRead.objects.filter(user=user, notification_id=n_new.id, is_read=True).exists()


class TestDestroySoftDelete:
    def test_destroy返回result_true并软删除(self, user_client):
        user, client = user_client
        n = NotificationFactory()
        resp = client.delete(f"{BASE}{n.id}/")
        assert resp.status_code == 200
        assert resp.json()["result"] is True
        # 软删除：通知本身仍在，仅 NotificationRead.is_deleted=True
        assert Notification.objects.filter(id=n.id).exists()
        assert NotificationRead.objects.filter(user=user, notification=n, is_deleted=True).exists()


class TestNotificationSerializerIsRead:
    def test_无annotate默认未读(self):
        n = NotificationFactory()
        data = NotificationSerializer(n).data
        assert data["is_read"] is False

    def test_有user_is_read_annotate取该值(self):
        n = NotificationFactory()
        # 模拟 annotate 注入的属性
        n.user_is_read = True
        data = NotificationSerializer(n).data
        assert data["is_read"] is True


class TestCurrentUserAppsTranslation:
    def test_内置应用翻译description与tags(self, make_client, passthrough_license):
        user, client = make_client("transuser", locale="zh-CN")
        apps = seed_visible_apps(
            user.username,
            domain=user.domain,
            app_specs=[
                {
                    "name": "monitor",
                    "display_name": "监控",
                    "url": "/monitor/view",
                    "description": "app.monitor",
                    "is_build_in": True,
                    "tags": ["tag.quick_search", "tag.unknown"],
                }
            ],
        )
        UserAppSet.objects.create(
            username=user.username,
            domain=user.domain,
            app_config_list=[
                {"id": apps[0].id, "name": "monitor", "is_build_in": True, "description": "old", "tags": ["stale"]},
            ],
        )
        resp = client.get(f"{APP_BASE}current_user_apps/")
        assert resp.status_code == 200
        data = _data(resp)
        assert len(data) == 1
        item = data[0]
        assert item["description"] == "用于实时监测和管理系统运行状态的平台，提供数据可视化、告警通知、性能分析等功能，帮助快速定位问题，保障业务稳定"
        assert item["tags"] == ["快速检索", "tag.unknown"]

    def test_内置应用翻译display_name(self, make_client, passthrough_license):
        user, client = make_client("namedisplay", locale="zh-Hans")
        apps = seed_visible_apps(
            user.username,
            domain=user.domain,
            app_specs=[
                {
                    "name": "alarm",
                    "display_name": "Alarm",
                    "url": "/alarm",
                    "is_build_in": True,
                    "tags": [],
                }
            ],
        )
        UserAppSet.objects.create(
            username=user.username,
            domain=user.domain,
            app_config_list=[
                {"id": apps[0].id, "name": "alarm", "is_build_in": True, "display_name": "Alarm", "description": "old"},
            ],
        )
        resp = client.get(f"{APP_BASE}current_user_apps/")
        assert resp.status_code == 200
        item = _data(resp)[0]
        assert item["display_name"] == "告警中心"

    def test_内置应用入口url跟随App表刷新(self, make_client, passthrough_license):
        user, client = make_client("apmentry")
        apps = seed_visible_apps(
            user.username,
            domain=user.domain,
            app_specs=[
                {
                    "name": "apm",
                    "display_name": "APM",
                    "url": "/apm/home",
                    "icon": "monitor",
                    "is_build_in": True,
                    "tags": ["tag.apm_integration"],
                }
            ],
        )
        UserAppSet.objects.create(
            username=user.username,
            domain=user.domain,
            app_config_list=[
                {
                    "id": apps[0].id,
                    "name": "apm",
                    "is_build_in": True,
                    "url": "/apm/services",
                    "icon": "old-icon",
                    "tags": ["stale"],
                },
            ],
        )
        resp = client.get(f"{APP_BASE}current_user_apps/")
        assert resp.status_code == 200
        item = _data(resp)[0]
        assert item["url"] == "/apm/home"
        assert item["icon"] == "monitor"

    def test_无配置返回空列表(self, make_client):
        user, client = make_client("emptyuser")
        resp = client.get(f"{APP_BASE}current_user_apps/")
        assert resp.status_code == 200
        assert _data(resp) == []
