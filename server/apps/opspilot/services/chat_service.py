import asyncio
import concurrent.futures
import contextvars
import os
import re
import threading
import uuid
from typing import Any, Dict, Tuple

from asgiref.sync import ThreadSensitiveContext

from apps.core.logger import opspilot_logger as logger
from apps.core.mixinx import EncryptMixin
from apps.core.utils.loader import LanguageLoader
from apps.opspilot.metis.llm.chain.report_renderers import strip_phantom_tool_calls
from apps.opspilot.metis.llm.common.job_target_choice import OTHER_JOB_TARGET
from apps.opspilot.metis.llm.common.llm_client_factory import DEFAULT_CHAT_TEMPERATURE, INTERNAL_SAMPLING_TEMPERATURE_KEY, resolve_gateway_temperature
from apps.opspilot.metis.llm.common.llm_error_diagnostics import append_exception_content, exception_content, provider_llm_failure
from apps.opspilot.metis.llm.common.vendor_tls import vendor_skips_ssl_verify
from apps.opspilot.models import LLMModel, SkillTools, SkillTypeChoices
from apps.opspilot.services.builtin_tools import (
    BUILTIN_ACTIVEDIRECTORY_TOOL_NAME,
    BUILTIN_ALERTS_TOOL_NAME,
    BUILTIN_ATTACHMENT_FILE_TOOL_NAME,
    BUILTIN_CMDB_TOOL_NAME,
    BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_NAME,
    BUILTIN_JOB_MGMT_TOOL_NAME,
    BUILTIN_LOG_TOOL_NAME,
    BUILTIN_MLOPS_TOOL_NAME,
    BUILTIN_MONITOR_TOOL_NAME,
    BUILTIN_MSSQL_TOOL_NAME,
    BUILTIN_MYSQL_TOOL_NAME,
    BUILTIN_ORACLE_TOOL_NAME,
    BUILTIN_REDIS_TOOL_NAME,
    IDENTITY_ONLY_BUILTIN_TOOLS,
    build_builtin_activedirectory_runtime_tool,
    build_builtin_alerts_runtime_tool,
    build_builtin_attachment_file_runtime_tool,
    build_builtin_cmdb_runtime_tool,
    build_builtin_conversation_skill_package_runtime_tool,
    build_builtin_job_mgmt_runtime_tool,
    build_builtin_log_runtime_tool,
    build_builtin_mlops_runtime_tool,
    build_builtin_monitor_runtime_tool,
    build_builtin_mssql_runtime_tool,
    build_builtin_mysql_runtime_tool,
    build_builtin_oracle_runtime_tool,
    build_builtin_redis_runtime_tool,
    selected_tools_include_conversation_skill_package,
)
from apps.opspilot.services.caller_identity import CALLER_IDENTITY_CONFIG_KEY
from apps.opspilot.services.chat_request import ChatRequest
from apps.opspilot.services.conversation_skill_package import AUTHORING_EXTRA_KEY, AUTHORING_PROMPT_SUFFIX
from apps.opspilot.services.history_service import history_service
from apps.opspilot.services.llm_context_budget import DEFAULT_CHAT_SCENE_OUTPUT_TOKENS, working_budget_for_model
from apps.opspilot.services.skill_channel_tool_organization import TOOL_ACTOR_KEY, OrganizationChoiceRequired, server_tool_actor_payload
from apps.opspilot.services.skill_memory_service import append_skill_memory_block
from apps.opspilot.services.wiki.active_generation_query_service import ActiveGenerationReadError
from apps.opspilot.services.wiki.chat_material_service import (
    apply_wiki_material_runtime,
    skill_allows_wiki_material_write,
    wiki_grounded_uses_single_model_call,
)
from apps.opspilot.services.wiki.wiki_budget_service import WikiBudgetExceeded, load_wiki_budget_config
from apps.opspilot.services.wiki.wiki_context_service import augment_prompt_with_trace, should_skip_wiki_retrieval
from apps.opspilot.utils.agent_factory import create_agent_instance
from apps.opspilot.utils.auto_mode import normalize_auto_request, set_unattended_flag
from apps.opspilot.utils.pending_question import (
    KIND_USER_CHOICE,
    allows_user_questions,
    consume_pending_question,
    job_confirmation_owner,
    peek_claimed_job_confirmation,
    peek_pending_question,
    resolve_conversation_key,
)
from apps.opspilot.utils.prompt_utils import resolve_skill_params
from apps.opspilot.utils.run_locale import get_run_locale, reset_run_locale, set_run_locale

_REPLY_LANGUAGE_EN = (
    "\n\n[Reply language] The user interface language is English. "
    "Reply in English. Skill instructions, the opening guide, and tool results may be in another language; "
    "the user-facing answer must still be English."
)
_REPLY_LANGUAGE_ZH = "\n\n【回复语言】当前界面语言是简体中文。请用简体中文回复。" "技能说明、引导语和工具结果即使是其他语言，面向用户的回答也必须使用简体中文。"
_REPLY_LANGUAGE_MATCH_USER = "\n\n【回复语言】这是企业微信对话。请按用户本轮消息的语言回复：" "消息中有中文就用简体中文；没有中文就用用户这句本身的语言。" "技能说明、引导语和工具结果即使是其他语言，面向用户的回答也必须与用户这句的语言一致。"


def append_reply_language(prompt: str, locale: str | None, *, match_user_message: bool = False) -> str:
    """按当前页面语言要求智能体回复，不改技能里保存的提示词原文。企微改为跟随用户这句的语言。"""
    if match_user_message:
        return f"{prompt or ''}{_REPLY_LANGUAGE_MATCH_USER}"
    normalized = (locale or "en").replace("_", "-").lower()
    suffix = _REPLY_LANGUAGE_ZH if normalized.startswith("zh") else _REPLY_LANGUAGE_EN
    return f"{prompt or ''}{suffix}"


def _inject_llm_working_budget(chat_kwargs, extra_config, llm_model, *, scene_output_default):
    derived = working_budget_for_model(llm_model, scene_output_default=scene_output_default)
    chat_kwargs["compaction_enabled"] = True
    chat_kwargs["compaction_max_token_threshold"] = derived.compaction_threshold_tokens
    chat_kwargs["message_trim_config"] = {
        "enabled": True,
        "max_single_message_tokens": derived.single_message_tokens,
    }
    chat_kwargs["max_output_tokens"] = derived.output_reserve_tokens
    extra_config["input_working_tokens"] = derived.input_working_tokens
    extra_config["context_window_tokens"] = derived.window_tokens
    return derived


def _truncate_candidate_title(text, limit=60):
    """从回答文本截取候选页标题(首行/前 N 字符)。"""
    if not text:
        return ""
    first_line = (text.strip().splitlines() or [""])[0].strip()
    if not first_line:
        return ""
    return first_line[:limit]


