"""可选启动参数缺键时补空串。

启动命令里单独成词的 $IS_ASM 这类占位符，旧配置没有对应环境变量时会被原样传给进程。
关闭的合法值是空串。已有值（含用户明确关闭写入的空串）保持不变。
HOST、PORT 等必填参数不在此列。
"""

import re

OPTIONAL_BARE_EXECUTE_ARGS = frozenset(
    {
        "IS_ASM",
        "IS_RAC",
        "IS_ARCHIVELOG",
        "IS_DATAGUARD",
        "QUERY_TIMEOUT_ARG",
        "MAX_OPEN_CONNS_ARG",
        "MAX_IDLE_CONNS_ARG",
        "CUSTOM_METRICS_ARG",
    }
)
_BARE_EXECUTE_ARG = re.compile(r"(?:^|\s)\$([A-Za-z_][A-Za-z0-9_]*)(?=\s|$)")


def fill_missing_optional_execute_args(execute_parameters, env_config):
    """把命令里缺失的可选占位符补成空串。返回原字典。"""
    if not isinstance(env_config, dict):
        return env_config
    for name in _BARE_EXECUTE_ARG.findall(execute_parameters or ""):
        if name in OPTIONAL_BARE_EXECUTE_ARGS and name not in env_config:
            env_config[name] = ""
    return env_config
