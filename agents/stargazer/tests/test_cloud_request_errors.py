import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

# isort: off
from plugins.inputs.aliyun import sdk_compat as _sdk_compat  # noqa: F401
from common.cmp.cloud_apis.resource_apis import (
    cw_aliyun,
    cw_apsara,
    cw_qcloud,
    cw_tce,
    request_errors,
)
# isort: on


@pytest.fixture
def failure_log(monkeypatch, caplog):
    target = logging.getLogger("test.stargazer.cloud_request")
    monkeypatch.setattr(request_errors, "logger", target)
    caplog.set_level(logging.ERROR, logger=target.name)

    def check(operation, error):
        (record,) = [item for item in caplog.records if item.name == target.name]
        assert (
            record.msg
            == "event=cloud_request_failed operation=%s failed_stage=request error_type=%s"
        )
        assert record.args == (operation, type(error).__name__)
        assert record.exc_info[2] is error.__traceback__
        rendered = logging.Formatter().format(record)
        assert rendered.startswith(
            f"event=cloud_request_failed operation={operation} failed_stage=request error_type={type(error).__name__}\n"
        )
        assert rendered.count("Traceback (most recent call last)") == 1
        assert "sentinel" not in rendered

    return check


@pytest.mark.parametrize("provider", [cw_aliyun.Aliyun, cw_apsara.Apsara])
@pytest.mark.parametrize(
    "message", ["SDK.HttpError: sentinel-response", "sentinel-response"]
)
def test_security_group_translates_only_http_errors(provider, message, failure_log):
    error = RuntimeError(message)
    cloud = SimpleNamespace(
        _get_ecs_request=Mock(), _get_result=Mock(side_effect=error)
    )
    result = provider.instance_security_group_action(cloud, InstanceId="sentinel-id")
    expected = (
        "连接云服务器失败，请稍后再试！"
        if message.startswith("SDK.HttpError")
        else message
    )
    assert result == {"result": False, "message": expected}
    cloud._get_result.assert_called_once()
    failure_log(f"{provider.__name__}.instance_security_group_action", error)


def test_tag_request_keeps_sdk_error_and_rejects_positional_arguments(failure_log):
    error = RuntimeError("SDK.HttpError: sentinel-response")
    client = Mock()
    cloud = SimpleNamespace(tag_client=client)
    method = cw_qcloud.Qcloud.add_resource_tag
    with pytest.raises(TypeError):
        method(cloud, "invalid")
    client.AddResourceTag.assert_not_called()
    params = {"TagKey": "tag", "TagValue": "sentinel-secret", "Resource": "resource"}
    assert method(cloud, **params) == {"result": True}
    request = client.AddResourceTag.call_args.args[0]
    assert (request.TagKey, request.TagValue, request.Resource) == (
        "tag",
        "sentinel-secret",
        "resource",
    )
    client.AddResourceTag.side_effect = error
    assert method(cloud, **params) == {"result": False, "message": str(error)}
    failure_log("Qcloud.add_resource_tag", error)


def test_tce_status_and_failure_preserve_sdk_message(failure_log):
    cloud = SimpleNamespace(handle_call_request=Mock())
    method = cw_tce.TCE.delete_file_system
    assert method(cloud, "fs-1") == {"result": True}
    cloud.handle_call_request.assert_called_once_with(
        cw_tce.ComponentCategory.CFS,
        cw_tce.CFSActionCategory.DeleteCfsFileSystem,
        {"FileSystemId": "fs-1"},
    )
    error = cw_tce.TceCloudSDKException(
        message="sentinel-payload", requestId="sentinel-request"
    )
    cloud.handle_call_request.side_effect = error
    assert method(cloud, "sentinel-input") == {
        "result": False,
        "message": error.message,
    }
    failure_log(cw_tce.CFSActionCategory.DeleteCfsFileSystem, error)


def test_tce_only_handles_sdk_failures_during_dispatch():
    cloud = SimpleNamespace(handle_call_request=Mock())
    method = cw_tce.TCE.create_subnet
    assert method(cloud) == {"result": False, "message": "VPC不能为空"}
    cloud.handle_call_request.assert_not_called()
    params = {
        "VpcId": "vpc",
        "SubnetName": "name",
        "CidrBlock": "10.0.0.0/24",
        "Zone": "zone",
    }
    cloud.handle_call_request.return_value = SimpleNamespace(
        Subnet=SimpleNamespace(SubnetId="id")
    )
    assert method(cloud, **params) == {"result": True, "data": "id"}
    cloud.handle_call_request.assert_called_once_with(
        cw_tce.ComponentCategory.VPC, cw_tce.VPCActionCategory.CreateSubnet, params
    )
    error = cw_tce.TceCloudSDKException(message="projection failed")

    class Response:
        @property
        def Subnet(self):
            raise error

    cloud.handle_call_request.return_value = Response()
    with pytest.raises(cw_tce.TceCloudSDKException) as caught:
        method(cloud, **params)
    assert caught.value is error
    unexpected = TypeError("bad params")
    cloud.handle_call_request.side_effect = unexpected
    with pytest.raises(TypeError) as caught:
        method(cloud, **params)
    assert caught.value is unexpected
