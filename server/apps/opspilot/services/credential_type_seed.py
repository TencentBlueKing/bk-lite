"""OpsPilot 初始化写入的内置凭据类型。系统管理的全量种子不包含这三类。"""

from copy import deepcopy

from django.db import transaction

from apps.core.logger import opspilot_logger as logger
from apps.core.models.maintainer_info import maintainer_kwargs
from apps.system_mgmt.models.credential import CredentialType
from apps.system_mgmt.services.credential_schema import validate_type_fields

OPSPILOT_CREDENTIAL_TYPES = {
    "kubeconfig": {
        "name": "Kubeconfig",
        "categories": ["middleware"],
        "fields": [
            {
                "id": "kubeconfig",
                "name": "Kubeconfig",
                "kind": "secret",
                "required": True,
                "widget": "textarea",
            },
        ],
    },
    "tls_client": {
        "name": "客户端证书",
        "categories": ["other"],
        "fields": [
            {
                "id": "ca",
                "name": "CA 证书",
                "kind": "secret",
                "required": False,
                "widget": "textarea",
            },
            {
                "id": "cert",
                "name": "客户端证书",
                "kind": "secret",
                "required": False,
                "widget": "textarea",
            },
            {
                "id": "key",
                "name": "客户端私钥",
                "kind": "secret",
                "required": False,
                "widget": "textarea",
            },
        ],
    },
    "jenkins": {
        "name": "Jenkins",
        "categories": ["middleware"],
        "fields": [
            {"id": "username", "name": "用户名", "kind": "string", "required": True},
            {"id": "password", "name": "密码", "kind": "secret", "required": True},
        ],
    },
}

_SKIP_TEMPLATE = "event=opspilot_credential_type_skipped type_key=%s failed_stage=%s error_type=%s"


def seed_opspilot_credential_types():
    """Insert or refresh kubeconfig, tls_client, and jenkins. Leave a non-builtin row on the same key alone."""
    seeded = []
    with transaction.atomic():
        for key, source in OPSPILOT_CREDENTIAL_TYPES.items():
            definition = deepcopy(source)
            validate_type_fields(definition["fields"])
            credential_type, created = CredentialType.objects.select_for_update().get_or_create(
                key=key,
                defaults={
                    "name": definition["name"],
                    "is_builtin": True,
                    "categories": definition["categories"],
                    "fields": definition["fields"],
                    **maintainer_kwargs(),
                },
            )
            if not created and not credential_type.is_builtin:
                logger.warning(
                    _SKIP_TEMPLATE,
                    key,
                    "seed_type",
                    "type_key_occupied",
                )
                continue
            update_fields = []
            if credential_type.name != definition["name"]:
                credential_type.name = definition["name"]
                update_fields.append("name")
            if credential_type.categories != definition["categories"]:
                credential_type.categories = definition["categories"]
                update_fields.append("categories")
            if credential_type.fields != definition["fields"]:
                credential_type.fields = definition["fields"]
                update_fields.append("fields")
            if update_fields:
                credential_type.save(update_fields=update_fields + ["updated_at"])
            seeded.append(credential_type)
    return seeded
