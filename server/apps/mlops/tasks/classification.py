"""
分类任务相关的 Celery 任务
"""

from celery import shared_task

from apps.mlops.tasks.base import DatasetPublishConfig, build_base_metadata, count_csv_samples
from apps.mlops.tasks.publication import PUBLISH_OPTIONS, publish_dataset


def _release_model():
    from apps.mlops.models.classification import ClassificationDatasetRelease

    return ClassificationDatasetRelease


def _get_config():
    """延迟加载配置，避免循环导入"""
    from apps.mlops.models.classification import ClassificationTrainData

    return DatasetPublishConfig(
        release_model=_release_model(),
        train_data_model=ClassificationTrainData,
        task_type="classification",
        file_extension="csv",
        storage_prefix="classification_datasets",
        count_samples=count_csv_samples,
        build_metadata=build_base_metadata,
    )


@shared_task(**PUBLISH_OPTIONS)
def publish_dataset_release_async(self, release_id, train_file_id, val_file_id, test_file_id):
    return publish_dataset(self, _get_config, _release_model, release_id, train_file_id, val_file_id, test_file_id)
