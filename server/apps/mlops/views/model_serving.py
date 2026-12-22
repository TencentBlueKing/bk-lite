"""分类、异常检测和日志聚类的推理容器生命周期。权限装饰器留在各算法入口。"""

from rest_framework import status
from rest_framework.response import Response

from apps.core.logger import mlops_logger as logger
from apps.mlops.services import ConfigurationError, get_image_by_prefix, get_mlflow_tracking_uri
from apps.mlops.utils.i18n import mlops_exception_message, mlops_message
from apps.mlops.utils.webhook_client import WebhookClient, WebhookConnectionError, WebhookError, WebhookTimeoutError
from apps.mlops.views.serving import BaseServingViewSet


def _set_info(serving, info):
    serving.container_info = info
    serving.save(update_fields=["container_info"])
    return info


def _creation_failure(request, response, serving, detail, message):
    response.data["container_info"] = _set_info(serving, {"status": "error", "message": detail})
    response.data["message"] = mlops_message(request, message, detail=detail)
    return response


def _needs_restart(old_port, new_port, runtime_port, *, model_changed, port_changed):
    if model_changed:
        return True
    # 取消指定端口延至下次启动。修改指定端口且运行端口未知时也不重启。
    if not port_changed or new_port is None:
        return False
    return old_port is None or bool(runtime_port and str(new_port) != str(runtime_port))


