import os

import requests
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.core.logger import mlops_logger as logger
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
from apps.mlops.predict_response import map_predict_upstream_status
from apps.mlops.predict_url_builder import build_predict_url
from apps.mlops.serializers.classification import (
    ClassificationDatasetReleaseSerializer,
    ClassificationDatasetSerializer,
    ClassificationServingSerializer,
    ClassificationTrainDataSerializer,
    ClassificationTrainJobSerializer,
)
from apps.mlops.utils.i18n import mlops_message
from apps.mlops.views.algorithm_config import BaseAlgorithmConfigViewSet
from apps.mlops.views.base import TeamModelViewSet
from apps.mlops.views.dataset import BaseDatasetReleaseViewSet, DatasetChildViewSet
from apps.mlops.views.model_serving import BaseModelServingViewSet
from apps.mlops.views.training import BaseTrainJobViewSet
from config.drf.pagination import CustomPageNumberPagination


class ClassificationDatasetViewSet(TeamModelViewSet):
    queryset = ClassificationDataset.objects.all()
    serializer_class = ClassificationDatasetSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ClassificationDatasetFilter
    ordering = ("-id",)
    permission_key = "dataset.classification_dataset"

    @HasPermission("classification-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("classification-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("classification-Delete")
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    @HasPermission("classification-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("classification-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)


class ClassificationServingViewSet(BaseModelServingViewSet):
    queryset = ClassificationServing.objects.select_related("train_job", "train_job__dataset_version", "train_job__dataset_version__dataset").all()
    serializer_class = ClassificationServingSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ClassificationServingFilter
    ordering = ("-id",)
    permission_key = "serving.classification_serving"

    MLFLOW_PREFIX = "Classification"  # MLflow 命名前缀
    missing_tracker_key = "error.system_configuration_error"

    @HasPermission("classification-View")
    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        return self._sync_list_status(request, response)

    @HasPermission("classification-View")
    def retrieve(self, request, *args, **kwargs):
        response = super().retrieve(request, *args, **kwargs)
        return self._sync_detail_status(request, response)

    @HasPermission("classification-Delete")
    def destroy(self, request, *args, **kwargs):
        return self.destroy_serving_with_runtime_cleanup(request, *args, **kwargs)

    @HasPermission("classification-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("classification-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="start")
    @HasPermission("classification-Start")
    def start(self, request, *args, **kwargs):
        return super().start(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="stop")
    @HasPermission("classification-Stop")
    def stop(self, request, *args, **kwargs):
        return self._stop_or_remove(request, remove=False)

    @action(detail=True, methods=["post"], url_path="remove")
    @HasPermission("classification-Remove")
    def remove(self, request, *args, **kwargs):
        return self._stop_or_remove(request, remove=True)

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

            texts = request.data.get("texts")
            config = request.data.get("config")

            if not texts:
                return Response({"error": mlops_message(request, "error.predict_input_required", field="texts")}, status=status.HTTP_400_BAD_REQUEST)

            if not isinstance(texts, list):
                return Response(
                    {"error": mlops_message(request, "error.predict_input_must_be_array", field="texts")}, status=status.HTTP_400_BAD_REQUEST
                )

            max_batch_size = int(os.getenv("MLOPS_PREDICT_MAX_BATCH_SIZE", "10000"))
            if len(texts) > max_batch_size:
                return Response(
                    {"error": mlops_message(request, "error.predict_batch_limit_exceeded", limit=max_batch_size, count=len(texts))},
                    status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                )

            try:
                predict_url = build_predict_url(
                    serving_id=f"Classification_Serving_{serving.id}",
                    container_info=serving.container_info,
                )
            except ValueError as e:
                return Response(
                    {"error": mlops_message(request, str(e))},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # 构建请求体
            payload = {"texts": texts}
            if config is not None:
                payload["config"] = config

            # 发起 HTTP POST 请求
            response = requests.post(
                predict_url,
                json=payload,
                timeout=60,
                headers={"Content-Type": "application/json"},
            )

            # 处理响应
            if response.status_code == 200:
                result = response.json()

                # 检查业务层面的 success 状态
                if result.get("success") is False:
                    error_info = result.get("error") or {}
                    error_code = error_info.get("code", "UNKNOWN")
                    error_message = error_info.get("message") or mlops_message(request, "error.prediction_failed")

                    logger.error(f"预测服务返回失败: serving_id={serving.id}, code={error_code}, message={error_message}")
                    return Response(
                        {
                            "error": error_message,
                            "error_code": error_code,
                            "details": error_info.get("details"),
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                # 预测成功
                return Response(result)
            else:
                error_msg = mlops_message(request, "error.serving_prediction_service_error", status_code=response.status_code)
                logger.error(f"{error_msg}, serving_id={serving.id}")
                return Response(
                    {"error": error_msg, "detail": response.text},
                    status=map_predict_upstream_status(response.status_code),
                )

        except requests.exceptions.Timeout:
            logger.error(f"预测超时: serving_id={serving.id}")
            return Response(
                {"error": mlops_message(request, "error.serving_prediction_timeout_exceeded", seconds=60)},
                status=status.HTTP_504_GATEWAY_TIMEOUT,
            )
        except requests.exceptions.ConnectionError as e:
            logger.error(f"预测连接失败: serving_id={serving.id}, error={e}")
            return Response(
                {"error": mlops_message(request, "error.serving_prediction_connection_failed", detail=str(e))},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except requests.exceptions.RequestException as e:
            logger.error(f"预测请求异常: serving_id={serving.id}, error={e}", exc_info=True)
            return Response(
                {"error": mlops_message(request, "error.serving_prediction_request_failed", detail=str(e))},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        except Exception as e:
            logger.error(f"预测失败: serving_id={serving.id}, error={str(e)}", exc_info=True)
            return Response(
                {"error": mlops_message(request, "error.serving_prediction_failed", detail=str(e))},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class ClassificationTrainDataViewSet(DatasetChildViewSet):
    queryset = ClassificationTrainData.objects.select_related("dataset").all()
    serializer_class = ClassificationTrainDataSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ClassificationTrainDataFilter
    ordering = ("-id",)
    permission_key = "dataset.classification_train_data"

    @HasPermission("classification-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("classification-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("classification-Delete")
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    @HasPermission("classification-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("classification-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)


class ClassificationTrainJobViewSet(BaseTrainJobViewSet):
    queryset = ClassificationTrainJob.objects.select_related("dataset_version", "dataset_version__dataset").all()
    serializer_class = ClassificationTrainJobSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ClassificationTrainJobFilter
    ordering = ("-id",)
    permission_key = "train_job.classification_train_job"

    MLFLOW_PREFIX = "Classification"  # MLflow 命名前缀

    @HasPermission("classification-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("classification-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("classification-Delete")
    def destroy(self, request, *args, **kwargs):
        return self.destroy_train_job_with_runtime_cleanup(request, *args, **kwargs)

    @HasPermission("classification-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("classification-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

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

    @action(detail=True, methods=["get"], url_path="runs_data_list")
    @HasPermission("classification-View")
    def get_run_data_list(self, request, pk=None):
        return super().get_run_data_list(request, pk=pk)

    @action(detail=True, methods=["delete"], url_path="runs/(?P<run_id>[^/]+)")
    @HasPermission("classification-Delete")
    def delete_run(self, request, pk=None, run_id=None):
        return super().delete_run(request, pk=pk, run_id=run_id)

    @action(detail=True, methods=["get"], url_path="runs/(?P<run_id>[^/]+)/metrics_list")
    @HasPermission("classification-View")
    def get_runs_metrics_list(self, request, pk=None, run_id: str = ""):
        return super().get_runs_metrics_list(request, pk=pk, run_id=run_id)

    @action(
        detail=True,
        methods=["get"],
        url_path="runs/(?P<run_id>[^/]+)/metrics_history/(?P<metric_name>.+?)",
    )
    @HasPermission("classification-View")
    def get_metric_data(self, request, pk=None, run_id: str = "", metric_name: str = ""):
        return super().get_metric_data(request, pk=pk, run_id=run_id, metric_name=metric_name)

    @action(detail=True, methods=["get"], url_path="runs/(?P<run_id>[^/]+)/run_params")
    @HasPermission("classification-View")
    def get_run_params(self, request, pk=None, run_id: str = ""):
        return super().get_run_params(request, pk=pk, run_id=run_id)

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


class ClassificationDatasetReleaseViewSet(BaseDatasetReleaseViewSet):
    """分类数据集发布版本视图集"""

    queryset = ClassificationDatasetRelease.objects.select_related("dataset").all()
    serializer_class = ClassificationDatasetReleaseSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ClassificationDatasetReleaseFilter
    ordering = ("-id",)
    permission_key = "dataset.classification_dataset_release"

    @HasPermission("classification-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("classification-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("classification-Delete")
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    @HasPermission("classification-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("classification-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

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


class ClassificationAlgorithmConfigViewSet(BaseAlgorithmConfigViewSet):
    """文本分类算法配置视图集"""

    algorithm_type = "classification"
    queryset = AlgorithmConfig.objects.filter(algorithm_type=algorithm_type)
    permission_key = "algorithm.classification_algorithm_config"

    @HasPermission("classification-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("classification-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("classification-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("classification-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @HasPermission("classification-Edit")
    def partial_update(self, request, *args, **kwargs):
        return super().partial_update(request, *args, **kwargs)

    @HasPermission("classification-Delete")
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    @action(detail=False, methods=["get"], url_path="by_type")
    @HasPermission("classification-View")
    def by_type(self, request):
        return super().by_type(request)

    @action(detail=False, methods=["get"], url_path="get_image")
    @HasPermission("classification-View")
    def get_image(self, request):
        return super().get_image(request)
