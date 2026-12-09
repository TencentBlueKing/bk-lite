import logging
from types import SimpleNamespace

import pytest
import requests
from django.core.management import call_command
from django.core.management.base import CommandError
from rest_framework import status
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.base.tests.factories import UserFactory
from apps.mlops import nats_api
from apps.mlops.models.log_clustering import LogClusteringServing, LogClusteringTrainJob
from apps.mlops.serializers.log_clustering import LogClusteringServingSerializer, LogClusteringTrainJobSerializer
from apps.mlops.services.builtin_log_clustering import ensure_builtin_log_clustering_records
from apps.mlops.services.builtin_timeseries import PRESET_BASE_URL_ENV
from apps.mlops.views.log_clustering import LogClusteringServingViewSet, LogClusteringTrainJobViewSet, execute_log_clustering_predict
from apps.system_mgmt.models import Group

pytestmark = [pytest.mark.django_db, pytest.mark.integration, pytest.mark.usefixtures("builtin_default_group")]

factory = APIRequestFactory()
PRESET_URL = "http://mlops-preset:3000"
REJECTED = "This operation is not available for a built-in record"


def _superuser():
    user = UserFactory(username="builtin-log-su", domain="domain.com", roles=[], is_superuser=True)
    user.locale = "en"
    return user


def _call(view, request, user, **kwargs):
    force_authenticate(request, user=user)
    request.COOKIES["current_team"] = "1"
    return view(request, **kwargs)


def _builtin_root():
    group = Group.objects.get(name="Default", parent_id=0)
    if not group.is_builtin:
        group.is_builtin = True
        group.save(update_fields=["is_builtin"])
    return group


def _builtin_pair(team_id=1):
    train_job = LogClusteringTrainJob.objects.create(
        name="Spell",
        description="",
        team=[team_id],
        algorithm="Spell",
        is_builtin=True,
        dataset_version=None,
        hyperopt_config={},
    )
    serving = LogClusteringServing.objects.create(
        name="Spell",
        description="",
        team=[team_id],
        train_job=train_job,
        is_builtin=True,
        model_version="latest",
        container_info={},
    )
    return train_job, serving


def _allow_team(monkeypatch):
    monkeypatch.setattr(
        "apps.core.utils.viewset_utils.get_permission_rules",
        lambda *args, **kwargs: {"team": [1], "instance": []},
    )


def _patch_team_contains(monkeypatch):
    original = LogClusteringServing.objects.filter

    def _filter(**kwargs):
        team_id = kwargs.pop("team__contains", None)
        queryset = original(**kwargs)
        if team_id is None:
            return queryset
        matched = [row.id for row in queryset if team_id in (row.team or [])]
        return original(id__in=matched)

    monkeypatch.setattr(LogClusteringServing.objects, "filter", _filter)


def _log_record(caplog, message):
    matched = [record for record in caplog.records if record.name == "mlops" and record.msg == message]
    assert len(matched) == 1
    return matched[0]


def test_init_skips_when_preset_address_is_absent(monkeypatch, caplog):
    monkeypatch.delenv(PRESET_BASE_URL_ENV, raising=False)
    with caplog.at_level(logging.INFO, logger="mlops"):
        result = ensure_builtin_log_clustering_records()
    assert result["skipped"] is True
    assert LogClusteringTrainJob.objects.filter(is_builtin=True).count() == 0
    record = _log_record(caplog, "event=builtin_log_clustering_init_skipped reason=preset_base_url_absent")
    assert record.args == ()
    assert record.getMessage() == "event=builtin_log_clustering_init_skipped reason=preset_base_url_absent"
    assert PRESET_URL not in caplog.text


