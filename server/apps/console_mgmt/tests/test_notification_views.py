"""console_mgmt 通知接口的生产规格测试。

规格要点（NotificationViewSet）：
- 创建/完整更新/部分更新一律 405（通知由 RPC 产生，只读 + 状态变更）；
- 已读/删除状态按用户隔离（NotificationRead 每用户独立）；
- destroy 为软删除：仅对当前用户隐藏，不影响他人；
- 列表默认排除当前用户已删除项，支持 app_module / unread_only 过滤；
- unread_count 统计当前用户未读（排除已删除/已读）。
"""

import pytest

from apps.console_mgmt.models import NotificationRead
from apps.console_mgmt.tests.factories import NotificationFactory

pytestmark = [pytest.mark.django_db, pytest.mark.integration]

BASE = "/api/v1/console_mgmt/notifications/"


def _list(resp):
    """列表接口经全局响应封装为 {code,data,message,result}，业务数据在 data。"""
    return resp.json()["data"]


class TestWriteContracts:
    def test_创建被禁用_405(self, user_client):
        _, client = user_client
        resp = client.post(BASE, data={"content": "x"}, format="json")
        assert resp.status_code == 405

    def test_完整更新被禁用_405(self, user_client):
        _, client = user_client
        n = NotificationFactory()
        resp = client.put(f"{BASE}{n.id}/", data={"content": "x"}, format="json")
        assert resp.status_code == 405

    def test_部分更新被禁用_405(self, user_client):
        _, client = user_client
        n = NotificationFactory()
        resp = client.patch(f"{BASE}{n.id}/", data={"content": "x"}, format="json")
        assert resp.status_code == 405


class TestListAndFilter:
    def test_列表返回全部通知(self, user_client):
        _, client = user_client
        NotificationFactory.create_batch(3)
        resp = client.get(BASE)
        assert resp.status_code == 200
        assert len(_list(resp)) == 3

    def test_按模块过滤(self, user_client):
        _, client = user_client
        NotificationFactory(app_module="monitor")
        NotificationFactory(app_module="cmdb")
        resp = client.get(BASE, {"app_module": "cmdb"})
        data = _list(resp)
        assert len(data) == 1
        assert data[0]["app_module"] == "cmdb"

    def test_unread_only_过滤已读(self, user_client):
        user, client = user_client
        read = NotificationFactory()
        NotificationFactory()  # 未读
        client.post(f"{BASE}{read.id}/mark_as_read/")
        resp = client.get(BASE, {"unread_only": "true"})
        assert len(_list(resp)) == 1

    def test_定向通知仅候选用户可见且返回跳转目标(self, make_client):
        NotificationFactory(content="全员通知")
        NotificationFactory(
            app_module="workflow",
            content="待审批：发布确认",
            recipient_usernames=["alice"],
            target_url="/workflow/executions?scope=mine",
        )
        NotificationFactory(content="其他人的审批", recipient_usernames=["bob"])
        _, alice_client = make_client("alice")
        _, carol_client = make_client("carol")

        alice_items = _list(alice_client.get(BASE))
        carol_items = _list(carol_client.get(BASE))

        assert [item["content"] for item in alice_items] == ["待审批：发布确认", "全员通知"]
        assert alice_items[0]["target_url"] == "/workflow/executions?scope=mine"
        assert [item["content"] for item in carol_items] == ["全员通知"]
        assert alice_client.get(f"{BASE}unread_count/").json()["data"]["count"] == 2
        assert carol_client.get(f"{BASE}unread_count/").json()["data"]["count"] == 1


