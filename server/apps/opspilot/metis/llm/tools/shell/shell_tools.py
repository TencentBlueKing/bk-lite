"""Shell commands execute in the Server's local task workspace."""

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.opspilot.services.python_sandbox.runtime import SandboxUnavailable


@tool(parse_docstring=True)
def shell_execute(commands: list[str], config: RunnableConfig) -> str:
    """用 Shell 处理本轮工作区文件与工具结果。目标主机或容器节点操作只走授权作业工具。

    在 Server 子进程执行，与 Python、技能 execute 共享本轮工作目录。使用相对路径处理本轮文件，
    用 large_tool_results/<文件名> 读取完整的工具结果。勿用本工具探测或变更 Server 和目标节点。
    命令列表在同一 shell 中依次执行，保留列表内的 cd 和变量；默认总超时 120 秒。
    非交互执行，合并输出最多 64 KiB。

    Args:
        commands: shell 命令列表，按顺序执行；遇到非零退出码是否继续由 shell 语义决定

    Returns:
        合并的标准输出和标准错误，执行失败时附带退出码
    """
    if not commands or any(not command.strip() for command in commands):
        raise ValueError("命令列表不能为空，且不能包含空命令")
    sandbox = (config or {}).get("configurable", {}).get("python_sandbox")
    if sandbox is None:
        return "Shell 执行环境不可用：当前任务没有配置工作区"
    try:
        # Preserve the old BashProcess batch semantics: one shell, sequential
        # commands, with cwd/variables shared inside this call.
        return sandbox.execute_command(";".join(commands)).output
    except SandboxUnavailable:
        return "Shell 执行环境不可用，请检查 Server 的 Shell 和任务工作目录"
