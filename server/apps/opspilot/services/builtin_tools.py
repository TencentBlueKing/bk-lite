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

BUILTIN_OPENAPI_HTTP_TOOL_ID = -14
BUILTIN_OPENAPI_HTTP_TOOL_NAME = "openapi_http"

IDENTITY_ONLY_BUILTIN_TOOLS = {
    BUILTIN_OPENAPI_HTTP_TOOL_ID: BUILTIN_OPENAPI_HTTP_TOOL_NAME,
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


def _build_identity_only_builtin_tool(loader: LanguageLoader, tool_id, tool_name, default_display, default_description, exports):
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
            "kwargs": [],
            "enable_auth": False,
            "auth_token": "",
        },
        "is_build_in": True,
        "tools": _build_sub_tools(tool_name, exports, loader),
    }


def _build_identity_only_runtime_tool(tool_name):
    return {
        "name": tool_name,
        "url": f"langchain:{tool_name}",
        "enable_auth": False,
        "auth_token": "",
        "extra_tools_prompt": "",
    }


def build_builtin_openapi_http_tool(loader: LanguageLoader):
    return _build_identity_only_builtin_tool(
        loader,
        BUILTIN_OPENAPI_HTTP_TOOL_ID,
        BUILTIN_OPENAPI_HTTP_TOOL_NAME,
        "Platform Actions",
        "With your current permissions, you can look up assets, metrics, alerts and logs, update assets, adjust monitoring policies and run jobs.",
        ["openapi_http"],
    )


def build_builtin_openapi_http_runtime_tool(tool_kwargs):
    return _build_identity_only_runtime_tool(BUILTIN_OPENAPI_HTTP_TOOL_NAME)


def build_builtin_monitor_tool(loader: LanguageLoader):
    from apps.opspilot.metis.llm.tools.monitor import __all__ as monitor_exports

    description = loader.get(f"tools.{BUILTIN_MONITOR_TOOL_NAME}.description") or "Monitor built-in tool"
    return {
        "id": BUILTIN_MONITOR_TOOL_ID,
        "name": BUILTIN_MONITOR_TOOL_NAME,
        "display_name": _get_display_name(loader, BUILTIN_MONITOR_TOOL_NAME, "Monitor"),
        "description": description,
        "description_tr": description,
        "icon": "gongjuji",
        "team": [],
        "tags": [],
        "params": {
            "name": BUILTIN_MONITOR_TOOL_NAME,
            "url": f"langchain:{BUILTIN_MONITOR_TOOL_NAME}",
            "kwargs": [],
            "enable_auth": False,
            "auth_token": "",
        },
        "is_build_in": True,
        "tools": _build_sub_tools(BUILTIN_MONITOR_TOOL_NAME, monitor_exports, loader),
    }


def build_builtin_monitor_runtime_tool(tool_kwargs):
    return _build_identity_only_runtime_tool(BUILTIN_MONITOR_TOOL_NAME)


def build_builtin_cmdb_tool(loader: LanguageLoader):
    from apps.opspilot.metis.llm.tools.cmdb import __all__ as cmdb_exports

    return _build_identity_only_builtin_tool(
        loader,
        BUILTIN_CMDB_TOOL_ID,
        BUILTIN_CMDB_TOOL_NAME,
        "CMDB",
        "CMDB built-in tool",
        cmdb_exports,
    )


def build_builtin_cmdb_runtime_tool(tool_kwargs):
    return _build_identity_only_runtime_tool(BUILTIN_CMDB_TOOL_NAME)


def build_builtin_alerts_tool(loader: LanguageLoader):
    from apps.opspilot.metis.llm.tools.alerts import __all__ as alerts_exports

    return _build_identity_only_builtin_tool(
        loader,
        BUILTIN_ALERTS_TOOL_ID,
        BUILTIN_ALERTS_TOOL_NAME,
        "Alerts",
        "Alerts built-in tool",
        alerts_exports,
    )


def build_builtin_alerts_runtime_tool(tool_kwargs):
    return _build_identity_only_runtime_tool(BUILTIN_ALERTS_TOOL_NAME)


def build_builtin_log_tool(loader: LanguageLoader):
    from apps.opspilot.metis.llm.tools.log import __all__ as log_exports

    return _build_identity_only_builtin_tool(
        loader,
        BUILTIN_LOG_TOOL_ID,
        BUILTIN_LOG_TOOL_NAME,
        "Log",
        "Log built-in tool",
        log_exports,
    )


def build_builtin_log_runtime_tool(tool_kwargs):
    return _build_identity_only_runtime_tool(BUILTIN_LOG_TOOL_NAME)


