from django_filters import (
    CharFilter,
    DateTimeFilter,
    FilterSet,
    NumberFilter,
)

from apps.mlops.filters.base import DatasetFilter, ImageDatasetReleaseFilter, ImageServingFilter, ImageTrainJobFilter
from apps.mlops.models.object_detection import (
    ObjectDetectionDataset,
    ObjectDetectionDatasetRelease,
    ObjectDetectionServing,
    ObjectDetectionTrainData,
    ObjectDetectionTrainJob,
)


class ObjectDetectionDatasetFilter(DatasetFilter):
    """目标检测数据集过滤器"""

    created_by = CharFilter(field_name="created_by", lookup_expr="icontains", label="创建者名称")

    class Meta:
        model = ObjectDetectionDataset
        fields = ["name", "created_by"]


class ObjectDetectionTrainDataFilter(FilterSet):
    """目标检测训练数据过滤器"""

    name = CharFilter(field_name="name", lookup_expr="icontains", label="训练数据名称")
    dataset = NumberFilter(field_name="dataset__id", label="数据集ID")
    dataset__name = CharFilter(field_name="dataset__name", lookup_expr="icontains", label="数据集名称")
    created_by = CharFilter(field_name="created_by", lookup_expr="icontains", label="创建者")
    created_at_start = DateTimeFilter(field_name="created_at", lookup_expr="gte", label="创建时间开始")
    created_at_end = DateTimeFilter(field_name="created_at", lookup_expr="lte", label="创建时间结束")

    class Meta:
        model = ObjectDetectionTrainData
        fields = ["name", "dataset", "created_by"]


class ObjectDetectionDatasetReleaseFilter(ImageDatasetReleaseFilter):
    """目标检测数据集发布版本过滤器"""

    class Meta:
        model = ObjectDetectionDatasetRelease
        fields = ["name", "version", "dataset", "status", "created_by"]


class ObjectDetectionTrainJobFilter(ImageTrainJobFilter):
    """目标检测训练任务过滤器"""

    class Meta:
        model = ObjectDetectionTrainJob
        fields = ["name", "algorithm", "status", "dataset_version", "created_by"]


class ObjectDetectionServingFilter(ImageServingFilter):
    """目标检测服务过滤器"""

    class Meta:
        model = ObjectDetectionServing
        fields = ["name", "train_job", "status", "port", "created_by"]
