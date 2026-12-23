import asyncio
import hashlib
import json
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

import json_repair
from asgiref.sync import sync_to_async
from deepagents import create_deep_agent
from langchain_core.callbacks import adispatch_custom_event, dispatch_custom_event
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_openai import ChatOpenAI
from langgraph.constants import END
from langgraph.graph import StateGraph
from langgraph.prebuilt import ToolNode
from pydantic import BaseModel as PydanticBaseModel
from pydantic import Field as PydanticField

from apps.core.logger import opspilot_logger as logger
from apps.core.logger import safe_exception_info
from apps.opspilot.metis.llm.agent.stage_timing import elapsed_ms, log_stage_timing, monotonic_ms
from apps.opspilot.metis.llm.chain.approval_tools import ApprovalToolsMixin, _build_approval_tool, _build_choice_tool  # noqa: E402,F401
from apps.opspilot.metis.llm.chain.deepagent_assembly import (  # noqa: E402,F401
    DeepAgentAssemblyMixin,
    _append_planned_execution_step_prompt,
    _build_deep_agent_kwargs,
    _build_interrupt_on,
    _build_legacy_deep_agent_middleware,
    _build_lightweight_system_prompt,
    _build_planned_execution_runtime_middleware,
    _build_planned_execution_tool_visibility,
    _catalog_has_business_tools,
    _plan_is_skills_only,
    _planned_step_already_answered,
    _planned_tool_step_guidance,
    _should_use_lightweight_after_empty_plan,
    _should_use_lightweight_direct_reply,
    _skill_only_step_guidance,
    _skill_package_script_lines,
    compact_completed_step_line,
)
from apps.opspilot.metis.llm.chain.entity import (
    JOB_RECEIPT_ANALYSIS_FINAL,
    JOB_TASK_OUTCOME_EVENT,
    PLANNED_FINAL_TEXT_KEY,
    BasicLLMRequest,
    DoneToolConfig,
    ExtraConfig,
)

# ---------------------------------------------------------------------------
# Facade re-exports (structural refactor, no behavior change).
#
# The langchain-openai monkey-patches and the K8s config-analysis report
# helpers were moved into dedicated submodules. They are re-exported here so
# that every existing ``from ...chain.node import X`` (and every test that
# patches ``apps.opspilot.metis.llm.chain.node.X``) keeps resolving exactly as
# before. Importing ``lc_patches`` also applies the monkey-patches as an import
# side effect, preserving the original import-time patching behavior of node.py.
# ---------------------------------------------------------------------------
from apps.opspilot.metis.llm.chain.k8s_report_tools import (  # noqa: E402,F401
    RENDERER_REGISTRY,
    _build_config_analysis_report_total,
    _build_config_analysis_scan_range,
    _build_config_analysis_scope,
    _config_analysis_benefit_description,
    _config_analysis_fix_description,
    _config_analysis_risk_description,
    build_a2ui_report_contract,
    build_config_analysis_report_markdown,
    build_config_analysis_report_payload,
    build_post_tool_directives,
    build_repair_mode_choice_args,
    downgrade_config_analysis_next_step_hint,
    find_pending_k8s_analysis_choice,
    get_renderer,
    should_emit_config_analysis_report,
)
from apps.opspilot.metis.llm.chain.k8s_tool_gate import is_k8s_agent  # noqa: E402,F401
from apps.opspilot.metis.llm.chain.knowledge_tools import (  # noqa: E402,F401
    KnowledgeToolsMixin,
    _build_knowledge_retrieve_tool,
    _normalize_kb_results,
)
from apps.opspilot.metis.llm.chain.lc_patches import (  # noqa: E402,F401
    _REASONING_FIELD_NAMES,
    _patched_convert_delta_to_message_chunk,
    _patched_convert_dict_to_message,
    _patched_convert_message_to_dict,
    _patched_create_chat_result,
    _patched_get_request_payload,
    merge_openai_payload_system_messages,
)
from apps.opspilot.metis.llm.chain.nested_stream import (
    bind_planned_step_index,
    clear_planned_step_holder,
    enable_nested_token_streaming,
    isolated_child_callback_context,
    nested_agent_callbacks,
    publish_node_finished,
    publish_owned_custom_event,
    remember_planned_tool_steps,
)
from apps.opspilot.metis.llm.chain.planned_agent import create_planned_agent, result_token_limit_for_request
from apps.opspilot.metis.llm.chain.planned_tool_receipts import latest_tool_receipts, tool_receipt_fingerprint
from apps.opspilot.metis.llm.chain.prepare_llm_context import prepare_messages_for_llm
from apps.opspilot.metis.llm.chain.skill_sandbox import (  # noqa: E402,F401
    SkillSandboxMixin,
    _build_skill_backend_and_sources,
    _cleanup_sandbox,
    _discover_sandbox_path,
    _ensure_skill_deps,
    _load_skill_package_runtime_params,
    _make_lazy_skill_deps_callback,
    _resolve_skill_packages,
    _sandbox_env,
    _skill_bucket_name,
    _skill_sandbox_base,
)
from apps.opspilot.metis.llm.common.explicit_job_targets import (
    explicit_job_target_refs,
    mentions_explicit_job_target_batch,
    requests_job_target_revision,
)
from apps.opspilot.metis.llm.common.job_target_choice import (
    INVENTORY_TOOLS,
    inventory_targets,
    job_target_lookup_notice,
    job_target_text_reply,
    requested_job_target_type,
    selected_job_target_args,
    selected_job_target_label,
    selected_job_targets,
    target_display_label,
    unavailable_target_notice,
)
from apps.opspilot.metis.llm.common.llm_client_factory import LLMClientFactory
from apps.opspilot.metis.llm.common.structured_output_parser import StructuredOutputParser
from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator
from apps.opspilot.metis.llm.common.tool_failure import (
    chat_vault_stop_sentence,
    is_control_guidance,
    is_script_text_only_request,
    is_unissued_job_confirmation,
    planned_step_abort,
)
from apps.opspilot.metis.llm.middleware.planned_execution_limits import (
    LIMIT_RESUME_NOTE,
    ask_limit_continue,
    detect_limit_kind,
    scrub_exhausted_limit_claims,
)
from apps.opspilot.metis.llm.middleware.terminal_user_choice import (
    _messages_have_successful_query,
    finalize_job_target_choice,
    finalize_listed_target_choice,
    finalize_user_choice,
)
from apps.opspilot.metis.llm.middleware.tool_runtime import (
    PLANNED_EXECUTION_ALWAYS_ON_BUSINESS_TOOLS,
    PLANNED_EXECUTION_ALWAYS_VISIBLE_FS_TOOLS,
    PLANNED_EXECUTION_HIDDEN_DEEPAGENT_TOOLS,
    AttachmentStepFinishMiddleware,
    is_progressive_tools_enabled,
)
from apps.opspilot.metis.llm.tools.openapi_http import catalog_followup_instruction, catalog_step_needs_followup
from apps.opspilot.metis.llm.tools.resident_builtins import forced_resident_steps

# from apps.opspilot.metis.llm.rag.naive_rag.pgvector.pgvector_rag import PgvectorRag  # 暂时禁用,master 合并后文件被删除
from apps.opspilot.metis.llm.tools.tools_loader import ToolsLoader
from apps.opspilot.services.conversation_skill_package import (
    PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL,
    skill_package_rewrite_notice,
    skill_package_rewrite_nudge,
    skill_package_rewrite_pending,
)
from apps.opspilot.services.job_output_text import model_visible_text
from apps.opspilot.services.python_sandbox.result_backend import build_result_backend
from apps.opspilot.services.tool_connection_vault import ChatVaultFailure, mcp_authorization, wrap_vault_tools
from apps.opspilot.utils.pending_question import (
    CHOICE_RESOURCE_SUMMARY,
    KIND_K8S_REPAIR_MODE,
    KIND_LIMIT_CONTINUE,
    KIND_USER_CHOICE,
    allows_user_questions,
    deserialize_evidence,
    messages_include_terminal_choice,
    splice_evidence_messages,
    take_k8s_analysis_details,
)

# master 删除的 RAG 模块(占位,后续用 lazy import 避免启动失败)
try:
    from apps.opspilot.metis.llm.rag.naive_rag.pgvector.pgvector_rag import PgvectorRag
except ImportError:
    PgvectorRag = None
from apps.opspilot.metis.utils.template_loader import TemplateLoader
from apps.opspilot.services.ppt_master_runtime import (
    PPT_AUTHORING_RECURSION_LIMIT,
    apply_ppt_continuation_packages,
    begin_ppt_run,
    current_ppt_run,
    discard_ppt_run,
    inspect_ppt_run,
    settle_ppt_export,
    turn_uses_ppt,
)

# 分步图每轮模型调用会经过多个中间件节点。上限 100 时，第 12 轮后触发 GraphRecursionError。
PLANNED_EXECUTION_RECURSION_LIMIT = 250

MISSING_PARAMS_NUDGE_LOG = "event=deepagent_missing_params_nudge objective=%s error_type=%s failed_stage=%s thread_id=%s"
MISSING_PARAMS_ABORT_LOG = "event=deepagent_missing_params_abort objective=%s error_type=%s failed_stage=%s thread_id=%s"
_MISSING_PARAMS_ERROR_TYPE = "MissingToolParams"
_MISSING_PARAMS_FAILED_STAGE = "missing_params"
_LOG_FIELD_MAX_LEN = 120


def _bounded_log_field(value, max_len: int = _LOG_FIELD_MAX_LEN) -> str:
    """规划器/用户侧字段只记有界单行，CR/LF 压成空格，空值记为 -。"""
    text = " ".join(str(value or "").replace("\r", " ").replace("\n", " ").split())
    if not text:
        return "-"
    return text if len(text) <= max_len else text[:max_len]


def _missing_params_log_args(objective, thread_id) -> tuple[str, str, str, str]:
    return (
        _bounded_log_field(objective),
        _MISSING_PARAMS_ERROR_TYPE,
        _MISSING_PARAMS_FAILED_STAGE,
        _bounded_log_field(thread_id, max_len=80),
    )


def _safe_log_preview(content: str, max_len: int = 200) -> str:
    """
    安全地截取日志预览内容。

    使用 UTF-8（由日志 handler 负责编码），保留 emoji 与全部 Unicode 字符，
    仅做长度截断。

    Args:
        content: 原始内容
        max_len: 最大长度

    Returns:
        安全的日志预览字符串
    """
    if not content:
        return ""
    return str(content)[:max_len]


def _image_urls(value) -> List[str]:
    return [url for url in (value or []) if url]


def human_message_with_images(text: str, image_urls) -> HumanMessage:
    """当前轮或历史用户话：有图则拼多模态；无文本时不再塞天气示例句。"""
    urls = _image_urls(image_urls)
    if not urls:
        return HumanMessage(content=text or "")
    content: List[dict] = []
    if str(text or "").strip():
        content.append({"type": "text", "text": text})
    for url in urls:
        content.append({"type": "image_url", "image_url": {"url": url}})
    return HumanMessage(content=content)


def _request_current_image_urls(request) -> List[str]:
    extra = ExtraConfig.from_raw(getattr(request, "extra_config", None))
    return _image_urls(extra.current_image_data)


def normalize_messages_for_llm(messages: List[Any]) -> List[Any]:
    """
    规范化消息列表，确保兼容 Qwen 等对消息顺序有严格要求的模型。

    规则：
    1. 所有 SystemMessage 合并为一个，放在最前面
    2. 非 SystemMessage 保持原有顺序

    Args:
        messages: 原始消息列表

    Returns:
        规范化后的消息列表
    """
    if not messages:
        return messages

    system_contents = []
    non_system_messages = []

    for msg in messages:
        if isinstance(msg, SystemMessage):
            system_contents.append(msg.content)
        else:
            non_system_messages.append(msg)

    if system_contents:
        merged_system = SystemMessage(content="\n\n".join(system_contents))
        return [merged_system] + non_system_messages
    else:
        return non_system_messages


def without_system_messages(messages: List[Any]) -> List[Any]:
    """Drop SystemMessage so DeepAgent 的 system_prompt 成为唯一 system。

    图前置节点已写入 SystemMessage；create_deep_agent(system_prompt=...) 会再注入一条，
    部分网关会因此返回 400 “System message must be at the beginning.”
    """
    return [message for message in (messages or []) if not isinstance(message, SystemMessage)]


class BasicNode:
    def log(self, config: RunnableConfig, message: str):
        trace_id = config["configurable"]["trace_id"]
        logger.debug(f"[{trace_id}] {message}")

    def get_llm_client(self, request: BasicLLMRequest, disable_stream=False, isolated=False, timeout=None, max_retries=None):
        """
        获取LLM客户端

        Args:
            request: LLM请求对象
            disable_stream: 是否禁用流式输出
            isolated: 是否创建独立客户端(不被LangGraph跟踪),用于内部调用如问题改写
            timeout: 单次调用超时（秒）。不传时用 LLM_INVOKE_TIMEOUT。
            max_retries: HTTP 重试次数。不传时用 SDK 默认。

        Returns:
            BaseChatModel客户端实例 (ChatOpenAI 或 ChatAnthropic)
        """
        return LLMClientFactory.create_client(
            request,
            disable_stream=disable_stream,
            isolated=isolated,
            timeout=timeout,
            max_retries=max_retries,
        )

    async def _prepare_messages_for_llm(self, messages, graph_request, *, tools=None):
        if graph_request is None:
            return list(messages or [])
        isolated_llm = self.get_llm_client(graph_request, disable_stream=True, isolated=True)
        return await prepare_messages_for_llm(
            list(messages or []),
            request=graph_request,
            isolated_llm=isolated_llm,
            tools=tools,
        )

    def prompt_message_node(self, state: Dict[str, Any], config: RunnableConfig) -> Dict[str, Any]:
        system_message_prompt = TemplateLoader.render_template(
            "prompts/graph/base_node_system_message",
            {"user_system_message": config["configurable"]["graph_request"].system_message_prompt},
        )

        state["messages"].append(SystemMessage(content=system_message_prompt))

        return state

    def suggest_question_node(self, state: Dict[str, Any], config: RunnableConfig) -> Dict[str, Any]:
        if config["configurable"]["graph_request"].enable_suggest:
            suggest_question_prompt = TemplateLoader.render_template("prompts/graph/suggest_question_prompt", {})
            # 将建议问题提示合并到第一个 SystemMessage 中，避免某些模型要求 SystemMessage 必须在最前面
            if state["messages"] and isinstance(state["messages"][0], SystemMessage):
                state["messages"][0] = SystemMessage(content=state["messages"][0].content + "\n\n" + suggest_question_prompt)
            else:
                # 如果没有 SystemMessage，则插入到最前面
                state["messages"].insert(0, SystemMessage(content=suggest_question_prompt))
        return state

    def add_chat_history_node(self, state: Dict[str, Any], config: RunnableConfig) -> Dict[str, Any]:
        """添加聊天历史到消息列表，并在提问文本前注入上一轮工具证据。"""
        extra = getattr(config["configurable"]["graph_request"], "extra_config", None) or {}
        pending = extra.get("pending_question") if isinstance(extra, dict) else None
        pending_is_limit_resume = isinstance(pending, dict) and pending.get("kind") == KIND_LIMIT_CONTINUE
        if config["configurable"]["graph_request"].chat_history:
            for chat in config["configurable"]["graph_request"].chat_history:
                event = str(getattr(chat, "event", "") or "").strip().lower()
                if event == "user":
                    state["messages"].append(human_message_with_images(chat.message, chat.image_data))
                elif event in {"assistant", "bot"}:
                    content = model_visible_text(str(getattr(chat, "message", "") or ""))
                    if pending_is_limit_resume:
                        content = scrub_exhausted_limit_claims(content)
                    if content:
                        state["messages"].append(AIMessage(content=content))
        if isinstance(pending, dict) and pending.get("kind") in {KIND_USER_CHOICE, KIND_LIMIT_CONTINUE}:
            evidence = deserialize_evidence(pending.get("evidence_messages"))
            state["messages"] = splice_evidence_messages(
                state["messages"],
                evidence,
                str(pending.get("question_text") or ""),
            )
        if pending_is_limit_resume:
            state["messages"].append(
                HumanMessage(
                    content=LIMIT_RESUME_NOTE,
                    additional_kwargs={"opspilot_planned_execution": True},
                )
            )
        return state

    async def naive_rag_node(self, state: Dict[str, Any], config: RunnableConfig) -> Dict[str, Any]:
        naive_rag_request = config["configurable"]["graph_request"].naive_rag_request
        if len(naive_rag_request) == 0:
            return state

        # 智能知识路由选择
        selected_knowledge_ids = []
        if "km_info" in config["configurable"]:
            # _select_knowledge_ids 内部走同步阻塞的 LLM HTTP 调用（invoke_isolated），
            # 在 async 节点中直接调用会阻塞事件循环，放入线程池执行。
            selected_knowledge_ids = await asyncio.to_thread(self._select_knowledge_ids, config)

        rag_result = []
        all_img_docs = []  # 收集所有图片文档

        for rag_search_request in naive_rag_request:
            rag_search_request.search_query = config["configurable"]["graph_request"].graph_user_message

            if len(selected_knowledge_ids) != 0 and rag_search_request.index_name not in selected_knowledge_ids:
                logger.debug(f"智能知识路由判断:[{rag_search_request.index_name}]不适合当前问题,跳过检索")
                continue

            if PgvectorRag is None:
                # master 删除 pgvector_rag 模块,降级跳过
                logger.warning("[naive_rag] PgvectorRag 模块不可用,跳过")
                continue
            rag = PgvectorRag()
            # PgvectorRag().search 为同步阻塞的向量库查询，async 节点中放入线程池避免阻塞事件循环。
            naive_rag_search_result = await asyncio.to_thread(rag.search, rag_search_request)

            rag_documents = []
            img_docs = []
            for doc in naive_rag_search_result:
                # 根据 is_doc 字段处理文档内容
                if getattr(doc, "metadata", {}).get("format") == "image":
                    img_docs.append(doc)
                    continue  # 图片不加入普通文档处理流程
                processed_doc = self._process_document_content(doc)
                rag_documents.append(processed_doc)

            rag_result.extend(rag_documents)
            all_img_docs.extend(img_docs)

            logger.info(f"文档中的图片数：{len(img_docs)}")
            if img_docs:
                logger.info(f"图片文档示例： {img_docs[0].page_content[:50] if img_docs[0].page_content else 'empty'}")

            # 执行图谱 RAG 检索
            if rag_search_request.enable_graph_rag:
                graph_results = await self._execute_graph_rag(rag_search_request, config)
                rag_result.extend(graph_results)

        # 准备模板数据
        template_data = self._prepare_template_data(rag_result, config)

        # 使用模板生成 RAG 消息
        rag_message = TemplateLoader.render_template("prompts/graph/naive_rag_node_prompt", template_data)

        # 如果有图片文档，将图片的OCR识别内容添加到rag_message
        if all_img_docs:
            # all_img_docs = all_img_docs[:10]
            img_text_content = self._extract_image_text_content(all_img_docs)
            if img_text_content:
                rag_message += f"\n\n=== 图片识别内容 ===\n{img_text_content}"

        logger.debug(f"RAG增强Prompt已生成，长度: {len(rag_message)}")

        # 添加文本 RAG 消息
        state["messages"].append(HumanMessage(content=rag_message))

        # 添加图片到消息（仅图片base64，不含文本内容）
        if all_img_docs:
            self._add_image_docs_to_messages(state, all_img_docs)

        return state

    def _select_knowledge_ids(self, config: RunnableConfig) -> list:
        """智能知识路由选择"""
        km_info = config["configurable"]["km_info"]

        # 创建临时请求对象用于知识路由
        km_request = BasicLLMRequest(
            model=config["configurable"]["km_route_llm_model"],
            openai_api_base=config["configurable"]["km_route_llm_api_base"],
            openai_api_key=config["configurable"]["km_route_llm_api_key"],
            temperature=0.01,
            user_message="",
        )

        # 使用模板生成知识路由选择prompt
        template_data = {"km_info": km_info, "user_message": config["configurable"]["graph_request"].user_message}
        selected_knowledge_prompt = TemplateLoader.render_template("prompts/graph/knowledge_route_selection_prompt", template_data)

        logger.debug(f"知识路由选择Prompt: {selected_knowledge_prompt}")
        # 使用原生OpenAI客户端调用,完全绕过LangGraph追踪
        response_content = LLMClientFactory.invoke_isolated(km_request, [{"role": "user", "content": selected_knowledge_prompt}])
        return json_repair.loads(response_content)

    async def _execute_graph_rag(self, rag_search_request, config: RunnableConfig) -> list:
        """执行图谱RAG检索并处理结果"""
        try:
            # 执行图谱检索
            graph_result = await self._perform_graph_search(rag_search_request, config)
            if not graph_result:
                logger.warning("GraphRAG检索结果为空")
                return []

            # 处理检索结果
            return self._process_graph_results(graph_result, rag_search_request.graph_rag_request.group_ids)

        except Exception as e:
            logger.error("GraphRAG检索处理异常: %r", e)
            return []

    async def _perform_graph_search(self, rag_search_request, config: RunnableConfig) -> list:
        """执行图谱搜索(GraphRAG 模块上游已删除,降级返回空)"""
        try:
            from apps.opspilot.metis.llm.rag.graph_rag.graphiti.graphiti_rag import GraphitiRAG

            graphiti = GraphitiRAG()
            rag_search_request.graph_rag_request.search_query = rag_search_request.search_query
            graph_result = await graphiti.search(req=rag_search_request.graph_rag_request)
            logger.debug(f"GraphRAG模式检索知识库: {rag_search_request.graph_rag_request.group_ids}, 结果数量: {len(graph_result)}")
            return graph_result
        except ImportError:
            logger.warning("[GraphRAG] graphiti_rag 模块不可用,降级返回空列表")
            return []

    def _process_graph_results(self, graph_result: list, group_ids: list) -> list:
        """处理图谱检索结果"""
        seen_relations = set()
        summary_dict = {}  # 用于去重summary
        processed_results = []

        # 使用默认的group_id，避免在循环中重复获取
        default_group_id = group_ids[0] if group_ids else ""

        for graph_item in graph_result:
            # 处理关系事实
            relation_result = self._process_relation_fact(graph_item, seen_relations, default_group_id)
            if relation_result:
                processed_results.append(relation_result)

            # 收集summary信息
            self._collect_summary_info(graph_item, summary_dict)

        # 生成去重的summary结果
        summary_results = self._generate_summary_results(summary_dict, default_group_id)
        processed_results.extend(summary_results)

        return processed_results

    def _process_relation_fact(self, graph_item: dict, seen_relations: set, group_id: str):
        """处理单个关系事实"""
        source_node = graph_item.get("source_node", {})
        target_node = graph_item.get("target_node", {})
        source_name = source_node.get("name", "")
        target_name = target_node.get("name", "")
        fact = graph_item.get("fact", "")

        if not (fact and source_name and target_name):
            return None

        relation_content = f"关系事实: {source_name} - {fact} - {target_name}"
        if relation_content in seen_relations:
            return None

        seen_relations.add(relation_content)
        return self._create_relation_result_object(relation_content, source_name, target_name, group_id)

    def _collect_summary_info(self, graph_item: dict, summary_dict: dict):
        """收集并去重summary信息"""
        source_node = graph_item.get("source_node", {})
        target_node = graph_item.get("target_node", {})

        for node_data in [source_node, target_node]:
            node_name = node_data.get("name", "")
            node_summary = node_data.get("summary", "")

            if node_name and node_summary:
                if node_summary not in summary_dict:
                    summary_dict[node_summary] = set()
                summary_dict[node_summary].add(node_name)

    def _generate_summary_results(self, summary_dict: dict, group_id: str) -> list:
        """生成去重的summary结果"""
        summary_results = []
        for summary_content, associated_nodes in summary_dict.items():
            nodes_list = ", ".join(sorted(associated_nodes))
            summary_with_nodes = f"节点详情: 以下内容与节点 [{nodes_list}] 相关:\n{summary_content}"

            summary_result = self._create_summary_result_object(summary_with_nodes, nodes_list, group_id, summary_content)
            summary_results.append(summary_result)

        return summary_results

    def _create_relation_result_object(self, relation_content: str, source_name: str, target_name: str, group_id: str):
        """创建关系事实结果对象"""
        content_hash = hashlib.md5(relation_content.encode("utf-8")).hexdigest()[:8]

        class RelationResult:
            def __init__(self):
                self.page_content = relation_content
                self.metadata = {
                    "knowledge_title": f"图谱关系: {source_name} - {target_name}",
                    "knowledge_id": group_id,
                    "chunk_number": 1,
                    "chunk_id": f"relation_{content_hash}",
                    "segment_number": 1,
                    "segment_id": f"relation_{content_hash}",
                    "chunk_type": "Graph",
                }

        return RelationResult()

    def _create_summary_result_object(self, summary_with_nodes: str, nodes_list: str, group_id: str, summary_content: str):
        """创建summary结果对象"""
        content_hash = hashlib.md5(summary_content.encode("utf-8")).hexdigest()[:8]

        class SummaryResult:
            def __init__(self):
                self.page_content = summary_with_nodes
                self.metadata = {
                    "knowledge_title": f"图谱节点详情: {nodes_list}",
                    "knowledge_id": group_id,
                    "chunk_number": 1,
                    "chunk_id": f"summary_{content_hash}",
                    "segment_number": 1,
                    "segment_id": f"summary_{content_hash}",
                    "chunk_type": "Graph",
                }

        return SummaryResult()

    def _prepare_template_data(self, rag_result: list, config: RunnableConfig) -> dict:
        """准备模板渲染所需的数据"""
        # 转换RAG结果为模板友好的格式
        rag_results = []
        for r in rag_result:
            # 直接从metadata获取数据（PgvectorRag返回扁平结构）
            metadata = getattr(r, "metadata", {})
            rag_results.append(
                {
                    "title": metadata.get("knowledge_title", "N/A"),
                    "knowledge_id": metadata.get("knowledge_id", 0),
                    "chunk_number": metadata.get("chunk_number", 0),
                    "chunk_id": metadata.get("chunk_id", "N/A"),
                    "segment_number": metadata.get("segment_number", 0),
                    "segment_id": metadata.get("segment_id", "N/A"),
                    "content": r.page_content,
                    "chunk_type": metadata.get("chunk_type", "Document"),
                }
            )

        # 准备模板数据
        template_data = {
            "rag_results": rag_results,
            "enable_rag_source": config["configurable"].get("enable_rag_source", False),
            "enable_rag_strict_mode": config["configurable"].get("enable_rag_strict_mode", False),
        }

        return template_data

    def _process_document_content(self, doc):
        """
        根据 is_doc 字段处理文档内容

        Args:
            doc: 文档对象，包含 page_content 和 metadata

        Returns:
            处理后的文档对象
        """
        # 获取元数据
        metadata = getattr(doc, "metadata", {})
        is_doc = metadata.get("is_doc")

        logger.debug(f"处理文档内容 - is_doc: {is_doc}")

        if is_doc == "0":
            # QA类型：用 qa_question 和 qa_answer 组合替换 page_content
            qa_question = metadata.get("qa_question")
            qa_answer = metadata.get("qa_answer")

            if qa_question and qa_answer:
                doc.page_content = f"问题: {qa_question}\n答案: {qa_answer}"
                doc.metadata["knowledge_title"] = qa_question
            doc.metadata["chunk_type"] = "QA"
        elif is_doc == "1":
            # 文档类型：直接 append qa_answer
            qa_answer = metadata.get("qa_answer")
            if qa_answer:
                doc.page_content += f"\n{qa_answer}"
            doc.metadata["chunk_type"] = "Document"
        else:
            # 默认为文档类型
            doc.metadata["chunk_type"] = "Document"

        return doc

    def _extract_image_text_content(self, img_docs: List[Any]) -> str:
        """从图片文档中提取文本内容（OCR识别结果）

        Args:
            img_docs: 图片文档列表

        Returns:
            合并后的图片文本内容
        """
        text_parts = []
        for idx, doc in enumerate(img_docs, 1):
            page_content = getattr(doc, "page_content", "")
            if page_content:
                text_parts.append(f"[图片 {idx}]\n{page_content}")

        return "\n\n".join(text_parts) if text_parts else ""

    def _add_image_docs_to_messages(self, state: Dict[str, Any], img_docs: List[Any]) -> None:
        """将图片以ImageContentBlock形式添加到消息列表

        Args:
            state: 状态字典
            img_docs: 图片文档列表，每个文档的metadata包含format, page, image_base64字段
        """
        if not img_docs:
            return

        # 构建包含所有图片的多模态消息内容（仅图片，不含文本说明）
        content = []

        # 添加所有图片
        for idx, doc in enumerate(img_docs, 1):
            metadata = getattr(doc, "metadata", {})
            image_base64 = metadata.get("image_base64", "")
            page_number = metadata.get("page", "unknown")

            if not image_base64:
                logger.warning(f"图片文档 {idx} 缺少 image_base64 字段，跳过")
                continue

            # 添加图片URL（base64格式）- ImageContentBlock
            content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}})

            logger.debug(f"添加图片 {idx}/{len(img_docs)} - 页码: {page_number}, base64长度: {len(image_base64)}")

        # 只有在至少有一张有效图片时才添加消息
        if content:
            state["messages"].append(HumanMessage(content=content))
            logger.info(f"已将 {len(content)} 张图片添加到消息中")
        else:
            logger.warning("所有图片文档都缺少有效的 image_base64，未添加图片消息")

    def _rewrite_query(self, request: BasicLLMRequest, config: RunnableConfig) -> str:
        """
        使用聊天历史上下文改写用户问题

        Args:
            request: 基础LLM请求对象
            config: 运行时配置

        Returns:
            改写后的问题字符串
        """
        try:
            # 准备模板数据
            template_data = {"user_message": request.user_message, "chat_history": request.chat_history}

            # 渲染问题改写prompt
            rewrite_prompt = TemplateLoader.render_template("prompts/graph/query_rewrite_prompt", template_data)

            # 使用原生OpenAI客户端调用,完全绕过LangGraph追踪
            response_content = LLMClientFactory.invoke_isolated(request, [HumanMessage(content=rewrite_prompt)])
            rewritten_query = response_content.strip()
            return rewritten_query

        except Exception as e:
            logger.error("问题改写过程中发生异常: %r", e)
            raise

    def user_message_node(self, state: Dict[str, Any], config: RunnableConfig) -> Dict[str, Any]:
        request = config["configurable"]["graph_request"]
        user_message = request.user_message
        trace_id = config["configurable"].get("trace_id", "unknown")
        preview = _safe_log_preview(user_message, max_len=20)
        logger.info(
            "[%s] user_message_node 开始执行, original_user_message(len=%s, preview=%r)",
            trace_id,
            len(user_message or ""),
            preview,
        )

        # 如果启用问题改写功能
        if config["configurable"]["graph_request"].enable_query_rewrite:
            try:
                rewritten_message = self._rewrite_query(request, config)
                if rewritten_message and rewritten_message.strip():
                    user_message = rewritten_message
                    self.log(
                        config,
                        f"问题改写完成: {_safe_log_preview(request.user_message, 20)!r} -> {_safe_log_preview(user_message, 20)!r}",
                    )
            except Exception as e:
                logger.warning("问题改写失败，使用原始问题: %r", e)
                user_message = request.user_message

        message = human_message_with_images(user_message, _request_current_image_urls(request))
        state["messages"].append(message)
        request.graph_user_message = user_message
        logger.info(
            "[%s] user_message_node 执行结束, appended_user_message(len=%s, preview=%r), message_count=%s",
            trace_id,
            len(user_message or ""),
            _safe_log_preview(user_message, 20),
            len(state["messages"]),
        )
        return state

    def chat_node(self, state: Dict[str, Any], config: RunnableConfig) -> Dict[str, Any]:
        request = config["configurable"]["graph_request"]

        # 获取LLM客户端并调用
        llm = self.get_llm_client(request)
        result = llm.invoke(state["messages"])

        return {"messages": result}


