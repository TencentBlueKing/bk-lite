"""对话生成技能包的成稿工具。由目录工具 conversation_skill_package 加载。"""

from asgiref.sync import sync_to_async
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from apps.opspilot.services.conversation_skill_package import (
    PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL,
    _conversation_key,
    consume_turn_python,
    mark_skill_package_rewrite_pending,
    prepare_conversation_skill_package,
    publish_conversation_skill_package_choice,
)
from apps.opspilot.utils.pending_question import peek_pending_question

_TOOL_DESCRIPTION = (
    "把当前对话或一个公开 GitHub 仓库整理成一条技能包成稿，并发出确认卡。"
    "用户是在要求制作技能包时才能调用，不要求固定说法。"
    "用户给了 GitHub 地址时，source_url 填该地址后直接调用，不要先追问。服务端只读 SKILL.md，纯 Python 文件直接收进技能包。"
    "不要把仓库文件正文写进参数或回复。如果返回项目不能在技能里直接跑，把这句话告诉用户，不要改写源码。"
    "没有 GitHub 地址时，必须同时给出名称、何时使用的说明、至少一条触发词，以及包含步骤和完成标准的正文。"
    "有计算、处理文件或要跑命令时，files 里给出 scripts 下的 Python 脚本和 requirements.txt。"
    "用户说过的规则、样例和阈值放在 references 下。没有命令可执行时不要给脚本。"
    "没有 GitHub 地址且缺任何一项时不要调用，先追问。调用后只表示已请用户确认，不要说已经写入。"
    "普通问答不要调用，也不要主动提议做成技能包。"
)


class SkillPackageFile(BaseModel):
    path: str = Field(description="相对路径。只允许 scripts/*.py、references/ 下的文件，或 requirements.txt。")
    content: str = Field(description="该文件的全文。")


class ConversationSkillPackageDraft(BaseModel):
    name: str = Field(default="", description="技能包名称。有 GitHub 地址时可留空，服务端按仓库填写。")
    description: str = Field(default="", description="什么时候使用这个技能包。有 GitHub 地址时可留空。")
    triggers: list[str] = Field(default_factory=list, description="至少一条触发词。有 GitHub 地址时可留空。")
    skill_markdown: str = Field(default="", description="步骤、需要用户提供什么、怎样算做完。有 GitHub 地址时可留空。")
    files: list[SkillPackageFile] = Field(
        default_factory=list, description="脚本、引用和 requirements.txt。没有命令可执行时留空。重写 GitHub 仓库时优先用 python_script 和 requirements。"
    )
    python_script: str = Field(default="", description="重写后的 Python 全文。一个文件直接写源码。多个文件用 markdown 代码块，语言行写路径，例如 scripts/run.py。")
    requirements: str = Field(default="", description="requirements.txt 的全文。只写脚本 import 的 pip 包。没有第三方依赖时留空。不要用注释代替依赖。")
    source_url: str = Field(default="", description="公开 GitHub 仓库地址。没有地址时留空。")
    version: str = Field(default="", description="分支名或 tag 名。没指定时留空。")


def build_prepare_conversation_skill_package_tool():
    async def _prepare(
        name: str,
        description: str,
        triggers: list[str],
        skill_markdown: str,
        files: list[SkillPackageFile] | None = None,
        python_script: str = "",
        requirements: str = "",
        source_url: str = "",
        version: str = "",
        config: RunnableConfig = None,
    ) -> tuple[str, dict | None]:
        configurable = {}
        if isinstance(config, dict):
            configurable = dict(config.get("configurable") or {})
        graph_request = configurable.get("graph_request")
        script = str(python_script or "").strip() or consume_turn_python()
        prepared = await sync_to_async(prepare_conversation_skill_package, thread_sensitive=True)(
            name=name,
            description=description,
            triggers=triggers,
            skill_markdown=skill_markdown,
            files=files,
            source_url=source_url,
            version=version,
            python_script=script,
            requirements=requirements,
            graph_request=graph_request,
            config=config if isinstance(config, dict) else {"configurable": configurable},
        )
        mark_skill_package_rewrite_pending(graph_request, prepared)
        if not prepared.get("ok"):
            return str(prepared.get("text") or ""), None
        draft = prepared.get("draft") if isinstance(prepared.get("draft"), dict) else {}
        if draft.get("github_select"):
            pending = peek_pending_question(_conversation_key(graph_request, config if isinstance(config, dict) else {"configurable": configurable}))
            current = pending.get("skill_package_draft") if isinstance(pending, dict) else None
            if isinstance(current, dict) and current.get("github_select"):
                return str(prepared.get("text") or ""), None
        visible, tool_message = publish_conversation_skill_package_choice(
            prepared,
            graph_request=graph_request,
            config=config if isinstance(config, dict) else {"configurable": configurable},
            messages=[],
            tool_call_id="",
        )
        return visible, tool_message.artifact

    return StructuredTool.from_function(
        coroutine=_prepare,
        response_format="content_and_artifact",
        name=PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL,
        description=_TOOL_DESCRIPTION,
        args_schema=ConversationSkillPackageDraft,
    )
