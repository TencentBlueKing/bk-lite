from apps.system_mgmt.providers.builtin.templates import connection_endpoint, login_mapping_group
from apps.system_mgmt.providers.schemas import (
    BusinessTemplateManifest,
    CapabilityManifest,
    ProviderManifest,
    TemplateFieldManifest,
    TemplateGroupManifest,
)

PROVIDER_MANIFEST = ProviderManifest(
    key="wechat",
    base_connection_adapter_key="wechat.base_connection",
    base_connection_adapter_path="adapters.base_connection.WechatBaseConnectionAdapter",
    name="WeChat",
    description="Built-in WeChat integration provider for login auth.",
    instance_templates={
        "base_connection": BusinessTemplateManifest(
            title="Base Connection",
            groups=[
                TemplateGroupManifest(
                    key="credentials",
                    title="App credentials",
                    fields=[
                        TemplateFieldManifest(key="app_id", label="App ID", field_type="string", required=True, reset_capabilities=["login_auth"]),
                        TemplateFieldManifest(
                            key="app_secret",
                            label="App Secret",
                            field_type="password",
                            required=True,
                            secret=True,
                            mask_strategy="full",
                            reset_capabilities=["login_auth"],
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
            available_external_fields=["openid", "unionid"],
            default_external_match_field="openid",
        ),
    },
    capabilities=[
        CapabilityManifest(
            key="login_auth",
            name="Login Auth",
            description="WeChat login authentication capability.",
            adapter_key="wechat.login_auth",
            adapter_path="adapters.login_auth.WechatLoginAuthAdapter",
            connection_template=[
                connection_endpoint("login_auth_authorize_url", "Authorization URL", "https://open.weixin.qq.com/connect/qrconnect"),
                connection_endpoint("login_auth_access_token_url", "Access token URL", "https://api.weixin.qq.com/sns/oauth2/access_token"),
                connection_endpoint("login_auth_user_info_url", "User info URL", "https://api.weixin.qq.com/sns/userinfo"),
            ],
            business_template="login_auth_form",
        ),
    ],
)
