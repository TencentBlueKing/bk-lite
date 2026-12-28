"""监控告警链继承策略权限根的 current_team 回归测试。"""

from types import SimpleNamespace

import pytest

from apps.monitor.models import MonitorAlert, MonitorAlertMetricSnapshot, MonitorEvent, MonitorEventRawData, PolicyInstanceBaseline
from apps.monitor.models.monitor_object import MonitorInstance, MonitorInstanceOrganization, MonitorObject
from apps.monitor.models.monitor_policy import MonitorPolicy, PolicyOrganization
from apps.monitor.nats import monitor as monitor_nats

pytestmark = pytest.mark.django_db

BASE = "/api/v1/monitor"


def _policy(name, organizations):
    monitor_object = MonitorObject.objects.create(name=f"{name}-object", level="base")
    policy = MonitorPolicy.objects.create(
        monitor_object=monitor_object,
        name=name,
        organizations=list(organizations),
        algorithm="max",
        query_condition={"type": "pmq", "query": "up"},
        source={},
        group_by=[],
    )
    PolicyOrganization.objects.bulk_create([PolicyOrganization(policy=policy, organization=organization) for organization in organizations])
    return policy


def _alert(policy, **kwargs):
    kwargs.setdefault("organizations", list(policy.organizations))
    return MonitorAlert.objects.create(policy_id=policy.id, **kwargs)


def _patch_nats_scope(mocker, organization_ids, *, is_superuser=False):
    return mocker.patch(
        "apps.monitor.nats.monitor.SystemMgmt.get_authorized_groups_scoped",
        return_value={
            "result": True,
            "data": list(organization_ids),
            "is_superuser": is_superuser,
        },
    )


@pytest.fixture
def scoped_superuser(api_client, authenticated_user, mocker):
    authenticated_user.is_superuser = True
    authenticated_user.save(update_fields=["is_superuser"])
    api_client.cookies["current_team"] = "1"
    mocker.patch(
        "apps.core.utils.current_team_scope.SystemMgmt.get_authorized_groups_scoped",
        return_value={"result": True, "data": [1]},
    )
    mocker.patch(
        "apps.monitor.views.monitor_alert.get_permissions_rules",
        return_value={"data": {"all": {"team": [1]}}, "team": [1]},
    )
    mocker.patch(
        "apps.monitor.services.alert_access.get_permissions_rules",
        return_value={"data": {"all": {"team": [1]}}, "team": [1]},
    )
    return api_client


def test_superuser_alert_list_inherits_policy_current_team(scoped_superuser):
    current_policy = _policy("current-policy", [1])
    sibling_policy = _policy("sibling-policy", [2])
    current_alert = MonitorAlert.objects.create(
        policy_id=current_policy.id,
        organizations=list(current_policy.organizations),
        monitor_instance_id="current-instance",
    )
    MonitorAlert.objects.create(
        policy_id=sibling_policy.id,
        organizations=list(sibling_policy.organizations),
        monitor_instance_id="sibling-instance",
    )

    response = scoped_superuser.get(f"{BASE}/api/monitor_alert/?page_size=100")

    assert response.status_code == 200
    results = response.json()["data"]["results"]
    assert {item["id"] for item in results} == {current_alert.id}


def test_shared_policy_projection_hides_sibling_organization(scoped_superuser):
    shared_policy = _policy("shared-policy", [1, 2])
    MonitorAlert.objects.create(
        policy_id=shared_policy.id,
        organizations=list(shared_policy.organizations),
        monitor_instance_id="shared-instance",
    )

    response = scoped_superuser.get(f"{BASE}/api/monitor_alert/?page_size=100")

    assert response.status_code == 200
    [result] = response.json()["data"]["results"]
    assert result["policy"]["organizations"] == [1]


def test_foreign_alert_update_is_hidden_and_has_zero_side_effect(scoped_superuser):
    sibling_policy = _policy("sibling-update-policy", [2])
    alert = MonitorAlert.objects.create(
        policy_id=sibling_policy.id,
        organizations=list(sibling_policy.organizations),
        monitor_instance_id="sibling-update-instance",
        status="new",
    )

    response = scoped_superuser.patch(
        f"{BASE}/api/monitor_alert/{alert.id}/",
        {"status": "closed"},
        format="json",
    )

    assert response.status_code == 404
    alert.refresh_from_db()
    assert alert.status == "new"
    assert alert.operation_logs == []


