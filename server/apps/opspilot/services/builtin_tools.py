from collections.abc import Callable
from importlib import import_module
from typing import NamedTuple

from apps.core.utils.loader import LanguageLoader
from apps.opspilot.metis.llm.tools import conversation_skill_package as conversation_skill_package_tools

BUILTIN_MONITOR_TOOL_ID = -6
BUILTIN_MONITOR_TOOL_NAME = "monitor"

BUILTIN_ATTACHMENT_FILE_TOOL_ID = -5
BUILTIN_ATTACHMENT_FILE_TOOL_NAME = "attachment_file"

BUILTIN_REDIS_TOOL_ID = -1
BUILTIN_REDIS_TOOL_NAME = "redis"

BUILTIN_MYSQL_TOOL_ID = -2
BUILTIN_MYSQL_TOOL_NAME = "mysql"

BUILTIN_ORACLE_TOOL_ID = -3
BUILTIN_ORACLE_TOOL_NAME = "oracle"

BUILTIN_MSSQL_TOOL_ID = -4
BUILTIN_MSSQL_TOOL_NAME = "mssql"

BUILTIN_CMDB_TOOL_ID = -7
BUILTIN_CMDB_TOOL_NAME = "cmdb"

BUILTIN_ALERTS_TOOL_ID = -8
BUILTIN_ALERTS_TOOL_NAME = "alerts"

BUILTIN_LOG_TOOL_ID = -9
BUILTIN_LOG_TOOL_NAME = "log"

BUILTIN_ACTIVEDIRECTORY_TOOL_ID = -10
BUILTIN_ACTIVEDIRECTORY_TOOL_NAME = "activedirectory"

BUILTIN_MLOPS_TOOL_ID = -11
BUILTIN_MLOPS_TOOL_NAME = "mlops"

BUILTIN_JOB_MGMT_TOOL_ID = -12
BUILTIN_JOB_MGMT_TOOL_NAME = "job_mgmt"

BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_ID = -13
BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_NAME = "conversation_skill_package"

IDENTITY_ONLY_BUILTIN_TOOLS = {
    BUILTIN_MONITOR_TOOL_ID: BUILTIN_MONITOR_TOOL_NAME,
    BUILTIN_CMDB_TOOL_ID: BUILTIN_CMDB_TOOL_NAME,
    BUILTIN_ALERTS_TOOL_ID: BUILTIN_ALERTS_TOOL_NAME,
    BUILTIN_LOG_TOOL_ID: BUILTIN_LOG_TOOL_NAME,
    BUILTIN_JOB_MGMT_TOOL_ID: BUILTIN_JOB_MGMT_TOOL_NAME,
    BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_ID: BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_NAME,
}


def selected_tools_include_conversation_skill_package(tools) -> bool:
    """请求里的已选工具含目录名、rawName 或内置 id -13 时，才允许生成技能包。"""
    for tool in tools or []:
        if not isinstance(tool, dict):
            continue
        if tool.get("id") == BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_ID:
            return True
        if tool.get("rawName") == BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_NAME:
            return True
        if tool.get("name") == BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_NAME:
            return True
    return False


def _get_display_name(loader: LanguageLoader, tool_name: str, default: str) -> str:
    """获取工具的展示名称（中英文）。

    复用 language 目录下的 yaml 翻译映射（``tools.{tool_name}.name``），
    未配置翻译时回退到传入的 default（英文展示名）。
    """
    return loader.get(f"tools.{tool_name}.name") or default


def _build_kwargs_from_params(constructor_params):
    return [
        {
            "key": item["name"],
            "value": "",
            "type": item["type"],
            "isRequired": item["required"],
            "description": item["description"],
        }
        for item in constructor_params
    ]


def _build_sub_tools(tool_name, exports, loader: LanguageLoader):
    sub_tools = []
    for name in exports:
        if name == "CONSTRUCTOR_PARAMS":
            continue
        sub_tools.append(
            {
                "name": name,
                "description": loader.get(f"tools.{tool_name}.tools.{name}.description") or "",
            }
        )
    return sub_tools


