"""CMDB built-in toolset.

用当前用户身份查询和变更 BK-Lite CMDB 资产：模型、实例增删改查、关联与拓扑、全文检索。
权限由服务端按调用方身份校验。

说明：本模块 docstring 仅供 parse_tools_yml 入库与界面展示；
给大模型的调用约束写在各 @tool(description=...) 中，运行时从代码加载。
"""

from apps.opspilot.metis.llm.tools.cmdb import associations, instances, models, search
from apps.opspilot.metis.llm.tools.common.tool_exports import export_tools as _export_tools
from apps.opspilot.utils.db_cleanup import wrap_langchain_tool

CONSTRUCTOR_PARAMS = []

__all__ = _export_tools(
    globals(),
    models.cmdb_list_models,
    models.cmdb_get_model_info,
    models.cmdb_list_model_attrs,
    instances.cmdb_search_instances,
    instances.cmdb_get_instance,
    instances.cmdb_get_monitor_ids,
    instances.cmdb_create_instance,
    instances.cmdb_update_instance,
    instances.cmdb_batch_update_instances,
    instances.cmdb_delete_instance,
    instances.cmdb_batch_delete_instances,
    instances.cmdb_topo_search,
    instances.cmdb_topo_expand,
    associations.cmdb_list_model_associations,
    associations.cmdb_list_instance_associations,
    associations.cmdb_list_associated_instances,
    associations.cmdb_create_instance_association,
    associations.cmdb_delete_instance_association,
    search.cmdb_fulltext_search_stats,
    search.cmdb_fulltext_search_by_model,
    wrap=wrap_langchain_tool,
)
