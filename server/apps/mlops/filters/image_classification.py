from django_filters import (
    CharFilter,
    NumberFilter,
)

from apps.mlops.filters.base import (
    DatasetFilter,
    ImageDatasetReleaseFilter,
    ImageServingFilter,
    ImageTrainJobFilter,
    SplitTrainDataFilter,
)
from apps.mlops.models.image_classification import (
    ImageClassificationDataset,
    ImageClassificationDatasetRelease,
    ImageClassificationServing,
    ImageClassificationTrainData,
    ImageClassificationTrainJob,
)


class ImageClassificationDatasetFilter(DatasetFilter):
    """图片分类数据集过滤器"""

    created_by = CharFilter(field_name="created_by", lookup_expr="icontains", label="创建者名称")

    class Meta:
        model = ImageClassificationDataset
        fields = ["name", "created_by"]


class ImageClassificationTrainDataFilter(SplitTrainDataFilter):
    """图片分类训练数据过滤器"""

    dataset = NumberFilter(field_name="dataset__id", label="数据集ID")

    class Meta:
        model = ImageClassificationTrainData
        fields = [
            "name",
            "dataset",
            "is_train_data",
            "is_val_data",
            "is_test_data",
            "created_by",
        ]


class ImageClassificationDatasetReleaseFilter(ImageDatasetReleaseFilter):
    """图片分类数据集发布版本过滤器"""

    class Meta:
        model = ImageClassificationDatasetRelease
        fields = ["name", "version", "dataset", "status", "created_by"]


class ImageClassificationTrainJobFilter(ImageTrainJobFilter):
    """图片分类训练任务过滤器"""

    class Meta:
        model = ImageClassificationTrainJob
        fields = ["name", "algorithm", "status", "dataset_version", "created_by"]


class ImageClassificationServingFilter(ImageServingFilter):
    """图片分类服务过滤器"""

    class Meta:
        model = ImageClassificationServing
        fields = ["name", "train_job", "status", "port", "created_by"]
