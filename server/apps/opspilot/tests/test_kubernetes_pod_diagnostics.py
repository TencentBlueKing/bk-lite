"""只读 Pod 诊断的 SDK 调用与错误返回契约。"""

import json
from unittest.mock import MagicMock, call, patch

import pytest
from kubernetes.client import ApiException

from apps.opspilot.metis.llm.tools.kubernetes import diagnostics


@pytest.mark.parametrize(
    ("scan", "error_message", "namespace"),
    [
        (lambda: diagnostics.get_failed_kubernetes_pods.func(config={}), "获取失败Pod列表失败", None),
        (lambda: diagnostics.get_not_ready_kubernetes_pods.func(namespace="team", config={}), "获取未就绪Pod列表失败", "team"),
        (lambda: diagnostics.get_pending_kubernetes_pods.func(config={}), "获取Pending Pod列表失败", None),
        (lambda: diagnostics.get_high_restart_kubernetes_pods.func(config={}), "获取高重启Pod列表失败", None),
        (lambda: diagnostics.get_recently_restarted_kubernetes_pods.func(namespace="team", config={}), "获取最近重启Pod列表失败", "team"),
    ],
)
def test_pod_scan_preserves_sdk_order_and_error_shape(scan, error_message, namespace):
    api_error = ApiException(status=403, reason="Forbidden")
    sdk_calls = MagicMock()
    core = MagicMock()
    sdk_calls.attach_mock(core, "core")
    method = "list_namespaced_pod" if namespace else "list_pod_for_all_namespaces"
    getattr(core, method).side_effect = api_error

    with patch.object(diagnostics, "prepare_context") as prepare, patch.object(diagnostics.client, "CoreV1Api", return_value=core) as core_api:
        sdk_calls.attach_mock(prepare, "prepare_context")
        sdk_calls.attach_mock(core_api, "core_api")
        result = json.loads(scan())

    assert result == {"error": f"{error_message}: {api_error}"}
    expected_call = call.core.list_namespaced_pod("team") if namespace else call.core.list_pod_for_all_namespaces()
    assert sdk_calls.mock_calls == [call.prepare_context({}), call.core_api(), expected_call]
