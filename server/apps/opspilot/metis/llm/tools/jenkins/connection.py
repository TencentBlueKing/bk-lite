from typing import Any, Dict, Optional

import jenkins
from langchain_core.runnables import RunnableConfig

from apps.opspilot.metis.llm.tools.common.credentials import CredentialValidationError, NormalizedCredentials
from apps.opspilot.metis.llm.tools.common.instances import InstanceCredentialAdapter, normalize_text

JENKINS_INSTANCE_FIELDS = (
    "id",
    "name",
    "jenkins_url",
    "jenkins_username",
    "jenkins_password",
)


def normalize_jenkins_instance(
    instance: Dict[str, Any],
    fallback_name: str = "Jenkins - 1",
    fallback_id: str = "jenkins-1",
) -> Dict[str, Any]:
    normalized = {key: instance.get(key) for key in JENKINS_INSTANCE_FIELDS}
    normalized["id"] = normalize_text(normalized.get("id")) or fallback_id
    normalized["name"] = normalize_text(normalized.get("name")) or fallback_name
    normalized["jenkins_url"] = normalize_text(normalized.get("jenkins_url"))
    normalized["jenkins_username"] = normalize_text(normalized.get("jenkins_username"))
    normalized["jenkins_password"] = normalize_text(normalized.get("jenkins_password"))
    return normalized


def parse_jenkins_instances(raw_instances: Any) -> list[Dict[str, Any]]:
    return _jenkins_adapter.parse(raw_instances)


def get_jenkins_instances_from_configurable(
    configurable: Dict[str, Any],
) -> tuple[list[Dict[str, Any]], str]:
    return _jenkins_adapter.configured(configurable)


def resolve_jenkins_instance(
    instances: list[Dict[str, Any]],
    default_instance_id: str = "",
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
) -> Dict[str, Any]:
    return _jenkins_adapter.resolve(instances, default_instance_id, instance_name, instance_id)


def _build_legacy_jenkins_config(
    configurable: Dict[str, Any],
) -> Dict[str, Any]:
    return {
        "jenkins_url": configurable.get("jenkins_url", ""),
        "jenkins_username": configurable.get("jenkins_username", ""),
        "jenkins_password": configurable.get("jenkins_password", ""),
    }


def build_jenkins_config_from_instance(
    instance: Dict[str, Any],
) -> Dict[str, Any]:
    normalized = normalize_jenkins_instance(instance)
    return {
        "jenkins_url": normalized.get("jenkins_url") or "",
        "jenkins_username": normalized.get("jenkins_username") or "",
        "jenkins_password": normalized.get("jenkins_password") or "",
    }


JENKINS_FLAT_FIELDS = ["jenkins_url", "jenkins_username", "jenkins_password"]


class JenkinsCredentialAdapter(InstanceCredentialAdapter):
    key = "jenkins"
    label = "Jenkins"
    normalize = staticmethod(normalize_jenkins_instance)
    flat_fields = JENKINS_FLAT_FIELDS
    reject_legacy_selection = True

    def build_from_flat_config(self, configurable: Dict[str, Any]) -> Dict[str, Any]:
        return _build_legacy_jenkins_config(configurable)

    def build_from_credential_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        return build_jenkins_config_from_instance(item)

    def validate(self, config: Dict[str, Any]) -> None:
        if not config.get("jenkins_url"):
            raise CredentialValidationError("Jenkins URL is required")


_jenkins_adapter = JenkinsCredentialAdapter()


def build_jenkins_normalized_from_runnable(
    config: Optional[RunnableConfig], instance_name: Optional[str] = None, instance_id: Optional[str] = None
) -> NormalizedCredentials:
    return _jenkins_adapter.from_runnable(config, instance_name, instance_id)


def test_jenkins_instance(instance: Dict[str, Any]) -> bool:
    normalized = normalize_jenkins_instance(instance)
    if not normalized.get("jenkins_url"):
        raise ValueError("Jenkins URL is required")
    cfg = build_jenkins_config_from_instance(normalized)
    client = jenkins.Jenkins(
        cfg["jenkins_url"],
        username=cfg["jenkins_username"],
        password=cfg["jenkins_password"],
    )
    client.get_jobs()
    return True


def get_jenkins_instances_prompt(configurable: Dict[str, Any]) -> str:
    return _jenkins_adapter.prompt(configurable)
