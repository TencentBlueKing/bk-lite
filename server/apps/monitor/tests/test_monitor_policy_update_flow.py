from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from apps.monitor.services import policy_lifecycle
from apps.monitor.views.monitor_policy import MonitorPolicyViewSet


@pytest.mark.parametrize(
    ("method", "data", "expected_organizations"),
    [
        ("update", {"schedule": {"type": "min"}}, []),
        ("partial_update", {"schedule": {"type": "min"}}, None),
        ("partial_update", {"organizations": [1]}, [1]),
    ],
)
def test_update_flow_keeps_drf_dispatch_and_organization_contract(mocker, method, data, expected_organizations):
    request = SimpleNamespace(data=data, user=SimpleNamespace(username="tester", is_superuser=True))
    view = MonitorPolicyViewSet()
    policy = SimpleNamespace(id=7, enable=True)
    updated_policy = SimpleNamespace(enable=False, enable_alerts=["no_data"])
    view.get_object = mocker.Mock(return_value=policy)
    view.get_serializer = mocker.Mock(return_value=SimpleNamespace(is_valid=mocker.Mock(), save=mocker.Mock(), data={"id": 7}))
    mocker.patch.object(policy_lifecycle, "get_baseline_state", return_value="old")
    view._ensure_target_organizations = mocker.Mock()
    mocker.patch.object(policy_lifecycle, "update_or_create_task")
    mocker.patch.object(policy_lifecycle, "update_policy_organizations")
    mocker.patch.object(policy_lifecycle, "should_update_policy_baselines", return_value=False)
    mocker.patch.object(policy_lifecycle, "close_active_threshold_alerts_for_policy_config_change")
    mocker.patch.object(policy_lifecycle, "handle_policy_enable_change")
    mocker.patch("apps.monitor.views.monitor_policy.MonitorPolicy.objects.filter").return_value.first.return_value = updated_policy
    atomic = mocker.patch("apps.monitor.views.monitor_policy.transaction.atomic", side_effect=nullcontext)
    log_saved = mocker.patch("apps.monitor.views.monitor_policy.log_saved")

    response = getattr(view, method)(request)

    assert response.data == {"id": 7}
    assert request.data["updated_by"] == "tester"
    assert view.get_object.call_count == 2
    assert view.get_serializer.call_args.kwargs["partial"] is (method == "partial_update")
    atomic.assert_called_once_with()
    if expected_organizations is None:
        view._ensure_target_organizations.assert_not_called()
        policy_lifecycle.update_policy_organizations.assert_not_called()
    else:
        view._ensure_target_organizations.assert_called_once_with(expected_organizations)
        policy_lifecycle.update_policy_organizations.assert_called_once_with(7, data.get("organizations"))
    log_saved.assert_called_once()


def test_drf_partial_update_callback_only_saves_the_serializer(mocker):
    view = MonitorPolicyViewSet()
    request = SimpleNamespace(data={"enable": False}, user=SimpleNamespace(username="tester", is_superuser=True))
    policy = SimpleNamespace(id=7, enable=True)
    view.get_object = mocker.Mock(return_value=policy)
    serializer = mocker.Mock(data={"id": 7})
    view.get_serializer = mocker.Mock(return_value=serializer)
    log_saved = mocker.patch("apps.monitor.views.monitor_policy.log_saved")

    response = view.update(request, partial=True)

    assert response.data == {"id": 7}
    assert request.data == {"enable": False}
    view.get_object.assert_called_once_with()
    view.get_serializer.assert_called_once_with(policy, data=request.data, partial=True)
    serializer.save.assert_called_once_with()
    log_saved.assert_not_called()
