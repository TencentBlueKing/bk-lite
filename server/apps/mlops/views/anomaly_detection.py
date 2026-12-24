import requests
from rest_framework import status
from rest_framework.decorators import action

from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.drf_response import drf_error
from apps.mlops.filters.anomaly_detection import (
    AnomalyDetectionDatasetFilter,
    AnomalyDetectionDatasetReleaseFilter,
    AnomalyDetectionServingFilter,
    AnomalyDetectionTrainDataFilter,
    AnomalyDetectionTrainJobFilter,
)
from apps.mlops.models import AlgorithmConfig
from apps.mlops.models.anomaly_detection import (
    AnomalyDetectionDataset,
    AnomalyDetectionDatasetRelease,
    AnomalyDetectionServing,
    AnomalyDetectionTrainData,
    AnomalyDetectionTrainJob,
)
from apps.mlops.predict_url_builder import build_predict_url
from apps.mlops.serializers.anomaly_detection import (
    AnomalyDetectionDatasetReleaseSerializer,
    AnomalyDetectionDatasetSerializer,
    AnomalyDetectionServingSerializer,
    AnomalyDetectionTrainDataSerializer,
    AnomalyDetectionTrainJobSerializer,
)
from apps.mlops.utils.i18n import mlops_message
from apps.mlops.views.actions import (
    AlgorithmConfigActions,
    StandardServingActions,
    StandardTrainJobActions,
)
from apps.mlops.views.algorithm_config import BaseAlgorithmConfigViewSet
from apps.mlops.views.base import TeamModelViewSet, algorithm_crud_permissions
from apps.mlops.views.dataset import BaseDatasetReleaseViewSet, DatasetChildViewSet
from apps.mlops.views.model_serving import BaseModelServingViewSet
from apps.mlops.views.prediction import predict_batch
from apps.mlops.views.training import BaseTrainJobViewSet
from config.drf.pagination import CustomPageNumberPagination

_CrudPermissions = algorithm_crud_permissions("anomaly_detection")


class AnomalyDetectionDatasetViewSet(_CrudPermissions, TeamModelViewSet):
    queryset = AnomalyDetectionDataset.objects.all()
    serializer_class = AnomalyDetectionDatasetSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = AnomalyDetectionDatasetFilter
    ordering = ("-id",)
    permission_key = "dataset.anomaly_detection_dataset"


class AnomalyDetectionTrainJobViewSet(StandardTrainJobActions, _CrudPermissions, BaseTrainJobViewSet):
    destroy = HasPermission("anomaly_detection-Delete")(StandardTrainJobActions.destroy)
    get_run_data_list = HasPermission("anomaly_detection-View")(StandardTrainJobActions.get_run_data_list)
    delete_run = HasPermission("anomaly_detection-Delete")(StandardTrainJobActions.delete_run)
    get_runs_metrics_list = HasPermission("anomaly_detection-View")(StandardTrainJobActions.get_runs_metrics_list)
    get_metric_data = HasPermission("anomaly_detection-View")(StandardTrainJobActions.get_metric_data)
    get_run_params = HasPermission("anomaly_detection-View")(StandardTrainJobActions.get_run_params)

    queryset = AnomalyDetectionTrainJob.objects.select_related("dataset_version", "dataset_version__dataset").all()
    serializer_class = AnomalyDetectionTrainJobSerializer
    filterset_class = AnomalyDetectionTrainJobFilter
    pagination_class = CustomPageNumberPagination
    ordering = ("-id",)
    permission_key = "train_job.anomaly_detection_train_job"

    MLFLOW_PREFIX = "AnomalyDetection"  # MLflow 命名前缀

    @action(detail=True, methods=["post"], url_path="train")
    @HasPermission("anomaly_detection-Train")
    def train(self, request, pk=None):
        """
        启动训练任务
        """
        return self._start_training(request)

    @action(detail=True, methods=["post"], url_path="stop")
    @HasPermission("anomaly_detection-Stop")
    def stop(self, request, *args, **kwargs):
        """
        停止训练任务
        """
        return self._stop_training(request)

    @action(detail=True, methods=["get"], url_path="model_versions")
    @HasPermission("anomaly_detection-View")
    def get_model_versions(self, request, pk=None):
        """
        获取训练任务对应模型的所有版本列表
        """
        return super().get_model_versions(request, pk=pk)

    @action(detail=True, methods=["get"], url_path="runs/(?P<run_id>[^/]+)/download_model")
    @HasPermission("anomaly_detection-View")
    def download_model(self, request, pk=None, run_id: str = ""):
        """
        从 MLflow 下载模型并直接返回 ZIP 文件

        简化版本：直接从 MLflow 拉取 artifact → 打包 → 浏览器下载
        """

        return super().download_model(request, pk=pk, run_id=run_id)


class AnomalyDetectionTrainDataViewSet(_CrudPermissions, DatasetChildViewSet):
    """异常检测训练数据视图集"""

    queryset = AnomalyDetectionTrainData.objects.select_related("dataset").all()
    serializer_class = AnomalyDetectionTrainDataSerializer
    filterset_class = AnomalyDetectionTrainDataFilter
    pagination_class = CustomPageNumberPagination
    permission_key = "dataset.anomaly_detection_train_data"