def test_init_writes_builtin_root_pair_once_without_minio(monkeypatch, caplog):
    monkeypatch.setenv(PRESET_BASE_URL_ENV, f"{PRESET_URL}/")
    group = _builtin_root()

    def fail_sync(self):
        raise AssertionError("empty hyperopt_config must not upload")

    monkeypatch.setattr(LogClusteringTrainJob, "_sync_config_to_minio", fail_sync)
    with caplog.at_level(logging.INFO, logger="mlops"):
        first = ensure_builtin_log_clustering_records()
        second = ensure_builtin_log_clustering_records()

    assert first == {"created_train_jobs": 1, "created_servings": 1, "skipped": False}
    assert second["created_train_jobs"] == 0
    assert second["created_servings"] == 0
    train_job = LogClusteringTrainJob.objects.get(is_builtin=True)
    serving = train_job.servings.get()
    assert train_job.name == "Spell"
    assert train_job.algorithm == "Spell"
    assert train_job.dataset_version_id is None
    assert train_job.hyperopt_config == {}
    assert train_job.team == [group.id]
    assert serving.name == "Spell"
    assert serving.is_builtin is True
    assert serving.container_info == {}
    assert serving.team == [group.id]
    finished = [
        record
        for record in caplog.records
        if record.name == "mlops" and record.msg == "event=builtin_log_clustering_init_finished created_train_jobs=%s created_servings=%s"
    ]
    assert [(record.args, record.getMessage()) for record in finished] == [
        ((1, 1), "event=builtin_log_clustering_init_finished created_train_jobs=1 created_servings=1"),
        ((0, 0), "event=builtin_log_clustering_init_finished created_train_jobs=0 created_servings=0"),
    ]
    assert PRESET_URL not in caplog.text


def test_init_command_writes_pair_after_builtin_root_returns(monkeypatch):
    Group.objects.filter(name="Default", parent_id=0).delete()
    monkeypatch.setenv(PRESET_BASE_URL_ENV, PRESET_URL)
    with pytest.raises(CommandError):
        call_command("init_builtin_log_clustering")
    assert LogClusteringTrainJob.objects.filter(is_builtin=True).count() == 0

    Group.objects.create(name="Default", parent_id=0, is_builtin=True)
    call_command("init_builtin_log_clustering")

    train_job = LogClusteringTrainJob.objects.get(is_builtin=True, algorithm="Spell")
    serving = LogClusteringServing.objects.get(is_builtin=True, train_job=train_job)
    assert train_job.name == "Spell"
    assert serving.name == "Spell"
    assert serving.container_info == {}


def test_init_fills_missing_builtin_serving_on_builtin_root(monkeypatch):
    monkeypatch.setenv(PRESET_BASE_URL_ENV, PRESET_URL)
    group = _builtin_root()
    other = Group.objects.create(name="Drifted", parent_id=0)
    train_job = LogClusteringTrainJob.objects.create(
        name="renamed",
        description="keep",
        team=[other.id],
        algorithm="Spell",
        is_builtin=True,
        hyperopt_config={},
    )

    result = ensure_builtin_log_clustering_records()

    train_job.refresh_from_db()
    assert result == {"created_train_jobs": 0, "created_servings": 1, "skipped": False}
    assert train_job.name == "renamed"
    assert train_job.description == "keep"
    assert train_job.team == [other.id]
    serving = train_job.servings.get()
    assert serving.is_builtin is True
    assert serving.name == "Spell"
    assert serving.team == [group.id]


def test_init_creates_builtin_pair_beside_ordinary_same_algorithm(monkeypatch):
    monkeypatch.setenv(PRESET_BASE_URL_ENV, PRESET_URL)
    _builtin_root()
    ordinary = LogClusteringTrainJob.objects.create(
        name="user-spell",
        description="",
        team=[1],
        algorithm="Spell",
        is_builtin=False,
        hyperopt_config={},
    )

    result = ensure_builtin_log_clustering_records()

    ordinary.refresh_from_db()
    assert ordinary.name == "user-spell"
    assert ordinary.is_builtin is False
    assert result["created_train_jobs"] == 1
    assert result["created_servings"] == 1
    assert LogClusteringTrainJob.objects.filter(algorithm="Spell").count() == 2
    assert LogClusteringTrainJob.objects.filter(is_builtin=True, algorithm="Spell").count() == 1


