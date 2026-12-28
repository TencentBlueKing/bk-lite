"""MLOps 服务视图共用的 MLflow 解析和容器操作，权限与动作选择留在各算法入口。"""

from rest_framework import status
from rest_framework.response import Response

from apps.core.logger import mlops_logger as logger
from apps.core.logger import safe_exception_info, safe_log_value
from apps.core.utils.drf_response import drf_error
from apps.mlops.utils import mlflow_service
from apps.mlops.utils.i18n import mlops_exception_message, mlops_message
from apps.mlops.utils.webhook_client import WebhookClient, WebhookError
from apps.mlops.views.base import TeamModelViewSet


class BaseServingViewSet(TeamModelViewSet):
    """辅助方法不注册路由。时序服务仅使用模型解析，自行维护容器并发状态。"""

    def _resolve_model_uri(self, serving):
        train_job = serving.train_job
        model_name = mlflow_service.build_model_name(
            prefix=self.MLFLOW_PREFIX,
            algorithm=train_job.algorithm,
            train_job_id=train_job.id,
        )
        return mlflow_service.resolve_model_uri(model_name, serving.model_version)

    def _log_failure(self, stage, error, serving_id):
        logger.error(
            "event=mlops_serving_failed prefix=%s serving_id=%s failed_stage=%s error_type=%s",
            self.MLFLOW_PREFIX,
            safe_log_value(serving_id),
            stage,
            type(error).__name__ if error is not None else "MissingConfig",
            exc_info=safe_exception_info(error) if error is not None else None,
        )

    def _container_id(self, pk):
        return f"{self.MLFLOW_PREFIX}_Serving_{pk}"

    def _status_unavailable(self, request, rows, error):
        # 仅覆盖当前响应，不把远端查询失败写入数据库。
        for row in rows:
            row["container_info"] = {
                **(row.get("container_info") or {}),
                "status": "error",
                "_query_failed": True,
                "_error": mlops_exception_message(request, error),
            }

    def _sync_list_status(self, request, response, *, skip_builtin=False):
        rows = response.data.get("items", []) if isinstance(response.data, dict) else response.data
        if skip_builtin and rows:
            rows = [row for row in rows if not row.get("is_builtin")]
        if not rows:
            return response

        ids = [row["id"] for row in rows]
        container_ids = [self._container_id(pk) for pk in ids]
        try:
            statuses = {item.get("id"): item for item in WebhookClient.get_status(container_ids)}
            objects = self.queryset.model.objects
            by_id = {obj.id: obj for obj in objects.filter(id__in=ids)}
            updates = []
            for row, container_id in zip(rows, container_ids, strict=True):
                info = statuses.get(container_id)
                if not info:
                    row["container_info"] = {
                        "status": "error",
                        "state": "unknown",
                        "message": mlops_message(request, "error.webhookd_container_status_missing"),
                    }
                    continue
                row["container_info"] = info
                obj = by_id.get(row["id"])
                if obj:
                    obj.container_info = info
                    updates.append(obj)
            if updates:
                objects.bulk_update(updates, ["container_info"])
        except WebhookError as error:
            self._log_failure("list", error, ids[0])
            self._status_unavailable(request, rows, error)
        return response

    def _sync_detail_status(self, request, response):
        row = response.data
        try:
            result = WebhookClient.get_status([self._container_id(row["id"])])
            info = result[0] if result else None
            if info:
                row["container_info"] = info
                self.queryset.model.objects.filter(id=row["id"]).update(container_info=info)
            else:
                row["container_info"] = {
                    "status": "error",
                    "state": "unknown",
                    "message": mlops_message(request, "error.webhookd_container_status_unavailable"),
                }
        except WebhookError as error:
            self._log_failure("retrieve", error, row["id"])
            self._status_unavailable(request, [row], error)
        return response

    def _stop_or_remove(self, request, *, remove, guard=None):
        """停止仅通知 webhookd，显式删除才在本地持久化 removed 状态。"""
        stage = "remove" if remove else "stop"
        try:
            serving = self.get_object()
            if guard is not None:
                denied = guard(request, serving)
                if denied is not None:
                    return denied
            serving_id = self._container_id(serving.id)
            if remove:
                result = WebhookClient.remove(serving_id)
                message = "message.container_deleted"
                serving.container_info = {
                    "status": "success",
                    "id": serving_id,
                    "state": "removed",
                    "message": mlops_message(request, message),
                }
                serving.save(update_fields=["container_info"])
            else:
                result = WebhookClient.stop(serving_id)
                message = "message.service_stopped_and_deleted"
            return Response({"message": mlops_message(request, message), "serving_id": serving_id, "webhook_response": result})
        except WebhookError as error:
            self._log_failure(stage, error, self.kwargs.get("pk"))
            return drf_error(mlops_exception_message(request, error), status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        except Exception as error:
            self._log_failure(stage, error, self.kwargs.get("pk"))
            key = "error.serving_container_delete_failed" if remove else "error.serving_stop_failed"
            return drf_error(
                mlops_message(request, key, detail=mlops_exception_message(request, error)), status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