def build_builtin_attachment_file_tool(loader: LanguageLoader):
    from apps.opspilot.metis.llm.tools.attachment import CONSTRUCTOR_PARAMS as attachment_constructor_params
    from apps.opspilot.metis.llm.tools.attachment import __all__ as attachment_exports

    description = loader.get(f"tools.{BUILTIN_ATTACHMENT_FILE_TOOL_NAME}.description") or "Workflow attachment built-in tool"
    return {
        "id": BUILTIN_ATTACHMENT_FILE_TOOL_ID,
        "name": BUILTIN_ATTACHMENT_FILE_TOOL_NAME,
        "display_name": _get_display_name(loader, BUILTIN_ATTACHMENT_FILE_TOOL_NAME, "Attachment File"),
        "description": description,
        "description_tr": description,
        "icon": "gongjuji",
        "team": [],
        "tags": [],
        "params": {
            "name": BUILTIN_ATTACHMENT_FILE_TOOL_NAME,
            "url": f"langchain:{BUILTIN_ATTACHMENT_FILE_TOOL_NAME}",
            "kwargs": _build_kwargs_from_params(attachment_constructor_params),
            "enable_auth": False,
            "auth_token": "",
        },
        "is_build_in": True,
        "tools": _build_sub_tools(BUILTIN_ATTACHMENT_FILE_TOOL_NAME, attachment_exports, loader),
    }


def build_builtin_attachment_file_runtime_tool(tool_kwargs):
    return {
        "name": BUILTIN_ATTACHMENT_FILE_TOOL_NAME,
        "url": f"langchain:{BUILTIN_ATTACHMENT_FILE_TOOL_NAME}",
        "enable_auth": False,
        "auth_token": "",
        "extra_tools_prompt": "",
        "extra_param_prompt": tool_kwargs or {},
    }


def build_builtin_redis_tool(loader: LanguageLoader):
    from apps.opspilot.metis.llm.tools.redis import CONSTRUCTOR_PARAMS as redis_constructor_params
    from apps.opspilot.metis.llm.tools.redis import __all__ as redis_exports

    description = loader.get(f"tools.{BUILTIN_REDIS_TOOL_NAME}.description") or "Redis built-in tool"
    return {
        "id": BUILTIN_REDIS_TOOL_ID,
        "name": BUILTIN_REDIS_TOOL_NAME,
        "display_name": _get_display_name(loader, BUILTIN_REDIS_TOOL_NAME, "Redis"),
        "description": description,
        "description_tr": description,
        "icon": "gongjuji",
        "team": [],
        "tags": [],
        "params": {
            "name": BUILTIN_REDIS_TOOL_NAME,
            "url": f"langchain:{BUILTIN_REDIS_TOOL_NAME}",
            "kwargs": _build_kwargs_from_params(redis_constructor_params),
            "enable_auth": False,
            "auth_token": "",
        },
        "is_build_in": True,
        "tools": _build_sub_tools(BUILTIN_REDIS_TOOL_NAME, redis_exports, loader),
    }


def build_builtin_redis_runtime_tool(tool_kwargs):
    from apps.opspilot.metis.llm.tools.redis.connection import get_redis_instances_prompt

    return {
        "name": BUILTIN_REDIS_TOOL_NAME,
        "url": f"langchain:{BUILTIN_REDIS_TOOL_NAME}",
        "enable_auth": False,
        "auth_token": "",
        "extra_tools_prompt": get_redis_instances_prompt(tool_kwargs),
    }


def build_builtin_mysql_tool(loader: LanguageLoader):
    from apps.opspilot.metis.llm.tools.mysql import CONSTRUCTOR_PARAMS as mysql_constructor_params
    from apps.opspilot.metis.llm.tools.mysql import __all__ as mysql_exports

    description = loader.get(f"tools.{BUILTIN_MYSQL_TOOL_NAME}.description") or "MySQL built-in tool"
    return {
        "id": BUILTIN_MYSQL_TOOL_ID,
        "name": BUILTIN_MYSQL_TOOL_NAME,
        "display_name": _get_display_name(loader, BUILTIN_MYSQL_TOOL_NAME, "MySQL"),
        "description": description,
        "description_tr": description,
        "icon": "gongjuji",
        "team": [],
        "tags": [],
        "params": {
            "name": BUILTIN_MYSQL_TOOL_NAME,
            "url": f"langchain:{BUILTIN_MYSQL_TOOL_NAME}",
            "kwargs": _build_kwargs_from_params(mysql_constructor_params),
            "enable_auth": False,
            "auth_token": "",
        },
        "is_build_in": True,
        "tools": _build_sub_tools(BUILTIN_MYSQL_TOOL_NAME, mysql_exports, loader),
    }


