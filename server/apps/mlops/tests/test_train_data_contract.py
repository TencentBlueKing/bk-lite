"""训练数据详情读取失败的响应、日志与时间戳回退。"""

import logging

import pandas as pd
import pytest

from apps.mlops.serializers import train_data
from apps.mlops.tests._issue_4248_inline_helpers import CSV_SERIALIZER_CASES, SERIALIZER_CASES, _install_file_reader, _instances, _request

pytestmark = [pytest.mark.integration, pytest.mark.django_db]


@pytest.mark.parametrize(("suffix", "basename", "seed"), SERIALIZER_CASES)
def test_storage_failure_returns_original_detail_with_one_safe_traceback(monkeypatch, mlops_user, suffix, basename, seed):
    serializer_class, instances = _instances(suffix, basename, 1)
    error = RuntimeError("PRIVATE_STORAGE_SENTINEL")

    def fail_read(_content):
        raise error

    reads = _install_file_reader(monkeypatch, instances, seed, stream_factory=fail_read)
    serializer = serializer_class(instances[0], context={"request": _request(mlops_user)})
    records = []
    monkeypatch.setattr(train_data.logger, "handle", records.append)
    data = serializer.data

    assert reads == [instances[0].train_data.name]
    assert data["train_data"] == []
    assert str(error) in data["error"]
    assert "metadata" not in data
    (record,) = records
    assert record.levelno == logging.ERROR
    assert record.msg == "event=mlops_train_data_read_failed train_data_id=%s failed_stage=read_inline error_type=%s"
    assert record.args == (1, "RuntimeError")
    assert record.getMessage() == "event=mlops_train_data_read_failed train_data_id=1 failed_stage=read_inline error_type=RuntimeError"
    assert record.exc_info[2] is error.__traceback__ is not None
    assert record.exc_info[1] is not error
    rendered = logging.Formatter().format(record)
    assert "fail_read" in rendered
    assert "PRIVATE_STORAGE_SENTINEL" not in rendered


@pytest.mark.parametrize(("suffix", "basename"), CSV_SERIALIZER_CASES)
def test_unparseable_timestamp_preserves_value_without_logging_data(monkeypatch, mlops_user, suffix, basename):
    serializer_class, instances = _instances(suffix, basename, 1)
    _install_file_reader(monkeypatch, instances, b"timestamp,value\nPRIVATE_RAW_SENTINEL,1\n")

    def fail_parse(_values):
        raise ValueError("PRIVATE_PARSE_SENTINEL")

    monkeypatch.setattr(pd, "to_datetime", fail_parse)
    serializer = serializer_class(instances[0], context={"request": _request(mlops_user)})
    records = []
    monkeypatch.setattr(train_data.logger, "handle", records.append)
    assert serializer.data["train_data"] == [{"timestamp": "PRIVATE_RAW_SENTINEL", "value": 1, "index": 0}]

    if suffix == "classification":
        assert not records
        return
    (record,) = records
    assert record.levelno == logging.WARNING
    assert record.msg == "event=mlops_timestamp_parse_skipped train_data_id=%s failed_stage=parse_timestamp error_type=%s"
    assert record.args == (1, "ValueError")
    assert record.exc_info is None
    assert (
        logging.Formatter().format(record) == "event=mlops_timestamp_parse_skipped train_data_id=1 failed_stage=parse_timestamp error_type=ValueError"
    )
