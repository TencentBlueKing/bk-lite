"""部署预置日志聚类模型在发布列表中的记录。

增加一只日志聚类算法时，把算法名加入 BUILTIN_LOG_CLUSTERING_ALGORITHMS。
初始化会按这个名字写入训练任务和发布记录。预测地址使用训练任务的 algorithm。
"""

from apps.mlops.services.builtin_timeseries import preset_base_url

BUILTIN_LOG_CLUSTERING_ALGORITHMS = ("Spell",)


def ensure_builtin_log_clustering_records() -> dict[str, int | bool]:
    """按算法幂等写入内置训练任务和发布记录。只写数据库。"""
    from django.core.management.base import CommandError

    from apps.core.logger import mlops_logger as logger
    from apps.mlops.models.log_clustering import LogClusteringServing, LogClusteringTrainJob
    from apps.system_mgmt.utils.group_utils import GroupUtils

    if not preset_base_url():
        logger.info("event=builtin_log_clustering_init_skipped reason=preset_base_url_absent")
        return {"created_train_jobs": 0, "created_servings": 0, "skipped": True}

    group = GroupUtils.builtin_root()
    if group is None:
        raise CommandError("默认组织 Default 不存在，无法写入预置日志聚类发布记录")

    created_train_jobs = 0
    created_servings = 0
    for algorithm in BUILTIN_LOG_CLUSTERING_ALGORITHMS:
        train_job = LogClusteringTrainJob.objects.filter(is_builtin=True, algorithm=algorithm).first()
        if train_job is None:
            train_job = LogClusteringTrainJob(
                name=algorithm,
                description="",
                team=[group.id],
                algorithm=algorithm,
                is_builtin=True,
                dataset_version=None,
                hyperopt_config={},
            )
            train_job.save()
            created_train_jobs += 1
        serving = LogClusteringServing.objects.filter(is_builtin=True, train_job=train_job).first()
        if serving is None:
            LogClusteringServing.objects.create(
                name=algorithm,
                description="",
                team=[group.id],
                train_job=train_job,
                is_builtin=True,
                model_version="latest",
                container_info={},
            )
            created_servings += 1

    logger.info(
        "event=builtin_log_clustering_init_finished created_train_jobs=%s created_servings=%s",
        created_train_jobs,
        created_servings,
    )
    return {
        "created_train_jobs": created_train_jobs,
        "created_servings": created_servings,
        "skipped": False,
    }
