"""训练记录的旧分页、下载权限和 MLflow 失败归属。"""

import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest

from apps.mlops.constants import MLflowRunStatus, TrainJobStatus
from apps.mlops.tests.test_views_actions_param import ALGO_IDS, ALGOS, _view_module
from apps.mlops.utils import mlflow_service
from apps.mlops.views import training


@pytest.fixture(params=ALGOS, ids=ALGO_IDS)
def job_view(request):
    suffix, _, _, basename = request.param
    view = getattr(_view_module(suffix), f"{basename}TrainJobViewSet")()
    job = SimpleNamespace(id=17, name="job", algorithm="demo", status=TrainJobStatus.RUNNING)
    view.get_object = lambda: job
    view.get_authorized_object_or_none = lambda: job
    view.kwargs = {"pk": job.id}
    view.request = SimpleNamespace(user=SimpleNamespace(permission={"mlops": {f"{suffix}-View"}}), GET={})
    return view


def test_empty_and_paged_responses_keep_their_fields(job_view, monkeypatch):
    request = job_view.request
    request.GET = {"page": "2", "page_size": "1"}
    experiment = Mock(return_value=None)
    monkeypatch.setattr(mlflow_service, "get_experiment_by_name", experiment)
    timeseries = job_view.MLFLOW_PREFIX == "TimeseriesPredict"
    empty = job_view.get_run_data_list(request).data
    assert ("job_status" in empty) == (not timeseries)
    assert "total_runs" not in empty
    assert empty["count"] == 0 and empty["items"] == []

    experiment.return_value = SimpleNamespace(experiment_id="experiment")
    runs = pd.DataFrame(
        [{"run_id": run_id, "start_time": pd.NaT, "end_time": pd.NaT, "status": MLflowRunStatus.RUNNING} for run_id in ["new", "old"]]
    )
    monkeypatch.setattr(mlflow_service, "get_experiment_runs", Mock(return_value=runs))
    data = job_view.get_run_data_list(request).data
    assert data["job_status"] == TrainJobStatus.RUNNING
    assert data["count"] == 2
    if timeseries:
        assert data["total_runs"] == 2
    else:
        assert "total_runs" not in data
    (item,) = data["items"]
    assert item["run_id"] == "old"
    assert item["is_latest_run"] is False


def test_version_lookup_logs_only_one_sanitized_failure(job_view, monkeypatch):
    secret = "PRIVATE_REGISTRY_BODY_SENTINEL"
    error = RuntimeError(secret)
    client = Mock()
    client.search_model_versions.side_effect = error
    monkeypatch.setattr(mlflow_service, "get_mlflow_client", lambda: client)
    captured = []
    monkeypatch.setattr(training.logger, "handle", captured.append)
    response = job_view.get_model_versions(job_view.request)
    assert response.status_code == 500
    assert "error" in response.data
    (record,) = captured
    assert record.levelno == logging.ERROR
    assert record.msg == "event=mlops_training_failed prefix=%s train_job_id=%s failed_stage=%s error_type=%s"
    assert record.args == (job_view.MLFLOW_PREFIX, "17", "model_versions", "RuntimeError")
    assert (
        record.getMessage()
        == f"event=mlops_training_failed prefix={job_view.MLFLOW_PREFIX} train_job_id=17 failed_stage=model_versions error_type=RuntimeError"
    )
    assert record.exc_info[2] is error.__traceback__ is not None
    assert record.exc_info[1] is not error
    assert str(error) == secret
    rendered = logging.Formatter().format(record)
    assert "get_model_versions" in rendered
    assert secret not in rendered


def test_malformed_run_skipped_without_logging_row(job_view, monkeypatch):
    secret = "PRIVATE_RUN_BODY_SENTINEL"
    rows = pd.DataFrame([{"run_id": secret}])
    monkeypatch.setattr(mlflow_service, "get_experiment_by_name", lambda name: SimpleNamespace(experiment_id="exp"))
    monkeypatch.setattr(mlflow_service, "get_experiment_runs", lambda experiment_id: rows)
    captured = []
    monkeypatch.setattr(training.logger, "handle", captured.append)
    response = job_view.get_run_data_list(job_view.request)
    assert response.status_code == 200 and response.data["items"] == []
    (record,) = captured
    assert record.levelno == logging.WARNING
    assert record.msg == "event=training_run_skipped train_job_id=%s failed_stage=parse_run error_type=%s"
    assert record.args == (17, "KeyError")
    assert record.getMessage() == "event=training_run_skipped train_job_id=17 failed_stage=parse_run error_type=KeyError"
    assert record.exc_info is None
    assert secret not in logging.Formatter().format(record)


def test_archive_success_logs_only_identifier_and_size(monkeypatch, tmp_path):
    private_body = "PRIVATE_MODEL_SENTINEL"
    path = tmp_path / "model.bin"
    path.write_text(private_body)
    client = Mock()
    client.download_artifacts.return_value = str(path)
    monkeypatch.setattr(mlflow_service, "get_mlflow_client", lambda: client)
    captured = []
    monkeypatch.setattr(mlflow_service.logger, "handle", captured.append)
    with mlflow_service.download_model_artifact("run-1") as archive:
        assert archive.tell() == 0
        size = len(archive.read())
    (record,) = captured
    assert record.msg == "event=mlops_model_archive_ready run_id=%s size_bytes=%s"
    assert record.args == ("run-1", size)
    assert record.getMessage() == f"event=mlops_model_archive_ready run_id=run-1 size_bytes={size}"
    assert record.exc_info is None
    assert private_body not in logging.Formatter().format(record)
