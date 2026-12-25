from apps.system_mgmt.providers.schemas import TemplateFieldManifest, TemplateGroupManifest


def login_mapping_group(*, include_default_group: bool) -> TemplateGroupManifest:
    fields = [
        TemplateFieldManifest(key="display_name", label="Display name", field_type="string", required=True),
        TemplateFieldManifest(key="icon", label="Icon", field_type="string", required=False),
        TemplateFieldManifest(key="description", label="Description", field_type="string", required=False),
        TemplateFieldManifest(key="external_field", label="External field", field_type="string", required=True),
        TemplateFieldManifest(key="platform_field", label="Platform field", field_type="select", required=True),
        TemplateFieldManifest(key="unmatched_user_action", label="Unmatched user action", field_type="select", required=True),
    ]
    if include_default_group:
        fields.append(TemplateFieldManifest(key="default_group_name", label="Default user group name", field_type="string", required=False))
    return TemplateGroupManifest(key="mapping", title="Field mapping", fields=fields)


def connection_endpoint(key: str, label: str, url: str, *, reset_capabilities: list[str] | None = None) -> TemplateFieldManifest:
    options = {"reset_capabilities": reset_capabilities} if reset_capabilities is not None else {}
    return TemplateFieldManifest(key=key, label=label, field_type="string", required=False, default=url, **options)
