"""
智能体节点
"""

import json
import time
import uuid
from contextlib import aclosing
from typing import Any, Dict

from asgiref.sync import sync_to_async
from django.db import transaction

from apps.core.logger import opspilot_logger as logger
from apps.core.logger import safe_exception_info
from apps.core.utils.safe_template import TemplateSecurityError, safe_render
from apps.opspilot.enum import SkillTypeChoices
from apps.opspilot.harness.delivery import agui_stream
from apps.opspilot.harness.types import RunRequest
from apps.opspilot.metis.llm.common.llm_client_factory import DEFAULT_CHAT_TEMPERATURE
from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator
from apps.opspilot.models import LLMModel, LLMSkill, SkillConversation, SkillConversationMessage, SkillRequestLog, WorkflowAttachmentAsset
from apps.opspilot.services.builtin_tools import BUILTIN_ATTACHMENT_FILE_TOOL_NAME
from apps.opspilot.services.caller_identity import CALLER_IDENTITY_CONFIG_KEY
from apps.opspilot.services.chat_service import ChatService, chat_service
from apps.opspilot.services.skill_package.runtime import build_skill_package_prompt, build_skill_package_strategy, hydrate_skill_packages
from apps.opspilot.services.wiki.active_generation_query_service import ActiveGenerationReadError
from apps.opspilot.services.wiki.chat_material_service import WIKI_MATERIAL_ACTOR_KEY, actor_for_chat_flow_input
from apps.opspilot.services.wiki.wiki_budget_service import WikiBudgetExceeded
from apps.opspilot.services.workflow_attachment_service import build_signed_attachment_download_url
from apps.opspilot.utils.agui_chat import _build_sse_line
from apps.opspilot.utils.auto_mode import parse_auto_command
from apps.opspilot.utils.chat_flow_utils.engine.core.base_executor import BaseNodeExecutor
from apps.opspilot.utils.prompt_utils import resolve_skill_params
from apps.opspilot.utils.run_locale import reset_run_locale, set_run_locale
from apps.opspilot.utils.skill_package_params import annotate_packages_missing_params


def _build_wiki_citations_event(extra_config: dict | None) -> dict | None:
    citations = (extra_config or {}).get("wiki_citations")
    if not citations:
        return None
    return {
        "type": "CUSTOM",
        "name": "wiki_citations",
        "value": {"citations": citations},
        "timestamp": int(time.time() * 1000),
    }


def _safe_token_count(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, float) and not value.is_integer():
        return 0
    try:
        count = int(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    return count if count >= 0 else 0


def _openai_usage(chat_result: Dict[str, Any]) -> Dict[str, int]:
    prompt_tokens = _safe_token_count(chat_result.get("prompt_tokens"))
    completion_tokens = _safe_token_count(chat_result.get("completion_tokens"))
    total_tokens = _safe_token_count(chat_result.get("total_tokens")) or (prompt_tokens + completion_tokens)
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
    }


