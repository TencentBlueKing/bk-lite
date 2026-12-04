"""Provide instructions for the shared local task workspace."""

from __future__ import annotations

import posixpath
from pathlib import Path

from langchain.agents.middleware import AgentMiddleware, ModelRequest
from langchain_core.messages import SystemMessage, ToolMessage

from apps.opspilot.services.python_sandbox.result_backend import RESULT_PATH
from apps.opspilot.services.python_sandbox.virtual_paths import rewrite_tool_paths

SANDBOX_GUIDANCE = (
    "【本地任务工作区】Python、Shell、技能 execute 用于处理本轮附件、工具结果和生成交付文件。"
    "目标主机或容器节点的操作只走授权作业工具，按作业流程确认；目标不明时先确定目标。"
    "作业工具不可用或缺少权限时说明阻碍，禁止用本地执行工具探测或变更 Server 和目标节点。"
    "这些本地工具在 Server 内以子进程执行，共享本轮工作目录和依赖，每次调用是新进程。"
    "当前工作目录是 {workspace}，可用相对路径；环境变量 OPSPILOT_WORKSPACE 指向该目录。"
    "Shell 的当前目录就是本轮任务目录，命令用相对路径，例如 attachments/read.py、skills/<技能包id>/scripts/。"
    "read_file、write_file、edit_file、ls、grep、glob 只接受以 / 开头的虚拟路径，例如目录中给出的 /skills/<技能包id>/SKILL.md、/attachments/、/large_tool_results/。"
    "技能包 id 不是显示名称。"
    "不要把盘符路径传给这些文件工具。"
    "本地命令中的 /tmp 等绝对路径指向 Server。这不是容器或宿主隔离环境，命令拥有 Server 运行用户的权限。"
    "使用 Server 已安装的库和命令，不要假定系统安装了浏览器、Office 或特定字体。"
    "Shell 和 Python 用相对路径 large_tool_results/<文件名> 读取完整工具结果，"
    "read_file/grep 用虚拟路径 /large_tool_results/<文件名>。读取不需要重新执行业务工具。"
    "大 JSON 优先用 ijson 逐条读取，CSV 用 pandas chunksize，避免全量加载。"
    "HTML 使用 UTF-8 和开启 autoescape 的 Jinja2；PDF 必须显式注册可用中文字体。"
    "额外 Python 包用 python -m pip install（PIP_TARGET 已指向本轮 .packages）；"
    '若无 pip，用 uv pip install --target "$PIP_TARGET"。不要使用 --user 或改装 Server 全局环境。'
    "Node CLI 用 npm install -g，安装目录为本轮 .local，bin 已在 PATH。"
    "Python 默认超时 60 秒，Shell/技能默认 120 秒，输出最多 64 KiB。"
    "本轮结束会清理目录，文件生成后必须通过 generate_attachment_file 的 sandbox_path 保存附件。"
)


class PythonSandboxMiddleware(AgentMiddleware):
    def __init__(self, sandbox):
        super().__init__()
        self.sandbox = sandbox

    def _with_guidance(self, request: ModelRequest) -> ModelRequest:
        guidance = SANDBOX_GUIDANCE
        files = self.sandbox.files()
        if files:
            guidance += "本轮已保存结果：" + ", ".join(RESULT_PATH + Path(path).name for path in files)
        system = request.system_message
        if system is None:
            system = SystemMessage(content=guidance)
        else:
            blocks = list(system.content) if isinstance(system.content, list) else [{"type": "text", "text": system.content}]
            system = system.model_copy(update={"content": [*blocks, {"type": "text", "text": guidance}]})
        return request.override(system_message=system)

    def wrap_model_call(self, request, handler):
        return handler(self._with_guidance(request))

    async def awrap_model_call(self, request, handler):
        return await handler(self._with_guidance(request))

    def _prepare_tool_call(self, request):
        call = request.tool_call
        # 工作区还没建时没有本机路径可换，读 workspace 会把目录提前建出来。
        root = self.sandbox._root
        if root is not None:
            rewritten = rewrite_tool_paths(call, str(root))
            if rewritten is not call:
                request = request.override(tool_call=rewritten)
                call = rewritten
        if call.get("name") not in {"write_file", "edit_file"}:
            return request, None
        path = posixpath.normpath("/" + str((call.get("args") or {}).get("file_path") or "").lstrip("/"))
        if path.startswith(RESULT_PATH):
            return request, ToolMessage(content="已保存的工具结果只读。", tool_call_id=call.get("id", ""), name=call["name"], status="error")
        return request, None

    def wrap_tool_call(self, request, handler):
        request, denied = self._prepare_tool_call(request)
        return denied if denied is not None else handler(request)

    async def awrap_tool_call(self, request, handler):
        request, denied = self._prepare_tool_call(request)
        return denied if denied is not None else await handler(request)
