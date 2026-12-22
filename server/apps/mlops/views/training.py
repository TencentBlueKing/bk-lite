"""六类训练任务共用的状态、调度与 MLflow 动作。路由和权限由具体视图声明。"""

import pandas as pd
from rest_framework import status
from rest_framework.response import Response

from apps.core.logger import mlops_logger as logger
from apps.core.logger import safe_exception_info, safe_log_value
from apps.mlops.constants import TrainJobStatus
from apps.mlops.services import ConfigurationError, get_image_by_prefix, get_mlflow_train_config
from apps.mlops.utils import mlflow_service
from apps.mlops.utils.i18n import mlops_exception_message, mlops_message
from apps.mlops.utils.webhook_client import WebhookClient, WebhookError
from apps.mlops.views.base import TeamModelViewSet, reject_builtin_mutation


class BaseTrainJobViewSet(TeamModelViewSet):
    """训练前核对数据集范围，再原子认领任务。只有成功认领的请求才可恢复原状态。"""

    protect_builtin = False

    def _check_builtin(self, request, train_job):
        if self.protect_builtin:
            return reject_builtin_mutation(request, train_job)
        return None

    def _job_id(self, train_job):
        return mlflow_service.build_job_id(
            prefix=self.MLFLOW_PREFIX,
            algorithm=train_job.algorithm,
            train_job_id=train_job.id,
        )

    def _experiment(self, train_job):
        name = mlflow_service.build_experiment_name(
            prefix=self.MLFLOW_PREFIX,
            algorithm=train_job.algorithm,
            train_job_id=train_job.id,
        )
        return mlflow_service.get_experiment_by_name(name)

    def _expected_run_count(self, train_job):
        """首次训练预期一条记录。无法查询时传 0，沿用轮询任务的降级模式。"""
        try:
            experiment = self._experiment(train_job)
            if not experiment:
                return 1
            runs = mlflow_service.get_experiment_runs(experiment.experiment_id)
            return 1 if runs.empty else len(runs) + 1
        except Exception as error:
            logger.warning(
                "event=training_count_unavailable train_job_id=%s failed_stage=count_runs error_type=%s",
                train_job.id,
                type(error).__name__,
            )
            return 0

    def _log_failure(self, stage, train_job, error):
        logger.error(
            "event=mlops_training_failed prefix=%s train_job_id=%s failed_stage=%s error_type=%s",
            self.MLFLOW_PREFIX,
            safe_log_value(getattr(train_job, "id", None) or getattr(self, "kwargs", {}).get("pk")),
            stage,
            type(error).__name__,
            exc_info=safe_exception_info(error),
        )

    def _train_options(self, train_job):
        return {}

    def _started_payload(self, request, train_job, job_id):
        return {"message": mlops_message(request, "message.training_task_started"), "job_id": job_id, "train_job_id": train_job.id}

    def _start_training(self, request):
        train_job = None
        previous_status = None
        stage = "start"
        try:
            train_job = self.get_object()
            denied = self._check_builtin(request, train_job)
            if denied is not None:
                return denied
            if train_job.status == TrainJobStatus.RUNNING:
                return Response({"error": mlops_message(request, "error.training_task_already_running")}, status=status.HTTP_400_BAD_REQUEST)

            try:
                config = get_mlflow_train_config()
            except ConfigurationError as error:
                self._log_failure("configuration", train_job, error)
                return Response({"error": mlops_message(request, "error.system_configuration_error")}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

            if not train_job.dataset_version or not train_job.dataset_version.dataset_file:
                return Response({"error": mlops_message(request, "error.dataset_file_not_found")}, status=status.HTTP_400_BAD_REQUEST)
            if not train_job.config_url:
                return Response({"error": mlops_message(request, "error.training_config_file_not_found")}, status=status.HTTP_400_BAD_REQUEST)
            scope_error = self.ensure_train_job_dataset_scope(request, train_job)
            if scope_error is not None:
                return scope_error

            job_id = self._job_id(train_job)
            options = self._train_options(train_job)
            train_image = get_image_by_prefix(self.MLFLOW_PREFIX, train_job.algorithm)
            from apps.mlops.tasks.poll_train_job_status import poll_train_job_status

            expected_run_count = self._expected_run_count(train_job)
            previous_status = self.claim_train_job_running(train_job)
            if previous_status is None:
                return Response({"error": mlops_message(request, "error.training_task_already_running")}, status=status.HTTP_400_BAD_REQUEST)

            # 尝试清理同名残留容器，清理失败不阻止本次启动。
            try:
                WebhookClient.stop(job_id)
            except WebhookError:
                pass

            WebhookClient.train(
                job_id=job_id,
                bucket=config.bucket,
                dataset=train_job.dataset_version.dataset_file.name,
                config=train_job.config_url.name,
                minio_endpoint=config.minio_endpoint,
                mlflow_tracking_uri=config.mlflow_tracking_uri,
                minio_access_key=config.minio_access_key,
                minio_secret_key=config.minio_secret_key,
                train_image=train_image,
                **options,
            )
            stage = "schedule_poll"
            poll_train_job_status.delay(train_job.id, self.MLFLOW_PREFIX, expected_run_count)
            logger.info(
                "event=mlops_training_started prefix=%s train_job_id=%s expected_run_count=%s",
                self.MLFLOW_PREFIX,
                train_job.id,
                expected_run_count,
            )
            return Response(self._started_payload(request, train_job, job_id))
        except Exception as error:
            if train_job and previous_status is not None:
                self.restore_train_job_status(train_job, previous_status)
            return self._training_error(request, train_job, stage, error)

    def _stop_training(self, request, *, include_train_job_id=True):
        train_job = None
        try:
            train_job = self.get_object()
            denied = self._check_builtin(request, train_job)
            if denied is not None:
                return denied
            if train_job.status != TrainJobStatus.RUNNING:
                return Response({"error": mlops_message(request, "error.training_task_not_running")}, status=status.HTTP_400_BAD_REQUEST)

            job_id = self._job_id(train_job)
            result = WebhookClient.stop(job_id)
            train_job.status = TrainJobStatus.PENDING
            train_job.save(update_fields=["status"])

            payload = {"message": mlops_message(request, "message.training_task_stopped"), "job_id": job_id}
            if include_train_job_id:
                payload["train_job_id"] = train_job.id
            payload["webhook_response"] = result
            return Response(payload)
        except Exception as error:
            return self._training_error(request, train_job, "stop", error)

    def _training_error(self, request, train_job, stage, error):
        self._log_failure(stage, train_job, error)
        message = mlops_exception_message(request, error)
        if not isinstance(error, WebhookError):
            key = "error.training_task_stop_failed" if stage == "stop" else "error.training_task_start_failed"
            message = mlops_message(request, key, detail=message)
        return Response({"error": message}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def delete_run(self, request, pk=None, run_id=None):
        """软删除指定 MLflow run。"""
        try:
            train_job = self.get_object()

            allowed, reason = self.check_run_delete_eligibility(run_id, train_job)
            if not allowed:
                return Response(
                    {
                        "error": mlops_message(
                            request,
                            "error.training_run_not_found" if reason == "run_not_found" else "error.training_run_cannot_delete",
                        ),
                        "code": reason,
                        "run_id": run_id,
                    },
                    status=(status.HTTP_404_NOT_FOUND if reason == "run_not_found" else status.HTTP_400_BAD_REQUEST),
                )

            mlflow_service.delete_run(run_id)

            return Response(
                {
                    "result": True,
                    "run_id": run_id,
                    "train_job_id": train_job.id,
                    "deleted": True,
                    "deletion_type": "mlflow_soft_delete",
                }
            )
        except Exception as e:
            logger.error(f"删除 run 失败: {str(e)}", exc_info=True)
            return Response(
                {
                    "result": False,
                    "message": mlops_message(request, "error.run_delete_failed", detail=str(e)),
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def get_metric_data(self, request, pk=None, run_id: str = "", metric_name: str = ""):
        """获取指定 run 的指标历史。"""
        try:
            train_job = self.get_authorized_object_or_none()
            if train_job is None:
                return self.run_not_found_response(run_id)
            if not self.train_job_has_run(train_job, run_id):
                return self.run_not_found_response(run_id)

            metric_data = mlflow_service.get_metric_history(run_id, metric_name)
            if not metric_data:
                return Response(
                    {
                        "run_id": run_id,
                        "metric_name": metric_name,
                        "total_points": 0,
                        "metric_history": [],
                    }
                )

            return Response(
                {
                    "run_id": run_id,
                    "metric_name": metric_name,
                    "total_points": len(metric_data),
                    "metric_history": metric_data,
                }
            )
        except Exception as e:
            logger.error(f"获取指标历史数据失败: {str(e)}", exc_info=True)
            return Response(
                {
                    "error": mlops_message(
                        request,
                        "error.metric_history_fetch_failed",
                        detail=str(e),
                    )
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def get_run_params(self, request, pk=None, run_id: str = ""):
        """获取指定 run 的训练参数与运行元信息。"""
        try:
            train_job = self.get_authorized_object_or_none()
            if train_job is None:
                return self.run_not_found_response(run_id)
            if not self.train_job_has_run(train_job, run_id):
                return self.run_not_found_response(run_id)

            run = mlflow_service.get_run_info(run_id)
            params = mlflow_service.get_run_params(run_id)
            run_name = run.data.tags.get("mlflow.runName", run_id)
            run_status = run.info.status
            start_time = run.info.start_time
            end_time = run.info.end_time

            return Response(
                {
                    "run_id": run_id,
                    "run_name": run_name,
                    "status": run_status,
                    "start_time": pd.Timestamp(start_time, unit="ms").isoformat() if start_time else None,
                    "end_time": pd.Timestamp(end_time, unit="ms").isoformat() if end_time else None,
                    "params": params,
                }
            )
        except Exception as e:
            logger.error(f"获取运行参数失败: {str(e)}", exc_info=True)
            return Response(
                {
                    "error": mlops_message(
                        request,
                        "error.run_params_fetch_failed",
                        detail=str(e),
                    )
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class BaseImageTrainJobViewSet(BaseTrainJobViewSet):
    """图片分类与目标检测总是传递 device，包括未配置时的 None。"""

    def _train_options(self, train_job):
        config = train_job.hyperopt_config
        device = config.get("hyperparams", {}).get("device") if config else None
        return {"device": device}

    def _started_payload(self, request, train_job, job_id):
        return {**super()._started_payload(request, train_job, job_id), "algorithm": train_job.algorithm}
