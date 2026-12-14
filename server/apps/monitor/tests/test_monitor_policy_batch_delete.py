"""策略列表批量删除：先整批校验范围，再逐条复用 destroy 的事务。"""

import pytest
from django.db import IntegrityError
from rest_framework.test import APIClient

from apps.base.models import User
from apps.monitor.models import MonitorAlert, MonitorPlugin, PolicyGroup, PolicyGroupRule, PolicyOrganization
from apps.monitor.models.monitor_object import MonitorObject
from apps.monitor.models.monitor_policy import MonitorPolicy
from apps.system_mgmt.models import Group

pytestmark = pytest.mark.django_db

BATCH_URL = "/api/v1/monitor/api/monitor_policy/batch_delete/"
OUT_OF_SCOPE = "策略不存在或无权限"


@pytest.fixture
def team(db):
    group, _ = Group.objects.get_or_create(id=1, defaults={"name": "Default Team", "parent_id": 0})
    return group


@pytest.fixture
def authorized_groups(mocker, team):
    mocker.patch(
        "apps.core.utils.current_team_scope.SystemMgmt.get_authorized_groups_scoped",
        return_value={"result": True, "data": [team.id]},
    )
    return team


@pytest.fixture
def superuser_client(authorized_groups):
    user = User.objects.create_user(
        username="batch_delete_admin",
        password="testpass123",
        domain="domain.com",
        locale="en",
        group_list=[{"id": authorized_groups.id, "name": "Default Team"}],
        roles=["admin"],
    )
    user.is_superuser = True
    user.save(update_fields=["is_superuser"])
    client = APIClient()
    client.force_authenticate(user=user)
    client.cookies["current_team"] = str(authorized_groups.id)
    return client


@pytest.fixture
def operator_client(authorized_groups):
    user = User.objects.create_user(
        username="batch_delete_operator",
        password="testpass123",
        domain="domain.com",
        locale="en",
        group_list=[{"id": authorized_groups.id, "name": "Default Team"}],
        roles=["admin"],
    )
    user.permission = {"monitor": {"strategy_list-Delete"}}
    client = APIClient()
    client.force_authenticate(user=user)
    client.cookies["current_team"] = str(authorized_groups.id)
    return client


@pytest.fixture
def stub_side_effects(mocker):
    mocker.patch("apps.monitor.views.monitor_policy.AlertLifecycleNotifier")
    mocker.patch("apps.monitor.views.monitor_policy.PolicyBaselineService")


def _make_policy(name, organization):
    monitor_object = MonitorObject.objects.create(name=f"BatchObj-{name}", level="base")
    policy = MonitorPolicy.objects.create(
        monitor_object=monitor_object,
        name=name,
        algorithm="max",
        query_condition={},
        source={},
        group_by=[],
    )
    PolicyOrganization.objects.create(policy=policy, organization=organization)
    return policy


def _make_alert(policy, status="new", metric="m1"):
    return MonitorAlert.objects.create(
        policy_id=policy.id,
        monitor_instance_id="h1",
        metric_instance_id=metric,
        alert_type="alert",
        status=status,
    )


def _make_group_rule(name, organization):
    policy = _make_policy(name, organization)
    plugin = MonitorPlugin.objects.create(name=f"BatchPlugin-{name}", collector="Telegraf")
    plugin.monitor_object.add(policy.monitor_object)
    group = PolicyGroup.objects.create(organization=organization, monitor_object=policy.monitor_object, name=f"组-{name}")
    PolicyGroupRule.objects.create(group=group, plugin=plugin, policy=policy, name=name)
    return policy


def _post(client, payload):
    return client.post(BATCH_URL, payload, format="json")


class TestBatchDeleteSuccess:
    def test_two_policies_deleted_and_new_alerts_closed(self, superuser_client, stub_side_effects, django_capture_on_commit_callbacks):
        from apps.monitor.views import monitor_policy as policy_view_mod

        first = _make_policy("batch-a", 1)
        second = _make_policy("batch-b", 1)
        first_new = _make_alert(first, metric="new-a")
        second_new = _make_alert(second, metric="new-b")
        recovered = _make_alert(first, status="recovered", metric="recovered-a")

        with django_capture_on_commit_callbacks(execute=True):
            response = _post(superuser_client, [first.id, second.id])

        assert response.status_code == 200
        body = response.json()
        assert body["result"] is True
        assert body["data"]["succeeded_ids"] == [first.id, second.id]
        assert body["data"]["failed_ids"] == []
        assert not MonitorPolicy.objects.filter(id__in=[first.id, second.id]).exists()
        assert not PolicyOrganization.objects.filter(policy_id__in=[first.id, second.id]).exists()
        first_new.refresh_from_db()
        second_new.refresh_from_db()
        recovered.refresh_from_db()
        assert first_new.status == "closed"
        assert second_new.status == "closed"
        assert recovered.status == "recovered"
        assert policy_view_mod.PolicyBaselineService.call_count == 2
        assert policy_view_mod.AlertLifecycleNotifier.return_value.notify_alerts.call_count == 2


