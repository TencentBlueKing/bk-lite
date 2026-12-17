from apps.rpc.system_mgmt import SystemMgmt


class SystemMgmtUtils:
    @staticmethod
    def get_user_all():
        result = SystemMgmt().get_all_users()
        return result["data"]

    @staticmethod
    def get_users_by_usernames(usernames):
        if not usernames:
            return []
        result = SystemMgmt().get_users_by_usernames(usernames)
        return result["data"]

    @staticmethod
    def search_channel_list(channel_type=""):
        """email、enterprise_wechat"""
        result = SystemMgmt().search_channel_list(channel_type)
        return result["data"]

    @staticmethod
    def search_opspilot_nats_channels(teams=None, bot_id=None, include_children=False):
        """查询 OpsPilot 托管的 NATS 触发通道（config.source == "opspilot"）。"""
        result = SystemMgmt().search_opspilot_nats_channels(teams=teams, bot_id=bot_id, include_children=include_children)
        return result["data"]

    @staticmethod
    def search_workflow_nats_channels(teams=None, workflow_id=None, include_children=False):
        """查询已启用的编排中心托管 NATS 触发通道。"""
        result = SystemMgmt().search_workflow_nats_channels(
            teams=teams,
            workflow_id=workflow_id,
            include_children=include_children,
            active_only=True,
        )
        return result["data"]

    @staticmethod
    def send_msg_with_channel(channel_id, title, content, receivers, append_receivers=True, channel_type=None, template_params=None):
        kwargs = {
            "channel_id": channel_id,
            "title": title,
            "content": content,
            "receivers": receivers,
            "append_receivers": append_receivers,
        }
        if channel_type:
            kwargs["channel_type"] = channel_type
        if template_params is not None:
            kwargs["template_params"] = template_params
        result = SystemMgmt().send_msg_with_channel(**kwargs)
        return result