def _maybe_save_answer_as_wiki_candidate(kwargs, chat_result, doc_map):
    """将命中的高价值回答直接写入知识库。

    wiki_save_answer_as_candidate 作为旧调用方的兼容开关保留，但不再创建
    qa_answer_candidate 审批；新调用方可改用 wiki_save_answer。
    """
    if not (kwargs.get("wiki_save_answer") or kwargs.get("wiki_save_answer_as_candidate")):
        return None
    if not chat_result.get("success"):
        return None
    wiki_kb_ids = kwargs.get("wiki_kb_ids") or []
    if not wiki_kb_ids:
        return None
    # 只在 doc_map 中存在 wiki 来源时才保存，避免把非 wiki 回答写入知识库。
    wiki_doc_marker = kwargs.get("wiki_doc_marker", "wiki")
    has_wiki_doc = False
    if isinstance(doc_map, dict):
        for value in doc_map.values():
            if isinstance(value, dict) and value.get("source") == wiki_doc_marker:
                has_wiki_doc = True
                break
    if not has_wiki_doc:
        return None

    from apps.opspilot.models import WikiKnowledgeBase
    from apps.opspilot.services.wiki.cascade_service import cascade
    from apps.opspilot.services.wiki.page_service import save_answer_page

    kb = WikiKnowledgeBase.objects.filter(id=wiki_kb_ids[0]).first()
    if not kb:
        return None
    body = chat_result.get("message", "") or ""
    title = _truncate_candidate_title(body)
    if not title:
        return None
    try:
        page = save_answer_page(
            knowledge_base=kb,
            page_type="qa",
            title=title,
            body=body,
            source_conversation_id=str(kwargs.get("chat_id") or ""),
            source_message_id=str(kwargs.get("message_id") or ""),
            source_channel="chat_service",
            created_by=str(kwargs.get("user") or kwargs.get("username") or ""),
        )
        cascade(kb, [page.id], "qa_answer_save")
        return page
    except Exception:  # noqa: BLE001 - 自动保存失败不应阻塞 chat 主流程
        logger.exception("chat_service 自动保存 Wiki 回答失败")
        return None


def _optional_positive_int(value):
    if value in (None, ""):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


def _wiki_context_options(kwargs):
    options = {}
    if kwargs.get("wiki_retrieval_mode"):
        options["retrieval_mode"] = kwargs["wiki_retrieval_mode"]
    graph_hops = _optional_positive_int(kwargs.get("wiki_graph_hops"))
    if graph_hops is not None:
        options["graph_hops"] = graph_hops
    token_budget = _optional_positive_int(kwargs.get("wiki_token_budget"))
    if token_budget:
        options["token_budget"] = token_budget
    top_k = _optional_positive_int(kwargs.get("wiki_top_k"))
    if top_k:
        options["top_k"] = top_k
    if "force_wiki_grounded" in kwargs:
        options["force_wiki_grounded"] = bool(kwargs.get("force_wiki_grounded"))
    return options


def _attach_wiki_answer_budget(chat_kwargs, extra_config, wiki_budget_trace, derived, *, force_wiki_grounded):
    extra_config["wiki_budget"] = {
        **wiki_budget_trace,
        "max_output_tokens": derived.output_reserve_tokens,
    }
    if not force_wiki_grounded:
        return
    # 强制知识库回答：单次模型调用。图节点在 max_model_calls=1 时不绑定工具。
    budget_config = load_wiki_budget_config()
    route_calls = int((wiki_budget_trace.get("llm_budget") or {}).get("used_calls") or 0)
    remaining_calls = budget_config.qa_max_llm_calls - route_calls
    if remaining_calls <= 0:
        raise WikiBudgetExceeded(
            "wiki_llm_call_budget_exceeded",
            "知识库问答 LLM 调用次数已达到上限",
            details=wiki_budget_trace,
        )
    chat_kwargs["max_steps"] = remaining_calls
    chat_kwargs["max_model_calls"] = 1
    extra_config["wiki_budget"]["remaining_answer_calls"] = remaining_calls


def _invoke_error_locale(kwargs: Dict[str, Any]) -> str:
    """本次调用的页面语言。没有 locale 时用已设置的 run locale，再默认英文。"""
    requested = kwargs.get("locale") if isinstance(kwargs, dict) else None
    if isinstance(requested, str) and requested.strip():
        return requested.strip()
    return get_run_locale() or "en"


def _resolve_agent_execute_timeout() -> int:
    """整轮 agent 执行预算（秒）：覆盖一次 invoke_chat 内的全部多轮 LLM + 工具调用。

    优先 AGENT_EXECUTE_TIMEOUT；兼容旧的 LLM_INVOKE_TIMEOUT；默认 300。
    单次 LLM 调用超时仍由 LLM_INVOKE_TIMEOUT 控制（见 llm_client_factory），二者解耦。
    """
    return int(os.getenv("AGENT_EXECUTE_TIMEOUT") or os.getenv("LLM_INVOKE_TIMEOUT") or "300")


def _is_eventlet_environment() -> bool:
    """检测当前进程是否运行在 eventlet monkey patch 环境中。"""
    try:
        import eventlet.patcher

        return bool(eventlet.patcher.is_monkey_patched("socket"))
    except Exception:
        return False


def _cancel_all_tasks(loop: asyncio.AbstractEventLoop) -> None:
    """取消事件循环中所有待处理的任务，确保资源正确释放。"""
    to_cancel = asyncio.all_tasks(loop)
    if not to_cancel:
        return
    for task in to_cancel:
        task.cancel()
    loop.run_until_complete(asyncio.gather(*to_cancel, return_exceptions=True))


