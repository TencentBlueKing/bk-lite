import os

import requests
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.core.logger import mlops_logger as logger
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
from apps.mlops.predict_response import map_predict_upstream_status
from apps.mlops.predict_url_builder import build_predict_url
from apps.mlops.serializers.image_classification import (
    ImageClassificationDatasetReleaseSerializer,
    ImageClassificationDatasetSerializer,
    ImageClassificationServingSerializer,
    ImageClassificationTrainDataSerializer,
    ImageClassificationTrainJobSerializer,
)
from apps.mlops.utils.i18n import mlops_message
from apps.mlops.views.algorithm_config import BaseAlgorithmConfigViewSet
from apps.mlops.views.base import TeamModelViewSet
from apps.mlops.views.dataset import BaseDatasetReleaseViewSet, BaseImageTrainDataViewSet
from apps.mlops.views.image_serving import BaseImageServingViewSet
from apps.mlops.views.training import BaseImageTrainJobViewSet
from config.drf.pagination import CustomPageNumberPagination


class ImageClassificationDatasetViewSet(TeamModelViewSet):
    queryset = ImageClassificationDataset.objects.all()
    serializer_class = ImageClassificationDatasetSerializer
    filterset_class = ImageClassificationDatasetFilter
    pagination_class = CustomPageNumberPagination
    ordering = ("-id",)
    permission_key = "dataset.image_classification_dataset"

    @HasPermission("image_classification-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("image_classification-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("image_classification-Delete")
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    @HasPermission("image_classification-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("image_classification-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)


class ImageClassificationTrainDataViewSet(BaseImageTrainDataViewSet):
    """图片分类训练数据视图集（重构：支持ZIP文件上传）"""

    queryset = ImageClassificationTrainData.objects.select_related("dataset").all()
    serializer_class = ImageClassificationTrainDataSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ImageClassificationTrainDataFilter
    ordering = ("-id",)
    permission_key = "dataset.image_classification_train_data"

    @HasPermission("image_classification-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("image_classification-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("image_classification-Delete")
    def destroy(self, request, *args, **kwargs):
        """
        删除训练数据实例，自动删除关联的 MinIO ZIP 文件
        """
        return super().destroy(request, *args, **kwargs)

    @HasPermission("image_classification-Add")
    def create(self, request, *args, **kwargs):
        """
        创建训练数据：上传 ZIP 压缩包 + metadata
        """
        return super().create(request, *args, **kwargs)

    @HasPermission("image_classification-Edit")
    def update(self, request, *args, **kwargs):
        """
        更新训练数据：可替换 ZIP 文件或更新 metadata
        """
        return super().update(request, *args, **kwargs)

    @action(detail=True, methods=["get"], url_path="download")
    @HasPermission("image_classification-View")
    def download(self, request, pk=None):
        """下载训练数据 ZIP 文件"""
        return super().download(request, pk=pk)

    @action(detail=True, methods=["get"], url_path="download_metadata")
    @HasPermission("image_classification-View")
    def download_metadata(self, request, pk=None):
        """下载训练数据 metadata JSON 文件"""
        try:
            instance = self.get_object()

            if not instance.metadata:
                return Response(
                    {"error": mlops_message(request, "error.training_data_metadata_not_found")},
                    status=status.HTTP_404_NOT_FOUND,
                )

            # 返回 JSON 格式的 metadata
            return Response(instance.metadata, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(f"获取 metadata 失败: {str(e)}", exc_info=True)
            return Response(
                {"error": mlops_message(request, "error.training_data_metadata_fetch_failed", detail=str(e))},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class ImageClassificationDatasetReleaseViewSet(BaseDatasetReleaseViewSet):
    """图片分类数据集发布版本视图集"""

    queryset = ImageClassificationDatasetRelease.objects.select_related("dataset").all()
    serializer_class = ImageClassificationDatasetReleaseSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ImageClassificationDatasetReleaseFilter
    ordering = ("-created_at",)
    permission_key = "dataset.image_classification_dataset_release"
    require_file_name = False

    @HasPermission("image_classification-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("image_classification-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("image_classification-Delete")
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    @HasPermission("image_classification-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("image_classification-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @action(detail=True, methods=["get"], url_path="download")
    @HasPermission("image_classification-View")
    def download(self, request, *args, **kwargs):
        """下载数据集发布版本的压缩包"""
        return super().download(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="archive")
    @HasPermission("image_classification-Edit")
    def archive(self, request, pk=None):
        """归档数据集版本"""
        return super().archive(request, pk=pk)

    @action(detail=True, methods=["post"], url_path="unarchive")
    @HasPermission("image_classification-Edit")
    def unarchive(self, request, pk=None):
        """恢复归档的数据集版本"""
        return super().unarchive(request, pk=pk)


class ImageClassificationTrainJobViewSet(BaseImageTrainJobViewSet):
    """图片分类训练任务视图集"""

    queryset = ImageClassificationTrainJob.objects.select_related("dataset_version", "dataset_version__dataset").all()
    serializer_class = ImageClassificationTrainJobSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ImageClassificationTrainJobFilter
    ordering = ("-created_at",)
    permission_key = "train_job.image_classification_train_job"

    # MLflow 前缀
    MLFLOW_PREFIX = "ImageClassification"

    @HasPermission("image_classification-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("image_classification-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("image_classification-Delete")
    def destroy(self, request, *args, **kwargs):
        return self.destroy_train_job_with_runtime_cleanup(request, *args, **kwargs)

    @HasPermission("image_classification-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("image_classification-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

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

    @action(detail=True, methods=["get"], url_path="runs_data_list")
    @HasPermission("image_classification-View")
    def get_run_data_list(self, request, pk=None):
        return super().get_run_data_list(request, pk=pk)

    @action(detail=True, methods=["delete"], url_path="runs/(?P<run_id>[^/]+)")
    @HasPermission("image_classification-Delete")
    def delete_run(self, request, pk=None, run_id=None):
        return super().delete_run(request, pk=pk, run_id=run_id)

    @action(detail=True, methods=["get"], url_path="runs/(?P<run_id>[^/]+)/metrics_list")
    @HasPermission("image_classification-View")
    def get_runs_metrics_list(self, request, pk=None, run_id: str = ""):
        return super().get_runs_metrics_list(request, pk=pk, run_id=run_id)

    @action(
        detail=True,
        methods=["get"],
        url_path="runs/(?P<run_id>[^/]+)/metrics_history/(?P<metric_name>.+?)",
    )
    @HasPermission("image_classification-View")
    def get_metric_data(self, request, pk=None, run_id: str = "", metric_name: str = ""):
        return super().get_metric_data(request, pk=pk, run_id=run_id, metric_name=metric_name)

    @action(detail=True, methods=["get"], url_path="runs/(?P<run_id>[^/]+)/run_params")
    @HasPermission("image_classification-View")
    def get_run_params(self, request, pk=None, run_id: str = ""):
        return super().get_run_params(request, pk=pk, run_id=run_id)


class ImageClassificationServingViewSet(BaseImageServingViewSet):
    """图片分类服务视图集"""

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
    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        return self._sync_list_status(request, response)

    @HasPermission("image_classification-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("image_classification-Delete")
    def destroy(self, request, *args, **kwargs):
        return self.destroy_serving_with_runtime_cleanup(request, *args, **kwargs)

    @HasPermission("image_classification-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("image_classification-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="start")
    @HasPermission("image_classification-Start")
    def start(self, request, *args, **kwargs):
        return super().start(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="stop")
    @HasPermission("image_classification-Stop")
    def stop(self, request, *args, **kwargs):
        return self._stop_or_remove(request, remove=False)

    @action(detail=True, methods=["post"], url_path="remove")
    @HasPermission("image_classification-Remove")
    def remove(self, request, *args, **kwargs):
        return self._stop_or_remove(request, remove=True)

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

            images = request.data.get("images")
            config = request.data.get("config")

            if not images:
                return Response({"error": mlops_message(request, "error.predict_input_required", field="images")}, status=status.HTTP_400_BAD_REQUEST)

            if not isinstance(images, list):
                return Response(
                    {"error": mlops_message(request, "error.predict_input_must_be_array", field="images")}, status=status.HTTP_400_BAD_REQUEST
                )

            max_image_batch_size = int(os.getenv("MLOPS_PREDICT_MAX_IMAGE_BATCH_SIZE", "100"))
            if len(images) > max_image_batch_size:
                return Response(
                    {"error": mlops_message(request, "error.predict_batch_limit_exceeded", limit=max_image_batch_size, count=len(images))},
                    status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                )
            max_image_bytes = int(os.getenv("MLOPS_PREDICT_MAX_IMAGE_BYTES", str(10 * 1024 * 1024)))
            for item in images:
                if isinstance(item, str) and len(item) > max_image_bytes:
                    return Response(
                        {"error": mlops_message(request, "error.image_base64_too_large", limit=max_image_bytes)},
                        status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    )

            try:
                predict_url = build_predict_url(
                    serving_id=f"ImageClassification_Serving_{serving.id}",
                    container_info=serving.container_info,
                )
            except ValueError as e:
                return Response(
                    {"error": mlops_message(request, str(e))},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # 构建请求体
            payload = {"images": images}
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
                return Response(result)
            else:
                error_msg = mlops_message(request, "error.serving_prediction_service_error", status_code=response.status_code)
                logger.error(f"{error_msg}, serving_id={serving.id}")
                return Response(
                    {"error": error_msg, "detail": response.text},
                    status=map_predict_upstream_status(response.status_code),
                )

        except requests.exceptions.Timeout:
            logger.error(f"预测请求超时: serving_id={serving.id}")
            return Response(
                {"error": mlops_message(request, "error.serving_prediction_timeout")},
                status=status.HTTP_504_GATEWAY_TIMEOUT,
            )
        except requests.exceptions.ConnectionError as e:
            logger.error(f"无法连接到预测服务: {str(e)}, serving_id={serving.id}")
            return Response(
                {"error": mlops_message(request, "error.serving_prediction_connection_failed", detail=str(e))},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except Exception as e:
            logger.error(f"预测调用失败: {str(e)}", exc_info=True)
            return Response(
                {"error": mlops_message(request, "error.serving_prediction_request_failed", detail=str(e))},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class ImageClassificationAlgorithmConfigViewSet(BaseAlgorithmConfigViewSet):
    """图片分类算法配置视图集"""

    algorithm_type = "image_classification"
    queryset = AlgorithmConfig.objects.filter(algorithm_type=algorithm_type)
    permission_key = "algorithm.image_classification_algorithm_config"

    @HasPermission("image_classification-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("image_classification-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("image_classification-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("image_classification-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @HasPermission("image_classification-Edit")
    def partial_update(self, request, *args, **kwargs):
        return super().partial_update(request, *args, **kwargs)

    @HasPermission("image_classification-Delete")
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    @action(detail=False, methods=["get"], url_path="by_type")
    @HasPermission("image_classification-View")
    def by_type(self, request):
        return super().by_type(request)

    @action(detail=False, methods=["get"], url_path="get_image")
    @HasPermission("image_classification-View")
    def get_image(self, request):
        return super().get_image(request)
