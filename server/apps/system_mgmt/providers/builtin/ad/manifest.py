from apps.system_mgmt.providers.builtin.templates import login_mapping_group
from apps.system_mgmt.providers.schemas import (
    BusinessTemplateManifest,
    CapabilityManifest,
    ProviderManifest,
    TemplateFieldManifest,
    TemplateGroupManifest,
)

PROVIDER_MANIFEST = ProviderManifest(
    key="ad",
    base_connection_adapter_key="ad.base_connection",
    base_connection_adapter_path="adapters.base_connection.ADBaseConnectionAdapter",
    name="Active Directory",
    description="Built-in Active Directory integration provider for login auth and user sync.",
    instance_templates={
        "base_connection": BusinessTemplateManifest(
            title="Base Connection",
            groups=[
                TemplateGroupManifest(
                    key="connection",
                    title="Connection",
                    fields=[
                        TemplateFieldManifest(
                            key="connection_url",
                            label="Server IP",
                            field_type="string",
                            required=True,
                            placeholder="127.0.0.1",
                            help_text="Enter the server IP only. Protocol and default port are filled in automatically based on SSL settings.",
                            reset_capabilities=["login_auth", "user_sync"],
                        ),
                        TemplateFieldManifest(
                            key="ssl_encryption",
                            label="SSL encryption",
                            field_type="select",
                            required=True,
                            default="none",
                            options=[{"value": "none", "label": "None"}, {"value": "ssl", "label": "SSL"}],
                            reset_capabilities=["login_auth", "user_sync"],
                        ),
                        TemplateFieldManifest(
                            key="timeout",
                            label="Timeout",
                            field_type="number",
                            required=True,
                            default=10,
                            reset_capabilities=["login_auth", "user_sync"],
                        ),
                        TemplateFieldManifest(
                            key="bind_dn",
                            label="Bind account",
                            field_type="string",
                            required=True,
                            placeholder="administrator",
                            help_text=(
                                "Prefer a UPN (for example administrator@corp.example.com) or a full DN (for example "
                                "CN=svc_ad,OU=Service,DC=corp,DC=example,DC=com). Avoid relying on a bare username for domain "
                                "resolution."
                            ),
                            reset_capabilities=["login_auth", "user_sync"],
                        ),
                        TemplateFieldManifest(
                            key="bind_password",
                            label="Bind password",
                            field_type="password",
                            required=True,
                            secret=True,
                            mask_strategy="full",
                            reset_capabilities=["login_auth", "user_sync"],
                        ),
                    ],
                ),
            ],
        ),
    },
    business_templates={
        "login_auth_form": BusinessTemplateManifest(
            title="Login authentication",
            groups=[login_mapping_group(include_default_group=True)],
            available_external_fields=[
                "sAMAccountName",
                "userPrincipalName",
                "displayName",
                "mail",
                "telephoneNumber",
                "mobile",
                "mobilePhone",
                "distinguishedName",
            ],
            default_external_match_field="sAMAccountName",
        ),
        "user_sync_form": BusinessTemplateManifest(
            title="User sync",
            groups=[
                TemplateGroupManifest(
                    key="scope",
                    title="Sync scope",
                    fields=[
                        TemplateFieldManifest(
                            key="root_dns",
                            label="Sync pull DNs",
                            field_type="textarea",
                            required=True,
                            placeholder="OU=BizA,DC=example,DC=com\nOU=BizC,DC=example,DC=com",
                            help_text=(
                                "You can enter one or more DNs. For multiple DNs, press Enter to put one complete DN per line; do "
                                "not use commas or other separators. With one DN, that directory and its child organizations are "
                                "synced; with multiple DNs, each DN is synced as a separate organization under the local root."
                            ),
                            input_mode="manual_input",
                        ),
                        TemplateFieldManifest(
                            key="user_object_class",
                            label="User object class",
                            field_type="string",
                            required=False,
                            default="user",
                            placeholder="user",
                            help_text=(
                                "Object class for user accounts in AD/LDAP. The common value is user; keep the default unless you "
                                "need a different class."
                            ),
                        ),
                        TemplateFieldManifest(
                            key="user_filter",
                            label="User object filter",
                            field_type="textarea",
                            required=False,
                            default="(&(objectCategory=Person)(sAMAccountName=*))",
                            placeholder="(&(objectCategory=Person)(sAMAccountName=*))",
                            help_text=(
                                "Extra filter on user accounts that decides who is pulled. Keep the default unless you need a " "different filter."
                            ),
                        ),
                        TemplateFieldManifest(
                            key="organization_object_class",
                            label="Organization object class",
                            field_type="string",
                            required=False,
                            default="organizationalUnit",
                            placeholder="organizationalUnit",
                            help_text=(
                                "Object class for organization/department entries in AD/LDAP. The AD default is "
                                "organizationalUnit; keep it unless you need a different class."
                            ),
                        ),
                    ],
                ),
            ],
            available_external_fields=[
                "sAMAccountName",
                "userPrincipalName",
                "displayName",
                "mail",
                "telephoneNumber",
                "mobile",
                "mobilePhone",
                "distinguishedName",
                "department_ids",
                "title",
                "employeeID",
                "employeeNumber",
                "manager",
                "userAccountControl",
            ],
        ),
    },
    capabilities=[
        CapabilityManifest(
            key="login_auth",
            name="Login Auth",
            description="Active Directory login authentication capability.",
            adapter_key="ad.login_auth",
            adapter_path="adapters.login_auth.ADLoginAuthAdapter",
            connection_template=[
                TemplateFieldManifest(
                    key="base_dn",
                    label="Login search Base DN",
                    field_type="string",
                    required=True,
                    placeholder="DC=example,DC=com",
                    help_text=(
                        "LDAP search root used during login. This is not the same as sync pull DNs (root_dns): root_dns "
                        "limits what is synced, base_dn limits where login search looks."
                    ),
                ),
                TemplateFieldManifest(
                    key="login_auth_identity_field",
                    label="Login account type",
                    field_type="select",
                    required=True,
                    default="sAMAccountName",
                    options=[
                        {"value": "sAMAccountName", "label": "Username (sAMAccountName)"},
                        {"value": "userPrincipalName", "label": "Email account (userPrincipalName)"},
                    ],
                ),
            ],
            business_template="login_auth_form",
        ),
        CapabilityManifest(
            key="user_sync",
            name="User Sync",
            description="Active Directory user synchronization capability.",
            adapter_key="ad.user_sync",
            adapter_path="adapters.user_sync.ADUserSyncAdapter",
            connection_template=[],
            business_template="user_sync_form",
        ),
    ],
)