class ChatService:
    """处理聊天核心功能的服务"""

    @staticmethod
    def chat(kwargs: Dict[str, Any]) -> Dict[str, Any]:
        """
        处理聊天请求，并返回带引用知识的回复内容

        Args:
            kwargs: 包含聊天所需参数的字典

        Returns:
            包含回复内容和引用知识的字典
        """
        data, _doc_map, _title_map = ChatService.invoke_chat(kwargs)
        return {"content": data["message"], "citing_knowledge": []}

    @staticmethod
    def invoke_chat(kwargs: Dict[str, Any], *, execution_timeout_seconds: int | None = None) -> Tuple[Dict, Dict, Dict]:
        """
        调用聊天服务并处理结果

        Args:
            kwargs: 包含聊天所需参数的字典

        Returns:
            处理后的数据、文档映射和标题映射
        """
        # 将原始 kwargs 一次性解析为类型化的 ChatRequest（容忍未知键），
        # 缺失的可选键使用其默认值，缺失的必需键给出清晰错误（仍为 KeyError 子类）。
        request = ChatRequest.from_kwargs(kwargs)
        wiki_kb_ids = kwargs.get("wiki_kb_ids") or []

        llm_model = LLMModel.objects.get(id=request.llm_model)
        show_think = False
        skill_type = request.skill_type
        # 与历史行为一致：在转发给 format_chat_server_kwargs 之前从原始 dict 中移除这些键。
        kwargs.pop("show_think", False)
        kwargs.pop("group", 0)

        # 处理用户消息和图片
        try:
            chat_kwargs, doc_map, title_map = ChatService.format_chat_server_kwargs(
                kwargs,
                llm_model,
            )
        except (WikiBudgetExceeded, ActiveGenerationReadError) as exc:
            return (
                {
                    "message": str(exc),
                    "success": False,
                    "error": str(exc),
                    "error_type": type(exc).__name__,
                    "error_code": exc.code,
                    "error_details": exc.details,
                    "total_tokens": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "browser_steps": [],
                },
                {},
                {},
            )

        token = set_run_locale(chat_kwargs.get("locale") or "en")
        try:
            _agent_timeout = execution_timeout_seconds if execution_timeout_seconds is not None else _resolve_agent_execute_timeout()
            graph, request = create_agent_instance(skill_type, chat_kwargs)

            if _is_eventlet_environment():
                raise RuntimeError("当前 Celery worker 使用 eventlet 池，不支持异步执行，请改用 --pool threads 或 solo")

            # 调用 agent 的 execute 方法（非流式同步执行）
            # 在独立 daemon 线程中创建全新事件循环来执行异步代码，避免与 ASGI
            # 主事件循环交互导致死锁；超时后调用方立即返回，后台线程结束时
            # 仍会清理本线程 Django 连接（CONN_MAX_AGE=0 下避免 idle 驻留）。
            from django.db import close_old_connections

            timed_out_holder = {"value": False}
            worker_result: Dict[str, Any] = {}
            worker_done = threading.Event()

            async def _execute_graph():
                # 外层同步调用可能占着全局/请求线程池等待本轮结束。
                # 本轮 ORM 桥接使用独立单线程池，退出时由上下文回收。
                async with ThreadSensitiveContext(), asyncio.timeout(execution_timeout_seconds):
                    return await graph.execute(request)

            def _run_in_new_loop():
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                close_old_connections()
                try:
                    return loop.run_until_complete(_execute_graph())
                finally:
                    try:
                        if not loop.is_closed() and not timed_out_holder["value"]:
                            _cancel_all_tasks(loop)
                            loop.run_until_complete(loop.shutdown_asyncgens())
                            loop.run_until_complete(loop.shutdown_default_executor())
                        elif not loop.is_closed():
                            # 超时路径：不 wait 默认 executor；旁路 ORM 连接由
                            # run_with_db_cleanup / 工具包装负责。
                            executor = getattr(loop, "_default_executor", None)
                            if executor is not None:
                                executor.shutdown(wait=False, cancel_futures=True)
                                loop._default_executor = None
                    except Exception:
                        pass
                    try:
                        if not loop.is_closed():
                            loop.close()
                    except Exception:
                        pass
                    close_old_connections()

            def _worker():
                try:
                    worker_result["response"] = _run_in_new_loop()
                except BaseException as exc:  # noqa: BLE001 — 原样传回调用方
                    worker_result["error"] = exc
                finally:
                    worker_done.set()

            # 整轮 agent 执行预算（含多轮 LLM + 工具调用），独立于单次 LLM 调用超时
            # 只传递本轮语言，不复制调用方的执行器上下文；调用方可能正在
            # sync_to_async 的单线程中等待本线程返回。
            worker_context = contextvars.Context()
            worker_context.run(set_run_locale, chat_kwargs.get("locale") or "en")
            worker = threading.Thread(
                target=worker_context.run,
                args=(_worker,),
                name="opspilot-invoke-chat",
                daemon=True,
            )
            worker.start()
            if not worker_done.wait(timeout=_agent_timeout):
                timed_out_holder["value"] = True
                # Python 无法强制终止已运行的线程；调用方立即返回。
                # daemon 线程在进程退出时不阻塞；若进程仍存活，线程结束时会
                # 走 _run_in_new_loop.finally 清理本线程 DB 连接。
                raise concurrent.futures.TimeoutError()
            if "error" in worker_result:
                raise worker_result["error"]
            response = worker_result["response"]

            # 构建返回结果
            result = {
                "message": response.message,
                "success": True,
                "total_tokens": response.total_tokens,
                "prompt_tokens": response.prompt_tokens,
                "completion_tokens": response.completion_tokens,
                "llm_call_count": response.llm_call_count,
                "token_usage_calls": response.token_usage_calls,
                "finish_reason": response.finish_reason,
                "output_truncated": response.output_truncated,
                "browser_steps": response.browser_steps,
            }

            if wiki_kb_ids and response.output_truncated:
                result["warning_code"] = "wiki_answer_output_truncated"
                result["warning"] = "回答已达到输出 token 上限，内容可能被截断"
                result["message"] = f"{result['message']}\n\n> 回答已达到输出 token 上限，内容可能被截断"
            # 处理内容（可选隐藏思考过程）
            if not show_think:
                content = re.sub(r"<think>.*?</think>", "", result["message"], flags=re.DOTALL).strip()
                result["message"] = content

            # 抹掉 LLM 幻觉的 phantom <tool_call> 文本
            # 流式 agui_stream 路径已在 _handle_chat_model_stream_content /
            # _handle_chat_model_end_event 中 strip,这里是非流式 invoke_chat 路径
            # 的兜底,避免漏到 wiki 候选/调用方。
            if result.get("message"):
                result["message"] = strip_phantom_tool_calls(result["message"])

            # 自动落候选:在 chat 完成后,如果 kwargs 标记保存且有 wiki 引用,把回答落为待审核候选页
            saved_page = _maybe_save_answer_as_wiki_candidate(kwargs, result, doc_map)
            if saved_page is not None:
                result["saved_wiki_candidate_id"] = saved_page.id

            return result, doc_map, title_map

        except concurrent.futures.TimeoutError:
            # 整轮 agent 执行超时，调用方已放弃等待
            logger.error(f"invoke_chat agent 执行超时（>{_agent_timeout}s）: skill_type={skill_type}")
            loader = LanguageLoader(app="opspilot", default_lang=_invoke_error_locale(kwargs))
            template = loader.get("error.llm_timeout") or "Agent execution timed out (>{seconds}s). Please try again later."
            try:
                message = str(template).format(seconds=_agent_timeout)
            except (KeyError, ValueError):
                message = str(template)
            return (
                {
                    "message": message,
                    "success": False,
                    "error_type": "TimeoutError",
                    "error": f"agent execute timeout after {_agent_timeout}s",
                    "total_tokens": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "browser_steps": [],
                },
                doc_map,
                title_map,
            )

        except OrganizationChoiceRequired:
            raise
        except Exception as e:
            # 记录详细的异常信息以便排查问题
            logger.exception(f"invoke_chat 执行失败: skill_type={skill_type}, error={str(e)}")

            loader = LanguageLoader(app="opspilot", default_lang=_invoke_error_locale(kwargs))
            message = loader.get("error.agent_execution_failed") or f"Agent execution failed: {exception_content(e) or type(e).__name__}"
            if provider_llm_failure(e):
                message = append_exception_content(message, e)
            return (
                {
                    "message": message,
                    "success": False,
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "total_tokens": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "browser_steps": [],
                },
                doc_map,
                title_map,
            )
        finally:
            reset_run_locale(token)

    @staticmethod
    def _process_tools_and_extra_config(kwargs, chat_kwargs, extra_config):  # noqa: C901
        """处理工具配置和 extra_config 构建"""
        selected_tools = kwargs.get("tools", [])
        selected_builtin_kwargs = {}
        builtin_tool_names = {
            BUILTIN_ATTACHMENT_FILE_TOOL_NAME: None,
            BUILTIN_MONITOR_TOOL_NAME: None,
            BUILTIN_CMDB_TOOL_NAME: None,
            BUILTIN_ALERTS_TOOL_NAME: None,
            BUILTIN_LOG_TOOL_NAME: None,
            BUILTIN_REDIS_TOOL_NAME: None,
            BUILTIN_MYSQL_TOOL_NAME: None,
            BUILTIN_ORACLE_TOOL_NAME: None,
            BUILTIN_MSSQL_TOOL_NAME: None,
            BUILTIN_ACTIVEDIRECTORY_TOOL_NAME: None,
            BUILTIN_MLOPS_TOOL_NAME: None,
            BUILTIN_JOB_MGMT_TOOL_NAME: None,
            BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_NAME: None,
        }
        builtin_builders = {
            BUILTIN_ATTACHMENT_FILE_TOOL_NAME: build_builtin_attachment_file_runtime_tool,
            BUILTIN_MONITOR_TOOL_NAME: build_builtin_monitor_runtime_tool,
            BUILTIN_CMDB_TOOL_NAME: build_builtin_cmdb_runtime_tool,
            BUILTIN_ALERTS_TOOL_NAME: build_builtin_alerts_runtime_tool,
            BUILTIN_LOG_TOOL_NAME: build_builtin_log_runtime_tool,
            BUILTIN_REDIS_TOOL_NAME: build_builtin_redis_runtime_tool,
            BUILTIN_MYSQL_TOOL_NAME: build_builtin_mysql_runtime_tool,
            BUILTIN_ORACLE_TOOL_NAME: build_builtin_oracle_runtime_tool,
            BUILTIN_MSSQL_TOOL_NAME: build_builtin_mssql_runtime_tool,
            BUILTIN_ACTIVEDIRECTORY_TOOL_NAME: build_builtin_activedirectory_runtime_tool,
            BUILTIN_MLOPS_TOOL_NAME: build_builtin_mlops_runtime_tool,
            BUILTIN_JOB_MGMT_TOOL_NAME: build_builtin_job_mgmt_runtime_tool,
            BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_NAME: build_builtin_conversation_skill_package_runtime_tool,
        }

        selected_tool_ids = [tool["id"] for tool in selected_tools if isinstance(tool.get("id"), int) and tool["id"] > 0]
        # 正 ID 的工具名称以服务端记录为准。查询必须早于密码解密，才能在客户端
        # 伪装 name 时仍先识别 Monitor 并丢弃历史凭据。
        skill_tools_queryset = list(SkillTools.objects.filter(id__in=selected_tool_ids))
        skill_tools_by_id = {skill_tool.id: skill_tool for skill_tool in skill_tools_queryset}

        def _resolved_tool_name(tool):
            tool_id = tool.get("id")
            if tool_id in IDENTITY_ONLY_BUILTIN_TOOLS:
                return IDENTITY_ONLY_BUILTIN_TOOLS[tool_id]
            if isinstance(tool_id, int) and tool_id > 0:
                skill_tool = skill_tools_by_id.get(tool_id)
                return skill_tool.name if skill_tool else tool.get("name")
            if (
                tool.get("rawName") == BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_NAME
                or tool.get("name") == BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_NAME
            ):
                return BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_NAME
            raw_name = tool.get("rawName") or tool.get("name")
            if raw_name in IDENTITY_ONLY_BUILTIN_TOOLS.values():
                return raw_name
            return tool.get("name")

        def _runtime_tool_kwargs(tool):
            return {
                item["key"]: item["value"]
                for item in tool.get("kwargs", [])
                if item.get("key") and item["key"] not in {CALLER_IDENTITY_CONFIG_KEY, TOOL_ACTOR_KEY}
            }

        for tool in selected_tools:
            resolved_name = _resolved_tool_name(tool)
            if resolved_name in IDENTITY_ONLY_BUILTIN_TOOLS.values():
                # 身份只来自 caller_identity，旧配置中的 kwargs 在解密前清空。
                tool["kwargs"] = []
            else:
                for item in tool.get("kwargs", []):
                    if item.get("key") in {CALLER_IDENTITY_CONFIG_KEY, TOOL_ACTOR_KEY}:
                        continue
                    if item.get("type") == "password":
                        EncryptMixin.decrypt_field("value", item)
            if resolved_name in builtin_tool_names:
                selected_builtin_kwargs[resolved_name] = _runtime_tool_kwargs(tool)

        tool_map = {tool["id"]: _runtime_tool_kwargs(tool) for tool in selected_tools if isinstance(tool.get("id"), int) and tool["id"] > 0}

        tools = []
        loaded_tool_names = set()

        for skill_tool in skill_tools_queryset:
            loaded_tool_names.add(skill_tool.name)
            is_builtin = skill_tool.is_build_in or skill_tool.name in builtin_tool_names
            tool_kwargs_for_builtin = tool_map.get(skill_tool.id, {})
            if skill_tool.name in IDENTITY_ONLY_BUILTIN_TOOLS.values():
                builder = builtin_builders.get(skill_tool.name)
                tool_params = builder(tool_kwargs_for_builtin) if builder else skill_tool.params.copy()
            else:
                tool_params = skill_tool.params.copy()
                tool_params.pop("kwargs", None)

            if is_builtin and skill_tool.name not in IDENTITY_ONLY_BUILTIN_TOOLS.values():
                tool_params["url"] = f"langchain:{skill_tool.name}"
                builder = builtin_builders.get(skill_tool.name)
                if builder:
                    built = builder(tool_kwargs_for_builtin)
                    tool_params["extra_tools_prompt"] = built["extra_tools_prompt"]
                    if "extra_param_prompt" in built:
                        tool_params["extra_param_prompt"] = built["extra_param_prompt"]

            # 多实例检测（不区分 builtin 与否）
            tool_kwargs = tool_map.get(skill_tool.id, {})
            k8s_instances_raw = tool_kwargs.get("kubernetes_instances")
            # 使用 parse_kubernetes_instances 正确解析（支持 JSON 字符串和 list）
            from apps.opspilot.metis.llm.tools.kubernetes.connection import parse_kubernetes_instances

            k8s_instances = parse_kubernetes_instances(k8s_instances_raw) if k8s_instances_raw else []
            if len(k8s_instances) == 1:
                instance = k8s_instances[0]
                if instance.get("name"):
                    extra_config["instance_name"] = instance["name"]
                if instance.get("id"):
                    extra_config["instance_id"] = instance["id"]
            elif len(k8s_instances) > 1:
                instance_names = [inst.get("name", "") for inst in k8s_instances if inst.get("name")]
                if instance_names:
                    options_json = ", ".join(f'"{name}"' for name in instance_names)
                    count = len(instance_names)
                    cluster_guidance = (
                        "无人值守：先依据事件或查询结果确定集群；只读查询可按任务范围逐个检查。" "目标仍不明确时说明原因，不得选择第一个集群执行变更。\n"
                        if not allows_user_questions(extra_config)
                        else (
                            "- 用户提到了某个具体工作负载名称（如 'payment-gateway'）→ 用 search_workload_across_namespaces 搜索它在哪些集群中存在。"
                            "如果只在一个集群找到则直接操作；如果多个集群都有则必须调用 request_user_choice 让用户选择目标集群后再执行。\n"
                            "- 用户要执行 K8s 操作但没有指定集群名 → 必须先调用 request_user_choice，让用户从真实集群名中选择一个目标集群后再执行\n"
                            "- 用户说 '所有工作负载/全部工作负载' 只是工作负载范围，不是全部集群范围；多集群时仍然必须先选择目标集群\n"
                        )
                    )
                    k8s_prompt = (
                        f"\n[多集群环境] 当前有 {count} 个可用集群: [{options_json}]。\n"
                        "【重要】如果用户只是打招呼（hello/你好/hi等）或闲聊，直接用纯文本回复问候，"
                        "不要调用任何工具，不要调用 request_user_choice，不要提及集群。\n\n"
                        "以下集群选择规则仅在用户明确要求执行 Kubernetes 操作时生效：\n"
                        f"{cluster_guidance}"
                        "- 用户明确说了集群名 → 直接操作该集群\n"
                        "【禁止】用户说'所有工作负载'时，不要调用 search_workload_across_namespaces，那是用于搜索特定名称的。\n"
                        "【禁止】用户说全部/所有工作负载做配置检查时，调用 analyze_deployment_configurations 不得传 name，"
                        "也不得擅自传用户未提及的 namespace（例如 kube-system）；应分析约定范围内全部 Deployment，"
                        "确保 config_analysis_report 扫描对象数与范围一致。\n"
                        "【禁止】用户已经指定了工作负载名称时，不允许跳过搜索直接问用户选集群。必须先搜索。"
                    )
                    tool_params["extra_tools_prompt"] = tool_params.get("extra_tools_prompt", "") + k8s_prompt
                    extra_config["_multi_instance_options"] = instance_names
            tools.append(tool_params)

        for name, builder in builtin_builders.items():
            if name in selected_builtin_kwargs and name not in loaded_tool_names:
                tools.append(builder(selected_builtin_kwargs[name]))

        # 导入 bindings 会执行 mlops 包初始化，连带加载聚类工具和日志 RPC。只在合并工具配置时导入。
        from apps.opspilot.metis.llm.tools.mlops.bindings import MLOPS_BINDINGS, copy_mlops_bindings

        binding_keys = {item.config_key for item in MLOPS_BINDINGS}
        for item in tool_map.values():
            extra_config.update({key: value for key, value in item.items() if key not in binding_keys})
        mlops_source = {}
        for skill_tool in skill_tools_queryset:
            if skill_tool.name == BUILTIN_MLOPS_TOOL_NAME:
                mlops_source.update(tool_map.get(skill_tool.id) or {})
        mlops_source.update(selected_builtin_kwargs.get(BUILTIN_MLOPS_TOOL_NAME) or {})
        copy_mlops_bindings(extra_config, mlops_source)
        # 负 ID 内置工具不进 tool_map。AD 连接在 ad_instances 里，单次上限写在每个域控上。
        # 旧的工具级 ad_fetch_limit 仍传入，只在某个域控没填自己的上限时兜底。
        ad_kwargs = selected_builtin_kwargs.get(BUILTIN_ACTIVEDIRECTORY_TOOL_NAME) or {}
        for key in ("ad_instances", "ad_default_instance_id", "ad_fetch_limit"):
            if ad_kwargs.get(key) not in (None, ""):
                extra_config[key] = ad_kwargs[key]
        extra_config.update({"execution_id": chat_kwargs["execution_id"]})
        if kwargs.get("attachment_id"):
            extra_config["attachment_id"] = kwargs["attachment_id"]
        if kwargs.get("node_id"):
            extra_config["node_id"] = kwargs["node_id"]
        if kwargs.get("flow_id"):
            extra_config["flow_id"] = kwargs["flow_id"]
        if kwargs.get("trigger_type"):
            extra_config["trigger_type"] = kwargs["trigger_type"]
        if kwargs.get("entry_type"):
            extra_config["entry_type"] = kwargs["entry_type"]

        # 附件工具常驻。知识库类型不进入本函数，因此不会注入。
        if not any(tool.get("name") == BUILTIN_ATTACHMENT_FILE_TOOL_NAME for tool in tools):
            tools.append(build_builtin_attachment_file_runtime_tool({}))
        chat_kwargs["system_message_prompt"] = chat_kwargs.get("system_message_prompt", "") + _ATTACHMENT_GUIDANCE

        chat_kwargs.update({"tools_servers": tools})
        chat_kwargs.update({"extra_config": extra_config})

    @staticmethod
    def format_chat_server_kwargs(kwargs, llm_model):  # noqa: C901
        """
        格式化聊天服务器请求参数

        Args:
            kwargs: 包含聊天所需参数的字典
            llm_model: LLM模型对象

        Returns:
            chat_kwargs字典、doc_map字典、title_map字典
        """
        show_think = False
        title_map = doc_map = {}
        extra_config = {"show_think": show_think, "user_timezone": str(kwargs.get("user_timezone") or "").strip()}

        user_message, image_data = history_service.process_user_message_and_images(kwargs["user_message"])
        if image_data:
            extra_config["current_image_data"] = image_data

        # 处理聊天历史（当前轮图片不进 history，避免空文本+附图被当成上一轮）
        chat_history = history_service.process_chat_history(kwargs["chat_history"], kwargs.get("conversation_window_size", 10), [])
        user_message, unattended = normalize_auto_request(
            user_message, chat_history, entry_type=kwargs.get("entry_type"), explicit=kwargs.get("unattended")
        )
        one_way_reply = kwargs.get("entry_type") == "workflow" and kwargs.get("reply_channel") == "WECOM_BOT"
        if one_way_reply:
            extra_config["reply_channel"] = "WECOM_BOT"
        set_unattended_flag(extra_config, unattended)

        # 处理 skill_params: 解密并替换 prompt 中的 {{key}} 占位符
        resolved_prompt = resolve_skill_params(kwargs["skill_prompt"], kwargs.get("skill_params", []))

        # Wiki 知识库复用:若技能选择了 Wiki 知识库,则检索并把上下文注入系统提示词。
        # 寒暄/闲聊跳过检索与 Wiki 答疑预算收口，按普通对话回复。
        # 非强制只把知识库当参考，保留工具循环；强制才收成单次 grounded 回答。
        wiki_budget_trace = {}
        wiki_kb_ids = kwargs.get("wiki_kb_ids")
        force_wiki_grounded = bool(kwargs.get("force_wiki_grounded"))
        allow_wiki_material_write = skill_allows_wiki_material_write(kwargs.get("skill_id"))
        wiki_active = bool(wiki_kb_ids) and not should_skip_wiki_retrieval(user_message)
        if wiki_kb_ids and not wiki_active:
            wiki_budget_trace = {
                "overview_status": "skipped_chitchat",
                "overview_scopes": [],
                "overview_tokens": 0,
                "llm_budget": {"used_calls": 0},
            }
            extra_config["wiki_budget"] = wiki_budget_trace
            logger.info("Wiki 问答跳过(寒暄/闲聊): query=%r", str(user_message)[:32])
        if wiki_active:
            resolved_prompt, wiki_citations, wiki_budget_trace = augment_prompt_with_trace(
                resolved_prompt,
                wiki_kb_ids,
                user_message,
                llm_model_id=llm_model.pk,
                **_wiki_context_options(kwargs),
            )
            if wiki_citations:
                extra_config["wiki_citations"] = wiki_citations
            extra_config["wiki_budget"] = wiki_budget_trace

        memory_block = kwargs.get("skill_memory_block") or ""
        if memory_block:
            resolved_prompt = append_skill_memory_block(resolved_prompt, memory_block)
        if not kwargs.get("omit_reply_language"):
            resolved_prompt = append_reply_language(
                resolved_prompt,
                kwargs.get("locale"),
                match_user_message=kwargs.get("reply_language") == "match_user",
            )
        authoring = kwargs.get(AUTHORING_EXTRA_KEY)
        if isinstance(authoring, dict) and authoring.get("enabled") and selected_tools_include_conversation_skill_package(kwargs.get("tools")):
            resolved_prompt = f"{resolved_prompt}{AUTHORING_PROMPT_SUFFIX}"

        vendor_type = llm_model.vendor.vendor_type if llm_model.vendor_id else ""
        # 对话温度固定 1；技能表与请求里的旧滑条值忽略。
        # 内部节点可通过 internal_sampling_temperature 保留低温采样；
        # 固定单位模型仍经 resolve_gateway_temperature 省略该字段。
        if INTERNAL_SAMPLING_TEMPERATURE_KEY in kwargs:
            requested_temperature = kwargs[INTERNAL_SAMPLING_TEMPERATURE_KEY]
        else:
            requested_temperature = DEFAULT_CHAT_TEMPERATURE
        sampling_temperature = resolve_gateway_temperature(llm_model.model_name, requested_temperature, vendor_type)

        # 构建聊天参数
        chat_kwargs = {
            "openai_api_base": llm_model.openai_api_base,
            "skip_ssl_verify": vendor_skips_ssl_verify(llm_model),
            "openai_api_key": llm_model.openai_api_key,
            "model": llm_model.model_name,
            "protocol_type": llm_model.protocol_type,
            "vendor_type": vendor_type,
            "system_message_prompt": resolved_prompt,
            "temperature": sampling_temperature,
            "user_message": user_message,
            "chat_history": chat_history,
            "user_id": str(kwargs["user_id"]),
            "enable_naive_rag": False,
            "rag_stage": "string",
            # 问题建议 / 问题优化 / 展示思考已下线：忽略技能表与请求里的旧开关。
            # <think> 标签仍由 stream_common / invoke_chat 硬匹配剥离，不展示思考过程。
            "enable_suggest": False,
            "enable_query_rewrite": False,
            "locale": kwargs.get("locale", "en"),
        }

        scene_output_default = DEFAULT_CHAT_SCENE_OUTPUT_TOKENS
        if wiki_active:
            scene_output_default = load_wiki_budget_config().qa_max_output_tokens
        derived = _inject_llm_working_budget(
            chat_kwargs,
            extra_config,
            llm_model,
            scene_output_default=scene_output_default,
        )

        if wiki_active:
            _attach_wiki_answer_budget(
                chat_kwargs,
                extra_config,
                wiki_budget_trace,
                derived,
                force_wiki_grounded=wiki_grounded_uses_single_model_call(
                    force_wiki_grounded=force_wiki_grounded,
                    allow_wiki_material_write=allow_wiki_material_write,
                ),
            )
        run_model_call_limit = _optional_positive_int(kwargs.get("run_model_call_limit"))
        if run_model_call_limit:
            chat_kwargs["run_model_call_limit"] = min(run_model_call_limit, 100)

        if kwargs.get("thread_id"):
            chat_kwargs["thread_id"] = str(kwargs["thread_id"])
        elif kwargs.get("execution_id"):
            chat_kwargs["thread_id"] = str(kwargs["execution_id"])
        else:
            chat_kwargs["thread_id"] = str(uuid.uuid4())

        chat_kwargs["execution_id"] = kwargs.get("execution_id") or chat_kwargs.get("thread_id")

        if kwargs.get("browser_use_force_task"):
            extra_config.update(
                {
                    "browser_use_base_task": kwargs.get("skill_prompt", ""),
                    "browser_use_user_message": user_message,
                    "browser_use_force_task": True,
                }
            )

        import logging as _dbg_log

        if kwargs.get("matched_skill_packages") is not None:
            _dbg_log.warning(
                "DEBUG_CHAT: matched_skill_packages count=%s, capabilities=%s",
                len(kwargs.get("matched_skill_packages") or []),
                kwargs.get("skill_package_capabilities"),
            )
            extra_config.update(
                {
                    "matched_skill_packages": kwargs.get("matched_skill_packages") or [],
                    "skill_package_capabilities": kwargs.get("skill_package_capabilities") or [],
                    "skill_package_reports": kwargs.get("skill_package_reports") or {},
                    "skill_package_workflows": kwargs.get("skill_package_workflows") or {},
                }
            )

        # 用户显式选中的技能包全集(独立于 matched_skill_packages),
        # 用于 backend 物化,绕开 substring 匹配丢包。
        if kwargs.get("enabled_skill_packages") is not None:
            extra_config["enabled_skill_packages"] = kwargs.get("enabled_skill_packages") or []
        if kwargs.get("skill_id") is not None:
            extra_config["skill_id"] = kwargs.get("skill_id")
        if isinstance(authoring, dict) and authoring.get("enabled"):
            extra_config[AUTHORING_EXTRA_KEY] = {
                "enabled": True,
                "entry": str(authoring.get("entry") or ""),
                "can_add": bool(authoring.get("can_add")),
                "username": str(authoring.get("username") or ""),
                "domain": str(authoring.get("domain") or ""),
            }
        if kwargs.get("skill_package_params_overlay") is not None:
            extra_config["skill_package_params_overlay"] = kwargs.get("skill_package_params_overlay")

        if kwargs["skill_type"] != SkillTypeChoices.KNOWLEDGE_TOOL:
            ChatService._process_tools_and_extra_config(kwargs, chat_kwargs, extra_config)
        elif extra_config:
            extra_config.update({"execution_id": chat_kwargs["execution_id"]})
            if kwargs.get("attachment_id"):
                extra_config["attachment_id"] = kwargs["attachment_id"]
            if kwargs.get("node_id"):
                extra_config["node_id"] = kwargs["node_id"]
            if kwargs.get("trigger_type"):
                extra_config["trigger_type"] = kwargs["trigger_type"]
            if kwargs.get("entry_type"):
                extra_config["entry_type"] = kwargs["entry_type"]
            chat_kwargs.update({"extra_config": extra_config})

        # caller_identity 是服务端受理快照的保留键。工具 kwargs 无权创建或
        # 覆盖它；仅当服务端显式提供非 None 值时，才在所有配置合并后最终写入。
        runtime_extra_config = chat_kwargs.get("extra_config")
        if runtime_extra_config is not None:
            runtime_extra_config.pop(CALLER_IDENTITY_CONFIG_KEY, None)
            server_caller_identity = kwargs.get(CALLER_IDENTITY_CONFIG_KEY)
            if server_caller_identity is not None:
                runtime_extra_config[CALLER_IDENTITY_CONFIG_KEY] = server_caller_identity

        runtime_extra = chat_kwargs.setdefault("extra_config", {})
        from apps.opspilot.services.python_sandbox.attachments import ATTACHMENT_GRANT_KEY

        runtime_extra.pop(TOOL_ACTOR_KEY, None)
        runtime_extra.pop("feishu_text_choice", None)
        tool_actor = server_tool_actor_payload(kwargs.get(TOOL_ACTOR_KEY))
        if tool_actor is None:
            if isinstance(kwargs, dict):
                kwargs.pop(TOOL_ACTOR_KEY, None)
        else:
            runtime_extra[TOOL_ACTOR_KEY] = tool_actor
            if kwargs.get("feishu_text_choice") is True:
                runtime_extra["feishu_text_choice"] = True
        runtime_extra.pop(ATTACHMENT_GRANT_KEY, None)
        if kwargs.get(ATTACHMENT_GRANT_KEY):
            runtime_extra[ATTACHMENT_GRANT_KEY] = kwargs[ATTACHMENT_GRANT_KEY]

        runtime_extra.pop("reply_channel", None)
        if one_way_reply:
            runtime_extra["reply_channel"] = "WECOM_BOT"
        set_unattended_flag(runtime_extra, unattended)
        _attach_pending_question(chat_kwargs, kwargs)
        _attach_wiki_material_write(chat_kwargs, kwargs)
        publish_cluster_turn(chat_kwargs, kwargs)
        return chat_kwargs, doc_map, title_map


