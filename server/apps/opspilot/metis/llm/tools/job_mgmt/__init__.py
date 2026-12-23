"""作业管理内置工具。

用当前用户和当前组织执行脚本库脚本、四种自定义脚本，并分发本会话暂存文件。
列出 Playbook 路径只用于查看，这些工具不能执行 Playbook。
脚本输出供用户查看和模型分析，大结果复用任务工作区文件读取。文件分发的终态只看成功或失败；还在执行或提交后查询失败时给出作业记录链接。
"""

from apps.opspilot.metis.llm.tools.common.tool_exports import export_tools as _export_tools
from apps.opspilot.metis.llm.tools.job_mgmt import tools
from apps.opspilot.utils.db_cleanup import wrap_langchain_tool

CONSTRUCTOR_PARAMS = []

_TOOLS = (
    tools.job_mgmt_list_scripts,
    tools.job_mgmt_list_executions,
    tools.job_mgmt_list_playbook_scripts,
    tools.job_mgmt_describe_script,
    tools.job_mgmt_search_targets,
    tools.job_mgmt_list_targets,
    tools.job_mgmt_run_library,
    tools.job_mgmt_run_custom,
    tools.job_mgmt_distribute,
    tools.job_mgmt_query,
    tools.job_mgmt_schedule_watch,
)
JOB_TOOL_NAMES = frozenset(tool.name for tool in _TOOLS)
JOB_TARGET_ACTION_NAMES = frozenset(tool.name for tool in _TOOLS if (tool.metadata or {}).get("consumes_resource") == "job_mgmt.target")
__all__ = _export_tools(globals(), *_TOOLS, wrap=wrap_langchain_tool)
del _TOOLS
