"""向用户发出实际的工具提问或有效的模型提问后结束本轮。"""

from __future__ import annotations

from collections import Counter
from itertools import takewhile
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import hook_config
from langchain_core.callbacks import dispatch_custom_event
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables.config import ensure_config
from pydantic import ValidationError

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.metis.llm.chain.nested_stream import publish_owned_custom_event_nowait
from apps.opspilot.metis.llm.common.job_target_choice import (
    INVENTORY_TOOLS,
    OTHER_JOB_TARGET,
    inventory_targets,
    job_target_node_type,
    selected_job_targets,
    target_choice,
    target_display_label,
    target_label,
    targets_of_node_type,
)
from apps.opspilot.metis.llm.common.tool_failure import is_tool_result_failure
from apps.opspilot.metis.llm.common.tool_input import tool_input_request
from apps.opspilot.metis.llm.tools.common.user_choice_guard import AskUserInput, validate_user_choice_options
from apps.opspilot.metis.llm.tools.kubernetes.user_choice_guard import build_kubernetes_cluster_choice_guard
from apps.opspilot.utils.pending_question import (
    CHOICE_RESOURCE_SUMMARY,
    KIND_USER_CHOICE,
    TERMINAL_CHOICE_METADATA,
    allows_user_questions,
    build_choice_request,
    choice_options,
    collect_evidence_messages,
    format_choice_text,
    job_confirmation_owner,
    resolve_conversation_key_from_mapping,
    save_pending_question,
    serialize_evidence,
)

_CHOICE_TOOL = "request_user_choice"
_TERMINAL_TOOL_RESULT = "已向用户发出选择，本轮结束。用户回答后会在新一轮带着已有结果继续。"
_CHOICE_GUARD_MESSAGES = "_choice_guard_messages"
_NON_QUERY_CHOICE_TOOLS = frozenset({_CHOICE_TOOL, "prepare_conversation_skill_package"})


def _messages_have_successful_query(messages) -> bool:
    for message in messages or []:
        if not isinstance(message, ToolMessage) or message.name in _NON_QUERY_CHOICE_TOOLS:
            continue
        if str(message.status or "").lower() == "error":
            continue
        if is_tool_result_failure(message.content, message.status or ""):
            continue
        return True
    return False


def _tool_call_name(call: Any) -> str:
    if isinstance(call, dict):
        return str(call.get("name") or "")
    return str(getattr(call, "name", "") or "")


def _tool_call_args(call: Any) -> dict[str, Any]:
    if isinstance(call, dict):
        args = call.get("args") or {}
    else:
        args = getattr(call, "args", None) or {}
    return dict(args) if isinstance(args, dict) else {}


def _tool_call_id(call: Any) -> str:
    if isinstance(call, dict):
        return str(call.get("id") or "")
    return str(getattr(call, "id", "") or "")


def _choice_calls(message: Any) -> list[Any]:
    return [call for call in (getattr(message, "tool_calls", None) or []) if _tool_call_name(call) == _CHOICE_TOOL]


def _job_targets(configurable, evidence):
    candidates = [*configurable.get("_job_target_candidates", ()), *inventory_targets(evidence)]
    if candidates:
        return list({(t["source"], t["id"]): t for t in candidates}.values())
    return list(configurable.get("_unselected_job_targets") or [])


