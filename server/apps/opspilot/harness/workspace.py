"""One local task directory shared by Pi file tools and business tools."""

from __future__ import annotations

import asyncio
import fnmatch
import hashlib
import json
import re
import uuid
from pathlib import Path
from typing import Literal

from asgiref.sync import sync_to_async
from pydantic import BaseModel, ConfigDict, Field

from apps.opspilot.metis.llm.chain.skill_sandbox import SkillSandboxMixin
from apps.opspilot.services.ppt_master_runtime import discard_ppt_run, execution_guidance
from apps.opspilot.services.python_sandbox.result_backend import RESULT_PATH
from apps.opspilot.services.python_sandbox.runtime import PythonSandbox, SandboxUnavailable
from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend
from apps.opspilot.services.python_sandbox.virtual_paths import to_virtual_path
from apps.opspilot.services.skill_executor.shell_guard import prepare_execute_command, validate_command
from apps.opspilot.services.skill_package.materializer import skill_dir_name

SANDBOX_GUIDANCE = (
    "【本地任务工作区】Python、Shell、技能 execute 用于处理本轮附件、工具结果和生成交付文件。"
    "目标主机或容器节点的操作只走授权作业工具，按作业流程确认；目标不明时先确定目标。"
    "作业工具不可用或缺少权限时说明阻碍，禁止用本地执行工具探测或变更 Server 和目标节点。"
    "这些本地工具在 Server 内以子进程执行，共享本轮工作目录和依赖，每次调用是新进程。"
    "Shell 的当前目录就是本轮任务目录，环境变量 OPSPILOT_WORKSPACE 指向该目录。"
    "本地命令用相对路径，例如 attachments/read.py、skills/<技能包id>/scripts/。"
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
    "本轮结束会清理目录。工作区写入仅供本轮使用。要交付现有成品，向 generate_attachment_file 传 sandbox_path。"
)


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Read(_Args):
    file_path: str
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=2000, ge=1, le=2000)
    char_offset: int | None = Field(default=None, ge=0)

    def page(self, text: str) -> str:
        start = self.char_offset
        if start is None:
            lines = text.splitlines(keepends=True)
            selected = "".join(lines[self.offset : self.offset + self.limit])
            if len(selected) <= _MAX_CHARS:
                return "\n".join(selected.splitlines())
            start = sum(map(len, lines[: self.offset]))
        if len(text) - start <= _MAX_CHARS:
            return text[start:]
        notice = "\n[输出已截断，char_offset={}，remaining_chars={}]"
        end = start + _MAX_CHARS - len(notice.format(len(text), len(text)))
        return text[start:end] + notice.format(end, len(text) - end)


class Search(_Args):
    pattern: str = Field(min_length=1, max_length=512)
    path: str = RESULT_PATH
    glob: str | None = None
    output_mode: Literal["content", "files_with_matches", "count"] = "content"


class Write(_Args):
    file_path: str
    content: str


class Edit(_Args):
    file_path: str
    old_string: str = Field(min_length=1)
    new_string: str
    replace_all: bool = False


class ListFiles(_Args):
    path: str = "/skills"


class Glob(ListFiles):
    pattern: str = Field(min_length=1, max_length=512)


class Execute(_Args):
    command: str = Field(min_length=1, max_length=65536)


_READERS = {
    "read_file": (Read, "按行读取本轮文件。offset 从 0 开始，limit 最多 2000。传 char_offset 时改按从 0 开始的绝对字符位置读取原文，截断后用返回的 char_offset 续读。"),
    "grep": (Search, "在本轮文件或目录内搜索字面文本，返回匹配行和行号。"),
}
_SKILL_TOOLS = {
    "write_file": (Write, "在本轮工作区写入文本文件。"),
    "edit_file": (Edit, "在本轮文件中精确替换文本。"),
    "ls": (ListFiles, "列出本轮工作区的目录内容。"),
    "glob": (Glob, "用通配符查找本轮工作区内的文件。"),
    "execute": (Execute, "执行已加载技能包中的脚本，参数由平台按包注入。"),
}
_MAX_CHARS = 64 * 1024


class SkillExecutionError(ValueError):
    """Only contains bounded command output with skill credentials removed."""