class TestPerUserIsolation:
    def test_软删除仅对当前用户隐藏(self, make_client):
        n = NotificationFactory()
        alice, ac = make_client("alice")
        bob, bc = make_client("bob")

        # alice 删除
        resp = ac.delete(f"{BASE}{n.id}/")
        assert resp.status_code == 200
        assert resp.json()["result"] is True

        # alice 看不到，bob 仍可见
        assert len(_list(ac.get(BASE))) == 0
        assert len(_list(bc.get(BASE))) == 1
        # 落库为软删除记录，原通知未被物理删除
        assert NotificationRead.objects.filter(notification=n, user=alice, is_deleted=True).exists()

    def test_已读状态按用户隔离(self, make_client):
        n = NotificationFactory()
        alice, ac = make_client("alice")
        bob, bc = make_client("bob")

        ac.post(f"{BASE}{n.id}/mark_as_read/")

        # alice 显示已读，bob 仍未读
        assert _list(ac.get(BASE))[0]["is_read"] is True
        assert _list(bc.get(BASE))[0]["is_read"] is False

    def test_非接收人不能读取或修改定向通知(self, make_client):
        notification = NotificationFactory(recipient_usernames=["alice"])
        bob, bob_client = make_client("bob")

        assert bob_client.get(f"{BASE}{notification.id}/").status_code == 404
        assert bob_client.post(f"{BASE}{notification.id}/mark_as_read/").status_code == 404
        assert bob_client.delete(f"{BASE}{notification.id}/").status_code == 404
        assert not NotificationRead.objects.filter(notification=notification, user=bob).exists()


class TestMarkActions:
    def test_mark_all_as_read(self, user_client):
        _, client = user_client
        NotificationFactory.create_batch(3)
        resp = client.post(f"{BASE}mark_all_as_read/")
        assert resp.json()["result"] is True
        assert _list(client.get(BASE, {"unread_only": "true"})) == []

    def test_mark_all_as_read_同时处理既有未读行与新行(self, user_client):
        """验证 DB 侧集合运算正确性：
        - 已有 is_read=False 的 NotificationRead 行必须被 UPDATE；
        - 尚无 NotificationRead 行的通知必须被 INSERT；
        - 返回的已标记数量 = 两者之和。
        revert-fail 准则：若去掉 UPDATE 步骤，n2_read 仍为 False，断言失败。
        """
        user, client = user_client
        n1 = NotificationFactory()  # 有 NotificationRead(is_read=False) 的情况
        n2 = NotificationFactory()  # 完全无 NotificationRead 行的情况
        n3 = NotificationFactory()  # 已经 is_read=True，不应计入

        NotificationRead.objects.create(notification=n1, user=user, is_read=False)
        NotificationRead.objects.create(notification=n3, user=user, is_read=True)

        resp = client.post(f"{BASE}mark_all_as_read/")
        data = resp.json()
        assert data["result"] is True
        # n1(UPDATE) + n2(INSERT) = 2；n3 已读不重复计
        assert "Marked 2 notifications as read" in data["message"]

        # DB 状态验证
        assert NotificationRead.objects.get(notification=n1, user=user).is_read is True
        assert NotificationRead.objects.get(notification=n2, user=user).is_read is True

    def test_mark_all_as_read_已全部已读时无操作(self, user_client):
        """所有通知均已有 is_read=True 行时，返回 0 条已标记。"""
        user, client = user_client
        n = NotificationFactory()
        NotificationRead.objects.create(notification=n, user=user, is_read=True)

        resp = client.post(f"{BASE}mark_all_as_read/")
        assert resp.json()["result"] is True
        assert "Marked 0 notifications as read" in resp.json()["message"]

    def test_mark_all_as_read_只处理当前用户可见通知(self, make_client):
        broadcast = NotificationFactory()
        mine = NotificationFactory(recipient_usernames=["alice"])
        others = NotificationFactory(recipient_usernames=["bob"])
        alice, client = make_client("alice")

        resp = client.post(f"{BASE}mark_all_as_read/")

        assert "Marked 2 notifications as read" in resp.json()["message"]
        assert NotificationRead.objects.filter(notification=broadcast, user=alice, is_read=True).exists()
        assert NotificationRead.objects.filter(notification=mine, user=alice, is_read=True).exists()
        assert not NotificationRead.objects.filter(notification=others, user=alice).exists()

    def test_mark_batch_as_read_拒绝非整数数组(self, user_client):
        """revert-fail：若去掉 serializer 校验，字符串会被 set(ids) 拆成字符集合继续写库。"""
        _, client = user_client

        for payload in ({"ids": "123"}, {"ids": [1, "x"]}, {"ids": []}):
            resp = client.post(f"{BASE}mark_batch_as_read/", data=payload, format="json")
            assert resp.status_code == 400
            assert resp.json()["result"] is False

    def test_mark_batch_as_read_过滤不存在的通知ID(self, user_client):
        """revert-fail：若直接 bulk_create 缺失 ID，数据库外键会抛 IntegrityError。"""
        user, client = user_client
        notification = NotificationFactory()
        missing_id = notification.id + 10000

        resp = client.post(
            f"{BASE}mark_batch_as_read/",
            data={"ids": [notification.id, missing_id]},
            format="json",
        )

        data = resp.json()
        assert resp.status_code == 200
        assert data["result"] is True
        assert data["data"]["skipped_ids"] == [missing_id]
        assert NotificationRead.objects.filter(notification=notification, user=user, is_read=True).exists()
        assert not NotificationRead.objects.filter(notification_id=missing_id, user=user).exists()

    def test_mark_batch_as_read_过滤当前用户不可见的通知(self, make_client):
        visible = NotificationFactory(recipient_usernames=["alice"])
        hidden = NotificationFactory(recipient_usernames=["bob"])
        alice, client = make_client("alice")

        resp = client.post(f"{BASE}mark_batch_as_read/", data={"ids": [visible.id, hidden.id]}, format="json")

        assert resp.json()["data"]["skipped_ids"] == [hidden.id]
        assert NotificationRead.objects.filter(notification=visible, user=alice, is_read=True).exists()
        assert not NotificationRead.objects.filter(notification=hidden, user=alice).exists()

    def test_unread_count_排除已读与已删除(self, user_client):
        _, client = user_client
        read = NotificationFactory()
        deleted = NotificationFactory()
        NotificationFactory()  # 仍未读
        client.post(f"{BASE}{read.id}/mark_as_read/")
        client.delete(f"{BASE}{deleted.id}/")
        resp = client.get(f"{BASE}unread_count/")
        assert resp.json()["data"]["count"] == 1


