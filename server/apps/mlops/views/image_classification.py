import requests
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.core.logger import mlops_logger as logger
from apps.core.utils.drf_response import drf_error
from apps.mlops.filters.image_classification import (
    ImageClassificationDatasetFilter,
    ImageClassificationDatasetReleaseFilter,
    ImageClassificationServingFilter,
    ImageClassificationTrainDataFilter,
    ImageClassificationTrainJobFilter,
)
from apps.mlops.models import AlgorithmConfig
from apps.mlops.models.image_classification import (
    ImageClassificationDataset,
    ImageClassificationDatasetRelease,
    ImageClassificationServing,
    ImageClassificationTrainData,
    ImageClassificationTrainJob,
)
from apps.mlops.predict_url_builder import build_predict_url
from apps.mlops.serializers.image_classification import (
    ImageClassificationDatasetReleaseSerializer,
    ImageClassificationDatasetSerializer,
    ImageClassificationServingSerializer,
    ImageClassificationTrainDataSerializer,
    ImageClassificationTrainJobSerializer,
)
from apps.mlops.utils.i18n import mlops_message
from apps.mlops.views.actions import (
    AlgorithmConfigActions,
    DatasetReleaseActions,
    ImageTrainDataActions,
    StandardServingActions,
    StandardTrainJobActions,
)
from apps.mlops.views.algorithm_config import BaseAlgorithmConfigViewSet
from apps.mlops.views.base import TeamModelViewSet, algorithm_crud_permissions
from apps.mlops.views.dataset import BaseDatasetReleaseViewSet, BaseImageTrainDataViewSet
from apps.mlops.views.image_serving import BaseImageServingViewSet
from apps.mlops.views.prediction import predict_batch
from apps.mlops.views.training import BaseImageTrainJobViewSet
from config.drf.pagination import CustomPageNumberPagination

_CrudPermissions = algorithm_crud_permissions("image_classification")


class ImageClassificationDatasetViewSet(_CrudPermissions, TeamModelViewSet):
    queryset = ImageClassificationDataset.objects.all()
    serializer_class = ImageClassificationDatasetSerializer
    filterset_class = ImageClassificationDatasetFilter
    pagination_class = CustomPageNumberPagination
    ordering = ("-id",)
    permission_key = "dataset.image_classification_dataset"


