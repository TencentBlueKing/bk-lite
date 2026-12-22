"""六类数据集发布共用版本校验、文件归属、失败重试与任务投递。"""

import re

from rest_framework import serializers

from apps.core.logger import mlops_logger as logger
from apps.core.logger import safe_exception_info, safe_log_value
from apps.core.utils.serializers import AuthSerializer
from apps.mlops.constants import DatasetReleaseStatus
from apps.mlops.utils.group_scope import assert_team_ownership, get_current_team
from apps.mlops.utils.i18n import serializer_message


class BaseDatasetReleaseSerializer(AuthSerializer):
    """具体模型保留字段、权限和延迟加载的 Celery 任务。"""

    default_name = "{dataset}_v{version}"
    default_description = "从数据集文件手动发布: {train}, {val}, {test}"
    include_task_id = False

    def validate_dataset(self, value):
        request = self.context["request"]
        assert_team_ownership(value, get_current_team(request), "dataset", request=request)
        return value

    def _versions(self, dataset, version):
        return self.Meta.model.objects.filter(dataset=dataset, version=version)

    def _validate_source(self, attrs, has_files):
        return has_files

    def validate(self, attrs):
        dataset = attrs.get("dataset")
        version = attrs.get("version")
        has_files = bool(attrs.get("train_file_id") and attrs.get("val_file_id") and attrs.get("test_file_id"))
        can_retry = self._validate_source(attrs, has_files)
        if dataset and version:
            releases = self._versions(dataset, version)
            if self.instance:
                releases = releases.exclude(pk=self.instance.pk)
            existing = releases.first()
            if existing and not (can_retry and existing.status == DatasetReleaseStatus.FAILED):
                raise serializers.ValidationError(
                    {"version": serializer_message(self, "error.dataset_release_version_exists", dataset_name=dataset.name, version=version)}
                )
        return attrs

    def create(self, validated_data):
        train_id = validated_data.pop("train_file_id", None)
        val_id = validated_data.pop("val_file_id", None)
        test_id = validated_data.pop("test_file_id", None)
        if train_id and val_id and test_id:
            return self._create_from_files(validated_data, train_id, val_id, test_id)
        return self._create_uploaded(validated_data)

    def _create_uploaded(self, validated_data):
        return super().create(validated_data)

    @staticmethod
    def _retry(release, *, replace_file=False):
        release.status = DatasetReleaseStatus.PENDING
        release.file_size = 0
        release.metadata = {}
        fields = ["status", "file_size", "metadata"]
        if replace_file:
            fields.insert(0, "dataset_file")
        release.save(update_fields=fields)
        return release

    def _prepare_release(self, data, train, val, test):
        dataset = data.get("dataset")
        version = data.get("version")
        existing = self.Meta.model.objects.filter(dataset=dataset, version=version).first()
        if existing:
            if existing.status == DatasetReleaseStatus.FAILED:
                return self._retry(existing)
            raise serializers.ValidationError(
                serializer_message(self, "error.dataset_release_version_unavailable", dataset_name=dataset.name, version=version)
            )

        data.update(status=DatasetReleaseStatus.PENDING, file_size=0, metadata={})
        if not data.get("name"):
            data["name"] = self.default_name.format(dataset=dataset.name, version=version)
        if not data.get("description"):
            data["description"] = self.default_description.format(train=train.name, val=val.name, test=test.name)
        return self.Meta.model.objects.create(**data)

    def _create_from_files(self, validated_data, train_file_id, val_file_id, test_file_id):
        dataset = validated_data.get("dataset")
        try:
            # 按训练、验证、测试顺序检查三个文件都属于当前数据集。
            train = self.train_data_model.objects.get(id=train_file_id, dataset=dataset)
            val = self.train_data_model.objects.get(id=val_file_id, dataset=dataset)
            test = self.train_data_model.objects.get(id=test_file_id, dataset=dataset)
            release = self._prepare_release(validated_data, train, val, test)
            task = self._publish_task()
            try:
                result = task.delay(release.id, train_file_id, val_file_id, test_file_id)
                if self.include_task_id:
                    logger.info(
                        "event=mlops_release_queued release_id=%s dataset_id=%s task_id=%s",
                        release.id,
                        dataset.id,
                        safe_log_value(result.id),
                    )
            except Exception as error:
                self._log_failure(dataset, release, "enqueue", error)
                release.status = DatasetReleaseStatus.FAILED
                release.save(update_fields=["status"])
                raise serializers.ValidationError(serializer_message(self, "error.dataset_release_task_enqueue_failed")) from error

            if not self.include_task_id:
                logger.info("event=mlops_release_queued release_id=%s dataset_id=%s", release.id, dataset.id)
            return release
        except self.train_data_model.DoesNotExist as error:
            raise serializers.ValidationError(serializer_message(self, "error.dataset_release_training_data_not_found")) from error
        except serializers.ValidationError:
            raise
        except Exception as error:
            self._log_failure(dataset, None, "create", error)
            raise serializers.ValidationError(serializer_message(self, "error.dataset_release_create_failed")) from error

    @staticmethod
    def _log_failure(dataset, release, stage, error):
        logger.error(
            "event=mlops_release_failed dataset_id=%s release_id=%s failed_stage=%s error_type=%s",
            safe_log_value(getattr(dataset, "id", None)),
            safe_log_value(getattr(release, "id", None)),
            stage,
            type(error).__name__,
            exc_info=safe_exception_info(error),
        )


class BaseImageDatasetReleaseSerializer(BaseDatasetReleaseSerializer):
    """图像模型允许同一失败版本直接替换 ZIP，也可以用三个已有文件重试。"""

    default_name = "{dataset}_{version}"
    default_description = "从数据集文件自动发布: {train}, {val}, {test}"

    def validate_version(self, value):
        if not re.match(r"^v\d+\.\d+\.\d+$", value):
            raise serializers.ValidationError(serializer_message(self, "error.dataset_release_version_format_invalid"))
        return value

    def _versions(self, dataset, version):
        return self.Meta.model._default_manager.filter(dataset=dataset, version=version)

    def _validate_source(self, attrs, has_files):
        if not has_files and not attrs.get("dataset_file"):
            raise serializers.ValidationError({"dataset_file": serializer_message(self, "error.dataset_release_file_required")})
        return True

    def _create_uploaded(self, validated_data):
        existing = self._versions(validated_data.get("dataset"), validated_data.get("version")).first()
        if existing and existing.status == DatasetReleaseStatus.FAILED:
            existing.dataset_file = validated_data.get("dataset_file")
            return self._retry(existing, replace_file=True)
        return super()._create_uploaded(validated_data)