def guard_rejection(call: Any, configurable: dict[str, Any], messages=None) -> str:
    try:
        args = AskUserInput.model_validate(_tool_call_args(call))
    except ValidationError:
        return "请提供完整的问句和有效的提问类型。"
    question, question_type, options = args.question, args.question_type, args.options
    if not question.strip():
        return "请提供完整的问句。"
    if configurable.get("_planned_followup_steps") and _messages_have_successful_query(messages or configurable.get(_CHOICE_GUARD_MESSAGES)):
        return "后续步骤还会继续查询。已有查询结果时不要向用户索要名称或地址，先完成本步。"
    selected_target = configurable.get("_selected_job_target")
    owner = job_confirmation_owner(configurable.get("caller_identity"))
    if (
        owner
        and isinstance(selected_target, dict)
        and selected_target.get("owner") == owner
        and question_type in {"single_select", "multi_select", "confirm"}
        and target_choice(question, question_type, options, selected_job_targets(selected_target))
    ):
        return "用户已选定本次作业目标。请使用已选目标继续准备作业。"
    node_type = job_target_node_type(configurable)
    if owner and node_type and not selected_target:
        candidates = _job_targets(configurable, collect_evidence_messages(messages))
        eligible = targets_of_node_type(candidates, node_type)
        inventory_step = bool(configurable.get("_job_target_selection_step"))
        if not target_choice(question, question_type, options, eligible, inventory_step=inventory_step) and any(
            target not in eligible and target_choice(question, question_type, options, [target], inventory_step=inventory_step)
            for target in candidates
        ):
            return "本次任务已限定作业目标类型。请使用符合原任务类型的授权清单候选，不要提出其他类型的目标。"
    if question_type in {"single_select", "multi_select"} and len({option.strip() for option in options or [] if option.strip()}) < 2:
        # 服务端将单一真实候选连同“指定其他主机”和“取消”组装成完整目标卡。
        if not (question_type == "single_select" and configurable.get("_job_target_selection_step") and owner):
            return "选择题需要至少两个不同的有效选项。"
        targets = targets_of_node_type(_job_targets(configurable, collect_evidence_messages(messages)), node_type)
        selection = target_choice(question, question_type, options, targets, inventory_step=True)
        if not selection or len(selection[2]) < 2:
            return "选择题需要至少两个不同的有效选项。"
    extra = getattr(configurable.get("graph_request"), "extra_config", None) or {}
    pending = extra.get("pending_question") or {}
    if extra.get("selected_choice") and pending.get("kind") == KIND_USER_CHOICE and pending.get("question") == question:
        previous = [opt["key"] for opt in pending.get("options") or []]
        current, _ = choice_options(question_type, options)
        if previous and previous == [opt["key"] for opt in current]:
            return "用户已回答这个问题。请使用已选值继续，有其他缺失信息时询问对应的问题。"
    guard = build_kubernetes_cluster_choice_guard(
        question=question,
        options=options,
        configurable=configurable,
    )
    return validate_user_choice_options(
        question_type=question_type,
        options=options,
        guard=guard,
    )


def emit_choice_request(config: Any, payload: dict[str, Any]) -> None:
    if publish_owned_custom_event_nowait(config, "user_choice_request", payload):
        return
    try:
        dispatch_custom_event("user_choice_request", payload, config=config)
    except Exception as exc:
        logger.debug("user_choice_request 派发跳过: %s", exc)


def _remove_job_followup_state(evidence):
    for index, message in enumerate(evidence):
        if isinstance(message, ToolMessage) and isinstance(message.artifact, dict) and "job_followup_state" in message.artifact:
            artifact = message.artifact.copy()
            artifact.pop("job_followup_state")
            evidence[index] = message.model_copy(update={"artifact": artifact})


def _format_job_target_choice(question: str, question_type: str, target_options: dict) -> tuple[str, str]:
    if question_type == "confirm":
        return question, question_type
    sources = [target["source"] for target in target_options.values()]
    if len(set(sources)) < len(sources):
        return question + " 可选同一来源的多个节点，也可回复序号（如 1、2）。", "multi_select"
    return question, "single_select"


def _apply_job_target_display(request, target_options):
    if not target_options:
        return
    options = request["options"]
    for option in options:
        target = target_options.get(option["key"])
        if target:
            reference = target_label(target)
            label = target_display_label(target)
            option["label"] = option["label"].replace(reference, label)
            identifier = f"{target['source']}:{target['id']}"
            title = request["title"].replace(reference, label)
            request["title"] = title.replace(f"({identifier})", "").replace(f"（{identifier}）", "").strip()
    counts = Counter(option["label"] for option in options)
    for number, option in enumerate(options, start=1):
        if option["key"] in target_options and counts[option["label"]] > 1:
            option["label"] = f"{option['label']}（选项 {number}）"