def _build_builtin_tool(loader: LanguageLoader, tool_id, tool_name, default_display, exports, constructor_params=(), *, default_description=None):
    if default_description is None:
        default_description = f"{default_display} built-in tool"
    description = loader.get(f"tools.{tool_name}.description") or default_description
    return {
        "id": tool_id,
        "name": tool_name,
        "display_name": _get_display_name(loader, tool_name, default_display),
        "description": description,
        "description_tr": description,
        "icon": "gongjuji",
        "team": [],
        "tags": [],
        "params": {
            "name": tool_name,
            "url": f"langchain:{tool_name}",
            "kwargs": _build_kwargs_from_params(constructor_params),
            "enable_auth": False,
            "auth_token": "",
        },
        "is_build_in": True,
        "tools": _build_sub_tools(tool_name, exports, loader),
    }


def _runtime_tool(tool_name, prompt=""):
    return {
        "name": tool_name,
        "url": f"langchain:{tool_name}",
        "enable_auth": False,
        "auth_token": "",
        "extra_tools_prompt": prompt,
    }


class BuiltinTool(NamedTuple):
    descriptor: Callable[[LanguageLoader], dict]
    runtime: Callable[[dict], dict]


BUILTIN_TOOLS: dict[str, BuiltinTool] = {}


def _register(
    tool_id: int,
    name: str,
    display: str,
    *,
    module: str | None = None,
    constructor: bool = False,
    description: str | None = None,
    runtime: Callable[[dict], dict] | None = None,
) -> BuiltinTool:
    def descriptor(loader: LanguageLoader):
        # 仅在目录需要补入该项时加载连接器，模块名由下方固定注册表指定。
        tools = import_module(f"apps.opspilot.metis.llm.tools.{module or name}")
        params = tools.CONSTRUCTOR_PARAMS if constructor else ()
        return _build_builtin_tool(loader, tool_id, name, display, tools.__all__, params, default_description=description)

    def identity_runtime(tool_kwargs):
        return _runtime_tool(name)

    entry = BuiltinTool(descriptor, runtime or identity_runtime)
    BUILTIN_TOOLS[name] = entry
    return entry


def build_builtin_attachment_file_runtime_tool(tool_kwargs):
    return {**_runtime_tool(BUILTIN_ATTACHMENT_FILE_TOOL_NAME), "extra_param_prompt": tool_kwargs or {}}


def build_builtin_redis_runtime_tool(tool_kwargs):
    from apps.opspilot.metis.llm.tools.redis.connection import get_redis_instances_prompt

    return _runtime_tool(BUILTIN_REDIS_TOOL_NAME, get_redis_instances_prompt(tool_kwargs))


def build_builtin_mysql_runtime_tool(tool_kwargs):
    from apps.opspilot.metis.llm.tools.mysql.connection import get_mysql_instances_prompt

    return _runtime_tool(BUILTIN_MYSQL_TOOL_NAME, get_mysql_instances_prompt(tool_kwargs))


def build_builtin_oracle_runtime_tool(tool_kwargs):
    from apps.opspilot.metis.llm.tools.oracle.connection import get_oracle_instances_prompt

    return _runtime_tool(BUILTIN_ORACLE_TOOL_NAME, get_oracle_instances_prompt(tool_kwargs))


def build_builtin_mssql_runtime_tool(tool_kwargs):
    from apps.opspilot.metis.llm.tools.mssql.connection import get_mssql_instances_prompt

    return _runtime_tool(BUILTIN_MSSQL_TOOL_NAME, get_mssql_instances_prompt(tool_kwargs))


def build_builtin_activedirectory_runtime_tool(tool_kwargs):
    from apps.opspilot.metis.llm.tools.activedirectory.connection import get_ad_instances_prompt

    return _runtime_tool(BUILTIN_ACTIVEDIRECTORY_TOOL_NAME, get_ad_instances_prompt(tool_kwargs))


