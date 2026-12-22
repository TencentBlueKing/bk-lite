"""
日志聚类相关的 Celery 任务
"""

from celery import shared_task

from apps.mlops.tasks.base import DatasetPublishConfig, build_base_metadata, count_txt_samples
from apps.mlops.tasks.publication import PUBLISH_OPTIONS, publish_dataset


def _build_log_clustering_metadata(*args, **kwargs):
    return build_base_metadata(
        *args,
        **kwargs,
        extra_fields={
            "data_type": "text",
            "format": "txt",
        },
    )


def _release_model():
    from apps.mlops.models.log_clustering import LogClusteringDatasetRelease

    return LogClusteringDatasetRelease


def _get_config():
    """延迟加载配置，避免循环导入"""
    from apps.mlops.models.log_clustering import LogClusteringTrainData

    return DatasetPublishConfig(
        release_model=_release_model(),
        train_data_model=LogClusteringTrainData,
        task_type="log_clustering",
        file_extension="txt",
        storage_prefix="log_clustering_datasets",
        count_samples=count_txt_samples,
        build_metadata=_build_log_clustering_metadata,
    )


@shared_task(**PUBLISH_OPTIONS)
def publish_dataset_release_async(self, release_id, train_file_id, val_file_id, test_file_id):
    return publish_dataset(self, _get_config, _release_model, release_id, train_file_id, val_file_id, test_file_id)