def build_builtin_mysql_runtime_tool(tool_kwargs):
    from apps.opspilot.metis.llm.tools.mysql.connection import get_mysql_instances_prompt

    return {
        "name": BUILTIN_MYSQL_TOOL_NAME,
        "url": f"langchain:{BUILTIN_MYSQL_TOOL_NAME}",
        "enable_auth": False,
        "auth_token": "",
        "extra_tools_prompt": get_mysql_instances_prompt(tool_kwargs),
    }


def build_builtin_oracle_tool(loader: LanguageLoader):
    from apps.opspilot.metis.llm.tools.oracle import CONSTRUCTOR_PARAMS as oracle_constructor_params
    from apps.opspilot.metis.llm.tools.oracle import __all__ as oracle_exports

    description = loader.get(f"tools.{BUILTIN_ORACLE_TOOL_NAME}.description") or "Oracle built-in tool"
    return {
        "id": BUILTIN_ORACLE_TOOL_ID,
        "name": BUILTIN_ORACLE_TOOL_NAME,
        "display_name": _get_display_name(loader, BUILTIN_ORACLE_TOOL_NAME, "Oracle"),
        "description": description,
        "description_tr": description,
        "icon": "gongjuji",
        "team": [],
        "tags": [],
        "params": {
            "name": BUILTIN_ORACLE_TOOL_NAME,
            "url": f"langchain:{BUILTIN_ORACLE_TOOL_NAME}",
            "kwargs": _build_kwargs_from_params(oracle_constructor_params),
            "enable_auth": False,
            "auth_token": "",
        },
        "is_build_in": True,
        "tools": _build_sub_tools(BUILTIN_ORACLE_TOOL_NAME, oracle_exports, loader),
    }


def build_builtin_oracle_runtime_tool(tool_kwargs):
    from apps.opspilot.metis.llm.tools.oracle.connection import get_oracle_instances_prompt

    return {
        "name": BUILTIN_ORACLE_TOOL_NAME,
        "url": f"langchain:{BUILTIN_ORACLE_TOOL_NAME}",
        "enable_auth": False,
        "auth_token": "",
        "extra_tools_prompt": get_oracle_instances_prompt(tool_kwargs),
    }


def build_builtin_mssql_tool(loader: LanguageLoader):
    from apps.opspilot.metis.llm.tools.mssql import CONSTRUCTOR_PARAMS as mssql_constructor_params
    from apps.opspilot.metis.llm.tools.mssql import __all__ as mssql_exports

    description = loader.get(f"tools.{BUILTIN_MSSQL_TOOL_NAME}.description") or "MSSQL built-in tool"
    return {
        "id": BUILTIN_MSSQL_TOOL_ID,
        "name": BUILTIN_MSSQL_TOOL_NAME,
        "display_name": _get_display_name(loader, BUILTIN_MSSQL_TOOL_NAME, "MSSQL"),
        "description": description,
        "description_tr": description,
        "icon": "gongjuji",
        "team": [],
        "tags": [],
        "params": {
            "name": BUILTIN_MSSQL_TOOL_NAME,
            "url": f"langchain:{BUILTIN_MSSQL_TOOL_NAME}",
            "kwargs": _build_kwargs_from_params(mssql_constructor_params),
            "enable_auth": False,
            "auth_token": "",
        },
        "is_build_in": True,
        "tools": _build_sub_tools(BUILTIN_MSSQL_TOOL_NAME, mssql_exports, loader),
    }


def build_builtin_mssql_runtime_tool(tool_kwargs):
    from apps.opspilot.metis.llm.tools.mssql.connection import get_mssql_instances_prompt

    return {
        "name": BUILTIN_MSSQL_TOOL_NAME,
        "url": f"langchain:{BUILTIN_MSSQL_TOOL_NAME}",
        "enable_auth": False,
        "auth_token": "",
        "extra_tools_prompt": get_mssql_instances_prompt(tool_kwargs),
    }