class AnomalyDetectionDatasetReleaseViewSet(_CrudPermissions, BaseDatasetReleaseViewSet):
    """异常检测数据集发布版本视图集"""

    queryset = AnomalyDetectionDatasetRelease.objects.select_related("dataset").all()
    serializer_class = AnomalyDetectionDatasetReleaseSerializer
    filterset_class = AnomalyDetectionDatasetReleaseFilter
    pagination_class = CustomPageNumberPagination
    permission_key = "dataset.anomaly_detection_dataset_release"
    mark_archive_description = True

    @action(detail=True, methods=["get"], url_path="download")
    @HasPermission("anomaly_detection-View")
    def download(self, request, *args, **kwargs):
        """
        下载数据集版本的 ZIP 文件
        """
        return super().download(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="archive")
    @HasPermission("anomaly_detection-Edit")
    def archive(self, request, *args, **kwargs):
        """
        归档数据集版本(将状态改为 archived)
        """
        return super().archive(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="unarchive")
    @HasPermission("anomaly_detection-Edit")
    def unarchive(self, request, *args, **kwargs):
        """
        恢复已归档的数据集版本(将状态改为 published)
        """
        return super().unarchive(request, *args, **kwargs)


class AnomalyDetectionServingViewSet(StandardServingActions, BaseModelServingViewSet):
    list = HasPermission("anomaly_detection-View")(StandardServingActions.list)
    destroy = HasPermission("anomaly_detection-Delete")(StandardServingActions.destroy)
    create = HasPermission("anomaly_detection-Add")(StandardServingActions.create)
    update = HasPermission("anomaly_detection-Edit")(StandardServingActions.update)
    start = HasPermission("anomaly_detection-Start")(StandardServingActions.start)
    stop = HasPermission("anomaly_detection-Stop")(StandardServingActions.stop)
    remove = HasPermission("anomaly_detection-Remove")(StandardServingActions.remove)

    queryset = AnomalyDetectionServing.objects.select_related("train_job", "train_job__dataset_version", "train_job__dataset_version__dataset").all()
    serializer_class = AnomalyDetectionServingSerializer
    filterset_class = AnomalyDetectionServingFilter
    pagination_class = CustomPageNumberPagination
    permission_key = "serving.anomaly_detection_serving"

    MLFLOW_PREFIX = "AnomalyDetection"  # MLflow 命名前缀
    catch_tracker_configuration_error = True

    @HasPermission("anomaly_detection-View")
    def retrieve(self, request, *args, **kwargs):
        response = super().retrieve(request, *args, **kwargs)
        return self._sync_detail_status(request, response)

    @action(detail=True, methods=["post"], url_path="predict")
    @HasPermission("anomaly_detection-Predict")
    def predict(self, request, *args, **kwargs):
        """
        调用 serving 服务进行异常检测

        URL: POST /api/v1/mlops/anomaly_detection_servings/{pk}/predict/

        请求参数:
            data: 历史时间序列数据数组 [{"timestamp": "...", "value": ...}, ...]

        返回格式:
            预测服务的响应（通常为 {"success": true, "data": [...], "metadata": {...}, "error": null}）
        """
        try:
            serving = self.get_object()
            return predict_batch(self, request, serving, field="data", build_url=build_predict_url, post=requests.post)
        except requests.exceptions.Timeout as e:
            self._log_failure("predict_timeout", e, serving.id)
            return drf_error(mlops_message(request, "error.serving_prediction_timeout_exceeded", seconds=60), status=status.HTTP_504_GATEWAY_TIMEOUT)
        except requests.exceptions.ConnectionError as e:
            self._log_failure("predict_connect", e, serving.id)
            return drf_error(
                mlops_message(request, "error.serving_prediction_connection_failed", detail=str(e)), status=status.HTTP_503_SERVICE_UNAVAILABLE
            )
        except requests.exceptions.RequestException as e:
            self._log_failure("predict_request", e, serving.id)
            return drf_error(
                mlops_message(request, "error.serving_prediction_request_failed", detail=str(e)), status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
        except Exception as e:
            self._log_failure("predict", e, serving.id)
            return drf_error(mlops_message(request, "error.serving_prediction_failed", detail=str(e)), status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class AnomalyDetectionAlgorithmConfigViewSet(AlgorithmConfigActions, _CrudPermissions, BaseAlgorithmConfigViewSet):
    """异常检测算法配置视图集"""

    partial_update = HasPermission("anomaly_detection-Edit")(AlgorithmConfigActions.partial_update)
    by_type = HasPermission("anomaly_detection-View")(AlgorithmConfigActions.by_type)
    get_image = HasPermission("anomaly_detection-View")(AlgorithmConfigActions.get_image)

    algorithm_type = "anomaly_detection"
    queryset = AlgorithmConfig.objects.filter(algorithm_type=algorithm_type)
    permission_key = "algorithm.anomaly_detection_algorithm_config"