def test_alert_update_rejects_policy_reassignment_before_notification(scoped_superuser, mocker):
    current_policy = _policy("update-current-policy", [1])
    sibling_policy = _policy("update-sibling-policy", [2])
    alert = MonitorAlert.objects.create(
        policy_id=current_policy.id,
        organizations=list(current_policy.organizations),
        monitor_instance_id="update-current-instance",
        status="new",
    )
    notifier = mocker.patch("apps.monitor.views.monitor_alert.AlertLifecycleNotifier")

    response = scoped_superuser.patch(
        f"{BASE}/api/monitor_alert/{alert.id}/",
        {"policy_id": sibling_policy.id, "status": "closed"},
        format="json",
    )

    assert response.status_code == 400
    alert.refresh_from_db()
    assert alert.policy_id == current_policy.id
    assert alert.status == "new"
    assert alert.operation_logs == []
    notifier.return_value.notify_alerts.assert_not_called()


def test_snapshot_policy_mismatch_is_hidden_before_s3_read(scoped_superuser, mocker):
    mocker.patch(
        "apps.core.fields.s3_json_field.S3JSONField._upload_to_s3",
        return_value="snapshot-mismatch.json.gz",
    )
    current_policy = _policy("snapshot-current-policy", [1])
    sibling_policy = _policy("snapshot-sibling-policy", [2])
    alert = MonitorAlert.objects.create(
        policy_id=current_policy.id,
        organizations=list(current_policy.organizations),
        monitor_instance_id="snapshot-instance",
    )
    MonitorAlertMetricSnapshot.objects.create(
        alert=alert,
        policy_id=sibling_policy.id,
        monitor_instance_id=alert.monitor_instance_id,
    )
    s3_read = mocker.patch(
        "apps.core.fields.s3_json_field.S3JSONField._load_from_s3",
        return_value=[{"secret": "sibling"}],
    )

    response = scoped_superuser.get(f"{BASE}/api/monitor_alert/snapshots/{alert.id}/")

    assert response.status_code == 404
    s3_read.assert_not_called()


def test_event_policy_mismatch_is_hidden(scoped_superuser):
    current_policy = _policy("event-current-policy", [1])
    sibling_policy = _policy("event-sibling-policy", [2])
    alert = MonitorAlert.objects.create(
        policy_id=current_policy.id,
        organizations=list(current_policy.organizations),
        monitor_instance_id="event-instance",
    )
    MonitorEvent.objects.create(
        id="event-policy-mismatch",
        alert=alert,
        policy_id=sibling_policy.id,
        monitor_instance_id=alert.monitor_instance_id,
        level="critical",
    )

    response = scoped_superuser.get(f"{BASE}/api/monitor_event/query/{alert.id}/")

    assert response.status_code == 200
    assert response.json()["data"] == {"count": 0, "results": []}


def test_raw_data_mismatch_is_hidden_before_s3_read(scoped_superuser, mocker):
    mocker.patch(
        "apps.core.fields.s3_json_field.S3JSONField._upload_to_s3",
        return_value="raw-mismatch.json.gz",
    )
    current_policy = _policy("raw-current-policy", [1])
    sibling_policy = _policy("raw-sibling-policy", [2])
    sibling_alert = MonitorAlert.objects.create(
        policy_id=sibling_policy.id,
        organizations=list(sibling_policy.organizations),
        monitor_instance_id="raw-instance",
    )
    event = MonitorEvent.objects.create(
        id="raw-policy-mismatch",
        alert=sibling_alert,
        policy_id=current_policy.id,
        monitor_instance_id=sibling_alert.monitor_instance_id,
        level="critical",
    )
    MonitorEventRawData.objects.create(event=event)
    s3_read = mocker.patch(
        "apps.core.fields.s3_json_field.S3JSONField._load_from_s3",
        return_value={"secret": "sibling"},
    )

    response = scoped_superuser.get(f"{BASE}/api/monitor_event/raw_data/{event.id}/")

    assert response.status_code == 404
    s3_read.assert_not_called()