def _approval_metadata(request_payload, confirmation_id, owner, result):
    marker = {"id": confirmation_id, "choice_id": request_payload["choice_id"], "owner": owner}
    artifact = result.artifact if result is not None and isinstance(result.artifact, dict) else {}
    tool_marker = artifact.get("job_confirmation") or {}
    timeout = tool_marker.get("timeout")
    if type(timeout) is int and timeout > 0:
        marker["recovery_allowed"] = True
    if isinstance(artifact.get("job_followup_state"), dict):
        marker["followup_state"] = artifact["job_followup_state"]
    if labels := tool_marker.get("job_targets"):
        request_payload["job_targets"] = labels
    for key in ("method", "path", "body"):
        if tool_marker.get(key) is not None:
            marker[key] = tool_marker[key]
    return marker


def finalize_user_choice(
    *,
    question: str,
    question_type: str,
    options: list[Any] | None,
    config: Any,
    messages: list[Any],
    tool_call_id: str,
    kind: str = KIND_USER_CHOICE,
    description: str = "",
    k8s_analysis: dict[str, Any] | None = None,
    extra_evidence: list[Any] | None = None,
    skill_package_draft: dict[str, Any] | None = None,
    visible_text: str = "",
    tool_name: str = "",
    tool_result: str = "",
    job_confirmation_id: str = "",
    existing_result: ToolMessage | None = None,
    other_job_target: bool = False,
    target_candidates: list[dict] | None = None,
) -> tuple[str, ToolMessage]:
    configurable = {}
    if isinstance(config, dict):
        raw = config.get("configurable")
        if isinstance(raw, dict):
            configurable = raw
    execution_id = str(configurable.get("execution_id") or "")
    node_id = str(configurable.get("node_id") or "skill_test")
    evidence = collect_evidence_messages(messages)
    owner = job_confirmation_owner(configurable.get("caller_identity"))
    selection = None
    target_options = {}
    free_text = question_type == "text"
    targets = _job_targets(configurable, evidence) if target_candidates is None else target_candidates
    requested_targets = (existing_result.artifact or {}).get("job_target_options") if existing_result else None
    node_type = job_target_node_type(configurable)
    if requested_targets and node_type:
        # 脚本工具可以根据清单再次提出目标选择，候选范围仍以当前原始任务与授权清单的类型为准。
        inventory = {(target["source"], target["id"]): target for target in targets}
        requested_targets = targets_of_node_type((inventory.get((target["source"], target["id"]), target) for target in requested_targets), node_type)
        if not requested_targets:
            reason = "作业候选中没有核实到符合原任务类型的执行目标。"
            return reason, existing_result.model_copy(update={"content": reason, "status": "error", "artifact": None})
        question = "请选择本次作业的执行目标。"
        question_type = "single_select"
        allow_other = OTHER_JOB_TARGET in (options or ())
        options = [target_label(target) for target in requested_targets]
        if allow_other:
            options.append(OTHER_JOB_TARGET)
        options.append("取消")
    targets = targets_of_node_type(targets, node_type)
    inventory_question = existing_result is not None and (existing_result.name in INVENTORY_TOOLS or requested_targets)
    can_bind_target = inventory_question or (existing_result is None and not configurable.get("_selected_job_target"))
    if owner and kind == KIND_USER_CHOICE and not (job_confirmation_id or skill_package_draft) and can_bind_target:
        selection = target_choice(
            question,
            question_type,
            options,
            requested_targets or targets,
            inventory_step=bool(configurable.get("_job_target_selection_step")) and existing_result is None,
        )
        if selection:
            question, question_type, options, target_options = selection
            visible_text = ""
            question, question_type = _format_job_target_choice(question, question_type, target_options)
    request_payload = build_choice_request(
        question=question,
        question_type=question_type,
        options=options,
        execution_id=execution_id,
        node_id=node_id,
        description=description,
    )
    _apply_job_target_display(request_payload, target_options)
    question = request_payload["title"]
    question_text = str(visible_text or "").strip() or format_choice_text(question, question_type, request_payload["options"])
    resource_summary = configurable.get(CHOICE_RESOURCE_SUMMARY)
    if kind == KIND_USER_CHOICE and not job_confirmation_id and not skill_package_draft and isinstance(resource_summary, str) and resource_summary:
        evidence.insert(0, AIMessage(content=resource_summary, response_metadata={CHOICE_RESOURCE_SUMMARY: True}))
    if extra_evidence:
        evidence = list(evidence) + list(extra_evidence)
    _remove_job_followup_state(evidence)
    tool_message = existing_result
    if tool_message is None:
        tool_message = ToolMessage(
            content=tool_result or _TERMINAL_TOOL_RESULT,
            tool_call_id=tool_call_id or request_payload["choice_id"],
            name=tool_name or _CHOICE_TOOL,
        )
        evidence.append(tool_message)
    conversation_key = resolve_conversation_key_from_mapping(configurable)
    pending_payload = {
        "kind": kind,
        "choice_id": request_payload["choice_id"],
        "execution_id": execution_id,
        "node_id": node_id,
        "question": question,
        "options": request_payload["options"],
        "question_text": question_text,
        "evidence_messages": serialize_evidence(evidence),
        "k8s_analysis": k8s_analysis,
    }
    user_requests = configurable.get("user_requests")
    if user_requests:
        pending_payload["user_requests"] = list(user_requests)
    planned_completed_steps = configurable.get("planned_completed_steps")
    if isinstance(planned_completed_steps, list) and planned_completed_steps:
        pending_payload["planned_completed_steps"] = planned_completed_steps
    if isinstance(skill_package_draft, dict):
        pending_payload["skill_package_draft"] = {**skill_package_draft, "choice_id": request_payload["choice_id"]}
    if selection:
        pending_payload["job_target_choice"] = {
            "owner": owner,
            "options": target_options,
            "free_text": free_text,
            "multiple": request_payload["multiple"],
        }
    elif other_job_target:
        pending_payload["job_target_choice"] = {"owner": owner, "options": {}, "free_text": True}
    elif configurable.get("_selected_job_target"):
        pending_payload["selected_job_target"] = configurable["_selected_job_target"]
    elif (
        owner
        and targets
        and not job_confirmation_id
        and (question_type in {"text", "confirm", "single_select"} or configurable.get("_unselected_job_targets"))
    ):
        pending_payload["job_target_inventory"] = {"owner": owner, "targets": targets}
    if job_confirmation_id:
        pending_payload["job_confirmation"] = _approval_metadata(request_payload, job_confirmation_id, owner, existing_result)
    elif existing_result is not None and not selection:
        pending_payload["tool_input_call_id"] = existing_result.tool_call_id
    extra = getattr(configurable.get("graph_request"), "extra_config", None)
    stored = save_pending_question(conversation_key, pending_payload) if allows_user_questions(extra) else None
    if stored is None:
        reason = "当前会话无法接收后续答复，未发出提问。"
        return reason, tool_message.model_copy(update={"content": reason, "status": "error", "artifact": None})
    if stored.get("job_confirmation", {}).get("owner"):
        request_payload["purpose"] = "job_confirmation"
    elif stored.get("job_target_choice", {}).get("owner"):
        request_payload["purpose"] = "job_target"
    emit_choice_request(config, request_payload)
    return question_text, tool_message.model_copy(update={"artifact": {TERMINAL_CHOICE_METADATA: stored["choice_id"]}})