def publish_cluster_turn(chat_kwargs: dict, kwargs: dict) -> None:
    """把本轮原文、附件和是否选了日志工具写进 extra_config。聚类工具只读这三份。"""
    # skill_channel_chat_service 顶层导入 agui_chat，agui_chat 顶层又导入本模块。函数内导入才能避开这个环。
    from apps.opspilot.services.skill_channel_chat_service import persistable_user_message_text

    extra = chat_kwargs.setdefault("extra_config", {})
    request = kwargs if isinstance(kwargs, dict) else {}
    stamped = request.get("cluster_user_text")
    if isinstance(stamped, str):
        text = stamped
    elif isinstance(request.get("choice_reply_text"), str):
        text = request["choice_reply_text"]
    elif isinstance(request.get("user_message"), str):
        text = request["user_message"]
    elif isinstance(request.get("user_message"), list):
        text = persistable_user_message_text(request["user_message"])
    else:
        text = ""
    extra["cluster_user_text"] = text
    extra["cluster_attachment_ids"] = _cluster_attachment_ids(request.get("cluster_attachment_ids"))
    extra["log_tool_selected"] = _log_package_selected(chat_kwargs.get("tools_servers"))


def _cluster_attachment_ids(raw) -> list:
    if not isinstance(raw, list):
        return []
    parsed = []
    for item in raw:
        if isinstance(item, bool):
            continue
        try:
            parsed.append(int(item))
        except (TypeError, ValueError):
            continue
    return parsed