def test_nats_statistics_uses_persisted_superuser_when_caller_claims_false(mocker):
    current_policy = _policy("nats-current-policy", [1])
    sibling_policy = _policy("nats-sibling-policy", [2])
    current_alert = _alert(current_policy)
    sibling_alert = _alert(sibling_policy)
    MonitorEvent.objects.create(
        id="nats-current-event",
        policy_id=current_policy.id,
        monitor_instance_id="nats-current-instance",
        level="info",
    )
    MonitorEvent.objects.create(
        id="nats-mismatch-event",
        alert=sibling_alert,
        policy_id=current_policy.id,
        monitor_instance_id="nats-current-instance",
        level="info",
    )
    MonitorEvent.objects.create(
        id="nats-sibling-event",
        policy_id=sibling_policy.id,
        monitor_instance_id="nats-sibling-instance",
        level="info",
    )
    mocker.patch(
        "apps.core.fields.s3_json_field.S3JSONField._upload_to_s3",
        return_value="nats-statistics.json.gz",
    )
    MonitorAlertMetricSnapshot.objects.create(
        alert=current_alert,
        policy_id=current_policy.id,
        monitor_instance_id="nats-current-instance",
    )
    MonitorAlertMetricSnapshot.objects.create(
        alert=sibling_alert,
        policy_id=current_policy.id,
        monitor_instance_id="nats-sibling-instance",
    )
    PolicyInstanceBaseline.objects.create(
        policy=current_policy,
        monitor_instance_id="nats-current-instance",
        metric_instance_id="nats-current-metric",
    )
    PolicyInstanceBaseline.objects.create(
        policy=sibling_policy,
        monitor_instance_id="nats-sibling-instance",
        metric_instance_id="nats-sibling-metric",
    )
    mocker.patch(
        "apps.monitor.nats.monitor.get_permissions_rules",
        return_value={"data": {"all": {"team": [1]}}, "team": [1]},
    )
    _patch_nats_scope(mocker, [1], is_superuser=True)

    response = monitor_nats.get_monitor_statistics(
        user_info={
            "user": SimpleNamespace(username="admin", domain="domain.com"),
            "team": 1,
            "is_superuser": False,
            "include_children": False,
        }
    )

    assert response["result"] is True
    assert response["data"]["policy_total"] == 1
    assert response["data"]["alert_history"] == 1
    assert response["data"]["event_total"] == 1
    assert response["data"]["alert_snapshot_total"] == 1
    assert response["data"]["no_data_baseline_total"] == 1


def test_nats_statistics_rejects_forged_superuser_claim_for_object_permissions(mocker):
    policy = _policy("nats-forged-superuser-policy", [1])
    instance = MonitorInstance.objects.create(
        id="nats-forged-superuser-instance",
        name="nats-forged-superuser-instance",
        monitor_object=policy.monitor_object,
        is_active=True,
    )
    MonitorInstanceOrganization.objects.create(
        monitor_instance=instance,
        organization=1,
    )
    _patch_nats_scope(mocker, [1], is_superuser=False)
    mocker.patch(
        "apps.monitor.nats.monitor.get_permissions_rules",
        return_value={
            "data": {
                str(policy.monitor_object_id): {
                    "instance": [],
                    "team": [],
                }
            },
            "team": [1],
        },
    )

    response = monitor_nats.get_monitor_statistics(
        user_info={
            "user": SimpleNamespace(username="ordinary-user", domain="domain.com"),
            "team": 1,
            "is_superuser": True,
            "include_children": False,
        }
    )

    assert response["result"] is True
    assert response["data"]["policy_total"] == 0
    assert response["data"]["monitor_instance_total"] == 0


def test_nats_statistics_missing_actor_scope_fails_closed():
    _policy("nats-missing-scope-policy", [1])

    response = monitor_nats.get_monitor_statistics(user_info={})

    assert response["result"] is False
    assert response["data"] == {}


