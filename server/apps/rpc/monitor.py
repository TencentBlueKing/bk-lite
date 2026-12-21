import os

from apps.rpc.base import AppClient, BaseOperationAnaRpc, RpcClient


class Monitor(object):
    def __init__(self, is_local_client=False):
        is_local_client = os.getenv("IS_LOCAL_RPC", "0") == "1" or is_local_client
        if is_local_client:
            self.client = AppClient("apps.monitor.nats.permission")
            # ingest_from_source 注册在 nats.monitor，与 permission 模块分离
            self.ingest_client = AppClient("apps.monitor.nats.monitor")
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
        return_data = self.client.run("get_monitor_module_data", **kwargs)
        return return_data

    def get_module_list(self, **kwargs):
        """
        :param module: 模块
        :return: 模块的枚举值列表
        """
        return_data = self.client.run("get_monitor_module_list", **kwargs)
        return return_data

    def ingest_from_source(self, **kwargs):
        """跨模块推送写入监控（node_id / cmdb_id 归并）。

        NATS handler 签名为 monitor_ingest_from_source(params)，须整包为 params。
        """
        return self.ingest_client.run("monitor_ingest_from_source", params=kwargs)

    def instances_exist(self, **kwargs):
        """按 cmdb_id / IP 批量判断监控实例是否已存在。

        走 ingest_client。NATS 签名为 monitor_instances_exist(params)，须整包。
        """
        return self.ingest_client.run("monitor_instances_exist", params=kwargs)

    def list_cmdb_bind_candidates(self, **kwargs):
        """列出可手绑的监控实例（name/ip 检索）。

        走 ingest_client（apps.monitor.nats.monitor）。NATS 签名为
        monitor_list_cmdb_bind_candidates(params)，须整包为 params。
        """
        return self.ingest_client.run("monitor_list_cmdb_bind_candidates", params=kwargs)

    def bind_cmdb_id(self, **kwargs):
        """按监控实例 ID 写入 cmdb_id。

        走 ingest_client。NATS 签名为 monitor_bind_cmdb_id(params)，须整包为 params。
        """
        return self.ingest_client.run("monitor_bind_cmdb_id", params=kwargs)

    def clear_cmdb_id(self, **kwargs):
        """按 expected_cmdb_id 清空监控实例 cmdb_id，不改 node_id。

        走 ingest_client。NATS 签名为 monitor_clear_cmdb_id(params)，须整包为 params。
        """
        return self.ingest_client.run("monitor_clear_cmdb_id", params=kwargs)

    def query_active_alerts_from_alert_center(self, alert_ids):
        """告警中心查询仍为 new 的监控告警 ID。走 ingest_client NATS。"""
        return self.ingest_client.run(
            "monitor_query_active_alerts_from_alert_center",
            params={"alert_ids": alert_ids},
        )

    def close_alerts_from_alert_center(self, alert_ids, operator="", reason="alert_center_manual_close"):
        """告警中心系统关闭监控告警。走 ingest_client NATS；不回推告警中心。"""
        return self.ingest_client.run(
            "monitor_close_alerts_from_alert_center",
            params={"alert_ids": alert_ids, "operator": operator, "reason": reason},
        )

    def list_host_monitor_processes(self, host_monitor_ids, **kwargs):
        """按主机监控实例 ID 列出其下 Process。处理函数在 nats.monitor。"""
        return self.ingest_client.run(
            "list_host_monitor_processes",
            host_monitor_ids=host_monitor_ids,
            **kwargs,
        )

    def query_active_alert_summaries_by_monitor_ids(self, monitor_ids, **kwargs):
        """CMDB room3D 等调用方：按 monitor_id 批量查活跃告警摘要。"""
        return self.ingest_client.run(
            "query_active_alert_summaries_by_monitor_ids",
            monitor_ids=monitor_ids,
            **kwargs,
        )

    def query_instance_display_metrics(self, instance_ids=None, **kwargs):
        """按监控实例回填展示指标当前值。处理函数在 nats.monitor。"""
        return self.ingest_client.run(
            "query_instance_display_metrics",
            instance_ids=instance_ids,
            **kwargs,
        )

    def lookup_monitor_instance(self, instance_id, **kwargs):
        """按 instance_id 定位监控对象。处理函数在 nats.monitor。"""
        return self.ingest_client.run(
            "lookup_monitor_instance",
            instance_id=instance_id,
            **kwargs,
        )

    def get_monitor_effective_plugins(self, monitor_object_id, instance_id, **kwargs):
        """查询实例生效插件。处理函数在 nats.monitor。"""
        return self.ingest_client.run(
            "get_monitor_effective_plugins",
            monitor_object_id=monitor_object_id,
            instance_id=instance_id,
            **kwargs,
        )