def test_init_fails_when_builtin_root_is_missing(monkeypatch, caplog):
    Group.objects.filter(name="Default", parent_id=0).delete()
    monkeypatch.setenv(PRESET_BASE_URL_ENV, PRESET_URL)
    with caplog.at_level(logging.DEBUG, logger="mlops"):
        with pytest.raises(CommandError, match="默认组织 Default 不存在，无法写入预置日志聚类发布记录"):
            ensure_builtin_log_clustering_records()
    assert not any(record.name == "mlops" and record.levelno >= logging.WARNING for record in caplog.records)
    assert PRESET_URL not in caplog.text


def test_serializers_do_not_accept_builtin_flag():
    train_job, serving = _builtin_pair()
    request = factory.patch("/")
    request.user = _superuser()
    train_serializer = LogClusteringTrainJobSerializer(
        train_job,
        data={"is_builtin": False},
        partial=True,
        context={"request": request},
    )
    serving_serializer = LogClusteringServingSerializer(
        serving,
        data={"is_builtin": False},
        partial=True,
        context={"request": request},
    )
    assert train_serializer.is_valid(), train_serializer.errors
    assert serving_serializer.is_valid(), serving_serializer.errors
    train_serializer.save()
    serving_serializer.save()
    train_job.refresh_from_db()
    serving.refresh_from_db()
    assert train_job.is_builtin is True
    assert serving.is_builtin is True


def test_lists_hide_builtin_records_until_preset_address_exists(monkeypatch):
    user = _superuser()
    _allow_team(monkeypatch)
    _builtin_pair()
    ordinary_job = LogClusteringTrainJob.objects.create(
        name="trained-job",
        description="",
        team=[1],
        algorithm="Spell",
        hyperopt_config={},
    )
    LogClusteringServing.objects.create(
        name="trained",
        description="",
        team=[1],
        train_job=ordinary_job,
        model_version="latest",
        container_info={"port": 3000, "status": "success", "state": "running"},
    )
    monkeypatch.delenv(PRESET_BASE_URL_ENV, raising=False)
    monkeypatch.setattr(
        "apps.mlops.views.log_clustering.WebhookClient.get_status",
        staticmethod(lambda ids: []),
    )
    hidden_serving = _call(
        LogClusteringServingViewSet.as_view({"get": "list"}),
        factory.get("/servings/", {"page_size": "50"}),
        user,
    )
    hidden_jobs = _call(
        LogClusteringTrainJobViewSet.as_view({"get": "list"}),
        factory.get("/jobs/", {"page_size": "50"}),
        user,
    )
    assert hidden_serving.status_code == 200
    assert {item["name"] for item in hidden_serving.data["items"]} == {"trained"}
    assert {item["name"] for item in hidden_jobs.data["items"]} == {"trained-job"}

    monkeypatch.setenv(PRESET_BASE_URL_ENV, PRESET_URL)
    visible = _call(
        LogClusteringServingViewSet.as_view({"get": "list"}),
        factory.get("/servings/", {"page_size": "50"}),
        user,
    )
    visible_jobs = _call(
        LogClusteringTrainJobViewSet.as_view({"get": "list"}),
        factory.get("/jobs/", {"page_size": "50"}),
        user,
    )
    assert {item["name"] for item in visible.data["items"]} == {"trained", "Spell"}
    builtin = next(item for item in visible.data["items"] if item["name"] == "Spell")
    assert builtin["is_builtin"] is True
    assert {item["name"] for item in visible_jobs.data["items"]} == {"trained-job", "Spell"}


def test_status_refresh_skips_builtin_serving(monkeypatch):
    user = _superuser()
    _allow_team(monkeypatch)
    _builtin_pair()
    monkeypatch.setenv(PRESET_BASE_URL_ENV, PRESET_URL)
    called = []
    monkeypatch.setattr(
        "apps.mlops.views.log_clustering.WebhookClient.get_status",
        staticmethod(lambda ids: called.append(ids) or []),
    )
    response = _call(
        LogClusteringServingViewSet.as_view({"get": "list"}),
        factory.get("/servings/", {"page_size": "50"}),
        user,
    )
    detail = _call(
        LogClusteringServingViewSet.as_view({"get": "retrieve"}),
        factory.get("/servings/1/"),
        user,
        pk=response.data["items"][0]["id"],
    )
    assert response.status_code == 200
    assert detail.status_code == 200
    assert called == []
    assert response.data["items"][0]["container_info"] == {}
    assert detail.data["container_info"] == {}