def _log_package_selected(tools_servers) -> bool:
    if not isinstance(tools_servers, list):
        return False
    log_url = f"langchain:{BUILTIN_LOG_TOOL_NAME}"
    for server in tools_servers:
        if not isinstance(server, dict):
            continue
        if server.get("name") == BUILTIN_LOG_TOOL_NAME or server.get("url") == log_url:
            return True
    return False


def _selected_card_option(card, choice_id, key, raw, *, im_reply=False):
    options = card["options"]
    if choice_id:
        return next((opt for opt in options if opt["key"] == key), None)
    text = raw.strip() if isinstance(raw, str) else ""
    selected = next((opt for opt in options if opt["label"] == text), None)
    if im_reply and text and selected is None:
        if text.isdecimal() and len(text) <= len(str(len(options))):
            index = int(text)
            if 1 <= index <= len(options):
                return options[index - 1]
        words = text.split()
        matches = [option for option in options if option["label"].split() == words]
        if len(matches) == 1:
            return matches[0]
    target_choice = card.get("job_target_choice")
    if selected is None and text and target_choice and len(target_choice["options"]) == 1:
        target_key, target = next(iter(target_choice["options"].items()))
        if text in {"是", "就是这台", "1", target["name"], target["ip"]}:
            return next(opt for opt in options if opt["key"] == target_key)
    return selected


