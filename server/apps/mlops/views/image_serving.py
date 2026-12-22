"""图片分类与目标检测的容器生命周期。路由权限、查询集和预测协议由具体视图持有。"""

import time
import uuid
from contextlib import suppress

from django.db import transaction
from rest_framework import status
from rest_framework.response import Response

from apps.core.logger import mlops_logger as logger
from apps.core.logger import safe_exception_info, safe_log_value
from apps.mlops.services import get_image_by_prefix, get_mlflow_tracking_uri
from apps.mlops.utils import mlflow_service
from apps.mlops.utils.i18n import mlops_exception_message, mlops_message
from apps.mlops.utils.webhook_client import WebhookClient, WebhookError
from apps.mlops.views.base import TeamModelViewSet

# 单次 webhook 启动的硬上限低于 6 分钟，不回收执行中的 owner。
_UPDATE_TTL_SECONDS = 900


def _transition_is_active(info):
    if not info.get("_image_update_token"):
        return False
    try:
        started_at = float(info.get("_image_update_started_at", 0))
    except (TypeError, ValueError):
        return False
    return time.time() - started_at < _UPDATE_TTL_SECONDS


def _database_state(serving):
    return serving.train_job_id, serving.model_version, serving.port, serving.container_info


def _recover_expired_update(instance, container_id, expired_token):
    """锁外查询，锁内核对 owner。查询失败或 owner 变化时不改数据库。"""
    try:
        observed_runtime = WebhookClient.get_status([container_id])
    except Exception:
        return Response(
            {"error": "expired serving update could not be reconciled"},
            status=status.HTTP_409_CONFLICT,
        )
    runtime_state = next(
        (item for item in observed_runtime if item.get("id") == container_id),
        {},
    )
    with transaction.atomic():
        current = type(instance).objects.select_for_update().get(pk=instance.pk)
        current_info = dict(current.container_info or {})
        if current_info.get("_image_update_token") != expired_token:
            return Response(
                {"error": "serving update ownership changed during recovery"},
                status=status.HTTP_409_CONFLICT,
            )
        current_info.pop("_image_update_token", None)
        current_info.pop("_image_update_started_at", None)
        current_info.update(runtime_state)
        current.container_info = current_info
        current.save(update_fields=["container_info"])
    return None


def _needs_restart(current, info, data, force_reconcile):
    version_changed = "model_version" in data and str(data["model_version"]) != str(current.model_version)
    job_changed = "train_job" in data and int(data["train_job"]) != current.train_job.id
    if force_reconcile:
        return True
    if info.get("state") != "running":
        return False
    port = data.get("port")
    runtime_port = info.get("port")
    port_changed = port is not None and port != current.port and (current.port is None or not runtime_port or str(port) != str(runtime_port))
    return version_changed or job_changed or port_changed


def _release_claim(instance, token, previous_info):
    with transaction.atomic():
        current = type(instance).objects.select_for_update().get(pk=instance.pk)
        if (current.container_info or {}).get("_image_update_token") == token:
            current.container_info = previous_info
            current.save(update_fields=["container_info"])


def _device(train_job):
    if train_job and train_job.hyperopt_config:
        return train_job.hyperopt_config.get("hyperparams", {}).get("device")
    return None


def _save_container(serving, result):
    serving.container_info = result
    serving.port = int(result.get("port", 0)) if result.get("port") else serving.port
    serving.save(update_fields=["container_info", "port"])


def _runtime_status(container_id):
    statuses = WebhookClient.get_status([container_id])
    return next((item for item in statuses if item.get("id") == container_id), {})


def _restore_runtime(request, container_id, removed, rollback_args, error):
    """删除超时时先查状态，只有确认旧容器不存在才能启动旧版本。"""
    if not removed:
        try:
            state = _runtime_status(container_id)
            if state.get("state") == "running":
                return state, False
            if state.get("state") != "not_found":
                return state or {"status": "error", "state": "unknown", "message": mlops_exception_message(request, error)}, True
        except Exception as status_error:
            return {"status": "error", "state": "unknown", "message": mlops_exception_message(request, status_error)}, True

    try:
        # 新容器可能已经部分创建。即使清理失败，仍按原契约尝试一次恢复。
        with suppress(WebhookError):
            WebhookClient.remove(container_id)
        return WebhookClient.serve(container_id, **rollback_args), False
    except Exception as restore_error:
        return {"status": "error", "message": mlops_exception_message(request, restore_error)}, True