def build_builtin_mlops_runtime_tool(tool_kwargs):
    # 导入 bindings 会执行 mlops 包初始化，连带加载聚类工具和日志 RPC。只在组装这个运行时工具时导入。
    from apps.opspilot.metis.llm.tools.mlops.bindings import prompts_by_tool

    return {**_runtime_tool(BUILTIN_MLOPS_TOOL_NAME), "extra_param_prompt": {"prompts_by_tool": prompts_by_tool(tool_kwargs)}}


def build_builtin_job_mgmt_runtime_tool(tool_kwargs):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import JOB_MGMT_PROMPT

    return _runtime_tool(BUILTIN_JOB_MGMT_TOOL_NAME, JOB_MGMT_PROMPT)


# 未保存的工具按注册顺序补入目录和会话。
build_builtin_attachment_file_tool = _register(
    BUILTIN_ATTACHMENT_FILE_TOOL_ID,
    BUILTIN_ATTACHMENT_FILE_TOOL_NAME,
    "Attachment File",
    module="attachment",
    description="Workflow attachment built-in tool",
    constructor=True,
    runtime=build_builtin_attachment_file_runtime_tool,
).descriptor
build_builtin_monitor_tool, build_builtin_monitor_runtime_tool = _register(
    BUILTIN_MONITOR_TOOL_ID, BUILTIN_MONITOR_TOOL_NAME, "Monitor"
)
build_builtin_cmdb_tool, build_builtin_cmdb_runtime_tool = _register(
    BUILTIN_CMDB_TOOL_ID, BUILTIN_CMDB_TOOL_NAME, "CMDB"
)
build_builtin_alerts_tool, build_builtin_alerts_runtime_tool = _register(
    BUILTIN_ALERTS_TOOL_ID, BUILTIN_ALERTS_TOOL_NAME, "Alerts"
)
build_builtin_log_tool, build_builtin_log_runtime_tool = _register(
    BUILTIN_LOG_TOOL_ID, BUILTIN_LOG_TOOL_NAME, "Log"
)
build_builtin_redis_tool = _register(
    BUILTIN_REDIS_TOOL_ID, BUILTIN_REDIS_TOOL_NAME, "Redis", constructor=True, runtime=build_builtin_redis_runtime_tool
).descriptor
build_builtin_mysql_tool = _register(
    BUILTIN_MYSQL_TOOL_ID, BUILTIN_MYSQL_TOOL_NAME, "MySQL", constructor=True, runtime=build_builtin_mysql_runtime_tool
).descriptor
build_builtin_oracle_tool = _register(
    BUILTIN_ORACLE_TOOL_ID, BUILTIN_ORACLE_TOOL_NAME, "Oracle", constructor=True, runtime=build_builtin_oracle_runtime_tool
).descriptor
build_builtin_mssql_tool = _register(
    BUILTIN_MSSQL_TOOL_ID, BUILTIN_MSSQL_TOOL_NAME, "MSSQL", constructor=True, runtime=build_builtin_mssql_runtime_tool
).descriptor
build_builtin_activedirectory_tool = _register(
    BUILTIN_ACTIVEDIRECTORY_TOOL_ID,
    BUILTIN_ACTIVEDIRECTORY_TOOL_NAME,
    "Active Directory",
    constructor=True,
    runtime=build_builtin_activedirectory_runtime_tool,
).descriptor
build_builtin_mlops_tool = _register(
    BUILTIN_MLOPS_TOOL_ID, BUILTIN_MLOPS_TOOL_NAME, "MLOps", constructor=True, runtime=build_builtin_mlops_runtime_tool
).descriptor
build_builtin_job_mgmt_tool = _register(
    BUILTIN_JOB_MGMT_TOOL_ID, BUILTIN_JOB_MGMT_TOOL_NAME, "Job management", runtime=build_builtin_job_mgmt_runtime_tool
).descriptor
build_builtin_conversation_skill_package_tool, build_builtin_conversation_skill_package_runtime_tool = _register(
    BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_ID,
    BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_NAME,
    "生成技能包",
    description=(conversation_skill_package_tools.__doc__ or "").strip(),
)
