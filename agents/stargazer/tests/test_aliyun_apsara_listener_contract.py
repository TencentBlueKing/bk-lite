import json
import logging
from pathlib import Path

import pytest

# isort: off
from plugins.inputs.aliyun import sdk_compat as _sdk_compat  # noqa: F401
from common.cmp.cloud_apis.resource_apis import cw_aliyun, cw_apsara
# isort: on


CONTRACTS = json.loads((Path(__file__).parent / "fixtures/aliyun_apsara_listener_contract.json").read_text())


class FakeRequest:
    def __init__(self, *args, **kwargs):
        self.creation = (args, kwargs)
        self.setup = []
        self.params = []

    def __getattr__(self, name):
        if name.startswith("set_"):
            return lambda value: self.setup.append((name, value))
        raise AttributeError(name)

    def add_query_param(self, name, value):
        self.params.append((name, value))

    def add_body_params(self, name, value):
        self.params.append((name, value))


class FakeClient:
    def __init__(self, payload):
        self.payload = payload
        self.requests = []
        self.sign_with_asapi = 0

    def do_action(self, request):
        self.requests.append(request)
        if isinstance(self.payload, Exception):
            raise self.payload
        return json.dumps(self.payload)

    def do_action_with_exception(self, request):
        return self.do_action(request)


def cloud(monkeypatch, driver, payload):
    if driver == "aliyun":
        monkeypatch.setattr(cw_aliyun, "CommonRequest", FakeRequest)
        instance = cw_aliyun.Aliyun.__new__(cw_aliyun.Aliyun)
    else:
        monkeypatch.setattr(cw_apsara, "AsapiRequest", FakeRequest)
        instance = cw_apsara.Apsara.__new__(cw_apsara.Apsara)
        instance.endpoint = "gateway"
    instance.RegionId = "cn-test"
    instance.client = FakeClient(payload)
    return instance


@pytest.mark.parametrize("key,contract", CONTRACTS.items())
def test_listener_request_fields_and_order(monkeypatch, key, contract):
    driver, method = key.split(".", 1)
    instance = cloud(monkeypatch, driver, {"RequestId": "request-1"})
    kwargs = {name: f"value-{index}" for index, name in enumerate(contract["params"])}
    kwargs["IgnoredField"] = "ignored"

    assert getattr(instance, method)(**kwargs) == {"result": True, "data": "request-1"}
    assert len(instance.client.requests) == 1
    request = instance.client.requests[0]
    expected = [(name, kwargs[name]) for name in contract["params"]]
    if driver == "aliyun":
        assert request.params == [("RegionId", "cn-test"), *expected]
        assert ("set_action_name", contract["action"]) in request.setup
        assert ("set_domain", "slb.cn-test.aliyuncs.com") in request.setup
    else:
        assert request.params == expected
        assert request.creation == (("slb",), {"version": "2014-05-15", "action_name": contract["action"], "asapi_gateway": "gateway"})
        assert ("set_method", "POST") in request.setup
        assert instance.client.sign_with_asapi == 1

    for missing in contract["required"]:
        denied = cloud(monkeypatch, driver, {"RequestId": "should-not-send"})
        incomplete = {name: value for name, value in kwargs.items() if name != missing}
        assert getattr(denied, method)(**incomplete) == {"result": False, "message": f"need param {missing}"}
        assert denied.client.requests == []


@pytest.mark.parametrize("key", CONTRACTS)
def test_listener_result_and_error_contract(monkeypatch, key, caplog):
    driver, method = key.split(".", 1)
    kwargs = {name: name for name in CONTRACTS[key]["required"]}

    failed_sdk = cloud(monkeypatch, driver, RuntimeError("sdk-failed"))
    logger = logging.getLogger(f"test.{driver}.listener")
    monkeypatch.setattr(cw_aliyun if driver == "aliyun" else cw_apsara, "logger", logger)
    with caplog.at_level(logging.ERROR, logger=logger.name):
        assert getattr(failed_sdk, method)(**kwargs, Description="sensitive-sentinel") == {"result": False, "message": "sdk-failed"}
    (record,) = [entry for entry in caplog.records if entry.name == logger.name]
    expected_log = method.replace("_", " ") + " failed"
    if key == "apsara.create_load_balancer_http_listen":
        expected_log = "create load balancer udp listen failed"
    assert record.msg == record.getMessage() == expected_log
    assert record.args == ()
    assert record.exc_info[1] is failed_sdk.client.payload
    assert "sensitive-sentinel" not in caplog.text

    no_id = cloud(monkeypatch, driver, {})
    assert getattr(no_id, method)(**kwargs) == {"result": False, "message": "'RequestId'"}

    if driver == "aliyun":
        with_message = cloud(monkeypatch, driver, {"RequestId": "request-1", "Message": "cloud-error"})
        expected = {"result": False, "message": "cloud-error"} if method.startswith("create_") else {"result": True, "data": "request-1"}
        assert getattr(with_message, method)(**kwargs) == expected
    else:
        with_message = cloud(monkeypatch, driver, {"RequestId": "request-1", "Message": "not-an-asapi-error"})
        assert getattr(with_message, method)(**kwargs) == {"result": True, "data": "request-1"}
        asapi_error = cloud(monkeypatch, driver, {"asapiErrorCode": "400", "asapiErrorMessage": "asapi-failed"})
        assert getattr(asapi_error, method)(**kwargs) == {"result": False, "message": "asapi-failed"}


@pytest.mark.parametrize("driver", ["aliyun", "apsara"])
def test_listener_helpers_do_not_expand_dynamic_dispatch(monkeypatch, driver):
    instance = cloud(monkeypatch, driver, {"RequestId": "should-not-send"})
    for name in ("_submit_listener", "_listener_specs", "_execute_listener_spec", "_send_listener_request"):
        instance.name = name
        assert instance() == {"result": True, "data": []}
    assert instance.client.requests == []


@pytest.mark.parametrize("driver", ["aliyun", "apsara"])
def test_egress_rule_uses_provider_owner_fields_and_ignores_unknown_keys(monkeypatch, driver):
    instance = cloud(monkeypatch, driver, {"RequestId": "r"})
    if driver == "aliyun":
        monkeypatch.setattr(cw_aliyun.AuthorizeSecurityGroupEgressRequest, "AuthorizeSecurityGroupEgressRequest", FakeRequest)

    result = instance.authorize_security_group_egress(
        IpProtocol="tcp", SecurityGroupId="group", PortRange="1/1", DestCidrIp="192.0.2.1/32",
        Policy="drop", SourceGroupOwnerId="source", DestGroupOwnerId="dest", IgnoredField="unused",
    )
    assert result == {"result": True}
    request, = instance.client.requests
    if driver == "aliyun":
        assert request.setup == [
            ("set_IpProtocol", "tcp"), ("set_SecurityGroupId", "group"), ("set_PortRange", "1/1"),
            ("set_DestCidrIp", "192.0.2.1/32"), ("set_Policy", "drop"), ("set_DestGroupOwnerId", "dest"),
            ("set_DestCidrIp", "192.0.2.1/32"), ("set_Policy", "drop"),
            ("set_accept_format", "json"),
        ]
    else:
        assert request.params == [
            ("IpProtocol", "tcp"), ("SecurityGroupId", "group"), ("PortRange", "1/1"),
            ("SourceGroupOwnerId", "source"), ("DestCidrIp", "192.0.2.1/32"), ("Policy", "drop"),
        ]
