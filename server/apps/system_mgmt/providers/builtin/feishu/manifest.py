from apps.system_mgmt.providers.builtin.templates import connection_endpoint, login_mapping_group
from apps.system_mgmt.providers.schemas import (
    BusinessTemplateManifest,
    CapabilityManifest,
    ProviderManifest,
    TemplateFieldManifest,
    TemplateGroupManifest,
)

PROVIDER_MANIFEST = ProviderManifest(
    key="feishu",
    base_connection_adapter_key="feishu.base_connection",
    base_connection_adapter_path="adapters.base_connection.FeishuBaseConnectionAdapter",
    name="Feishu",
    description="Built-in Feishu integration provider for Phase 1.",
    instance_templates={
        "base_connection": BusinessTemplateManifest(
            title="Base Connection",
            groups=[
                TemplateGroupManifest(
                    key="credentials",
                    title="App credentials",
                    fields=[
                        TemplateFieldManifest(
                            key="app_id",
                            label="App ID",
                            field_type="string",
                            required=True,
                            placeholder="cli_xxx",
                            reset_capabilities=["login_auth", "user_sync", "im_notification", "im_group"],
                        ),
                        TemplateFieldManifest(
                            key="app_secret",
                            label="App Secret",
                            field_type="password",
                            required=True,
                            secret=True,
                            mask_strategy="full",
                            reset_capabilities=["login_auth", "user_sync", "im_notification", "im_group"],
                        ),
                    ],
                ),
                TemplateGroupManifest(
                    key="endpoints",
                    title="Public endpoints",
                    fields=[
                        TemplateFieldManifest(
                            key="tenant_access_token_url",
                            label="Tenant access token URL",
                            field_type="string",
                            required=False,
                            default="https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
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
            available_external_fields=["user_id", "open_id", "name", "email", "mobile"],
            default_external_match_field="user_id",
        ),
        "user_sync_form": BusinessTemplateManifest(
            title="User sync",
            groups=[
                TemplateGroupManifest(
                    key="pull",
                    title="Pull settings",
                    fields=[
                        TemplateFieldManifest(
                            key="root_department_id", label="Root department ID", field_type="string", required=True, input_mode="department_select"
                        ),
                        TemplateFieldManifest(
                            key="department_id_type",
                            label="Department ID type",
                            field_type="select",
                            required=True,
                            default="department_id",
                            options=[
                                {"value": "department_id", "label": "department_id"},
                                {"value": "open_department_id", "label": "open_department_id"},
                            ],
                        ),
                        TemplateFieldManifest(
                            key="user_id_type",
                            label="User ID type",
                            field_type="select",
                            required=True,
                            default="user_id",
                            options=[
                                {"value": "user_id", "label": "user_id"},
                                {"value": "open_id", "label": "open_id"},
                                {"value": "union_id", "label": "union_id"},
                            ],
                        ),
                    ],
                ),
            ],
            available_external_fields=[
                "user_id",
                "open_id",
                "name",
                "email",
                "mobile",
                "department_ids",
                "job_title",
                "employee_no",
                "job_level_id",
                "leader_user_id",
                "is_resigned",
                "is_frozen",
            ],
        ),
        "im_notification_form": BusinessTemplateManifest(
            title="IM notification",
            groups=[
                TemplateGroupManifest(
                    key="send",
                    title="Send settings",
                    fields=[
                        TemplateFieldManifest(key="mapping_strategy", label="Mapping strategy", field_type="select", required=True),
                        TemplateFieldManifest(key="message_type", label="Message type", field_type="select", required=True),
                    ],
                ),
            ],
            available_external_fields=["user_id", "open_id", "name", "email", "mobile"],
            matchable_fields=["email", "mobile", "user_id", "open_id"],
            receivable_fields=["user_id", "open_id"],
            identity_fields=["user_id", "open_id"],
            default_external_match_field="email",
            default_external_receive_field="user_id",
        ),
    },
    capabilities=[
        CapabilityManifest(
            key="login_auth",
            name="Login Auth",
            description="Feishu login authentication capability.",
            adapter_key="feishu.login_auth",
            adapter_path="adapters.login_auth.FeishuLoginAuthAdapter",
            connection_template=[
                connection_endpoint("login_auth_authorize_url", "Authorization URL", "https://accounts.feishu.cn/open-apis/authen/v1/authorize"),
                connection_endpoint("login_auth_access_token_url", "Access token URL", "https://open.feishu.cn/open-apis/authen/v1/access_token"),
                connection_endpoint("login_auth_jsapi_token_url", "JSAPI user token URL", "https://accounts.feishu.cn/oauth/v3/token"),
                connection_endpoint("login_auth_user_info_url", "User info URL", "https://open.feishu.cn/open-apis/authen/v1/user_info"),
            ],
            business_template="login_auth_form",
        ),
        CapabilityManifest(
            key="user_sync",
            name="User Sync",
            description="Feishu user synchronization capability.",
            adapter_key="feishu.user_sync",
            adapter_path="adapters.user_sync.FeishuUserSyncAdapter",
            connection_template=[
                connection_endpoint("user_sync_scopes_url", "Authorized scopes URL", "https://open.feishu.cn/open-apis/contact/v3/scopes"),
                connection_endpoint(
                    "user_sync_departments_batch_url", "Department batch query URL", "https://open.feishu.cn/open-apis/contact/v3/departments/batch"
                ),
                connection_endpoint(
                    "user_sync_departments_url", "Department URL", "https://open.feishu.cn/open-apis/contact/v3/departments/{department_id}/children"
                ),
                connection_endpoint("user_sync_users_url", "User URL", "https://open.feishu.cn/open-apis/contact/v3/users"),
            ],
            business_template="user_sync_form",
        ),
        CapabilityManifest(
            key="im_notification",
            name="IM Notification",
            description="Feishu per-user IM notification capability.",
            adapter_key="feishu.im_notification",
            adapter_path="adapters.im_notification.FeishuIMNotificationAdapter",
            connection_template=[
                connection_endpoint("im_notification_users_url", "User URL", "https://open.feishu.cn/open-apis/contact/v3/users"),
                connection_endpoint("im_notification_send_message_url", "Send message URL", "https://open.feishu.cn/open-apis/im/v1/messages"),
            ],
            business_template="im_notification_form",
        ),
        CapabilityManifest(
            key="im_group",
            name="IM Group",
            description="Feishu group collaboration capability.",
            adapter_key="feishu.im_group",
            adapter_path="adapters.im_group.FeishuIMGroupAdapter",
            connection_template=[],
        ),
    ],
)
