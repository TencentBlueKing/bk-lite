"""训练数据与发布版本的团队范围、下载与归档。入口保留各模型路由、权限与排序。"""

from django.http import FileResponse
from rest_framework import status
from rest_framework.response import Response

from apps.core.logger import mlops_logger as logger
from apps.core.logger import safe_exception_info, safe_log_value
from apps.core.utils.drf_response import drf_error
from apps.mlops.constants import DatasetReleaseStatus
from apps.mlops.utils.group_scope import filter_queryset_by_parent_team
from apps.mlops.utils.i18n import mlops_message
from apps.mlops.utils.release_archive import with_archive_description, without_archive_description
from config.drf.viewsets import ModelViewSet


def _zip_response(stream, filename):
    response = FileResponse(stream, content_type="application/zip")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


class DatasetChildViewSet(ModelViewSet):
    """训练数据和发布版本通过所属数据集限定团队范围。"""

    def get_queryset(self):
        return filter_queryset_by_parent_team(super().get_queryset(), self.request, "dataset__team")

    def _dataset_error(self, request, stage, key, error):
        logger.error(
            "event=mlops_dataset_action_failed resource=%s object_id=%s failed_stage=%s error_type=%s",
            self.permission_key,
            safe_log_value(getattr(self, "kwargs", {}).get("pk")),
            stage,
            type(error).__name__,
            exc_info=safe_exception_info(error),
        )
        return drf_error(mlops_message(request, key, detail=str(error)), status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class BaseImageTrainDataViewSet(DatasetChildViewSet):
    def destroy(self, request, *args, **kwargs):
        try:
            super().destroy(request, *args, **kwargs)
            return Response(status=status.HTTP_204_NO_CONTENT)
        except Exception as error:
            return self._dataset_error(request, "destroy", "error.training_data_delete_failed", error)

    def download(self, request, pk=None):
        try:
            instance = self.get_object()
            if not instance.train_data:
                return drf_error(mlops_message(request, "error.training_data_file_not_found"), status=status.HTTP_404_NOT_FOUND)
            stream = instance.train_data.open("rb")
            response = _zip_response(stream, f"{instance.name}_{instance.id}.zip")
            response["Content-Length"] = instance.train_data.size
            return response
        except Exception as error:
            return self._dataset_error(request, "download", "error.dataset_download_failed", error)


class BaseDatasetReleaseViewSet(DatasetChildViewSet):
    mark_archive_description = False
    require_file_name = True

    def download(self, request, *args, **kwargs):
        try:
            release = self.get_object()
            if not release.dataset_file or (self.require_file_name and not release.dataset_file.name):
                return drf_error(mlops_message(request, "error.dataset_file_not_found"), status=status.HTTP_404_NOT_FOUND)
            stream = release.dataset_file.open("rb")
            filename = f"{release.dataset.name}_{release.version}.zip"
            return _zip_response(stream, filename)
        except Exception as error:
            return self._dataset_error(request, "download", "error.dataset_download_failed", error)

    def archive(self, request, *args, **kwargs):
        try:
            release = self.get_object()
            if release.status == DatasetReleaseStatus.ARCHIVED:
                return drf_error(mlops_message(request, "error.dataset_release_already_archived"), status=status.HTTP_400_BAD_REQUEST)
            release.status = DatasetReleaseStatus.ARCHIVED
            fields = ["status"]
            if self.mark_archive_description:
                release.description = with_archive_description(release.description)
                fields.append("description")
            release.save(update_fields=fields)
            return Response({"message": mlops_message(request, "message.archive_success"), "release_id": release.id})
        except Exception as error:
            return self._dataset_error(request, "archive", "error.dataset_release_archive_failed", error)

    def unarchive(self, request, *args, **kwargs):
        try:
            release = self.get_object()
            if release.status != DatasetReleaseStatus.ARCHIVED:
                return drf_error(mlops_message(request, "error.dataset_release_not_archived"), status=status.HTTP_400_BAD_REQUEST)
            fields = ["status"]
            if self.mark_archive_description:
                release.description = without_archive_description(release.description)
                fields.append("description")
            release.status = DatasetReleaseStatus.PUBLISHED
            release.save(update_fields=fields)
            return Response({"message": mlops_message(request, "message.unarchive_success"), "release_id": release.id})
        except Exception as error:
            return self._dataset_error(request, "unarchive", "error.dataset_release_unarchive_failed", error)
