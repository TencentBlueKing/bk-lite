import re

from apps.system_mgmt.models import ChannelChoices, IMNotificationUserMapping
from apps.system_mgmt.models.im_account_association import IMAccountAssociationStatusChoices
from apps.system_mgmt.services.im_notification_service import _conflict_user_ids, _receive_ids_for_requested_users, _requested_users

GROUP_BOT_PROVIDER = {
    ChannelChoices.ENTERPRISE_WECHAT_BOT: "wecom",
    ChannelChoices.FEISHU_BOT: "feishu",
    ChannelChoices.DINGTALK_BOT: "dingtalk",
    ChannelChoices.TEAMS_BOT: "teams",
}
_MOBILE_RECEIVE_FIELDS = {"mobile", "phone"}
_UNSAFE_MENTION = re.compile(r"""[<>"'\s]""")
_UNSAFE_VISIBLE_NAME = re.compile(r"""[<>"']""")


def provider_for_group_channel(channel_type: str) -> str | None:
    return GROUP_BOT_PROVIDER.get(channel_type)


def _teams_mention_targets(association, requested):
    requested_users = _requested_users(requested)
    user_ids = [user.id for _, user in requested_users if user is not None and not user.disabled]
    mappings = {
        mapping.user_id: mapping for mapping in IMNotificationUserMapping.objects.filter(account_association=association, user_id__in=user_ids)
    }
    conflict_user_ids = _conflict_user_ids(association)
    receive_field = association.external_receive_field
    used_texts = set()
    targets = []
    for _label, user in requested_users:
        if user is None or user.disabled or user.id in conflict_user_ids:
            continue
        mapping = mappings.get(user.id)
        if mapping is None:
            continue
        receive_id = str((mapping.external_snapshot or {}).get(receive_field) or "").strip()
        if not receive_id or _UNSAFE_MENTION.search(receive_id):
            continue
        display_name = str(mapping.external_display_name or (mapping.external_snapshot or {}).get("name") or "").strip()
        if display_name and _UNSAFE_VISIBLE_NAME.search(display_name):
            display_name = ""
        name = display_name or receive_id
        at_inner = name
        at_text = f"<at>{at_inner}</at>"
        if at_text in used_texts:
            at_inner = f"{name} {receive_id[:8]}"
            at_text = f"<at>{at_inner}</at>"
        used_texts.add(at_text)
        targets.append({"id": receive_id, "name": name, "text": at_text})
    return targets


def mentions_for_group_channel(channel, receivers):
    """返回可安全写入群消息的提及文本，以及钉钉 at 列表。

    未选择、结果不可用、未关联、冲突、禁用或标识无法安全写入时，对应用户不产生提及。
    """
    empty = ("", [], [])
    if not receivers or getattr(channel, "account_association_id", None) is None:
        return empty
    association = channel.account_association
    if association is None or association.status != IMAccountAssociationStatusChoices.READY:
        return empty
    requested = list(receivers) if isinstance(receivers, (list, tuple)) else [receivers]
    if channel.channel_type == ChannelChoices.TEAMS_BOT:
        targets = _teams_mention_targets(association, requested)
        if not targets:
            return empty
        return " ".join(item["text"] for item in targets), targets, []
    receive_ids, _skipped = _receive_ids_for_requested_users(association, requested)
    safe_ids = [item for item in receive_ids if not _UNSAFE_MENTION.search(item)]
    if not safe_ids:
        return empty
    if channel.channel_type == ChannelChoices.ENTERPRISE_WECHAT_BOT:
        return " ".join(f"<@{item}>" for item in safe_ids), [], []
    if channel.channel_type == ChannelChoices.FEISHU_BOT:
        return " ".join(f'<at id="{item}"></at>' for item in safe_ids), [], []
    if channel.channel_type == ChannelChoices.DINGTALK_BOT:
        if association.external_receive_field in _MOBILE_RECEIVE_FIELDS:
            return " ".join(f"@{item}" for item in safe_ids), [], safe_ids
        return "", safe_ids, []
    return empty
