import io
from typing import Any, Dict, Optional

import yaml
from langchain_core.runnables import RunnableConfig

from apps.opspilot.metis.llm.tools.common.credentials import NormalizedCredentials
from apps.opspilot.metis.llm.tools.common.instances import Instance, InstanceCredentialAdapter, normalize_text

KUBERNETES_INSTANCE_FIELDS = (
    "id",
    "name",
    "kubeconfig_data",
)


def normalize_kubernetes_instance(
    instance: Dict[str, Any],
    fallback_name: str = "Kubernetes - 1",
    fallback_id: str = "k8s-1",
) -> Dict[str, Any]:
    normalized = {key: instance.get(key) for key in KUBERNETES_INSTANCE_FIELDS}
    normalized["id"] = normalize_text(normalized.get("id")) or fallback_id
    normalized["name"] = normalize_text(normalized.get("name")) or fallback_name
    normalized["kubeconfig_data"] = normalize_text(normalized.get("kubeconfig_data"))
    return normalized


def parse_kubernetes_instances(raw_instances: Any) -> list[Dict[str, Any]]:
    return _kubernetes_adapter.parse(raw_instances)


def get_kubernetes_instances_from_configurable(
    configurable: Dict[str, Any],
) -> list[Dict[str, Any]]:
    instances = parse_kubernetes_instances(configurable.get("kubernetes_instances"))
    return instances


def resolve_kubernetes_instance(
    instances: list[Dict[str, Any]],
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
) -> Dict[str, Any]:
    if not instances:
        raise ValueError("No Kubernetes instances configured")

    if instance_id:
        for instance in instances:
            if instance.get("id") == instance_id:
                return instance
        raise ValueError(f"Kubernetes instance not found: {instance_id}")

    if instance_name:
        # First try matching by display name
        for instance in instances:
            if instance.get("name") == instance_name:
                return instance
        # Fallback: match by kubeconfig context name or cluster name
        for instance in instances:
            kubeconfig_data = instance.get("kubeconfig_data", "")
            if not kubeconfig_data:
                continue
            try:
                kubeconfig = yaml.safe_load(kubeconfig_data)
                if not isinstance(kubeconfig, dict):
                    continue
                # Check context names
                for ctx in kubeconfig.get("contexts", []):
                    if ctx.get("name") == instance_name:
                        return instance
                    # Also check cluster name within context
                    ctx_info = ctx.get("context", {})
                    if ctx_info.get("cluster") == instance_name:
                        return instance
                # Check cluster entries
                for cluster in kubeconfig.get("clusters", []):
                    if cluster.get("name") == instance_name:
                        return instance
            except Exception:
                continue
        raise ValueError(f"Kubernetes instance not found: {instance_name}")

    return instances[0]


def _build_legacy_kubernetes_config(
    configurable: Dict[str, Any],
) -> Dict[str, Any]:
    return {
        "kubeconfig_data": configurable.get("kubeconfig_data", ""),
    }


def build_kubernetes_config_from_instance(
    instance: Dict[str, Any],
) -> Dict[str, Any]:
    normalized = normalize_kubernetes_instance(instance)
    return {
        "kubeconfig_data": normalized.get("kubeconfig_data") or "",
    }


KUBERNETES_FLAT_FIELDS = ["kubeconfig_data"]


class KubernetesCredentialAdapter(InstanceCredentialAdapter):
    key = "k8s"
    label = "Kubernetes"
    normalize = staticmethod(normalize_kubernetes_instance)
    flat_fields = KUBERNETES_FLAT_FIELDS

    def build_from_flat_config(
        self,
        configurable: Dict[str, Any],
    ) -> Dict[str, Any]:
        return _build_legacy_kubernetes_config(configurable)

    def build_from_credential_item(
        self,
        item: Dict[str, Any],
    ) -> Dict[str, Any]:
        return build_kubernetes_config_from_instance(item)

    def validate(self, config: Dict[str, Any]) -> None:
        pass  # kubeconfig_data is optional; falls back to ~/.kube/config

    def configured(self, data: Instance) -> tuple[list[Instance], str]:
        return get_kubernetes_instances_from_configurable(data), ""

    def resolve(self, rows: list[Instance], default_id: str, name: str | None = None, instance_id: str | None = None) -> Instance:
        return resolve_kubernetes_instance(rows, name, instance_id)


_kubernetes_adapter = KubernetesCredentialAdapter()


def build_kubernetes_normalized_from_runnable(
    config: Optional[RunnableConfig],
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
) -> NormalizedCredentials:
    return _kubernetes_adapter.from_runnable(config, instance_name, instance_id)


def test_kubernetes_instance(instance: Dict[str, Any]) -> bool:
    from kubernetes import client
    from kubernetes import config as kube_config

    from apps.opspilot.metis.llm.tools.kubernetes.utils import _preprocess_kubeconfig, validate_kubeconfig_api_servers

    normalized = normalize_kubernetes_instance(instance)
    kubeconfig_data = normalized.get("kubeconfig_data", "")

    if kubeconfig_data:
        if isinstance(kubeconfig_data, str):
            kubeconfig_data = kubeconfig_data.replace("\\n", "\n")
        validate_kubeconfig_api_servers(kubeconfig_data)
        kubeconfig_data = _preprocess_kubeconfig(kubeconfig_data)
        kubeconfig_io = io.StringIO(kubeconfig_data)
        kube_config.load_kube_config(config_file=kubeconfig_io)
    else:
        try:
            kube_config.load_kube_config()
        except Exception:
            kube_config.load_incluster_config()

    v1 = client.CoreV1Api()
    v1.list_namespace()
    return True


def get_kubernetes_instances_prompt(configurable: Dict[str, Any]) -> str:
    instances = get_kubernetes_instances_from_configurable(configurable)
    if not instances:
        return ""

    available_instances = ", ".join(instance["name"] for instance in instances if instance.get("name"))
    return (
        f"已配置 {len(instances)} 个 Kubernetes 实例，"
        f"可用实例: {available_instances}。"
        "当用户明确指定某个实例名称或 ID 时，只对该实例执行。"
        "当用户未指定实例时，必须先让用户选择一个目标实例，再在工具调用中传入 instance_name 或 instance_id 参数。"
        "用户说所有工作负载或全部工作负载时，只表示工作负载范围，不表示全部实例。"
    )