def finalize_tool_question(*, messages: list, config: Any) -> AIMessage | None:
    """优先发出专用执行确认，其余工具提问使用业务给出的题目和选项。"""
    configurable = (config or {}).get("configurable", {})
    if not allows_user_questions(getattr(configurable.get("graph_request"), "extra_config", None)):
        return None
    # 同批可有并行结果，遇到其他消息即到上一批或上一轮。
    selected = None
    job_confirmation_id = ""
    batch = takewhile(lambda message: isinstance(message, ToolMessage), reversed(messages))
    for result in batch:
        request = tool_input_request(result)
        if request is None:
            continue
        if result.name in {"job_mgmt_run_custom", "openapi_http"} and "job_confirmation" in result.artifact:
            job_confirmation_id = request["id"]
            selected = (result, request)
            break
        if selected is None:
            selected = (result, request)
    if selected is None:
        return None
    result, request = selected
    question_text, tool_message = finalize_user_choice(
        question=request["question"],
        question_type="single_select" if request["options"] else "text",
        options=request["options"],
        description="可点击选项，也可直接回复序号或说明你的决定。" if job_confirmation_id else "",
        config=config,
        messages=messages,
        tool_call_id=result.tool_call_id,
        job_confirmation_id=job_confirmation_id,
        existing_result=result,
    )
    return AIMessage(content=question_text, response_metadata=tool_message.artifact or {})