class BaseImageServingViewSet(TeamModelViewSet):
    """仅共享图像容器操作。具体视图在每个入口校验各自的操作权限。"""

    def _log_failure(self, stage, error, serving_id):
        logger.error(
            "event=image_serving_failed prefix=%s serving_id=%s failed_stage=%s error_type=%s",
            self.MLFLOW_PREFIX,
            safe_log_value(serving_id),
            stage,
            type(error).__name__ if error is not None else "MissingConfig",
            exc_info=safe_exception_info(error) if error is not None else None,
        )

    def _serve(self, serving, container_id, tracking_uri, model_uri, device):
        train_image = get_image_by_prefix(self.MLFLOW_PREFIX, serving.train_job.algorithm)
        return WebhookClient.serve(
            container_id,
            tracking_uri,
            model_uri,
            port=serving.port,
            train_image=train_image,
            device=device,
        )

    def list(self, request, *args, **kwargs):
        """列表查询，实时同步容器状态"""
        response = super().list(request, *args, **kwargs)

        if isinstance(response.data, dict):
            servings = response.data.get("items", [])
        else:
            servings = response.data

        if not servings:
            return response

        serving_ids = [f"{self.MLFLOW_PREFIX}_Serving_{s['id']}" for s in servings]

        try:
            # 批量查询容器状态
            result = WebhookClient.get_status(serving_ids)
            status_map = {s.get("id"): s for s in result}

            # 批量获取所有需要更新的对象（避免N+1查询）
            serving_id_list = [s["id"] for s in servings]
            serving_objs = self.queryset.model.objects.filter(id__in=serving_id_list)
            serving_obj_map = {obj.id: obj for obj in serving_objs}

            updates = []
            for serving_data in servings:
                serving_id = f"{self.MLFLOW_PREFIX}_Serving_{serving_data['id']}"
                container_info = status_map.get(serving_id)

                if container_info:
                    serving_data["container_info"] = container_info

                    # 同步到数据库：从缓存字典获取对象，无额外查询
                    serving_obj = serving_obj_map.get(serving_data["id"])
                    if serving_obj:
                        serving_obj.container_info = container_info
                        updates.append(serving_obj)
                else:
                    serving_data["container_info"] = {
                        "status": "error",
                        "state": "unknown",
                        "message": mlops_message(request, "error.webhookd_container_status_missing"),
                    }

            if updates:
                self.queryset.model.objects.bulk_update(updates, ["container_info"])

        except WebhookError as e:
            self._log_failure("list", e, servings[0]["id"])
            # 降级：使用数据库中的旧值
            for serving_data in servings:
                old_info = serving_data.get("container_info") or {}
                serving_data["container_info"] = {
                    **old_info,
                    "status": "error",
                    "_query_failed": True,
                    "_error": mlops_exception_message(request, e),
                }

        return response

    def create(self, request, *args, **kwargs):
        """创建 serving 服务并自动启动容器"""
        response = super().create(request, *args, **kwargs)
        serving_id = response.data["id"]

        try:
            serving = self.queryset.model.objects.get(id=serving_id)

            # 获取 MLflow tracking URI
            mlflow_tracking_uri = get_mlflow_tracking_uri()
            if not mlflow_tracking_uri:
                self._log_failure("tracking_uri", None, serving.id)
                serving.container_info = {
                    "status": "error",
                    "message": mlops_message(request, "error.mlflow_tracker_url_not_configured"),
                }
                serving.save(update_fields=["container_info"])
                response.data["container_info"] = serving.container_info
                response.data["message"] = mlops_message(request, "message.serving_created_start_failed_config_missing")
                return response

            # 解析 model_uri
            try:
                model_uri = self._resolve_model_uri(serving)
            except ValueError as e:
                self._log_failure("resolve_model", e, serving_id)
                serving.container_info = {
                    "status": "error",
                    "message": mlops_exception_message(request, e),
                }
                serving.save(update_fields=["container_info"])
                response.data["container_info"] = serving.container_info
                response.data["message"] = mlops_message(
                    request, "message.serving_created_start_failed", detail=mlops_exception_message(request, e)
                )
                return response

            # 构建 serving ID
            container_id = f"{self.MLFLOW_PREFIX}_Serving_{serving.id}"

            device = _device(serving.train_job)

            try:
                result = self._serve(serving, container_id, mlflow_tracking_uri, model_uri, device)

                _save_container(serving, result)

                response.data["container_info"] = result
                response.data["message"] = mlops_message(request, "message.serving_created_and_started")

            except WebhookError as e:
                self._log_failure("create_start", e, serving_id)

                # 处理容器已存在的情况
                if e.code == "CONTAINER_ALREADY_EXISTS":
                    try:
                        result = WebhookClient.get_status([container_id])
                        container_info = (
                            result[0]
                            if result
                            else {
                                "status": "error",
                                "id": container_id,
                                "message": mlops_message(request, "error.container_status_query_failed"),
                            }
                        )

                        serving.container_info = container_info
                        serving.save(update_fields=["container_info"])

                        response.data["container_info"] = container_info
                        response.data["message"] = mlops_message(request, "message.serving_created_existing_container_synced")
                        response.data["warning"] = mlops_message(request, "message.container_already_exists_synced")
                    except WebhookError:
                        serving.container_info = {
                            "status": "error",
                            "message": mlops_message(request, "error.serving_container_sync_failed", detail=mlops_exception_message(request, e)),
                        }
                        serving.save(update_fields=["container_info"])
                        response.data["container_info"] = serving.container_info
                        response.data["message"] = mlops_message(request, "message.serving_created_start_failed_generic")
                else:
                    serving.container_info = {"status": "error", "message": mlops_exception_message(request, e)}
                    serving.save(update_fields=["container_info"])
                    response.data["container_info"] = serving.container_info
                    response.data["message"] = mlops_message(
                        request, "message.serving_created_start_failed", detail=mlops_exception_message(request, e)
                    )

        except Exception as e:
            self._log_failure("create", e, serving_id)
            response.data["message"] = mlops_message(request, "message.serving_created_start_exception", detail=mlops_exception_message(request, e))

        return response

    def update(self, request, *args, **kwargs):
        """
        更新 serving 配置，自动检测并重启容器

        基于实际容器运行状态决策：
        - 容器 running + 配置变更 → 自动重启
        - 容器非 running → 仅更新数据库，用户自行决定是否启动
        """
        instance = self.get_object()
        container_id = f"{self.MLFLOW_PREFIX}_Serving_{instance.id}"
        transition_token = uuid.uuid4().hex
        force_reconcile = False
        with transaction.atomic():
            current = type(instance).objects.select_for_update().get(pk=instance.pk)
            transition_info = dict(current.container_info or {})
            expired_token = transition_info.get("_image_update_token")
            if expired_token and _transition_is_active(transition_info):
                return Response(
                    {"error": "serving update is already in progress"},
                    status=status.HTTP_409_CONFLICT,
                )

        if expired_token:
            conflict = _recover_expired_update(instance, container_id, expired_token)
            if conflict is not None:
                return conflict
            force_reconcile = True

        # 锁内重读全部决策依据，并在任何远端副作用前声明所有权。
        with transaction.atomic():
            current = type(instance).objects.select_for_update().select_related("train_job").get(pk=instance.pk)
            current_container_info = dict(current.container_info or {})
            if _transition_is_active(current_container_info):
                return Response(
                    {"error": "serving update is already in progress"},
                    status=status.HTTP_409_CONFLICT,
                )
            current_container_info.pop("_image_update_token", None)
            current_container_info.pop("_image_update_started_at", None)
            old_container_info = current_container_info
            old_port = current.port
            old_model_version = current.model_version
            old_train_job = current.train_job
            if _needs_restart(current, current_container_info, request.data, force_reconcile):
                claimed_container_info = dict(old_container_info)
                claimed_container_info["_image_update_token"] = transition_token
                claimed_container_info["_image_update_started_at"] = time.time()
                current.container_info = claimed_container_info
                current.save(update_fields=["container_info"])
                instance = current
            else:
                if current.container_info != old_container_info:
                    current.container_info = old_container_info
                    current.save(update_fields=["container_info"])
                response = super().update(request, *args, **kwargs)
                instance.refresh_from_db()
                return response

        try:
            WebhookClient.validate_image_budget_config(container_id)
            mlflow_tracking_uri = get_mlflow_tracking_uri()
            if not mlflow_tracking_uri:
                raise ValueError("error.mlflow_tracker_url_not_configured")
            old_device = _device(old_train_job)
            rollback_args = {
                "mlflow_tracking_uri": mlflow_tracking_uri,
                "mlflow_model_uri": self._resolve_model_uri(instance),
                "port": old_port,
                "train_image": get_image_by_prefix(self.MLFLOW_PREFIX, old_train_job.algorithm),
                "device": old_device,
            }
        except Exception as e:
            _release_claim(instance, transition_token, old_container_info)
            self._log_failure("update_preflight", e, instance.id)
            return Response(
                {"error": mlops_exception_message(request, e)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            with transaction.atomic():
                current = type(instance).objects.select_for_update().get(pk=instance.pk)
                if (current.container_info or {}).get("_image_update_token") != transition_token:
                    return Response(
                        {"error": "serving update ownership was lost"},
                        status=status.HTTP_409_CONFLICT,
                    )
                response = super().update(request, *args, **kwargs)
                instance.refresh_from_db()
        except Exception:
            _release_claim(instance, transition_token, old_container_info)
            raise

        applied_database_state = _database_state(instance)

        def locked_record():
            # 调用方持有 atomic 块。并发更新胜出时返回最新状态，禁止旧回调写回。
            current = type(instance).objects.select_for_update().get(pk=instance.pk)
            if _database_state(current) != applied_database_state:
                response.data = self.get_serializer(current).data
                return None
            return current

        def restore_old_record(restored_container_info):
            with transaction.atomic():
                current = locked_record()
                if current is None:
                    return False
                current.train_job = old_train_job
                current.model_version = old_model_version
                current.port = old_port
                current.container_info = restored_container_info
                current.save(update_fields=["train_job", "model_version", "port", "container_info"])
            instance.refresh_from_db()
            response.data = self.get_serializer(instance).data
            return True

        def database_state_still_applied():
            with transaction.atomic():
                return locked_record() is not None

        def save_runtime_result(result):
            with transaction.atomic():
                current = locked_record()
                if current is None:
                    return False
                _save_container(current, result)
            instance.refresh_from_db()
            response.data = self.get_serializer(instance).data
            return True

        # 锁外重启，失败时仅在当前版本仍生效的前提下补偿。
        removed = False
        try:
            logger.debug("event=image_serving_restart container_id=%s", container_id)
            WebhookClient.remove(container_id)
            removed = True

            model_uri = self._resolve_model_uri(instance)

            device = _device(instance.train_job)
            result = self._serve(instance, container_id, mlflow_tracking_uri, model_uri, device)

            # 更新容器信息（status 由用户控制，不修改）
            result_saved = save_runtime_result(result)

            # 更新返回数据
            if result_saved:
                response.data["container_info"] = result
                response.data["message"] = mlops_message(request, "message.serving_updated_and_restarted")

        except Exception as e:
            self._log_failure("restart", e, instance.id)
            if not database_state_still_applied():
                return response
            restored_container_info, rollback_failed = _restore_runtime(request, container_id, removed, rollback_args, e)
            restored = restore_old_record(restored_container_info)
            if restored:
                response.data["container_info"] = restored_container_info
                response.data["message"] = mlops_message(
                    request, "message.serving_updated_restart_failed", detail=mlops_exception_message(request, e)
                )
                if rollback_failed:
                    response.data["warning"] = mlops_message(request, "message.serving_restart_manually")

        return response

    def start(self, request, *args, **kwargs):
        try:
            serving = self.get_object()

            # 获取 MLflow tracking URI
            mlflow_tracking_uri = get_mlflow_tracking_uri()
            if not mlflow_tracking_uri:
                self._log_failure("tracking_uri", None, serving.id)
                return Response(
                    {"error": mlops_message(request, "error.system_configuration_error")},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )

            # 解析 model_uri
            try:
                model_uri = self._resolve_model_uri(serving)
            except ValueError as e:
                return Response({"error": mlops_exception_message(request, e)}, status=status.HTTP_400_BAD_REQUEST)

            # 构建 serving ID
            serving_id = f"{self.MLFLOW_PREFIX}_Serving_{serving.id}"

            device = _device(serving.train_job)

            try:
                result = self._serve(serving, serving_id, mlflow_tracking_uri, model_uri, device)

                _save_container(serving, result)

                return Response(
                    {
                        "message": mlops_message(request, "message.service_started"),
                        "serving_id": serving_id,
                        "container_info": result,
                    }
                )

            except WebhookError as e:
                error_msg = str(e)

                # 处理端口冲突
                if "端口已被占用" in error_msg or "port is already allocated" in error_msg:
                    return Response(
                        {"error": mlops_message(request, "error.serving_port_in_use", port=serving.port)},
                        status=status.HTTP_409_CONFLICT,
                    )

                # 处理模型不存在
                if "Model" in error_msg and "not found" in error_msg:
                    return Response(
                        {"error": mlops_message(request, "error.serving_model_not_found", model_uri=model_uri)},
                        status=status.HTTP_404_NOT_FOUND,
                    )

                raise

        except WebhookError as e:
            self._log_failure("start", e, kwargs.get("pk"))
            return Response({"error": mlops_exception_message(request, e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        except Exception as e:
            self._log_failure("start", e, kwargs.get("pk"))
            return Response(
                {"error": mlops_message(request, "error.serving_start_failed", detail=mlops_exception_message(request, e))},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def stop(self, request, *args, **kwargs):
        try:
            serving = self.get_object()

            # 构建 serving ID
            serving_id = f"{self.MLFLOW_PREFIX}_Serving_{serving.id}"

            # 调用 WebhookClient 停止服务（默认删除容器）
            result = WebhookClient.stop(serving_id)

            return Response(
                {
                    "message": mlops_message(request, "message.service_stopped_and_deleted"),
                    "serving_id": serving_id,
                    "webhook_response": result,
                }
            )

        except WebhookError as e:
            self._log_failure("stop", e, kwargs.get("pk"))
            return Response({"error": mlops_exception_message(request, e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        except Exception as e:
            self._log_failure("stop", e, kwargs.get("pk"))
            return Response(
                {"error": mlops_message(request, "error.serving_stop_failed", detail=mlops_exception_message(request, e))},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def remove(self, request, *args, **kwargs):
        try:
            serving = self.get_object()

            # 构建 serving ID
            serving_id = f"{self.MLFLOW_PREFIX}_Serving_{serving.id}"

            # 调用 WebhookClient 删除容器
            result = WebhookClient.remove(serving_id)

            # 更新容器信息（status 由用户控制，不修改）
            serving.container_info = {
                "status": "success",
                "id": serving_id,
                "state": "removed",
                "message": mlops_message(request, "message.container_deleted"),
            }
            serving.save(update_fields=["container_info"])

            return Response(
                {
                    "message": mlops_message(request, "message.container_deleted"),
                    "serving_id": serving_id,
                    "webhook_response": result,
                }
            )

        except WebhookError as e:
            self._log_failure("remove", e, kwargs.get("pk"))
            return Response({"error": mlops_exception_message(request, e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        except Exception as e:
            self._log_failure("remove", e, kwargs.get("pk"))
            return Response(
                {"error": mlops_message(request, "error.serving_container_delete_failed", detail=mlops_exception_message(request, e))},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def _resolve_model_uri(self, serving):
        train_job = serving.train_job
        model_name = mlflow_service.build_model_name(
            prefix=self.MLFLOW_PREFIX,
            algorithm=train_job.algorithm,
            train_job_id=train_job.id,
        )

        return mlflow_service.resolve_model_uri(model_name, serving.model_version)
