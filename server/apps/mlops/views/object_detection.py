import requests
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.core.logger import mlops_logger as logger
from apps.core.utils.drf_response import drf_error
from apps.mlops.filters.object_detection import (
    ObjectDetectionDatasetFilter,
    ObjectDetectionDatasetReleaseFilter,
    ObjectDetectionServingFilter,
    ObjectDetectionTrainDataFilter,
    ObjectDetectionTrainJobFilter,
)
from apps.mlops.models import AlgorithmConfig
from apps.mlops.models.object_detection import (
    ObjectDetectionDataset,
    ObjectDetectionDatasetRelease,
    ObjectDetectionServing,
    ObjectDetectionTrainData,
    ObjectDetectionTrainJob,
)
from apps.mlops.predict_response import map_predict_upstream_status
from apps.mlops.predict_url_builder import build_predict_url
from apps.mlops.serializers.object_detection import (
    ObjectDetectionDatasetReleaseSerializer,
    ObjectDetectionDatasetSerializer,
    ObjectDetectionServingSerializer,
    ObjectDetectionTrainDataSerializer,
    ObjectDetectionTrainJobSerializer,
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
from apps.mlops.views.prediction import validate_batch
from apps.mlops.views.training import BaseImageTrainJobViewSet
from config.drf.pagination import CustomPageNumberPagination

_CrudPermissions = algorithm_crud_permissions("object_detection")


class ObjectDetectionDatasetViewSet(_CrudPermissions, TeamModelViewSet):
    """目标检测数据集视图集"""

    queryset = ObjectDetectionDataset.objects.all()
    serializer_class = ObjectDetectionDatasetSerializer
    filterset_class = ObjectDetectionDatasetFilter
    pagination_class = CustomPageNumberPagination
    ordering = ("-id",)
    permission_key = "dataset.object_detection_dataset"


class ObjectDetectionTrainDataViewSet(ImageTrainDataActions, BaseImageTrainDataViewSet):
    """目标检测训练数据视图集（重构：支持ZIP文件上传）"""

    list = HasPermission("object_detection-View")(ImageTrainDataActions.list)
    retrieve = HasPermission("object_detection-View")(ImageTrainDataActions.retrieve)
    destroy = HasPermission("object_detection-Delete")(ImageTrainDataActions.destroy)
    create = HasPermission("object_detection-Add")(ImageTrainDataActions.create)
    update = HasPermission("object_detection-Edit")(ImageTrainDataActions.update)
    download = HasPermission("object_detection-View")(ImageTrainDataActions.download)

    queryset = ObjectDetectionTrainData.objects.select_related("dataset").all()
    serializer_class = ObjectDetectionTrainDataSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ObjectDetectionTrainDataFilter
    ordering = ("-id",)
    permission_key = "dataset.object_detection_train_data"


class ObjectDetectionDatasetReleaseViewSet(DatasetReleaseActions, _CrudPermissions, BaseDatasetReleaseViewSet):
    """目标检测数据集发布版本视图集"""

    download = HasPermission("object_detection-View")(DatasetReleaseActions.download)
    archive = HasPermission("object_detection-Edit")(DatasetReleaseActions.archive)
    unarchive = HasPermission("object_detection-Edit")(DatasetReleaseActions.unarchive)

    queryset = ObjectDetectionDatasetRelease.objects.select_related("dataset").all()
    serializer_class = ObjectDetectionDatasetReleaseSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ObjectDetectionDatasetReleaseFilter
    ordering = ("-created_at",)
    permission_key = "dataset.object_detection_dataset_release"
    require_file_name = False


class ObjectDetectionTrainJobViewSet(StandardTrainJobActions, _CrudPermissions, BaseImageTrainJobViewSet):
    """目标检测训练任务视图集"""

    destroy = HasPermission("object_detection-Delete")(StandardTrainJobActions.destroy)
    get_run_data_list = HasPermission("object_detection-View")(StandardTrainJobActions.get_run_data_list)
    delete_run = HasPermission("object_detection-Delete")(StandardTrainJobActions.delete_run)
    get_runs_metrics_list = HasPermission("object_detection-View")(StandardTrainJobActions.get_runs_metrics_list)
    get_metric_data = HasPermission("object_detection-View")(StandardTrainJobActions.get_metric_data)
    get_run_params = HasPermission("object_detection-View")(StandardTrainJobActions.get_run_params)

    queryset = ObjectDetectionTrainJob.objects.select_related("dataset_version", "dataset_version__dataset").all()
    serializer_class = ObjectDetectionTrainJobSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ObjectDetectionTrainJobFilter
    ordering = ("-created_at",)
    permission_key = "train_tasks.object_detection_train_job"

    # MLflow 前缀
    MLFLOW_PREFIX = "ObjectDetection"

    @action(detail=True, methods=["post"], url_path="train")
    @HasPermission("object_detection-Train")
    def train(self, request, pk=None):
        """
        启动目标检测训练任务
        """
        return self._start_training(request)

    @action(detail=True, methods=["post"], url_path="stop")
    @HasPermission("object_detection-Stop")
    def stop(self, request, *args, **kwargs):
        """
        停止目标检测训练任务
        """
        return self._stop_training(request)

    @action(detail=True, methods=["get"], url_path="model_versions")
    @HasPermission("object_detection-View")
    def get_model_versions(self, request, pk=None):
        """
        获取训练任务对应模型的所有版本列表（从MLflow）
        """
        return super().get_model_versions(request, pk=pk)

    @action(detail=True, methods=["get"], url_path="runs/(?P<run_id>[^/]+)/download_model")
    @HasPermission("object_detection-View")
    def download_model(self, request, pk=None, run_id: str = ""):
        """
        从 MLflow 下载模型并直接返回 ZIP 文件

        Args:
            run_id: MLflow run ID
        """
        return super().download_model(request, pk=pk, run_id=run_id)


class ObjectDetectionServingViewSet(StandardServingActions, BaseImageServingViewSet):
    """目标检测服务视图集"""

    list = HasPermission("object_detection-View")(StandardServingActions.list)
    destroy = HasPermission("object_detection-Delete")(StandardServingActions.destroy)
    create = HasPermission("object_detection-Add")(StandardServingActions.create)
    update = HasPermission("object_detection-Edit")(StandardServingActions.update)
    start = HasPermission("object_detection-Start")(StandardServingActions.start)
    stop = HasPermission("object_detection-Stop")(StandardServingActions.stop)
    remove = HasPermission("object_detection-Remove")(StandardServingActions.remove)

    queryset = ObjectDetectionServing.objects.select_related("train_job", "train_job__dataset_version", "train_job__dataset_version__dataset").all()
    serializer_class = ObjectDetectionServingSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ObjectDetectionServingFilter
    ordering = ("-created_at",)
    permission_key = "serving.object_detection_serving"

    # MLflow 前缀
    MLFLOW_PREFIX = "ObjectDetection"

    @HasPermission("object_detection-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="predict")
    @HasPermission("object_detection-Predict")
    def predict(self, request, *args, **kwargs):
        """
        调用目标检测 serving 服务进行预测

        请求参数:
            images: base64编码的图片数据列表，list[str]
            config: 可选推理配置参数（dict）

        Returns:
            目标检测结果（边界框、类别、置信度）
        """
        serving = self.get_object()

        # 验证容器信息
        if not serving.container_info or not isinstance(serving.container_info, dict):
            return drf_error(mlops_message(request, "error.serving_not_started"), status=status.HTTP_400_BAD_REQUEST)

        try:
            predict_url = build_predict_url(
                serving_id=f"ObjectDetection_Serving_{serving.id}",
                container_info=serving.container_info,
            )
        except ValueError as e:
            return drf_error(mlops_message(request, str(e)), status=status.HTTP_400_BAD_REQUEST)
        images = request.data.get("images")
        config = request.data.get("config")
        invalid = validate_batch(request, "images", images)
        if invalid is not None:
            return invalid

        try:
            payload = {"images": images}
            if config is not None:
                payload["config"] = config

            # 调用推理服务
            response = requests.post(predict_url, json=payload, timeout=60)
            mapped_status = map_predict_upstream_status(response.status_code)
            if mapped_status != status.HTTP_500_INTERNAL_SERVER_ERROR:
                return drf_error(
                    mlops_message(
                        request,
                        "error.serving_inference_service_error",
                        detail=response.text,
                    ),
                    status=mapped_status,
                )
            response.raise_for_status()

            result = response.json()

            return Response(result)

        except requests.exceptions.Timeout:
            logger.error(f"推理请求超时: {predict_url}")
            return drf_error(mlops_message(request, "error.serving_inference_timeout"), status=status.HTTP_504_GATEWAY_TIMEOUT)
        except requests.exceptions.ConnectionError as e:
            logger.error(f"无法连接推理服务: {predict_url}, 错误: {e}")
            return drf_error(
                mlops_message(request, "error.serving_inference_connection_failed", detail=str(e)), status=status.HTTP_503_SERVICE_UNAVAILABLE
            )
        except requests.exceptions.HTTPError as e:
            logger.error(f"推理服务返回错误: {e}")
            return drf_error(
                mlops_message(request, "error.serving_inference_service_error", detail=str(e)), status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
        except Exception as e:
            logger.error(f"目标检测推理失败: {str(e)}", exc_info=True)
            return drf_error(mlops_message(request, "error.serving_inference_failed", detail=str(e)), status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class ObjectDetectionAlgorithmConfigViewSet(AlgorithmConfigActions, _CrudPermissions, BaseAlgorithmConfigViewSet):
    """目标检测算法配置视图集"""

    partial_update = HasPermission("object_detection-Edit")(AlgorithmConfigActions.partial_update)
    by_type = HasPermission("object_detection-View")(AlgorithmConfigActions.by_type)
    get_image = HasPermission("object_detection-View")(AlgorithmConfigActions.get_image)

    algorithm_type = "object_detection"
    queryset = AlgorithmConfig.objects.filter(algorithm_type=algorithm_type)
    permission_key = "algorithm.object_detection_algorithm_config"
