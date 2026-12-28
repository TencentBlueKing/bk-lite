"""跨模型训练任务的调度、补偿与日志契约。"""

import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from apps.mlops.constants import TrainJobStatus
from apps.mlops.tasks.poll_train_job_status import poll_train_job_status
from apps.mlops.tests.test_views_actions_param import ALGO_IDS, ALGOS, _view_module
from apps.mlops.utils.webhook_client import WebhookTimeoutError
from apps.mlops.views import training


@pytest.fixture(params=ALGOS, ids=ALGO_IDS)
def ready(request, monkeypatch):
    suffix, prefix, _, basename = request.param
    view = getattr(_view_module(suffix), f"{basename}TrainJobViewSet")()
    job = SimpleNamespace(
        id=17,
        algorithm="demo",
        status=TrainJobStatus.PENDING,
        dataset_version=SimpleNamespace(dataset_file=SimpleNamespace(name="data.zip")),
        config_url=SimpleNamespace(name="config.json"),
        hyperopt_config={"hyperparams": {"device": "cpu"}},
        save=Mock(),
    )
    view.get_object = lambda: job
    view.ensure_train_job_dataset_scope = Mock(return_value=None)
    view.claim_train_job_running = Mock(return_value=TrainJobStatus.PENDING)
    view.restore_train_job_status = Mock()
    monkeypatch.setattr(training, "get_mlflow_train_config", Mock(return_value=Mock()))
    monkeypatch.setattr(training, "get_image_by_prefix", Mock(return_value="train:1"))
    monkeypatch.setattr(training.mlflow_service, "get_experiment_by_name", Mock(return_value=None))
    monkeypatch.setattr(training.WebhookClient, "stop", Mock(return_value={"ok": True}))
    monkeypatch.setattr(training.WebhookClient, "train", Mock())
    monkeypatch.setattr(poll_train_job_status, "delay", Mock())
    return view, job, prefix


def test_launch_keeps_algorithm_specific_fields(ready):
    view, job, prefix = ready
    response = view._start_training(None)
    assert response.status_code == 200
    options = training.WebhookClient.train.call_args.kwargs
    assert options["dataset"] == "data.zip"
    assert options["config"] == "config.json"
    assert options["train_image"] == "train:1"
    if prefix in {"ImageClassification", "ObjectDetection"}:
        assert options["device"] == "cpu"
        assert response.data["algorithm"] == job.algorithm
    else:
        assert "device" not in options
        assert "algorithm" not in response.data
    poll_train_job_status.delay.assert_called_once_with(job.id, prefix, 1)


def test_lost_status_claim_does_not_touch_containers(ready):
    view, _, _ = ready
    view.claim_train_job_running.return_value = None
    response = view._start_training(None)
    assert response.status_code == 400
    training.WebhookClient.stop.assert_not_called()
    training.WebhookClient.train.assert_not_called()
    poll_train_job_status.delay.assert_not_called()
    view.restore_train_job_status.assert_not_called()


@pytest.mark.parametrize("failure", ["launch", "poll", "stop", "configuration"])
def test_failure_ownership_and_compensation(ready, failure, monkeypatch):
    view, job, prefix = ready
    secret = "PRIVATE_TRAINING_SENTINEL"
    sources = {
        "launch": (training.WebhookClient.train, WebhookTimeoutError),
        "poll": (poll_train_job_status.delay, RuntimeError),
        "stop": (training.WebhookClient.stop, RuntimeError),
        "configuration": (training.get_mlflow_train_config, training.ConfigurationError),
    }
    source, error_type = sources[failure]
    error = error_type(secret)
    source.side_effect = error
    captured = []
    monkeypatch.setattr(training.logger, "handle", captured.append)
    if failure == "stop":
        job.status = TrainJobStatus.RUNNING
        response = view._stop_training(None)
        assert job.status == TrainJobStatus.RUNNING
        job.save.assert_not_called()
    else:
        response = view._start_training(None)
    assert response.status_code == 500
    assert secret not in str(response.data)
    if failure in {"launch", "poll"}:
        view.restore_train_job_status.assert_called_once_with(job, TrainJobStatus.PENDING)
    else:
        view.restore_train_job_status.assert_not_called()

    (record,) = (item for item in captured if item.levelno == logging.ERROR)
    stage = {"launch": "start", "poll": "schedule_poll"}.get(failure, failure)
    assert record.msg == "event=mlops_training_failed prefix=%s train_job_id=%s failed_stage=%s error_type=%s"
    assert record.args == (prefix, "17", stage, error_type.__name__)
    assert record.getMessage() == f"event=mlops_training_failed prefix={prefix} train_job_id=17 failed_stage={stage} error_type={error_type.__name__}"
    assert record.exc_info[2] is error.__traceback__ is not None
    assert record.exc_info[1] is not error
    assert str(error) == secret
    rendered = logging.Formatter().format(record)
    assert "_stop_training" in rendered or "_start_training" in rendered
    assert secret not in rendered


def test_failed_count_uses_zero_and_still_schedules(ready, monkeypatch):
    view, job, prefix = ready
    error = RuntimeError("PRIVATE_COUNT_SENTINEL")
    training.mlflow_service.get_experiment_by_name.side_effect = error
    captured = []
    monkeypatch.setattr(training.logger, "handle", captured.append)
    response = view._start_training(None)
    assert response.status_code == 200
    poll_train_job_status.delay.assert_called_once_with(job.id, prefix, 0)
    warning, started = captured
    assert warning.msg == "event=training_count_unavailable train_job_id=%s failed_stage=count_runs error_type=%s"
    assert warning.args == (job.id, "RuntimeError")
    assert warning.getMessage() == "event=training_count_unavailable train_job_id=17 failed_stage=count_runs error_type=RuntimeError"
    assert started.msg == "event=mlops_training_started prefix=%s train_job_id=%s expected_run_count=%s"
    assert started.args == (prefix, job.id, 0)
    assert started.getMessage() == f"event=mlops_training_started prefix={prefix} train_job_id=17 expected_run_count=0"
    for record in captured:
        assert record.exc_info is None
        assert str(error) not in logging.Formatter().format(record)