class Workspace(SkillSandboxMixin):
    def __init__(self, sandbox: PythonSandbox, skill_backend: LocalSkillBackend | None = None):
        self.sandbox = sandbox
        self.skills = skill_backend
        self.system_prompt = ""
        self._ppt_request = None
        self._config = None
        self._saved: set[str] = set()
        self._attachments: dict[str, str] = {}

    @classmethod
    async def for_request(cls, request, config):
        from apps.opspilot.metis.llm.tools.resident_builtins import collect_generated_attachment_filenames
        from apps.opspilot.services.python_sandbox.attachments import (
            ATTACHMENT_GRANT_KEY,
            ATTACHMENT_README,
            resolve_attachment_grant,
            resolve_workspace_policy,
        )

        context = config["configurable"]
        prior = [{"role": m.event.lower(), "content": m.message} for m in getattr(request, "chat_history", [])]
        context.update(
            prior_attachment_filenames=collect_generated_attachment_filenames(prior),
            attachment_versioning=True,
            attachment_run_token=uuid.uuid4().hex,
        )
        grant = (request.extra_config or {}).get(ATTACHMENT_GRANT_KEY)
        session_id = (request.extra_config or {}).get("skill_session_id")
        profile = await sync_to_async(resolve_workspace_policy)(grant, session_id) if grant else {}
        attachments = await sync_to_async(resolve_attachment_grant)(grant, local=bool(profile)) if grant else []
        work = cls(PythonSandbox(attachments=attachments, **profile))
        context.update(python_sandbox=work.sandbox, sandbox_has_attachments=bool(attachments))
        work._config = config
        work._attachments = {item["id"]: item["name"] for item in attachments}
        try:
            packages = await sync_to_async(work._resolve_skill_packages)(request)
            instructions = [ATTACHMENT_README] if attachments else []
            if packages:
                work.skills, _, ppt = await sync_to_async(work._build_skill_backend_and_sources)(request, packages, sandbox=work.sandbox)
                instructions.append("按任务选用以下技能，先用 read_file 阅读对应 SKILL.md。连接参数由平台注入，不得读取或输出凭据。")
                for package in packages:
                    name = skill_dir_name(package)
                    instructions.append(f"/skills/{name}/SKILL.md {str(package.get('description') or package.get('name') or '')[:1024]}")
                if ppt:
                    work._ppt_request = request
                    instructions.append(execution_guidance("/ppt-workspace"))
            if packages or attachments or request.tools_servers:
                instructions.append(SANDBOX_GUIDANCE)
            work.system_prompt = "\n".join(instructions)
            return work
        except BaseException:
            await asyncio.to_thread(work.sandbox.close)
            await asyncio.to_thread(discard_ppt_run, request)
            raise

    def document_input(self, request, message):
        from apps.opspilot.services.python_sandbox.attachments import ATTACHMENT_GRANT_KEY, document_references

        if not self._attachments:
            return message
        return document_references(request.extra_config[ATTACHMENT_GRANT_KEY], message, self._attachments)

    async def close(self, *, publish=True):
        try:
            if publish and self._ppt_request is not None:
                prior = self._config["configurable"].get("prior_attachment_filenames", [])
                await self._publish_ppt_master_export(self._ppt_request, prior, self._config, self.sandbox)
        finally:
            if self._ppt_request is not None:
                await asyncio.to_thread(discard_ppt_run, self._ppt_request)
                self._ppt_request = None
            await asyncio.to_thread(self.sandbox.close)

    @property
    def has_ppt(self):
        return self._ppt_request is not None

    def tools(self):
        registry = _READERS | _SKILL_TOOLS if self.skills else _READERS
        return [{"name": key, "description": desc, "parameters": schema.model_json_schema()} for key, (schema, desc) in registry.items()]

    @staticmethod
    def _result_file(call_id: str) -> str:
        name = call_id if re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", call_id) else hashlib.sha256(call_id.encode()).hexdigest()
        return RESULT_PATH + name

    def result_path(self, call_id: str) -> str | None:
        path = self._result_file(call_id)
        return path if path in self._saved else None

    @staticmethod
    def _query_page(text):
        if '"records_path"' not in text:
            return None
        page = json.loads(text)
        path = page.get("coverage", {}).get("records_path")
        if not path:
            return None
        rows = page
        for key in path.split("."):
            rows = rows[key]
        return page, rows

    def offload(self, call_id, content, token_limit, *, query=False):
        if isinstance(content, list):
            text = "\n".join(block["text"] for block in content if isinstance(block, dict) and block.get("type") == "text")
        elif isinstance(content, str):
            text = content
        else:
            return content
        page = self._query_page(text) if query and isinstance(content, str) else None
        inline = len(text) <= token_limit * 4
        if inline and page is None:
            return content
        path = self._result_file(call_id)
        if path in self._saved:
            raise ValueError("本轮工具结果已保存，禁止覆盖")
        try:
            self.sandbox.write_workspace_file(path, text.encode("utf-8"))
        except (SandboxUnavailable, OSError, ValueError):
            if inline:
                return content
            raise
        self._saved.add(path)
        if page is not None:
            payload, rows = page
            ref = Path(path).name
            payload["coverage"]["page_ref"] = ref
            if inline:
                return json.dumps(payload, ensure_ascii=False)
            preview = json.dumps({"coverage": payload["coverage"], "sample": rows[:1]}, ensure_ascii=False)[:512]
            return (
                f"完整结果 {len(text)} 字符，可用 read_file 或 grep 读取 {path}，Python 相对路径 `{path.lstrip('/')}`。"
                f"python_execute_direct 可用 query_rows('{ref}', ...) 合并所选页原始记录后统一统计。以下仅预览。\n{preview}"
            )
        notice = (
            f"Tool result too large, the result of this tool call was saved in the filesystem at this path: {path}\n"
            f"完整结果共 {len(text)} 字符，文件工具用上方路径 read_file 分段读取或 grep 搜索。"
            f"Python 或 Shell 用相对路径 `{path.lstrip('/')}`。以下仅预览开头 {len(text[:512])} 字符。\n{text[:512]}"
        )
        if isinstance(content, str):
            return notice
        return [{"type": "text", "text": notice}, *(b for b in content if not isinstance(b, dict) or b.get("type") != "text")]

    async def invoke(self, name: str, args: dict) -> str:
        item = _READERS.get(name) or (self.skills and _SKILL_TOOLS.get(name))
        if not item:
            raise ValueError("本轮未授权此工具")
        parsed = item[0].model_validate(args)
        result = await asyncio.to_thread(self._execute, parsed)
        return result if len(result) <= _MAX_CHARS else result[:_MAX_CHARS] + "\n[输出已截断]"

    def _path(self, path: str, *, write=False) -> Path:
        target = self.sandbox._file_path(path)
        root = Path(self.sandbox.workspace)
        virtual = to_virtual_path(str(target), str(root))
        if target.resolve() != target or target.name.casefold() == ".skillenv":
            raise ValueError("拒绝访问链接或凭据文件")
        if target.is_relative_to(root / "large_tool_results"):
            if write:
                raise ValueError("工具结果只读")
            if virtual != RESULT_PATH.rstrip("/") and virtual not in self._saved:
                raise ValueError("结果文件不属于本轮调用")
        elif self._attachments and target.is_relative_to(root / "attachments"):
            if write:
                raise ValueError("原附件只读")
        elif not self.skills or not target.is_relative_to(root / "skills") and not target.is_relative_to(root / "ppt-workspace"):
            raise ValueError("只能访问本轮技能目录或结果文件")
        return target

    def _execute(self, args: _Args) -> str:
        if isinstance(args, Execute):
            command = prepare_execute_command(args.command)
            ppt = Path(self.sandbox.workspace) / "ppt-workspace" if self._ppt_request else None
            try:
                validate_command(command, ppt)
            except PermissionError as exc:
                raise ValueError("技能命令被安全策略拦截") from exc
            result = self.skills.execute(command)
            if result.exit_code:
                raise SkillExecutionError(result.output[:_MAX_CHARS])
            return result.output
        with self.sandbox._lock:
            if isinstance(args, (ListFiles, Search)):
                return self._search(args)
            target = self._path(args.file_path, write=not isinstance(args, Read))
            if isinstance(args, Read):
                return args.page(self._read(target))
            if isinstance(args, Edit):
                current = self.sandbox.read_workspace_file(str(target)).decode()
                count = current.count(args.old_string)
                if not count or (count > 1 and not args.replace_all):
                    raise ValueError("请提供唯一匹配的原文或选择全部替换")
                content = current.replace(args.old_string, args.new_string, -1 if args.replace_all else 1)
            else:
                content = args.content
            self.sandbox.write_workspace_file(str(target), content.encode())
            return to_virtual_path(str(target), self.sandbox.workspace)

    def _read(self, path: Path):
        text = self.sandbox.read_workspace_file(str(path)).decode("utf-8")
        if self._attachments and path.parent == Path(self.sandbox.workspace) / "attachments" and path.name.casefold() == "index.json":
            import json

            entries = [{k: v for k, v in item.items() if k != "url"} for item in json.loads(text)]
            return json.dumps(entries, ensure_ascii=False)
        return self.skills.redact(text) if self.skills else text

    def _search(self, args):
        root = self._path(args.path)
        if not root.exists():
            raise ValueError("目录或文件不存在")
        if root.is_file():
            candidates = [root]
        else:
            candidates = root.rglob("*") if isinstance(args, (Search, Glob)) else root.iterdir()
        out = []
        size = 0
        for index, candidate in enumerate(candidates):
            if index >= 20000 or len(out) >= 500:
                out.append("[输出已截断]")
                break
            try:
                path = self._path(str(candidate))
            except ValueError:
                continue
            virtual = to_virtual_path(str(path), self.sandbox.workspace)
            if isinstance(args, Search):
                if not path.is_file() or (args.glob and not fnmatch.fnmatch(path.name, args.glob)):
                    continue
                size += path.stat().st_size
                if size > 128 * 1024 * 1024:
                    out.append("[搜索范围超限，请指定具体文件]")
                    break
                try:
                    text = self._read(path)
                except UnicodeDecodeError:
                    continue
                count = 0
                for line_no, line in enumerate(text.splitlines(), start=1):
                    match = line.find(args.pattern)
                    if match < 0:
                        continue
                    count += 1
                    if args.output_mode == "content":
                        out.append(f"{virtual}:{line_no}:{line[max(0, match - 256) : match + len(args.pattern) + 256]}")
                        if len(out) >= 500:
                            break
                    elif args.output_mode == "files_with_matches":
                        out.append(virtual)
                        break
                if count and args.output_mode == "count":
                    out.append(f"{virtual}:{count}")
            elif not isinstance(args, Glob) or path.match(args.pattern):
                out.append(virtual + ("/" if path.is_dir() else ""))
        return "\n".join(out)