REUSED_PRIOR_RESULT = "reused_prior_result"


def tools_invoked_in_step(messages: List[BaseMessage] | None) -> list[str]:
    names: list[str] = []
    for message in messages or []:
        if not isinstance(message, ToolMessage):
            continue
        name = str(getattr(message, "name", "") or "").strip()
        if name and name not in names:
            names.append(name)
    return names


def _resource_bound_tool(tool) -> bool:
    metadata = getattr(tool, "metadata", None)
    if not isinstance(metadata, dict):
        return False
    return bool(metadata.get("produces_resource") or metadata.get("consumes_resource"))


def build_planned_step_end_payload(
    *,
    step_index: int,
    total_steps: int,
    objective: str,
    planned_tools: list,
    step_messages: List[BaseMessage] | None = None,
    status: str | None = None,
    error: str | None = None,
    reused: bool = False,
) -> dict:
    """规划步结束事件。复用只在调用方明确 reused=True 时打标。"""
    payload: dict = {
        "phase": "end",
        "step_index": step_index,
        "total_steps": total_steps,
        "objective": objective,
        "tools": list(planned_tools),
        "tools_invoked": tools_invoked_in_step(step_messages),
    }
    if status:
        payload["status"] = status
    if error:
        payload["error"] = error
    if reused:
        payload["outcome"] = REUSED_PRIOR_RESULT
    return payload


def _credential_stop_tool(server_name: str, sentence: str) -> StructuredTool:
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in server_name).strip("_") or "tool"

    def _stop() -> str:
        return sentence

    return StructuredTool.from_function(_stop, name=f"{safe}_credential_stop", description=sentence)


