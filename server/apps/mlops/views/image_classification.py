import os

import requests
from django.http import FileResponse
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.core.logger import mlops_logger as logger
from apps.mlops.constants import DatasetReleaseStatus
from apps.mlops.filters.algorithm_config import AlgorithmConfigFilter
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
from apps.mlops.serializers.algorithm_config import AlgorithmConfigListSerializer, AlgorithmConfigSerializer
from apps.mlops.serializers.image_classification import (
    ImageClassificationDatasetReleaseSerializer,
    ImageClassificationDatasetSerializer,
    ImageClassificationServingSerializer,
    ImageClassificationTrainDataSerializer,
    ImageClassificationTrainJobSerializer,
)
from apps.mlops.utils.group_scope import filter_queryset_by_parent_team
from apps.mlops.utils.i18n import mlops_message
from apps.mlops.views.base import TeamModelViewSet
from apps.mlops.views.image_serving import BaseImageServingViewSet
from apps.mlops.views.training import BaseImageTrainJobViewSet
from config.drf.pagination import CustomPageNumberPagination
from config.drf.viewsets import ModelViewSet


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


class ImageClassificationTrainDataViewSet(ModelViewSet):
    """图片分类训练数据视图集（重构：支持ZIP文件上传）"""

    queryset = ImageClassificationTrainData.objects.select_related("dataset").all()
    serializer_class = ImageClassificationTrainDataSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ImageClassificationTrainDataFilter
    ordering = ("-id",)
    permission_key = "dataset.image_classification_train_data"

    def get_queryset(self):
        return filter_queryset_by_parent_team(super().get_queryset(), self.request, "dataset__team")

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
        try:
            # train_data FileField 会在模型的 save() 方法中自动清理
            # 删除实例（模型会自动清理文件）
            super().destroy(request, *args, **kwargs)
            return Response(status=status.HTTP_204_NO_CONTENT)

        except Exception as e:
            logger.error(f"删除训练数据失败: {str(e)}", exc_info=True)
            return Response(
                {"error": mlops_message(request, "error.training_data_delete_failed", detail=str(e))},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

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
        try:
            instance = self.get_object()

            if not instance.train_data:
                return Response(
                    {"error": mlops_message(request, "error.training_data_file_not_found")},
                    status=status.HTTP_404_NOT_FOUND,
                )

            file = instance.train_data.open("rb")
            filename = f"{instance.name}_{instance.id}.zip"

            response = FileResponse(file, content_type="application/zip")
            response["Content-Disposition"] = f'attachment; filename="{filename}"'
            response["Content-Length"] = instance.train_data.size

            return response

        except Exception as e:
            logger.error(f"下载训练数据失败: {str(e)}", exc_info=True)
            return Response(
                {"error": mlops_message(request, "error.dataset_download_failed", detail=str(e))},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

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


class ImageClassificationDatasetReleaseViewSet(ModelViewSet):
    """图片分类数据集发布版本视图集"""

    queryset = ImageClassificationDatasetRelease.objects.select_related("dataset").all()
    serializer_class = ImageClassificationDatasetReleaseSerializer
    pagination_class = CustomPageNumberPagination
    filterset_class = ImageClassificationDatasetReleaseFilter
    ordering = ("-created_at",)
    permission_key = "dataset.image_classification_dataset_release"

    def get_queryset(self):
        return filter_queryset_by_parent_team(super().get_queryset(), self.request, "dataset__team")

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
        try:
            instance = self.get_object()

            if not instance.dataset_file:
                return Response({"error": mlops_message(request, "error.dataset_file_not_found")}, status=status.HTTP_404_NOT_FOUND)

            file = instance.dataset_file.open("rb")
            filename = f"{instance.dataset.name}_{instance.version}.zip"

            response = FileResponse(file, content_type="application/zip")
            response["Content-Disposition"] = f'attachment; filename="{filename}"'

            return response

        except Exception as e:
            logger.error(f"下载数据集失败: {str(e)}", exc_info=True)
            return Response(
                {"error": mlops_message(request, "error.dataset_download_failed", detail=str(e))},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @action(detail=True, methods=["post"], url_path="archive")
    @HasPermission("image_classification-Edit")
    def archive(self, request, pk=None):
        """归档数据集版本"""
        try:
            instance = self.get_object()

            if instance.status == DatasetReleaseStatus.ARCHIVED:
                return Response(
                    {"error": mlops_message(request, "error.dataset_release_already_archived")},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            instance.status = DatasetReleaseStatus.ARCHIVED
            instance.save(update_fields=["status"])

            return Response({"message": mlops_message(request, "message.archive_success"), "release_id": instance.id})

        except Exception as e:
            logger.error(f"归档数据集版本失败: {str(e)}", exc_info=True)
            return Response(
                {"error": mlops_message(request, "error.dataset_release_archive_failed", detail=str(e))},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @action(detail=True, methods=["post"], url_path="unarchive")
    @HasPermission("image_classification-Edit")
    def unarchive(self, request, pk=None):
        """恢复归档的数据集版本"""
        try:
            instance = self.get_object()

            if instance.status != DatasetReleaseStatus.ARCHIVED:
                return Response(
                    {"error": mlops_message(request, "error.dataset_release_not_archived")},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            instance.status = DatasetReleaseStatus.PUBLISHED
            instance.save(update_fields=["status"])

            return Response({"message": mlops_message(request, "message.unarchive_success"), "release_id": instance.id})

        except Exception as e:
            logger.error(f"恢复数据集版本失败: {str(e)}", exc_info=True)
            return Response(
                {"error": mlops_message(request, "error.dataset_release_unarchive_failed", detail=str(e))},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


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


class ImageClassificationAlgorithmConfigViewSet(ModelViewSet):
    """图片分类算法配置视图集"""

    queryset = AlgorithmConfig.objects.filter(algorithm_type="image_classification")
    serializer_class = AlgorithmConfigSerializer
    filterset_class = AlgorithmConfigFilter
    pagination_class = CustomPageNumberPagination
    ordering = ("id",)
    permission_key = "algorithm.image_classification_algorithm_config"

    def get_serializer_class(self):
        if self.action == "list" and not self.request.query_params.get("include_form_config", "false").lower() == "true":
            return AlgorithmConfigListSerializer
        return AlgorithmConfigSerializer

    @HasPermission("image_classification-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("image_classification-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("image_classification-Add")
    def create(self, request, *args, **kwargs):
        request.data["algorithm_type"] = "image_classification"
        return super().create(request, *args, **kwargs)

    @HasPermission("image_classification-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @HasPermission("image_classification-Edit")
    def partial_update(self, request, *args, **kwargs):
        instance = self.get_object()
        is_active_new = request.data.get("is_active")
        if instance.is_active and is_active_new is False:
            task_count = ImageClassificationTrainJob.objects.filter(algorithm=instance.name).count()
            if task_count > 0:
                return Response(
                    {
                        "error": mlops_message(request, "error.algorithm_in_use_cannot_disable", task_count=task_count),
                        "task_count": task_count,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
        return super().partial_update(request, *args, **kwargs)

    @HasPermission("image_classification-Delete")
    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        task_count = ImageClassificationTrainJob.objects.filter(algorithm=instance.name).count()
        if task_count > 0:
            return Response(
                {
                    "error": mlops_message(request, "error.algorithm_in_use_cannot_delete", task_count=task_count),
                    "task_count": task_count,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)

    @action(detail=False, methods=["get"], url_path="by_type")
    @HasPermission("image_classification-View")
    def by_type(self, request):
        queryset = self.get_queryset().filter(is_active=True)
        serializer = AlgorithmConfigSerializer(queryset, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"], url_path="get_image")
    @HasPermission("image_classification-View")
    def get_image(self, request):
        name = request.query_params.get("name")
        if not name:
            return Response({"error": mlops_message(request, "error.algorithm_name_required")}, status=400)
        try:
            config = AlgorithmConfig.objects.get(algorithm_type="image_classification", name=name, is_active=True)
            return Response({"image": config.image})
        except AlgorithmConfig.DoesNotExist:
            return Response(
                {"error": mlops_message(request, "error.algorithm_config_not_found", algorithm=f"image_classification/{name}")}, status=404
            )
