"""数据集归档、下载与跨算法权限边界。"""

import logging
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from apps.mlops.constants import DatasetReleaseStatus
from apps.mlops.tests.test_views_actions_param import ALGO_IDS, ALGOS, _view_module
from apps.mlops.views import dataset


@pytest.fixture(params=ALGOS, ids=ALGO_IDS)
def release_view(request):
    suffix, _, _, basename = request.param
    view = getattr(_view_module(suffix), f"{basename}DatasetReleaseViewSet")()
    view.kwargs = {"pk": 17}
    view.request = SimpleNamespace(user=SimpleNamespace(permission={"mlops": {f"{suffix}-View", f"{suffix}-Edit"}}))
    release = SimpleNamespace(
        id=17,
        dataset=SimpleNamespace(name="sample"),
        version="v1",
        dataset_file=SimpleNamespace(name="", open=Mock(return_value=BytesIO(b"archive"))),
        status=DatasetReleaseStatus.PUBLISHED,
        description="original",
        save=Mock(),
    )
    view.get_object = Mock(return_value=release)
    return suffix, view, release


def test_archive_writes_only_the_fields_of_this_model(release_view):
    suffix, view, release = release_view
    mark = suffix in {"anomaly_detection", "timeseries_predict", "log_clustering"}
    fields = ["status", "description"] if mark else ["status"]
    assert view.archive(view.request).status_code == 200
    assert release.status == DatasetReleaseStatus.ARCHIVED
    assert release.description == ("[archived] original" if mark else "original")
    release.save.assert_called_once_with(update_fields=fields)
    release.save.reset_mock()
    assert view.unarchive(view.request).status_code == 200
    assert release.status == DatasetReleaseStatus.PUBLISHED
    assert release.description == "original"
    release.save.assert_called_once_with(update_fields=fields)


@pytest.mark.django_db
def test_download_checks_file_name_per_model(release_view):
    suffix, view, release = release_view
    response = view.download(view.request)
    if suffix in {"image_classification", "object_detection"}:
        assert response.status_code == 200
        release.dataset_file.open.assert_called_once_with("rb")
        assert response["Content-Disposition"] == 'attachment; filename="sample_v1.zip"'
        assert b"".join(response.streaming_content) == b"archive"
        response.close()
        assert release.dataset_file.open.return_value.closed
    else:
        assert response.status_code == 404
        release.dataset_file.open.assert_not_called()


def test_other_model_permissions_cannot_access_release(release_view):
    suffix, view, _ = release_view
    other = "classification" if suffix != "classification" else "image_classification"
    view.request.user.permission = {"mlops": {f"{other}-View", f"{other}-Edit"}}
    for action in (view.download, view.archive, view.unarchive):
        assert action(view.request).status_code == 403
    view.get_object.assert_not_called()


@pytest.mark.parametrize("stage", ["archive", "unarchive", "download"])
def test_release_failure_has_single_sanitized_traceback(release_view, stage, monkeypatch):
    _, view, _ = release_view
    _assert_failed_action(view, stage, monkeypatch)


@pytest.mark.parametrize("suffix,basename", [("image_classification", "ImageClassification"), ("object_detection", "ObjectDetection")])
@pytest.mark.parametrize("stage", ["download", "destroy"])
def test_image_training_failure_has_single_sanitized_traceback(suffix, basename, stage, monkeypatch):
    view = getattr(_view_module(suffix), f"{basename}TrainDataViewSet")()
    view.kwargs = {"pk": 17}
    view.request = SimpleNamespace(user=SimpleNamespace(permission={"mlops": {f"{suffix}-View", f"{suffix}-Delete"}}))
    view.get_object = Mock()
    _assert_failed_action(view, stage, monkeypatch)


def _assert_failed_action(view, stage, monkeypatch):
    secret = "PRIVATE_RELEASE_SENTINEL"
    error = RuntimeError(secret)
    view.get_object.side_effect = error
    records = []
    monkeypatch.setattr(dataset.logger, "handle", records.append)
    response = getattr(view, stage)(view.request)
    assert response.status_code == 500 and "error" in response.data
    (record,) = records
    assert record.levelno == logging.ERROR
    assert record.msg == "event=mlops_dataset_action_failed resource=%s object_id=%s failed_stage=%s error_type=%s"
    assert record.args == (view.permission_key, "17", stage, "RuntimeError")
    assert (
        record.getMessage()
        == f"event=mlops_dataset_action_failed resource={view.permission_key} object_id=17 failed_stage={stage} error_type=RuntimeError"
    )
    assert record.exc_info[2] is error.__traceback__ is not None
    assert record.exc_info[1] is not error
    assert str(error) == secret
    rendered = logging.Formatter().format(record)
    assert f"in {stage}" in rendered
    assert secret not in rendered


@pytest.mark.parametrize("suffix,basename", [("image_classification", "ImageClassification"), ("object_detection", "ObjectDetection")])
@pytest.mark.django_db
def test_image_training_zip_and_deletion_use_the_authorized_item(suffix, basename):
    view = getattr(_view_module(suffix), f"{basename}TrainDataViewSet")()
    view.kwargs = {"pk": 17}
    request = SimpleNamespace(user=SimpleNamespace(permission={"mlops": {f"{suffix}-View", f"{suffix}-Delete"}}))
    archive = BytesIO(b"training")
    item = SimpleNamespace(id=17, name="example", train_data=SimpleNamespace(open=Mock(return_value=archive), size=8), delete=Mock())
    view.get_object = lambda: item
    response = view.download(request)
    item.train_data.open.assert_called_once_with("rb")
    assert response["Content-Disposition"] == 'attachment; filename="example_17.zip"'
    assert response["Content-Length"] == "8"
    assert b"".join(response.streaming_content) == b"training"
    response.close()
    assert archive.closed
    assert view.destroy(request).status_code == 204
    item.delete.assert_called_once_with()
