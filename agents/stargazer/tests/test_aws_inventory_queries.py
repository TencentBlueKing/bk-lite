from unittest.mock import Mock

import pytest

from common.cmp.cloud_apis.resource_apis import cw_amazonaws as aws


@pytest.fixture
def driver(monkeypatch):
    client = aws.AmazonAws.__new__(aws.AmazonAws)
    client.version = "2016-11-15"
    client.region_id = "test"
    client.access_key = client.secret_key = None
    monkeypatch.setattr(aws, "request_get_list", Mock(return_value=[]))
    return client


def test_vm_query_preserves_explicit_ids_pagination_and_format(driver):
    result = driver.list_vms(["vm-a", "vm-b"], next_token="cursor", _format=False, InstanceId="ignored", Version="custom")

    assert result == {"result": True, "data": []}
    args, options = aws.request_get_list.call_args
    assert args == ("ec2", "DescribeInstances", "reservationSet", "cursor")
    assert options["_format"] is False
    assert options["action_dict"] == {"Version": "custom", "InstanceId": {1: "vm-a", 2: "vm-b"}}


@pytest.mark.parametrize("method", ["list_images", "list_snapshots"])
def test_owner_default_is_scoped_to_snapshots_and_images(driver, method):
    getattr(driver, method)()
    assert aws.request_get_list.call_args.kwargs["action_dict"]["Owner.1"] == "self"
    getattr(driver, method)(**{"Owner.1": "other"})
    assert aws.request_get_list.call_args.kwargs["action_dict"]["Owner.1"] == "other"


def test_security_group_filter_keeps_existing_single_nested_list(driver):
    driver.list_security_group_rules(["rule-a", "rule-b"])
    assert aws.request_get_list.call_args.kwargs["action_dict"]["SecurityGroupRuleId"] == {1: ["rule-a", "rule-b"]}
    driver.list_security_group_rules("rule-a")
    assert "SecurityGroupRuleId" not in aws.request_get_list.call_args.kwargs["action_dict"]


def test_rds_attaches_certificates_without_reusing_the_page_cursor(driver):
    cert = {"CertificateIdentifier": "ca"}
    aws.request_get_list.side_effect = [[{"CACertificateIdentifier": "ca"}], [cert]]
    result = driver.list_rds(next_token="cursor")
    query, certificates = aws.request_get_list.call_args_list

    assert result["data"][0]["Certificate"] == cert
    assert query.args == ("rds", "DescribeDBInstances", "DBInstances", "cursor")
    assert certificates.args == ("rds", "DescribeCertificates", "Certificates", None)
    assert certificates.kwargs["_format"] is False
