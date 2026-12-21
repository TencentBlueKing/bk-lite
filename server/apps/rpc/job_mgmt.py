"""Job Management RPC Client"""

import os

from apps.core.logger import job_logger as logger
from apps.rpc.base import AppClient, RpcClient
from apps.rpc.exceptions import RpcLocalClientRequiredError


class JobMgmt:
    """作业管理 RPC 客户端"""

    def __init__(self, is_local_client=False):
        is_local_client = os.getenv("IS_LOCAL_RPC", "0") == "1" or is_local_client
        self.is_local_client = is_local_client
        self.client = AppClient("apps.job_mgmt.nats_api") if is_local_client else RpcClient()

    def get_module_data(self, **kwargs):
        """
        获取模块数据

        :param module: 模块
        :param child_module: 子模块
        :param page: 页码
        :param page_size: 页条目数
        :param group_id: 组ID
        """
        return self.client.run("get_job_mgmt_module_data", **kwargs)

    def get_module_list(self):
        """获取模块列表"""
        return self.client.run("get_job_mgmt_module_list")

    def job_script_execute(self, data):
        """触发脚本执行（NATS）。data 见 apps.job_mgmt.nats_api.job_script_execute。"""
        return self.client.run("job_script_execute", data)

    def job_opspilot_action(self, data, timeout=30):
        """OpsPilot 作业调用。远程走 NATS；只有 IS_LOCAL_RPC=1 才在调用时加载作业模块。"""

        if self.is_local_client:
            return AppClient("apps.job_mgmt.nats_opspilot").run("job_opspilot_action", data)
        return self.client.run("job_opspilot_action", data, _timeout=timeout)

    def _run_local_automation(self, operation, *args):
        if not self.is_local_client:
            logger.warning("RPC local client required: operation=%s", operation)
            raise RpcLocalClientRequiredError(operation)
        return self.client.run(operation, *args)

    def execute_automation_script(self, data, actor_context):
        return self._run_local_automation("execute_automation_script_local", data, actor_context)

    def execute_automation_template(self, data, actor_context):
        return self._run_local_automation("execute_automation_template_local", data, actor_context)

    def execute_automation_file_distribute(self, data, actor_context):
        return self._run_local_automation("execute_automation_file_distribute_local", data, actor_context)

    def get_automation_execution_statuses(self, data, actor_context):
        return self._run_local_automation("get_automation_execution_statuses_local", data, actor_context)

    def get_automation_execution_detail(self, data, actor_context):
        return self._run_local_automation("get_automation_execution_detail_local", data, actor_context)

    def cancel_automation_execution(self, data, actor_context):
        return self._run_local_automation("cancel_automation_execution_local", data, actor_context)

    def list_automation_targets(self, data, actor_context):
        return self._run_local_automation("list_automation_targets_local", data, actor_context)

    def get_script(self, script_id, team=None):
        """读取单个脚本模板完整详情（content/params/script_type/timeout）。

        走 job_mgmt 的 job_script_detail 接口（get_job_mgmt_module_data 只返回 {id,name}，拿不到 content/params）。
        """
        resp = self.client.run("job_script_detail", {"id": script_id, "team": list(team or [])}) or {}
        if not resp.get("result"):
            return None
        return resp.get("data")

    def list_scripts(self, group_id, page=1, page_size=1000, team=None):
        """脚本列表（供告警动作选择作业）。按团队(group_id)过滤，返回 {count, items:[{id,name}]}。

        get_job_mgmt_module_data 需要 module/child_module/page/page_size/group_id 五个独立参数，必须按关键字传（参见 get_module_data）。
        team 为当前调用方已授权团队 ID 列表，用于避免直接信任 group_id。
        """
        return self.client.run(
            "get_job_mgmt_module_data",
            module="script",
            child_module=None,
            page=page,
            page_size=page_size,
            group_id=group_id,
            team=team,
        )
