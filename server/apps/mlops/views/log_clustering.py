import os

import requests
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.core.logger import mlops_logger as logger
from apps.core.logger import safe_exception_info
from apps.mlops.filters.log_clustering import (
    LogClusteringDatasetFilter,
    LogClusteringDatasetReleaseFilter,
    LogClusteringServingFilter,
    LogClusteringTrainDataFilter,
    LogClusteringTrainJobFilter,
)
from apps.mlops.models import AlgorithmConfig
from apps.mlops.models.log_clustering import (
    LogClusteringDataset,
    LogClusteringDatasetRelease,
    LogClusteringServing,
    LogClusteringTrainData,
    LogClusteringTrainJob,
)
from apps.mlops.predict_response import map_predict_upstream_status
from apps.mlops.predict_url_builder import build_predict_url
from apps.mlops.serializers.log_clustering import (
    LogClusteringDatasetReleaseSerializer,
    LogClusteringDatasetSerializer,
    LogClusteringServingSerializer,
    LogClusteringTrainDataSerializer,
    LogClusteringTrainJobSerializer,
)
from apps.mlops.services.builtin_timeseries import builtin_predict_url, exclude_hidden_builtin
from apps.mlops.utils.i18n import mlops_message
from apps.mlops.views.algorithm_config import BaseAlgorithmConfigViewSet
from apps.mlops.views.base import TeamModelViewSet, reject_builtin_mutation
from apps.mlops.views.dataset import BaseDatasetReleaseViewSet, DatasetChildViewSet
from apps.mlops.views.model_serving import BaseModelServingViewSet
from apps.mlops.views.training import BaseBuiltinTrainJobViewSet
from config.drf.pagination import CustomPageNumberPagination


