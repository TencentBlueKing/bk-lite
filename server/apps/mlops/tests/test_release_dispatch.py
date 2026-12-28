"""数据集由三个文件发布时的保留字段、任务参数及失败日志。"""

import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from rest_framework import serializers

from apps.mlops.constants import DatasetReleaseStatus
from apps.mlops.serializers import dataset_release
from apps.mlops.tests.conftest import create_dataset_release_fixture, make_serializer_context
from apps.mlops.tests.test_dataset_release_serializer import DATASET_RELEASE_CASES


@pytest.fixture(params=DATASET_RELEASE_CASES, ids=[case[1].__name__ for case in DATASET_RELEASE_CASES])
def release_args(request, monkeypatch, mlops_user):
    serializer, dataset_model, data_model, release_model, delay_path = request.param
    obj = serializer(context=make_serializer_context(monkeypatch, mlops_user))
    dataset, train, val, test = create_dataset_release_fixture(dataset_model, data_model)
    delay = Mock(return_value=SimpleNamespace(id="task-1"))
    monkeypatch.setattr(delay_path, delay)
    return obj, release_model, dataset, (train.id, val.id, test.id), delay


pytestmark = pytest.mark.django_db


def test_default_release_strings_and_enqueue(release_args, monkeypatch):
    obj, release_model, dataset, files, delay = release_args
    records = []
    monkeypatch.setattr(dataset_release.logger, "handle", records.append)
    release = obj._create_from_files({"dataset": dataset, "version": "v1.0.0"}, *files)
    assert release.status == DatasetReleaseStatus.PENDING
    delay.assert_called_once_with(release.id, *files)
    if release_model.__name__ in {"ImageClassificationDatasetRelease", "ObjectDetectionDatasetRelease"}:
        assert release.name == f"{dataset.name}_v1.0.0"
        assert release.description == "从数据集文件自动发布: train.csv, val.csv, test.csv"
    else:
        assert release.name == f"{dataset.name}_vv1.0.0"
        assert release.description == "从数据集文件手动发布: train.csv, val.csv, test.csv"

    (record,) = (item for item in records if item.msg.startswith("event=mlops_release_queued"))
    with_id = release_model.__name__ == "ClassificationDatasetRelease"
    assert record.msg == "event=mlops_release_queued release_id=%s dataset_id=%s" + (" task_id=%s" if with_id else "")
    assert record.args == (release.id, dataset.id) + (("task-1",) if with_id else ())
    assert record.getMessage() == f"event=mlops_release_queued release_id={release.id} dataset_id={dataset.id}" + (
        " task_id=task-1" if with_id else ""
    )
    assert "train.csv" not in logging.Formatter().format(record)


@pytest.mark.parametrize("stage", ["create", "enqueue"])
def test_failure_leaves_matching_release_state_and_one_safe_log(release_args, monkeypatch, stage):
    obj, release_model, dataset, files, delay = release_args
    secret = "PRIVATE_RELEASE_BODY_SENTINEL"
    error = RuntimeError(secret)
    if stage == "enqueue":
        delay.side_effect = error
    else:
        monkeypatch.setattr(release_model.objects, "create", Mock(side_effect=error))
    captured = []
    monkeypatch.setattr(dataset_release.logger, "handle", captured.append)
    with pytest.raises(serializers.ValidationError) as raised:
        obj._create_from_files({"dataset": dataset, "version": "v1.0.0"}, *files)
    assert secret not in str(raised.value)
    if stage == "enqueue":
        release = release_model.objects.get(dataset=dataset)
        assert release.status == DatasetReleaseStatus.FAILED
        release_id = str(release.id)
    else:
        delay.assert_not_called()
        assert not release_model.objects.filter(dataset=dataset).exists()
        release_id = ""

    (record,) = (item for item in captured if item.levelno == logging.ERROR)
    assert record.msg == "event=mlops_release_failed dataset_id=%s release_id=%s failed_stage=%s error_type=%s"
    assert record.args == (str(dataset.id), release_id, stage, "RuntimeError")
    assert (
        record.getMessage()
        == f"event=mlops_release_failed dataset_id={dataset.id} release_id={release_id} failed_stage={stage} error_type=RuntimeError"
    )
    assert record.exc_info[2] is error.__traceback__ is not None
    assert record.exc_info[1] is not error
    assert str(error) == secret
    rendered = logging.Formatter().format(record)
    assert "_create_from_files" in rendered
    assert secret not in rendered