def test_builtin_mutations_are_rejected(monkeypatch):
    user = _superuser()
    train_job, serving = _builtin_pair()
    monkeypatch.setenv(PRESET_BASE_URL_ENV, PRESET_URL)
    monkeypatch.setattr(
        "apps.mlops.views.log_clustering.WebhookClient.serve",
        staticmethod(lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("serve"))),
    )
    monkeypatch.setattr(
        "apps.mlops.views.log_clustering.WebhookClient.stop",
        staticmethod(lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("stop"))),
    )
    monkeypatch.setattr(
        "apps.mlops.views.log_clustering.WebhookClient.train",
        staticmethod(lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("train"))),
    )
    monkeypatch.setattr(
        "apps.mlops.views.log_clustering.WebhookClient.remove",
        staticmethod(lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("remove"))),
    )
    monkeypatch.setattr(
        "apps.mlops.views.log_clustering.mlflow_service.get_experiment_by_name",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("mlflow")),
    )
    monkeypatch.setattr(
        "apps.mlops.views.log_clustering.mlflow_service.get_model_versions",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("mlflow")),
    )
    monkeypatch.setattr(
        "apps.mlops.views.log_clustering.mlflow_service.get_run_metrics",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("mlflow")),
    )
    monkeypatch.setattr(
        "apps.mlops.views.log_clustering.mlflow_service.get_run_info",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("mlflow")),
    )
    monkeypatch.setattr(
        "apps.mlops.views.log_clustering.mlflow_service.delete_run",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("mlflow")),
    )

    cases = [
        (LogClusteringServingViewSet, "post", "start", f"/servings/{serving.id}/start/", serving.id),
        (LogClusteringServingViewSet, "post", "stop", f"/servings/{serving.id}/stop/", serving.id),
        (LogClusteringServingViewSet, "post", "remove", f"/servings/{serving.id}/remove/", serving.id),
        (LogClusteringServingViewSet, "patch", "partial_update", f"/servings/{serving.id}/", serving.id),
        (LogClusteringServingViewSet, "delete", "destroy", f"/servings/{serving.id}/", serving.id),
        (LogClusteringTrainJobViewSet, "post", "train", f"/jobs/{train_job.id}/train/", train_job.id),
        (LogClusteringTrainJobViewSet, "post", "stop", f"/jobs/{train_job.id}/stop/", train_job.id),
        (LogClusteringTrainJobViewSet, "patch", "partial_update", f"/jobs/{train_job.id}/", train_job.id),
        (LogClusteringTrainJobViewSet, "delete", "destroy", f"/jobs/{train_job.id}/", train_job.id),
        (LogClusteringTrainJobViewSet, "get", "get_run_data_list", f"/jobs/{train_job.id}/runs_data_list/", train_job.id),
        (LogClusteringTrainJobViewSet, "get", "get_model_versions", f"/jobs/{train_job.id}/model_versions/", train_job.id),
    ]
    for viewset, method, action, path, pk in cases:
        if method == "get":
            request = factory.get(path)
        else:
            request = getattr(factory, method)(path, {"name": "changed"}, format="json")
        response = _call(viewset.as_view({method: action}), request, user, pk=pk)
        assert response.status_code == status.HTTP_400_BAD_REQUEST, action
        assert response.data["error"] == REJECTED
    run_cases = [
        ("get", "get_runs_metrics_list", f"/jobs/{train_job.id}/runs/run-1/metrics_list/", {}),
        ("get", "get_metric_data", f"/jobs/{train_job.id}/runs/run-1/metrics_history/loss/", {"metric_name": "loss"}),
        ("get", "get_run_params", f"/jobs/{train_job.id}/runs/run-1/run_params/", {}),
        ("get", "download_model", f"/jobs/{train_job.id}/runs/run-1/download_model/", {}),
        ("delete", "delete_run", f"/jobs/{train_job.id}/runs/run-1/", {}),
    ]
    for method, action, path, extra in run_cases:
        request = getattr(factory, method)(path)
        response = _call(
            LogClusteringTrainJobViewSet.as_view({method: action}),
            request,
            user,
            pk=train_job.id,
            run_id="run-1",
            **extra,
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST, action
        assert response.data["error"] == REJECTED
    train_job.refresh_from_db()
    serving.refresh_from_db()
    assert train_job.name == "Spell"
    assert serving.name == "Spell"


def test_builtin_serving_edit_accepts_only_team(monkeypatch):
    user = _superuser()
    train_job, serving = _builtin_pair(team_id=1)
    other = Group.objects.create(name="OtherOrg", parent_id=0)
    monkeypatch.setenv(PRESET_BASE_URL_ENV, PRESET_URL)
    monkeypatch.setattr(
        "apps.mlops.views.log_clustering.mlflow_service.get_experiment_by_name",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("mlflow")),
    )
    monkeypatch.setattr(
        "apps.mlops.views.log_clustering.WebhookClient.serve",
        staticmethod(lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("serve"))),
    )

    request = factory.patch(f"/servings/{serving.id}/", {"team": [other.id]}, format="json")
    response = _call(
        LogClusteringServingViewSet.as_view({"patch": "partial_update"}),
        request,
        user,
        pk=serving.id,
    )
    assert response.status_code == status.HTTP_200_OK
    assert response.data["team"] == [other.id]
    train_job.refresh_from_db()
    serving.refresh_from_db()
    assert serving.team == [other.id]
    assert serving.name == "Spell"
    assert train_job.team == [1]

    rejected = factory.patch(
        f"/servings/{serving.id}/",
        {"team": [1], "name": "changed"},
        format="json",
    )
    rejected_response = _call(
        LogClusteringServingViewSet.as_view({"patch": "partial_update"}),
        rejected,
        user,
        pk=serving.id,
    )
    assert rejected_response.status_code == status.HTTP_400_BAD_REQUEST
    assert rejected_response.data["error"] == REJECTED
    serving.refresh_from_db()
    assert serving.name == "Spell"
    assert serving.team == [other.id]

    train_request = factory.patch(f"/jobs/{train_job.id}/", {"team": [other.id]}, format="json")
    train_response = _call(
        LogClusteringTrainJobViewSet.as_view({"patch": "partial_update"}),
        train_request,
        user,
        pk=train_job.id,
    )
    assert train_response.status_code == status.HTTP_400_BAD_REQUEST
    train_job.refresh_from_db()
    assert train_job.team == [1]


