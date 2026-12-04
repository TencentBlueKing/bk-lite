import os

from apps.core.utils.internal_event_auth import build_internal_event_payload, sign_internal_event
from apps.rpc.base import AppClient, BaseOperationAnaRpc, RpcClient

ALERT_CENTER_CALLER = "lite-alerts"


class Log(object):
    def __init__(self, is_local_client=False):
        is_local_client = os.getenv("IS_LOCAL_RPC", "0") == "1" or is_local_client
        if is_local_client:
            self.client = AppClient("apps.log.nats.permission")
            self.ingest_client = AppClient("apps.log.nats.log")
        else:
            self.client = RpcClient()
            self.ingest_client = self.client

    def get_module_data(self, **kwargs):
        """
        :param module: 模块
        :param child_module: 子模块
        :param page: 页码
        :param page_size: 页条目数
        :param group_id: 组ID
        """
        return_data = self.client.run("get_log_module_data", **kwargs)
        return return_data

    def get_module_list(self, **kwargs):
        """
        :param module: 模块
        :return: 模块的枚举值列表
        """
        return_data = self.client.run("get_log_module_list", **kwargs)
        return return_data

    def query_active_alerts_from_alert_center(self, alert_ids):
        """告警中心关闭前查询仍活跃的日志告警 ID。"""
        scope = "log.query_active_alerts_from_alert_center"
        request_payload = build_internal_event_payload(scope, {"alert_ids": alert_ids})
        return self.ingest_client.run(
            "log_query_active_alerts_from_alert_center",
            params={**request_payload, "internal_auth": sign_internal_event(scope, request_payload, caller=ALERT_CENTER_CALLER)},
            **({"_timeout": 1} if isinstance(self.ingest_client, RpcClient) else {}),
        )

    def close_alerts_from_alert_center(self, alert_ids, operator="", reason="alert_center_manual_close"):
        """告警中心人工关闭后系统关闭对应日志告警。"""
        scope = "log.close_alerts_from_alert_center"
        request_payload = build_internal_event_payload(
            scope,
            {"alert_ids": alert_ids, "operator": operator, "reason": reason},
        )
        return self.ingest_client.run(
            "log_close_alerts_from_alert_center",
            params={**request_payload, "internal_auth": sign_internal_event(scope, request_payload, caller=ALERT_CENTER_CALLER)},
        )


class LogOperationAnaRpc(BaseOperationAnaRpc):
    def __init__(self, *args, **kwargs):
        is_local_client = kwargs.pop("is_local_client", False)
        is_local_client = os.getenv("IS_LOCAL_RPC", "0") == "1" or is_local_client
        if is_local_client:
            self.client = AppClient("apps.log.nats.log")
            return
        super().__init__(*args, **kwargs)

    def get_vmlogs_disk_usage(self, **kwargs):
        """获取 VictoriaLogs 已占用磁盘容量（GB）。"""
        return self.client.run("get_vmlogs_disk_usage", **kwargs)

    def search(self, query, time_range, limit=10, **kwargs):
        """
        日志搜索
        query: 日志查询语句
        start_time: 开始时间，eg:2025-08-16T11:52:13.106Z
        end_time: 结束时间，eg:2025-08-16T11:52:13.106Z
        limit: 返回结果条数，默认10
        """
        return self.client.run("log_search", query=query, time_range=time_range, limit=limit, **kwargs)

    def list_log_groups(self, **kwargs):
        """列出当前用户可访问的日志分组。"""
        return self.client.run("list_log_groups", **kwargs)

    def search_structured(self, query_data: dict, **kwargs):
        """结构化日志搜索。"""
        return self.client.run("log_search_structured", query_data=query_data, **kwargs)

    def hits(self, query, time_range, field, fields_limit=5, step="5m", **kwargs):
        """
        日志命中
        query: 日志查询语句
        start_time: 开始时间，eg:2025-08-16T11:52:13.106Z
        end_time: 结束时间，eg:2025-08-16T11:52:13.106Z
        field: 要统计的字段
        fields_limit: 返回的字段值个数限制，默认5
        step: 统计粒度，默认5m
        """
        return self.client.run(
            "log_hits",
            query=query,
            time_range=time_range,
            field=field,
            fields_limit=fields_limit,
            step=step,
            **kwargs,
        )

    def query_log_alert_segments(self, query_data: dict, **kwargs):
        """查询日志模块策略产生的异常段
        query_data: {
            "collect_type_id": str,
            "start": str,
            "end": str,
            "instance_id": str,
            "instance_ids": list[str],
            "source_id": str,
            "status": str | list[str],
            "level": str | list[str],
            "page": int,
            "page_size": int,
        }
        user_info: {
            team: 当前组织ID
            user: 用户对象或用户名
            include_children: 是否包含子组织
        }
        返回 data: {
            "count": int,
            "page": int,
            "page_size": int,
            "items": list,
        }
        """
        return self.client.run("query_log_alert_segments", query_data=query_data, **kwargs)

    def count_successful_logins_by_host(self, hosts, time_range, **kwargs):
        """按主机统计时间窗内成功登录次数（counted / uncollected）。"""
        return self.client.run(
            "count_successful_logins_by_host",
            hosts=hosts,
            time_range=time_range,
            **kwargs,
        )
