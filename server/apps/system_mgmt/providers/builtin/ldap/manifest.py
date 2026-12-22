from apps.system_mgmt.providers.schemas import ProviderManifest

PROVIDER_MANIFEST = ProviderManifest.model_validate(
    {
        "key": "ldap",
        "base_connection_adapter_key": "ldap.base_connection",
        "base_connection_adapter_path": "adapters.base_connection.LDAPBaseConnectionAdapter",
        "name": "Generic LDAP",
        "description": "Built-in generic LDAP integration provider for login auth and user sync.",
        "instance_templates": {
            "base_connection": {
                "title": "Base Connection",
                "groups": [
                    {
                        "key": "connection",
                        "title": "Connection",
                        "fields": [
                            {
                                "key": "connection_url",
                                "label": "Server address",
                                "field_type": "string",
                                "required": True,
                                "placeholder": "ldap.example.com",
                                "help_text": (
                                    "Enter the server host or IP. "
                                    "Protocol and default port are filled in automatically based on the connection mode."
                                ),
                                "reset_capabilities": ["login_auth", "user_sync"],
                            },
                            {
                                "key": "connection_mode",
                                "label": "Connection mode",
                                "field_type": "select",
                                "required": True,
                                "default": "ldaps",
                                "options": [
                                    {"value": "none", "label": "None"},
                                    {"value": "ldaps", "label": "LDAPS"},
                                    {"value": "starttls", "label": "StartTLS"},
                                ],
                                "reset_capabilities": ["login_auth", "user_sync"],
                            },
                            {
                                "key": "verify_cert",
                                "label": "Verify certificate",
                                "field_type": "boolean",
                                "required": False,
                                "default": True,
                                "help_text": "Encrypted connections verify the directory certificate by default.",
                                "reset_capabilities": ["login_auth", "user_sync"],
                            },
                            {
                                "key": "ca_cert",
                                "label": "Trusted CA certificate",
                                "field_type": "textarea",
                                "required": False,
                                "secret": True,
                                "mask_strategy": "full",
                                "help_text": "Optional PEM CA certificate used to verify an internal directory certificate.",
                                "reset_capabilities": ["login_auth", "user_sync"],
                            },
                            {
                                "key": "timeout",
                                "label": "Timeout",
                                "field_type": "number",
                                "required": True,
                                "default": 10,
                                "reset_capabilities": ["login_auth", "user_sync"],
                            },
                            {
                                "key": "bind_dn",
                                "label": "Bind DN",
                                "field_type": "string",
                                "required": True,
                                "placeholder": "cn=admin,dc=example,dc=com",
                                "help_text": "Use a full bind DN that can search the directory.",
                                "reset_capabilities": ["login_auth", "user_sync"],
                            },
                            {
                                "key": "bind_password",
                                "label": "Bind password",
                                "field_type": "password",
                                "required": True,
                                "secret": True,
                                "mask_strategy": "full",
                                "reset_capabilities": ["login_auth", "user_sync"],
                            },
                            {
                                "key": "base_dn",
                                "label": "Base DN",
                                "field_type": "string",
                                "required": True,
                                "placeholder": "dc=example,dc=com",
                                "help_text": "Directory base DN. Login search uses this value unless a login search base is set.",
                                "reset_capabilities": ["login_auth", "user_sync"],
                            },
                        ],
                    }
                ],
            }
        },
        "business_templates": {
            "login_auth_form": {
                "title": "Login authentication",
                "groups": [
                    {
                        "key": "mapping",
                        "title": "Field mapping",
                        "fields": [
                            {"key": "display_name", "label": "Display name", "field_type": "string", "required": True},
                            {"key": "icon", "label": "Icon", "field_type": "string", "required": False},
                            {"key": "description", "label": "Description", "field_type": "string", "required": False},
                            {"key": "external_field", "label": "External field", "field_type": "string", "required": True},
                            {"key": "platform_field", "label": "Platform field", "field_type": "select", "required": True},
                            {
                                "key": "unmatched_user_action",
                                "label": "Unmatched user action",
                                "field_type": "select",
                                "required": True,
                            },
                            {
                                "key": "default_group_name",
                                "label": "Default user group name",
                                "field_type": "string",
                                "required": False,
                            },
                        ],
                    }
                ],
                "available_external_fields": [
                    "uid",
                    "cn",
                    "sn",
                    "displayName",
                    "mail",
                    "telephoneNumber",
                    "mobile",
                    "distinguishedName",
                ],
                "default_external_match_field": "uid",
            },
            "user_sync_form": {
                "title": "User sync",
                "groups": [
                    {
                        "key": "scope",
                        "title": "Sync scope",
                        "fields": [
                            {
                                "key": "root_dns",
                                "label": "Sync pull DNs",
                                "field_type": "textarea",
                                "required": True,
                                "placeholder": "ou=people,dc=example,dc=com\nou=staff,dc=example,dc=com",
                                "help_text": (
                                    "You can enter one or more DNs. "
                                    "For multiple DNs, press Enter to put one complete DN per line; "
                                    "do not use commas or other separators. "
                                    "With one DN, that directory and its child organizations are synced; "
                                    "with multiple DNs, each DN is synced as a separate organization under the local root."
                                ),
                                "input_mode": "manual_input",
                            },
                            {
                                "key": "user_object_class",
                                "label": "User object class",
                                "field_type": "string",
                                "required": False,
                                "default": "inetOrgPerson",
                                "placeholder": "inetOrgPerson",
                                "help_text": "Object class for user accounts. The OpenLDAP default is inetOrgPerson.",
                            },
                            {
                                "key": "user_filter",
                                "label": "User object filter",
                                "field_type": "textarea",
                                "required": False,
                                "default": "(uid=*)",
                                "placeholder": "(uid=*)",
                                "help_text": "Extra filter on user accounts that decides who is pulled.",
                            },
                            {
                                "key": "organization_object_class",
                                "label": "Organization object class",
                                "field_type": "string",
                                "required": False,
                                "default": "organizationalUnit",
                                "placeholder": "organizationalUnit",
                                "help_text": "Object class for organization entries. The default is organizationalUnit.",
                            },
                        ],
                    }
                ],
                "available_external_fields": [
                    "uid",
                    "cn",
                    "sn",
                    "displayName",
                    "mail",
                    "telephoneNumber",
                    "mobile",
                    "distinguishedName",
                    "department_ids",
                    "title",
                    "employeeNumber",
                ],
            },
        },
        "capabilities": [
            {
                "key": "login_auth",
                "name": "Login Auth",
                "description": "Generic LDAP login authentication capability.",
                "adapter_key": "ldap.login_auth",
                "adapter_path": "adapters.login_auth.LDAPLoginAuthAdapter",
                "connection_template": [
                    {
                        "key": "login_search_base",
                        "label": "Login search base",
                        "field_type": "string",
                        "required": False,
                        "placeholder": "dc=example,dc=com",
                        "help_text": (
                            "LDAP search root used during login. Leave empty to use Base DN. " "This is independent of sync pull DNs (root_dns)."
                        ),
                    },
                    {
                        "key": "user_object_class",
                        "label": "User object class",
                        "field_type": "string",
                        "required": False,
                        "default": "inetOrgPerson",
                        "placeholder": "inetOrgPerson",
                    },
                    {
                        "key": "login_auth_identity_field",
                        "label": "Login identity field",
                        "field_type": "string",
                        "required": True,
                        "default": "uid",
                        "placeholder": "uid",
                        "help_text": "Directory attribute used as the login identifier. The OpenLDAP default is uid.",
                    },
                ],
                "business_template": "login_auth_form",
            },
            {
                "key": "user_sync",
                "name": "User Sync",
                "description": "Generic LDAP user synchronization capability.",
                "adapter_key": "ldap.user_sync",
                "adapter_path": "adapters.user_sync.LDAPUserSyncAdapter",
                "connection_template": [],
                "business_template": "user_sync_form",
            },
        ],
    }
)