def test_nats_hides_builtin_serving_until_preset_address_exists(monkeypatch):
    _patch_team_contains(monkeypatch)
    _train_job, serving = _builtin_pair(team_id=7)
    actor = {"is_superuser": False, "group_list": [7], "locale": "en"}
    monkeypatch.delenv(PRESET_BASE_URL_ENV, raising=False)
    hidden = nats_api.get_mlops_module_data(
        "serving",
        "log_clustering_serving",
        1,
        20,
        7,
        actor_context=actor,
    )
    assert hidden["items"] == []

    monkeypatch.setenv(PRESET_BASE_URL_ENV, PRESET_URL)
    listed = nats_api.get_mlops_module_data(
        "serving",
        "log_clustering_serving",
        1,
        20,
        7,
        actor_context=actor,
    )
    assert listed["result"] is True
    assert listed["items"] == [{"id": serving.id, "name": "Spell"}]


def test_builtin_predict_uses_algorithm_path(monkeypatch):
    _train_job, serving = _builtin_pair()
    monkeypatch.setenv(PRESET_BASE_URL_ENV, f"{PRESET_URL}/")
    captured = {}

    class Response:
        status_code = 200
        text = ""

        @staticmethod
        def json():
            return {"success": True, "clusters": [1]}

    def fake_post(url, json, timeout, headers):
        captured["url"] = url
        captured["json"] = json
        return Response()

    monkeypatch.setattr("apps.mlops.views.log_clustering.requests.post", fake_post)
    user = _superuser()
    request = factory.post(
        f"/servings/{serving.id}/predict/",
        {"data": ["disk error"], "config": {"window": 3}},
        format="json",
    )
    response = _call(
        LogClusteringServingViewSet.as_view({"post": "predict"}),
        request,
        user,
        pk=serving.id,
    )
    assert response.status_code == 200
    assert response.data["success"] is True
    assert captured["url"] == "http://mlops-preset:3000/Spell/predict"
    assert captured["json"] == {"request": {"data": ["disk error"], "config": {"window": 3}}}


