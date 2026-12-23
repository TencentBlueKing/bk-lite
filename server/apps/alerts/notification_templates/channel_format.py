"""告警模板使用的通知渠道分类。"""

from apps.system_mgmt.services.notification_channel_pack import notification_capability, notification_manifest

GENERIC_TEXT = "generic_text"
DEDICATED_BODY = "dedicated_body"
GENERIC_BODY = "generic_body"
TEMPLATE_PARAMS = "template_params"
EXCLUDED = "excluded"

DEDICATED_BODY_TYPES = frozenset(
    {
        "email",
        "enterprise_wechat",
        "enterprise_wechat_bot",
        "dingtalk_bot",
        "feishu_bot",
        "teams_bot",
        "custom_webhook",
        "im_notification",
    }
)
TEMPLATE_PARAM_TYPES = frozenset({"sms", "voice"})
MANAGED_NATS_SOURCES = frozenset({"opspilot", "workflow"})


def classify_channel(channel) -> str:
    channel_type = getattr(channel, "channel_type", "") or ""
    config = getattr(channel, "config", None) or {}
    if channel_type == "nats":
        if config.get("source") in MANAGED_NATS_SOURCES:
            return DEDICATED_BODY
        return EXCLUDED
    if channel_type in DEDICATED_BODY_TYPES:
        return DEDICATED_BODY
    if channel_type in TEMPLATE_PARAM_TYPES:
        return TEMPLATE_PARAMS
    manifest = notification_manifest(channel_type)
    if manifest is None:
        return EXCLUDED
    capability = notification_capability(manifest)
    if capability is None:
        return EXCLUDED
    if capability.delivery == "body":
        return GENERIC_BODY
    if capability.delivery == "template":
        return TEMPLATE_PARAMS
    return EXCLUDED


def uses_channel_instance(channel) -> bool:
    return classify_channel(channel) in {GENERIC_BODY, TEMPLATE_PARAMS}


def parameter_declaration(channel) -> dict:
    channel_type = getattr(channel, "channel_type", "") or ""
    config = getattr(channel, "config", None) or {}
    parameters = config.get("parameters") or []
    if not isinstance(parameters, list):
        parameters = []
    rows = [item for item in parameters if isinstance(item, dict)]
    if channel_type in TEMPLATE_PARAM_TYPES:
        mode = "named" if config.get("provider") == "aliyun" else "ordered"
    else:
        manifest = notification_manifest(channel_type)
        capability = notification_capability(manifest) if manifest is not None else None
        mode = getattr(capability, "parameter_mode", None) or "ordered"
    if mode == "named":
        names = []
        for item in rows:
            name = item.get("name") or ""
            if isinstance(name, str) and name.strip():
                names.append(name.strip())
        return {"mode": "named", "names": names}
    return {"mode": "ordered", "count": len(rows)}