def _selected_job_target_options(card, choice_id, key, keys, raw):
    target_choice = card["job_target_choice"]
    options = card["options"]
    valid_options = {option["key"]: option for option in options}
    if keys is not None:
        if not choice_id or not target_choice.get("multiple") or not isinstance(keys, list) or not keys or (key and key != keys[0]):
            return []
    elif not choice_id and target_choice.get("multiple") and re.fullmatch(r"\d{1,4}(?:(?:\s*[,，、]\s*|\s+)\d{1,4})*", raw):
        indices = [int(index) for index in re.findall(r"\d+", raw)]
        if not all(1 <= index <= len(options) for index in indices):
            return []
        keys = [options[index - 1]["key"] for index in indices]
    else:
        option = _selected_card_option(card, choice_id, key, raw)
        # 旧页面把整批标签拼进消息，但只发送第一个键。拦下这种回复，避免只执行第一台。
        if option and choice_id and target_choice.get("multiple") and raw.startswith((option["label"] + ", ", option["key"] + ", ")):
            return []
        return [option] if option else []
    if len(keys) > len(options) or not all(isinstance(value, str) and value in valid_options for value in keys) or len(set(keys)) != len(keys):
        return []
    if len(keys) > 1:
        targets = [target_choice["options"].get(value) for value in keys]
        if not all(targets) or len({target["source"] for target in targets}) != 1:
            return []
    return [valid_options[value] for value in keys]