def build_builtin_activedirectory_tool(loader: LanguageLoader):
    from apps.opspilot.metis.llm.tools.activedirectory import CONSTRUCTOR_PARAMS as ad_constructor_params
    from apps.opspilot.metis.llm.tools.activedirectory import __all__ as ad_exports

    description = loader.get(f"tools.{BUILTIN_ACTIVEDIRECTORY_TOOL_NAME}.description") or "Active Directory built-in tool"
    return {
        "id": BUILTIN_ACTIVEDIRECTORY_TOOL_ID,
        "name": BUILTIN_ACTIVEDIRECTORY_TOOL_NAME,
        "display_name": _get_display_name(loader, BUILTIN_ACTIVEDIRECTORY_TOOL_NAME, "Active Directory"),
        "description": description,
        "description_tr": description,
        "icon": "gongjuji",
        "team": [],
        "tags": [],
        "params": {
            "name": BUILTIN_ACTIVEDIRECTORY_TOOL_NAME,
            "url": f"langchain:{BUILTIN_ACTIVEDIRECTORY_TOOL_NAME}",
            "kwargs": _build_kwargs_from_params(ad_constructor_params),
            "enable_auth": False,
            "auth_token": "",
        },
        "is_build_in": True,
        "tools": _build_sub_tools(BUILTIN_ACTIVEDIRECTORY_TOOL_NAME, ad_exports, loader),
    }


def build_builtin_activedirectory_runtime_tool(tool_kwargs):
    from apps.opspilot.metis.llm.tools.activedirectory.connection import get_ad_instances_prompt

    return {
        "name": BUILTIN_ACTIVEDIRECTORY_TOOL_NAME,
        "url": f"langchain:{BUILTIN_ACTIVEDIRECTORY_TOOL_NAME}",
        "enable_auth": False,
        "auth_token": "",
        "extra_tools_prompt": get_ad_instances_prompt(tool_kwargs),
    }


def build_builtin_job_mgmt_tool(loader: LanguageLoader):
    from apps.opspilot.metis.llm.tools.job_mgmt import __all__ as job_exports

    return _build_identity_only_builtin_tool(
        loader,
        BUILTIN_JOB_MGMT_TOOL_ID,
        BUILTIN_JOB_MGMT_TOOL_NAME,
        "Job management",
        "Job management built-in tool",
        job_exports,
    )


def build_builtin_job_mgmt_runtime_tool(tool_kwargs):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import JOB_MGMT_PROMPT

    runtime = _build_identity_only_runtime_tool(BUILTIN_JOB_MGMT_TOOL_NAME)
    runtime["extra_tools_prompt"] = JOB_MGMT_PROMPT
    return runtime


def build_builtin_mlops_tool(loader: LanguageLoader):
    from apps.opspilot.metis.llm.tools.mlops import CONSTRUCTOR_PARAMS as mlops_constructor_params
    from apps.opspilot.metis.llm.tools.mlops import __all__ as mlops_exports

    description = loader.get(f"tools.{BUILTIN_MLOPS_TOOL_NAME}.description") or "MLOps built-in tool"
    return {
        "id": BUILTIN_MLOPS_TOOL_ID,
        "name": BUILTIN_MLOPS_TOOL_NAME,
        "display_name": _get_display_name(loader, BUILTIN_MLOPS_TOOL_NAME, "MLOps"),
        "description": description,
        "description_tr": description,
        "icon": "gongjuji",
        "team": [],
        "tags": [],
        "params": {
            "name": BUILTIN_MLOPS_TOOL_NAME,
            "url": f"langchain:{BUILTIN_MLOPS_TOOL_NAME}",
            "kwargs": _build_kwargs_from_params(mlops_constructor_params),
            "enable_auth": False,
            "auth_token": "",
        },
        "is_build_in": True,
        "tools": _build_sub_tools(BUILTIN_MLOPS_TOOL_NAME, mlops_exports, loader),
    }


def build_builtin_conversation_skill_package_tool(loader: LanguageLoader):
    return _build_identity_only_builtin_tool(
        loader,
        BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_ID,
        BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_NAME,
        "生成技能包",
        (conversation_skill_package_tools.__doc__ or "").strip(),
        conversation_skill_package_tools.__all__,
    )


def build_builtin_conversation_skill_package_runtime_tool(tool_kwargs):
    return _build_identity_only_runtime_tool(BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_NAME)


def build_builtin_mlops_runtime_tool(tool_kwargs):
    # 导入 bindings 会执行 mlops 包初始化，连带加载聚类工具和日志 RPC。只在组装这个运行时工具时导入。
    from apps.opspilot.metis.llm.tools.mlops.bindings import prompts_by_tool

    return {
        "name": BUILTIN_MLOPS_TOOL_NAME,
        "url": f"langchain:{BUILTIN_MLOPS_TOOL_NAME}",
        "enable_auth": False,
        "auth_token": "",
        "extra_tools_prompt": "",
        "extra_param_prompt": {"prompts_by_tool": prompts_by_tool(tool_kwargs)},
    }
