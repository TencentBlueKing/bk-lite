"""六类算法的每种资源都要在读取或修改数据之前判权。"""

from types import SimpleNamespace

import pytest

from apps.mlops.urls import router

CRUD = {"list": "View", "retrieve": "View", "create": "Add", "update": "Edit", "partial_update": "Edit", "destroy": "Delete"}

ACTION_PERMISSIONS = {
    "archive": "Edit",
    "unarchive": "Edit",
    "download": "View",
    "download_metadata": "View",
    "by_type": "View",
    "get_image": "View",
    "train": "Train",
    "stop": "Stop",
    "get_run_data_list": "View",
    "delete_run": "Delete",
    "get_runs_metrics_list": "View",
    "get_metric_data": "View",
    "get_run_params": "View",
    "get_model_versions": "View",
    "download_model": "View",
    "start": "Start",
    "remove": "Remove",
    "predict": "Predict",
}


@pytest.mark.parametrize("prefix,viewset", [(prefix, view) for prefix, view, _ in router.registry])
def test_reject_other_algorithm_or_action_before_accessing_resource(prefix, viewset):
    algorithm = viewset.__module__.rsplit(".", 1)[-1]
    assert prefix.startswith(f"{algorithm}_")
    view = viewset()
    for action, permission in CRUD.items():
        view.action = action
        other = "classification" if algorithm != "classification" else "anomaly_detection"
        wrong_action = "Edit" if permission == "View" else "View"
        grants = {"mlops": {f"{algorithm}-{wrong_action}", f"{other}-{permission}"}, "other": {f"{algorithm}-{permission}"}}
        request = SimpleNamespace(user=SimpleNamespace(is_superuser=False, permission=grants))
        assert getattr(view, action)(request).status_code == 403


@pytest.mark.parametrize("prefix,viewset", [(prefix, view) for prefix, view, _ in router.registry if prefix.endswith("_datasets")])
@pytest.mark.parametrize("action", ["list", "retrieve", "create", "update", "destroy"])
def test_dataset_forwards_exact_permission_to_team_view(monkeypatch, prefix, viewset, action):
    from apps.mlops.views.base import TeamModelViewSet

    algorithm = prefix.removesuffix("_datasets")
    permission = f"{algorithm}-{CRUD[action]}"
    request = SimpleNamespace(user=SimpleNamespace(is_superuser=False, permission={"mlops": {permission}}))
    monkeypatch.setattr(TeamModelViewSet, action, lambda self, req, *args, **kwargs: (self, req, args, kwargs))
    view = viewset()
    assert getattr(view, action)(request, 42, pk="17") == (view, request, (42,), {"pk": "17"})


@pytest.mark.parametrize("prefix,viewset", [(prefix, view) for prefix, view, _ in router.registry if view.get_extra_actions()])
def test_algorithm_actions_reject_wrong_permission_before_resource_access(prefix, viewset):
    algorithm = viewset.__module__.rsplit(".", 1)[-1]
    other = "classification" if algorithm != "classification" else "anomaly_detection"
    view = viewset()
    for method in viewset.get_extra_actions():
        action = method.__name__
        permission = ACTION_PERMISSIONS[action]
        view.action = action
        wrong_action = "Edit" if permission == "View" else "View"
        request = SimpleNamespace(
            user=SimpleNamespace(
                is_superuser=False,
                permission={"mlops": {f"{algorithm}-{wrong_action}", f"{other}-{permission}"}},
            )
        )
        assert getattr(view, action)(request).status_code == 403
