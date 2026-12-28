"""按产品来源和所属对象对账托管 NATS 通道。节点协议由各产品入口生成。"""

from apps.system_mgmt.models.channel import Channel, ChannelChoices
from apps.system_mgmt.utils.group_utils import GroupUtils


def owned_channels(source, owner_field, owner_id):
    """在 Python 侧匹配历史配置中的数字和字符串 ID，先列举完再更新或删除。"""
    result = []
    for channel in Channel.objects.filter(channel_type=ChannelChoices.NATS):
        config = channel.config or {}
        if config.get("source") == source and str(config.get(owner_field)) == str(owner_id):
            result.append(channel)
    return result


def delete_channels(channels):
    deleted = 0
    for channel in channels:
        channel.delete()
        deleted += 1
    return deleted


def reconcile_channels(channels, *, node_field, nodes, owner_name, team, description):
    """按同步前的节点快照匹配，保留逐条保存与删除的信号及计数语义。"""
    existing = {(channel.config or {}).get(node_field): channel for channel in channels}
    incoming = set()
    created = updated = 0
    for label, config in nodes:
        key = config[node_field]
        incoming.add(key)
        values = {
            "name": f"{owner_name} - {label}"[:100],
            "config": config,
            "team": team,
            "description": description,
        }
        channel = existing.get(key)
        if channel is None:
            Channel.objects.create(channel_type=ChannelChoices.NATS, **values)
            created += 1
        else:
            for field, value in values.items():
                setattr(channel, field, value)
            channel.save()
            updated += 1

    deleted = delete_channels(channel for key, channel in existing.items() if key not in incoming)
    return {"created": created, "updated": updated, "deleted": deleted}


def team_scope(teams, include_children):
    """未指定组织返回 None，显式指定但无法解析的组织返回空集。"""
    if not teams:
        return None
    normalized = []
    for team_id in teams:
        try:
            normalized.append(int(team_id))
        except (TypeError, ValueError):
            continue
    if include_children and normalized:
        normalized = GroupUtils.get_group_with_descendants(normalized)
    return {str(team_id) for team_id in normalized or []}
