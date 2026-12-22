from unittest.mock import Mock

import pytest

from common.cmp.cloud_apis.resource_apis import cw_fusioncompute as fusion


@pytest.mark.parametrize(("method", "key"), [("list_clusters", "clusters"), ("list_datastores", "datastores"), ("list_dv_swtich", "dvSwitchs")])
def test_pool_queries_keep_envelope_and_http_errors(monkeypatch, method, key):
    driver = fusion.FusionComputeNew(None, method, host="offline.invalid", domain_id="pool")
    response = Mock(status_code=200)
    response.json.return_value = {key: [{"id": "sample"}]}
    get = Mock(return_value=response)
    monkeypatch.setattr(fusion.requests, "get", get)

    assert driver() == {"result": True, "data": [{"id": "sample"}]}
    assert get.call_args.kwargs["url"].endswith("?cloud_infra_id=pool")
    assert get.call_args.kwargs["verify"] == fusion.VERIFY_SSL
    response.status_code = 403
    response.json.return_value = {"error": "denied"}
    assert driver() == {"result": False, "message": {"error": "denied"}}


def test_legacy_statistics_keeps_scope_and_text_errors(monkeypatch):
    driver = fusion.FusionComputeTest(None, "get_host_statistics", basic_url="https://offline.invalid")
    response = Mock(status_code=403, text="denied")
    get = Mock(return_value=response)
    monkeypatch.setattr(fusion.requests, "get", get)

    assert driver("urn:sites:1", scope="cluster") == {"result": False, "message": "denied"}
    assert get.call_args.kwargs["params"] == {"scope": "cluster"}
    response.json.assert_not_called()


def test_legacy_monitor_appends_repeated_samples_and_skips_unknown_metrics(monkeypatch):
    driver = fusion.FusionComputeTest(None, "get_monitor_data", basic_url="https://offline.invalid")
    driver._FusionComputeTest__get_sites = lambda: [{"id": "urn:sites:1"}]
    sample = {"metricId": "cpu_usage", "metricValue": [{"time": 1, "value": "1.246"}]}
    response = Mock(status_code=200)
    response.json.return_value = {"items": [sample, {"metricId": "unknown"}, sample]}
    monkeypatch.setattr(fusion.requests, "post", Mock(return_value=response))

    result = driver(resourceId="vm", StartTime="2026-01-01 00:00:00", EndTime="2026-01-01 01:00:00")
    assert result == {"result": True, "vm": {"cpu_data": [[1, 1.25], [1, 1.25]], "memory_data": [], "disk_data": []}}
