from rest_framework.decorators import action

from apps.mlops.views.base import reject_builtin_mutation


class AlgorithmConfigActions:
    def partial_update(self, request, *args, **kwargs):
        return super().partial_update(request, *args, **kwargs)

    @action(detail=False, methods=["get"], url_path="by_type")
    def by_type(self, request):
        return super().by_type(request)

    @action(detail=False, methods=["get"], url_path="get_image")
    def get_image(self, request):
        return super().get_image(request)


class StandardTrainJobActions:
    def destroy(self, request, *args, **kwargs):
        return self.destroy_train_job_with_runtime_cleanup(request, *args, **kwargs)

    @action(detail=True, methods=["get"], url_path="runs_data_list")
    def get_run_data_list(self, request, pk=None):
        return super().get_run_data_list(request, pk=pk)

    @action(detail=True, methods=["delete"], url_path="runs/(?P<run_id>[^/]+)")
    def delete_run(self, request, pk=None, run_id=None):
        return super().delete_run(request, pk=pk, run_id=run_id)

    @action(detail=True, methods=["get"], url_path="runs/(?P<run_id>[^/]+)/metrics_list")
    def get_runs_metrics_list(self, request, pk=None, run_id: str = ""):
        return super().get_runs_metrics_list(request, pk=pk, run_id=run_id)

    @action(
        detail=True,
        methods=["get"],
        url_path="runs/(?P<run_id>[^/]+)/metrics_history/(?P<metric_name>.+?)",
    )
    def get_metric_data(self, request, pk=None, run_id: str = "", metric_name: str = ""):
        return super().get_metric_data(request, pk=pk, run_id=run_id, metric_name=metric_name)

    @action(detail=True, methods=["get"], url_path="runs/(?P<run_id>[^/]+)/run_params")
    def get_run_params(self, request, pk=None, run_id: str = ""):
        return super().get_run_params(request, pk=pk, run_id=run_id)


class BuiltinTrainJobActions:
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        denied = reject_builtin_mutation(request, self.get_object())
        if denied is not None:
            return denied
        return self.destroy_train_job_with_runtime_cleanup(request, *args, **kwargs)

    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        denied = reject_builtin_mutation(request, self.get_object())
        if denied is not None:
            return denied
        return super().update(request, *args, **kwargs)

    @action(detail=True, methods=["get"], url_path="runs_data_list")
    def get_run_data_list(self, request, pk=None):
        """
        获取训练任务的所有 MLflow 运行记录
        """
        return super().get_run_data_list(request, pk=pk)

    @action(detail=True, methods=["delete"], url_path="runs/(?P<run_id>[^/]+)")
    def delete_run(self, request, pk=None, run_id=None):
        denied = reject_builtin_mutation(request, self.get_object())
        if denied is not None:
            return denied
        return super().delete_run(request, pk=pk, run_id=run_id)

    @action(detail=True, methods=["get"], url_path="runs/(?P<run_id>[^/]+)/metrics_list")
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
    def get_metric_data(self, request, pk=None, run_id: str = "", metric_name: str = ""):
        denied = reject_builtin_mutation(request, self.get_object())
        if denied is not None:
            return denied
        return super().get_metric_data(request, pk=pk, run_id=run_id, metric_name=metric_name)

    @action(detail=True, methods=["get"], url_path="runs/(?P<run_id>[^/]+)/run_params")
    def get_run_params(self, request, pk=None, run_id: str = ""):
        denied = reject_builtin_mutation(request, self.get_object())
        if denied is not None:
            return denied
        return super().get_run_params(request, pk=pk, run_id=run_id)

    @action(detail=True, methods=["get"], url_path="model_versions")
    def get_model_versions(self, request, pk=None):
        """
        获取训练任务对应模型的所有版本列表
        """
        return super().get_model_versions(request, pk=pk)

    @action(detail=True, methods=["get"], url_path="runs/(?P<run_id>[^/]+)/download_model")
    def download_model(self, request, pk=None, run_id: str = ""):
        """
        从 MLflow 下载模型并直接返回 ZIP 文件

        简化版本：直接从 MLflow 拉取 artifact → 打包 → 浏览器下载
        """
        return super().download_model(request, pk=pk, run_id=run_id)


class StandardServingActions:
    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        return self._sync_list_status(request, response)

    def destroy(self, request, *args, **kwargs):
        return self.destroy_serving_with_runtime_cleanup(request, *args, **kwargs)

    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="start")
    def start(self, request, *args, **kwargs):
        return super().start(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="stop")
    def stop(self, request, *args, **kwargs):
        return self._stop_or_remove(request, remove=False)

    @action(detail=True, methods=["post"], url_path="remove")
    def remove(self, request, *args, **kwargs):
        return self._stop_or_remove(request, remove=True)


class ImageTrainDataActions:
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        """
        删除训练数据实例，自动删除关联的 MinIO ZIP 文件
        """
        return super().destroy(request, *args, **kwargs)

    def create(self, request, *args, **kwargs):
        """
        创建训练数据：上传 ZIP 压缩包 + metadata
        """
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        """
        更新训练数据：可替换 ZIP 文件或更新 metadata
        """
        return super().update(request, *args, **kwargs)

    @action(detail=True, methods=["get"], url_path="download")
    def download(self, request, pk=None):
        "下载训练数据 ZIP 文件"
        return super().download(request, pk=pk)


class DatasetReleaseActions:
    @action(detail=True, methods=["get"], url_path="download")
    def download(self, request, *args, **kwargs):
        "下载数据集发布版本的压缩包"
        return super().download(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="archive")
    def archive(self, request, pk=None):
        "归档数据集版本"
        return super().archive(request, pk=pk)

    @action(detail=True, methods=["post"], url_path="unarchive")
    def unarchive(self, request, pk=None):
        "恢复归档的数据集版本"
        return super().unarchive(request, pk=pk)