class TestBatchDeleteRejectedBeforeDelete:
    def test_empty_over_limit_and_non_positive_delete_nothing(self, superuser_client, stub_side_effects, monkeypatch):
        policy = _make_policy("batch-keep", 1)
        deleted = {"called": False}
        original_delete = MonitorPolicy.delete

        def spy_delete(self, *args, **kwargs):
            deleted["called"] = True
            return original_delete(self, *args, **kwargs)

        monkeypatch.setattr(MonitorPolicy, "delete", spy_delete)

        empty = _post(superuser_client, [])
        assert empty.status_code == 400
        assert empty.json()["result"] is False
        assert "不能为空" in empty.json()["message"]

        too_many = _post(superuser_client, [policy.id, *range(1, 101)])
        assert too_many.status_code == 400
        assert "100" in too_many.json()["message"]

        for bad in (0, -3, True, False, "1", 1.5, None):
            rejected = _post(superuser_client, [policy.id, bad])
            assert rejected.status_code == 400, bad
            assert "正整数" in rejected.json()["message"]

        not_a_list = _post(superuser_client, {"ids": [policy.id]})
        assert not_a_list.status_code == 400
        assert "策略 id 列表" in not_a_list.json()["message"]

        assert not deleted["called"]
        assert MonitorPolicy.objects.filter(id=policy.id).exists()

    def test_out_of_scope_id_rejects_whole_batch_with_the_same_message(self, operator_client, stub_side_effects, mocker, monkeypatch):
        kept = _make_policy("batch-kept", 1)
        hidden = _make_policy("batch-hidden", 1)
        mocker.patch(
            "apps.monitor.views.monitor_policy.get_permission_rules",
            return_value={
                "team": [],
                "instance": [
                    {"id": kept.id, "permission": ["View", "Operate"]},
                    {"id": hidden.id, "permission": ["View"]},
                ],
            },
        )
        deleted = {"called": False}

        def spy_delete(self, *args, **kwargs):
            deleted["called"] = True
            raise AssertionError("范围校验失败前不能删除")

        monkeypatch.setattr(MonitorPolicy, "delete", spy_delete)

        missing = _post(operator_client, [kept.id, 99999999])
        hidden_response = _post(operator_client, [kept.id, hidden.id])

        assert missing.status_code == hidden_response.status_code == 400
        assert missing.json()["result"] is False
        assert hidden_response.json()["result"] is False
        assert missing.json()["message"] == hidden_response.json()["message"] == OUT_OF_SCOPE
        assert not deleted["called"]
        assert MonitorPolicy.objects.filter(id=kept.id).exists()
        assert MonitorPolicy.objects.filter(id=hidden.id).exists()

    def test_policy_group_rule_is_not_deleted(self, superuser_client, stub_side_effects, monkeypatch):
        standalone = _make_policy("batch-standalone", 1)
        group_rule = _make_group_rule("batch-group-rule", 1)
        deleted = {"called": False}

        def spy_delete(self, *args, **kwargs):
            deleted["called"] = True
            raise AssertionError("策略组规则不能进入删除")

        monkeypatch.setattr(MonitorPolicy, "delete", spy_delete)

        response = _post(superuser_client, [standalone.id, group_rule.id])

        assert response.status_code == 400
        assert response.json()["message"] == OUT_OF_SCOPE
        assert not deleted["called"]
        assert MonitorPolicy.objects.filter(id=standalone.id).exists()
        assert MonitorPolicy.objects.filter(id=group_rule.id).exists()


class TestBatchDeletePartialFailure:
    def test_transaction_failure_keeps_earlier_success(self, superuser_client, stub_side_effects, monkeypatch):
        first = _make_policy("batch-ok", 1)
        second = _make_policy("batch-fail", 1)
        first_alert = _make_alert(first)
        second_alert = _make_alert(second, metric="m2")
        original_delete = MonitorPolicy.delete

        def fail_second(self, *args, **kwargs):
            if self.id == second.id:
                raise IntegrityError("simulated policy.delete failure")
            return original_delete(self, *args, **kwargs)

        monkeypatch.setattr(MonitorPolicy, "delete", fail_second)

        response = _post(superuser_client, [first.id, second.id])

        assert response.status_code == 200
        body = response.json()
        assert body["result"] is True
        assert body["data"]["succeeded_ids"] == [first.id]
        assert body["data"]["failed_ids"] == [second.id]
        assert body["data"]["failures"] == [{"id": second.id, "reason": "simulated policy.delete failure"}]
        assert not MonitorPolicy.objects.filter(id=first.id).exists()
        assert MonitorPolicy.objects.filter(id=second.id).exists()
        first_alert.refresh_from_db()
        second_alert.refresh_from_db()
        assert first_alert.status == "closed"
        assert second_alert.status == "new"
