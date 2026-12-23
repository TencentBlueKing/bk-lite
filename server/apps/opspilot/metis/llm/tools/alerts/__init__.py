"""Alert Center built-in toolset.

用当前用户身份查询统一告警中心的告警列表、详情与关联事件。只读，不支持认领或关闭。

说明：本模块 docstring 仅供 parse_tools_yml 入库与界面展示；
给大模型的调用约束写在各 @tool(description=...) 中，运行时从代码加载。
"""

from apps.opspilot.metis.llm.tools.alerts import queries
from apps.opspilot.metis.llm.tools.common.tool_exports import export_tools as _export_tools
from apps.opspilot.utils.db_cleanup import wrap_langchain_tool

CONSTRUCTOR_PARAMS = []

__all__ = _export_tools(
    globals(),
    queries.alerts_list_alerts,
    queries.alerts_get_alert_detail,
    queries.alerts_list_alert_events,
    wrap=wrap_langchain_tool,
)