def test_nats_statistics_rejects_forged_sibling_current_team(mocker):
    _policy("nats-authorized-policy", [1])
    sibling_policy = _policy("nats-forged-sibling-policy", [2])
    sibling_instance = MonitorInstance.objects.create(
        id="nats-forged-sibling-instance",
        name="nats-forged-sibling-instance",
        monitor_object=sibling_policy.monitor_object,
        is_active=True,
    )
    MonitorInstanceOrganization.objects.create(
        monitor_instance=sibling_instance,
        organization=2,
    )
    MonitorAlert.objects.create(
        policy_id=sibling_policy.id,
        organizations=list(sibling_policy.organizations),
        monitor_instance_id=sibling_instance.id,
        status="new",
    )
    authorized_scope = mocker.patch(
        "apps.rpc.system_mgmt.SystemMgmt.get_authorized_groups_scoped",
        side_effect=lambda actor_context, include_children=False: {
            "result": True,
            "data": [1] if actor_context["current_team"] == 1 else [],
            "is_superuser": False,
        },
    )
    mocker.patch(
        "apps.monitor.nats.monitor.get_permissions_rules",
        return_value={"data": {"all": {"team": [2]}}, "team": [2]},
    )

    response = monitor_nats.get_monitor_statistics(
        user_info={
            "user": SimpleNamespace(username="team-a-user", domain="domain.com"),
            "team": 2,
            "is_superuser": False,
            "include_children": False,
        }
    )

    assert response["result"] is False
    assert response["data"] == {}
    authorized_scope.assert_called_once()


def test_nats_statistics_keeps_authorized_regular_user_scope(mocker):
    policy = _policy("nats-authorized-regular-policy", [1])
    instance = MonitorInstance.objects.create(
        id="nats-authorized-regular-instance",
        name="nats-authorized-regular-instance",
        monitor_object=policy.monitor_object,
        is_active=True,
    )
    MonitorInstanceOrganization.objects.create(
        monitor_instance=instance,
        organization=1,
    )
    MonitorAlert.objects.create(
        policy_id=policy.id,
        organizations=list(policy.organizations),
        monitor_instance_id=instance.id,
        status="new",
    )
    _patch_nats_scope(mocker, [1])
    mocker.patch(
        "apps.monitor.nats.monitor.get_permissions_rules",
        return_value={"data": {"all": {"team": [1]}}, "team": [2]},
    )

    response = monitor_nats.get_monitor_statistics(
        user_info={
            "user": SimpleNamespace(username="team-a-user", domain="domain.com"),
            "team": 1,
            "is_superuser": False,
            "include_children": False,
        }
    )

    assert response["result"] is True
    assert response["data"]["policy_total"] == 1
    assert response["data"]["monitor_instance_total"] == 1
    assert response["data"]["alert_history"] == 1


def _patch_nats_alert_permissions(mocker):
    _patch_nats_scope(mocker, [1])
    mocker.patch(
        "apps.monitor.nats.monitor.get_permission_rules",
        return_value={"team": [1], "instance": []},
    )
    mocker.patch(
        "apps.monitor.nats.monitor.get_permissions_rules",
        return_value={"data": {"all": {"team": [1]}}, "team": [1]},
    )
    mocker.patch(
        "apps.monitor.nats.monitor.permission_filter",
        side_effect=lambda model, permission, **kwargs: model.objects.all(),
    )
    return {
        "user": SimpleNamespace(username="admin", domain="domain.com"),
        "team": 1,
        "is_superuser": True,
        "include_children": False,
    }


def _patch_forged_nats_alert_permissions(mocker):
    authorized_scope = _patch_nats_scope(mocker, [])
    instance_permissions = mocker.patch(
        "apps.monitor.nats.monitor.get_permission_rules",
        return_value={"team": [2], "instance": []},
    )
    mocker.patch(
        "apps.monitor.nats.monitor.get_permissions_rules",
        return_value={"data": {"all": {"team": [2]}}, "team": [2]},
    )
    mocker.patch(
        "apps.monitor.nats.monitor.permission_filter",
        side_effect=lambda model, permission, **kwargs: model.objects.all(),
    )
    return (
        authorized_scope,
        instance_permissions,
        {
            "user": SimpleNamespace(username="team-a-user", domain="domain.com"),
            "team": 2,
            "is_superuser": False,
            "include_children": False,
        },
    )