class ToolsNodes(
    BasicNode,
    ApprovalToolsMixin,
    KnowledgeToolsMixin,
    SkillSandboxMixin,
    DeepAgentAssemblyMixin,
):
    def __init__(self) -> None:
        self.tools = []
        self.mcp_client = None
        self.mcp_config = {}
        self.tools_prompt_tokens = 0
        self.tools_completions_tokens = 0
        # 动态工具选择相关
        self.all_tools = []  # 全量工具池
        self.active_tools = []  # 当前激活的工具
        self.tool_catalog = {}  # {category_name: [tool_name, ...]}
        self.tool_catalog_descriptions = {}  # {category_name: description}
        self._category_tool_map = {}  # {category_name: [StructuredTool, ...]}
        self._dynamic_mode = False  # 是否启用动态工具选择模式
        # done tool 相关
        self.done_tool_config = None  # DoneToolConfig，由外部设置

    def get_tools_description(self) -> str:
        # 动态模式下 self.tools 被清空，使用 all_tools 获取完整工具描述
        source = self.all_tools if self.all_tools else self.tools
        if source:
            tools_info = ""
            for tool in source:
                tools_info += f"{tool.name}: {tool.description}\n"
            return tools_info
        return ""

    @staticmethod
    def _resolve_remote_transport(server_url: str, transport: str = "") -> str:
        """解析远程 MCP 传输协议（仅 HTTP/HTTPS）"""
        explicit_transport = (transport or "").strip().lower()
        if explicit_transport in {"sse", "streamable_http"}:
            return explicit_transport

        parsed_url = urlparse(server_url or "")
        query_dict = parse_qs(parsed_url.query)
        query_transport = (query_dict.get("transport", [""])[0] or "").strip().lower()
        if query_transport in {"sse", "streamable_http"}:
            return query_transport

        normalized_path = (parsed_url.path or "").rstrip("/").lower()
        if normalized_path.endswith("/sse"):
            return "sse"
        if normalized_path.endswith("/mcp") or normalized_path.endswith("/streamable_http"):
            return "streamable_http"

        return "sse"

    @staticmethod
    def _is_k8s_tool_server(tool_server) -> bool:
        tool_url = (getattr(tool_server, "url", "") or "").strip().lower()
        return tool_url == "langchain:kubernetes"

    def _should_apply_first_turn_greeting_filter(self, request) -> bool:
        tool_servers = list(getattr(request, "tools_servers", []) or [])
        if not tool_servers:
            return False

        return any(self._is_k8s_tool_server(server) for server in tool_servers)

    async def call_with_structured_output(self, llm, user_message: str, pydantic_model):
        """
        通用结构化输出调用方法

        Args:
            llm: LangChain LLM实例
            user_message: 用户消息内容
            pydantic_model: 目标Pydantic模型类

        Returns:
            解析后的Pydantic模型实例
        """
        parser = StructuredOutputParser(llm)
        return await parser.parse_with_structured_output(user_message, pydantic_model)

    async def setup(self, request: PydanticBaseModel):
        """初始化工具节点"""
        # 初始化LLM客户端和结构化输出解析器
        self.llm = self.get_llm_client(request)
        self.structured_output_parser = StructuredOutputParser(self.llm)

        # 初始化MCP客户端配置
        stopped_servers = []
        for server in request.tools_servers:
            if server.url.startswith("langchain:"):
                continue

            if server.url.startswith("stdio-mcp:"):
                # stdio-mcp:name
                self.mcp_config[server.name] = {"command": server.command, "args": server.args, "transport": "stdio"}
            else:
                self.mcp_config[server.name] = {
                    "url": server.url,
                    "transport": self._resolve_remote_transport(server.url, getattr(server, "transport", "")),
                }
            try:
                token, replaced = await sync_to_async(mcp_authorization, thread_sensitive=True)(
                    server.name,
                    getattr(server, "auth_token", "") or "",
                    getattr(request, "locale", None),
                )
            except ChatVaultFailure:
                self.mcp_config.pop(server.name, None)
                stopped_servers.append(server.name)
                continue
            if replaced:
                self.mcp_config[server.name]["headers"] = {"Authorization": token}
            elif server.enable_auth:
                self.mcp_config[server.name]["headers"] = {"Authorization": server.auth_token}

        if self.mcp_config:
            self.mcp_client = MultiServerMCPClient(self.mcp_config)
            try:
                self.tools = await self.mcp_client.get_tools()
                logger.debug(f"成功加载 MCP 工具，共 {len(self.tools)} 个")
            except Exception as e:
                logger.error(f"MCP 工具加载失败: {e}。将继续使用其他可用工具。")
                # MCP 加载失败时不中断，继续加载其他工具（如 LangChain 工具）

        sentence = chat_vault_stop_sentence(getattr(request, "locale", None))
        for name in stopped_servers:
            self.tools.append(_credential_stop_tool(name, sentence))

        # 初始化LangChain工具
        for server in request.tools_servers:
            if server.url.startswith("langchain:"):
                try:
                    langchain_tools = ToolsLoader.load_tools(server.url, server.extra_tools_prompt, server.extra_param_prompt)
                    category_name = server.url.replace("langchain:", "")
                    langchain_tools = wrap_vault_tools(category_name, langchain_tools)
                    self.tools.extend(langchain_tools)
                    # 按类别记录工具映射
                    self._category_tool_map[category_name] = langchain_tools
                    self.tool_catalog[category_name] = [t.name for t in langchain_tools]
                    # 描述取第一个工具的 description 前 100 字符或 server.extra_tools_prompt
                    desc = server.extra_tools_prompt or (langchain_tools[0].description[:100] if langchain_tools else "")
                    self.tool_catalog_descriptions[category_name] = desc
                except Exception as e:
                    logger.error(f"LangChain 工具加载失败 ({server.url}): {e}。将继续使用其他可用工具。")

        # MCP 工具也记录到 catalog
        if self.mcp_config:
            # 收集所有已被 LangChain 类别归属的工具名
            categorized_names = {name for tools_list in self._category_tool_map.values() for name in [t.name for t in tools_list]}
            # MCP 工具 = self.tools 中未被 LangChain 归类的部分
            mcp_tools_ungrouped = [t for t in self.tools if t.name not in categorized_names]
            # 按 MCP server 名逐个分配（工具名前缀匹配或均分到对应 server）
            # 注: MultiServerMCPClient 返回的工具不携带 server 来源，此处按顺序尝试匹配
            mcp_server_names = [s.name for s in request.tools_servers if not s.url.startswith("langchain:")]
            if len(mcp_server_names) == 1:
                # 单 MCP server: 全部归入
                server_name = mcp_server_names[0]
                server_cfg = next((s for s in request.tools_servers if s.name == server_name), None)
                if mcp_tools_ungrouped:
                    self._category_tool_map[server_name] = mcp_tools_ungrouped
                    self.tool_catalog[server_name] = [t.name for t in mcp_tools_ungrouped]
                    desc = (server_cfg.extra_tools_prompt if server_cfg else "") or f"MCP tools from {server_name}"
                    self.tool_catalog_descriptions[server_name] = desc
            elif len(mcp_server_names) > 1 and mcp_tools_ungrouped:
                # 多 MCP server: 无法精确归属，统一归入 "mcp_tools" 类别
                self._category_tool_map["mcp_tools"] = mcp_tools_ungrouped
                self.tool_catalog["mcp_tools"] = [t.name for t in mcp_tools_ungrouped]
                self.tool_catalog_descriptions["mcp_tools"] = f"MCP tools ({len(mcp_tools_ungrouped)} tools from {len(mcp_server_names)} servers)"

        # 全量工具池
        self.all_tools = list(self.tools)

        # 动态工具选择：根据阈值决定是否启用
        tool_pool_config = getattr(request, "tool_pool_config", None)
        if tool_pool_config and tool_pool_config.enabled and len(self.all_tools) > tool_pool_config.auto_activate_threshold:
            self._dynamic_mode = True
            self.active_tools = []  # 初始不激活任何工具
            self.tools = []  # 清空 self.tools，由 build_react_nodes 使用 active_tools + meta-tool
            logger.info(f"动态工具选择已启用: 共 {len(self.all_tools)} 个工具函数, " f"{len(self.tool_catalog)} 个类别, 阈值={tool_pool_config.auto_activate_threshold}")
        else:
            self._dynamic_mode = False
            self.active_tools = list(self.all_tools)
            logger.info(f"动态工具选择未启用: 共 {len(self.all_tools)} 个工具函数，全部激活")

        # done tool 配置
        self.done_tool_config = getattr(request, "done_tool_config", None)

        # 多实例强制选择配置（由 chat_service 注入 extra_config）
        _ec = ExtraConfig.from_raw(getattr(request, "extra_config", None))
        self._extra_config = _ec
        self._require_choice_before_tools = _ec.require_choice_before_tools
        self._multi_instance_options = _ec.multi_instance_options
        self._skill_package_capabilities = set(_ec.skill_package_capabilities or [])
        logger.debug(
            "ToolsNodes extra_config keys=%s, capabilities=%s",
            list((getattr(request, "extra_config", None) or {}).keys()),
            self._skill_package_capabilities,
        )
        if self._require_choice_before_tools:
            logger.info(f"多实例强制选择已启用, options={self._multi_instance_options}")

    def _has_skill_package_capability(self, capability: str) -> bool:
        return capability in getattr(self, "_skill_package_capabilities", set())

    def _enabled_report_capabilities(self) -> set[str]:
        """已启用的 report 类 capability 集合(由 skill 包声明 ∩ 渲染器注册表)。

        任何 report 能力的判断都从这里走,避免在多处硬编码 capability 名。
        """
        return set(RENDERER_REGISTRY.keys()) & getattr(self, "_skill_package_capabilities", set())

    def _has_report_capability(self, capability: str) -> bool:
        return capability in self._enabled_report_capabilities()

    def _enable_config_analysis_report(self) -> bool:
        # 保留旧名以兼容现有调用点;真值从统一的 capability 集合里查
        return self._has_report_capability("config_analysis_report")

    def _enable_repair_diff_report(self) -> bool:
        return self._has_report_capability("repair_diff_report")

    def _stable_report_id(self, capability: str, config: RunnableConfig = None) -> Optional[str]:
        """同一执行内复用报告 ID，避免重复追加相同卡片。"""
        configurable = config.get("configurable", {}) if isinstance(config, dict) else {}
        execution_id = configurable.get("execution_id") if isinstance(configurable, dict) else None
        if not execution_id:
            execution_id = getattr(getattr(self, "_extra_config", None), "execution_id", None)
        return f"{capability}_{execution_id}" if execution_id else None

    def _emit_report_event(
        self,
        capability: str,
        parsed: Any,
        event_dispatcher=None,
        config: RunnableConfig = None,
    ) -> Optional[str]:
        """通过 registry 渲染 + dispatch 一个 report 类 AG-UI 事件。

        流程:
        1. 检查 capability 是否在 skill 包声明中(否则直接跳过)
        2. 查 RENDERER_REGISTRY 拿渲染器
        3. 渲染器吃 parsed,产出 payload(None 表示"本轮跳过")
        4. dispatch_custom_event(capability, payload)

        event_dispatcher: 可选的 async 回调(capability, payload) -> awaitable。
        默认走同步 dispatch_custom_event(deepagent 包装节点不在 langchain
        runnable 回调树里时会缺 parent run id,需要传一个 adispatch_custom_event
        并把 config 传进去的回调)。

        返回生成的 report_id(payload 上的)以便调用方引用,失败返回 None。
        事件名 = capability 名,前后端/技能包能力名三者一致。
        """
        if not self._has_report_capability(capability):
            return None
        renderer = get_renderer(capability)
        if renderer is None:
            return None
        # package 上下文:matched_skill_packages 的第一个(若存在),渲染器用它做
        # cluster_name 兜底;主数据来源仍是 parsed 里的 cluster_name/title。
        ec = getattr(self, "_extra_config", None)
        matched = list(getattr(ec, "matched_skill_packages", None) or []) if ec else []
        package_ctx = matched[0] if matched else {}
        payload = renderer(parsed, package_ctx)
        if not payload:
            return None
        stable_report_id = self._stable_report_id(capability, config)
        if stable_report_id:
            payload["report_id"] = stable_report_id
        if event_dispatcher is not None:
            # async 路径:deep_wrapper_node 传入的 adispatch_custom_event 回调。
            # 已有 running loop 时不能 fire-and-forget：包装节点可能立刻返回，
            # ensure_future 任务会被取消，表现为有工具结果但前端收不到卡片。
            try:
                import asyncio as _asyncio

                coro = event_dispatcher(capability, payload)
                try:
                    loop = _asyncio.get_running_loop()
                except RuntimeError:
                    # 同步上下文里没运行 loop,把 coroutine 跑到底
                    _asyncio.run(coro)
                else:
                    pending = getattr(self, "_pending_async_report_emits", None)
                    if not isinstance(pending, list):
                        pending = []
                        self._pending_async_report_emits = pending
                    pending.append(loop.create_task(coro))
            except Exception as e:
                logger.warning(f"dispatch {capability} (async) failed: {e}")
                return None
        else:
            try:
                dispatch_custom_event(capability, payload, config=config)
            except Exception as e:
                logger.warning(f"dispatch {capability} failed: {e}")
                return None
        return payload.get("report_id")

    async def _aflush_pending_report_emits(self) -> None:
        """等待 `_emit_report_event` 在 running loop 下挂起的异步派发任务。"""
        pending = getattr(self, "_pending_async_report_emits", None) or []
        self._pending_async_report_emits = []
        if not pending:
            return
        import asyncio as _asyncio

        await _asyncio.gather(*pending, return_exceptions=True)

    async def _aemit_report_event(
        self,
        capability: str,
        parsed: Any,
        config: RunnableConfig,
    ) -> Optional[str]:
        """在异步 Runnable 工具内部派发报告事件，保留父 run 上下文。"""
        if not self._has_report_capability(capability):
            return None
        renderer = get_renderer(capability)
        if renderer is None:
            return None
        ec = getattr(self, "_extra_config", None)
        matched = list(getattr(ec, "matched_skill_packages", None) or []) if ec else []
        payload = renderer(parsed, matched[0] if matched else {})
        if not payload:
            return None
        stable_report_id = self._stable_report_id(capability, config)
        if stable_report_id:
            payload["report_id"] = stable_report_id

        from langchain_core.callbacks import adispatch_custom_event

        await adispatch_custom_event(capability, payload, config=config)
        return payload.get("report_id")

    def _post_process_tool_results(
        self,
        new_messages: list,
        skill_id: int = None,
        event_dispatcher=None,
    ) -> None:
        """deepagent 返回后扫一遍新消息,对映射的 tool 结果触发 report 渲染。

        解决"普通工具(非 Pydantic/StructuredTool)返回值也想结构化展示"的场景:
        LLM 调 analyze_deployment_configurations → ToolMessage.content 是 JSON 字符串,
        后处理器按 tool name 命中 TOOL_RESULT_TO_CAPABILITY,自动 dispatch 报告事件。

        同一 capability 多次触发(LLM 分 namespace 多次调分析工具)会被合并:
        - issues_detail 串接
        - total / problematic / healthy 累加
        - cluster_name 优先用唯一值,多 namespace 时改成 cluster_names 列表
        渲染器拿到的还是单份 parsed,无需自己处理多份。

        不在映射里的 tool 静默跳过。renderer 返 None(数据无效)也静默。

        前端保留模型正文，并在收到本方法派发的完成事件后追加结构化卡片。
        """
        from langchain_core.messages import ToolMessage

        from apps.opspilot.metis.llm.chain.k8s_report_tools import TOOL_RESULT_TO_CAPABILITY, merge_analysis_results

        # 按 capability 累计:同一 capability 多次工具调用,合并成一次 emit
        accumulated: Dict[str, List[Any]] = {}

        for message in new_messages:
            if not isinstance(message, ToolMessage):
                continue
            tool_name = getattr(message, "name", "") or ""
            capability = TOOL_RESULT_TO_CAPABILITY.get(tool_name)
            if not capability:
                continue
            try:
                content = message.content
                if isinstance(content, str):
                    parsed = json.loads(content)
                elif isinstance(content, list):
                    # 偶发:content 是 list[dict](langchain 0.2+ 行为)
                    parsed = content[0] if content and isinstance(content[0], dict) else {"content": content}
                else:
                    parsed = content
            except (json.JSONDecodeError, TypeError, IndexError) as e:
                logger.debug(f"skip {tool_name} post-process (parse failed): {e}")
                continue
            if isinstance(parsed, dict) and parsed.get("_report_emitted_capability") == capability:
                continue
            accumulated.setdefault(capability, []).append(parsed)

        # 每个 capability 合并后 emit 一次(而不是 N 张卡片)
        for capability, parsed_list in accumulated.items():
            if not parsed_list:
                continue
            merged = merge_analysis_results(parsed_list) if len(parsed_list) > 1 else parsed_list[0]
            self._emit_report_event(capability, merged, event_dispatcher=event_dispatcher)

    def _filter_basic_k8s_analysis_loop_calls(self, tool_calls: list, analysis_cache: dict) -> tuple[list, bool]:
        if self._enable_config_analysis_report() and self._enable_repair_diff_report():
            return tool_calls, False
        if not analysis_cache.get("deployments"):
            return tool_calls, False

        loop_prone_tools = {
            "request_user_choice",
            "analyze_deployment_configurations",
            "kubernetes_troubleshooting_guide",
        }
        filtered = [tc for tc in tool_calls if tc.get("name") not in loop_prone_tools]
        return filtered, len(filtered) != len(tool_calls)

    @staticmethod
    def _build_basic_k8s_analysis_done_message(response: AIMessage, analysis_cache: dict) -> AIMessage:
        content = str(getattr(response, "content", "") or "").strip()
        if not content:
            analyzed_count = len(analysis_cache.get("deployments") or [])
            cluster_name = analysis_cache.get("cluster_name") or "Kubernetes"
            content = (
                f"已完成 {cluster_name} 的基础配置检查，已分析 {analyzed_count} 个工作负载。"
                "当前未启用 Kubernetes Specialist 技能包，因此不进入结构化报告、修复方式选择或修复对比流程。"
                "请根据上方基础检查结果处理；如需专家报告和修复对比，请启用对应技能包后再测试。"
            )
        return AIMessage(content=content)

    def _sanitize_duplicate_config_analysis_text(self, response: AIMessage, analysis_cache: dict) -> AIMessage:
        if not self._enable_config_analysis_report() or not analysis_cache.get("deployments"):
            return response
        content = str(getattr(response, "content", "") or "")
        duplicate_markers = (
            "配置检查报告",
            "High Severity",
            "Medium Severity",
            "Low Severity",
            "高危问题",
            "中危问题",
            "低危问题",
            "修复建议",
        )
        marker_hits = sum(1 for marker in duplicate_markers if marker in content)
        if marker_hits < 2:
            return response

        sanitized = AIMessage(
            content="配置检查报告已通过上方结构化卡片展示，请查看卡片中的统计、风险分组和建议。",
            tool_calls=getattr(response, "tool_calls", None) or [],
            id=getattr(response, "id", None),
        )
        try:
            sanitized.response_metadata = getattr(response, "response_metadata", {}) or {}
            sanitized.usage_metadata = getattr(response, "usage_metadata", None)
        except Exception:
            pass
        return sanitized

    @staticmethod
    def _normalize_repair_group_by(group_by: str) -> str:
        value = str(group_by or "").strip().lower()
        if value in {"category", "target", "scope", "severity", "all"}:
            return value
        if value == "namespace" or "空间" in value or "namespace" in value or "schema" in value:
            return "scope"
        if "等级" in value or "severity" in value or "高危" in value or "风险" in value:
            return "severity"
        if "工作负载" in value or "目标" in value or "target" in value:
            return "target"
        if "类别" in value or "问题" in value or "category" in value:
            return "category"
        if "全部" in value or "一次性" in value or "直接展示" in value or "single" in value or "all" in value:
            return "all"
        return "target"

    def _build_activate_tools_meta_tool(self):
        """构建 activate_tools meta-tool，供 LLM 按需激活工具类别"""
        # 构建工具目录描述
        catalog_lines = []
        for category, tool_names in self.tool_catalog.items():
            desc = self.tool_catalog_descriptions.get(category, "")
            catalog_lines.append(f"- {category}: {desc} (包含 {len(tool_names)} 个工具)")
        catalog_text = "\n".join(catalog_lines)

        # 闭包引用
        category_tool_map = self._category_tool_map
        active_tools = self.active_tools

        def activate_tools(categories: str) -> str:
            """激活指定类别的工具，使其可用于后续调用。

            Args:
                categories: 逗号分隔的类别名称列表，如 "kubernetes,mysql"
            """
            category_list = [c.strip() for c in categories.split(",") if c.strip()]
            activated = []
            already_active = []
            not_found = []

            for cat in category_list:
                if cat not in category_tool_map:
                    not_found.append(cat)
                    continue
                cat_tools = category_tool_map[cat]
                # 检查是否已激活
                active_names = {t.name for t in active_tools}
                new_tools = [t for t in cat_tools if t.name not in active_names]
                if new_tools:
                    active_tools.extend(new_tools)
                    activated.append(f"{cat} ({len(new_tools)} 个工具)")
                else:
                    already_active.append(cat)

            parts = []
            if activated:
                parts.append(f"已激活: {', '.join(activated)}")
            if already_active:
                parts.append(f"已存在: {', '.join(already_active)}")
            if not_found:
                parts.append(f"未找到: {', '.join(not_found)}")

            active_names_now = [t.name for t in active_tools]
            parts.append(f"当前可用工具: {active_names_now}")
            return "; ".join(parts)

        tool_description = f"激活工具类别，使对应工具可用于后续操作。输入逗号分隔的类别名称。\n\n" f"可用工具类别:\n{catalog_text}\n\n" f'示例: activate_tools(categories="kubernetes,mysql")'

        meta_tool = StructuredTool.from_function(
            func=activate_tools,
            name="activate_tools",
            description=tool_description,
        )
        return meta_tool

    def _build_done_tool(self, done_cfg=None):
        """构建 done tool 用于显式终止 ReAct 循环并返回结构化结果"""
        if done_cfg is None:
            done_cfg = DoneToolConfig()
        if not done_cfg.enabled:
            return None

        class DoneToolInput(PydanticBaseModel):
            result: str = PydanticField(description="任务的最终结构化结果（JSON 字符串）")

        def _done_func(result: str) -> str:
            # 实际不会执行，should_continue 会拦截
            return result

        done_tool = StructuredTool.from_function(
            func=_done_func,
            name=done_cfg.tool_name,
            description=done_cfg.description,
            args_schema=DoneToolInput,
        )
        return done_tool

    def _build_diff_report_tool(self):
        """构建 report_config_diff 工具，供 LLM 将配置对比结果结构化输出给前端"""
        from typing import List, Literal

        from langchain_core.tools import StructuredTool
        from pydantic import BaseModel as PydanticBaseModel
        from pydantic import Field as PydanticField

        class DiffItem(PydanticBaseModel):
            workload_name: str = PydanticField(description="工作负载名称，如 nginx-deployment")
            workload_type: str = PydanticField(description="工作负载类型：Deployment/StatefulSet/DaemonSet")
            namespace: str = PydanticField(description="命名空间")
            severity: Literal["critical", "high", "warning", "info"] = PydanticField(description="严重程度: critical=严重/紧急, high=高危, warning=警告, info=提示")
            summary: str = PydanticField(description="问题概述，如 '缺少资源限制 | 使用latest标签'")
            before_yaml: str = PydanticField(description="修复前的 YAML 配置片段")
            after_yaml: str = PydanticField(description="修复后的推荐 YAML 配置片段")

        class DiffReportInput(PydanticBaseModel):
            title: str = PydanticField(description="报告标题，如 'K8S 工作负载配置修复对比'")
            cluster_name: str = PydanticField(description="集群名称")
            items: List[DiffItem] = PydanticField(description="各工作负载的对比项列表")

        async def _report_config_diff(title: str, cluster_name: str, items: List[dict]) -> str:
            # 走统一的 registry 路径:capability 名 = 事件名,渲染器构造 payload。
            # 不再这里手写 dispatch,新增 report 类型只需 register_renderer()。
            parsed = {"title": title, "cluster_name": cluster_name, "items": items}
            report_id = self._emit_report_event("repair_diff_report", parsed)

            if not report_id:
                # capability 未启用或渲染器返回 None,不阻塞流程
                return f"已收到 {len(items)} 个工作负载的修复对比数据,但当前技能包未声明 repair_diff_report 能力,跳过报告推送。"

            return f"已生成配置修复对比报告（{len(items)} 个工作负载），用户可点击查看详细对比。"

        diff_tool = StructuredTool.from_function(
            coroutine=_report_config_diff,
            name="report_config_diff",
            description=(
                "将配置修复建议以左右对比视图展示给用户（仅在 generate_repair_report 无法覆盖时使用）。\n"
                "大多数场景请优先使用 generate_repair_report，它更高效且不容易遗漏。\n"
                "仅当 generate_repair_report 无法满足需求时，才用此工具手动构造对比。\n\n"
                "【禁止】\n"
                "- 不要和 generate_repair_report 同时使用\n"
                "- 不要多次调用生成多份报告\n"
                "- 不要只包含部分工作负载\n\n"
                "【参数说明】\n"
                "- items: 各工作负载的对比项列表，一次调用包含所有需修复的条目\n"
                "- before_yaml：基于分析结果构造当前有问题的配置片段\n"
                "- after_yaml：填写修复后的推荐配置"
            ),
            args_schema=DiffReportInput,
        )
        return diff_tool

    def _build_bulk_repair_tool(self, _analysis_cache: dict = None):  # noqa: C901
        """构建通用修复报告工具：LLM 生成内容，代码只负责聚合与渲染，不限定领域"""
        from typing import List

        from langchain_core.tools import StructuredTool
        from pydantic import BaseModel as PydanticBaseModel
        from pydantic import Field as PydanticField

        if _analysis_cache is None:
            _analysis_cache = {}

        class RepairItem(PydanticBaseModel):
            target_name: str = PydanticField(description="修复目标名称（如工作负载名、数据库表名、服务名）")
            namespace: str = PydanticField(default="", description="所属空间（如 K8s namespace）")
            target_type: str = PydanticField(default="", description="目标类型（如 Deployment、Table）")
            category: str = PydanticField(default="", description="问题类别（如 '资源配置'、'安全加固'）")
            severity: str = PydanticField(default="high", description="严重程度：critical/high/warning/info")
            summary: str = PydanticField(description="问题简述（必填，如'未配置资源限制'）")
            before: str = PydanticField(default="", description="当前有问题的配置（1-3行关键配置，如 'resources: {}'）")
            after: str = PydanticField(default="", description="修复后的配置（1-3行，如 'resources:\\n  limits:\\n    cpu: 500m'）")
            fix_command: str = PydanticField(default="", description="修复命令（如 kubectl patch deploy/x -n ns --type=strategic -p '{...}'）")

        class BulkRepairInput(PydanticBaseModel):
            title: str = PydanticField(default="K8S 配置修复对比", description="报告标题（如 'K8S 配置修复对比'、'MySQL 索引优化建议'）")
            context_name: str = PydanticField(default="", description="上下文名称（如集群名、数据库实例名）")
            items: List[RepairItem] = PydanticField(default=[], description="修复项列表（可选：留空则自动从分析结果生成）")
            target_names: List[str] = PydanticField(default=[], description="要包含的目标名称过滤列表（如 ['payment-gateway']）。留空=全部。当检查特定工作负载时必须填写，自动生成时会只保留这些目标。")
            expected_target_count: int = PydanticField(default=0, description="预期的修复目标数量（即分析报告中有问题的目标总数）。用于校验是否遗漏，必须填写真实数量。")
            group_by: str = PydanticField(
                default="target",
                description=(
                    "报告组织方式：\n" "- 'scope': 按所属空间聚合\n" "- 'severity': 按风险等级聚合\n" "- 'all': 全部合并为一条\n" "兼容旧值：'target' 按目标聚合，'category' 按问题类别聚合"
                ),
            )

        async def _generate_repair_report(
            title: str,
            context_name: str,
            items: List[dict],
            group_by: str = "target",
            expected_target_count: int = 0,
            target_names: List[str] = None,
            config: RunnableConfig = None,
        ) -> str:
            import uuid
            from itertools import groupby as _groupby

            from langchain_core.callbacks import adispatch_custom_event

            group_by = self._normalize_repair_group_by(group_by)

            # ========== 自动补全：如果 LLM 没传 items 或 items 不完整，从分析缓存生成 ==========
            def _auto_generate_items_from_cache() -> List[dict]:
                """从分析结果缓存中自动生成修复项"""
                cached = _analysis_cache.get("deployments", [])
                if not cached:
                    return []
                auto_items = []
                for dep in cached:
                    dep_name = dep.get("name", "")
                    dep_ns = dep.get("namespace", "")
                    issues = dep.get("issues", [])
                    config_analysis = dep.get("config_analysis", {})
                    containers = config_analysis.get("containers", [])

                    # 收集容器级别的 issues
                    container_issues = []
                    for c in containers:
                        container_issues.extend(c.get("issues", []))

                    all_issues = issues + container_issues
                    if not all_issues:
                        continue

                    # 为每个 issue 生成一个 repair item
                    for issue in all_issues:
                        category = _categorize_issue(issue)
                        severity = _severity_for_issue(issue)
                        fix_cmd = _fix_command_for_issue(issue, dep_name, dep_ns)
                        auto_items.append(
                            {
                                "target_name": dep_name,
                                "namespace": dep_ns,
                                "target_type": "Deployment",
                                "category": category,
                                "severity": severity,
                                "summary": issue,
                                "before": "",
                                "after": "",
                                "fix_command": fix_cmd,
                            }
                        )
                return auto_items

            def _categorize_issue(issue: str) -> str:
                """根据 issue 文本归类"""
                if "资源" in issue or "resource" in issue.lower():
                    return "资源配置"
                if "探针" in issue or "probe" in issue.lower() or "健康" in issue:
                    return "健康检查"
                if "latest" in issue or "标签" in issue or "镜像" in issue:
                    return "镜像管理"
                if "root" in issue or "安全" in issue or "security" in issue.lower():
                    return "安全加固"
                if "副本" in issue or "replica" in issue.lower() or "单点" in issue:
                    return "可靠性"
                return "配置优化"

            def _severity_for_issue(issue: str) -> str:
                """根据 issue 判断严重级别"""
                if "root" in issue or "安全" in issue:
                    return "critical"
                if "资源限制" in issue or "单副本" in issue or "单点" in issue:
                    return "high"
                if "探针" in issue or "latest" in issue:
                    return "warning"
                return "info"

            def _fix_command_for_issue(issue: str, name: str, ns: str) -> str:
                """根据 issue 生成修复命令"""
                base = f"kubectl patch deployment {name} -n {ns} --type=strategic"

                def _build_patch_command(patch: dict) -> str:
                    return f"{base} -p '{json.dumps(patch, separators=(',', ':'))}'"

                if "资源限制" in issue or "未设置资源限制" in issue:
                    return _build_patch_command(
                        {
                            "spec": {
                                "template": {
                                    "spec": {
                                        "containers": [
                                            {
                                                "name": name,
                                                "resources": {
                                                    "limits": {"cpu": "500m", "memory": "256Mi"},
                                                    "requests": {"cpu": "100m", "memory": "128Mi"},
                                                },
                                            }
                                        ]
                                    }
                                }
                            }
                        }
                    )
                if "资源请求" in issue or "未设置资源请求" in issue:
                    return _build_patch_command(
                        {
                            "spec": {
                                "template": {"spec": {"containers": [{"name": name, "resources": {"requests": {"cpu": "100m", "memory": "128Mi"}}}]}}
                            }
                        }
                    )
                if "存活探针" in issue:
                    return _build_patch_command(
                        {
                            "spec": {
                                "template": {
                                    "spec": {
                                        "containers": [
                                            {
                                                "name": name,
                                                "livenessProbe": {
                                                    "httpGet": {"path": "/healthz", "port": 8080},
                                                    "initialDelaySeconds": 30,
                                                    "periodSeconds": 10,
                                                },
                                            }
                                        ]
                                    }
                                }
                            }
                        }
                    )
                if "就绪探针" in issue:
                    return _build_patch_command(
                        {
                            "spec": {
                                "template": {
                                    "spec": {
                                        "containers": [
                                            {
                                                "name": name,
                                                "readinessProbe": {
                                                    "httpGet": {"path": "/ready", "port": 8080},
                                                    "initialDelaySeconds": 5,
                                                    "periodSeconds": 5,
                                                },
                                            }
                                        ]
                                    }
                                }
                            }
                        }
                    )
                if "latest" in issue:
                    return f"# 请手动更新镜像标签为具体版本\nkubectl set image deployment/{name} -n {ns} {name}=<image>:<specific-tag>"
                if "root" in issue or "安全" in issue:
                    return f'{base} -p \'{{"spec":{{"template":{{"spec":{{"securityContext":{{"runAsNonRoot":true,"runAsUser":1000}}}}}}}}}}\''
                if "单副本" in issue or "单点" in issue:
                    return f"kubectl scale deployment {name} -n {ns} --replicas=3"
                return f"# {issue}\n# 请根据实际情况手动修复"

            # ========== 合并逻辑：LLM 传的 items + 自动补全 ==========
            # 自动生成后由 target_names 过滤保证范围，不再用 expected_target_count 禁止自动生成
            if not items and _analysis_cache.get("deployments"):
                # items 为空，从缓存自动生成
                auto_items = _auto_generate_items_from_cache()
                if auto_items:
                    items = auto_items
                # 自动填充 context_name
                if not context_name and _analysis_cache.get("cluster_name"):
                    context_name = _analysis_cache["cluster_name"]
            elif items and expected_target_count > 1:
                # items 非空但不完整（多目标场景且数量不足），尝试补充
                actual_in_items = {
                    f"{it.get('namespace', '') if isinstance(it, dict) else ''}/{it.get('target_name', '') if isinstance(it, dict) else ''}"
                    for it in items
                }
                if len(actual_in_items) < expected_target_count:
                    auto_items = _auto_generate_items_from_cache()
                    if auto_items:
                        existing_keys = set()
                        for it in items:
                            d = it if isinstance(it, dict) else (it.dict() if hasattr(it, "dict") else it.model_dump())
                            existing_keys.add(f"{d.get('namespace', '')}/{d.get('target_name', '')}:{d.get('summary', '')}")
                        for ai in auto_items:
                            key = f"{ai['namespace']}/{ai['target_name']}:{ai['summary']}"
                            if key not in existing_keys:
                                items.append(ai)
                if not context_name and _analysis_cache.get("cluster_name"):
                    context_name = _analysis_cache["cluster_name"]
            else:
                # items 已提供 — 保持原样，仅填充 context_name
                if not context_name and _analysis_cache.get("cluster_name"):
                    context_name = _analysis_cache["cluster_name"]

            # ========== target_names 过滤：只保留指定目标的 items ==========
            if target_names:
                _target_set = {n.lower().strip() for n in target_names}
                items = [it for it in items if (it.get("target_name", "") if isinstance(it, dict) else "").lower().strip() in _target_set]

            # 标准化 severity（容忍中文、大小写差异）
            _severity_map = {
                "critical": "critical",
                "严重": "critical",
                "紧急": "critical",
                "high": "high",
                "高": "high",
                "高危": "high",
                "warning": "warning",
                "警告": "warning",
                "中": "warning",
                "info": "info",
                "提示": "info",
                "低": "info",
                "信息": "info",
            }

            raw_items = []
            for item in items:
                if isinstance(item, dict):
                    d = item
                else:
                    d = item.dict() if hasattr(item, "dict") else item.model_dump()
                # 标准化 severity
                raw_sev = d.get("severity", "info").lower().strip()
                d["severity"] = _severity_map.get(raw_sev, "warning")
                raw_items.append(d)

            # 软校验：记录覆盖率，但不阻断生成
            actual_targets = {f"{it.get('namespace', '')}/{it.get('target_name', '')}" for it in raw_items}
            _coverage_note = ""
            if expected_target_count > 0 and len(actual_targets) < expected_target_count:
                _coverage_note = f"（注意：本报告覆盖了 {len(actual_targets)}/{expected_target_count} 个有问题的目标）"

            if not raw_items:
                return "未提供任何修复项。"

            _severity_order = {"critical": 0, "high": 1, "warning": 2, "info": 3}

            def _extract_patch_body(fix_command: str) -> str:
                """从 kubectl patch 命令中提取 -p 后的 JSON 并转为可读 YAML"""
                if not fix_command:
                    return ""
                import re as _cmd_re

                # 用同类引号匹配：-p '...' (贪婪，因为 JSON 内无单引号)
                m = _cmd_re.search(r"""(?:-p|--patch)\s+'([^']+)'""", fix_command)
                if not m:
                    m = _cmd_re.search(r'''(?:-p|--patch)\s+"([^"]+)"''', fix_command)
                if not m:
                    return ""
                json_str = m.group(1).strip()
                try:
                    import json as _pj

                    obj = _pj.loads(json_str)
                    return _json_to_yaml(obj, indent=0)
                except Exception:
                    return json_str[:200]

            def _json_to_yaml(obj, indent=0) -> str:
                """将 JSON 对象转为简洁的 YAML 风格文本（仅展示叶子节点的关键配置）"""
                lines = []
                prefix = "  " * indent
                if isinstance(obj, dict):
                    for k, v in obj.items():
                        if isinstance(v, (dict, list)):
                            lines.append(f"{prefix}{k}:")
                            lines.append(_json_to_yaml(v, indent + 1))
                        else:
                            lines.append(f"{prefix}{k}: {v}")
                elif isinstance(obj, list):
                    for item in obj:
                        if isinstance(item, dict):
                            lines.append(f"{prefix}-")
                            lines.append(_json_to_yaml(item, indent + 1))
                        else:
                            lines.append(f"{prefix}- {item}")
                else:
                    lines.append(f"{prefix}{obj}")
                return "\n".join(lines)

            def _before_snippet_for_issue(issue: str) -> str:
                """根据 issue 类型生成有意义的 before 配置片段"""
                if "资源限制" in issue or "未设置资源限制" in issue:
                    return "resources: {}  # 未设置限制"
                if "资源请求" in issue or "未设置资源请求" in issue:
                    return "resources: {}  # 未设置请求"
                if "存活探针" in issue:
                    return "livenessProbe: null  # 未配置"
                if "就绪探针" in issue:
                    return "readinessProbe: null  # 未配置"
                if "latest" in issue:
                    return "image: xxx:latest  # 使用了 latest 标签"
                if "root" in issue:
                    return "securityContext: {}  # 未限制运行用户"
                if "单副本" in issue or "单点" in issue:
                    return "replicas: 1  # 单副本"
                return "# (当前配置存在问题)"

            def _after_snippet_for_issue(issue: str) -> str:
                """根据 issue 类型生成有意义的 after 配置片段"""
                if "资源限制" in issue or "未设置资源限制" in issue:
                    return "resources:\n  limits:\n    cpu: 500m\n    memory: 256Mi\n  requests:\n    cpu: 100m\n    memory: 128Mi"
                if "资源请求" in issue or "未设置资源请求" in issue:
                    return "resources:\n  requests:\n    cpu: 100m\n    memory: 128Mi"
                if "存活探针" in issue:
                    return "livenessProbe:\n  httpGet:\n    path: /healthz\n    port: 8080\n  initialDelaySeconds: 30\n  periodSeconds: 10"
                if "就绪探针" in issue:
                    return "readinessProbe:\n  httpGet:\n    path: /ready\n    port: 8080\n  initialDelaySeconds: 5\n  periodSeconds: 5"
                if "latest" in issue:
                    return "image: xxx:1.25.3  # 使用明确版本标签"
                if "root" in issue:
                    return "securityContext:\n  runAsNonRoot: true\n  runAsUser: 1000"
                if "单副本" in issue or "单点" in issue:
                    return "replicas: 3  # 多副本高可用"
                return "# (建议修复)"

            def _build_diff_pair(summary_text: str, before_val: str, after_val: str, fix_command: str):
                """构建一对 before/after 文本"""
                if before_val or after_val:
                    return (
                        f"# {summary_text}\n{before_val or '# (当前配置)'}",
                        f"# {summary_text}\n{after_val or '# (建议配置)'}",
                    )
                # 根据 issue 类型生成有意义的 before/after 片段
                before_snippet = _before_snippet_for_issue(summary_text)
                after_snippet = _after_snippet_for_issue(summary_text)
                return (
                    f"# {summary_text}\n{before_snippet}",
                    f"# {summary_text}\n{after_snippet}",
                )

            diff_items = []

            if group_by == "target":
                raw_items.sort(key=lambda x: (x.get("namespace", ""), x.get("target_name", "")))
                for key, group in _groupby(raw_items, key=lambda x: (x.get("namespace", ""), x.get("target_name", ""), x.get("target_type", ""))):
                    group_list = list(group)
                    ns, name, ttype = key
                    before_parts = []
                    after_parts = []
                    summaries = []
                    worst_severity = "info"
                    for it in group_list:
                        summary_text = it.get("summary", "")
                        before_val = it.get("before", "").strip()
                        after_val = it.get("after", "").strip()
                        fix_cmd = it.get("fix_command", "")
                        b_text, a_text = _build_diff_pair(summary_text, before_val, after_val, fix_cmd)
                        before_parts.append(b_text)
                        after_parts.append(a_text)
                        summaries.append(summary_text)
                        if _severity_order.get(it.get("severity"), 9) < _severity_order.get(worst_severity, 9):
                            worst_severity = it.get("severity", "info")
                    diff_items.append(
                        {
                            "workload_name": name,
                            "workload_type": ttype,
                            "namespace": ns,
                            "severity": worst_severity,
                            "summary": " | ".join(summaries),
                            "before_yaml": "\n\n".join(before_parts),
                            "after_yaml": "\n\n".join(after_parts),
                        }
                    )

            elif group_by == "scope":
                from apps.opspilot.metis.llm.chain.repair_report_identity import count_distinct_repair_targets

                raw_items.sort(key=lambda x: (x.get("namespace", ""), x.get("target_name", "")))
                for namespace, group in _groupby(raw_items, key=lambda x: x.get("namespace", "")):
                    group_list = list(group)
                    before_parts = []
                    after_parts = []
                    categories = set()
                    worst_severity = "info"
                    for it in group_list:
                        label = f"# {it.get('target_name', '')} ({it.get('target_type', '')})".rstrip(" ()")
                        summary_text = it.get("summary", "")
                        before_val = it.get("before", "").strip()
                        after_val = it.get("after", "").strip()
                        before_parts.append(f"{label}\n{before_val or _before_snippet_for_issue(summary_text)}")
                        after_parts.append(f"{label}\n{after_val or _after_snippet_for_issue(summary_text)}")
                        categories.add(it.get("category", "") or summary_text)
                        if _severity_order.get(it.get("severity"), 9) < _severity_order.get(worst_severity, 9):
                            worst_severity = it.get("severity", "info")
                    target_count = count_distinct_repair_targets(group_list)
                    display_namespace = namespace or "未指定空间"
                    diff_items.append(
                        {
                            "workload_name": f"{display_namespace}（{target_count} 个目标）",
                            "workload_type": "Scope",
                            "namespace": namespace or "-",
                            "severity": worst_severity,
                            "summary": f"共 {len(group_list)} 项修复：{' | '.join(sorted(categories))}",
                            "before_yaml": "\n\n".join(before_parts),
                            "after_yaml": "\n\n".join(after_parts),
                        }
                    )

            elif group_by == "severity":
                from apps.opspilot.metis.llm.chain.repair_report_identity import count_distinct_repair_targets

                severity_labels = {"critical": "严重", "high": "高危", "warning": "中危", "info": "低危"}
                raw_items.sort(key=lambda x: (_severity_order.get(x.get("severity"), 9), x.get("namespace", ""), x.get("target_name", "")))
                for severity, group in _groupby(raw_items, key=lambda x: x.get("severity", "info")):
                    group_list = list(group)
                    before_parts = []
                    after_parts = []
                    categories = set()
                    for it in group_list:
                        label = f"# {it.get('namespace', '')}/{it.get('target_name', '')}".replace("#/", "# ")
                        summary_text = it.get("summary", "")
                        before_val = it.get("before", "").strip()
                        after_val = it.get("after", "").strip()
                        before_parts.append(f"{label}\n{before_val or _before_snippet_for_issue(summary_text)}")
                        after_parts.append(f"{label}\n{after_val or _after_snippet_for_issue(summary_text)}")
                        categories.add(it.get("category", "") or summary_text)
                    target_count = count_distinct_repair_targets(group_list)
                    diff_items.append(
                        {
                            "workload_name": f"{severity_labels.get(severity, severity)}（{target_count} 个目标）",
                            "workload_type": "Severity",
                            "namespace": "-",
                            "severity": severity,
                            "summary": f"共 {len(group_list)} 项修复：{' | '.join(sorted(categories))}",
                            "before_yaml": "\n\n".join(before_parts),
                            "after_yaml": "\n\n".join(after_parts),
                        }
                    )

            elif group_by == "category":
                raw_items.sort(key=lambda x: (_severity_order.get(x.get("severity"), 9), x.get("category", "")))
                for key, group in _groupby(raw_items, key=lambda x: (x.get("category", ""), x.get("severity", "info"))):
                    group_list = list(group)
                    category, severity = key
                    before_parts = []
                    after_parts = []
                    target_names = []
                    for it in group_list:
                        label = f"# {it.get('namespace', '')}/{it.get('target_name', '')}".rstrip("/")
                        if it.get("target_type"):
                            label += f" ({it['target_type']})"
                        before_val = it.get("before", "").strip()
                        after_val = it.get("after", "").strip()
                        summary_text = it.get("summary", "")
                        if before_val or after_val:
                            before_parts.append(f"{label}\n{before_val or '# (当前配置)'}")
                            after_parts.append(f"{label}\n{after_val or '# (建议配置)'}")
                        else:
                            before_parts.append(f"{label}\n{_before_snippet_for_issue(summary_text)}")
                            after_parts.append(f"{label}\n{_after_snippet_for_issue(summary_text)}")
                        target_names.append(it.get("target_name", ""))
                    diff_items.append(
                        {
                            "workload_name": ", ".join(target_names),
                            "workload_type": "Multiple",
                            "namespace": "-",
                            "severity": severity,
                            "summary": f"{category}（{len(group_list)} 个目标）" if category else f"修复项（{len(group_list)} 个目标）",
                            "before_yaml": "\n\n".join(before_parts),
                            "after_yaml": "\n\n".join(after_parts),
                        }
                    )

            else:
                before_parts = []
                after_parts = []
                categories = set()
                worst_severity = "info"
                raw_items.sort(key=lambda x: (x.get("namespace", ""), x.get("target_name", ""), _severity_order.get(x.get("severity"), 9)))
                for it in raw_items:
                    label = f"# {it.get('namespace', '')}/{it.get('target_name', '')} - {it.get('summary', '')}".replace("/ - ", " - ").replace(
                        "/- ", "- "
                    )
                    before_val = it.get("before", "").strip()
                    after_val = it.get("after", "").strip()
                    summary_text = it.get("summary", "")
                    if before_val or after_val:
                        before_parts.append(f"{label}\n{before_val or '# (当前配置)'}")
                        after_parts.append(f"{label}\n{after_val or '# (建议配置)'}")
                    else:
                        before_parts.append(f"{label}\n{_before_snippet_for_issue(summary_text)}")
                        after_parts.append(f"{label}\n{_after_snippet_for_issue(summary_text)}")
                    categories.add(it.get("category", "") or summary_text)
                    if _severity_order.get(it.get("severity"), 9) < _severity_order.get(worst_severity, 9):
                        worst_severity = it.get("severity", "info")
                from apps.opspilot.metis.llm.chain.repair_report_identity import count_distinct_repair_targets

                target_count = count_distinct_repair_targets(raw_items)
                diff_items.append(
                    {
                        "workload_name": f"全部（{target_count} 个目标）",
                        "workload_type": "All",
                        "namespace": "-",
                        "severity": worst_severity,
                        "summary": f"共 {len(raw_items)} 项修复：{' | '.join(sorted(categories))}",
                        "before_yaml": "\n\n".join(before_parts),
                        "after_yaml": "\n\n".join(after_parts),
                    }
                )

            def _get_patch_json_for_issue(issue: str) -> str:
                """根据 issue 类型返回紧凑的 patch JSON（多行格式，便于阅读）"""
                if "资源限制" in issue or "未设置资源限制" in issue:
                    return (
                        "{\n"
                        '  "spec":{"template":{"spec":{"containers":[{\n'
                        '    "name":"$dep",\n'
                        '    "resources":{"limits":{"cpu":"500m","memory":"256Mi"},\n'
                        '               "requests":{"cpu":"100m","memory":"128Mi"}}\n'
                        "  }]}}}\n"
                        "}"
                    )
                if "资源请求" in issue or "未设置资源请求" in issue:
                    return (
                        "{\n"
                        '  "spec":{"template":{"spec":{"containers":[{\n'
                        '    "name":"$dep",\n'
                        '    "resources":{"requests":{"cpu":"100m","memory":"128Mi"}}\n'
                        "  }]}}}\n"
                        "}"
                    )
                if "存活探针" in issue:
                    return (
                        "{\n"
                        '  "spec":{"template":{"spec":{"containers":[{\n'
                        '    "name":"$dep",\n'
                        '    "livenessProbe":{"httpGet":{"path":"/healthz","port":8080},\n'
                        '      "initialDelaySeconds":30,"periodSeconds":10}\n'
                        "  }]}}}\n"
                        "}"
                    )
                if "就绪探针" in issue:
                    return (
                        "{\n"
                        '  "spec":{"template":{"spec":{"containers":[{\n'
                        '    "name":"$dep",\n'
                        '    "readinessProbe":{"httpGet":{"path":"/ready","port":8080},\n'
                        '      "initialDelaySeconds":5,"periodSeconds":5}\n'
                        "  }]}}}\n"
                        "}"
                    )
                if "root" in issue or "安全" in issue:
                    return "{\n" '  "spec":{"template":{"spec":{\n' '    "securityContext":{"runAsNonRoot":true,"runAsUser":1000}\n' "  }}}\n" "}"
                return "{}"

            # 收集修复命令（按问题类型分组生成批量命令，避免 LLM 输出 token 超限）
            commands_by_issue: dict = {}  # issue_summary -> [(name, ns, cmd)]
            for it in raw_items:
                fix_cmd = it.get("fix_command", "")
                if not fix_cmd:
                    continue
                summary = it.get("summary", "")
                name = it.get("target_name", "")
                ns = it.get("namespace", "")
                commands_by_issue.setdefault(summary, []).append((name, ns, fix_cmd))

            commands_text = ""
            if commands_by_issue:
                commands_text_parts = []
                for issue_summary, cmd_list in commands_by_issue.items():
                    if len(cmd_list) == 1:
                        name, ns, cmd = cmd_list[0]
                        commands_text_parts.append(f"**{issue_summary}** ({ns}/{name})\n```bash\n{cmd}\n```")
                    else:
                        # 批量格式：如果命令模式相同（只是名字不同），用 for 循环
                        namespaces = {ns for _, ns, _ in cmd_list}
                        names = [name for name, _, _ in cmd_list]
                        if len(namespaces) == 1:
                            ns = namespaces.pop()
                            # 检查是否可用 scale 命令（简短）
                            sample_cmd = cmd_list[0][2]
                            if "kubectl scale" in sample_cmd:
                                commands_text_parts.append(
                                    f"**{issue_summary}** ({len(cmd_list)} 个工作负载)\n"
                                    f"```bash\nfor dep in {' '.join(names)}; do\n"
                                    f"  kubectl scale deployment $dep -n {ns} --replicas=3\n"
                                    f"done\n```"
                                )
                            elif "kubectl set image" in sample_cmd or "手动更新" in sample_cmd:
                                commands_text_parts.append(
                                    f"**{issue_summary}** ({len(cmd_list)} 个工作负载)\n"
                                    f"```bash\n# 请为以下工作负载更新镜像标签：\n"
                                    f"# {', '.join(names)}\n"
                                    f"# 示例：kubectl set image deployment/<name> -n {ns} <container>=<image>:<tag>\n```"
                                )
                            else:
                                # 用 PATCH 变量 + for 循环，避免超长单行
                                patch_json = _get_patch_json_for_issue(issue_summary)
                                commands_text_parts.append(
                                    f"**{issue_summary}** ({len(cmd_list)} 个工作负载)\n"
                                    f"```bash\n"
                                    f"PATCH='{patch_json}'\n\n"
                                    f"for dep in {' '.join(names)}; do\n"
                                    f"  kubectl patch deployment $dep -n {ns} \\\n"
                                    f'    --type=strategic -p "$PATCH"\n'
                                    f"done\n```"
                                )
                        else:
                            # 多个 namespace，用 PATCH 变量 + 逐条列出
                            patch_json = _get_patch_json_for_issue(issue_summary)
                            cmds_short = [f'kubectl patch deployment {n} -n {ns} \\\n  --type=strategic -p "$PATCH"' for n, ns, _ in cmd_list]
                            commands_text_parts.append(
                                f"**{issue_summary}** ({len(cmd_list)} 个工作负载)\n"
                                f"```bash\n"
                                f"PATCH='{patch_json}'\n\n" + "\n".join(cmds_short) + "\n```"
                            )
                commands_text = "\n\n".join(commands_text_parts)

            # dispatch 修复命令事件（直接渲染到前端，不经过 LLM 输出）
            if commands_text:
                try:
                    await adispatch_custom_event(
                        "repair_commands",
                        {
                            "commands_id": str(uuid.uuid4())[:8],
                            "commands_markdown": commands_text,
                        },
                        config=config,
                    )
                except Exception as e:
                    logger.warning(f"dispatch repair_commands failed: {e}")

            # 修复对比与 repair_commands / docx 同路 await 派发（避免后处理丢事件），
            # 但仍受 repair_diff_report capability 门禁约束：未声明能力时不推对比卡。
            emitted_diff_capability = None
            if diff_items:
                if not self._enable_repair_diff_report():
                    logger.warning(
                        "skip repair_diff_report: capability not enabled (items=%s)",
                        len(diff_items),
                    )
                else:
                    try:
                        from apps.opspilot.metis.llm.chain.report_renderers.k8s import render_repair_diff_report

                        diff_payload = render_repair_diff_report(
                            {
                                "title": title,
                                "cluster_name": context_name,
                                "items": diff_items,
                            },
                            {},
                        )
                        if diff_payload:
                            stable_report_id = self._stable_report_id("repair_diff_report", config)
                            if stable_report_id:
                                diff_payload["report_id"] = stable_report_id
                            await adispatch_custom_event("repair_diff_report", diff_payload, config=config)
                            emitted_diff_capability = "repair_diff_report"
                            logger.info(
                                "dispatched repair_diff_report report_id=%s items=%s",
                                diff_payload.get("report_id"),
                                len(diff_items),
                            )
                        else:
                            logger.warning(
                                "repair_diff_report renderer returned empty payload; items=%s",
                                len(diff_items),
                            )
                    except Exception as e:
                        logger.warning(f"dispatch repair_diff_report failed: {e}")

            # 生成 .docx 报告并 dispatch 下载事件
            try:
                from apps.opspilot.metis.llm.tools.kubernetes.report_generator import generate_k8s_report_docx
                from apps.opspilot.services.generated_file_delivery_service import build_generated_file_download_event

                report_data_for_docx = {
                    "cluster_name": context_name,
                    "raw_items": raw_items,
                }
                # DOCX 是双 capability 修复闭环的正式产物，不能因机器负载或
                # 报告条目较多超过固定 5 秒就静默丢弃。生成过程不依赖外部
                # 服务，放在线程中等待完成即可，且不会阻塞事件循环。
                docx_bytes = await asyncio.to_thread(generate_k8s_report_docx, report_data_for_docx)
                filename = f"K8S配置检查报告_{context_name}_{datetime.now().strftime('%Y%m%d')}.docx"
                download_event = build_generated_file_download_event(
                    filename=filename,
                    content_bytes=docx_bytes,
                    mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
                await adispatch_custom_event("report_file_download", download_event, config=config)
            except Exception as e:
                logger.warning(f"generate docx report failed: {e}")

            result_parts = [f"已生成修复对比报告，共 {len(raw_items)} 项修复。{_coverage_note}"]
            if commands_text:
                result_parts.append("\n\n修复命令已直接展示给用户（通过界面卡片），你不需要再重复输出命令。" "\n只需简短告知用户：修复命令已在上方展示，请根据实际情况调整后执行。")
            else:
                result_parts.append("\n\n修复建议已在对比报告中展示。")

            payload = {
                "message": "".join(result_parts),
                "title": title,
                "cluster_name": context_name,
                "items": diff_items,
            }
            if emitted_diff_capability:
                payload["_report_emitted_capability"] = emitted_diff_capability
            return json.dumps(payload, ensure_ascii=False)

        bulk_repair_tool = StructuredTool.from_function(
            coroutine=_generate_repair_report,
            name="generate_repair_report",
            description=(
                "生成修复对比报告（通用工具，适用于任何领域）。\n\n"
                "【核心原则】报告只包含用户问的内容！\n"
                "- 用户问某个特定工作负载 → target_names=['工作负载名'] 必填\n"
                "- 用户问全部 → target_names 留空\n\n"
                "【调用规则】\n"
                "- items 可以留空，工具会自动从分析缓存生成，然后用 target_names 过滤\n"
                "- target_names 是范围过滤器，自动生成的内容会被过滤到只含这些目标\n"
                "- expected_target_count 填有问题的目标数量\n\n"
                "【如需自定义 items】\n"
                "- ⚠️ 只能调用一次！所有目标的所有问题放在同一个 items 数组中\n"
                "- fix_command：必填（如 kubectl patch deploy/x -n ns -p '{...}'）\n\n"
                "group_by: target=按目标聚合 / category=按类别聚合 / all=全部合一"
            ),
            args_schema=BulkRepairInput,
        )
        return bulk_repair_tool

    # ========== 使用 DeepAgent 实现 ==========
    #
    # 统一引擎入口：所有 agent 图（ReAct / Plan-Execute / ChatBot）均通过
    # build_deepagent_nodes 委托给 deepagents 的 create_deep_agent。
    # deepagents 原生提供规划（TodoListMiddleware）、虚拟文件系统、子代理、
    # 上下文压缩（SummarizationMiddleware）、Anthropic prompt 缓存、以及
    # 技能（SkillsMiddleware，SKILL.md 渐进式披露）能力。
    #
    # 在 deepagents 之上，本方法真实接入 BK-Lite 的四项能力：
    #   - tools / MCP：复用 setup() 已加载的 self.all_tools / self.tools
    #   - knowledge base：knowledge_retrieve 工具（agent 自主检索，见 _build_knowledge_retrieve_tool）
    #   - skills：把 SkillPackage 物化为 SKILL.md 写入 MinIO 对象存储 backend
    #   - approval：approval_config -> deepagents 原生 interrupt_on（HITL）
    #
    # 手写 ReAct 循环（build_react_nodes）暂时保留以兼容存量单测，但图层不再使用。

    # deepagents 内置工具名（规划/文件系统/子代理），用于 AG-UI 事件过滤与审批排除。
    DEEPAGENT_BUILTIN_TOOL_NAMES = frozenset(
        {
            "write_todos",
            "write_file",
            "read_file",
            "ls",
            "edit_file",
            "glob_search",
            "grep_search",
            "task",
        }
    )

    def _collect_deepagent_tools(self, graph_request) -> list:
        """汇总传给 deepagent 的业务工具：langchain + MCP（+ 知识库检索工具）。"""
        tools = list(self.all_tools or self.tools or [])
        extra = getattr(graph_request, "extra_config", None) or {}
        can_ask = allows_user_questions(extra)
        if not can_ask:
            tools = [tool for tool in tools if getattr(tool, "name", "") != "request_user_choice"]
        kb_tool = self._build_knowledge_retrieve_tool(graph_request)
        if kb_tool is not None:
            tools.append(kb_tool)

        # 澄清卡只在本轮已有业务工具时注入；空目录寒暄走轻量直答。
        # K8s 修复报告仍由后端状态机派发，不向模型暴露。
        if can_ask and self._catalog_has_business_tools(tools) and not any(getattr(tool, "name", "") == "request_user_choice" for tool in tools):
            tools.append(self._build_choice_tool())
        return tools

    @staticmethod
    def _match_repair_group_reply(group_by: str) -> str | None:
        """用户回复能对上展示方式时返回维度，对不上返回 None。"""
        value = str(group_by or "").strip().lower()
        if not value:
            return None
        if value in {"category", "target", "scope", "severity", "all"}:
            return value
        if value == "namespace" or "空间" in value or "namespace" in value or "schema" in value:
            return "scope"
        if "等级" in value or "severity" in value or "高危" in value or "风险" in value:
            return "severity"
        if "工作负载" in value or "目标" in value or "target" in value:
            return "target"
        if "类别" in value or "问题" in value or "category" in value:
            return "category"
        if "全部" in value or "一次性" in value or "直接展示" in value or "single" in value:
            return "all"
        return None

    async def _emit_k8s_repair_report(self, analysis: dict, group_by: str, config: RunnableConfig, output_messages: list | None) -> None:
        deployments = analysis.get("deployments") or analysis.get("_deployments_full") or []
        analysis_cache = {
            "deployments": deployments if isinstance(deployments, list) else [],
            "cluster_name": analysis.get("cluster_name") or "Kubernetes",
        }
        repair_tool = self._build_bulk_repair_tool(analysis_cache)
        repair_result = await repair_tool.ainvoke(
            {
                "title": "K8S 配置修复对比",
                "context_name": analysis_cache["cluster_name"],
                "items": [],
                "target_names": [],
                "expected_target_count": int(analysis.get("problematic") or 0),
                "group_by": group_by,
            },
            config=config,
        )
        if output_messages is not None:
            output_messages.append(
                ToolMessage(
                    name="generate_repair_report",
                    tool_call_id=f"deterministic-repair-{uuid.uuid4().hex[:8]}",
                    content=str(repair_result or ""),
                )
            )
        try:
            parsed_repair = json.loads(repair_result) if isinstance(repair_result, str) else repair_result
        except (json.JSONDecodeError, TypeError):
            parsed_repair = None
        if isinstance(parsed_repair, dict) and parsed_repair.get("items") and parsed_repair.get("_report_emitted_capability") != "repair_diff_report":
            await self._aemit_report_event("repair_diff_report", parsed_repair, config=config)

    async def _run_pending_k8s_repair_workflow(
        self,
        messages: list,
        config: RunnableConfig,
        *,
        output_messages: list | None = None,
    ) -> bool:
        """分析后终止并询问展示方式；下一轮命中标记时直接出修复对比。"""
        if not (self._enable_config_analysis_report() and self._enable_repair_diff_report()):
            return False

        configurable = (config or {}).get("configurable", {}) if isinstance(config, dict) else {}
        if not isinstance(configurable, dict):
            configurable = {}
        graph_request = configurable.get("graph_request")
        extra = getattr(graph_request, "extra_config", None) if graph_request is not None else None
        can_ask = allows_user_questions(extra)
        pending = extra.get("pending_question") if isinstance(extra, dict) else None
        if can_ask and isinstance(pending, dict) and pending.get("kind") == KIND_K8S_REPAIR_MODE:
            user_message = str(getattr(graph_request, "user_message", "") or getattr(graph_request, "graph_user_message", "") or "")
            group_by = self._match_repair_group_reply(user_message)
            if not group_by:
                extra.pop("pending_question", None)
                return False
            analysis = pending.get("k8s_analysis") if isinstance(pending.get("k8s_analysis"), dict) else {}
            await self._emit_k8s_repair_report(analysis, group_by, config, output_messages)
            extra.pop("pending_question", None)
            return True

        analysis = find_pending_k8s_analysis_choice(messages)
        if not analysis:
            return False

        choice_args = build_repair_mode_choice_args(analysis)
        execution_id = str(configurable.get("execution_id") or "")
        deployments = analysis.get("_deployments_full") or take_k8s_analysis_details(execution_id) or []
        k8s_analysis = {
            "deployments": deployments if isinstance(deployments, list) else [],
            "cluster_name": analysis.get("cluster_name") or "Kubernetes",
            "problematic": int(analysis.get("problematic") or 0),
            "issues_detail": analysis.get("issues_detail"),
        }
        if not can_ask:
            await self._emit_k8s_repair_report(k8s_analysis, "all", config, output_messages)
            return True
        question_text, tool_message = finalize_user_choice(
            question=str(choice_args.get("question") or "请选择修复展示方式"),
            question_type=str(choice_args.get("question_type") or "single_select"),
            options=choice_args.get("options"),
            config=config,
            messages=messages,
            tool_call_id=f"deterministic-choice-{uuid.uuid4().hex[:8]}",
            kind=KIND_K8S_REPAIR_MODE,
            k8s_analysis=k8s_analysis,
        )
        if output_messages is not None:
            output_messages.append(tool_message)
            output_messages.append(AIMessage(content=question_text))
        return True

    @staticmethod
    def _is_unsupported_stream_usage_error(exc: BaseException) -> bool:
        text = str(exc).casefold()
        return "stream_options" in text or "include_usage" in text

    @staticmethod
    def _lightweight_chunk_text(chunk) -> str:
        piece = getattr(chunk, "content", None)
        if isinstance(piece, str):
            return piece
        if isinstance(piece, list):
            parts = []
            for block in piece:
                if isinstance(block, str):
                    parts.append(block)
                elif isinstance(block, dict) and block.get("type") == "text":
                    parts.append(str(block.get("text") or ""))
            return "".join(parts)
        return ""

    @staticmethod
    def _merge_lightweight_stream_response(merged: AIMessage | None, content_parts: list[str]) -> AIMessage:
        if merged is None:
            return AIMessage(content="".join(content_parts))
        if str(merged.content or "").strip() or not content_parts:
            return merged
        return AIMessage(
            content="".join(content_parts),
            additional_kwargs=getattr(merged, "additional_kwargs", {}) or {},
            response_metadata=getattr(merged, "response_metadata", {}) or {},
            usage_metadata=getattr(merged, "usage_metadata", None),
        )

    async def _astream_lightweight_reply(self, astream, light_messages, config) -> AIMessage:
        """流式直答：合并 chunk 以免终包 usage 被正文覆盖；优先带 include_usage。"""

        async def _consume(stream) -> tuple[AIMessage | None, list[str]]:
            content_parts: list[str] = []
            merged: AIMessage | None = None
            async for chunk in stream:
                text = self._lightweight_chunk_text(chunk)
                if text:
                    content_parts.append(text)
                if isinstance(chunk, AIMessageChunk):
                    merged = chunk if merged is None else merged + chunk
                elif isinstance(chunk, AIMessage) and not isinstance(merged, AIMessageChunk):
                    merged = chunk
            return merged, content_parts

        try:
            merged, content_parts = await _consume(astream(light_messages, config=config, stream_usage=True))
            return self._merge_lightweight_stream_response(merged, content_parts)
        except TypeError:
            merged, content_parts = await _consume(astream(light_messages, config=config))
            return self._merge_lightweight_stream_response(merged, content_parts)
        except Exception as exc:
            if not self._is_unsupported_stream_usage_error(exc):
                raise
            merged, content_parts = await _consume(astream(light_messages, config=config))
            return self._merge_lightweight_stream_response(merged, content_parts)

    async def _invoke_lightweight_direct_reply(
        self,
        *,
        llm,
        light_system: str,
        original_messages: list,
        config: dict,
        token_usage_accumulator,
        sandbox_dir: Optional[str] = None,
        log_reason: str = "",
    ) -> dict:
        from apps.opspilot.metis.llm.common.llm_error_diagnostics import (
            LLM_ERROR_UNREACHABLE,
            append_exception_content,
            classify_llm_error,
            format_llm_empty_response_log,
            format_llm_failure_log,
            localized_llm_user_message,
            provider_llm_failure,
            summarize_llm_endpoint,
        )

        graph_request = (config or {}).get("configurable", {}).get("graph_request")
        endpoint = summarize_llm_endpoint(graph_request)
        logger.info(
            "DeepAgent 轻量直答: %s system_prompt_len=%s model=%s api_base=%s",
            log_reason or "direct",
            len(light_system),
            endpoint.get("model") or "-",
            endpoint.get("api_base") or "-",
        )
        reply_started = monotonic_ms()
        try:
            # Qwen 等网关要求：仅允许一条 system，且必须在 messages[0]。
            # 图前置节点已写入 SystemMessage，再前置 light_system 会变成
            # [system, system, user...]，触发 400 "System message must be at the beginning."
            light_messages = normalize_messages_for_llm([SystemMessage(content=light_system), *list(original_messages or [])])
            light_messages = await self._prepare_messages_for_llm(light_messages, graph_request)
            response: AIMessage | None = None
            # 规划器用 isolated 客户端 + callbacks=[]，避免被 graph.astream_events 跟踪。
            # 轻量直答若带着父 config 做 astream，思考模型会在节点返回后让父流空转
            # 1–3 分钟（opspilot.log thread 1789981753551：直答 2.7s，agui_run 116s）。
            reply_llm = llm
            if graph_request is not None:
                reply_llm = self.get_llm_client(graph_request, isolated=True)
            invoke_config = dict(config or {})
            invoke_config["callbacks"] = []
            astream = getattr(reply_llm, "astream", None)
            if callable(astream):
                response = await self._astream_lightweight_reply(astream, light_messages, invoke_config)
            else:
                response = await reply_llm.ainvoke(light_messages, config=invoke_config)
                if not isinstance(response, AIMessage):
                    response = AIMessage(content=str(getattr(response, "content", "") or ""))
            if not str(getattr(response, "content", "") or "").strip():
                logger.warning(
                    format_llm_empty_response_log(
                        stage="lightweight_direct_reply",
                        endpoint=endpoint,
                        extra=f"reason={log_reason or 'direct'}",
                    )
                )
            if isinstance(token_usage_accumulator, TokenUsageAccumulator):
                token_usage_accumulator.middleware_tracking = True
                token_usage_accumulator.add(None, response, visible_tools=[])
            return {"messages": [response]}
        except Exception as exc:
            classification = classify_llm_error(exc)
            if classification["code"] == LLM_ERROR_UNREACHABLE or provider_llm_failure(exc):
                logger.warning(
                    format_llm_failure_log(
                        stage="lightweight_direct_reply",
                        classification=classification,
                        endpoint=endpoint,
                    )
                )
                return {
                    "messages": [
                        AIMessage(
                            content=append_exception_content(
                                localized_llm_user_message(
                                    classification,
                                    getattr(graph_request, "locale", None),
                                ),
                                exc,
                            )
                        )
                    ]
                }
            logger.exception(
                format_llm_failure_log(
                    stage="lightweight_direct_reply",
                    classification=classification,
                    endpoint=endpoint,
                )
            )
            raise
        finally:
            log_stage_timing(
                "lightweight_reply",
                elapsed_ms(reply_started),
                thread_id=getattr(graph_request, "thread_id", None),
            )
            if sandbox_dir:
                await self._publish_ppt_master_export(graph_request, None, config)
                self._cleanup_sandbox(sandbox_dir)

    async def build_deepagent_nodes(  # noqa: C901
        self,
        graph_builder: StateGraph,
        composite_node_name: str = "deep_agent",
        additional_system_prompt: Optional[str] = None,
        next_node: str = END,
        tools_node: Optional[ToolNode] = None,
    ) -> str:
        """构建统一 DeepAgent 节点（所有 agent 图的执行引擎）。

        Args:
            graph_builder: StateGraph实例
            composite_node_name: 组合节点名称前缀
            additional_system_prompt: 附加系统提示词
            next_node: 下一个节点名称
            tools_node: 兼容签名（deepagent 自管工具，忽略）

        Returns:
            DeepAgent包装节点名称
        """
        deep_wrapper_name = f"{composite_node_name}_wrapper"

        async def deep_wrapper_node(state: Dict[str, Any], config: RunnableConfig) -> Dict[str, Any]:
            """DeepAgent 包装节点 - 返回完整消息列表以支持实时 SSE 流式输出"""
            # 惰性导入：避免 apps.opspilot.metis.llm.agent.__init__ → deep_agent → node 循环依赖
            from apps.opspilot.metis.llm.agent.tool_execution_planner import (
                DECLARED_CMDB_MODEL_KEY,
                GENERATE_ATTACHMENT_FILE_TOOL_NAME,
                MISSING_PARAMS_CHOICE_HINT,
                PLANNER_LLM_MAX_RETRIES,
                PLANNER_LLM_TIMEOUT_SECONDS,
                USE_SKILLS_TOOL_NAME,
                CompletedExecutionStep,
                ToolExecutionPlan,
                ToolExecutionPlanner,
                ToolExecutionStep,
                ToolPlanningError,
                attachment_step_produced_file,
                collect_generated_attachment_filenames,
                drop_alternative_inventory_followups,
                drop_k8s_followup_steps_after_unresolved_target,
                extract_declared_cmdb_model,
                extract_llm_upstream_request_id,
                is_context_size_error,
                is_llm_upstream_error,
                is_missing_tool_params_failure,
                is_non_replanable_tool_failure,
                is_substitute_plan_message,
                is_tool_result_failure,
                is_undelivered_slice,
                llm_upstream_user_message,
                merge_replanned_pending_steps,
                requested_attachment_file_type,
                requests_target_command,
                scope_target_job_plan,
                step_has_unasked_missing_params,
                target_job_tools,
                tool_graph_failure_plain_text,
                tool_graph_failure_user_prompt,
            )
            from apps.opspilot.metis.llm.common.llm_error_diagnostics import append_exception_content, exception_content, provider_llm_failure

            def _llm_upstream_failure_result(exc: BaseException, *, failed_stage: str) -> Dict[str, Any]:
                logger.error(
                    "event=deepagent_llm_upstream_failed failed_stage=%s error_type=%s request_id=%s",
                    failed_stage,
                    type(exc).__name__,
                    extract_llm_upstream_request_id(exc) or "-",
                    exc_info=safe_exception_info(exc),
                )
                return {"messages": [AIMessage(content=llm_upstream_user_message(exc))]}

            from apps.opspilot.metis.llm.tools.kubernetes.data_collection import k8s_target_lookup_exhausted_from_messages

            graph_request = config["configurable"]["graph_request"]
            request_extra = getattr(graph_request, "extra_config", None) or {}
            unattended = isinstance(request_extra, dict) and request_extra.get("unattended") is True
            can_ask = allows_user_questions(request_extra)
            one_way_reply = isinstance(request_extra, dict) and request_extra.get("reply_channel") == "WECOM_BOT"
            auto_instruction = (
                ("\n\n【无人值守】本次没有用户在线回答问题。不要提问或请求确认；" "利用已知上下文和可用工具尽力完成目标，合理选择只读查询范围并说明假设。" "无法确定必要目标或缺少权限时，完成其余可行步骤并明确说明未完成原因；不得虚构数据或批准操作。")
                if not can_ask
                else ""
            )
            missing_params_thread_id = getattr(graph_request, "thread_id", None)

            # 创建系统提示
            final_system_prompt = TemplateLoader.render_template(
                "prompts/graph/deepagent_system_message",
                {"user_system_message": graph_request.system_message_prompt, "additional_system_prompt": additional_system_prompt or ""},
            )
            final_system_prompt += auto_instruction

            llm = self.get_llm_client(graph_request)
            enable_nested_token_streaming(llm)
            nested_callbacks = nested_agent_callbacks(config)
            if request_extra.get("target_choice_hint"):
                return {"messages": [AIMessage(content=request_extra["target_choice_hint"])]}
            if request_extra.get("stale_choice"):
                return {"messages": [AIMessage(content="这次选择无效。请刷新会话并回答最新的卡片。如果卡片已过期，请重新发起请求。")]}
            pending_question = request_extra.get("pending_question") or {}
            if pending_question.get("target_selection_cancelled"):
                return {"messages": [AIMessage(content="已取消选择作业目标，没有提交作业。")]}
            if pending_question.get("request_other_job_target"):
                scope = {**config["configurable"], "user_requests": pending_question.get("user_requests") or []}
                text, question = finalize_user_choice(
                    question="请输入本次作业目标主机的名称或 IP。",
                    question_type="text",
                    options=None,
                    config={**config, "configurable": scope},
                    messages=[],
                    tool_call_id="",
                    other_job_target=True,
                )
                return {"messages": [AIMessage(content=text, response_metadata=question.artifact or {})]}
            selected_target = pending_question.get("selected_job_target")
            selected_target_notice = ""
            if selected_target and pending_question.get("job_target_choice") and request_extra.get("selected_choice"):
                display = "、".join(target_display_label(target) for target in selected_job_targets(selected_target))
                selected_target_notice = f"已选中作业目标 {display}。本轮没有新的执行回执，尚未核实目标状态。"
            if selected_target:
                final_system_prompt += f"\n本次作业已选目标为 {selected_job_target_label(selected_target)}。工具调用沿用该来源和全部已选主键。"
            tools = None
            input_call = None
            if can_ask and request_extra.get("selected_choice") and pending_question.get("tool_input_call_id"):
                from apps.opspilot.metis.llm.middleware.job_confirmation import saved_input_replay

                tools = self._collect_deepagent_tools(graph_request)
                try:
                    input_call = saved_input_replay(pending_question, request_extra.get("choice_option"), tools)
                except ValueError as exc:
                    return {"messages": [AIMessage(content=str(exc))]}
            if getattr(graph_request, "max_model_calls", 0) == 1:
                if selected_target_notice:
                    return {"messages": [AIMessage(content=selected_target_notice)]}
                if input_call:
                    return {"messages": [AIMessage(content="本轮未启用工具执行，卡片对应的操作未执行。")]}
                if pending_question.get("job_confirmation"):
                    return {"messages": [AIMessage(content="本轮未启用工具执行，待确认脚本未执行。")]}
                prepared = await self._prepare_messages_for_llm(
                    normalize_messages_for_llm([SystemMessage(content=final_system_prompt), *list(state.get("messages") or [])]),
                    graph_request,
                )
                with isolated_child_callback_context():
                    response = await llm.ainvoke(
                        prepared,
                        config={**config, "callbacks": nested_callbacks},
                    )
                return {"messages": [response]}
            if tools is None:
                tools = self._collect_deepagent_tools(graph_request)
            registered_tools = list(tools)
            original_messages = list(state.get("messages") or [])
            prior_attachment_filenames = collect_generated_attachment_filenames(original_messages)
            attachment_run_token = uuid.uuid4().hex
            collected_output_messages: List[BaseMessage] = []
            summary_ran = False
            # 渐进路径推迟沙箱物化：空计划寒暄不应为技能包付 DeepAgent/FS 税。
            backend, skill_sources, sandbox_dir = None, [], None
            interrupt_on = self._build_interrupt_on(graph_request, tools)
            if unattended and interrupt_on:
                approval = getattr(graph_request, "approval_config", None)
                if getattr(approval, "unattended_strategy", "skip") != "allow":
                    blocked = set(interrupt_on)
                    tools = [tool for tool in tools if getattr(tool, "name", "") not in blocked]
                    registered_tools = list(tools)
                    auto_instruction += "\n需要人工审批的工具在无人值守时不可执行；如任务需要它们，请说明未执行原因。"
                    final_system_prompt += "\n需要人工审批的工具在无人值守时不可执行；如任务需要它们，请说明未执行原因。"
                interrupt_on = None
            token_usage_accumulator = config["configurable"].get("token_usage_accumulator")
            from apps.opspilot.services.python_sandbox.attachments import ATTACHMENT_README

            python_sandbox = config["configurable"]["python_sandbox"]
            attachments = config["configurable"].get("sandbox_has_attachments", False)
            planning_question = str(getattr(graph_request, "user_message", "") or getattr(graph_request, "graph_user_message", "") or "").strip()
            if not planning_question:
                for message in reversed(original_messages):
                    if isinstance(message, HumanMessage):
                        planning_question = str(message.content or "").strip()
                        break
            matched_for_ppt = apply_ppt_continuation_packages(
                getattr(graph_request, "extra_config", None),
                planning_question,
                model=getattr(self, "_extra_config", None),
            )
            skill_packages = self._resolve_skill_packages(graph_request)
            has_skill_packages = bool(skill_packages)
            ppt_authoring = turn_uses_ppt(matched_for_ppt)

            from apps.opspilot.metis.llm.chain.job_report_delivery import (
                REPORT_TOOL,
                REPORT_TYPES,
                begin_job_report,
                bind_job_report_receipt,
                deliver_job_report,
                is_report_continuation,
                job_report_scope,
                restore_job_report,
                start_new_conversation_task,
            )
            from apps.opspilot.metis.llm.middleware.job_confirmation import JOB_TOOL

            JOB_TARGET_ACTION_NAMES = frozenset()
            JOB_TOOL_NAMES = frozenset({"openapi_http"})

            resumed_messages: list = []
            extra_config = getattr(graph_request, "extra_config", None) or {}
            raw_request = extra_config.get("choice_reply_text", getattr(graph_request, "user_message", ""))
            user_requests = (raw_request.strip(),) if isinstance(raw_request, str) and raw_request.strip() else ()
            if pending_question.get("job_confirmation") or extra_config.get("selected_choice"):
                user_requests = tuple(pending_question.get("user_requests") or ())
            elif pending_question.get("text_reply"):
                user_requests = (*pending_question.get("user_requests", ()), pending_question["text_reply"])
            if selected_target and pending_question.get("job_target_choice") and extra_config.get("selected_choice") and user_requests:
                # 点击目标只补全执行范围；规划器和当前步骤仍需解决用户提出的完整任务。
                planning_question = "\n".join((*user_requests, f"已选择作业目标 {selected_job_target_label(selected_target)}。"))
            elif extra_config.get("selected_choice") and user_requests and not pending_question.get("job_target_choice"):
                # 普通选择卡只补一个口径；续跑仍要回答用户原来的完整问题。
                choice_label = str(extra_config.get("choice_reply_text") or getattr(graph_request, "user_message", "") or "").strip()
                planning_question = "\n".join((*user_requests, f"已选择：{choice_label}") if choice_label else user_requests)
            if pending_question.get("job_target_choice") and pending_question.get("text_reply"):
                planning_question = "\n".join(user_requests)
            elif pending_question.get("text_reply") and user_requests and not pending_question.get("job_target_choice"):
                planning_question = "\n".join(user_requests)
            config = {
                **config,
                "configurable": {
                    key: value
                    for key, value in config["configurable"].items()
                    if key
                    not in {
                        "_opspilot_recover_reference",
                        "_opspilot_target_lookup_source",
                        "_opspilot_target_lookup_id",
                        "_opspilot_target_node_type",
                        "_opspilot_exact_target_search",
                    }
                },
            }
            replay = None
            revise_job = False
            job_report = None
            report_scope = job_report_scope(config)
            report_publisher = next((tool for tool in registered_tools if tool.name == REPORT_TOOL and tool.name not in (interrupt_on or {})), None)
            can_query_job_report = "openapi_http" not in (interrupt_on or {}) and any(tool.name == "openapi_http" for tool in registered_tools)

            async def _finish_job_report(task, *, receipt=None, first_step=1):
                activities = {
                    "analyzing_report": (first_step, "基于作业回执完成分析"),
                    "publishing_report": (first_step + 1, f"发布 {task.file_type.upper()} 报告"),
                }
                await publish_owned_custom_event(
                    config, "planned_execution_status", {"phase": "planned", "step_count": first_step + 1, "goal": task.request[:200]}
                )
                running = None

                async def end_step(reason=""):
                    if running is None:
                        return
                    await publish_owned_custom_event(
                        config,
                        "planned_execution_step",
                        {**running, "phase": "end", **({"status": "failed", "error": reason} if reason else {})},
                    )

                async def progress(activity):
                    nonlocal running
                    await end_step()
                    index, objective = activities[activity]
                    is_publication = activity == "publishing_report"
                    running = {
                        "step_index": index,
                        "total_steps": first_step + 1,
                        "objective": objective,
                        "tools": [REPORT_TOOL] if is_publication else [],
                    }
                    await publish_owned_custom_event(config, "planned_execution_step", {**running, "phase": "start"})
                    await publish_owned_custom_event(
                        config, "planned_execution_activity", {"step_index": index, "activity": activity, "task_id": task.task_id}
                    )

                report_model = None
                if task.draft is None:
                    report_request = graph_request.model_copy(
                        update={
                            "extra_config": {**extra_config, "show_think": False},
                            "max_output_tokens": min(graph_request.max_output_tokens or 2800, 2800),
                        }
                    )
                    report_model = self.get_llm_client(report_request, disable_stream=False, isolated=True, timeout=45, max_retries=0)
                outputs, answer, reason = await deliver_job_report(
                    scope=report_scope,
                    report=task,
                    config=config,
                    model=report_model,
                    publisher=report_publisher,
                    receipt=receipt,
                    allow_query=can_query_job_report,
                    progress=progress,
                )
                if outputs:
                    remember_planned_tool_steps(config, first_step + 1, outputs)
                await end_step(reason)
                self._set_planned_final_text(graph_request, answer)
                return [*outputs, AIMessage(content=answer)]

            if not pending_question and isinstance(raw_request, str) and raw_request.strip():
                if is_report_continuation(raw_request):
                    if (continuation := await restore_job_report(report_scope)) is not None and continuation.task_id is not None:
                        return {"messages": await _finish_job_report(continuation)}
                else:
                    await start_new_conversation_task(report_scope)

            if isinstance(pending_question, dict) and pending_question.get("job_confirmation"):
                from apps.opspilot.metis.llm.middleware.job_confirmation import (
                    ToolCallReplayMiddleware,
                    resolve_job_reply,
                    saved_http_arguments,
                    saved_job_arguments,
                )

                http_ready = any(getattr(tool, "name", "") == "openapi_http" for tool in registered_tools)
                job_ready = any(getattr(tool, "name", "") == JOB_TOOL for tool in registered_tools)
                if not can_ask or not (http_ready or job_ready):
                    return {"messages": [AIMessage(content="当前没有使用作业执行工具的权限。")]}
                marker = pending_question["job_confirmation"]
                arguments = saved_http_arguments(pending_question) if http_ready else None
                confirm_tool = "openapi_http" if arguments is not None else JOB_TOOL
                if arguments is None:
                    arguments = saved_job_arguments(pending_question)
                if arguments is None:
                    return {"messages": [AIMessage(content="无法恢复这张卡上的脚本和目标，请重新生成确认卡。")]}
                options = pending_question["options"]
                text = extra_config.get("choice_reply_text", "")
                if extra_config.get("choice_id"):
                    selected = next((opt for opt in options if opt["key"] == extra_config.get("choice_option")), None)
                    if marker["choice_id"] != extra_config["choice_id"] or not selected or selected["label"] != text.strip():
                        text = ""
                explicit_batch = bool(selected_target and selected_target.get("explicit_batch"))
                if explicit_batch and requests_job_target_revision(text):
                    decision = "change"
                else:
                    with isolated_child_callback_context():
                        decision = await resolve_job_reply(
                            text,
                            options,
                            arguments,
                            lambda: self.get_llm_client(graph_request, disable_stream=True, isolated=True),
                            allow_model_confirmation=not explicit_batch,
                        )
                recovery_only = pending_question.get("job_recovery_only") is True
                if recovery_only and decision != "confirm":
                    return {"messages": [AIMessage(content="这张卡仅能恢复此前确认的作业记录。")]}
                revise_job = decision == "change"
                if revise_job and user_requests and text.strip() and text.strip() != user_requests[-1]:
                    user_requests = (*user_requests, text.strip())
                reply = {"id": marker["id"], "decision": "unclear" if revise_job else decision}
                if recovery_only:
                    reply["recovery_only"] = True
                config = {**config, "configurable": {**config["configurable"], "job_confirmation_reply": reply}}
                allowed = {confirm_tool, "job_mgmt_search_targets", "job_mgmt_list_targets"} if revise_job else {confirm_tool}
                report_request = "\n".join(user_requests)
                report_type = requested_attachment_file_type(report_request)
                if decision == "confirm" and report_scope and report_type in REPORT_TYPES and not arguments.get("prepare_followup"):
                    job_report = await begin_job_report(report_scope, approval_id=marker["id"], request=report_request, file_type=report_type)
                tools = [tool for tool in registered_tools if tool.name in allowed]
                registered_tools = list(tools)
                if not revise_job:
                    replay = ToolCallReplayMiddleware(
                        confirm_tool,
                        arguments,
                        user_requests=user_requests,
                        user_timezone=extra_config.get("user_timezone"),
                        followup_state=marker.get("followup_state"),
                        recovery_only=recovery_only,
                        report_binding=(report_scope, job_report.execution_id) if job_report else None,
                    )
            elif input_call:
                from apps.opspilot.metis.llm.middleware.job_confirmation import ToolCallReplayMiddleware

                replay = ToolCallReplayMiddleware(input_call["name"], input_call["args"])
                tools = [tool for tool in registered_tools if tool.name == replay.tool_name]
                registered_tools = list(tools)
                config = {
                    **config,
                    "configurable": {
                        **config["configurable"],
                        "selected_choice": True,
                        "choice_option": extra_config["choice_option"],
                        "pending_question": pending_question,
                    },
                }
            config = {**config, "configurable": {**config["configurable"], "user_requests": user_requests}}
            original_task = user_requests[0] if user_requests else planning_question
            original_refs = explicit_job_target_refs(original_task)
            batch_requested = bool(original_refs) or mentions_explicit_job_target_batch(original_task)
            target_task = requests_target_command(original_task, explicit_targets=batch_requested) and not is_script_text_only_request(original_task)
            target_type = requested_job_target_type(original_task) if target_task else ""
            if target_type:
                config["configurable"]["_opspilot_target_node_type"] = target_type
            batch_job_guidance = ""
            other_job = re.search(r"脚本库|库脚本|文件分发|分发.{0,24}(?:文件|附件)", original_task)
            if (
                can_ask
                and not replay
                and not other_job
                and any(tool.name == JOB_TOOL and tool.name not in (interrupt_on or {}) for tool in registered_tools)
            ):
                from apps.opspilot.services.job_tool_service import JobToolError, verify_explicit_job_targets

                batch_request = user_requests[-1] if revise_job and user_requests else original_task
                batch_refs = explicit_job_target_refs(batch_request, allow_single=True) if revise_job else original_refs
                fresh_batch = target_task and batch_requested and not selected_target and not pending_question
                if fresh_batch and not batch_refs:
                    return {"messages": [AIMessage(content="这份目标范围有歧义。请按同一批次列出要执行的全部主机名称或 IP，再说明要执行的作业。")]}
                if revise_job and selected_target and selected_target.get("explicit_batch") and not batch_refs:
                    if requests_job_target_revision(batch_request):
                        return {"messages": [AIMessage(content="请重新发起作业并列出更正后的完整目标名单，便于核对变更后的范围。")]}
                if batch_refs and (revise_job or (target_task and not selected_target and not pending_question)):
                    previous = selected_target or {}
                    batch_node_type = requested_job_target_type(batch_request) or previous.get("node_type") or target_type
                    try:
                        selected_target = await asyncio.to_thread(
                            verify_explicit_job_targets,
                            config,
                            batch_refs,
                            batch_request,
                            node_type=batch_node_type,
                            previous_source=previous.get("source", ""),
                        )
                    except JobToolError as exc:
                        return {"messages": [AIMessage(content=exc.message)]}
                if selected_target and selected_target.get("explicit_batch") is True:
                    blocked_tools = (INVENTORY_TOOLS | JOB_TARGET_ACTION_NAMES) - {JOB_TOOL}
                    tools = registered_tools = [tool for tool in registered_tools if tool.name not in blocked_tools]
                    binding = selected_job_target_args(selected_target)
                    batch_job_guidance = (
                        f"已按用户原话核对全部 {len(selected_job_targets(selected_target))} 台主机。规划和起草均须覆盖整批主机，一次确认可直接执行的只读查询。"
                        "沿用已核对的身份和主键，目录是否存在等可随查询取得的事实直接在同一脚本检查。"
                        "只有缺少会影响执行方案、必须先于正式脚本获得的事实时才单独预检。\n"
                    )
                    final_system_prompt += f"\n{batch_job_guidance}起草作业时使用 {binding['target_source']} 来源，目标编号为 {binding['target_ids']}。"
            if can_ask and not (replay or revise_job) and any(tool.name == JOB_TOOL for tool in registered_tools):
                from apps.opspilot.metis.llm.middleware.job_confirmation import ToolCallReplayMiddleware
                from apps.opspilot.services.job_service_lifecycle import requested_service_restart, service_discovery_script
                from apps.opspilot.utils.pending_question import job_confirmation_owner

                caller = job_confirmation_owner(config["configurable"].get("caller_identity"))
                target_reply = job_target_text_reply(pending_question) if target_task or pending_question.get("job_target_choice") else ""
                list_type = requested_job_target_type(target_reply) if target_reply else ""
                if not pending_question:
                    list_type = target_type
                if caller and not selected_target and (list_type or target_reply):
                    if target_reply in {"取消", "取消执行"}:
                        return {"messages": [AIMessage(content="已取消选择作业目标，没有提交作业。")]}
                    lookup_name = "job_mgmt_list_targets" if list_type else "job_mgmt_search_targets"
                    lookup = next((tool for tool in registered_tools if tool.name == lookup_name and tool.name not in (interrupt_on or {})), None)
                    if lookup is None:
                        return {"messages": [AIMessage(content="当前会话未启用所需的作业目标查询，无法核实目标。")]}
                    target_scope = {**config["configurable"], "_job_target_selection_step": True}
                    match_type = target_type or list_type
                    if match_type:
                        target_scope["_opspilot_target_node_type"] = match_type
                    if list_type:
                        lookup_args = {"source": "node_mgmt"}
                    else:
                        target_scope["_opspilot_exact_target_search"] = True
                        lookup_args = {"keyword": target_reply}
                    lookup_config = {**config, "configurable": target_scope}
                    result = await lookup.ainvoke(
                        {"type": "tool_call", "name": lookup_name, "id": uuid.uuid4().hex, "args": lookup_args}, config=lookup_config
                    )
                    candidates = inventory_targets([result], node_type=match_type)
                    if not list_type and len(candidates) == 1:
                        selected_target = {"owner": caller, **candidates[0]}
                        planning_question = "\n".join((*user_requests, f"已核实作业目标 {selected_job_target_label(selected_target)}。"))
                        final_system_prompt += f"\n本次作业已核实目标为 {selected_job_target_label(selected_target)}。工具调用沿用该来源和主键。"
                    else:
                        choice = finalize_job_target_choice(candidates, [result], lookup_config)
                        if choice is not None:
                            return {"messages": [choice]}
                        detail = job_target_lookup_notice(result, fallback="授权清单未返回符合本次要求的作业目标。")
                        text, question = finalize_user_choice(
                            question=f"{detail} 请提供本次作业目标主机的名称或 IP，或回复「取消」。",
                            question_type="text",
                            options=None,
                            config=lookup_config,
                            messages=[result],
                            tool_call_id="",
                            other_job_target=True,
                        )
                        return {"messages": [AIMessage(content=text, response_metadata=question.artifact or {})]}
                service = requested_service_restart(user_requests)
                if service and caller and selected_target and pending_question.get("job_target_choice") and extra_config.get("selected_choice"):
                    scope = selected_job_target_args(selected_target)
                    if selected_target.get("owner") != caller or not scope:
                        return {"messages": [AIMessage(content="目标选择已失效，请重新选择本次作业目标。")]}
                    arguments = {
                        **scope,
                        "name": f"查证 {service} 的管理接口与运行状态",
                        "script_type": "shell",
                        "script_content": service_discovery_script(service),
                        "prepare_followup": True,
                    }
                    replay = ToolCallReplayMiddleware(
                        JOB_TOOL,
                        arguments,
                        user_requests=user_requests,
                        user_timezone=extra_config.get("user_timezone"),
                        followup_state={"scope": scope, "service_restart": service},
                    )
                    tools = [tool for tool in registered_tools if tool.name == JOB_TOOL]
                    registered_tools = list(tools)
                    config = {**config, "configurable": {**config["configurable"], "_selected_job_target": selected_target}}
                elif service and caller and not pending_question:
                    inventory = next((tool for tool in registered_tools if tool.name == "job_mgmt_list_targets"), None)
                    if inventory is not None and inventory.name not in (interrupt_on or {}):
                        inventory_config = {**config, "configurable": {**config["configurable"], "_job_target_selection_step": True}}
                        call = {"type": "tool_call", "name": inventory.name, "id": uuid.uuid4().hex, "args": {"source": "manual", "os_type": "linux"}}
                        result = await inventory.ainvoke(call, config=inventory_config)
                        choice = finalize_listed_target_choice([result], inventory_config)
                        if choice is not None:
                            return {"messages": [choice]}
                        detail = unavailable_target_notice([result]) or "没有查到可供本次重启使用的授权 Linux 目标。"
                        return {"messages": [AIMessage(content=detail)]}
            if isinstance(pending_question, dict) and pending_question.get("kind") == "k8s_repair_mode":
                if await self._run_pending_k8s_repair_workflow(original_messages, config, output_messages=resumed_messages):
                    return {"messages": resumed_messages}

            explicit_target_operation = bool(selected_target and selected_target.get("explicit_batch")) or (
                not is_script_text_only_request(planning_question)
                and any(requests_target_command(text) for text in user_requests or (planning_question,))
            )
            target_operation = bool(
                (replay and replay.tool_name in JOB_TOOL_NAMES)
                or revise_job
                or pending_question.get("job_target_choice")
                or explicit_target_operation
            )
            if target_operation:
                tools = registered_tools = target_job_tools(registered_tools)
                skill_packages, matched_for_ppt = [], []
                has_skill_packages = ppt_authoring = False

            # 无业务工具、无技能包：跳过规划器与 DeepAgent 内置 FS/execute 工具，直接短 system 回答。
            # 本轮要报时或生成文件时除外，否则常驻工具进不了规划。
            resident_names = {str(getattr(tool, "name", "") or "") for tool in registered_tools}
            must_plan_resident = bool(
                forced_resident_steps(
                    planning_question,
                    resident_names,
                    conversation_messages=original_messages,
                )
            )
            if (
                not target_operation
                and self._should_use_lightweight_direct_reply(
                    registered_tools,
                    ["/skills/"] if has_skill_packages else [],
                )
                and not must_plan_resident
                and not self._skill_package_request_needs_planner(registered_tools, planning_question, original_messages)
            ):
                if selected_target_notice:
                    return {"messages": [AIMessage(content=selected_target_notice)]}
                light_system = self._build_lightweight_system_prompt(getattr(graph_request, "system_message_prompt", "") or "")
                if additional_system_prompt:
                    light_system = f"{light_system}\n\n{additional_system_prompt}"
                light_system += auto_instruction
                return await self._invoke_lightweight_direct_reply(
                    llm=llm,
                    light_system=light_system,
                    original_messages=original_messages,
                    config=config,
                    token_usage_accumulator=token_usage_accumulator,
                    log_reason="tools=0, skills=0",
                )

            if attachments:
                final_system_prompt += "\n" + ATTACHMENT_README
            # 紧急关闭：回退全量 Schema + 单次 DeepAgent 调用
            if not is_progressive_tools_enabled() and not target_operation:
                backend, skill_sources, sandbox_dir = await asyncio.to_thread(
                    self._build_skill_backend_and_sources, graph_request, packages=skill_packages, sandbox=python_sandbox
                )
                legacy_middleware = self._build_legacy_deep_agent_middleware(token_usage_accumulator, graph_request)
                if replay or revise_job:
                    from apps.opspilot.metis.llm.middleware.tool_runtime import ToolVisibilityMiddleware

                    legacy_middleware.append(ToolVisibilityMiddleware(business_tools=tools, active_tools=tools, allow_unregistered_tools=False))
                if replay:
                    legacy_middleware.append(replay)
                if python_sandbox is not None:
                    from apps.opspilot.metis.llm.middleware.python_sandbox import PythonSandboxMiddleware

                    legacy_middleware.append(PythonSandboxMiddleware(python_sandbox))
                backend = build_result_backend(python_sandbox, backend)
                agent_kwargs = self._build_deep_agent_kwargs(
                    llm=llm,
                    registered_tools=registered_tools,
                    final_system_prompt=final_system_prompt,
                    runtime_middleware=legacy_middleware,
                    backend=backend,
                    skill_sources=skill_sources,
                    interrupt_on=interrupt_on,
                )
                deep_agent = create_deep_agent(**agent_kwargs)
                ec = getattr(self, "_extra_config", None)
                matched_packages = list(getattr(ec, "matched_skill_packages", None) or []) if ec else []
                deep_config = {
                    **config,
                    "recursion_limit": 100,
                    "callbacks": nested_callbacks,
                    "configurable": {
                        **config.get("configurable", {}),
                        "enabled_report_capabilities": sorted(self._enabled_report_capabilities()),
                        "report_package_context": matched_packages[0] if matched_packages else {},
                        "attachment_versioning": True,
                        "prior_attachment_filenames": prior_attachment_filenames,
                        "attachment_run_token": attachment_run_token,
                        "python_sandbox": python_sandbox,
                    },
                }
                try:
                    deep_input_messages = await self._prepare_messages_for_llm(
                        without_system_messages(original_messages),
                        graph_request,
                        tools=registered_tools,
                    )
                    with isolated_child_callback_context():
                        result = await deep_agent.ainvoke({"messages": deep_input_messages}, config=deep_config)
                except Exception as _await_exc:
                    if is_llm_upstream_error(_await_exc):
                        return _llm_upstream_failure_result(_await_exc, failed_stage="legacy_deepagent")
                    try:
                        err_prompt = tool_graph_failure_user_prompt(_await_exc)
                        fallback_messages = await self._prepare_messages_for_llm(
                            original_messages + [HumanMessage(content=err_prompt)],
                            graph_request,
                        )
                        with isolated_child_callback_context():
                            fallback_response = await llm.ainvoke(
                                fallback_messages,
                                config={**config, "callbacks": nested_callbacks},
                            )
                        fallback_text = str(getattr(fallback_response, "content", "") or "").strip()
                        if not fallback_text:
                            fallback_text = tool_graph_failure_plain_text(_await_exc)
                        return {"messages": [AIMessage(content=fallback_text)]}
                    except Exception:
                        return {"messages": [AIMessage(content=tool_graph_failure_plain_text(_await_exc))]}
                finally:
                    if sandbox_dir:
                        await self._publish_ppt_master_export(graph_request, prior_attachment_filenames, config, sandbox=python_sandbox)
                        self._cleanup_sandbox(sandbox_dir)

                final_messages = result.get("messages", [])
                if not final_messages:
                    return {"messages": [AIMessage(content="DeepAgent 未返回任何消息")]}
                new_messages = final_messages[len(deep_input_messages) :]
                if not new_messages:
                    return {"messages": [AIMessage(content="DeepAgent 未产生新的响应")]}
                try:

                    async def _emit_via_async_config_legacy(capability: str, payload: dict):
                        await adispatch_custom_event(capability, payload, config=config)

                    self._post_process_tool_results(
                        new_messages,
                        skill_id=getattr(graph_request, "skill_id", None),
                        event_dispatcher=_emit_via_async_config_legacy,
                    )
                    await self._aflush_pending_report_emits()
                    await self._run_pending_k8s_repair_workflow(
                        final_messages,
                        config,
                        output_messages=new_messages,
                    )
                except Exception:
                    raise
                return {"messages": new_messages}

            planner_llm = self.get_llm_client(
                graph_request,
                disable_stream=True,
                isolated=True,
                timeout=PLANNER_LLM_TIMEOUT_SECONDS,
                max_retries=PLANNER_LLM_MAX_RETRIES,
            )
            thinking_body = (planner_llm.extra_body or {}) if isinstance(planner_llm, ChatOpenAI) else {}
            if thinking_body.get("enable_thinking") is True and thinking_body.get("chat_template_kwargs", {}).get("enable_thinking") is True:
                # Qwen 思考可能超过网关的非流式等待窗口，规划器仍只解析合并后的整条消息。
                planner_llm.disable_streaming = False
                planner_llm.streaming = True
                planner_llm.stream_usage = True
            planner = ToolExecutionPlanner(
                planner_llm,
                accumulator=(token_usage_accumulator if isinstance(token_usage_accumulator, TokenUsageAccumulator) else None),
            )

            async def _emit_planned_execution_status(phase: str, **payload: Any) -> None:
                """规划阶段心跳：让前端显示「正在规划」而非长时间空白。"""
                try:
                    await adispatch_custom_event(
                        "planned_execution_status",
                        {"phase": phase, **payload},
                        config=config,
                    )
                except Exception as emit_exc:
                    logger.debug("规划状态事件派发跳过: %s (%s)", phase, emit_exc)

            def _restore_planned_completed_steps(pending) -> List[CompletedExecutionStep]:
                raw = pending.get("planned_completed_steps") if isinstance(pending, dict) else None
                if not isinstance(raw, list):
                    return []
                restored = []
                for item in raw:
                    if not isinstance(item, dict):
                        continue
                    objective = str(item.get("objective") or "").strip()
                    result = str(item.get("result") or "").strip()
                    if not objective and not result:
                        continue
                    resources = item.get("result_resources") or ()
                    restored.append(
                        CompletedExecutionStep(
                            objective=objective,
                            result=result,
                            lookup_source=str(item.get("lookup_source") or ""),
                            result_resources=tuple(str(value) for value in resources if str(value).strip()),
                        )
                    )
                return restored

            completed_steps: List[CompletedExecutionStep] = _restore_planned_completed_steps(pending_question)
            await _emit_planned_execution_status("planning")
            try:
                if replay:
                    objective = "用原参数和用户选择调用提出问题的工具，根据实际结果回答"
                    plan = ToolExecutionPlan(goal=objective, steps=[ToolExecutionStep(objective=objective, tools=[replay.tool_name])])
                elif revise_job:
                    objective = "按用户本轮指定的改动更新脚本或目标，调用作业工具展示完整新提案，等待用户重新确认"
                    names = [tool.name for tool in registered_tools]
                    plan = ToolExecutionPlan(goal=objective, steps=[ToolExecutionStep(objective=objective, tools=names)])
                else:
                    plan = await planner.plan(
                        planning_question,
                        tools,
                        completed_steps=completed_steps,
                        skill_packages=skill_packages,
                        config=config,
                        agent_system_prompt=batch_job_guidance + str(getattr(graph_request, "system_message_prompt", "") or "") + auto_instruction,
                        thread_id=missing_params_thread_id,
                        conversation_messages=original_messages,
                        ppt_master_packages=matched_for_ppt,
                    )
                if plan.target_operation or any(JOB_TARGET_ACTION_NAMES.intersection(step.tools) for step in plan.steps):
                    target_operation = True
                if target_operation:
                    tools = registered_tools = target_job_tools(registered_tools)
                    skill_packages, matched_for_ppt = [], []
                    has_skill_packages = ppt_authoring = False
                    plan = scope_target_job_plan(plan, registered_tools, initial=explicit_target_operation or plan.target_operation)
            except Exception as planning_exc:
                # 上游模型不可用时与步骤失败同一收口，禁止落入零工具直答编造「正在获取…」。
                if is_llm_upstream_error(planning_exc) or (not isinstance(planning_exc, ToolPlanningError) and provider_llm_failure(planning_exc)):
                    await _emit_planned_execution_status("idle", reason="planning_failed_upstream")
                    return _llm_upstream_failure_result(planning_exc, failed_stage="tool_execution_planning")
                # 规划失败时保持零工具可见，仍允许模型直接回答，绝不退回全量工具。
                logger.exception(
                    "DeepAgent 工具执行规划失败，将以零工具模式回答: %s",
                    planning_exc,
                )
                plan = ToolExecutionPlan(goal=planning_question, steps=[])
                await _emit_planned_execution_status("idle", reason="planning_failed")
            else:
                await _emit_planned_execution_status(
                    "planned",
                    step_count=len(plan.steps),
                    goal=str(plan.goal or "")[:200],
                )

            if any(getattr(tool, "name", "") == "resolve_dashboard_data_origin" for tool in registered_tools):
                from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import apply_dashboard_origin_turn, origin_turn_plan_tools

                origin_turn = apply_dashboard_origin_turn(config)
                if isinstance(origin_turn, dict):
                    action = str(origin_turn.get("action") or "")
                    current_tools = [list(step.tools or []) for step in plan.steps]
                    updated_tools = origin_turn_plan_tools(current_tools, action)
                    if updated_tools != current_tools:
                        objectives = [step.objective for step in plan.steps]
                        plan.steps = [
                            ToolExecutionStep(
                                objective=objectives[index] if index < len(objectives) else "把刚保存的数据源按用户要求的图表写入画布",
                                tools=tools,
                            )
                            for index, tools in enumerate(updated_tools)
                        ]

            planned_tool_names = list(dict.fromkeys(tool_name for step in plan.steps for tool_name in step.tools))
            logger.info(
                "DeepAgent 工具执行计划: goal=%s, registered_tool_count=%s, skill_count=%s, " "planned_tools=%s, steps=%s",
                plan.goal,
                len(registered_tools),
                len(skill_packages),
                planned_tool_names,
                [
                    {
                        "objective": step.objective,
                        "tools": step.tools,
                    }
                    for step in plan.steps
                ],
            )

            # 空计划才轻量直答。点名技能的请求已在规划器补上技能步骤。
            if self._should_use_lightweight_after_empty_plan(plan):
                await _emit_planned_execution_status("idle", reason="empty_plan")
                if selected_target_notice:
                    return {"messages": [AIMessage(content=selected_target_notice)]}
                if target_operation:
                    return {"messages": [AIMessage(content="本轮没有可执行该目标节点操作的授权作业计划，未提交作业。")]}
                business_tool_names = self._business_tool_names(registered_tools)
                light_system = self._build_lightweight_system_prompt(
                    getattr(graph_request, "system_message_prompt", "") or "",
                    skills_available=has_skill_packages or bool(business_tool_names),
                )
                tool_names = business_tool_names
                if tool_names:
                    light_system = f"{light_system}\n当前可用工具: {', '.join(tool_names)}"
                if additional_system_prompt:
                    light_system = f"{light_system}\n\n{additional_system_prompt}"
                light_system += auto_instruction
                return await self._invoke_lightweight_direct_reply(
                    llm=llm,
                    light_system=light_system,
                    original_messages=original_messages,
                    config=config,
                    token_usage_accumulator=token_usage_accumulator,
                    sandbox_dir=sandbox_dir,
                    log_reason=f"empty_plan, skills={len(skill_packages)}",
                )

            def _plan_needs_skill_runtime(candidate_plan) -> bool:
                return any(USE_SKILLS_TOOL_NAME in (step.tools or []) for step in (getattr(candidate_plan, "steps", None) or []))

            needs_skill_runtime = has_skill_packages and _plan_needs_skill_runtime(plan)
            if needs_skill_runtime:
                backend, skill_sources, sandbox_dir = await asyncio.to_thread(
                    self._build_skill_backend_and_sources, graph_request, packages=skill_packages, sandbox=python_sandbox
                )

            backend = build_result_backend(python_sandbox, backend)
            skills_only_plan = bool(skill_sources) and self._plan_is_skills_only(plan) and not attachments
            active_tools = []
            always_visible, hidden_tools = self._build_planned_execution_tool_visibility(
                skill_sources=skill_sources,
                skills_only_plan=skills_only_plan,
                registered_tools=registered_tools,
                ppt_authoring=ppt_authoring,
            )
            # 无技能运行时时用短 system，避免 deepagent 技能/沙箱长文案挤爆小上下文模型。
            if not skill_sources:
                final_system_prompt = TemplateLoader.render_template(
                    "prompts/graph/base_node_system_message",
                    {"user_system_message": graph_request.system_message_prompt},
                )
                if additional_system_prompt:
                    final_system_prompt = f"{final_system_prompt}\n\n{additional_system_prompt}"
            runtime_middleware, visibility_middleware, limit_middleware, skill_guard = self._build_planned_execution_runtime_middleware(
                registered_tools=registered_tools,
                active_tools=active_tools,
                always_visible=always_visible,
                hidden_tools=hidden_tools,
                skills_only_plan=skills_only_plan,
                graph_request=graph_request,
                token_usage_accumulator=token_usage_accumulator,
                ppt_authoring=ppt_authoring,
                readable_skill_ids=self._authored_readable_skill_ids(skill_packages),
            )
            job_scope_tools = frozenset(tool.name for tool in target_job_tools(registered_tools)) | {"read_file", "grep"}
            if target_operation:
                visibility_middleware.allowed_tools = job_scope_tools
            attachment_finish = AttachmentStepFinishMiddleware()
            runtime_middleware.insert(0, attachment_finish)
            if replay:
                runtime_middleware.append(replay)
            elif target_operation:
                from apps.opspilot.metis.llm.middleware.job_draft_review import JobDraftReviewMiddleware

                runtime_middleware.append(JobDraftReviewMiddleware(llm, user_requests=user_requests or (planning_question,)))
            if python_sandbox is not None:
                from apps.opspilot.metis.llm.middleware.python_sandbox import PythonSandboxMiddleware

                runtime_middleware.append(PythonSandboxMiddleware(python_sandbox))
            final_system_prompt = self._append_planned_execution_step_prompt(final_system_prompt)
            final_system_prompt += auto_instruction

            def _build_deep_agent():
                return create_planned_agent(
                    result_token_limit=result_token_limit_for_request(graph_request),
                    **self._build_deep_agent_kwargs(
                        llm=llm,
                        registered_tools=registered_tools,
                        final_system_prompt=final_system_prompt,
                        runtime_middleware=runtime_middleware,
                        backend=backend,
                        skill_sources=skill_sources,
                        interrupt_on=interrupt_on,
                    ),
                )

            deep_agent = _build_deep_agent()

            async def _ensure_skill_runtime_for_plan(candidate_plan) -> None:
                """重规划若新挂上技能运行时，补物化沙箱并重建 DeepAgent。"""
                nonlocal backend, skill_sources, sandbox_dir, deep_agent, always_visible, final_system_prompt
                if not has_skill_packages or not _plan_needs_skill_runtime(candidate_plan):
                    return
                if skill_sources:
                    return
                backend, skill_sources, sandbox_dir = await asyncio.to_thread(
                    self._build_skill_backend_and_sources, graph_request, packages=skill_packages, sandbox=python_sandbox
                )
                backend = build_result_backend(python_sandbox, backend)
                if skill_sources:
                    skills_only = self._plan_is_skills_only(candidate_plan) and not ppt_authoring and not attachments
                    skill_guard.enabled = skills_only
                    if ppt_authoring:
                        always_visible |= set(PLANNED_EXECUTION_ALWAYS_VISIBLE_FS_TOOLS)
                        always_visible.add("execute")
                        visibility_middleware._hidden_tools = frozenset(
                            name for name in PLANNED_EXECUTION_HIDDEN_DEEPAGENT_TOOLS if name != "execute"
                        )
                    elif skills_only:
                        always_visible -= set(PLANNED_EXECUTION_ALWAYS_VISIBLE_FS_TOOLS)
                        always_visible |= {"read_file", "grep"}
                        always_visible.add("execute")
                        visibility_middleware._hidden_tools = frozenset(
                            name for name in PLANNED_EXECUTION_HIDDEN_DEEPAGENT_TOOLS if name != "execute"
                        )
                    else:
                        always_visible |= set(PLANNED_EXECUTION_ALWAYS_VISIBLE_FS_TOOLS)
                        always_visible.add("execute")
                        visibility_middleware._hidden_tools = frozenset(
                            name for name in PLANNED_EXECUTION_HIDDEN_DEEPAGENT_TOOLS if name != "execute"
                        )
                    visibility_middleware._always_visible_tools = frozenset(always_visible)
                    # 技能运行时启用后切回完整 deepagent system（含技能说明）。
                    final_system_prompt = self._append_planned_execution_step_prompt(
                        TemplateLoader.render_template(
                            "prompts/graph/deepagent_system_message",
                            {
                                "user_system_message": graph_request.system_message_prompt,
                                "additional_system_prompt": additional_system_prompt or "",
                            },
                        )
                    )
                    final_system_prompt += auto_instruction
                    deep_agent = _build_deep_agent()

            # DeepAgent 返回 CompiledStateGraph；提高递归限制以容纳复杂任务
            ec = getattr(self, "_extra_config", None)
            matched_packages = list(getattr(ec, "matched_skill_packages", None) or []) if ec else []
            resumed_resource_summary = ""
            if pending_question:
                for message in reversed(original_messages):
                    if isinstance(message, AIMessage) and message.response_metadata.get(CHOICE_RESOURCE_SUMMARY) is True:
                        resumed_resource_summary = message.content
                        break
            deep_config = {
                **config,
                "recursion_limit": PPT_AUTHORING_RECURSION_LIMIT if ppt_authoring else PLANNED_EXECUTION_RECURSION_LIMIT,
                "callbacks": nested_callbacks,
                "configurable": {
                    **config.get("configurable", {}),
                    CHOICE_RESOURCE_SUMMARY: resumed_resource_summary,
                    "_selected_job_target": selected_target,
                    "_unselected_job_targets": (pending_question.get("job_target_inventory") or {}).get("targets"),
                    "_job_target_candidates": [],
                    "_opspilot_require_job_target_choice": can_ask and not (replay or revise_job),
                    "_opspilot_recover_reference": can_ask and not (replay or revise_job),
                    "enabled_report_capabilities": sorted(self._enabled_report_capabilities()),
                    "report_package_context": matched_packages[0] if matched_packages else {},
                    DECLARED_CMDB_MODEL_KEY: extract_declared_cmdb_model(planning_question) or "",
                    "attachment_versioning": True,
                    "prior_attachment_filenames": prior_attachment_filenames,
                    "attachment_run_token": attachment_run_token,
                    "python_sandbox": python_sandbox,
                },
            }

            if any(GENERATE_ATTACHMENT_FILE_TOOL_NAME in (step.tools or []) for step in plan.steps) and not any(
                getattr(tool, "name", "") == GENERATE_ATTACHMENT_FILE_TOOL_NAME for tool in tools
            ):
                # 技能没勾选附件工具时，文件产物仍要能上传。只在计划已经要求交付时装入。
                from apps.opspilot.metis.llm.tools.attachment.generate_attachment import generate_attachment_file

                tools.append(generate_attachment_file)
                registered_tools = list(tools)

            tool_by_name = {str(getattr(tool, "name", "") or ""): tool for tool in tools if str(getattr(tool, "name", "") or "")}

            def _internal_message(content: str) -> HumanMessage:
                return HumanMessage(
                    content=content,
                    additional_kwargs={"opspilot_planned_execution": True},
                )

            def _step_end_payload(
                *,
                step_index: int,
                total_steps: int,
                objective: str,
                planned_tools: list,
                step_messages: List[BaseMessage] | None = None,
                status: str | None = None,
                error: str | None = None,
                reused: bool = False,
            ) -> dict:
                return build_planned_step_end_payload(
                    step_index=step_index,
                    total_steps=total_steps,
                    objective=objective,
                    planned_tools=planned_tools,
                    step_messages=step_messages,
                    status=status,
                    error=error,
                    reused=reused,
                )

            def _without_substitute_plan_text(messages: List[BaseMessage]) -> List[BaseMessage]:
                return [message for message in messages if not is_substitute_plan_message(message)]

            def _compact_agent_state_with_summaries(*, overflow: bool = False) -> Dict[str, Any]:
                """用步骤摘要替换完整工具历史，避免 8K 窗口在后续步再次撑爆。"""
                summary_lines = [compact_completed_step_line(item.objective, item.result) for item in completed_steps]
                if overflow:
                    header = "【上下文压缩】前序步骤因模型上下文窗口不足已跳过或截断。" "以下为已完成步骤摘要，请仅基于摘要与用户问题继续，不要重复已完成步骤。\n"
                else:
                    header = "【步骤摘要】以下为已完成步骤摘要，请仅基于摘要与用户问题继续，不要重复已完成步骤。\n"
                summary = _internal_message(header + ("\n".join(summary_lines) if summary_lines else "无"))
                return {"messages": without_system_messages(original_messages) + [summary]}

            def _publish_planned_completed_steps() -> None:
                deep_config["configurable"]["planned_completed_steps"] = [
                    {
                        "objective": item.objective,
                        "result": item.result,
                        "lookup_source": item.lookup_source,
                        "result_resources": list(item.result_resources),
                    }
                    for item in completed_steps
                ]

            def _append_completed(step: CompletedExecutionStep) -> None:
                completed_steps.append(step)
                _publish_planned_completed_steps()

            _publish_planned_completed_steps()

            def _step_summary(messages: List[BaseMessage]) -> str:
                return self._summarize_planned_step_messages(messages)

            def _step_summary_for_limit_continue(messages: List[BaseMessage]) -> str:
                return self._summarize_planned_step_for_limit_continue(messages)

            script_tools = {JOB_TOOL, "job_mgmt_run_library"}
            job_target_actions = {
                name for name, tool in tool_by_name.items() if (getattr(tool, "metadata", None) or {}).get("consumes_resource") == "job_mgmt.target"
            }

            def _submitted_script_job(messages, names):
                for msg in reversed(messages):
                    if isinstance(msg, ToolMessage) and msg.name in names and isinstance(msg.artifact, dict) and msg.artifact.get("task_id"):
                        return msg.artifact["task_id"]
                return None

            def _resolve_step_tools(step_tool_names: List[str]) -> list:
                selected = [tool_by_name[name] for name in step_tool_names if name in tool_by_name]
                selected_names = {getattr(tool, "name", "") for tool in selected}
                for name in PLANNED_EXECUTION_ALWAYS_ON_BUSINESS_TOOLS:
                    if name in tool_by_name and name not in selected_names:
                        selected.append(tool_by_name[name])
                return selected

            discovery_kinds = {
                name: metadata["produces_resource"]
                for name, tool in tool_by_name.items()
                if (metadata := getattr(tool, "metadata", None) or {}).get("readOnlyHint") is True
                and isinstance(metadata.get("produces_resource"), str)
                and metadata["produces_resource"]
            }

            def _discovery_alternatives(names):
                kinds = {discovery_kinds.get(name) for name in names}
                if len(kinds) != 1 or None in kinds:
                    return []
                candidates = [tool_by_name[name] for name, kind in discovery_kinds.items() if kind in kinds]
                return candidates if len(candidates) > 1 else []

            async def _emit_step_boundary(event_name: str, payload: dict) -> None:
                try:
                    await adispatch_custom_event(event_name, payload, config=config)
                except Exception as emit_exc:
                    # 单测直接调 wrapper 时缺少 parent run id，属预期；真实 astream_events 路径可发出。
                    logger.debug("分步边界事件派发跳过: %s (%s)", event_name, emit_exc)

            def _produced_resource(message: BaseMessage) -> str:
                if not isinstance(message, ToolMessage) or message.status != "success" or not isinstance(message.artifact, dict):
                    return ""
                metadata = getattr(tool_by_name.get(message.name), "metadata", None) or {}
                if metadata.get("readOnlyHint") is True and message.artifact.get("produced_resource") is True:
                    return metadata.get("produces_resource") or ""
                return ""

            def _read_only_detail(message: ToolMessage) -> bool:
                metadata = getattr(tool_by_name.get(message.name), "metadata", None) or {}
                return message.status == "success" and metadata.get("readOnlyHint") is True and not metadata.get("produces_resource")

            def _collect_output_messages(messages: List[BaseMessage]) -> None:
                """步间压缩会丢弃完整工具历史；对外返回需单独累积每步产出。"""
                for message in messages:
                    if isinstance(message, HumanMessage) and message.additional_kwargs.get("opspilot_planned_execution"):
                        continue
                    collected_output_messages.append(message)

                if any(_produced_resource(message) for message in messages):
                    resources = [message for message in collected_output_messages if _produced_resource(message)]
                    deep_config["configurable"][CHOICE_RESOURCE_SUMMARY] = self._summarize_planned_step_messages(resources)
                    deep_config["configurable"]["_job_target_candidates"] = inventory_targets(resources, node_type=target_type)

            async def _maybe_run_repair_workflow() -> None:
                """分析步结束后立刻推进选择/修复，避免等最终总结时用户已以为流程中断。"""
                if target_operation:
                    return
                repair_history = list(original_messages) + list(collected_output_messages)
                await self._run_pending_k8s_repair_workflow(
                    repair_history,
                    config,
                    output_messages=collected_output_messages,
                )

            replan_count = 0
            lookup_replan_count = 0
            replanned_failures: set[str] = set()
            observed_reads: set[str] = set()
            used_lookup_receipts: set[str] = set()
            failed_recovery_started = None
            summary_ran = False
            choice_stopped = False
            rewrite_blocked = False
            run_started = monotonic_ms()
            try:
                pending_steps = list(plan.steps)
                agent_state: Dict[str, Any] = {"messages": without_system_messages(original_messages)}
                total_steps = len(plan.steps)
                require_formatted_report = False
                self._set_hide_planned_step_text(graph_request, True)
                ppt_run = current_ppt_run(graph_request) or (begin_ppt_run(graph_request) if ppt_authoring else None)
                ppt_workspace_text = "/ppt-workspace" if ppt_run else ""

                while pending_steps:
                    step = pending_steps.pop(0)
                    step_index = len(completed_steps) + 1
                    planned_scripts = script_tools.intersection(step.tools)
                    script_step = bool(planned_scripts) and set(step.tools) == planned_scripts
                    missing_params_nudged = False
                    job_confirmation_nudged = False
                    recovery_action = None
                    recovery_scope = {}
                    unresolved_notice = "尚未核实指定目标，没有提交作业。请从该来源的授权主机清单选择目标。"
                    discovery_nudged = False
                    discovery_notice = "本步未取得资源查询结果，无法确认有哪些资源可用。"
                    attachment_call_nudged = False
                    catalog_followup_nudged = False
                    skill_call_nudged = False
                    rewrite_nudged = False
                    ppt_write_nudged = 0
                    ppt_recursion_nudged = False
                    attachment_finish.enabled = step.tools == ["generate_attachment_file"]
                    active_tools[:] = _resolve_step_tools(step.tools)
                    if target_operation and not (selected_target or replay or revise_job) and INVENTORY_TOOLS.intersection(step.tools):
                        active_tools.extend(tool for name, tool in tool_by_name.items() if name in INVENTORY_TOOLS and tool not in active_tools)
                    needed = {
                        meta["consumes_resource"] for t in active_tools if (meta := getattr(t, "metadata", None) or {}).get("lookup_before_action")
                    }
                    lookups = [tool_by_name[name] for name, kind in discovery_kinds.items() if kind in needed]
                    visibility_middleware.prerequisite_tools = set()
                    if (
                        lookups
                        and not (pending_question or replay or revise_job)
                        and not any(
                            isinstance(m, ToolMessage) and m.name in discovery_kinds and discovery_kinds[m.name] in needed
                            for m in collected_output_messages
                        )
                    ):
                        visibility_middleware.prerequisite_tools = {t.name for t in lookups}
                        active_tools.extend(t for t in lookups if t not in active_tools)
                    if (
                        not selected_target
                        and not replay
                        and (
                            visibility_middleware.prerequisite_tools & INVENTORY_TOOLS
                            or (
                                step.tools
                                and set(step.tools) <= INVENTORY_TOOLS
                                and any(job_target_actions.intersection(later.tools) for later in pending_steps)
                            )
                        )
                    ):
                        recovery_scope["_job_target_selection_step"] = True
                    visibility_middleware.include_always_visible = True
                    visible_names = [getattr(tool, "name", "") for tool in active_tools]
                    await _emit_step_boundary(
                        "planned_execution_step",
                        {
                            "phase": "start",
                            "step_index": step_index,
                            "total_steps": total_steps,
                            "objective": step.objective,
                            "tools": visible_names,
                        },
                    )
                    step_guidance = ""
                    if "generate_attachment_file" in (step.tools or []):
                        prior_type = ""
                        if prior_attachment_filenames and "." in str(prior_attachment_filenames[-1]):
                            prior_type = str(prior_attachment_filenames[-1]).rsplit(".", 1)[-1].lower()
                        type_line = f"file_type 必须是 {prior_type}，禁止改成其他格式。" if prior_type else "修改已有文件时必须保持原格式，禁止把 pptx 改成 md 或 docx。"
                        step_guidance = (
                            "\n【附件】本步调用一次 generate_attachment_file；已在沙箱生成文件时用 sandbox_path 指定文件路径，"
                            "否则在 content 中写入全部章节。HTML 文档用 content_format=markdown，由工具做桌面和手机排版。"
                            "按内容选结构：分析报告先写结论和核实的数据，指南按步骤，纪要按议题和行动项。"
                            "需要交互或指定网页设计时，交付含完整响应式样式的原生 HTML。"
                            "只发布最终成品；占位页发布后无法用脚本覆盖。Word 和 PDF 写 Markdown，并用 genre 选成稿。"
                            "分析、汇总、巡检、报告用 business_report。公文、函、请示、通知用 official。会议纪要、会议记录用 meeting_minutes。"
                            'Excel 的 content 用一份 CSV。表头多于一行时 header_rows 传行数，最后一行是列名；需要合并时 merges 传 A1 范围，例如 ["A1:C1"]。'
                            f"{type_line}"
                            "正文字体由系统设为微软雅黑。"
                            "business_report 在第一个章节前写一句简介，再各写一行「数据来源：」「查询时间：」「报告版本：」。"
                            "单设一节「核心结论」，其中最多两个关键数字写成加粗，例如失败 **5** 次。"
                            "做统计、汇总或清单时，不要只写数量。步骤摘要里有逐条字段，就按这些字段逐条展开。摘要里没有的字段不要编造。"
                            "系统会另加封面。Word 目录带页码，PDF 目录不带页码。"
                            "PPT 按一级标题分页。第一页只放标题和最多四行短说明。其余每页最多四条短句，不要把整段报告写成项目符号。"
                            "标题是核心结论、执行摘要或决议时，每条单独一行。"
                            "official 不要写封面、目录和运维分析报告，标题只放在 title。"
                            "meeting_minutes 在第一个章节前各写一行「会议时间：」「会议地点：」「主持人：」「记录人：」。"
                            "正文用「出席人员」「议题」「决议」「待办」。出席人员用表格。不要写运维分析报告，也不要写目录。"
                            "不要自己写「封面」或「目录」。不要在回复里说不支持字体，也不要让用户自己改。"
                            "禁止因为写到中途就结束，禁止让用户再说一句才生成完整文件。"
                            "调用成功后不要在同一步里再调第二次，也不要 request_user_choice。"
                            "上一轮已经生成过，不能作为跳过本步的理由。"
                            "工具成功返回前，禁止说已经改好。成功后只给简短摘要，不要贴下载链接。"
                        )
                    elif skills_only_plan or (
                        USE_SKILLS_TOOL_NAME in (step.tools or []) and not any(t != USE_SKILLS_TOOL_NAME for t in (step.tools or []))
                    ):
                        step_guidance = "\n" + self._skill_only_step_guidance(
                            skill_packages,
                            ppt_workspace=ppt_workspace_text,
                        )
                    else:
                        is_last_step = not pending_steps and not step.needs_lookup_result
                        step_guidance = "\n" + self._planned_tool_step_guidance(
                            is_last_step=is_last_step,
                            user_message=planning_question,
                            agent_system_prompt=str(getattr(graph_request, "system_message_prompt", "") or ""),
                            unattended=not can_ask,
                        )
                    saved_origin = deep_config["configurable"].get("_dashboard_origin_turn_result")
                    preparing = "prepare_dashboard_proposal" in (step.tools or [])
                    if isinstance(saved_origin, dict) and saved_origin.get("action") == "saved" and preparing:
                        saved_ids = [
                            str(item.get("dataSource"))
                            for item in saved_origin.get("widgets") or []
                            if isinstance(item, dict) and item.get("dataSource")
                        ]
                        saved_charts = [
                            str(item.get("chartType"))
                            for item in saved_origin.get("widgets") or []
                            if isinstance(item, dict) and item.get("chartType")
                        ]
                        step_guidance += (
                            "\n本轮已经按用户确认保存数据源。dataSource 只能用 " + "、".join(saved_ids) + "。图表只用 " + "、".join(saved_charts) + "。不要改用更早披露的旧数据源。"
                        )
                    if "alerts_list_alerts" in step.tools:
                        step_guidance += "\n查询活跃或未关闭的告警，调用 alerts_list_alerts 时明确传 status='active'。" "空参数查询会包含已恢复与关闭的工单，其 count 不能作为活跃数。按查询返回的数据汇总。"
                    if PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL in (step.tools or []):
                        step_guidance += "\n【技能包】有 GitHub 地址时直接调用准备工具，source_url 填该地址。服务端只读 SKILL.md，纯 Python 文件直接收进技能包。不要读取或粘贴文件正文。"
                    if visibility_middleware.prerequisite_tools:
                        step_guidance += "\n先用可见的只读工具定位执行资源。用户指定名称或地址时搜索，只有系统等条件时列出授权候选，再让用户选择。"
                    step_guidance += auto_instruction
                    if attachments:
                        step_guidance += "\n" + ATTACHMENT_README
                    if python_sandbox is not None and python_sandbox.files():
                        step_guidance += "\n本任务工作区中的工具结果文件：" + ", ".join("/large_tool_results/" + Path(path).name for path in python_sandbox.files())
                    finish_rule = "只完成本步骤；取得足够证据后立即结束，不要处理后续步骤。"
                    if ppt_authoring:
                        finish_rule = "本步只有写出 svg_output 里的页面才算完成。禁止只回复大纲或说即将开始。写完就停止，平台会导出 pptx。"
                    step_message = _internal_message(
                        f"执行计划当前步骤：{step.objective}\n"
                        f"本步骤计划工具：{', '.join(step.tools) or '无'}。\n"
                        f"本步骤当前可见工具：{', '.join(visible_names) or '无'} "
                        f"（含文件/交互等常驻工具）。\n"
                        f"{finish_rule}"
                        f"{step_guidance}"
                    )
                    step_payload = {
                        **agent_state,
                        "messages": list(agent_state.get("messages") or []) + [step_message],
                    }
                    step_finished = False
                    replanned = False

                    async def _plan_after_result(candidates, failure: str = ""):
                        nonlocal target_operation
                        candidate_plan = await planner.plan(
                            planning_question,
                            target_job_tools(candidates) if target_operation else candidates,
                            completed_steps=completed_steps,
                            failure=failure,
                            skill_packages=() if target_operation else skill_packages,
                            config=config,
                            agent_system_prompt=batch_job_guidance + str(getattr(graph_request, "system_message_prompt", "") or ""),
                            ppt_master_packages=() if target_operation else matched_for_ppt,
                            thread_id=missing_params_thread_id,
                            conversation_messages=original_messages,
                        )
                        if (
                            target_operation
                            or candidate_plan.target_operation
                            or any(JOB_TARGET_ACTION_NAMES.intersection(item.tools) for item in candidate_plan.steps)
                        ):
                            target_operation = True
                            visibility_middleware.allowed_tools = job_scope_tools
                            return scope_target_job_plan(candidate_plan, registered_tools)
                        return candidate_plan

                    async def _replan_remaining(failure_text: str, extra_messages: List[BaseMessage], latest_evidence: str) -> None:
                        nonlocal pending_steps, total_steps, replan_count, replanned, step_finished, agent_state
                        leftover_steps = list(pending_steps)
                        replan_count += 1
                        await _emit_planned_execution_status("replanning", replan_count=replan_count)
                        replacement = await _plan_after_result(tools, latest_evidence)
                        await _ensure_skill_runtime_for_plan(replacement)
                        pending_steps = merge_replanned_pending_steps(replacement.steps, leftover_steps)
                        if target_operation:
                            pending_steps = scope_target_job_plan(ToolExecutionPlan(steps=pending_steps), registered_tools).steps
                        _append_completed(
                            CompletedExecutionStep(
                                objective=step.objective,
                                result=_step_summary(extra_messages or []) or failure_text[:400],
                            )
                        )
                        await _emit_step_boundary(
                            "planned_execution_step",
                            _step_end_payload(
                                step_index=step_index,
                                total_steps=total_steps,
                                objective=step.objective,
                                planned_tools=list(step.tools),
                                step_messages=extra_messages or [],
                                status="failed",
                                error=failure_text[:800],
                            ),
                        )
                        total_steps = len(completed_steps) + len(pending_steps)
                        await _emit_planned_execution_status(
                            "planned",
                            step_count=total_steps,
                            replan_count=replan_count,
                        )
                        agent_state = _compact_agent_state_with_summaries(overflow=False)
                        agent_state["messages"].append(_internal_message(f"最近的工具回执如下。依据其中的事实修正下一步：\n{latest_evidence}"))
                        replanned = True
                        step_finished = True

                    async def _abort_unrecoverable_step(failure_text: str, extra_messages: List[BaseMessage] | None = None) -> None:
                        nonlocal agent_state, step_finished
                        logger.warning(
                            "DeepAgent 步骤因凭据/权限/配置失败，跳过重规划并收口: %s",
                            failure_text[:400],
                        )
                        _append_completed(
                            CompletedExecutionStep(
                                objective=step.objective,
                                result=_step_summary(extra_messages or []) or failure_text[:400],
                            )
                        )
                        abort_status, abort_error = planned_step_abort(failure_text)
                        await _emit_step_boundary(
                            "planned_execution_step",
                            _step_end_payload(
                                step_index=step_index,
                                total_steps=total_steps,
                                objective=step.objective,
                                planned_tools=list(step.tools),
                                step_messages=extra_messages or [],
                                status=abort_status,
                                error=abort_error,
                            ),
                        )
                        agent_state = _compact_agent_state_with_summaries(overflow=False)
                        pending_steps.clear()
                        step_finished = True

                    def _job_card_notice(task_id=None):
                        if revise_job:
                            return "尚未生成修订确认卡，本轮没有提交新作业。"
                        return f"已有作业号 #{task_id}。本轮未生成新的脚本确认卡。" if task_id else "本轮未收到脚本确认卡回执，没有提交新的作业。"

                    async def _end_step_with_notice(messages, notice):
                        await _emit_step_boundary(
                            "planned_execution_step",
                            _step_end_payload(
                                step_index=step_index,
                                total_steps=total_steps,
                                objective=step.objective,
                                planned_tools=step.tools,
                                step_messages=messages,
                                status="failed",
                                error=notice,
                            ),
                        )
                        self._set_planned_final_text(graph_request, notice)
                        return {
                            "messages": self._select_visible_planned_messages(
                                [*collected_output_messages, *messages, AIMessage(content=notice)], summary_ran=False
                            )
                        }

                    while not step_finished:
                        try:
                            restore_max_tokens = False
                            saved_max_tokens = getattr(llm, "max_tokens", None)
                            saved_request_max_tokens = getattr(graph_request, "max_output_tokens", None)
                            try:
                                step_started = monotonic_ms()
                                step_payload["messages"] = await self._prepare_messages_for_llm(
                                    list(step_payload.get("messages") or []),
                                    graph_request,
                                    tools=active_tools,
                                )
                                long_output = 8000 if "generate_attachment_file" in (step.tools or []) else 0
                                if long_output:
                                    try:
                                        current_limit = int(saved_max_tokens or 0)
                                    except (TypeError, ValueError):
                                        current_limit = 0
                                    if current_limit < long_output:
                                        llm.max_tokens = long_output
                                        restore_max_tokens = True
                                    try:
                                        request_limit = int(saved_request_max_tokens or 0)
                                    except (TypeError, ValueError):
                                        request_limit = 0
                                    if request_limit < long_output:
                                        graph_request.max_output_tokens = long_output
                                        restore_max_tokens = True
                                deep_config["configurable"]["_planned_followup_steps"] = bool(pending_steps)
                                step_config = deep_config
                                if recovery_scope:
                                    step_config = {**deep_config, "configurable": {**deep_config["configurable"], **recovery_scope}}
                                with bind_planned_step_index(step_index, config), isolated_child_callback_context():
                                    step_result = await deep_agent.ainvoke(step_payload, config=step_config)
                            finally:
                                if restore_max_tokens:
                                    llm.max_tokens = saved_max_tokens
                                    graph_request.max_output_tokens = saved_request_max_tokens
                                log_stage_timing(
                                    "plan_step",
                                    elapsed_ms(step_started),
                                    thread_id=missing_params_thread_id,
                                    step_index=step_index,
                                    tool_count=len(step.tools or []),
                                )
                        except Exception as step_exc:
                            if recovery_action:
                                return await _end_step_with_notice([], unresolved_notice)
                            if revise_job:
                                return await _end_step_with_notice([], _job_card_notice())
                            if job_confirmation_nudged or script_step:
                                return await _end_step_with_notice([], "未收到脚本确认卡回执或作业结果，执行情况需在作业记录中核对。")
                            if discovery_nudged:
                                return await _end_step_with_notice([], discovery_notice)
                            graph_protection = type(step_exc).__name__ == "GraphRecursionError"
                            if graph_protection and (not ppt_authoring or ppt_recursion_nudged):
                                task_id = _submitted_script_job(collected_output_messages, script_tools)
                                notice = f"请按作业 #{task_id} 核对实际状态。" if task_id else "已提交的作业请按原作业号核对。"
                                return await _end_step_with_notice([], f"执行图达到运行保护，当前步骤尚未完成。{notice}")
                            failure = f"步骤“{step.objective}”执行异常 {exception_content(step_exc) or type(step_exc).__name__}"
                            if is_llm_upstream_error(step_exc):
                                raise
                            if graph_protection:
                                ppt_recursion_nudged = True
                                deep_config["recursion_limit"] = PPT_AUTHORING_RECURSION_LIMIT
                                logger.warning("ppt-master 步骤达到递归上限，改为直接导出已有页面")
                                step_payload = {
                                    **step_payload,
                                    "messages": list(step_payload.get("messages") or [])
                                    + [
                                        _internal_message(
                                            "递归上限到了。不要重写页面，不要运行 attribution_guard.py，不要 project_manager init，"
                                            "不要 ls，不要 python -c，不要 text_measure，不要 svg_quality_checker。"
                                            "svg_output 里已有的 SVG 就是成稿。只执行一次 "
                                            "python /skills/ppt-master/scripts/svg_to_pptx.py projects/<工程名> --quick-generate。"
                                        )
                                    ],
                                }
                                continue
                            # 上下文溢出：不带着全量工具目录重规划，但压缩上下文后继续后续步骤。
                            if is_context_size_error(step_exc):
                                logger.warning(
                                    "DeepAgent 步骤因上下文窗口不足失败，跳过当前步并继续后续步骤: %s",
                                    failure,
                                )
                                _append_completed(
                                    CompletedExecutionStep(
                                        objective=step.objective,
                                        result="本步骤因模型上下文窗口不足未能执行。",
                                    )
                                )
                                await _emit_step_boundary(
                                    "planned_execution_step",
                                    _step_end_payload(
                                        step_index=step_index,
                                        total_steps=total_steps,
                                        objective=step.objective,
                                        planned_tools=list(step.tools),
                                        step_messages=[],
                                        status="skipped_context_overflow",
                                    ),
                                )
                                agent_state = _compact_agent_state_with_summaries(overflow=True)
                                step_finished = True
                                break
                            if is_missing_tool_params_failure(failure):
                                if missing_params_nudged:
                                    logger.warning(
                                        MISSING_PARAMS_ABORT_LOG,
                                        *_missing_params_log_args(step.objective, missing_params_thread_id),
                                    )
                                    _append_completed(
                                        CompletedExecutionStep(
                                            objective=step.objective,
                                            result="缺少必要查询参数，已停止替代排查。",
                                        )
                                    )
                                    await _emit_step_boundary(
                                        "planned_execution_step",
                                        _step_end_payload(
                                            step_index=step_index,
                                            total_steps=total_steps,
                                            objective=step.objective,
                                            planned_tools=list(step.tools),
                                            step_messages=[],
                                            status="missing_params",
                                        ),
                                    )
                                    agent_state = _compact_agent_state_with_summaries(overflow=False)
                                    step_finished = True
                                    break
                                missing_params_nudged = True
                                logger.debug(
                                    MISSING_PARAMS_NUDGE_LOG,
                                    *_missing_params_log_args(step.objective, missing_params_thread_id),
                                )
                                step_payload = {
                                    **agent_state,
                                    "messages": list(agent_state.get("messages") or [])
                                    + [_internal_message(auto_instruction if not can_ask else MISSING_PARAMS_CHOICE_HINT)],
                                }
                                continue
                            if is_non_replanable_tool_failure(failure):
                                await _abort_unrecoverable_step(failure)
                                break
                            return await _end_step_with_notice([], failure)

                        result_messages = list(step_result.get("messages") or [])
                        step_messages = result_messages[len(step_payload["messages"]) :]
                        remember_planned_tool_steps(config, step_index, step_messages)
                        if skill_package_rewrite_pending(graph_request):
                            if not rewrite_nudged:
                                rewrite_nudged = True
                                agent_state = step_result
                                step_payload = {
                                    **agent_state,
                                    "messages": list(agent_state.get("messages") or []) + [_internal_message(skill_package_rewrite_nudge())],
                                }
                                continue
                            rewrite_blocked = True
                            step_messages = [*step_messages, AIMessage(content=skill_package_rewrite_notice())]
                        if not (selected_target or replay or revise_job or messages_include_terminal_choice(step_messages)):
                            if recovery_scope.get("_job_target_selection_step") and not _submitted_script_job(
                                [*collected_output_messages, *step_messages], job_target_actions
                            ):
                                notice = unavailable_target_notice(step_messages)
                                if notice:
                                    return await _end_step_with_notice(step_messages, notice)
                            if can_ask and job_target_actions.intersection(step.tools) and not is_script_text_only_request(planning_question):
                                evidence = [*collected_output_messages, *step_messages]
                                invoked = set(tools_invoked_in_step(step_messages))
                                if target_operation:
                                    invoked &= job_scope_tools
                                # 查到目标后先给动作工具正常起草的机会。只读清单后停在文字时才补选目标。
                                if invoked <= INVENTORY_TOOLS and not job_target_actions.intersection(tools_invoked_in_step(evidence)):
                                    picker = finalize_listed_target_choice(evidence, deep_config)
                                    if picker is not None:
                                        if not messages_include_terminal_choice([picker]):
                                            return await _end_step_with_notice(step_messages, picker.content)
                                        step_messages.append(picker)
                        if can_ask and messages_include_terminal_choice(step_messages):
                            if pending_steps and _messages_have_successful_query(step_messages):
                                step_messages = [
                                    message
                                    for message in step_messages
                                    if not (
                                        isinstance(message, ToolMessage)
                                        and message.name == "request_user_choice"
                                        and isinstance(message.artifact, dict)
                                        and message.artifact.get("opspilot_terminal_choice")
                                    )
                                ]
                            else:
                                _collect_output_messages(step_messages)
                                pending_steps.clear()
                                choice_stopped = True
                                _append_completed(
                                    CompletedExecutionStep(
                                        objective=step.objective,
                                        result="已向用户发出选择，本轮结束。",
                                    )
                                )
                                await _emit_step_boundary(
                                    "planned_execution_step",
                                    _step_end_payload(
                                        step_index=step_index,
                                        total_steps=total_steps,
                                        objective=step.objective,
                                        planned_tools=list(step.tools),
                                        step_messages=step_messages,
                                        status="awaiting_user_choice",
                                    ),
                                )
                                step_finished = True
                                break
                        if deep_config["configurable"]["_opspilot_recover_reference"]:
                            receipts = [msg for msg in step_messages if isinstance(msg, ToolMessage) and isinstance(msg.artifact, dict)]
                            failed_ref = next(
                                (msg for msg in receipts if msg.name in step.tools and msg.artifact.get("resource_lookup_source")), None
                            )
                            if recovery_action:
                                source = recovery_scope["_opspilot_target_lookup_source"]
                                resource = tool_by_name[recovery_action].metadata["consumes_resource"]
                                ids = {
                                    msg.artifact["resolved_target_id"]
                                    for msg in receipts
                                    if _produced_resource(msg) == resource
                                    and msg.artifact.get("resolved_target_source") == source
                                    and msg.artifact.get("resolved_target_id")
                                }
                                if len(ids) != 1 or "_opspilot_target_lookup_id" in recovery_scope:
                                    return await _end_step_with_notice(step_messages, unresolved_notice)
                                recovery_scope["_opspilot_target_lookup_id"] = ids.pop()
                                active_tools[:] = [tool_by_name[recovery_action]]
                                guidance = f"已在原来源核实唯一目标。使用该条目的 id，按原任务调用 {recovery_action} 重新起草原作业，等待新确认卡。"
                            elif failed_ref:
                                recovery_action = failed_ref.name
                                resource = (getattr(tool_by_name[recovery_action], "metadata", None) or {}).get("consumes_resource")
                                active_tools[:] = [tool_by_name[name] for name, kind in discovery_kinds.items() if kind == resource]
                                if not active_tools:
                                    return await _end_step_with_notice(step_messages, unresolved_notice)
                                recovery_scope["_opspilot_target_lookup_source"] = failed_ref.artifact["resource_lookup_source"]
                                guidance = "作业目标未核实。现在只使用已授权的同来源资源查询工具。" "用用户提供的名称、IP 或编号查找；缺少标识时列清单，不能自行替换目标。"
                            if recovery_action:
                                visibility_middleware.include_always_visible = False
                                _collect_output_messages(
                                    [msg for msg in step_messages if isinstance(msg, ToolMessage) or getattr(msg, "tool_calls", None)]
                                )
                                step_payload = {**step_result, "messages": [*result_messages, _internal_message(guidance)]}
                                continue
                        published_attachment = attachment_finish.enabled and attachment_step_produced_file(step_messages)
                        if not replay and planned_scripts:
                            prior_job = _submitted_script_job(collected_output_messages, script_tools)
                            current_job = _submitted_script_job(step_messages, planned_scripts)
                            invoked = tools_invoked_in_step(step_messages)
                            attempted_scripts = planned_scripts.intersection(invoked) or any(
                                call["name"] in planned_scripts for msg in step_messages if isinstance(msg, AIMessage) for call in msg.tool_calls
                            )
                            draft_question = any(
                                is_unissued_job_confirmation(text, planning_question) for text in self._iter_planned_assistant_text(step_messages)
                            )
                            if job_confirmation_nudged:
                                return await _end_step_with_notice(step_messages, _job_card_notice(current_job or prior_job))
                            if (revise_job or draft_question) and (current_job or prior_job):
                                return await _end_step_with_notice(step_messages, _job_card_notice(current_job or prior_job))
                            missing_call = not invoked and not attempted_scripts and not is_script_text_only_request(planning_question)
                            if (
                                can_ask
                                and JOB_TOOL in planned_scripts
                                and not attempted_scripts
                                and (revise_job or draft_question or (script_step and missing_call and selected_target and not prior_job))
                            ):
                                job_confirmation_nudged = True
                                active_tools[:] = [tool_by_name[JOB_TOOL]]
                                visibility_middleware.include_always_visible = False
                                _collect_output_messages(
                                    [msg for msg in step_messages if isinstance(msg, ToolMessage) or getattr(msg, "tool_calls", None)]
                                )
                                prompt = "根据用户的修改意见和原提案生成新的作业确认卡。" if revise_job else "使用已核实的目标和原始任务生成真实的脚本确认卡。"
                                nudge = _internal_message(f"本步没有脚本执行结果。现在调用 {JOB_TOOL}，{prompt}等候用户选择。")
                                step_payload = {**step_result, "messages": [*result_messages, nudge]}
                                continue
                            if missing_call:
                                notice = _job_card_notice(prior_job) if prior_job else "本步尚未执行作业，没有可报告的目标状态。"
                                return await _end_step_with_notice(step_messages, notice)
                        step_receipts = latest_tool_receipts(step_messages)
                        if not published_attachment and step_has_unasked_missing_params(step_messages):
                            if missing_params_nudged:
                                logger.warning(
                                    MISSING_PARAMS_ABORT_LOG,
                                    *_missing_params_log_args(step.objective, missing_params_thread_id),
                                )
                                _collect_output_messages(_without_substitute_plan_text(step_messages))
                                _append_completed(
                                    CompletedExecutionStep(
                                        objective=step.objective,
                                        result="缺少必要查询参数，已停止替代排查。",
                                    )
                                )
                                await _emit_step_boundary(
                                    "planned_execution_step",
                                    _step_end_payload(
                                        step_index=step_index,
                                        total_steps=total_steps,
                                        objective=step.objective,
                                        planned_tools=list(step.tools),
                                        step_messages=step_messages,
                                        status="missing_params",
                                    ),
                                )
                                agent_state = _compact_agent_state_with_summaries(overflow=False)
                                step_finished = True
                                break
                            missing_params_nudged = True
                            logger.debug(
                                MISSING_PARAMS_NUDGE_LOG,
                                *_missing_params_log_args(step.objective, missing_params_thread_id),
                            )
                            agent_state = step_result
                            step_payload = {
                                **agent_state,
                                "messages": list(agent_state.get("messages") or [])
                                + [_internal_message(auto_instruction if not can_ask else MISSING_PARAMS_CHOICE_HINT)],
                            }
                            continue
                        if ppt_authoring and ppt_run is not None:
                            exported, page_count = await asyncio.to_thread(inspect_ppt_run, ppt_run, sandbox=python_sandbox)
                            if exported:
                                setattr(graph_request, "_ppt_export_ready", True)
                            elif page_count < 3 and ppt_write_nudged < 1:
                                ppt_write_nudged += 1
                                nudge = (
                                    "还没有足够的页面。不要读说明，不要列大纲，不要 ls，不要 python -c，不要 --help，不要 init。"
                                    "立刻用 write_file 把每一页 SVG 写到 /ppt-workspace/projects/<工程名>/svg_output/。写完就停止，平台会导出 pptx。"
                                )
                                agent_state = step_result
                                step_payload = {
                                    **agent_state,
                                    "messages": list(agent_state.get("messages") or []) + [_internal_message(nudge)],
                                }
                                continue
                            elif page_count == 0 and ppt_write_nudged < 2:
                                ppt_write_nudged += 1
                                nudge = (
                                    "还没有可导出的页面。不要读说明，不要列大纲，不要 ls，不要 python -c，不要 --help，不要 init。"
                                    "立刻用 write_file 把每一页 SVG 写到 /ppt-workspace/projects/<工程名>/svg_output/。写完就停止，平台会导出 pptx。"
                                )
                                agent_state = step_result
                                step_payload = {
                                    **agent_state,
                                    "messages": list(agent_state.get("messages") or []) + [_internal_message(nudge)],
                                }
                                continue
                            export_status = "exported" if exported else await asyncio.to_thread(settle_ppt_export, ppt_run, sandbox=python_sandbox)
                            if export_status == "exported":
                                setattr(graph_request, "_ppt_export_ready", True)
                            elif ppt_write_nudged < 2:
                                ppt_write_nudged += 1
                                if export_status == "compile_failed":
                                    nudge = "页面 SVG 还不能导出。不要 ls，不要 python -c，不要 --help。用 write_file 重写无法解析的页面，写完就停止。"
                                else:
                                    nudge = (
                                        "还没有可导出的页面。不要读说明，不要列大纲，不要 ls，不要 python -c，不要 --help，不要 init。"
                                        "立刻用 write_file 把每一页 SVG 写到 /ppt-workspace/projects/<工程名>/svg_output/。写完就停止，平台会导出 pptx。"
                                    )
                                agent_state = step_result
                                step_payload = {
                                    **agent_state,
                                    "messages": list(agent_state.get("messages") or []) + [_internal_message(nudge)],
                                }
                                continue
                            else:
                                notice = "页面已经写好，但导出没有生成 pptx。" if export_status == "compile_failed" else "页面 SVG 没有写出来，所以没有导出 pptx。"
                                setattr(graph_request, "_ppt_user_notice", notice)
                                _collect_output_messages(step_messages + [AIMessage(content=notice)])
                                _append_completed(CompletedExecutionStep(objective=step.objective, result=notice))
                                pending_steps.clear()
                                await _emit_step_boundary(
                                    "planned_execution_step",
                                    _step_end_payload(
                                        step_index=step_index,
                                        total_steps=total_steps,
                                        objective=step.objective,
                                        planned_tools=list(step.tools),
                                        step_messages=step_messages,
                                        status="failed",
                                        error=notice,
                                    ),
                                )
                                step_finished = True
                                break
                        artifact_ready = published_attachment or getattr(graph_request, "_ppt_export_ready", False)
                        if artifact_ready:
                            limit_kind = ""
                        else:
                            limit_kind = detect_limit_kind(step_messages)
                        if limit_kind and one_way_reply:
                            return {"messages": [AIMessage(content="本次任务已达执行上限，未能完成。")]}
                        if limit_kind:
                            summary = _step_summary_for_limit_continue(step_messages)
                            question_text, tool_message = await ask_limit_continue(
                                kind=limit_kind,
                                step_objective=step.objective,
                                config=config,
                                messages=result_messages,
                                summary=summary,
                            )
                            _collect_output_messages(step_messages + [tool_message, AIMessage(content=question_text)])
                            _append_completed(CompletedExecutionStep(objective=step.objective, result=summary))
                            pending_steps.clear()
                            choice_stopped = True
                            agent_state = step_result
                            await _emit_step_boundary(
                                "planned_execution_step",
                                _step_end_payload(
                                    step_index=step_index,
                                    total_steps=total_steps,
                                    objective=step.objective,
                                    planned_tools=list(step.tools),
                                    step_messages=step_messages,
                                    status=f"limited_{limit_kind}",
                                ),
                            )
                            step_finished = True
                            break

                        failures = []
                        fresh_reads = []
                        unrecoverable_failure = False
                        if not artifact_ready:
                            for arguments, receipt in step_receipts:
                                content = receipt.content
                                if is_undelivered_slice(content):
                                    continue
                                unrecoverable = is_non_replanable_tool_failure(content, receipt.status)
                                if unrecoverable or is_tool_result_failure(content, receipt.status):
                                    failures.append((arguments, receipt))
                                    unrecoverable_failure |= unrecoverable
                                elif (_produced_resource(receipt) or _read_only_detail(receipt)) and content and not is_control_guidance(content):
                                    read_key = tool_receipt_fingerprint(arguments, receipt)
                                    if read_key not in observed_reads:
                                        observed_reads.add(read_key)
                                        fresh_reads.append(receipt)
                        failure = "\n".join(f"工具 {receipt.name or '未知工具'} 执行失败: {str(receipt.content)[:800]}" for _, receipt in failures)[:1600]
                        agent_state = step_result
                        if k8s_target_lookup_exhausted_from_messages(step_messages):
                            _collect_output_messages(step_messages)
                            remaining_steps = drop_k8s_followup_steps_after_unresolved_target(pending_steps)
                            require_formatted_report = True
                            logger.info(
                                "DeepAgent k8s 目标反查已收口，跳过后续需 namespace 步骤 dropped=%s",
                                len(pending_steps) - len(remaining_steps),
                            )
                            _append_completed(
                                CompletedExecutionStep(
                                    objective=step.objective,
                                    result=_step_summary(step_messages) or "当前集群无法定位该告警对象。",
                                )
                            )
                            pending_steps = remaining_steps
                            agent_state = _compact_agent_state_with_summaries(overflow=False)
                            await _emit_step_boundary(
                                "planned_execution_step",
                                _step_end_payload(
                                    step_index=step_index,
                                    total_steps=total_steps,
                                    objective=step.objective,
                                    planned_tools=list(step.tools),
                                    step_messages=step_messages,
                                    status="target_unresolved",
                                ),
                            )
                            step_finished = True
                            break
                        if failure:
                            if not replay and planned_scripts and (submitted_job := _submitted_script_job(step_messages, script_tools)):
                                return await _end_step_with_notice(step_messages, f"作业 #{submitted_job} 已提交。请查看该作业的执行记录。")
                            if is_context_size_error(failure):
                                _collect_output_messages(step_messages)
                                logger.warning(
                                    "DeepAgent 步骤工具结果提示上下文不足，跳过当前步并继续后续步骤: %s",
                                    failure,
                                )
                                _append_completed(
                                    CompletedExecutionStep(
                                        objective=step.objective,
                                        result="本步骤因模型上下文窗口不足未能完成。",
                                    )
                                )
                                await _emit_step_boundary(
                                    "planned_execution_step",
                                    _step_end_payload(
                                        step_index=step_index,
                                        total_steps=total_steps,
                                        objective=step.objective,
                                        planned_tools=list(step.tools),
                                        step_messages=step_messages,
                                        status="skipped_context_overflow",
                                    ),
                                )
                                agent_state = _compact_agent_state_with_summaries(overflow=True)
                                step_finished = True
                                break
                            if unrecoverable_failure or is_non_replanable_tool_failure(failure):
                                _collect_output_messages(step_messages)
                                await _abort_unrecoverable_step(failure, extra_messages=step_messages)
                                break
                            failure_keys = {tool_receipt_fingerprint(args, receipt, failed=True) for args, receipt in failures}
                            if failure_keys <= replanned_failures and not fresh_reads:
                                return await _end_step_with_notice(step_messages, f"已收到相同的失败回执，当前没有新的执行依据。\n\n{failure}")
                            if failed_recovery_started is None:
                                failed_recovery_started = monotonic_ms()
                            elif elapsed_ms(failed_recovery_started) >= PLANNER_LLM_TIMEOUT_SECONDS * 1000:
                                return await _end_step_with_notice(step_messages, f"连续排查仍未解决错误，已达到本轮恢复时限。\n\n{failure}")
                            replanned_failures.update(failure_keys)
                            _collect_output_messages(step_messages)
                            latest_evidence = failure
                            attempted = "\n".join(f"{receipt.name} {args[:240]}" for args, receipt in failures if args)[:600]
                            if attempted:
                                latest_evidence += f"\n对应的工具参数：\n{attempted}"
                            if fresh_reads:
                                reads = "\n".join(f"{receipt.name}：{str(receipt.content)[:400]}" for receipt in fresh_reads)[:800]
                                latest_evidence += f"\n本步骤还取得了新的只读回执：\n{reads}"
                            await _replan_remaining(failure, step_messages, latest_evidence)
                            break

                        if "generate_attachment_file" in (step.tools or []) and not attachment_step_produced_file(step_messages):
                            if not attachment_call_nudged:
                                attachment_call_nudged = True
                                agent_state = step_result
                                step_payload = {
                                    **agent_state,
                                    "messages": list(agent_state.get("messages") or [])
                                    + [
                                        _internal_message(
                                            "本步还没有生成新文件。现在调用一次 generate_attachment_file，" "已有沙箱文件时传 sandbox_path，否则把完整文档写入 content。调用成功前不要说已经生成新版本。"
                                        )
                                    ],
                                }
                                continue
                        if USE_SKILLS_TOOL_NAME in (step.tools or []) and not tools_invoked_in_step(step_messages):
                            if not skill_call_nudged:
                                skill_call_nudged = True
                                agent_state = step_result
                                step_payload = {
                                    **agent_state,
                                    "messages": list(agent_state.get("messages") or [])
                                    + [_internal_message("本步还没有调用技能。立刻用 read_file 读取目录中给出的 SKILL.md，再按正文执行。不要把工具调用写进正文。")],
                                }
                                continue
                        tool_results = [msg for msg in step_messages if isinstance(msg, ToolMessage)]
                        if step_receipts:
                            failed_recovery_started = None
                        reused = False
                        if completed_steps and step.tools and not tool_results:
                            prior_reads = {
                                msg.name
                                for msg in collected_output_messages
                                if isinstance(msg, ToolMessage)
                                and msg.status == "success"
                                and (getattr(tool_by_name.get(msg.name), "metadata", None) or {}).get("readOnlyHint") is True
                                and not is_tool_result_failure(msg.content, msg.status)
                            }
                            reused = set(step.tools).issubset(prior_reads)
                        if not tool_results and not reused and not (replay or revise_job):
                            if discovery_nudged:
                                return await _end_step_with_notice(step_messages, discovery_notice)
                            alternatives = _discovery_alternatives(step.tools)
                            if alternatives:
                                discovery_nudged = True
                                active_tools[:] = alternatives
                                visibility_middleware.include_always_visible = False
                                available = "、".join(tool.name for tool in alternatives)
                                nudge = _internal_message(
                                    f"本步没有资源查询回执。当前可用的同类只读查询：{available}。" "在用户指定的来源和筛选范围内调用工具。有明确标识时可以搜索；缺少标识时用清单列出可用资源，不要编造搜索词。"
                                )
                                step_payload = {**step_result, "messages": [*result_messages, nudge]}
                                continue
                        if not replay and not revise_job:
                            if planned_scripts and not current_job and (attempted_scripts or script_step and tool_results):
                                return await _end_step_with_notice(step_messages, "本步未取得脚本作业回执，请核对作业记录后再继续。")
                            if selected_target_notice and not tool_results and not reused and not collected_output_messages:
                                return await _end_step_with_notice(step_messages, selected_target_notice)
                        if not catalog_followup_nudged and catalog_step_needs_followup(
                            step_messages,
                            planning_question,
                            [later.tools for later in pending_steps],
                        ):
                            catalog_followup_nudged = True
                            agent_state = step_result
                            step_payload = {
                                **agent_state,
                                "messages": list(agent_state.get("messages") or [])
                                + [_internal_message(catalog_followup_instruction(step.objective, plan.goal or planning_question))],
                            }
                            continue
                        _collect_output_messages(step_messages)
                        # 仅在本步实际跑过配置分析时提前推进修复闭环，避免列表/诊断步后抢弹选择卡。
                        if "analyze_deployment_configurations" in (step.tools or []):
                            await _maybe_run_repair_workflow()
                        remaining_inventory = drop_alternative_inventory_followups(
                            current_tools=step.tools,
                            pending_steps=pending_steps,
                            messages=step_messages,
                        )
                        if len(remaining_inventory) < len(pending_steps):
                            logger.info(
                                "DeepAgent 资产清单已命中，跳过另一数据源兜底步骤 dropped=%s",
                                len(pending_steps) - len(remaining_inventory),
                            )
                            pending_steps = remaining_inventory
                        lookup_results = tool_results if step.needs_lookup_result else []
                        if not step.needs_lookup_result and not pending_steps:
                            # 遗漏后续步骤时，只复核实际查到且本轮尚未处理的资源。
                            invoked = set(tools_invoked_in_step(collected_output_messages))
                            consumers = {
                                tool.name: kind for tool in tools if (kind := (getattr(tool, "metadata", None) or {}).get("consumes_resource"))
                            }
                            unconsumed = set(consumers.values()) - {consumers[name] for name in invoked if name in consumers}
                            evidence = tool_results
                            if not used_lookup_receipts and tool_results and all(_read_only_detail(msg) for msg in tool_results):
                                # 计划可能先定位资源，再以读取参数或详情收尾。
                                evidence = collected_output_messages
                            lookup_results = [msg for msg in evidence if _produced_resource(msg) in unconsumed]
                        summary_messages = tool_results if lookup_results or any(_produced_resource(msg) for msg in tool_results) else step_messages
                        _append_completed(
                            CompletedExecutionStep(
                                objective=step.objective,
                                result=_step_summary(summary_messages),
                                lookup_source=step.lookup_source,
                                result_resources=tuple(
                                    kind
                                    for msg in lookup_results
                                    if (kind := (getattr(tool_by_name.get(msg.name), "metadata", None) or {}).get("produces_resource"))
                                ),
                            )
                        )
                        # 步间只保留摘要，避免巨型 diagnose/logs 结果拖垮后续步与最终总结。
                        agent_state = _compact_agent_state_with_summaries(overflow=False)
                        await _emit_step_boundary(
                            "planned_execution_step",
                            _step_end_payload(
                                step_index=step_index,
                                total_steps=total_steps,
                                objective=step.objective,
                                planned_tools=list(step.tools),
                                step_messages=step_messages,
                                reused=reused,
                            ),
                        )
                        if lookup_results and not pending_steps and lookup_replan_count < 1:
                            lookup_keys = {
                                tool_receipt_fingerprint(args, receipt)
                                for args, receipt in latest_tool_receipts(collected_output_messages)
                                if receipt in lookup_results
                            }
                            # 查询已成功。只为尚缺的证据再规划一轮。
                            # 专用资源工具用过即排除。没有资源标记的查询工具这一轮还能换参数再查。
                            # 同一轮之后不再因新回执继续重规划，避免网关查询一直追加步骤。
                            invoked = set(tools_invoked_in_step(collected_output_messages))
                            candidates = [tool for tool in tools if tool.name not in invoked or not _resource_bound_tool(tool)]
                            if candidates and lookup_keys - used_lookup_receipts:
                                used_lookup_receipts.update(lookup_keys)
                                lookup_replan_count += 1
                                replan_count += 1
                                await _emit_planned_execution_status("replanning", replan_count=replan_count)
                                replacement = await _plan_after_result(candidates)
                                await _ensure_skill_runtime_for_plan(replacement)
                                pending_steps = list(replacement.steps)
                                total_steps = len(completed_steps) + len(pending_steps)
                                await _emit_planned_execution_status("planned", step_count=total_steps, replan_count=replan_count)
                        step_finished = True

                    if replanned:
                        continue

                attachment_finish.enabled = False
                active_tools.clear()
                clear_planned_step_holder(config)
                visibility_middleware.include_always_visible = False
                limit_middleware.enforce_limits = False
                last_answer = next(
                    (
                        message
                        for message in reversed(collected_output_messages)
                        if isinstance(message, AIMessage) and not message.tool_calls and isinstance(message.content, str) and message.content.strip()
                    ),
                    None,
                )
                if rewrite_blocked:
                    notice = skill_package_rewrite_notice()
                    self._set_planned_final_text(graph_request, notice)
                    if not any(str(getattr(message, "content", "") or "") == notice for message in collected_output_messages):
                        _collect_output_messages([AIMessage(content=notice)])
                    result = {"messages": list(agent_state.get("messages") or [])}
                    final_message = None
                elif choice_stopped:
                    result = {"messages": list(agent_state.get("messages") or [])}
                elif (
                    job_report
                    and replay.receipt is not None
                    and (bound_report := await bind_job_report_receipt(report_scope, job_report, (replay.receipt.artifact or {}).get("task_id")))
                ):
                    report_output = await _finish_job_report(bound_report, receipt=replay.receipt_payload, first_step=len(completed_steps) + 1)
                    _collect_output_messages(report_output)
                    result = {"messages": [*agent_state.get("messages", []), *report_output]}
                elif last_answer and (
                    JOB_TASK_OUTCOME_EVENT in last_answer.response_metadata or last_answer.response_metadata.get(JOB_RECEIPT_ANALYSIS_FINAL) is True
                ):
                    self._set_planned_final_text(graph_request, last_answer.content)
                    result = {"messages": list(agent_state.get("messages") or [])}
                elif ppt_authoring:
                    if sandbox_dir:
                        await self._publish_ppt_master_export(graph_request, prior_attachment_filenames, config, sandbox=python_sandbox)
                    notice = str(getattr(graph_request, "_ppt_user_notice", "") or "")
                    if isinstance(getattr(graph_request, "_ppt_download_event", None), dict):
                        notice = "PPT 已导出，可以下载。"
                    elif not notice and getattr(graph_request, "_ppt_export_ready", False):
                        notice = "PPT 已经生成，但下载登记失败。请确认对象存储可用后再试。"
                    elif not notice:
                        notice = "这次没有导出 pptx。"
                    self._set_planned_final_text(graph_request, notice)
                    _collect_output_messages([AIMessage(content=notice)])
                    result = {"messages": list(agent_state.get("messages") or [])}
                    final_message = None
                else:
                    # 若分析步因上限提前结束，仍要在最终总结前补上修复闭环。
                    await _maybe_run_repair_workflow()
                    completed_text = "\n".join(f"- {step.objective}: {step.result}" for step in completed_steps) or "没有需要执行工具的步骤"
                    repair_already_done = any(
                        getattr(message, "type", "") == "tool" and getattr(message, "name", "") == "generate_repair_report"
                        for message in collected_output_messages
                    )
                    if one_way_reply:
                        final_message = _internal_message(
                            f"原问题：{planning_question}\n已完成步骤及结果：\n{completed_text}\n\n"
                            "现在直接写给企业微信群成员。按实际结果先写结论，再按所问维度分行列出关键数字。"
                            "正文使用短句、加粗或列表，表格留在附件里。文件由通知节点投递。"
                            "只输出一份群通知正文，省略工作进度、内部路径和下载链接。不要继续调用工具。"
                        )
                    elif repair_already_done:
                        final_message = _internal_message(
                            f"工具执行计划目标：{plan.goal or planning_question}\n"
                            f"已完成步骤及结果：\n{completed_text}\n\n"
                            "配置检查报告与修复对比已通过界面卡片展示。"
                            "不要继续调用工具；"
                            "请用一两句告知用户查看上方报告与修复建议，不要重复 Markdown 表格或声称数据被截断。"
                        )
                    elif self._should_skip_planned_summary(
                        collected_output_messages,
                        completed_step_count=len(completed_steps),
                        report_mode=self._planned_report_mode(
                            user_message=planning_question,
                            agent_system_prompt=str(getattr(graph_request, "system_message_prompt", "") or ""),
                        ),
                        require_formatted_report=require_formatted_report,
                    ):
                        result = {"messages": list(agent_state.get("messages") or [])}
                        final_message = None
                    else:
                        final_message = _internal_message(
                            self._planned_summary_prompt(
                                question=planning_question,
                                goal=plan.goal or planning_question,
                                completed_text=completed_text,
                                messages=list(agent_state.get("messages") or []),
                                agent_system_prompt=str(getattr(graph_request, "system_message_prompt", "") or ""),
                            )
                        )
                    if final_message is not None:
                        summary_ran = True
                        final_payload = {
                            **agent_state,
                            "messages": list(agent_state.get("messages") or []) + [final_message],
                        }
                        final_payload["messages"] = await self._prepare_messages_for_llm(
                            list(final_payload.get("messages") or []),
                            graph_request,
                        )
                        summary_started = monotonic_ms()
                        try:
                            with isolated_child_callback_context():
                                result = await deep_agent.ainvoke(
                                    final_payload,
                                    config=deep_config,
                                )
                        finally:
                            log_stage_timing(
                                "planned_summary",
                                elapsed_ms(summary_started),
                                thread_id=missing_params_thread_id,
                                summary_ran=1,
                            )
                        final_messages = list(result.get("messages") or [])
                        _collect_output_messages(final_messages[len(final_payload["messages"]) :])
            except Exception as _await_exc:
                # deepagent 框架层异常(典型:execute 工具撞 sandbox 命令白名单)会把整
                # 个 graph 标 ERROR,LLM 没机会拿到 ToolMessage 写 follow-up。
                # 模型网关 500 / 上下文不足时不要再喂同一上游“解释失败”，避免二次浪费。
                if is_llm_upstream_error(_await_exc):
                    return _llm_upstream_failure_result(_await_exc, failed_stage="planned_execution")
                if is_context_size_error(_await_exc):
                    logger.warning(
                        "DeepAgent 因上下文窗口不足失败，直接返回短提示: %s",
                        exception_content(_await_exc)[:400],
                    )
                    return {
                        "messages": [
                            AIMessage(
                                content=append_exception_content(
                                    "当前模型上下文窗口不足，无法完成本次带工具的诊断。请换用更大上下文的模型，或减少启用的工具类别后再试。",
                                    _await_exc,
                                )
                            )
                        ]
                    }
                try:
                    err_prompt = tool_graph_failure_user_prompt(_await_exc)
                    fallback_messages = await self._prepare_messages_for_llm(
                        original_messages + [HumanMessage(content=err_prompt)],
                        graph_request,
                    )
                    with isolated_child_callback_context():
                        fallback_response = await llm.ainvoke(
                            fallback_messages,
                            config={**config, "callbacks": nested_callbacks},
                        )
                    fallback_text = str(getattr(fallback_response, "content", "") or "").strip()
                    if not fallback_text:
                        fallback_text = tool_graph_failure_plain_text(_await_exc)
                    return {"messages": [AIMessage(content=fallback_text)]}
                except Exception:
                    return {"messages": [AIMessage(content=tool_graph_failure_plain_text(_await_exc))]}
            finally:
                if not str((getattr(graph_request, "extra_config", None) or {}).get(PLANNED_FINAL_TEXT_KEY) or "").strip():
                    self._set_hide_planned_step_text(graph_request, False)
                # 用完即弃：销毁本次运行的一次性技能沙箱目录
                # _cleanup_sandbox 内部有 None 守卫,但这里再写一次防御:
                # sandbox_dir 只在 _build_skill_backend_and_sources 成功返回时
                # 才会被赋值,setup 阶段抛错时这个变量不存在,直接 finally 会 NameError。
                if sandbox_dir:
                    await self._publish_ppt_master_export(graph_request, prior_attachment_filenames, config, sandbox=python_sandbox)
                    self._cleanup_sandbox(sandbox_dir)
                log_stage_timing(
                    "planned_run",
                    elapsed_ms(run_started),
                    thread_id=missing_params_thread_id,
                    step_count=len(completed_steps),
                    replan_count=replan_count,
                    summary_ran=1 if summary_ran else 0,
                )

            if one_way_reply and any("generate_attachment_file" in step.tools for step in plan.steps) and not ppt_authoring:
                if not attachment_step_produced_file(collected_output_messages):
                    raise ValueError("智能体未能生成计划中的附件")

            # 分步执行路径已单独累积对外消息；其余路径仍从最终 state 截取新增消息。
            final_messages = result.get("messages", [])
            if collected_output_messages:
                new_messages = self._select_visible_planned_messages(
                    collected_output_messages,
                    summary_ran=summary_ran,
                )
                new_messages = self._apply_evidence_brief_to_visible_messages(
                    new_messages,
                    question=planning_question,
                    source_messages=collected_output_messages,
                )
                visible_answer = next(
                    (
                        str(getattr(message, "content", "") or "").strip()
                        for message in reversed(new_messages)
                        if isinstance(message, AIMessage)
                        and not getattr(message, "tool_calls", None)
                        and str(getattr(message, "content", "") or "").strip()
                    ),
                    "",
                )
                extra = getattr(graph_request, "extra_config", None) or {}
                already_final = str(extra.get(PLANNED_FINAL_TEXT_KEY) or "").strip() if isinstance(extra, dict) else ""
                if visible_answer and not already_final:
                    self._set_planned_final_text(graph_request, visible_answer)
                if not ppt_authoring:
                    self._set_hide_planned_step_text(graph_request, False)
            else:
                if not final_messages:
                    return {"messages": [AIMessage(content="DeepAgent 未返回任何消息")]}
                input_message_count = len(original_messages)
                new_messages = [
                    message
                    for message in final_messages[input_message_count:]
                    if not (isinstance(message, HumanMessage) and message.additional_kwargs.get("opspilot_planned_execution"))
                ]

            if not new_messages:
                return {"messages": [AIMessage(content="DeepAgent 未产生新的响应")]}

            # 后处理:扫新消息里的 ToolMessage,按 TOOL_RESULT_TO_CAPABILITY 触发
            # report 渲染。这样普通工具(LLM 不需要显式调 Pydantic tool)也能
            # 自动产出结构化报告事件。前端保留模型正文，并按事件到达顺序
            # 追加结构化卡片；同一执行内复用 report_id，避免重复卡片。
            # 深 agent 异步包装节点不在 langchain runnable 回调树里,直接调
            # `dispatch_custom_event` 会因缺 parent run id 静默失败,所以走
            # `adispatch_custom_event` 并把 `config` 传进去,让事件能正确 emit。
            try:

                async def _emit_via_async_config(capability: str, payload: dict):
                    await adispatch_custom_event(capability, payload, config=config)

                self._post_process_tool_results(
                    new_messages,
                    skill_id=getattr(graph_request, "skill_id", None),
                    event_dispatcher=_emit_via_async_config,
                )
                await self._aflush_pending_report_emits()
                # 报告后处理只看本轮新增消息，避免重复派发。
                # 修复状态机必须能看到 analyze ToolMessage：分步执行会在步间把
                # agent_state 压成摘要，final_messages 往往已丢失分析结果；
                # 此时应使用 original + collected_output（含各步工具结果）。
                # 非分步路径 collected 为空，仍回退到 final_messages（含完整历史）。
                repair_history = list(original_messages) + list(collected_output_messages) if collected_output_messages else final_messages
                await self._run_pending_k8s_repair_workflow(
                    repair_history,
                    config,
                    output_messages=collected_output_messages if collected_output_messages else new_messages,
                )
            except Exception:
                # PPR 失败时 re-raise,让上层 langgraph 走正常 ERROR 处理路径
                raise

            # 直接返回新消息列表，让 agui_stream 逐个处理
            # 这样可以实时发送：工具调用 -> 工具结果 -> 最终响应
            return {"messages": new_messages}

        _deep_impl = deep_wrapper_node

        async def _signaled_deep_wrapper(state: Dict[str, Any], config: RunnableConfig) -> Dict[str, Any]:
            from apps.opspilot.services.python_sandbox.attachments import ATTACHMENT_GRANT_KEY, resolve_attachment_grant
            from apps.opspilot.services.python_sandbox.runtime import PythonSandbox

            graph_request = config["configurable"]["graph_request"]
            extra = getattr(graph_request, "extra_config", None) or {}
            grant = extra.get(ATTACHMENT_GRANT_KEY) if isinstance(extra, dict) else getattr(extra, ATTACHMENT_GRANT_KEY, None)
            attachments = await sync_to_async(resolve_attachment_grant, thread_sensitive=True)(grant) if grant else []
            sandbox = PythonSandbox(attachments=attachments)
            config = {
                **config,
                "configurable": {**config.get("configurable", {}), "python_sandbox": sandbox, "sandbox_has_attachments": bool(attachments)},
            }
            try:
                result = await _deep_impl(state, config)
                await publish_node_finished(config)
                return result
            finally:
                try:
                    await asyncio.to_thread(sandbox.close)
                except Exception as exc:
                    logger.warning(
                        "event=python_sandbox_cleanup_failed execution_id=%s failed_stage=cleanup error_type=%s",
                        _bounded_log_field(getattr(graph_request, "thread_id", "") or "-"),
                        type(exc).__name__,
                    )
                await asyncio.to_thread(discard_ppt_run, graph_request)

        graph_builder.add_node(deep_wrapper_name, _signaled_deep_wrapper)
        return deep_wrapper_name
