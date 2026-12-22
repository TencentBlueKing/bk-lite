"""Tests for image_classification / object_detection Celery task modules.

Covers the pure ``prepare_class_mappings`` class-merging logic for object
detection plus the cheap early-return branches (already-finished, missing file,
SoftTimeLimit / generic failure) of both image-heavy publish tasks.
"""
import logging
from unittest.mock import Mock

import pydantic.root_model  # noqa
import pytest
from celery.exceptions import SoftTimeLimitExceeded
from django.utils import translation

from apps.mlops.constants import DatasetReleaseStatus
from apps.mlops.tasks import image_classification as ic_task
from apps.mlops.tasks import image_publication
from apps.mlops.tasks import object_detection as od_task
from apps.mlops.tasks.base import DatasetReleaseBusy
from apps.mlops.tasks.object_detection import prepare_class_mappings
from apps.mlops.utils.i18n import mlops_message_for_locale

pytestmark = pytest.mark.unit


# ---------------- prepare_class_mappings (pure) ----------------


def test_prepare_class_mappings_merges_identical():
    train = {"classes": ["cat", "dog"]}
    val = {"classes": ["cat", "dog"]}
    test = {"classes": ["cat", "dog"]}
    global_classes, train_map, val_map, test_map, warnings = prepare_class_mappings(train, val, test)
    assert global_classes == ["cat", "dog"]
    assert train_map == {0: 0, 1: 1}
    assert test_map == {0: 0, 1: 1}
    assert warnings["conflicts"] == []


def test_prepare_class_mappings_extends_from_val():
    train = {"classes": ["cat"]}
    val = {"classes": ["cat", "dog"]}
    global_classes, *_, warnings = prepare_class_mappings(train, val, None)
    assert global_classes == ["cat", "dog"]
    assert warnings["conflicts"] == []


def test_prepare_class_mappings_no_test_returns_empty_test_map():
    train = {"classes": ["cat"]}
    val = {"classes": ["cat"]}
    _, _, _, test_map, _ = prepare_class_mappings(train, val, None)
    assert test_map == {}


def test_prepare_class_mappings_conflict_raises():
    train = {"classes": ["cat", "dog"]}
    val = {"classes": ["cat", "bird"]}  # id 1 conflict: dog vs bird
    with pytest.raises(ValueError) as exc:
        prepare_class_mappings(train, val, None)
    assert "类别名称冲突" in str(exc.value)


def test_prepare_class_mappings_invalid_train_meta():
    with pytest.raises(ValueError):
        prepare_class_mappings({}, {"classes": ["a"]}, None)


def test_prepare_class_mappings_invalid_train_classes():
    with pytest.raises(ValueError):
        prepare_class_mappings({"classes": []}, {"classes": ["a"]}, None)


def test_prepare_class_mappings_invalid_val_meta():
    with pytest.raises(ValueError):
        prepare_class_mappings({"classes": ["a"]}, {}, None)


def test_prepare_class_mappings_invalid_test_meta_type():
    with pytest.raises(ValueError):
        prepare_class_mappings({"classes": ["a"]}, {"classes": ["a"]}, "not-a-dict")


class _TruthyEmptyList(list):
    """布尔值为真但迭代为空，用于走到 classes 全空分支。"""

    def __bool__(self):
        return True

    def __iter__(self):
        return iter(())


@pytest.mark.parametrize("locale", [None, "zh-Hans", "en"])
@pytest.mark.parametrize(
    ("train", "val", "test", "key", "values"),
    [
        ({}, {"classes": ["a"]}, None, "error.train_meta_must_be_nonempty_dict", {}),
        ({"classes": []}, {"classes": ["a"]}, None, "error.train_meta_classes_must_be_nonempty_list", {}),
        ({"classes": ["a"]}, {}, None, "error.val_meta_must_be_nonempty_dict", {}),
        ({"classes": ["a"]}, {"classes": []}, None, "error.val_meta_classes_must_be_nonempty_list", {}),
        ({"classes": ["a"]}, {"classes": ["a"]}, "not-a-dict", "error.test_meta_must_be_dict", {}),
        ({"classes": ["a"]}, {"classes": ["a"]}, {"classes": "nope"}, "error.test_meta_classes_must_be_list", {}),
        (
            {"classes": _TruthyEmptyList()},
            {"classes": _TruthyEmptyList()},
            None,
            "error.dataset_classes_all_empty",
            {},
        ),
        (
            {"classes": ["cat", "dog"]},
            {"classes": ["kitten", "bird"]},
            None,
            "error.dataset_class_name_conflict",
            {"detail": "class_id=0: expected='cat', actual='kitten'; class_id=1: expected='dog', actual='bird'"},
        ),
    ],
)
def test_prepare_class_mappings_errors_match_active_locale(locale, train, val, test, key, values):
    expected_locale = "zh-Hans" if locale is None else locale
    with translation.override(locale):
        with pytest.raises(ValueError) as exc:
            prepare_class_mappings(train, val, test)

    assert type(exc.value) is ValueError
    assert str(exc.value) == mlops_message_for_locale(expected_locale, key, **values)