def _create_poisoned_nats_alert_scope(mocker, prefix):
    from datetime import datetime, timezone

    policy = _policy(f"{prefix}-policy", [1])
    instances = {}
    alerts = {}
    for organization, suffix in ((1, "current"), (2, "sibling"), (3, "guest")):
        instance = MonitorInstance.objects.create(
            id=f"{prefix}-{suffix}-instance",
            name=f"{prefix}-{suffix}-instance",
            monitor_object=policy.monitor_object,
            is_active=True,
        )
        MonitorInstanceOrganization.objects.create(
            monitor_instance=instance,
            organization=organization,
        )
        alert = MonitorAlert.objects.create(
            policy_id=policy.id,
            organizations=list(policy.organizations),
            monitor_instance_id=instance.id,
            status="new",
            start_event_time=datetime(2026, 1, 1, 12, tzinfo=timezone.utc),
        )
        instances[suffix] = instance
        alerts[suffix] = alert

    _patch_nats_scope(mocker, [1])
    mocker.patch(
        "apps.monitor.nats.monitor.get_permission_rules",
        return_value={
            "team": [2, 3],
            "instance": [
                {
                    "id": instances["current"].id,
                    "permission": ["View"],
                }
            ],
        },
    )

    def permission_rules(*args, **kwargs):
        permission_module = args[3]
        if permission_module == "instance":
            return {"data": {}, "team": [2, 3]}
        return {"data": {"all": {"team": [1]}}, "team": [2, 3]}

    mocker.patch(
        "apps.monitor.nats.monitor.get_permissions_rules",
        side_effect=permission_rules,
    )
    user_info = {
        "user": SimpleNamespace(username="team-a-user", domain="domain.com"),
        "team": 1,
        "is_superuser": False,
        "include_children": False,
    }
    return policy, alerts, user_info


def test_nats_alert_segments_intersects_instance_candidates_with_actor_scope(mocker):
    policy, alerts, user_info = _create_poisoned_nats_alert_scope(mocker, "segment-poisoned")

    response = monitor_nats.query_monitor_alert_segments(
        {
            "monitor_obj_id": policy.monitor_object_id,
            "start": "2026-01-01 00:00:00",
            "end": "2026-01-02 00:00:00",
        },
        user_info=user_info,
    )

    assert response["result"] is True
    assert response["data"]["count"] == 1
    assert [item["id"] for item in response["data"]["items"]] == [alerts["current"].id]


def test_nats_latest_alerts_with_object_intersects_instance_candidates_with_actor_scope(mocker):
    policy, alerts, user_info = _create_poisoned_nats_alert_scope(
        mocker,
        "latest-object-poisoned",
    )

    response = monitor_nats.query_latest_active_alerts(
        {"monitor_obj_id": policy.monitor_object_id},
        user_info=user_info,
    )

    assert response["result"] is True
    assert response["data"]["count"] == 1
    assert [item["id"] for item in response["data"]["items"]] == [alerts["current"].id]


def test_nats_latest_alerts_without_object_uses_actor_scope_as_python_current_team(mocker):
    _, alerts, user_info = _create_poisoned_nats_alert_scope(
        mocker,
        "latest-global-poisoned",
    )

    response = monitor_nats.query_latest_active_alerts({}, user_info=user_info)

    assert response["result"] is True
    assert response["data"]["count"] == 1
    assert [item["id"] for item in response["data"]["items"]] == [alerts["current"].id]