class BaseModelServingViewSet(BaseServingViewSet):
    builtin_guard = None
    catch_tracker_configuration_error = False
    missing_tracker_key = "error.mlflow_tracker_url_not_configured"
    start_transport_errors = (WebhookConnectionError, WebhookTimeoutError)

    def _load_tracker(self):
        """异常检测只将配置异常视为缺失；其他算法判断返回值。"""
        try:
            uri = get_mlflow_tracking_uri()
        except ConfigurationError:
            if not self.catch_tracker_configuration_error:
                raise
            return None, True
        return uri, not self.catch_tracker_configuration_error and not uri

    def _serve(self, serving, container_id, tracking_uri, model_uri):
        image = get_image_by_prefix(self.MLFLOW_PREFIX, serving.train_job.algorithm)
        info = WebhookClient.serve(container_id, tracking_uri, model_uri, port=serving.port, train_image=image)
        serving.container_info = info
        serving.port = int(info.get("port", 0)) if info.get("port") else serving.port
        serving.save(update_fields=["container_info", "port"])
        return info

    def _sync_existing(self, request, serving, container_id):
        statuses = WebhookClient.get_status([container_id])
        info = (
            statuses[0]
            if statuses
            else {
                "status": "error",
                "id": container_id,
                "message": mlops_message(request, "error.container_status_query_failed"),
            }
        )
        return _set_info(serving, info)

    def _missing_create_config(self, request, response, serving):
        return _creation_failure(
            request,
            response,
            serving,
            mlops_message(request, "error.mlflow_tracker_url_not_configured"),
            "message.serving_created_start_failed_config_missing",
        )

    def create(self, request, *args, **kwargs):
        response = super().create(request, *args, **kwargs)
        serving_id = response.data["id"]
        try:
            serving = self.queryset.model.objects.get(id=serving_id)
            tracking_uri, missing = self._load_tracker()
            if missing:
                self._log_failure("create_tracker", None, serving_id)
                return self._missing_create_config(request, response, serving)
            try:
                model_uri = self._resolve_model_uri(serving)
            except ValueError as error:
                self._log_failure("create_model", error, serving_id)
                return _creation_failure(request, response, serving, mlops_exception_message(request, error), "message.serving_created_start_failed")

            container_id = self._container_id(serving.id)
            try:
                response.data["container_info"] = self._serve(serving, container_id, tracking_uri, model_uri)
                response.data["message"] = mlops_message(request, "message.serving_created_and_started")
            except WebhookError as error:
                if error.code != "CONTAINER_ALREADY_EXISTS":
                    self._log_failure("create_container", error, serving_id)
                    return _creation_failure(
                        request, response, serving, mlops_exception_message(request, error), "message.serving_created_start_failed"
                    )
                try:
                    response.data["container_info"] = self._sync_existing(request, serving, container_id)
                    response.data["message"] = mlops_message(request, "message.serving_created_existing_container_synced")
                    response.data["warning"] = mlops_message(request, "message.container_already_exists_synced")
                except WebhookError as sync_error:
                    self._log_failure("create_sync", sync_error, serving_id)
                    # 自动启动沿用第一次启动失败的详情；手动启动则报告状态查询错误。
                    detail = mlops_message(request, "error.serving_container_sync_failed", detail=mlops_exception_message(request, error))
                    return _creation_failure(request, response, serving, detail, "message.serving_created_start_failed_generic")
        except Exception as error:
            self._log_failure("create", error, serving_id)
            response.data["message"] = mlops_message(
                request, "message.serving_created_start_exception", detail=mlops_exception_message(request, error)
            )
        return response

    def update(self, request, *args, **kwargs):
        serving = self.get_object()
        if self.builtin_guard and not (serving.is_builtin and set(request.data.keys()) == {"team"}):
            denied = self.builtin_guard(request, serving)
            if denied is not None:
                return denied

        old_port = serving.port
        old_version = serving.model_version
        old_job_id = serving.train_job.id
        version_changed = "model_version" in request.data and str(request.data["model_version"]) != str(old_version)
        job_changed = "train_job" in request.data and int(request.data["train_job"]) != old_job_id
        port_changed = "port" in request.data and request.data.get("port") != old_port
        container_id = self._container_id(serving.id)
        info = serving.container_info or {}
        state = info.get("state")
        runtime_port = info.get("port")

        response = super().update(request, *args, **kwargs)
        serving.refresh_from_db()
        if state != "running" or not _needs_restart(
            old_port, serving.port, runtime_port, model_changed=version_changed or job_changed, port_changed=port_changed
        ):
            return response

        try:
            WebhookClient.remove(container_id)
        except WebhookError as error:
            logger.warning(
                "event=mlops_serving_remove_skipped prefix=%s serving_id=%s error_type=%s", self.MLFLOW_PREFIX, serving.id, type(error).__name__
            )

        try:
            tracking_uri = get_mlflow_tracking_uri()
            if not self.catch_tracker_configuration_error and not tracking_uri:
                raise ValueError("error.mlflow_tracker_url_not_configured")
            model_uri = self._resolve_model_uri(serving)
            response.data["container_info"] = self._serve(serving, container_id, tracking_uri, model_uri)
            response.data["message"] = mlops_message(request, "message.serving_updated_and_restarted")
        except Exception as error:
            self._log_failure("restart", error, serving.id)
            message = mlops_message(request, "message.serving_updated_restart_failed", detail=mlops_exception_message(request, error))
            response.data["container_info"] = _set_info(serving, {"status": "error", "message": message})
            response.data["message"] = message
            response.data["warning"] = mlops_message(request, "message.serving_restart_manually")
        return response

    def start(self, request, *args, **kwargs):
        try:
            serving = self.get_object()
            if self.builtin_guard:
                denied = self.builtin_guard(request, serving)
                if denied is not None:
                    return denied
            tracking_uri, missing = self._load_tracker()
            if missing:
                self._log_failure("start_tracker", None, serving.id)
                return Response({"error": mlops_message(request, self.missing_tracker_key)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
            try:
                model_uri = self._resolve_model_uri(serving)
            except ValueError as error:
                return Response({"error": mlops_exception_message(request, error)}, status=status.HTTP_400_BAD_REQUEST)

            container_id = self._container_id(serving.id)
            try:
                info = self._serve(serving, container_id, tracking_uri, model_uri)
                return Response({"message": mlops_message(request, "message.service_started"), "serving_id": container_id, "container_info": info})
            except WebhookError as error:
                if error.code != "CONTAINER_ALREADY_EXISTS":
                    self._log_failure("start_container", error, serving.id)
                    return Response({"error": mlops_exception_message(request, error)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
                try:
                    info = self._sync_existing(request, serving, container_id)
                    return Response(
                        {
                            "message": mlops_message(request, "message.container_already_exists_status_synced"),
                            "container_info": info,
                            "warning": mlops_message(request, "message.container_already_exists"),
                        }
                    )
                except WebhookError as sync_error:
                    self._log_failure("start_sync", sync_error, serving.id)
                    message = mlops_message(request, "error.serving_container_sync_failed", detail=mlops_exception_message(request, sync_error))
                    return Response({"error": message}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        except self.start_transport_errors as error:
            return Response({"error": mlops_exception_message(request, error)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        except Exception as error:
            self._log_failure("start", error, kwargs.get("pk"))
            message = mlops_message(request, "error.serving_start_failed", detail=mlops_exception_message(request, error))
            return Response({"error": message}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
