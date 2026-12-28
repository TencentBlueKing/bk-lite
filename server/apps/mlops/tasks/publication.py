"""CSV、文本发布的 Celery 执行边界。图像任务有不同超时和失败响应。"""

from collections.abc import Callable

from django.db.models import Model

from apps.core.logger import mlops_logger as logger
from apps.core.logger import safe_exception_info
from apps.mlops.tasks.base import (
    DatasetPublishConfig,
    DatasetReleaseAttempt,
    DatasetReleaseBusy,
    mark_release_as_failed,
    publish_dataset_release_base,
)

PUBLISH_OPTIONS = {
    "bind": True,
    "max_retries": None,
    "soft_time_limit": 3600,
    "time_limit": 3660,
    "acks_late": True,
    "reject_on_worker_lost": True,
}


def publish_dataset(
    task,
    get_config: Callable[[], DatasetPublishConfig],
    release_model: Callable[[], type[Model]],
    release_id: int,
    train_file_id: int,
    val_file_id: int,
    test_file_id: int,
):
    attempt = DatasetReleaseAttempt()
    stage = "load_config"
    try:
        config = get_config()
        stage = "publish"
        return publish_dataset_release_base(config, release_id, train_file_id, val_file_id, test_file_id, attempt=attempt)
    except DatasetReleaseBusy as error:
        raise task.retry(exc=error, countdown=error.retry_after, max_retries=None)
    except Exception as error:
        logger.error(
            "event=mlops_dataset_release_failed release_id=%s failed_stage=%s error_type=%s",
            release_id,
            stage,
            type(error).__name__,
            exc_info=safe_exception_info(error),
        )
        # shadow 模式下，配置尚未加载成功也要按所属模型标记失败。
        if attempt.can_mark_failure():
            mark_release_as_failed(
                release_model(),
                release_id,
                owner_token=attempt.owner_token,
                cleanup_owner_token=attempt.candidate_token,
            )
        raise