def test_nats_alert_segments_rejects_forged_sibling_current_team(mocker):
    from datetime import datetime, timezone

    sibling_policy = _policy("segment-forged-sibling-policy", [2])
    sibling_instance = MonitorInstance.objects.create(
        id="segment-forged-sibling-instance",
        name="segment-forged-sibling-instance",
        monitor_object=sibling_policy.monitor_object,
        is_active=True,
    )
    MonitorInstanceOrganization.objects.create(
        monitor_instance=sibling_instance,
        organization=2,
    )
    MonitorAlert.objects.create(
        policy_id=sibling_policy.id,
        organizations=list(sibling_policy.organizations),
        monitor_instance_id=sibling_instance.id,
        start_event_time=datetime(2026, 1, 1, 12, tzinfo=timezone.utc),
    )
    authorized_scope, instance_permissions, user_info = _patch_forged_nats_alert_permissions(mocker)

    response = monitor_nats.query_monitor_alert_segments(
        {
            "monitor_obj_id": sibling_policy.monitor_object_id,
            "start": "2026-01-01 00:00:00",
            "end": "2026-01-02 00:00:00",
        },
        user_info=user_info,
    )

    assert response["result"] is False
    assert response["data"] == {}
    authorized_scope.assert_called_once()
    instance_permissions.assert_not_called()


def test_nats_latest_alerts_rejects_forged_sibling_current_team(mocker):
    sibling_policy = _policy("latest-forged-sibling-policy", [2])
    sibling_instance = MonitorInstance.objects.create(
        id="latest-forged-sibling-instance",
        name="latest-forged-sibling-instance",
        monitor_object=sibling_policy.monitor_object,
        is_active=True,
    )
    MonitorInstanceOrganization.objects.create(
        monitor_instance=sibling_instance,
        organization=2,
    )
    MonitorAlert.objects.create(
        policy_id=sibling_policy.id,
        organizations=list(sibling_policy.organizations),
        monitor_instance_id=sibling_instance.id,
        status="new",
    )
    authorized_scope, instance_permissions, user_info = _patch_forged_nats_alert_permissions(mocker)

    response = monitor_nats.query_latest_active_alerts(
        {"monitor_obj_id": sibling_policy.monitor_object_id},
        user_info=user_info,
    )

    assert response["result"] is False
    assert response["data"] == {}
    authorized_scope.assert_called_once()
    instance_permissions.assert_not_called()


def test_nats_alert_segments_also_inherit_policy_root(mocker):
    from datetime import datetime, timezone

    current_policy = _policy("segment-current-policy", [1])
    sibling_policy = _policy("segment-sibling-policy", [2])
    instance = MonitorInstance.objects.create(
        id="segment-instance",
        name="segment-instance",
        monitor_object=current_policy.monitor_object,
        is_active=True,
    )
    MonitorInstanceOrganization.objects.create(
        monitor_instance=instance,
        organization=1,
    )
    event_time = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
    current_alert = MonitorAlert.objects.create(
        policy_id=current_policy.id,
        organizations=list(current_policy.organizations),
        monitor_instance_id=instance.id,
        start_event_time=event_time,
    )
    MonitorAlert.objects.create(
        policy_id=sibling_policy.id,
        organizations=list(sibling_policy.organizations),
        monitor_instance_id=instance.id,
        start_event_time=event_time,
    )
    user_info = _patch_nats_alert_permissions(mocker)

    response = monitor_nats.query_monitor_alert_segments(
        {
            "monitor_obj_id": current_policy.monitor_object_id,
            "start": "2026-01-01 00:00:00",
            "end": "2026-01-02 00:00:00",
        },
        user_info=user_info,
    )

    assert response["result"] is True
    assert response["data"]["count"] == 1
    assert response["data"]["items"][0]["id"] == current_alert.id


def test_nats_latest_alerts_also_inherit_policy_root(mocker):
    current_policy = _policy("latest-current-policy", [1])
    sibling_policy = _policy("latest-sibling-policy", [2])
    instance = MonitorInstance.objects.create(
        id="latest-instance",
        name="latest-instance",
        monitor_object=current_policy.monitor_object,
        is_active=True,
    )
    MonitorInstanceOrganization.objects.create(
        monitor_instance=instance,
        organization=1,
    )
    current_alert = MonitorAlert.objects.create(
        policy_id=current_policy.id,
        organizations=list(current_policy.organizations),
        monitor_instance_id=instance.id,
        status="new",
    )
    MonitorAlert.objects.create(
        policy_id=sibling_policy.id,
        organizations=list(sibling_policy.organizations),
        monitor_instance_id=instance.id,
        status="new",
    )
    user_info = _patch_nats_alert_permissions(mocker)

    response = monitor_nats.query_latest_active_alerts(
        {"monitor_obj_id": current_policy.monitor_object_id},
        user_info=user_info,
    )

    assert response["result"] is True
    assert response["data"]["count"] == 1
    assert response["data"]["items"][0]["id"] == current_alert.id