class AgentNode(BaseNodeExecutor):
    def _record_workbench_conversation(self, *, node_id, skill_id, params, content):
        """保存工作台中该智能体的输入输出，供智能体历史查询。"""
        try:
            from apps.opspilot.services.skill_channel_chat_service import append_message

            flow_input = self.variable_manager.get_variable("flow_input", {}) or {}
            user_id = str(flow_input.get("user_id") or "anonymous")
            run_id = str(flow_input.get("session_id") or flow_input.get("execution_id") or uuid.uuid4())
            identity = json.dumps([str(skill_id), str(flow_input.get("bot_id") or ""), str(node_id), user_id, run_id], ensure_ascii=False)
            source = "workflow_" if flow_input.get("entry_type") == "workflow" else "workbench_"
            session_id = source + uuid.uuid5(uuid.NAMESPACE_URL, identity).hex
            message = params.get("user_message", "")
            if not isinstance(message, str):
                message = json.dumps(message, ensure_ascii=False, default=str)
            flow_name = self.variable_manager.flow_name
            with transaction.atomic():
                conversation, _ = SkillConversation.objects.get_or_create(
                    session_id=session_id,
                    defaults={"skill_id": skill_id, "channel": None, "external_user_id": user_id, "flow_name": flow_name},
                )
                if flow_name and not conversation.flow_name:
                    SkillConversation.objects.filter(pk=conversation.pk, flow_name="").update(flow_name=flow_name)
                append_message(conversation, SkillConversationMessage.ROLE_USER, message)
                if content:
                    append_message(conversation, SkillConversationMessage.ROLE_ASSISTANT, content)
        except Exception as exc:
            logger.error(
                "event=workbench_agent_history_failed skill_id=%s node_id=%s failed_stage=%s error_type=%s",
                skill_id,
                node_id,
                "persist",
                type(exc).__name__,
                exc_info=safe_exception_info(exc),
            )

    def _persist_workbench_stream(self, stream, *, node_id, skill_id, params):
        async def generate():
            from apps.opspilot.services.skill_channel_chat_service import assemble_assistant_persist_content, parse_sse_json_payloads

            events = []
            try:
                async with aclosing(stream):
                    async for chunk in stream:
                        text = chunk.decode("utf-8") if isinstance(chunk, bytes) else str(chunk)
                        events.extend(parse_sse_json_payloads(text))
                        yield chunk
            finally:
                content = assemble_assistant_persist_content(events)
                await sync_to_async(self._record_workbench_conversation, thread_sensitive=True)(
                    node_id=node_id, skill_id=skill_id, params=params, content=content
                )

        return generate()

    def _get_skill(self, skill_id: str) -> LLMSkill:
        """获取技能对象

        Args:
            skill_id: 技能ID

        Returns:
            技能对象

        Raises:
            ValueError: 技能不存在
        """
        skill = LLMSkill.objects.filter(id=skill_id).first()
        if not skill:
            raise ValueError(f"技能 {skill_id} 不存在")
        return skill

    def _process_uploaded_files(self, uploaded_files: list) -> str:
        """处理上传文件内容

        Args:
            uploaded_files: 上传文件列表

        Returns:
            格式化后的文件内容
        """
        if not uploaded_files or not isinstance(uploaded_files, list):
            return ""

        file_contents = []
        for file_info in uploaded_files:
            if isinstance(file_info, dict) and "name" in file_info and "content" in file_info:
                file_contents.append(file_info["content"])

        if not file_contents:
            return ""

        contents = "\n".join(file_contents)
        return f"""### 补充背景知识:
{contents}

"""

    def _render_prompt(self, prompt: str, node_id: str) -> str:
        """渲染prompt模板

        Args:
            prompt: prompt模板
            node_id: 节点ID

        Returns:
            渲染后的prompt
        """
        if not prompt:
            return ""

        try:
            template_context = self.variable_manager.get_all_variables()
            # 记录可用的模板变量，特别是 memory_context
            memory_context = template_context.get("memory_context", "")
            logger.info(
                f"[Agent] 节点 {node_id} 模板变量: keys={list(template_context.keys())}, memory_context长度={len(memory_context) if memory_context else 0}"
            )
            rendered = safe_render(prompt, template_context)
            if memory_context and "memory_context" in prompt:
                logger.info(f"[Agent] 节点 {node_id} prompt 中使用了 memory_context")
            return rendered
        except TemplateSecurityError as e:
            logger.error(f"智能体节点 {node_id} prompt安全校验失败: {str(e)}")
            raise ValueError(f"模板包含不安全内容: {e}")
        except Exception as e:
            logger.error(f"智能体节点 {node_id} prompt渲染失败: {str(e)}")
            return prompt

    def _truncate_memory_context(self, memory_context: str, max_chars: int = 8000) -> str:
        """截断过长的记忆内容，避免超出 token 限制

        Args:
            memory_context: 记忆内容
            max_chars: 最大字符数（默认 8000，约 2000-4000 tokens）

        Returns:
            截断后的记忆内容
        """
        if not memory_context or len(memory_context) <= max_chars:
            return memory_context

        # 按记忆条目分割（每条记忆以 ## 开头）
        memories = memory_context.split("\n\n## ")
        if len(memories) <= 1:
            # 无法按条目分割，直接截断
            return memory_context[:max_chars] + "\n\n...(记忆内容过长，已截断)"

        # 保留第一条的 ## 前缀
        if memories[0].startswith("## "):
            memories[0] = memories[0][3:]

        # 逐条添加，直到达到限制
        result = []
        current_length = 0
        for i, mem in enumerate(memories):
            mem_with_prefix = f"## {mem}"

            if current_length + len(mem_with_prefix) + 4 > max_chars:  # +4 for "\n\n"
                if result:
                    result.append(f"\n\n...(还有 {len(memories) - i} 条记忆未显示)")
                break

            if result:
                result.append("\n\n")
            result.append(mem_with_prefix)
            current_length += len(mem_with_prefix) + 4

        return "".join(result)

    def _build_final_message(self, message, node_prompt: str, uploaded_files: list, node_id: str) -> str:
        """构建最终消息

        Args:
            message: 原始消息
            node_prompt: 节点prompt
            uploaded_files: 上传文件列表
            node_id: 节点ID

        Returns:
            最终消息
        """
        files_content = self._process_uploaded_files(uploaded_files)
        rendered_prompt = self._render_prompt(node_prompt, node_id)

        # 自动注入记忆内容（如果存在）
        memory_content = ""
        if hasattr(self, "variable_manager") and self.variable_manager:
            memory_context = self.variable_manager.get_variable("memory_context", "")
            if memory_context:
                # 截断过长的记忆内容，避免超出 token 限制
                truncated_memory = self._truncate_memory_context(memory_context)
                memory_content = f"""### 相关记忆（来自记忆空间）:
{truncated_memory}

"""
                logger.info(f"[Agent] 节点 {node_id} 自动注入记忆内容: 原始长度={len(memory_context)}, 截断后长度={len(truncated_memory)}")

        if not files_content and not rendered_prompt and not memory_content:
            return message

        combined_prompt = memory_content + files_content + rendered_prompt
        if isinstance(message, str):
            return f"{combined_prompt}\n{message}"
        for i in message:
            if i["type"] == "message":
                i["message"] = f"{combined_prompt}\n{i['message']}"
                break
        return message

    def _build_llm_params(self, skill: LLMSkill, final_message: str, flow_input: Dict[str, Any], node_id: str = "") -> Dict[str, Any]:
        """构建LLM调用参数

        Args:
            skill: 技能对象
            final_message: 最终消息
            flow_input: 流程输入
            node_id: 当前执行的节点ID（优先级高于 flow_input["node_id"]）

        Returns:
            LLM参数字典
        """
        # 优先使用调用方传入的当前节点 ID；flow_input["node_id"] 存储的是入口节点 ID，
        # 不是当前智能体节点的 ID，直接使用会导致附件 source_node_id 错误。
        effective_node_id = node_id or self.variable_manager.get_variable("current_node_id", "")
        resolved_prompt = resolve_skill_params(skill.skill_prompt, skill.skill_params)
        skill_packages = hydrate_skill_packages(getattr(skill, "skill_packages", []) or [])
        skill_packages = annotate_packages_missing_params(skill_packages, getattr(skill, "skill_package_params", None) or {})
        resolved_prompt, matched_skill_packages = build_skill_package_prompt(
            base_prompt=resolved_prompt,
            skill_packages=skill_packages,
            user_message=final_message,
            available_tool_names={tool.get("name") for tool in (skill.tools or []) if isinstance(tool, dict) and tool.get("name")},
        )
        if flow_input.get("entry_type") == "workflow" and flow_input.get("reply_channel") == "WECOM_BOT":
            resolved_prompt += (
                "\n\n本次是企业微信群的单向通知。整条最终回答就是群消息，群成员不能通过这条消息回复你。"
                "任务要求生成文件时直接调用附件工具，成功后由通知节点投递。只写一份正文；若查询成功且结果为零，正文用一句话说明。"
                "有结果时先给结论，再按用户要求的维度分行汇总，省略内部记录编号、工具参数和查询过程。"
                "缺失的数据就地注明，查询失败如实说明。可用加粗和引用，避免表格和包裹全文的代码块。"
                "写完所问内容即结束。仅当用户明确要求时给出处置建议。省略推送示例、邀请回复、请求补充信息和继续服务的尾语。"
            )
        skill_package_strategy = build_skill_package_strategy(matched_skill_packages)
        params = {
            "llm_model": skill.llm_model_id,
            "skill_prompt": resolved_prompt,
            "matched_skill_packages": matched_skill_packages,
            # 用户显式选中的全集:用于 backend 物化,绕开 substring 匹配丢包。
            # chat_service 透传到 extra_config,node._resolve_skill_packages 优先使用。
            # 报告门禁 capabilities 只来自 matched，避免寒暄轮误开报告闭环。
            "enabled_skill_packages": skill_packages,
            "skill_id": getattr(skill, "id", None),
            "skill_package_params_overlay": getattr(skill, "skill_package_params", None) or {},
            **skill_package_strategy,
            "temperature": DEFAULT_CHAT_TEMPERATURE,
            "chat_history": [{"event": "user", "message": final_message}],
            "user_message": final_message,
            "choice_reply_text": self.variable_manager.get_variable("original_user_message") or final_message,
            "conversation_window_size": skill.conversation_window_size,
            "show_think": False,
            "tools": skill.tools,
            "skill_type": skill.skill_type,
            "group": skill.team[0],
            "user_id": flow_input.get("user_id", "anonymous"),
            "enable_suggest": False,
            "enable_query_rewrite": False,
            "locale": flow_input.get("locale", "en"),  # 用户语言设置，用于 browser-use 输出国际化
            "user_timezone": flow_input.get("user_timezone") or "",
            "thread_id": flow_input.get("execution_id", ""),
            "execution_id": flow_input.get("execution_id", ""),
            "node_id": effective_node_id,
            "bot_id": flow_input.get("bot_id", ""),
            "session_id": flow_input.get("session_id", ""),
            "conversation_key": flow_input.get("conversation_key", ""),
            "flow_id": self.variable_manager.get_variable("flow_id", ""),
            "trigger_type": self._resolve_trigger_type(flow_input),
            "entry_type": flow_input.get("entry_type", ""),
            # Wiki 知识库复用:把 skill 上勾选的 wiki KB id 列表透传给 chat_service,
            # 触发 augment_prompt 路径,自动检索并把相关页面片段注入系统提示词。
            # 与 /opspilot/skill/detail 路径行为一致,Issue #3919。
            "wiki_kb_ids": list(skill.wiki_knowledge_bases.values_list("id", flat=True)),
            "force_wiki_grounded": bool(getattr(skill, "force_wiki_grounded", False)),
        }
        entry_type = flow_input.get("entry_type")
        if isinstance(entry_type, str) and entry_type.strip():
            params["entry_type"] = entry_type
        if entry_type == "workflow" and flow_input.get("reply_channel") == "WECOM_BOT":
            params["reply_channel"] = "WECOM_BOT"
        caller_identity = flow_input.get(CALLER_IDENTITY_CONFIG_KEY)
        if caller_identity is not None:
            # 仅透传入口已经校验的快照，工具在目标模块按该身份鉴权。
            params[CALLER_IDENTITY_CONFIG_KEY] = dict(caller_identity)
        params[WIKI_MATERIAL_ACTOR_KEY] = actor_for_chat_flow_input(flow_input)
        if "reply_to_choice_id" in flow_input:
            params["reply_to_choice_id"] = flow_input["reply_to_choice_id"]
        if flow_input.get("choice_id"):
            params["choice_id"] = flow_input["choice_id"]
            params["choice_option"] = flow_input.get("choice_option") or ""
        if "choice_options" in flow_input:
            params["choice_options"] = flow_input["choice_options"]
        return params

    @staticmethod
    def _skill_supports_attachment_generation(skill: LLMSkill) -> bool:
        listed = any(isinstance(tool, dict) and tool.get("name") == BUILTIN_ATTACHMENT_FILE_TOOL_NAME for tool in (skill.tools or []))
        if listed:
            return True
        # 运维类会话会常驻装入附件工具。列表里没有时，仍回填本次实际生成的附件。
        return skill.skill_type != SkillTypeChoices.KNOWLEDGE_TOOL

    def _sync_generated_attachment_link(self, node_id: str, execution_id: str) -> Dict[str, Any]:
        normalized_node_id = str(node_id or "").strip()
        if not normalized_node_id or not execution_id:
            return {}

        asset = (
            WorkflowAttachmentAsset.objects.filter(execution_id=execution_id, source_node_id=normalized_node_id)
            .order_by("-created_at", "-id")
            .first()
        )
        if not asset:
            return {}

        download_url = build_signed_attachment_download_url(asset)
        self.variable_manager.set_variable(normalized_node_id, download_url)
        return {
            normalized_node_id: download_url,
            "generated_attachment": {
                "attachment_id": asset.attachment_id,
                "filename": asset.filename,
                "file_url": download_url,
                "mime_type": asset.mime_type,
            },
        }

    def sse_execute(self, node_id: str, node_config: Dict[str, Any], input_data: Dict[str, Any]):
        """流式执行agent节点，返回异步生成器"""
        config = node_config["data"].get("config", {})
        input_key = config.get("inputParams", "last_message")
        skill_id = config.get("agent")

        llm_params, skill_name, _ = self.set_llm_params(node_id, config, input_data)

        # 导入 create_stream_generator 而不是 stream_chat
        from apps.opspilot.utils.sse_chat import create_stream_generator

        # 返回异步生成器而不是 StreamingHttpResponse
        stream = create_stream_generator(llm_params, skill_name, {}, None, input_data.get(input_key), skill_id)
        return self._persist_workbench_stream(stream, node_id=node_id, skill_id=skill_id, params=llm_params)

    def agui_execute(self, node_id: str, node_config: Dict[str, Any], input_data: Dict[str, Any]):
        """AGUI协议流式执行agent节点，返回异步生成器"""
        config = node_config["data"].get("config", {})

        # 获取 LLM 参数
        llm_params, skill_name, _ = self.set_llm_params(node_id, config, input_data)

        # 获取 LLM 模型并构建请求参数
        llm_model = LLMModel.objects.get(id=llm_params["llm_model"])
        show_think = llm_params.pop("show_think", False)
        llm_params.pop("group", 0)

        try:
            chat_kwargs, _, _ = chat_service.format_chat_server_kwargs(
                llm_params,
                llm_model,
            )
        except (WikiBudgetExceeded, ActiveGenerationReadError) as error:
            error_payload = {
                "type": "ERROR",
                "error": str(error),
                "error_code": error.code,
                "error_details": error.details,
                "timestamp": int(time.time() * 1000),
            }

            async def generate_wiki_error_stream():
                yield _build_sse_line(error_payload)

            return generate_wiki_error_stream()
        request = RunRequest(**chat_kwargs)
        token_usage_accumulator = TokenUsageAccumulator()
        skill_id = config.get("agent")
        user_message = llm_params.get("user_message", "")

        # 直接返回异步生成器
        locale = chat_kwargs.get("locale") or "en"

        async def generate_agui_stream():
            """异步生成器：直接生成 AGUI 数据流"""
            token = set_run_locale(locale)
            try:
                logger.info(f"[AgentNode-AGUI] 开始流式处理 - skill_name: {skill_name}, node_id: {node_id}, show_think: {show_think}")

                wiki_citations_event = _build_wiki_citations_event(request.extra_config)
                if wiki_citations_event:
                    yield _build_sse_line(wiki_citations_event)

                chunk_index = 0
                async with aclosing(agui_stream(request, token_usage_accumulator=token_usage_accumulator)) as frames:
                    async for sse_line in frames:
                        chunk_index += 1
                        yield sse_line

                usage = token_usage_accumulator.as_openai_usage()
                await sync_to_async(self._record_agent_token_usage, thread_sensitive=True)(
                    node_id=node_id,
                    skill_id=skill_id,
                    skill_name=skill_name,
                    chat_result={
                        "message": "",
                        "success": True,
                        **usage,
                        "llm_call_count": token_usage_accumulator.call_count,
                        "token_usage_calls": token_usage_accumulator.as_call_details(),
                    },
                    user_message=user_message,
                    nats_only=False,
                    log_source="Workflow AGUI Agent",
                )
                logger.info(f"[AgentNode-AGUI] 流式处理完成 - 生成 {chunk_index} 个chunk")
            except Exception as e:
                logger.error(f"[AgentNode-AGUI] stream error: {e}", exc_info=True)
                error_data = {
                    "type": "ERROR",
                    "error": f"节点执行错误: {str(e)}",
                    "timestamp": int(time.time() * 1000),
                }
                yield _build_sse_line(error_data)
            finally:
                reset_run_locale(token)

        return self._persist_workbench_stream(generate_agui_stream(), node_id=node_id, skill_id=skill_id, params=llm_params)

    @staticmethod
    def _resolve_trigger_type(flow_input: Dict[str, Any]) -> str:
        """根据 entry_type 映射到 trigger_type（用于审批策略判断）"""
        entry_type = flow_input.get("entry_type", "")
        if entry_type == "workflow" and flow_input.get("unattended") is True:
            return "unattended"
        if entry_type in ("celery", "test"):
            return "unattended"
        if entry_type in (
            "enterprise_wechat",
            "enterprise_wechat_aibot",
            "dingtalk",
            "wechat_official",
            "nats",
        ):
            return "third_party"
        return "interactive"

    def set_llm_params(self, node_id: str, config: Dict[str, Any], input_data: Dict[str, Any]):
        """设置LLM参数

        Args:
            node_id: 节点ID
            config: 节点配置
            input_data: 输入数据

        Returns:
            (llm_params, skill_name) 元组
        """
        input_key = config.get("inputParams", "last_message")
        skill_id = config.get("agent")

        if not skill_id:
            raise ValueError(f"智能体节点 {node_id} 缺少 skill_id 参数")

        # 获取技能对象
        skill = self._get_skill(skill_id)

        # 获取消息内容
        message = input_data.get(input_key)
        auto_requested = parse_auto_command(message)[0]
        flow_input = self.variable_manager.get_variable("flow_input")

        # 构建最终消息（包含节点prompt和文件内容）
        node_prompt = config.get("prompt", "")
        uploaded_files = config.get("uploadedFiles", [])
        final_message = self._build_final_message(message, node_prompt, uploaded_files, node_id)

        # 构建LLM参数
        llm_params = self._build_llm_params(skill, final_message, flow_input, node_id=node_id)
        if auto_requested or flow_input.get("unattended") is True:
            llm_params["unattended"] = True

        return llm_params, skill.name, self._skill_supports_attachment_generation(skill)

    def execute(
        self, node_id: str, node_config: Dict[str, Any], input_data: Dict[str, Any], *, execution_timeout_seconds: int | None = None
    ) -> Dict[str, Any]:
        """非流式执行agent节点"""
        config = node_config["data"].get("config", {})
        output_key = config.get("outputParams", "last_message")

        llm_params, skill_name, supports_attachment_generation = self.set_llm_params(node_id, config, input_data)

        # 使用同步版本的 invoke_chat,避免异步上下文冲突
        data, _, _ = ChatService.invoke_chat(llm_params, execution_timeout_seconds=execution_timeout_seconds)
        self._record_workbench_conversation(node_id=node_id, skill_id=config.get("agent"), params=llm_params, content=data.get("message") or "")
        self._record_agent_token_usage(
            node_id=node_id,
            skill_id=config.get("agent"),
            skill_name=skill_name,
            chat_result=data,
            user_message=llm_params.get("user_message", ""),
            nats_only=True,
            log_source="NATS Agent",
        )

        # 检查执行是否失败
        if data.get("success") is False:
            return {
                "success": False,
                "error": data.get("error"),
                "error_type": data.get("error_type"),
                output_key: data["message"],
            }

        result = {output_key: data["message"]}
        if supports_attachment_generation:
            result.update(self._sync_generated_attachment_link(node_id, llm_params.get("execution_id", "")))
        if data.get("browser_steps"):
            result["browser_steps"] = data["browser_steps"]
        return result

    def _record_agent_token_usage(
        self,
        *,
        node_id: str,
        skill_id: Any,
        skill_name: str,
        chat_result: Dict[str, Any],
        user_message: str,
        nats_only: bool,
        log_source: str,
    ) -> None:
        """按 Agent 节点记录工作流模型用量；失败不得影响工作流。"""
        entry_type = ""
        bot_id = ""
        execution_id = ""
        try:
            variable_manager = getattr(self, "variable_manager", None)
            if variable_manager is None:
                logger.warning("%s token usage log skipped: variable_manager is unavailable", log_source)
                return

            flow_input = variable_manager.get_variable("flow_input", {}) or {}
            entry_type = flow_input.get("entry_type", "")
            if nats_only and entry_type != "nats":
                return

            bot_id = flow_input.get("bot_id") or variable_manager.get_variable("bot_id", "")
            execution_id = variable_manager.get_variable("execution_id", "") or flow_input.get("execution_id", "")
            usage = _openai_usage(chat_result)
            usage_calls = chat_result.get("token_usage_calls") or []
            llm_call_count = chat_result.get("llm_call_count")
            if not isinstance(llm_call_count, int) or llm_call_count < 0:
                llm_call_count = len(usage_calls)
            SkillRequestLog.objects.create(
                skill_id=skill_id,
                current_ip="0.0.0.0",
                state=bool(chat_result.get("success", True)),
                request_detail={
                    "entry_type": entry_type,
                    "bot_id": bot_id,
                    "execution_id": execution_id,
                    "node_id": node_id,
                    "skill_name": skill_name,
                },
                response_detail={
                    "usage": usage,
                    "llm_call_count": llm_call_count,
                    "usage_calls": usage_calls,
                    "response": chat_result.get("message", ""),
                },
                user_message=user_message,
            )
            for call in usage_calls:
                logger.debug(
                    "%s token usage call recorded: entry_type=%s, bot_id=%s, execution_id=%s, "
                    "node_id=%s, skill_id=%s, call_index=%s, visible_tool_count=%s, "
                    "visible_tools=%s, prompt_tokens=%s, completion_tokens=%s, total_tokens=%s",
                    log_source,
                    entry_type,
                    bot_id,
                    execution_id,
                    node_id,
                    skill_id,
                    call.get("call_index"),
                    call.get("visible_tool_count", 0),
                    call.get("visible_tools", []),
                    call.get("prompt_tokens", 0),
                    call.get("completion_tokens", 0),
                    call.get("total_tokens", 0),
                )
            logger.info(
                "%s token usage recorded: entry_type=%s, bot_id=%s, execution_id=%s, node_id=%s, "
                "skill_id=%s, skill_name=%s, llm_call_count=%s, prompt_tokens=%s, "
                "completion_tokens=%s, total_tokens=%s",
                log_source,
                entry_type,
                bot_id,
                execution_id,
                node_id,
                skill_id,
                skill_name,
                llm_call_count,
                usage["prompt_tokens"],
                usage["completion_tokens"],
                usage["total_tokens"],
            )
        except Exception:
            logger.exception(
                "%s token usage log failed: entry_type=%s, bot_id=%s, execution_id=%s, node_id=%s, skill_id=%s",
                log_source,
                entry_type,
                bot_id,
                execution_id,
                node_id,
                skill_id,
            )


# 向后兼容的别名
AgentsNode = AgentNode
