"""监控、CMDB 和日志使用的 webhookd 采集配置渲染接口。"""

import requests

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.utils.webhook_tls import get_webhook_tls_verify


def request_kubernetes_yaml(api_url: str, payload: dict, *, timeout: int) -> str:
    try:
        response = requests.post(
            api_url,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=timeout,
            verify=get_webhook_tls_verify(),
        )
        if response.status_code != 200:
            raise BaseAppException(f"Infra API returned status {response.status_code}: {response.text}")

        yaml_content = response.json().get("yaml")
        if not yaml_content:
            raise BaseAppException("Invalid response from infra API: missing 'yaml' field")
        return yaml_content
    except requests.Timeout as exc:
        raise BaseAppException(f"Infra API request timeout: {exc}")
    except requests.RequestException as exc:
        raise BaseAppException(f"Infra API request failed: {exc}")
    except ValueError as exc:
        raise BaseAppException(f"Failed to parse response from infra API: {exc}")
