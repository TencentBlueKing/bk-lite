from django_filters import (
    BooleanFilter,
    CharFilter,
    FilterSet,
    NumberFilter,
)

from apps.mlops.filters.base import DatasetFilter, DatasetReleaseFilter
from apps.mlops.models.anomaly_detection import (
    AnomalyDetectionDataset,
    AnomalyDetectionDatasetRelease,
    AnomalyDetectionServing,
    AnomalyDetectionTrainData,
    AnomalyDetectionTrainJob,
)


class AnomalyDetectionDatasetFilter(DatasetFilter):
    """异常检测数据集过滤器"""

    class Meta:
        model = AnomalyDetectionDataset
        fields = ["name", "created_by"]


class AnomalyDetectionTrainJobFilter(FilterSet):
    class Meta:
        model = AnomalyDetectionTrainJob
        fields = {
            "name": ["exact", "icontains"],
            "status": ["exact"],
            "algorithm": ["exact"],
        }


class AnomalyDetectionTrainDataFilter(FilterSet):
    """异常检测训练数据过滤器"""

    name = CharFilter(field_name="name", lookup_expr="icontains", label="训练数据名称")
    dataset = NumberFilter(field_name="dataset__id", label="数据集ID")
    dataset_name = CharFilter(field_name="dataset__name", lookup_expr="icontains", label="数据集名称")
    is_train_data = BooleanFilter(field_name="is_train_data", label="是否为训练数据")
    is_val_data = BooleanFilter(field_name="is_val_data", label="是否为验证数据")
    is_test_data = BooleanFilter(field_name="is_test_data", label="是否为测试数据")

    class Meta:
        model = AnomalyDetectionTrainData
        fields = ["name", "dataset", "dataset_name", "is_train_data", "is_val_data", "is_test_data"]


class AnomalyDetectionDatasetReleaseFilter(DatasetReleaseFilter):
    """异常检测数据集发布版本过滤器"""

    name = CharFilter(field_name="name", lookup_expr="icontains", label="发布版本名称")
    status = CharFilter(field_name="status", label="发布状态")
    dataset = CharFilter(field_name="dataset", label="数据集ID")

    class Meta:
        model = AnomalyDetectionDatasetRelease
        fields = ["name", "version", "status", "dataset", "created_by"]


class AnomalyDetectionServingFilter(FilterSet):
    """异常检测服务过滤器"""

    class Meta:
        model = AnomalyDetectionServing
        fields = {
            "name": ["exact", "icontains"],
            "train_job": ["exact"],
            "status": ["exact"],
        }