# ---------------- early-return branches (DB) ----------------


def _od_release(status):
    from apps.mlops.models.object_detection import ObjectDetectionDataset, ObjectDetectionDatasetRelease

    ds = ObjectDetectionDataset.objects.create(name="ds", description="", team=[1])
    return ObjectDetectionDatasetRelease.objects.create(
        name="r",
        description="",
        dataset=ds,
        version="v1",
        dataset_file="x.zip",
        status=status,
        metadata={},
        file_size=1,
    )


def _ic_release(status):
    from apps.mlops.models.image_classification import ImageClassificationDataset, ImageClassificationDatasetRelease

    ds = ImageClassificationDataset.objects.create(name="ds", description="", team=[1])
    return ImageClassificationDatasetRelease.objects.create(
        name="r",
        description="",
        dataset=ds,
        version="v1",
        dataset_file="x.zip",
        status=status,
        metadata={},
        file_size=1,
    )


@pytest.mark.django_db
def test_object_detection_skips_already_published():
    rel = _od_release(DatasetReleaseStatus.PUBLISHED)
    result = od_task.publish_dataset_release_async.run(rel.id, 1, 2, 3)
    assert result["result"] is False
    assert "published" in result["reason"]


@pytest.mark.django_db
def test_object_detection_missing_file_marks_failed():
    rel = _od_release(DatasetReleaseStatus.PENDING)
    # train data ids don't exist -> DoesNotExist -> generic handler marks failed
    result = od_task.publish_dataset_release_async.run(rel.id, 9991, 9992, 9993)
    assert result["result"] is False
    assert "error" in result
    rel.refresh_from_db()
    assert rel.status == "failed"


@pytest.mark.django_db
def test_object_detection_soft_timeout_marks_failed(monkeypatch):
    rel = _od_release(DatasetReleaseStatus.PENDING)

    # force the inner train-data fetch to raise SoftTimeLimitExceeded
    from apps.mlops.models.object_detection import ObjectDetectionTrainData

    def boom(*a, **k):
        raise SoftTimeLimitExceeded()

    monkeypatch.setattr(ObjectDetectionTrainData.objects, "get", boom)
    result = od_task.publish_dataset_release_async.run(rel.id, 1, 2, 3)
    assert result["reason"] == "Task timeout"
    rel.refresh_from_db()
    assert rel.status == "failed"


@pytest.mark.django_db
def test_image_classification_skips_already_failed():
    rel = _ic_release(DatasetReleaseStatus.FAILED)
    result = ic_task.publish_dataset_release_async.run(rel.id, 1, 2, 3)
    assert result["result"] is False
    assert "failed" in result["reason"]


@pytest.mark.django_db
def test_image_classification_missing_file_marks_failed():
    rel = _ic_release(DatasetReleaseStatus.PENDING)
    result = ic_task.publish_dataset_release_async.run(rel.id, 9991, 9992, 9993)
    assert result["result"] is False
    assert "error" in result
    rel.refresh_from_db()
    assert rel.status == "failed"


@pytest.mark.django_db
def test_image_classification_soft_timeout_marks_failed(monkeypatch):
    rel = _ic_release(DatasetReleaseStatus.PENDING)
    from apps.mlops.models.image_classification import ImageClassificationTrainData

    def boom(*a, **k):
        raise SoftTimeLimitExceeded()

    monkeypatch.setattr(ImageClassificationTrainData.objects, "get", boom)
    result = ic_task.publish_dataset_release_async.run(rel.id, 1, 2, 3)
    assert result["reason"] == "Task timeout"
    rel.refresh_from_db()
    assert rel.status == "failed"


@pytest.mark.parametrize("task_module", [ic_task, od_task])
def test_image_task_retries_busy_release_without_marking_failed(monkeypatch, task_module):
    assert task_module.publish_dataset_release_async.max_retries is None

    def busy(*args, **kwargs):
        raise DatasetReleaseBusy(retry_after=23)

    retry_error = RuntimeError("celery retry requested")
    retry_mock = Mock(return_value=retry_error)
    mark_mock = Mock()
    monkeypatch.setattr(image_publication, "claim_dataset_release", busy)
    monkeypatch.setattr(image_publication, "mark_release_as_failed", mark_mock)
    monkeypatch.setattr(task_module.publish_dataset_release_async, "retry", retry_mock)

    with pytest.raises(RuntimeError, match="celery retry requested"):
        task_module.publish_dataset_release_async.run(88, 1, 2, 3)

    retry_kwargs = retry_mock.call_args.kwargs
    assert isinstance(retry_kwargs["exc"], DatasetReleaseBusy)
    assert retry_kwargs["countdown"] == 23
    assert retry_kwargs["max_retries"] is None
    mark_mock.assert_not_called()