def finalize_listed_target_choice(messages, config):
    """动作停在选主机时，仅用本轮授权清单生成可继续的选择卡。按标识搜索的目标保留原范围。"""
    inventory = [msg for msg in messages if isinstance(msg, ToolMessage) and msg.name in INVENTORY_TOOLS]
    if any(msg.name != "job_mgmt_list_targets" for msg in inventory):
        return None
    return finalize_job_target_choice(inventory_targets(inventory), messages, config)


def finalize_job_target_choice(targets, messages, config):
    targets = targets_of_node_type(targets, job_target_node_type(config["configurable"]))
    if not targets or not job_confirmation_owner(config["configurable"].get("caller_identity")):
        return None
    text, receipt = finalize_user_choice(
        question="请选择本次作业的执行目标。",
        question_type="single_select",
        options=[*(target_label(t) for t in targets), OTHER_JOB_TARGET, "取消"],
        messages=messages,
        config=config,
        tool_call_id="",
        target_candidates=targets,
    )
    return AIMessage(content=text, response_metadata=receipt.artifact or {})


class TerminalUserChoiceMiddleware(AgentMiddleware):
    """处理工具发起的提问，以及模型显式请求的选择。"""

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: dict[str, Any], runtime: Any) -> dict[str, Any] | None:
        messages = state.get("messages") or []
        config = ensure_config(getattr(runtime, "config", None))
        question = finalize_tool_question(messages=messages, config=config)
        if question is not None:
            return {"jump_to": "end", "messages": [question]}
        cfg = config.get("configurable", {})
        if cfg.get("_opspilot_recover_reference"):
            batch = list(takewhile(lambda msg: isinstance(msg, ToolMessage), reversed(messages)))
            lookup_needed = any(isinstance(msg.artifact, dict) and msg.artifact.get("resource_lookup_source") for msg in batch)
            if lookup_needed or (batch and cfg.get("_opspilot_target_lookup_source") and not cfg.get("_opspilot_target_lookup_id")):
                # 外层计划先核对目标，再恢复原工具。此时不能继续猜 ID 或要求用户提供主键。
                return {"jump_to": "end"}
        return None

    @hook_config(can_jump_to=["end"])
    async def abefore_model(self, state: dict[str, Any], runtime: Any) -> dict[str, Any] | None:
        return self.before_model(state, runtime)

    @hook_config(can_jump_to=["end"])
    def after_model(self, state: dict[str, Any], runtime: Any) -> dict[str, Any] | None:
        return self._maybe_terminate(state, runtime)

    @hook_config(can_jump_to=["end"])
    async def aafter_model(self, state: dict[str, Any], runtime: Any) -> dict[str, Any] | None:
        return self._maybe_terminate(state, runtime)

    def _maybe_terminate(self, state: dict[str, Any], runtime: Any) -> dict[str, Any] | None:
        messages = list(state.get("messages") or [])
        if not messages:
            return None
        last = messages[-1]
        calls = _choice_calls(last)
        if not calls:
            return None
        config = ensure_config(getattr(runtime, "config", None))
        configurable = config["configurable"]
        configurable[_CHOICE_GUARD_MESSAGES] = messages[:-1]
        request = configurable.get("graph_request")
        extra = getattr(request, "extra_config", None) or {}
        if configurable.get("_opspilot_target_lookup_source") or not allows_user_questions(extra):
            return None
        for call in calls:
            rejection = guard_rejection(call, configurable, messages[:-1])
            if rejection:
                logger.info("event=user_choice_guard_rejected node_id=%s", configurable.get("node_id") or "")
                return None
        call = calls[0]
        args = _tool_call_args(call)
        question_text, tool_message = finalize_user_choice(
            question=str(args.get("question") or ""),
            question_type=str(args.get("question_type") or "single_select"),
            options=args.get("options") if isinstance(args.get("options"), list) else None,
            config=config,
            messages=messages[:-1],
            tool_call_id=_tool_call_id(call),
        )
        return {
            "jump_to": "end",
            "messages": [tool_message, AIMessage(content=question_text, response_metadata=tool_message.artifact or {})],
        }
