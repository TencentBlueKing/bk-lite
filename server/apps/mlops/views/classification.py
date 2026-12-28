import requests
from rest_framework import status
from rest_framework.decorators import action

from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.drf_response import drf_error
from apps.mlops.filters.classification import (
    ClassificationDatasetFilter,
    ClassificationDatasetReleaseFilter,
    ClassificationServingFilter,
    ClassificationTrainDataFilter,
    ClassificationTrainJobFilter,
)
from apps.mlops.models import AlgorithmConfig
from apps.mlops.models.classification import (
    ClassificationDataset,
    ClassificationDatasetRelease,
    ClassificationServing,
    ClassificationTrainData,
    ClassificationTrainJob,
)
from apps.mlops.predict_url_builder import build_predict_url
from apps.mlops.serializers.classification import (
    ClassificationDatasetReleaseSerializer,
    ClassificationDatasetSerializer,
    ClassificationServingSerializer,
    ClassificationTrainDataSerializer,
    ClassificationTrainJobSerializer,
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

_CrudPermissions = algorithm_crud_permissions("classification")


class ClassificationDatasetViewSet(_CrudPermissions, TeamModelViewSet):
    queryset = ClassificationDataset.objects.all()
    serializer_class = ClassificationDatasetSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ClassificationDatasetFilter
    ordering = ("-id",)
    permission_key = "dataset.classification_dataset"


class ClassificationServingViewSet(StandardServingActions, BaseModelServingViewSet):
    list = HasPermission("classification-View")(StandardServingActions.list)
    destroy = HasPermission("classification-Delete")(StandardServingActions.destroy)
    create = HasPermission("classification-Add")(StandardServingActions.create)
    update = HasPermission("classification-Edit")(StandardServingActions.update)
    start = HasPermission("classification-Start")(StandardServingActions.start)
    stop = HasPermission("classification-Stop")(StandardServingActions.stop)
    remove = HasPermission("classification-Remove")(StandardServingActions.remove)

    queryset = ClassificationServing.objects.select_related("train_job", "train_job__dataset_version", "train_job__dataset_version__dataset").all()
    serializer_class = ClassificationServingSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ClassificationServingFilter
    ordering = ("-id",)
    permission_key = "serving.classification_serving"

    MLFLOW_PREFIX = "Classification"  # MLflow 命名前缀
    missing_tracker_key = "error.system_configuration_error"

    @HasPermission("classification-View")
    def retrieve(self, request, *args, **kwargs):
        response = super().retrieve(request, *args, **kwargs)
        return self._sync_detail_status(request, response)

    @action(detail=True, methods=["post"], url_path="predict")
    @HasPermission("classification-Predict")
    def predict(self, request, *args, **kwargs):
        """
        调用 serving 服务进行文本分类预测

        请求参数:
            texts: 待预测文本列表，list[str]，例如 ["text1", "text2"]
            config: 可选推理配置参数（dict）
        """
        try:
            serving = self.get_object()
            return predict_batch(self, request, serving, field="texts", build_url=build_predict_url, post=requests.post)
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


class ClassificationTrainDataViewSet(_CrudPermissions, DatasetChildViewSet):
    queryset = ClassificationTrainData.objects.select_related("dataset").all()
    serializer_class = ClassificationTrainDataSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ClassificationTrainDataFilter
    ordering = ("-id",)
    permission_key = "dataset.classification_train_data"


class ClassificationTrainJobViewSet(StandardTrainJobActions, _CrudPermissions, BaseTrainJobViewSet):
    destroy = HasPermission("classification-Delete")(StandardTrainJobActions.destroy)
    get_run_data_list = HasPermission("classification-View")(StandardTrainJobActions.get_run_data_list)
    delete_run = HasPermission("classification-Delete")(StandardTrainJobActions.delete_run)
    get_runs_metrics_list = HasPermission("classification-View")(StandardTrainJobActions.get_runs_metrics_list)
    get_metric_data = HasPermission("classification-View")(StandardTrainJobActions.get_metric_data)
    get_run_params = HasPermission("classification-View")(StandardTrainJobActions.get_run_params)

    queryset = ClassificationTrainJob.objects.select_related("dataset_version", "dataset_version__dataset").all()
    serializer_class = ClassificationTrainJobSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ClassificationTrainJobFilter
    ordering = ("-id",)
    permission_key = "train_job.classification_train_job"

    MLFLOW_PREFIX = "Classification"  # MLflow 命名前缀

    @action(detail=True, methods=["post"], url_path="train")
    @HasPermission("classification-Train")
    def train(self, request, pk=None):
        """
        启动训练任务
        """
        return self._start_training(request)

    @action(detail=True, methods=["post"], url_path="stop")
    @HasPermission("classification-Stop")
    def stop(self, request, *args, **kwargs):
        """
        停止训练任务
        """
        return self._stop_training(request)

    @action(detail=True, methods=["get"], url_path="model_versions")
    @HasPermission("classification-View")
    def get_model_versions(self, request, pk=None):
        """
        获取训练任务对应模型的所有版本列表
        """
        return super().get_model_versions(request, pk=pk)

    @action(detail=True, methods=["get"], url_path="runs/(?P<run_id>[^/]+)/download_model")
    @HasPermission("classification-View")
    def download_model(self, request, pk=None, run_id: str = ""):
        """
        从 MLflow 下载模型并直接返回 ZIP 文件
        """
        return super().download_model(request, pk=pk, run_id=run_id)


class ClassificationDatasetReleaseViewSet(_CrudPermissions, BaseDatasetReleaseViewSet):
    """分类数据集发布版本视图集"""

    queryset = ClassificationDatasetRelease.objects.select_related("dataset").all()
    serializer_class = ClassificationDatasetReleaseSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ClassificationDatasetReleaseFilter
    ordering = ("-id",)
    permission_key = "dataset.classification_dataset_release"

    @action(detail=True, methods=["get"], url_path="download")
    @HasPermission("classification-View")
    def download(self, request, *args, **kwargs):
        """
        下载数据集版本的 ZIP 文件
        """
        return super().download(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="archive")
    @HasPermission("classification-Edit")
    def archive(self, request, *args, **kwargs):
        """归档数据集版本。"""
        return super().archive(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="unarchive")
    @HasPermission("classification-Edit")
    def unarchive(self, request, *args, **kwargs):
        """恢复归档的数据集版本。"""
        return super().unarchive(request, *args, **kwargs)


class ClassificationAlgorithmConfigViewSet(AlgorithmConfigActions, _CrudPermissions, BaseAlgorithmConfigViewSet):
    """文本分类算法配置视图集"""

    partial_update = HasPermission("classification-Edit")(AlgorithmConfigActions.partial_update)
    by_type = HasPermission("classification-View")(AlgorithmConfigActions.by_type)
    get_image = HasPermission("classification-View")(AlgorithmConfigActions.get_image)

    algorithm_type = "classification"
    queryset = AlgorithmConfig.objects.filter(algorithm_type=algorithm_type)
    permission_key = "algorithm.classification_algorithm_config"
