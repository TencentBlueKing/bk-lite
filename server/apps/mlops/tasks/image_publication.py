"""图像数据集发布任务。两种图像布局共享归档与发布流程，失败时返回原结果字典。"""

import json
import shutil
import tempfile
import zipfile
from pathlib import Path

from celery.exceptions import SoftTimeLimitExceeded
from django_minio_backend import MinioBackend, iso_date_prefix

from apps.core.logger import mlops_logger as logger
from apps.core.logger import safe_exception_info
from apps.mlops.tasks.base import (
    DatasetReleaseAttempt,
    DatasetReleaseBusy,
    build_publish_object_name,
    claim_dataset_release,
    finalize_uploaded_dataset_release,
    mark_release_as_failed,
    prepare_claim_storage,
    save_dataset_release_object,
)
from apps.mlops.utils.zip_extract_budget import ZipExtractBudget, extract_zip_with_budget

IMAGE_PUBLISH_OPTIONS = {
    "bind": True,
    "max_retries": None,
    "soft_time_limit": 7200,
    "time_limit": 7260,
    "acks_late": True,
    "reject_on_worker_lost": True,
}
ZIP_COPY_CHUNK_SIZE = 64 * 1024


def extract_splits(root: Path, inputs, *, create_split_dirs=False):
    """同一次发布的三个 ZIP 共用一个预算。ImageFolder 在源文件为空时也创建分片目录。"""
    budget = ZipExtractBudget.from_env()
    for name, data in inputs.items():
        if create_split_dirs:
            (root / name).mkdir()
        if not data.train_data or not data.train_data.name:
            continue
        extracted = root.parent / f"{name}_extract"
        extracted.mkdir()
        archive = root.parent / f"{name}_temp.zip"
        with data.train_data.open("rb") as source, archive.open("wb") as target:
            shutil.copyfileobj(source, target, length=ZIP_COPY_CHUNK_SIZE)
        extract_zip_with_budget(archive, extracted, budget)
        yield name, extracted, data


def _build_archive(path, root, inputs, file_ids, build_layout):
    root.mkdir()
    layout, classes, splits = build_layout(root, inputs)
    metadata = {
        "total_images": sum(split["total"] for split in splits.values()),
        "classes": classes,
        "num_classes": len(classes),
        "format": layout,
        "splits": splits,
        "source": {
            "type": "manual_selection",
            **{f"{name}_file_id": value for name, value in file_ids.items()},
            **{f"{name}_file_name": data.name for name, data in inputs.items()},
        },
    }
    with (root / "dataset_metadata.json").open("w", encoding="utf-8") as target:
        json.dump(metadata, target, ensure_ascii=False, indent=2)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for directory, _, files in root.walk():
            for filename in files:
                item = directory / filename
                archive.write(item, item.relative_to(root))
    return metadata


def publish_image_dataset(task, release_id, train_file_id, val_file_id, test_file_id, *, kind, load_models, build_layout):
    attempt = DatasetReleaseAttempt()
    stage = "claim"
    try:
        release_model, train_model = load_models()
        claim = claim_dataset_release(release_model, release_id, attempt=attempt)
        storage = prepare_claim_storage(claim)
        if not claim.acquired:
            return {"result": False, "reason": claim.reason}
        execution_token = claim.owner_token
        cleanup_token = execution_token or attempt.candidate_token
        if storage is None:
            storage = MinioBackend(bucket_name="munchkin-public", replace_existing=execution_token is not None)

        stage = "load_inputs"
        dataset = claim.release.dataset
        version = claim.release.version
        file_ids = {"train": train_file_id, "val": val_file_id, "test": test_file_id}
        inputs = {name: train_model.objects.get(id=pk, dataset=dataset) for name, pk in file_ids.items()}

        stage = "archive"
        with tempfile.TemporaryDirectory() as temp_dir:
            filename = f"{kind}_dataset_{dataset.name}_{version}.zip"
            path = Path(temp_dir) / filename
            metadata = _build_archive(path, Path(temp_dir) / "dataset", inputs, file_ids, build_layout)
            size = path.stat().st_size

            stage = "upload"
            with path.open("rb") as source:
                object_name = build_publish_object_name(filename, execution_token)
                object_path = f"{kind}_datasets/{dataset.id}/{iso_date_prefix(dataset, object_name)}"
                saved_path = save_dataset_release_object(storage, source, object_path, release_model, release_id, execution_token, cleanup_token)
            stage = "upload" if saved_path is None else "finalize"
            if saved_path is None or not finalize_uploaded_dataset_release(
                storage, saved_path, release_model, release_id, execution_token, file_size=size, metadata=metadata, cleanup_owner_token=cleanup_token
            ):
                logger.warning("event=mlops_image_release_stale kind=%s release_id=%s failed_stage=%s", kind, release_id, stage)
                return {"result": False, "reason": "Stale execution"}

            logger.info("event=mlops_image_released kind=%s release_id=%s bytes=%s", kind, release_id, size)
            return {"result": True, "release_id": release_id, "version": version, "file_size_mb": size / 1024 / 1024, "metadata": metadata}

    except DatasetReleaseBusy as error:
        raise task.retry(exc=error, countdown=error.retry_after, max_retries=None)
    except Exception as error:
        logger.error(
            "event=mlops_image_release_failed kind=%s release_id=%s failed_stage=%s error_type=%s",
            kind,
            release_id,
            stage,
            type(error).__name__,
            exc_info=safe_exception_info(error),
        )
        timeout = isinstance(error, SoftTimeLimitExceeded)
        if attempt.can_mark_failure():
            release_model, _ = load_models()
            mark_release_as_failed(
                release_model,
                release_id,
                "任务超时" if timeout else str(error),
                owner_token=attempt.owner_token,
                cleanup_owner_token=attempt.candidate_token,
            )
        if timeout:
            return {"result": False, "reason": "Task timeout"}
        return {"result": False, "error": str(error)}