def test_builtin_predict_does_not_call_upstream_when_algorithm_changes_the_path(monkeypatch):
    train_job, serving = _builtin_pair()
    LogClusteringTrainJob.objects.filter(pk=train_job.pk).update(algorithm="Spell/admin")
    train_job.refresh_from_db()
    monkeypatch.setenv(PRESET_BASE_URL_ENV, PRESET_URL)

    def fake_post(*args, **kwargs):
        raise AssertionError("upstream")

    monkeypatch.setattr("apps.mlops.views.log_clustering.requests.post", fake_post)
    user = _superuser()
    request = factory.post(f"/servings/{serving.id}/predict/", {"data": ["disk error"]}, format="json")
    response = _call(
        LogClusteringServingViewSet.as_view({"post": "predict"}),
        request,
        user,
        pk=serving.id,
    )
    assert response.status_code == 400
    assert response.data["error"] == "Preset time-series algorithm name cannot be placed in the predict URL"


def test_builtin_predict_connection_failure_does_not_log_preset_address(monkeypatch, caplog):
    _train_job, serving = _builtin_pair()
    monkeypatch.setenv(PRESET_BASE_URL_ENV, PRESET_URL)

    def fake_post(url, json, timeout, headers):
        raise requests.ConnectionError(f"failed {url}")

    monkeypatch.setattr("apps.mlops.views.log_clustering.requests.post", fake_post)
    user = _superuser()
    request = factory.post(f"/servings/{serving.id}/predict/", {"data": ["disk error"]}, format="json")
    with caplog.at_level(logging.ERROR, logger="mlops"):
        response = _call(
            LogClusteringServingViewSet.as_view({"post": "predict"}),
            request,
            user,
            pk=serving.id,
        )
    assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert PRESET_URL not in caplog.text


def test_predict_failure_logs_omit_upstream_body_and_url(monkeypatch, caplog):
    serving = SimpleNamespace(id=9, is_builtin=False, container_info={"port": 3000})
    monkeypatch.setattr(
        "apps.mlops.views.log_clustering.build_predict_url",
        lambda **kwargs: "http://serving.internal/predict",
    )
    posted = {}

    class Rejected:
        status_code = 200
        text = "SENTINEL-UPSTREAM-BODY"

        def json(self):
            return {"success": False, "error": {"code": "E1", "message": "SENTINEL-UPSTREAM-MESSAGE"}}

    class HttpError:
        status_code = 500
        text = "SENTINEL-HTTP-BODY"

        def json(self):
            return {}

    def fake_post(*args, **kwargs):
        posted["url"] = args[0] if args else kwargs.get("url")
        return posted["response"]

    monkeypatch.setattr("apps.mlops.views.log_clustering.requests.post", fake_post)

    def message(key, **values):
        return key

    with caplog.at_level(logging.ERROR, logger="mlops"):
        posted["response"] = Rejected()
        rejected, rejected_status = execute_log_clustering_predict(serving, ["disk error"], None, message)
        posted["response"] = HttpError()
        failed, failed_status = execute_log_clustering_predict(serving, ["disk error"], None, message)

    assert rejected_status == status.HTTP_400_BAD_REQUEST
    assert rejected["error"] == "SENTINEL-UPSTREAM-MESSAGE"
    assert failed_status == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert failed["detail"] == "SENTINEL-HTTP-BODY"
    assert posted["url"] == "http://serving.internal/predict"
    assert "SENTINEL-UPSTREAM-BODY" not in caplog.text
    assert "SENTINEL-UPSTREAM-MESSAGE" not in caplog.text
    assert "SENTINEL-HTTP-BODY" not in caplog.text
    assert "http://serving.internal" not in caplog.text
    record = next(record for record in caplog.records if str(record.msg).startswith("event=log_clustering_predict_upstream_rejected"))
    assert record.args[1:3] == ("upstream", "rejected")
