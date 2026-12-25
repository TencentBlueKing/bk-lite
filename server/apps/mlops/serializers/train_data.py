"""按请求选择训练数据和元数据，内联内容继续使用原有列表与文件资源限制。"""

from rest_framework import serializers

from apps.core.logger import mlops_logger as logger
from apps.core.logger import safe_exception_info
from apps.mlops.serializers.scope import DatasetChildSerializer
from apps.mlops.serializers.train_data_inline import (
    InlineTrainDataLimitExceeded,
    consume_inline_records,
    inline_csv_read_options,
    open_inline_train_data,
)
from apps.mlops.utils.i18n import serializer_message


class BaseTrainDataSerializer(DatasetChildSerializer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        params = request.query_params if request else {}
        self.include_train_data = params.get("include_train_data", "false").lower() == "true"
        self.include_metadata = params.get("include_metadata", "false").lower() == "true"

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not self.include_train_data:
            data.pop("train_data", None)
        if not self.include_metadata:
            data.pop("metadata", None)
        return data


class InlineTrainDataSerializer(BaseTrainDataSerializer):
    """CSV 和日志可展开为记录。图像文件沿用普通文件字段的表示。"""

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if self.include_train_data and instance.train_data:
            try:
                data["train_data"] = self._read_records(instance)
            except InlineTrainDataLimitExceeded:
                raise
            except Exception as error:
                logger.error(
                    "event=mlops_train_data_read_failed train_data_id=%s failed_stage=read_inline error_type=%s",
                    instance.id,
                    type(error).__name__,
                    exc_info=safe_exception_info(error),
                )
                data["train_data"] = []
                data["error"] = self._read_error(error)
        if self.include_metadata and instance.metadata:
            data["metadata"] = instance.metadata
        return data


class CsvTrainDataSerializer(InlineTrainDataSerializer):
    def validate_train_data(self, value):
        import pandas as pd

        try:
            frame = pd.read_csv(value)
            missing = set(self.required_columns) - set(frame.columns)
            if missing:
                raise serializers.ValidationError(
                    serializer_message(self, "error.training_data_required_columns_missing", columns=", ".join(missing))
                )
            for column in self.non_null_columns:
                if frame[column].isnull().any():
                    raise serializers.ValidationError(serializer_message(self, "error.training_data_column_contains_null", column=column))
            value.seek(0)
            return value
        except pd.errors.ParserError as error:
            raise serializers.ValidationError(serializer_message(self, "error.training_data_csv_invalid", detail=str(error))) from error

    def _read_records(self, instance):
        import pandas as pd

        stream = open_inline_train_data(instance.train_data, self)
        options, cells = inline_csv_read_options(self, stream)
        frame = pd.read_csv(stream, **options)
        consume_inline_records(self, len(frame), csv_columns=len(frame.columns), csv_cells=cells)
        if "timestamp" in self.required_columns and "timestamp" in frame.columns:
            try:
                frame["timestamp"] = pd.to_datetime(frame["timestamp"])
                frame["timestamp"] = (frame["timestamp"].astype("int64") / 1_000_000_000.0).astype("int64")
            except Exception as error:
                logger.warning(
                    "event=mlops_timestamp_parse_skipped train_data_id=%s failed_stage=parse_timestamp error_type=%s",
                    instance.id,
                    type(error).__name__,
                )
        rows = frame.to_dict("records")
        for index, row in enumerate(rows):
            row["index"] = index
        return rows

    def _read_error(self, error):
        return serializer_message(self, "error.training_data_read_failed", detail=str(error))