def _apply_job_target_reply(consumed, target_choice, selected_options, owner, text):
    if not selected_options:
        consumed["job_target_inventory"] = {"owner": owner, "targets": list(target_choice["options"].values())}
        consumed["text_reply"] = text
        return
    key = selected_options[0]["key"]
    target = target_choice["options"].get(key)
    if target:
        if len(selected_options) == 1:
            consumed["selected_job_target"] = {"owner": owner, **target}
        else:
            keys = {option["key"] for option in selected_options}
            targets = [item for option_key, item in target_choice["options"].items() if option_key in keys]
            consumed["selected_job_target"] = {"owner": owner, "source": target["source"], "targets": targets}
    elif key == OTHER_JOB_TARGET:
        consumed["request_other_job_target"] = True
    else:
        consumed["target_selection_cancelled"] = True


def _attach_claimed_job_recovery(extra, kwargs, conversation_key, choice_id, reply_to_choice_id):
    if kwargs.get("choice_options") is not None or (choice_id and reply_to_choice_id and choice_id != reply_to_choice_id):
        return False
    claimed = peek_claimed_job_confirmation(conversation_key, choice_id or reply_to_choice_id)
    if not claimed:
        return False
    marker = claimed["job_confirmation"]
    owner = job_confirmation_owner(extra.get(CALLER_IDENTITY_CONFIG_KEY))
    if not owner or marker.get("owner") != owner:
        return False
    raw = extra["choice_reply_text"]
    selected = _selected_card_option(claimed, choice_id, kwargs.get("choice_option"), raw)
    if not selected or selected["label"] != raw:
        return False
    from apps.opspilot.services.job_tool_service import job_confirmation_decision

    if job_confirmation_decision(raw, claimed["options"]) != "confirm":
        return False
    extra["pending_question"] = {**claimed, "job_recovery_only": True}
    if choice_id:
        extra.update({"choice_id": choice_id, "choice_option": selected["key"]})
    return True


def _prepare_pending_question_runtime(chat_kwargs: dict, kwargs: dict, conversation_key: str) -> dict:
    runtime_extra_config = chat_kwargs.get("extra_config")
    if not isinstance(runtime_extra_config, dict):
        runtime_extra_config = {}
        chat_kwargs["extra_config"] = runtime_extra_config
    if conversation_key:
        runtime_extra_config["conversation_key"] = conversation_key
    skill_session_id = str(kwargs.get("skill_session_id") or "").strip()
    if skill_session_id:
        runtime_extra_config["skill_session_id"] = skill_session_id
    session_id = str(kwargs.get("session_id") or "").strip()
    if session_id:
        runtime_extra_config["session_id"] = session_id
    distribute_file_ids = kwargs.get("distribute_file_ids")
    if distribute_file_ids:
        runtime_extra_config["distribute_file_ids"] = distribute_file_ids
    # 卡片、作业提案和授权决定只来自本会话服务器状态；客户端只能提交选择。
    for key in (
        "pending_question",
        "job_confirmation_reply",
        "stale_choice",
        "choice_id",
        "choice_option",
        "choice_options",
        "choice_reply_text",
        "selected_choice",
        "target_choice_hint",
    ):
        runtime_extra_config.pop(key, None)
    return runtime_extra_config