@pytest.mark.parametrize("task_module", [ic_task, od_task])
def test_enforce_image_task_does_not_fail_release_before_claim(monkeypatch, task_module):
    monkeypatch.setenv("MLOPS_DATASET_RELEASE_EXECUTION_MODE", "enforce")

    def claim_error(*args, **kwargs):
        raise RuntimeError("claim unavailable")

    mark_mock = Mock()
    monkeypatch.setattr(image_publication, "claim_dataset_release", claim_error)
    monkeypatch.setattr(image_publication, "mark_release_as_failed", mark_mock)

    result = task_module.publish_dataset_release_async.run(89, 1, 2, 3)

    assert result == {"result": False, "error": "claim unavailable"}
    mark_mock.assert_not_called()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("module", "create_release", "kind"),
    [(ic_task, _ic_release, "image_classification"), (od_task, _od_release, "object_detection")],
)
@pytest.mark.parametrize("timeout", [False, True])
def test_image_failure_logs_only_one_safe_traceback(monkeypatch, module, create_release, kind, timeout):
    monkeypatch.setenv("MLOPS_DATASET_RELEASE_EXECUTION_MODE", "shadow")
    release = create_release(DatasetReleaseStatus.PENDING)
    release_model, train_model = module._load_models()
    error = (SoftTimeLimitExceeded if timeout else RuntimeError)("PRIVATE_IMAGE_SENTINEL")

    def fail_lookup(*args, **kwargs):
        raise error

    monkeypatch.setattr(train_model.objects, "get", fail_lookup)
    records = []
    monkeypatch.setattr(image_publication.logger, "handle", records.append)
    result = module.publish_dataset_release_async.run(release.id, 1, 2, 3)

    assert result == ({"result": False, "reason": "Task timeout"} if timeout else {"result": False, "error": str(error)})
    release.refresh_from_db()
    assert release.status == "failed"
    assert release.metadata["error"] == ("任务超时" if timeout else str(error))
    trace, = [record for record in records if record.levelno == logging.ERROR]
    assert trace.msg == "event=mlops_image_release_failed kind=%s release_id=%s failed_stage=%s error_type=%s"
    assert trace.args == (kind, release.id, "load_inputs", type(error).__name__)
    assert trace.getMessage() == f"event=mlops_image_release_failed kind={kind} release_id={release.id} failed_stage=load_inputs error_type={type(error).__name__}"
    assert trace.exc_info[1] is not error
    assert trace.exc_info[2] is error.__traceback__ is not None
    assert "fail_lookup" in logging.Formatter().format(trace)
    marked, = [record for record in records if record.msg.startswith("event=mlops_release_marked_failed")]
    assert marked.msg == "event=mlops_release_marked_failed model=%s release_id=%s"
    assert marked.args == (release_model.__name__, release.id)
    assert marked.getMessage() == f"event=mlops_release_marked_failed model={release_model.__name__} release_id={release.id}"
    assert marked.exc_info is None
    assert all("PRIVATE_IMAGE_SENTINEL" not in logging.Formatter().format(record) for record in records)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("module", "create_release", "kind"),
    [(ic_task, _ic_release, "image_classification"), (od_task, _od_release, "object_detection")],
)
@pytest.mark.parametrize("stale_at", ["upload", "finalize", None])
def test_image_publish_checks_ownership_before_committing_empty_splits(monkeypatch, module, create_release, kind, stale_at):
    monkeypatch.setenv("MLOPS_DATASET_RELEASE_EXECUTION_MODE", "shadow")
    release = create_release(DatasetReleaseStatus.PENDING)
    _, train_model = module._load_models()
    inputs = [train_model(name=name, metadata={"classes": ["cat"]}) for name in ("train", "val", "test")]
    monkeypatch.setattr(train_model.objects, "get", Mock(side_effect=inputs))
    upload = Mock(return_value=None if stale_at == "upload" else "PRIVATE_PATH_SENTINEL")
    finalize = Mock(return_value=stale_at is None)
    monkeypatch.setattr(image_publication, "save_dataset_release_object", upload)
    monkeypatch.setattr(image_publication, "finalize_uploaded_dataset_release", finalize)
    records = []
    monkeypatch.setattr(image_publication.logger, "handle", records.append)

    result = module.publish_dataset_release_async.run(release.id, 1, 2, 3)
    upload.assert_called_once()
    assert finalize.call_count == int(stale_at != "upload")
    event, = [record for record in records if record.msg.startswith("event=mlops_image_release")]
    assert event.exc_info is None
    if stale_at:
        assert result == {"result": False, "reason": "Stale execution"}
        assert event.levelno == logging.WARNING
        assert event.msg == "event=mlops_image_release_stale kind=%s release_id=%s failed_stage=%s"
        assert event.args == (kind, release.id, stale_at)
        assert event.getMessage() == f"event=mlops_image_release_stale kind={kind} release_id={release.id} failed_stage={stale_at}"
    else:
        assert result["result"] is True
        assert result["metadata"]["splits"] == {}
        size = finalize.call_args.kwargs["file_size"]
        assert event.levelno == logging.INFO
        assert event.msg == "event=mlops_image_released kind=%s release_id=%s bytes=%s"
        assert event.args == (kind, release.id, size)
        assert event.getMessage() == f"event=mlops_image_released kind={kind} release_id={release.id} bytes={size}"
    assert all("PRIVATE_PATH_SENTINEL" not in logging.Formatter().format(record) for record in records)