def test_nats_latest_alerts_count_is_untruncated_and_exposes_summaries(mocker):
    from datetime import datetime, timezone

    policy = _policy("latest-summary-policy", [1])
    quiet = MonitorInstance.objects.create(
        id="latest-quiet-instance",
        name="latest-quiet-instance",
        monitor_object=policy.monitor_object,
        is_active=True,
    )
    noisy = MonitorInstance.objects.create(
        id="latest-noisy-instance",
        name="latest-noisy-instance",
        monitor_object=policy.monitor_object,
        is_active=True,
    )
    MonitorInstanceOrganization.objects.create(monitor_instance=quiet, organization=1)
    MonitorInstanceOrganization.objects.create(monitor_instance=noisy, organization=1)
    MonitorAlert.objects.create(
        policy_id=policy.id,
        organizations=list(policy.organizations),
        monitor_instance_id=noisy.id,
        status="new",
        level="warning",
        start_event_time=datetime(2026, 1, 1, 10, tzinfo=timezone.utc),
    )
    newer_critical = MonitorAlert.objects.create(
        policy_id=policy.id,
        organizations=list(policy.organizations),
        monitor_instance_id=noisy.id,
        status="new",
        level="critical",
        start_event_time=datetime(2026, 1, 1, 12, tzinfo=timezone.utc),
    )
    MonitorAlert.objects.create(
        policy_id=policy.id,
        organizations=list(policy.organizations),
        monitor_instance_id=noisy.id,
        status="closed",
        level="error",
        start_event_time=datetime(2026, 1, 1, 13, tzinfo=timezone.utc),
    )
    user_info = _patch_nats_alert_permissions(mocker)

    response = monitor_nats.query_latest_active_alerts(
        {
            "instance_ids": [quiet.id, noisy.id],
            "limit": 1,
        },
        user_info=user_info,
    )

    assert response["result"] is True
    assert response["data"]["count"] == 2
    assert response["data"]["max_level"] == "critical"
    assert [item["id"] for item in response["data"]["items"]] == [newer_critical.id]
    summaries = {row["instance_id"]: row for row in response["data"]["instance_summaries"]}
    assert summaries[quiet.id] == {"instance_id": quiet.id, "count": 0, "max_level": None}
    assert summaries[noisy.id] == {"instance_id": noisy.id, "count": 2, "max_level": "critical"}


def test_nats_latest_alerts_omits_unauthorized_instance_from_summaries(mocker):
    policy = _policy("latest-partial-policy", [1])
    allowed = MonitorInstance.objects.create(
        id="latest-allowed-instance",
        name="latest-allowed-instance",
        monitor_object=policy.monitor_object,
        is_active=True,
    )
    MonitorInstanceOrganization.objects.create(monitor_instance=allowed, organization=1)
    MonitorAlert.objects.create(
        policy_id=policy.id,
        organizations=list(policy.organizations),
        monitor_instance_id=allowed.id,
        status="new",
        level="error",
    )
    user_info = _patch_nats_alert_permissions(mocker)

    response = monitor_nats.query_latest_active_alerts(
        {"instance_ids": [allowed.id, "someone-elses-instance"]},
        user_info=user_info,
    )

    assert response["result"] is True
    assert [row["instance_id"] for row in response["data"]["instance_summaries"]] == [allowed.id]
    assert response["data"]["max_level"] == "error"


def test_nats_latest_alerts_all_requested_instances_unauthorized_still_fails(mocker):
    user_info = _patch_nats_alert_permissions(mocker)

    response = monitor_nats.query_latest_active_alerts(
        {"instance_ids": ["no-access-a", "no-access-b"]},
        user_info=user_info,
    )

    assert response["result"] is False
    assert response["message"] == "没有权限访问指定的实例"


