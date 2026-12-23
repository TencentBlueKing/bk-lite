from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.drf_response import drf_error
from apps.mlops.filters.algorithm_config import AlgorithmConfigFilter
from apps.mlops.models import AlgorithmConfig
from apps.mlops.models.anomaly_detection import AnomalyDetectionTrainJob
from apps.mlops.models.classification import ClassificationTrainJob
from apps.mlops.models.image_classification import ImageClassificationTrainJob
from apps.mlops.models.log_clustering import LogClusteringTrainJob
from apps.mlops.models.object_detection import ObjectDetectionTrainJob
from apps.mlops.models.timeseries_predict import TimeSeriesPredictTrainJob
from apps.mlops.serializers.algorithm_config import (
    AlgorithmConfigListSerializer,
    AlgorithmConfigSerializer,
)
from apps.mlops.utils.i18n import mlops_message
from config.drf.pagination import CustomPageNumberPagination
from config.drf.viewsets import ModelViewSet

# 算法类型到训练任务模型的映射
ALGORITHM_TYPE_TO_TRAIN_JOB_MODEL = {
    "anomaly_detection": AnomalyDetectionTrainJob,
    "timeseries_predict": TimeSeriesPredictTrainJob,
    "log_clustering": LogClusteringTrainJob,
    "classification": ClassificationTrainJob,
    "image_classification": ImageClassificationTrainJob,
    "object_detection": ObjectDetectionTrainJob,
}


class BaseAlgorithmConfigViewSet(ModelViewSet):
    """按模型限制查询和创建，统一校验禁用、删除是否影响训练任务。"""

    algorithm_type = None
    serializer_class = AlgorithmConfigSerializer
    filterset_class = AlgorithmConfigFilter
    pagination_class = CustomPageNumberPagination
    ordering = ("id",)

    def get_serializer_class(self):
        if self.action == "list" and self.request.query_params.get("include_form_config", "false").lower() != "true":
            return AlgorithmConfigListSerializer
        return AlgorithmConfigSerializer

    def create(self, request, *args, **kwargs):
        if self.algorithm_type:
            request.data["algorithm_type"] = self.algorithm_type
        return super().create(request, *args, **kwargs)

    def _count_tasks_using_algorithm(self, algorithm_type: str, algorithm_name: str) -> int:
        model = ALGORITHM_TYPE_TO_TRAIN_JOB_MODEL.get(algorithm_type)
        return model.objects.filter(algorithm=algorithm_name).count() if model else 0

    def _check_in_use(self, request, instance, error_key):
        count = self._count_tasks_using_algorithm(self.algorithm_type or instance.algorithm_type, instance.name)
        if count > 0:
            return Response(
                {"error": mlops_message(request, error_key, task_count=count), "task_count": count},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return None

    def partial_update(self, request, *args, **kwargs):
        instance = self.get_object()
        is_active_new = request.data.get("is_active")
        if instance.is_active and is_active_new is False:
            denied = self._check_in_use(request, instance, "error.algorithm_in_use_cannot_disable")
            if denied is not None:
                return denied
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        denied = self._check_in_use(request, self.get_object(), "error.algorithm_in_use_cannot_delete")
        if denied is not None:
            return denied
        return super().destroy(request, *args, **kwargs)

    def by_type(self, request, algorithm_type=None):
        # 分类入口已通过 queryset 限定范围，统一入口使用路径参数。
        if self.algorithm_type:
            queryset = self.get_queryset().filter(is_active=True)
        else:
            queryset = self.get_queryset().filter(algorithm_type=algorithm_type, is_active=True)
        return Response(AlgorithmConfigSerializer(queryset, many=True).data)

    def get_image(self, request):
        algorithm_type = self.algorithm_type or request.query_params.get("algorithm_type")
        name = request.query_params.get("name")
        if not algorithm_type or not name:
            key = "error.algorithm_name_required" if self.algorithm_type else "error.algorithm_type_and_name_required"
            return drf_error(mlops_message(request, key), status=status.HTTP_400_BAD_REQUEST)

        try:
            config = AlgorithmConfig.objects.get(algorithm_type=algorithm_type, name=name, is_active=True)
            return Response({"image": config.image})
        except AlgorithmConfig.DoesNotExist:
            return drf_error(
                mlops_message(request, "error.algorithm_config_not_found", algorithm=f"{algorithm_type}/{name}"),
                status=status.HTTP_404_NOT_FOUND,
            )


class AlgorithmConfigViewSet(BaseAlgorithmConfigViewSet):
    """统一算法配置入口。"""

    queryset = AlgorithmConfig.objects.all()
    ordering = ("algorithm_type", "id")
    permission_key = "algorithm.algorithm_config"

    @HasPermission("algorithm_config-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("algorithm_config-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("algorithm_config-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("algorithm_config-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @HasPermission("algorithm_config-Edit")
    def partial_update(self, request, *args, **kwargs):
        return super().partial_update(request, *args, **kwargs)

    @HasPermission("algorithm_config-Delete")
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    @action(detail=False, methods=["get"], url_path="by_type/(?P<algorithm_type>[^/.]+)")
    @HasPermission("algorithm_config-View")
    def by_type(self, request, algorithm_type=None):
        return super().by_type(request, algorithm_type)

    @action(detail=False, methods=["get"], url_path="get_image")
    @HasPermission("algorithm_config-View")
    def get_image(self, request):
        return super().get_image(request)