class MonitorOperationAnaRpc(BaseOperationAnaRpc):
    def __init__(self, *args, **kwargs):
        is_local_client = kwargs.pop("is_local_client", False)
        is_local_client = os.getenv("IS_LOCAL_RPC", "0") == "1" or is_local_client
        if is_local_client:
            self.client = AppClient("apps.monitor.nats.monitor")
            return
        super().__init__(*args, **kwargs)

    def create_monitor_object_type(self, data: dict, **kwargs):
        """创建监控对象类型"""
        return self.client.run("create_monitor_object_type", data=data, **kwargs)

    def create_monitor_object(self, data: dict, **kwargs):
        """创建监控对象"""
        return self.client.run("create_monitor_object", data=data, **kwargs)

    def create_monitor_plugin(self, data: dict, **kwargs):
        """创建监控模板"""
        return self.client.run("create_monitor_plugin", data=data, **kwargs)

    def create_metric_group(self, data: dict, **kwargs):
        """创建指标分组"""
        return self.client.run("create_metric_group", data=data, **kwargs)

    def create_metric(self, data: dict, **kwargs):
        """创建监控指标"""
        return self.client.run("create_metric", data=data, **kwargs)

    def create_monitor_policy(self, data: dict, **kwargs):
        """创建监控告警策略"""
        return self.client.run("create_monitor_policy", data=data, **kwargs)

    def search_monitor_policies(self, name: str, **kwargs):
        """按名称查询监控告警策略（允许同名多条；写操作请用 policy_id）。"""
        return self.client.run("search_monitor_policies", name=name, **kwargs)

    def delete_monitor_policy(self, policy_id, **kwargs):
        """删除监控告警策略"""
        return self.client.run("delete_monitor_policy", policy_id=policy_id, **kwargs)

    def list_monitor_policy_groups(self, monitor_object_id=None, name=None, page=1, page_size=20, **kwargs):
        """查询当前数据范围内的策略组。"""
        return self.client.run(
            "list_monitor_policy_groups",
            monitor_object_id=monitor_object_id,
            name=name,
            page=page,
            page_size=page_size,
            **kwargs,
        )

    def get_monitor_policy_group(self, group_id, **kwargs):
        """查询策略组详情和组内规则的告警条件。"""
        return self.client.run("get_monitor_policy_group", group_id=group_id, **kwargs)

    def list_monitor_policy_group_members(self, group_id, page=1, page_size=20, **kwargs):
        """查询策略组成员。"""
        return self.client.run(
            "list_monitor_policy_group_members",
            group_id=group_id,
            page=page,
            page_size=page_size,
            **kwargs,
        )

    def get_monitor_instance_policy(self, instance_id, **kwargs):
        """查询实例所在策略组和覆盖它的单策略。"""
        return self.client.run("get_monitor_instance_policy", instance_id=instance_id, **kwargs)

    def list_standalone_monitor_policies(self, monitor_object_id=None, name=None, instance_id=None, page=1, page_size=20, **kwargs):
        """查询单策略。组内规则不在结果里。"""
        return self.client.run(
            "list_standalone_monitor_policies",
            monitor_object_id=monitor_object_id,
            name=name,
            instance_id=instance_id,
            page=page,
            page_size=page_size,
            **kwargs,
        )

    def get_standalone_monitor_policy(self, policy_id, **kwargs):
        """查询单策略告警条件。组内规则会返回所属策略组。"""
        return self.client.run("get_standalone_monitor_policy", policy_id=policy_id, **kwargs)

    def list_monitor_condition_metrics(self, monitor_object_id, **kwargs):
        """查询可用来编写告警条件的指标。不返回查询语句。"""
        return self.client.run("list_monitor_condition_metrics", monitor_object_id=monitor_object_id, **kwargs)

    def preview_monitor_policy_change(self, action, payload=None, **kwargs):
        """预览策略修改。不落库，返回一次性确认令牌。"""
        return self.client.run("preview_monitor_policy_change", action=action, payload=payload, **kwargs)

    def apply_monitor_policy_change(self, action, payload=None, confirm_token=None, **kwargs):
        """按预览时的同一份内容保存策略修改。"""
        return self.client.run(
            "apply_monitor_policy_change",
            action=action,
            payload=payload,
            confirm_token=confirm_token,
            **kwargs,
        )

    def monitor_objects(self, **kwargs):
        """查询监控对象列表"""
        return self.client.run("monitor_objects", **kwargs)

    def monitor_object_instance_count(self, **kwargs):
        """统计监控对象实例数量。携带 user_info 时按授权范围聚合。"""
        return self.client.run("monitor_object_instance_count", **kwargs)

    def license_instance_count(self, **kwargs):
        """许可管理专用：已启用且属于收费对象目录的监控资产实例数量。"""
        return self.client.run("license_monitor_instance_count", **kwargs)

    def monitor_metrics(self, monitor_obj_id: str, **kwargs):
        """查询指标信息"""
        return self.client.run("monitor_metrics", monitor_obj_id=monitor_obj_id, **kwargs)

    def query_monitor_instances(self, monitor_object_id, page=1, page_size=20, keyword=None, analysis_mode="detail", **kwargs):
        """分页查询监控实例。keyword 在分页前按名称、IP、实例 ID 过滤。"""
        payload = {
            "monitor_object_id": monitor_object_id,
            "page": page,
            "page_size": page_size,
            "analysis_mode": analysis_mode,
        }
        if keyword:
            payload["keyword"] = keyword
        return self.client.run("query_monitor_instances", **payload, **kwargs)

    def monitor_object_instances(self, monitor_obj_id: str, **kwargs):
        """查询监控对象实例列表
        monitor_obj_id: 监控对象ID
        user_info: {
            team: 当前组织ID
            user: 用户对象或用户名
        }
        """
        return self.client.run("monitor_object_instances", monitor_obj_id=monitor_obj_id, **kwargs)

    def monitor_instance_metrics(self, query_data: dict, **kwargs):
        """查询实例已监控指标清单
        query_data: {
            "monitor_obj_id": str,
            "instance_id": str,
            "only_with_data": bool,
            "lookback": str | int,
            "page": int,
            "page_size": int,
        }
        user_info: {
            team: 当前组织ID
            user: 用户对象或用户名
        }
        """
        return self.client.run("monitor_instance_metrics", query_data=query_data, **kwargs)

    def query_monitor_data_by_metric(self, query_data: dict, **kwargs):
        """查询监控数据
        query_data: {
            "monitor_obj_id": str,
            "metric": str,
            "start": int,
            "end": int,
            "step": str | int,
            "instance_ids": list[str],
            "dimensions": dict[str, str]
        }
        返回: {
            "result": bool,
            "data": VictoriaMetrics query_range 原始结果,
            "message": str,
        }
        兼容历史字段:
            monitor_object_id -> monitor_obj_id
            start_time -> start
            end_time -> end
        user_info: {
            team: 当前组织ID
            user: 用户对象或用户名
        }
        返回 data: {
            "monitor_obj_id": str,
            "instance_id": str,
            "count": int,
            "page": int,
            "page_size": int,
            "items": list,
        }
        """
        return self.client.run("query_monitor_data_by_metric", query_data=query_data, **kwargs)

    def query_monitor_alert_segments(self, query_data: dict, **kwargs):
        """查询监控模块策略产生的异常段
        query_data: {
            "monitor_obj_id": str,
            "start": str | int,
            "end": str | int,
            "instance_id": str,
            "instance_ids": list[str],
            "status": str | list[str],
            "level": str | list[str],
            "alert_type": str | list[str],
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
        return self.client.run("query_monitor_alert_segments", query_data=query_data, **kwargs)

    def query_latest_active_alerts(self, query_data: dict, **kwargs):
        """查询当前用户可访问范围内最新活跃告警
        query_data: {
            "monitor_obj_id": str,
            "limit": int,
            "instance_id": str,
            "instance_ids": list[str],
            "level": str | list[str],
            "alert_type": str | list[str],
        }
        user_info: {
            team: 当前组织ID,
            user: 用户对象或用户名,
            include_children: 是否包含子组织,
        }
        返回 data: {
            "count": int,
            "items": list,
        }
        monitor_obj_id 为可选，用于收窄到指定监控对象。
        """
        return self.client.run("query_latest_active_alerts", query_data=query_data, **kwargs)

    def query_latest_interface_metrics(self, instance_ids=None, **kwargs):
        """按监控实例批量查询接口最新 IF-MIB 值（含 ifDescr）。"""
        return self.client.run(
            "query_latest_interface_metrics",
            instance_ids=instance_ids,
            **kwargs,
        )

    def get_host_instance_list(self, **kwargs):
        """查询当前组织权限范围内的主机实例，供下拉选项使用。"""
        return self.client.run("get_host_instance_list", **kwargs)

    def get_host_metric_range(self, **kwargs):
        """按所选主机查询单一指标时序，返回 {display_name: [[ts, value], ...]}。"""
        return self.client.run("get_host_metric_range", **kwargs)

    def get_host_resource_snapshot(self, **kwargs):
        """按所选主机返回 CPU/内存/磁盘均值与最高值快照。"""
        return self.client.run("get_host_resource_snapshot", **kwargs)

    def get_host_health_snapshot(self, **kwargs):
        """按所选主机返回正常/异常/无数据三态快照。未选主机不退化为全量。"""
        return self.client.run("get_host_health_snapshot", **kwargs)

    def get_process_health_snapshot(self, **kwargs):
        """按所选进程返回应用健康行。未选进程不退化为全量。"""
        return self.client.run("get_process_health_snapshot", **kwargs)

    def get_host_resource_top(self, metric_type: str, **kwargs):
        """查询主机资源使用率 Top10，可选 instance_ids 收窄。"""
        return self.client.run("get_host_resource_top", metric_type=metric_type, **kwargs)

    def summarize_metric_trend(self, query_data: dict, **kwargs):
        """用完整历史做趋势汇总，空 instance_ids 覆盖该对象全部已授权实例。"""
        return self.client.run("summarize_metric_trend", query_data=query_data, **kwargs)

    def get_host_resource_top_by_time(self, metric_type: str, **kwargs):
        """按时间窗查询主机资源使用率排行（Top N），支持 max/avg 聚合。"""
        return self.client.run("get_host_resource_top_by_time", metric_type=metric_type, **kwargs)

    def get_monitor_instance_list(self, **kwargs):
        """查询当前组织权限范围内的监控实例，供下拉选项使用。"""
        return self.client.run("get_monitor_instance_list", **kwargs)

    def query_metric_series(self, **kwargs):
        """按已注册指标名查询趋势或排行，未选实例不退化为全量。"""
        return self.client.run("query_metric_series", **kwargs)

    def get_zombie_host_report(self, **kwargs):
        """按所选 CMDB 主机查询僵尸机报表（阈值过滤后分页）。"""
        return self.client.run("get_zombie_host_report", **kwargs)
