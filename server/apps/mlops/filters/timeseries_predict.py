from django_filters import (
    CharFilter,
    ChoiceFilter,
)

from apps.mlops.filters.base import (
    DatasetFilter,
    DatasetReleaseFilter,
    ServingFilter,
    SplitTrainDataFilter,
    TrainJobFilter,
)
from apps.mlops.models.timeseries_predict import (
    TimeSeriesPredictDataset,
    TimeSeriesPredictDatasetRelease,
    TimeSeriesPredictServing,
    TimeSeriesPredictTrainData,
    TimeSeriesPredictTrainJob,
)


class TimeSeriesPredictDatasetFilter(DatasetFilter):
    """时间序列预测数据集过滤器"""

    class Meta:
        model = TimeSeriesPredictDataset
        fields = ["name", "created_by"]


class TimeSeriesPredictTrainJobFilter(TrainJobFilter):
    """时间序列预测训练任务过滤器"""

    status = ChoiceFilter(
        field_name="status",
        choices=TimeSeriesPredictTrainJob._meta.get_field("status").choices,
        label="任务状态",
    )

    class Meta:
        model = TimeSeriesPredictTrainJob
        fields = ["name", "status", "algorithm", "dataset_version", "created_by"]


class TimeSeriesPredictTrainDataFilter(SplitTrainDataFilter):
    """时间序列预测训练数据过滤器"""

    class Meta:
        model = TimeSeriesPredictTrainData
        fields = [
            "name",
            "dataset",
            "is_train_data",
            "is_val_data",
            "is_test_data",
            "created_by",
        ]


class TimeSeriesPredictServingFilter(ServingFilter):
    """时间序列预测服务过滤器"""

    status = ChoiceFilter(
        field_name="status",
        choices=TimeSeriesPredictServing._meta.get_field("status").choices,
        label="服务状态",
    )
    model_version = CharFilter(field_name="model_version", lookup_expr="icontains", label="模型版本")

    class Meta:
        model = TimeSeriesPredictServing
        fields = ["name", "status", "model_version", "train_job", "created_by"]


class TimeSeriesPredictDatasetReleaseFilter(DatasetReleaseFilter):
    """时间序列预测数据集发布版本过滤器"""

    name = CharFilter(field_name="name", lookup_expr="icontains", label="发布版本名称")
    status = ChoiceFilter(
        field_name="status",
        choices=TimeSeriesPredictDatasetRelease._meta.get_field("status").choices,
        label="发布状态",
    )
    dataset = CharFilter(field_name="dataset", label="数据集ID")

    class Meta:
        model = TimeSeriesPredictDatasetRelease
        fields = ["name", "version", "status", "dataset", "created_by"]