def test_mark_all_batches_visible_rows_only_and_selected_counts_distinct_ids(monkeypatch, make_client):
    monkeypatch.setattr("apps.console_mgmt.viewsets.notification.MARK_ALL_READ_BATCH_SIZE", 2)
    alice, client = make_client("alice")
    bob, _ = make_client("bob")
    visible = NotificationFactory.create_batch(5)
    hidden = NotificationFactory(recipient_usernames=["bob"])
    deleted = NotificationFactory()
    deleted_read = NotificationRead.objects.create(notification=deleted, user=alice, is_deleted=True, is_read=False)
    NotificationRead.objects.create(notification=visible[0], user=bob, is_read=False)

    result = client.post(f"{BASE}mark_all_as_read/").json()
    assert result["message"] == "Marked 5 notifications as read"
    assert set(NotificationRead.objects.filter(user=alice, is_read=True).values_list("notification_id", flat=True)) == {n.pk for n in visible}
    deleted_read.refresh_from_db()
    assert deleted_read.is_deleted and not deleted_read.is_read
    assert not NotificationRead.objects.get(user=bob, notification=visible[0]).is_read

    selected = client.post(f"{BASE}mark_batch_as_read/", data={"ids": [visible[0].pk, hidden.pk, visible[0].pk]}, format="json").json()
    assert selected["message"] == "Marked 1 notifications as read"
    assert selected["data"] == {"skipped_ids": [hidden.pk]}
    skipped = client.post(f"{BASE}mark_batch_as_read/", data={"ids": [hidden.pk]}, format="json").json()
    assert skipped["message"] == "Marked 0 notifications as read"
    assert skipped["data"] == {"skipped_ids": [hidden.pk]}