def _attach_pending_question(chat_kwargs: dict, kwargs: dict) -> None:
    conversation_key = resolve_conversation_key(
        conversation_key=kwargs.get("conversation_key"),
        bot_id=kwargs.get("bot_id"),
        session_id=kwargs.get("session_id"),
        skill_session_id=kwargs.get("skill_session_id"),
        thread_id=kwargs.get("thread_id"),
    )
    runtime_extra_config = _prepare_pending_question_runtime(chat_kwargs, kwargs, conversation_key)
    if not allows_user_questions(runtime_extra_config) or not conversation_key:
        return
    # 入口传来的本轮用户原话可能与加过页面上下文或工作流改写的模型提示不同。
    raw = kwargs.get("choice_reply_text", kwargs.get("user_message"))
    runtime_extra_config["choice_reply_text"] = raw.strip() if isinstance(raw, str) else ""
    choice_id = kwargs.get("choice_id")
    reply_to_choice_id = kwargs.get("reply_to_choice_id")
    current = peek_pending_question(conversation_key)
    marker = (current or {}).get("job_confirmation")
    if marker and kwargs.get("choice_options") is not None:
        runtime_extra_config["stale_choice"] = True
        return
    expected_id = marker.get("choice_id") if marker else (current or {}).get("choice_id")
    if (reply_to_choice_id and reply_to_choice_id != expected_id) or (choice_id and choice_id != expected_id):
        if not _attach_claimed_job_recovery(runtime_extra_config, kwargs, conversation_key, choice_id, reply_to_choice_id):
            runtime_extra_config["stale_choice"] = True
        return
    target_choice = (current or {}).get("job_target_choice")
    target_context = target_choice or (current or {}).get("selected_job_target") or (current or {}).get("job_target_inventory")
    if marker or target_context:
        owner = job_confirmation_owner(runtime_extra_config.get(CALLER_IDENTITY_CONFIG_KEY))
        if not owner or owner != (marker or target_context).get("owner"):
            runtime_extra_config["stale_choice"] = True
            return
        if choice_id:
            runtime_extra_config["choice_id"] = choice_id
            runtime_extra_config["choice_option"] = kwargs.get("choice_option") or ""
    if not current:
        if choice_id:
            runtime_extra_config["stale_choice"] = True
        return
    selected = None
    selected_targets = []
    if target_choice:
        selected_targets = _selected_job_target_options(
            current, choice_id, kwargs.get("choice_option"), kwargs.get("choice_options"), runtime_extra_config["choice_reply_text"]
        )
        if selected_targets:
            selected = {
                "key": selected_targets[0]["key"],
                "label": ", ".join(option["label"] for option in selected_targets),
            }
        elif not (target_choice.get("free_text") and not choice_id and kwargs.get("choice_options") is None):
            labels = [option["label"] for option in current["options"]]
            hint = "请从当前卡片选择同一来源的节点，取消或指定其他主机须单独选择。" if target_choice.get("multiple") else "请回答当前作业目标卡。"
            runtime_extra_config["target_choice_hint"] = hint + "可选项为 " + "、".join(labels) + "。"
            return
    elif current.get("tool_input_call_id"):
        raw = kwargs.get("choice_reply_text", chat_kwargs.get("user_message"))
        selected = _selected_card_option(
            current,
            choice_id,
            kwargs.get("choice_option"),
            raw,
            im_reply=runtime_extra_config.get("feishu_text_choice") is True,
        )
        if choice_id and selected is None:
            runtime_extra_config["stale_choice"] = True
            return
    consumed = consume_pending_question(conversation_key, expected=current)
    if not consumed:
        runtime_extra_config["stale_choice"] = True
        return
    if (
        reply_to_choice_id
        and reply_to_choice_id == consumed["choice_id"]
        and not choice_id
        and consumed["kind"] == KIND_USER_CHOICE
        and consumed["options"] == []
        and not marker
        and consumed.get("user_requests")
        and runtime_extra_config["choice_reply_text"]
    ):
        consumed["text_reply"] = runtime_extra_config["choice_reply_text"]
    if target_choice:
        _apply_job_target_reply(consumed, target_choice, selected_targets, owner, runtime_extra_config["choice_reply_text"])
        if len(selected_targets) > 1:
            runtime_extra_config["choice_options"] = [option["key"] for option in selected_targets]
    runtime_extra_config["pending_question"] = consumed
    if selected is not None:
        chat_kwargs["user_message"] = selected["label"]
        runtime_extra_config["choice_option"] = selected["key"]
        runtime_extra_config["selected_choice"] = True
    elif not marker and choice_id:
        runtime_extra_config["selected_choice"] = any(
            isinstance(option, dict) and option.get("key") == kwargs.get("choice_option") for option in consumed.get("options") or []
        )
    if marker:
        raw = kwargs.get("choice_reply_text", kwargs.get("user_message", ""))
        # Web 明确表示本页没有显示卡片时，先给本页展示原提案。IM 纯文本没有这个字段。
        saw_no_card = not choice_id and "reply_to_choice_id" in kwargs and not reply_to_choice_id
        runtime_extra_config["choice_reply_text"] = raw if isinstance(raw, str) and not saw_no_card else ""


def _attach_wiki_material_write(chat_kwargs: dict, kwargs: dict) -> None:
    apply_wiki_material_runtime(chat_kwargs, kwargs)


# 常驻附件的弱提示。是否落盘只看用户本轮是否要文件，勾选工具不再强制生成。
_ATTACHMENT_GUIDANCE = (
    "\n\n【附件生成】仅当用户本轮明确要求生成、导出、保存或写入一份新的文件、报告或附件时，"
    "才调用 generate_attachment_file。本会话已经生成过文件时，用户再要求修改内容、字体或排版，"
    "必须再调用一次 generate_attachment_file 写出完整新文件；没调用成功就不要说已经改好，也不要用文字方案代替文件。"
    "上一轮工具结果里的停止生成只对那一轮有效，不能用来拒绝用户的新修改。"
    "文件名沿用上一份的主名，版本由工具处理：首次为 _v1.0，改同一份则为 _v1.1、_v1.2。"
    "修改已有文件时必须保持原格式，上一份是 pptx 就继续用 pptx，禁止改成 md、docx 或 pdf。"
    "Word、PPT 和 PDF 的正文由系统写成微软雅黑，不要说工具不支持字体，也不要让用户自己到 Word 里改字体。"
    "一次调用必须写入用户要的全部章节。禁止写到一半就停，禁止让用户再说一句「重新生成完整版」。"
    "同一次回复里只调用一次该工具，成功后立即结束，不要接着 request_user_choice。"
    "询问已有或上传文件的内容时直接文字回复，不要生成文件。"
    "格式支持 txt、md、pdf、docx、pptx、xlsx、csv。用户要 txt 时用 file_type=txt，不要改成 md。"
    "用户要 PPT 时 file_type 必须是 pptx，文件名用 .pptx，禁止降级成 docx 或 pdf。"
    "docx、pdf 和 pptx 的 content 用 Markdown，生成时会渲染成标题、段落、表格和幻灯片，不要指望 #、**、| 留在文件里。"
    "pptx 的一级标题是封面，后面的短段落是副标题；二级标题分页。要突出几个数字时，列表每一条用数字开头。"
    "要并排对比时用三级标题。行动项用有序列表，标题加粗，冒号后写说明。"
    "xlsx 和 csv 的 content 必须是带表头的逗号分隔数据，不要用 Markdown 表格。"
    "调用成功后只给简短摘要，不要在回复或正文里粘贴下载 URL、file://、/api/proxy 或加密 token。"
)

# 创建服务实例
chat_service = ChatService()