def test_nats_latest_alerts_accepts_instance_display_name(mocker):
    policy = _policy("latest-name-policy", [1])
    instance = MonitorInstance.objects.create(
        id="('1_10.10.41.149_3306',)",
        name="10.10.41.149-mysql-3306",
        monitor_object=policy.monitor_object,
        ip="10.10.41.149",
        is_active=True,
    )
    MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=1)
    alert = MonitorAlert.objects.create(
        policy_id=policy.id,
        organizations=list(policy.organizations),
        monitor_instance_id=instance.id,
        status="new",
        level="warning",
    )
    user_info = _patch_nats_alert_permissions(mocker)

    response = monitor_nats.query_latest_active_alerts(
        {"instance_ids": ["10.10.41.149-mysql-3306"]},
        user_info=user_info,
    )

    assert response["result"] is True
    assert [item["id"] for item in response["data"]["items"]] == [alert.id]
    assert [row["instance_id"] for row in response["data"]["instance_summaries"]] == [instance.id]


def test_nats_latest_alerts_without_instance_ids_does_not_emit_summaries(mocker):
    policy = _policy("latest-global-summary-policy", [1])
    instance = MonitorInstance.objects.create(
        id="latest-global-summary-instance",
        name="latest-global-summary-instance",
        monitor_object=policy.monitor_object,
        is_active=True,
    )
    MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=1)
    MonitorAlert.objects.create(
        policy_id=policy.id,
        organizations=list(policy.organizations),
        monitor_instance_id=instance.id,
        status="new",
        level="warning",
    )
    user_info = _patch_nats_alert_permissions(mocker)

    response = monitor_nats.query_latest_active_alerts({}, user_info=user_info)

    assert response["result"] is True
    assert response["data"]["count"] == 1
    assert response["data"]["max_level"] == "warning"
    assert response["data"]["instance_summaries"] == []


def test_nats_latest_alerts_requested_ids_keep_aliases_and_skip_other_instances(mocker):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    policy = _policy("latest-scoped-load-policy", [1])
    by_name = MonitorInstance.objects.create(
        id="scoped-load-by-name",
        name="Scoped-Host",
        monitor_object=policy.monitor_object,
        is_active=True,
    )
    by_tuple = MonitorInstance.objects.create(
        id="('9_10.9.9.9_22',)",
        name="tuple-host",
        monitor_object=policy.monitor_object,
        is_active=True,
    )
    by_fact = MonitorInstance.objects.create(
        id="scoped-load-by-fact",
        name="fact-host",
        monitor_object=policy.monitor_object,
        ip="10.8.8.8",
        summary_facts={"asset.ip": "10.7.7.7"},
        is_active=True,
    )
    quiet = MonitorInstance.objects.create(
        id="scoped-load-quiet",
        name="quiet-host",
        monitor_object=policy.monitor_object,
        is_active=True,
    )
    decoy = MonitorInstance.objects.create(
        id="decoy-not-in-request-zz",
        name="decoy-not-in-request-zz",
        monitor_object=policy.monitor_object,
        is_active=True,
    )
    for instance in (by_name, by_tuple, by_fact, quiet, decoy):
        MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=1)
    MonitorAlert.objects.create(
        policy_id=policy.id,
        organizations=list(policy.organizations),
        monitor_instance_id=by_name.id,
        status="new",
        level="warning",
    )
    user_info = _patch_nats_alert_permissions(mocker)

    with CaptureQueriesContext(connection) as captured:
        response = monitor_nats.query_latest_active_alerts(
            {
                "instance_ids": ["scoped-host", "9_10.9.9.9_22", "10.7.7.7", quiet.id],
                "limit": 1,
            },
            user_info=user_info,
        )

    assert response["result"] is True
    summaries = {row["instance_id"]: row for row in response["data"]["instance_summaries"]}
    assert set(summaries) == {by_name.id, by_tuple.id, by_fact.id, quiet.id}
    assert summaries[by_name.id]["count"] == 1
    assert summaries[by_name.id]["max_level"] == "warning"
    assert summaries[quiet.id] == {"instance_id": quiet.id, "count": 0, "max_level": None}
    assert summaries[by_tuple.id]["count"] == 0
    assert summaries[by_fact.id]["count"] == 0
    sql = "\n".join(item["sql"] for item in captured.captured_queries)
    assert decoy.id not in sql
