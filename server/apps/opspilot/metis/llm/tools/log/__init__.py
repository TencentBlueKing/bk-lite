"""Log Center built-in toolset.

用当前用户身份查询日志：列出可访问分组，按关键词做结构化检索，复杂场景可用原生 LogsQL。

说明：本模块 docstring 仅供 parse_tools_yml 入库与界面展示；
给大模型的调用约束写在各 @tool(description=...) 中，运行时从代码加载。
"""

from apps.opspilot.metis.llm.tools.common.tool_exports import export_tools as _export_tools
from apps.opspilot.metis.llm.tools.log import queries
from apps.opspilot.utils.db_cleanup import wrap_langchain_tool

CONSTRUCTOR_PARAMS = []

__all__ = _export_tools(
    globals(),
    queries.log_list_groups,
    queries.log_search_structured,
    queries.log_search_raw,
    wrap=wrap_langchain_tool,
)
