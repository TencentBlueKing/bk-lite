import logging
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

# 先由采集器加载旧版 SDK 的 Python 3.12 兼容模块。
# isort: off
from plugins.inputs.aliyun import aliyun_info as collector
from common.cmp.cloud_apis.resource_apis import cw_aliyun as cloud
# isort: on


def driver(module):
    obj = module.Aliyun.__new__(module.Aliyun)
    obj.custom_endpoint = "offline.invalid"
    obj.RegionId = "region-1"
    obj.collection_task_id = "task-1"
    return obj


@pytest.mark.parametrize("module", [collector, cloud])
def test_domain_query_failure_keeps_original_exception_and_logging_context(
    module, monkeypatch, caplog
):
    obj = driver(module)
    error = RuntimeError("offline")
    fetch = Mock(side_effect=error)
    obj.dns_client = SimpleNamespace(describe_domain_records_with_options=fetch)
    test_logger = logging.getLogger(f"test.aliyun.queries.{module.__name__}")
    monkeypatch.setattr(module, "logger", test_logger)

    with (
        caplog.at_level(logging.ERROR, logger=test_logger.name),
        pytest.raises(RuntimeError) as caught,
    ):
        obj.get_domain_parsing("sensitive-domain.invalid")
    assert caught.value is error
    request, _ = fetch.call_args.args
    assert (request.domain_name, request.page_number, request.page_size) == (
        "sensitive-domain.invalid",
        1,
        50,
    )
    (record,) = [entry for entry in caplog.records if entry.name == test_logger.name]
    assert record.exc_info[1] is error
    if module is collector:
        assert (
            record.msg
            == "event=aliyun_get_domain_parsing_failed host=%s region=%s task_id=%s error_type=%s"
        )
        assert record.args == ("offline.invalid", "region-1", "task-1", "RuntimeError")
        assert (
            record.getMessage()
            == "event=aliyun_get_domain_parsing_failed host=offline.invalid region=region-1 task_id=task-1 error_type=RuntimeError"
        )
    else:
        assert record.msg == record.getMessage() == "get_domain_parsing error"
        assert record.args == ()
    assert "sensitive-domain.invalid" not in caplog.text


@pytest.mark.parametrize("module", [collector, cloud])
def test_vm_request_preserves_parameter_order_and_instance_binding(module):
    obj = driver(module)
    request = Mock()
    assert obj._set_vm_info_params.__self__ is module.Aliyun
    assert (
        obj._set_vm_info_params(
            request=request, VSwitchId="switch", VpcId="vpc", PageNumber=3
        )
        is request
    )
    assert request.mock_calls == [
        call.set_VpcId("vpc"),
        call.set_VSwitchId("switch"),
        call.set_VSwitchId("switch"),
        call.set_PageNumber(3),
        call.set_accept_format("json"),
    ]


@pytest.mark.parametrize("module", [collector, cloud])
def test_query_dispatch_keeps_sdk_paging_and_ignores_unrelated_options(
    module, monkeypatch
):
    from Tea.core import TeaCore

    obj = driver(module)
    obj.name = "get_domain_parsing"
    pages = []

    def fetch(request, _runtime):
        pages.append((request.domain_name, request.page_number))
        records = [{"value": "www"}] if len(pages) == 1 else []
        return SimpleNamespace(body={"DomainRecords": {"Record": records}})

    obj.dns_client = SimpleNamespace(describe_domain_records_with_options=fetch)
    monkeypatch.setattr(TeaCore, "to_map", lambda body: body)
    assert obj("example.invalid", client=1, on_error=2) == [{"value": "www"}]
    assert pages == [("example.invalid", 1), ("example.invalid", 2)]
