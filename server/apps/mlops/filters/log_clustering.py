from django_filters import (
    CharFilter,
    ChoiceFilter,
    NumberFilter,
)

from apps.mlops.filters.base import (
    DatasetFilter,
    DatasetReleaseFilter,
    ServingFilter,
    SplitTrainDataFilter,
    TrainJobFilter,
)
from apps.mlops.models.log_clustering import (
    LogClusteringDataset,
    LogClusteringDatasetRelease,
    LogClusteringServing,
    LogClusteringTrainData,
    LogClusteringTrainJob,
)


class LogClusteringDatasetFilter(DatasetFilter):
    """日志聚类数据集过滤器"""

    class Meta:
        model = LogClusteringDataset
        fields = ["name", "created_by"]


class LogClusteringTrainJobFilter(TrainJobFilter):
    """日志聚类训练任务过滤器"""

    status = ChoiceFilter(
        field_name="status",
        choices=LogClusteringTrainJob._meta.get_field("status").choices,
        label="任务状态",
    )

    class Meta:
        model = LogClusteringTrainJob
        fields = ["name", "status", "algorithm", "dataset_version", "created_by"]


class LogClusteringTrainDataFilter(SplitTrainDataFilter):
    """日志聚类训练数据过滤器"""

    class Meta:
        model = LogClusteringTrainData
        fields = [
            "name",
            "dataset",
            "is_train_data",
            "is_val_data",
            "is_test_data",
            "created_by",
        ]


class LogClusteringDatasetReleaseFilter(DatasetReleaseFilter):
    """日志聚类数据集发布版本过滤器"""

    name = CharFilter(field_name="name", lookup_expr="icontains", label="发布版本名称")
    status = CharFilter(field_name="status", lookup_expr="exact", label="发布状态")

    class Meta:
        model = LogClusteringDatasetRelease
        fields = ["name", "dataset", "version", "status", "created_by"]


class LogClusteringServingFilter(ServingFilter):
    """日志聚类服务过滤器"""

    status = ChoiceFilter(
        field_name="status",
        choices=LogClusteringServing._meta.get_field("status").choices,
        label="服务状态",
    )
    model_version = CharFilter(field_name="model_version", lookup_expr="icontains", label="模型版本")
    port = NumberFilter(field_name="port", lookup_expr="exact", label="服务端口")

    class Meta:
        model = LogClusteringServing
        fields = ["name", "status", "model_version", "train_job", "port", "created_by"]