class ImageClassificationTrainDataViewSet(ImageTrainDataActions, BaseImageTrainDataViewSet):
    """图片分类训练数据视图集（重构：支持ZIP文件上传）"""

    list = HasPermission("image_classification-View")(ImageTrainDataActions.list)
    retrieve = HasPermission("image_classification-View")(ImageTrainDataActions.retrieve)
    destroy = HasPermission("image_classification-Delete")(ImageTrainDataActions.destroy)
    create = HasPermission("image_classification-Add")(ImageTrainDataActions.create)
    update = HasPermission("image_classification-Edit")(ImageTrainDataActions.update)
    download = HasPermission("image_classification-View")(ImageTrainDataActions.download)

    queryset = ImageClassificationTrainData.objects.select_related("dataset").all()
    serializer_class = ImageClassificationTrainDataSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ImageClassificationTrainDataFilter
    ordering = ("-id",)
    permission_key = "dataset.image_classification_train_data"

    @action(detail=True, methods=["get"], url_path="download_metadata")
    @HasPermission("image_classification-View")
    def download_metadata(self, request, pk=None):
        """下载训练数据 metadata JSON 文件"""
        try:
            instance = self.get_object()

            if not instance.metadata:
                return drf_error(mlops_message(request, "error.training_data_metadata_not_found"), status=status.HTTP_404_NOT_FOUND)

            # 返回 JSON 格式的 metadata
            return Response(instance.metadata, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(f"获取 metadata 失败: {str(e)}", exc_info=True)
            return drf_error(
                mlops_message(request, "error.training_data_metadata_fetch_failed", detail=str(e)),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class ImageClassificationDatasetReleaseViewSet(DatasetReleaseActions, _CrudPermissions, BaseDatasetReleaseViewSet):
    """图片分类数据集发布版本视图集"""

    download = HasPermission("image_classification-View")(DatasetReleaseActions.download)
    archive = HasPermission("image_classification-Edit")(DatasetReleaseActions.archive)
    unarchive = HasPermission("image_classification-Edit")(DatasetReleaseActions.unarchive)

    queryset = ImageClassificationDatasetRelease.objects.select_related("dataset").all()
    serializer_class = ImageClassificationDatasetReleaseSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ImageClassificationDatasetReleaseFilter
    ordering = ("-created_at",)
    permission_key = "dataset.image_classification_dataset_release"
    require_file_name = False


class ImageClassificationTrainJobViewSet(StandardTrainJobActions, _CrudPermissions, BaseImageTrainJobViewSet):
    """图片分类训练任务视图集"""

    destroy = HasPermission("image_classification-Delete")(StandardTrainJobActions.destroy)
    get_run_data_list = HasPermission("image_classification-View")(StandardTrainJobActions.get_run_data_list)
    delete_run = HasPermission("image_classification-Delete")(StandardTrainJobActions.delete_run)
    get_runs_metrics_list = HasPermission("image_classification-View")(StandardTrainJobActions.get_runs_metrics_list)
    get_metric_data = HasPermission("image_classification-View")(StandardTrainJobActions.get_metric_data)
    get_run_params = HasPermission("image_classification-View")(StandardTrainJobActions.get_run_params)

    queryset = ImageClassificationTrainJob.objects.select_related("dataset_version", "dataset_version__dataset").all()
    serializer_class = ImageClassificationTrainJobSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ImageClassificationTrainJobFilter
    ordering = ("-created_at",)
    permission_key = "train_job.image_classification_train_job"

    # MLflow 前缀
    MLFLOW_PREFIX = "ImageClassification"

    @action(detail=True, methods=["post"], url_path="train")
    @HasPermission("image_classification-Train")
    def train(self, request, pk=None):
        """
        启动图片分类训练任务
        """
        return self._start_training(request)

    @action(detail=True, methods=["post"], url_path="stop")
    @HasPermission("image_classification-Stop")
    def stop(self, request, *args, **kwargs):
        """
        停止图片分类训练任务
        """
        return self._stop_training(request)

    @action(detail=True, methods=["get"], url_path="model_versions")
    @HasPermission("image_classification-View")
    def get_model_versions(self, request, pk=None):
        """
        获取训练任务对应模型的所有版本列表（从MLflow）
        """
        return super().get_model_versions(request, pk=pk)

    @action(detail=True, methods=["get"], url_path="runs/(?P<run_id>[^/]+)/download_model")
    @HasPermission("image_classification-View")
    def download_model(self, request, pk=None, run_id: str = ""):
        """
        从 MLflow 下载模型并直接返回 ZIP 文件

        Args:
            run_id: MLflow run ID
        """
        return super().download_model(request, pk=pk, run_id=run_id)


class ImageClassificationServingViewSet(StandardServingActions, BaseImageServingViewSet):
    """图片分类服务视图集"""

    list = HasPermission("image_classification-View")(StandardServingActions.list)
    destroy = HasPermission("image_classification-Delete")(StandardServingActions.destroy)
    create = HasPermission("image_classification-Add")(StandardServingActions.create)
    update = HasPermission("image_classification-Edit")(StandardServingActions.update)
    start = HasPermission("image_classification-Start")(StandardServingActions.start)
    stop = HasPermission("image_classification-Stop")(StandardServingActions.stop)
    remove = HasPermission("image_classification-Remove")(StandardServingActions.remove)

    queryset = ImageClassificationServing.objects.select_related(
        "train_job", "train_job__dataset_version", "train_job__dataset_version__dataset"
    ).all()
    serializer_class = ImageClassificationServingSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ImageClassificationServingFilter
    ordering = ("-created_at",)
    permission_key = "serving.image_classification_serving"

    # MLflow 前缀
    MLFLOW_PREFIX = "ImageClassification"

    @HasPermission("image_classification-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="predict")
    @HasPermission("image_classification-Predict")
    def predict(self, request, *args, **kwargs):
        """
        调用 serving 服务进行图片分类预测

        请求参数:
            images: base64编码图片列表（支持纯 base64 或 Data URI），list[str]
            config: 可选推理配置参数（dict）
        """
        try:
            serving = self.get_object()
            return predict_batch(self, request, serving, field="images", build_url=build_predict_url, post=requests.post)
        except requests.exceptions.Timeout as e:
            self._log_failure("predict_timeout", e, serving.id)
            return drf_error(mlops_message(request, "error.serving_prediction_timeout"), status=status.HTTP_504_GATEWAY_TIMEOUT)
        except requests.exceptions.ConnectionError as e:
            self._log_failure("predict_connect", e, serving.id)
            return drf_error(
                mlops_message(request, "error.serving_prediction_connection_failed", detail=str(e)), status=status.HTTP_503_SERVICE_UNAVAILABLE
            )
        except Exception as e:
            self._log_failure("predict", e, kwargs.get("pk"))
            return drf_error(
                mlops_message(request, "error.serving_prediction_request_failed", detail=str(e)), status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class ImageClassificationAlgorithmConfigViewSet(AlgorithmConfigActions, _CrudPermissions, BaseAlgorithmConfigViewSet):
    """图片分类算法配置视图集"""

    partial_update = HasPermission("image_classification-Edit")(AlgorithmConfigActions.partial_update)
    by_type = HasPermission("image_classification-View")(AlgorithmConfigActions.by_type)
    get_image = HasPermission("image_classification-View")(AlgorithmConfigActions.get_image)

    algorithm_type = "image_classification"
    queryset = AlgorithmConfig.objects.filter(algorithm_type=algorithm_type)
    permission_key = "algorithm.image_classification_algorithm_config"