class LogClusteringDatasetViewSet(TeamModelViewSet):
    queryset = LogClusteringDataset.objects.all()
    serializer_class = LogClusteringDatasetSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = LogClusteringDatasetFilter
    ordering = ("-id",)
    permission_key = "dataset.log_clustering_dataset"

    @HasPermission("log_clustering-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("log_clustering-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("log_clustering-Delete")
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    @HasPermission("log_clustering-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("log_clustering-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)


class LogClusteringTrainJobViewSet(BaseBuiltinTrainJobViewSet):
    queryset = LogClusteringTrainJob.objects.select_related("dataset_version", "dataset_version__dataset").all()
    serializer_class = LogClusteringTrainJobSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = LogClusteringTrainJobFilter
    ordering = ("-id",)
    permission_key = "train_job.log_clustering_train_job"

    MLFLOW_PREFIX = "LogClustering"  # MLflow 命名前缀

    def get_queryset(self):
        return exclude_hidden_builtin(super().get_queryset())

    @HasPermission("log_clustering-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("log_clustering-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("log_clustering-Delete")
    def destroy(self, request, *args, **kwargs):
        denied = reject_builtin_mutation(request, self.get_object())
        if denied is not None:
            return denied
        return self.destroy_train_job_with_runtime_cleanup(request, *args, **kwargs)

    @HasPermission("log_clustering-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("log_clustering-Edit")
    def update(self, request, *args, **kwargs):
        denied = reject_builtin_mutation(request, self.get_object())
        if denied is not None:
            return denied
        return super().update(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="train")
    @HasPermission("log_clustering-Train")
    def train(self, request, pk=None):
        """
        启动训练任务
        """
        return self._start_training(request)

    @action(detail=True, methods=["post"], url_path="stop")
    @HasPermission("log_clustering-Stop")
    def stop(self, request, *args, **kwargs):
        """
        停止训练任务
        """
        return self._stop_training(request, include_train_job_id=False)

    @action(detail=True, methods=["get"], url_path="runs_data_list")
    @HasPermission("log_clustering-View")
    def get_run_data_list(self, request, pk=None):
        """
        获取训练任务的所有 MLflow 运行记录
        """
        return super().get_run_data_list(request, pk=pk)

    @action(detail=True, methods=["delete"], url_path="runs/(?P<run_id>[^/]+)")
    @HasPermission("log_clustering-Delete")
    def delete_run(self, request, pk=None, run_id=None):
        denied = reject_builtin_mutation(request, self.get_object())
        if denied is not None:
            return denied
        return super().delete_run(request, pk=pk, run_id=run_id)

    @action(detail=True, methods=["get"], url_path="runs/(?P<run_id>[^/]+)/metrics_list")
    @HasPermission("log_clustering-View")
    def get_runs_metrics_list(self, request, pk=None, run_id: str = ""):
        """
        获取指定 run 的 Model 指标列表（过滤掉 System 指标）
        """
        return super().get_runs_metrics_list(request, pk=pk, run_id=run_id)

    @action(
        detail=True,
        methods=["get"],
        url_path="runs/(?P<run_id>[^/]+)/metrics_history/(?P<metric_name>.+?)",
    )
    @HasPermission("log_clustering-View")
    def get_metric_data(self, request, pk=None, run_id: str = "", metric_name: str = ""):
        denied = reject_builtin_mutation(request, self.get_object())
        if denied is not None:
            return denied
        return super().get_metric_data(request, pk=pk, run_id=run_id, metric_name=metric_name)

    @action(detail=True, methods=["get"], url_path="runs/(?P<run_id>[^/]+)/run_params")
    @HasPermission("log_clustering-View")
    def get_run_params(self, request, pk=None, run_id: str = ""):
        denied = reject_builtin_mutation(request, self.get_object())
        if denied is not None:
            return denied
        return super().get_run_params(request, pk=pk, run_id=run_id)

    @action(detail=True, methods=["get"], url_path="model_versions")
    @HasPermission("log_clustering-View")
    def get_model_versions(self, request, pk=None):
        """
        获取训练任务对应模型的所有版本列表
        """
        return super().get_model_versions(request, pk=pk)

    @action(detail=True, methods=["get"], url_path="runs/(?P<run_id>[^/]+)/download_model")
    @HasPermission("log_clustering-View")
    def download_model(self, request, pk=None, run_id: str = ""):
        """
        从 MLflow 下载模型并直接返回 ZIP 文件

        简化版本：直接从 MLflow 拉取 artifact → 打包 → 浏览器下载
        """
        return super().download_model(request, pk=pk, run_id=run_id)


class LogClusteringDatasetReleaseViewSet(BaseDatasetReleaseViewSet):
    queryset = LogClusteringDatasetRelease.objects.select_related("dataset").all()
    serializer_class = LogClusteringDatasetReleaseSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = LogClusteringDatasetReleaseFilter
    ordering = ("-id",)
    permission_key = "dataset.log_clustering_dataset_release"
    mark_archive_description = True

    @HasPermission("log_clustering-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("log_clustering-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("log_clustering-Delete")
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    @HasPermission("log_clustering-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("log_clustering-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @action(detail=True, methods=["get"], url_path="download")
    @HasPermission("log_clustering-View")
    def download(self, request, *args, **kwargs):
        """
        下载数据集版本的 ZIP 文件
        """
        return super().download(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="archive")
    @HasPermission("log_clustering-Edit")
    def archive(self, request, *args, **kwargs):
        """
        归档数据集版本(将状态改为 archived)
        """
        return super().archive(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="unarchive")
    @HasPermission("log_clustering-Edit")
    def unarchive(self, request, *args, **kwargs):
        """
        恢复已归档的数据集版本(将状态改为 published)
        """
        return super().unarchive(request, *args, **kwargs)


class LogClusteringTrainDataViewSet(DatasetChildViewSet):
    queryset = LogClusteringTrainData.objects.select_related("dataset").all()
    serializer_class = LogClusteringTrainDataSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = LogClusteringTrainDataFilter
    ordering = ("-id",)
    permission_key = "dataset.log_clustering_train_data"

    @HasPermission("log_clustering-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("log_clustering-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("log_clustering-Delete")
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    @HasPermission("log_clustering-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("log_clustering-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)


def execute_log_clustering_predict(serving, data, config, message):
    """把日志行交给聚类容器。HTTP 动作和 NATS 都走这里，容器体只在这里组装。"""
    predict_url = ""
    try:
        if not data:
            return {"error": message("error.predict_input_required", field="data")}, status.HTTP_400_BAD_REQUEST

        if not isinstance(data, list):
            return (
                {"error": message("error.predict_input_must_be_array", field="data")},
                status.HTTP_400_BAD_REQUEST,
            )

        max_batch_size = int(os.getenv("MLOPS_PREDICT_MAX_BATCH_SIZE", "10000"))
        if len(data) > max_batch_size:
            return (
                {"error": message("error.predict_batch_limit_exceeded", limit=max_batch_size, count=len(data))},
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )

        try:
            if serving.is_builtin:
                predict_url = builtin_predict_url(serving.train_job.algorithm)
            else:
                predict_url = build_predict_url(
                    serving_id=f"LogClustering_Serving_{serving.id}",
                    container_info=serving.container_info,
                )
        except ValueError as error:
            return {"error": message(str(error))}, status.HTTP_400_BAD_REQUEST

        request_body = {"data": data}
        if config is not None:
            request_body["config"] = config
        # BentoML 1.4 把 pydantic 参数包进同名字段。服务签名是
        # predict(request: LogClusterRequest)，上游体必须是 {"request": {...}}。
        payload = {"request": request_body}

        response = requests.post(
            predict_url,
            json=payload,
            timeout=60,
            headers={"Content-Type": "application/json"},
        )

        if response.status_code == 200:
            result = response.json()

            if result.get("success") is False:
                error_info = result.get("error") or {}
                error_code = error_info.get("code", "UNKNOWN")
                error_message = error_info.get("message") or message("error.prediction_failed")
                logged_code = (
                    error_code
                    if isinstance(error_code, str) and len(error_code) <= 64 and "\n" not in error_code and "\r" not in error_code
                    else "unrecognized"
                )

                logger.error(
                    "event=log_clustering_predict_upstream_rejected serving_id=%s failed_stage=%s error_type=%s error_code=%s",
                    serving.id,
                    "upstream",
                    "rejected",
                    logged_code,
                )
                return (
                    {
                        "error": error_message,
                        "error_code": error_code,
                        "details": error_info.get("details"),
                    },
                    status.HTTP_400_BAD_REQUEST,
                )
            return result, status.HTTP_200_OK

        error_msg = message("error.serving_prediction_service_error", status_code=response.status_code)
        logger.error(
            "event=log_clustering_predict_upstream_http_error serving_id=%s failed_stage=%s error_type=%s status_code=%s",
            serving.id,
            "upstream",
            "http_error",
            response.status_code,
        )
        return (
            {"error": error_msg, "detail": response.text},
            map_predict_upstream_status(response.status_code),
        )

    except requests.exceptions.Timeout:
        logger.error(
            "event=log_clustering_predict_timeout serving_id=%s failed_stage=%s error_type=%s",
            serving.id,
            "upstream",
            "timeout",
        )
        return (
            {"error": message("error.serving_prediction_timeout_exceeded", seconds=60)},
            status.HTTP_504_GATEWAY_TIMEOUT,
        )
    except requests.exceptions.ConnectionError as error:
        logger.error(
            "event=log_clustering_predict_connection_failed serving_id=%s failed_stage=%s error_type=%s",
            serving.id,
            "upstream",
            type(error).__name__,
        )
        return (
            {"error": message("error.serving_prediction_connection_failed", detail=str(error))},
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    except requests.exceptions.RequestException as error:
        logger.error(
            "event=log_clustering_predict_request_failed serving_id=%s failed_stage=%s error_type=%s",
            serving.id,
            "upstream",
            type(error).__name__,
            exc_info=safe_exception_info(error),
        )
        return (
            {"error": message("error.serving_prediction_request_failed", detail=str(error))},
            status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    except Exception as error:
        logger.error(
            "event=log_clustering_predict_failed serving_id=%s failed_stage=%s error_type=%s",
            serving.id,
            "upstream",
            type(error).__name__,
            exc_info=safe_exception_info(error),
        )
        return (
            {"error": message("error.serving_prediction_failed", detail=str(error))},
            status.HTTP_500_INTERNAL_SERVER_ERROR,
        )


class LogClusteringServingViewSet(BaseModelServingViewSet):
    queryset = LogClusteringServing.objects.select_related("train_job", "train_job__dataset_version", "train_job__dataset_version__dataset").all()
    serializer_class = LogClusteringServingSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = LogClusteringServingFilter
    ordering = ("-id",)
    permission_key = "serving.log_clustering_serving"

    MLFLOW_PREFIX = "LogClustering"  # MLflow 命名前缀
    builtin_guard = staticmethod(reject_builtin_mutation)
    start_transport_errors = ()

    def _missing_create_config(self, request, response, serving):
        return Response({"error": mlops_message(request, "error.system_configuration_error")}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def get_queryset(self):
        return exclude_hidden_builtin(super().get_queryset())

    @HasPermission("log_clustering-View")
    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        return self._sync_list_status(request, response, skip_builtin=True)

    @HasPermission("log_clustering-View")
    def retrieve(self, request, *args, **kwargs):
        response = super().retrieve(request, *args, **kwargs)
        if response.data.get("is_builtin"):
            return response
        return self._sync_detail_status(request, response)

    @HasPermission("log_clustering-Delete")
    def destroy(self, request, *args, **kwargs):
        denied = reject_builtin_mutation(request, self.get_object())
        if denied is not None:
            return denied
        return self.destroy_serving_with_runtime_cleanup(request, *args, **kwargs)

    @HasPermission("log_clustering-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("log_clustering-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="start")
    @HasPermission("log_clustering-Start")
    def start(self, request, *args, **kwargs):
        return super().start(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="stop")
    @HasPermission("log_clustering-Stop")
    def stop(self, request, *args, **kwargs):
        return self._stop_or_remove(request, remove=False, guard=reject_builtin_mutation)

    @action(detail=True, methods=["post"], url_path="remove")
    @HasPermission("log_clustering-Remove")
    def remove(self, request, *args, **kwargs):
        return self._stop_or_remove(request, remove=True, guard=reject_builtin_mutation)

    @action(detail=True, methods=["post"], url_path="predict")
    @HasPermission("log_clustering-Predict")
    def predict(self, request, *args, **kwargs):
        """
        调用 serving 服务进行日志聚类

        请求参数:
            data: 日志原始文本列表，list[str]，例如 ["log line 1", "log line 2"]
            config: 可选推理配置参数（dict）
        """
        serving = self.get_object()
        body, http_status = execute_log_clustering_predict(
            serving,
            request.data.get("data"),
            request.data.get("config"),
            lambda key, **values: mlops_message(request, key, **values),
        )
        return Response(body, status=http_status)


class LogClusteringAlgorithmConfigViewSet(BaseAlgorithmConfigViewSet):
    """日志聚类算法配置视图集"""

    algorithm_type = "log_clustering"
    queryset = AlgorithmConfig.objects.filter(algorithm_type=algorithm_type)
    permission_key = "algorithm.log_clustering_algorithm_config"

    @HasPermission("log_clustering-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("log_clustering-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("log_clustering-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("log_clustering-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @HasPermission("log_clustering-Edit")
    def partial_update(self, request, *args, **kwargs):
        return super().partial_update(request, *args, **kwargs)

    @HasPermission("log_clustering-Delete")
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    @action(detail=False, methods=["get"], url_path="by_type")
    @HasPermission("log_clustering-View")
    def by_type(self, request):
        return super().by_type(request)

    @action(detail=False, methods=["get"], url_path="get_image")
    @HasPermission("log_clustering-View")
    def get_image(self, request):
        return super().get_image(request)
