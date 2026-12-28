from rest_framework import routers

from apps.mlops.views.anomaly_detection import (
    AnomalyDetectionAlgorithmConfigViewSet,
    AnomalyDetectionDatasetReleaseViewSet,
    AnomalyDetectionDatasetViewSet,
    AnomalyDetectionServingViewSet,
    AnomalyDetectionTrainDataViewSet,
    AnomalyDetectionTrainJobViewSet,
)
from apps.mlops.views.classification import (
    ClassificationAlgorithmConfigViewSet,
    ClassificationDatasetReleaseViewSet,
    ClassificationDatasetViewSet,
    ClassificationServingViewSet,
    ClassificationTrainDataViewSet,
    ClassificationTrainJobViewSet,
)
from apps.mlops.views.image_classification import (
    ImageClassificationAlgorithmConfigViewSet,
    ImageClassificationDatasetReleaseViewSet,
    ImageClassificationDatasetViewSet,
    ImageClassificationServingViewSet,
    ImageClassificationTrainDataViewSet,
    ImageClassificationTrainJobViewSet,
)
from apps.mlops.views.log_clustering import (
    LogClusteringAlgorithmConfigViewSet,
    LogClusteringDatasetReleaseViewSet,
    LogClusteringDatasetViewSet,
    LogClusteringServingViewSet,
    LogClusteringTrainDataViewSet,
    LogClusteringTrainJobViewSet,
)
from apps.mlops.views.object_detection import (
    ObjectDetectionAlgorithmConfigViewSet,
    ObjectDetectionDatasetReleaseViewSet,
    ObjectDetectionDatasetViewSet,
    ObjectDetectionServingViewSet,
    ObjectDetectionTrainDataViewSet,
    ObjectDetectionTrainJobViewSet,
)
from apps.mlops.views.timeseries_predict import (
    TimeSeriesPredictAlgorithmConfigViewSet,
    TimeSeriesPredictDatasetReleaseViewSet,
    TimeSeriesPredictDatasetViewSet,
    TimeSeriesPredictServingViewSet,
    TimeSeriesPredictTrainDataViewSet,
    TimeSeriesPredictTrainJobViewSet,
)

router = routers.DefaultRouter()


def _register(prefix, **resources):
    """按各算法现有的 API 根目录顺序注册。路径同时作为反向解析的 basename。"""
    for resource, viewset in resources.items():
        name = f"{prefix}_{resource}"
        router.register(name, viewset, basename=name)


_register(
    "anomaly_detection",
    algorithm_configs=AnomalyDetectionAlgorithmConfigViewSet,
    datasets=AnomalyDetectionDatasetViewSet,
    train_data=AnomalyDetectionTrainDataViewSet,
    train_jobs=AnomalyDetectionTrainJobViewSet,
    dataset_releases=AnomalyDetectionDatasetReleaseViewSet,
    servings=AnomalyDetectionServingViewSet,
)

_register(
    "timeseries_predict",
    algorithm_configs=TimeSeriesPredictAlgorithmConfigViewSet,
    datasets=TimeSeriesPredictDatasetViewSet,
    train_data=TimeSeriesPredictTrainDataViewSet,
    train_jobs=TimeSeriesPredictTrainJobViewSet,
    servings=TimeSeriesPredictServingViewSet,
    dataset_releases=TimeSeriesPredictDatasetReleaseViewSet,
)

_register(
    "classification",
    algorithm_configs=ClassificationAlgorithmConfigViewSet,
    datasets=ClassificationDatasetViewSet,
    train_data=ClassificationTrainDataViewSet,
    train_jobs=ClassificationTrainJobViewSet,
    dataset_releases=ClassificationDatasetReleaseViewSet,
    servings=ClassificationServingViewSet,
)

_register(
    "image_classification",
    algorithm_configs=ImageClassificationAlgorithmConfigViewSet,
    datasets=ImageClassificationDatasetViewSet,
    train_data=ImageClassificationTrainDataViewSet,
    dataset_releases=ImageClassificationDatasetReleaseViewSet,
    train_jobs=ImageClassificationTrainJobViewSet,
    servings=ImageClassificationServingViewSet,
)

_register(
    "object_detection",
    algorithm_configs=ObjectDetectionAlgorithmConfigViewSet,
    datasets=ObjectDetectionDatasetViewSet,
    train_data=ObjectDetectionTrainDataViewSet,
    dataset_releases=ObjectDetectionDatasetReleaseViewSet,
    train_jobs=ObjectDetectionTrainJobViewSet,
    servings=ObjectDetectionServingViewSet,
)

_register(
    "log_clustering",
    algorithm_configs=LogClusteringAlgorithmConfigViewSet,
    datasets=LogClusteringDatasetViewSet,
    train_data=LogClusteringTrainDataViewSet,
    train_jobs=LogClusteringTrainJobViewSet,
    dataset_releases=LogClusteringDatasetReleaseViewSet,
    servings=LogClusteringServingViewSet,
)

urlpatterns = router.urls
