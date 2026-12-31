import asyncio
import os
from contextlib import aclosing

from apps.core.logger import opspilot_logger as logger
from apps.core.logger import safe_exception_info
from apps.opspilot.metis.llm.tools.date.current_time import user_local_now
from apps.opspilot.metis.utils.template_loader import TemplateLoader
from apps.opspilot.services.skill_channel_tool_organization import OrganizationChoiceRequired

from . import pi_process
from .context import Context
from .events import Events, openapi_metadata, openapi_receipt_metadata
from .model import stream_model
from .steering import active_inbox
from .tools import SEARCH, ToolRegistry
from .types import RunContext, RunError, RunEvent, RunRequest, State


def _budget(request):
    if request.max_tokens_budget > 0:
        return request.max_tokens_budget
    try:
        return max(0, int(os.getenv("OPSPILOT_MAX_TOKENS_BUDGET", "0")))
    except ValueError:
        return 0


def _delivery_feedback(ctx, events, session, limit):
    if events.waiting or events.reason != "stop" or not events.answer.strip():
        return None
    # Allow for the tool decision and Pi's reply after the tool result.
    max_calls = ctx.request.max_model_calls
    if (limit and ctx.used >= limit) or (max_calls > 0 and max_calls - ctx.calls < 2):
        return None
    if ctx.calls != 1 or ctx.steps:
        return getattr(session, "post_tool_delivery_feedback", None)
    return getattr(session, "delivery_feedback", None)


async def _model_turn(ctx, inputs, payload, events, limit, request, inbox):
    ctx.calls += 1
    if limit and 0 < request.soft_budget_ratio < 1 and ctx.used >= limit * request.soft_budget_ratio:
        payload["messages"].append({"role": "user", "content": "累计用量已接近上限，请根据现有证据收尾。"})
    snapshot = await asyncio.to_thread(inputs.prepare, payload)
    ctx.packet_tokens = snapshot["packet_tokens"]
    await events.custom("llm_context_usage", snapshot)
    async with aclosing(stream_model(inputs, payload)) as stream:
        confirm = inbox and inbox.sent
        async for part in stream:
            if confirm:
                confirm = False
                for instruction in await inbox.confirm(payload["messages"]):
                    await events.custom("conversation_steer", instruction)
            yield part


def _pi_config(session, request, tools, inputs):
    prompt = session.system_prompt or "你是运维助手，请使用用户的语言回答。"
    prompt = TemplateLoader.render_template("prompts/graph/base_node_system_message", {"user_system_message": prompt})
    if request.enable_suggest:
        prompt += "\n" + TemplateLoader.render_template("prompts/graph/suggest_question_prompt", {})
    if tools.catalog:
        prompt += "\n当前可见的工具可直接使用。缺少工具时用 tool_search 搜索用途或工具名，下一轮按实际可见的定义调用。需要时可换词、翻页或重新搜索已移出的工具。"
    prompt += (
        "\n用户要求实际查询时使用可用工具，区分本轮真实回执、上轮记录和推断。核对返回范围和逐项结果，证据冲突时先查清口径。"
        "目录描述可用能力，实际情况以业务结果为准。分页、部分失败和预览只支持已覆盖的结论。"
        "按字段定义核对分类、单位和时间范围。区分查询失败与查无结果。解释原因时说明依据，尚未核实的推测不要写成事实。"
    )
    if active_inbox.get() is not None:
        prompt += (
            "\n当前为交互式对话。简单问题直接回答。需要执行多步任务时，在首次调用工具前用一句话说明要做什么。"
            "后续仅在取得阶段进展或需调整方向时，简述已核实的发现和下一步。同一批操作合并说明，不输出内部推理。"
            "收到用户追加要求时，按最新范围继续执行。最终答复应反映修订，明确还有哪些部分未核实，避免重复已被取代的结论。"
            "无法执行时直接说明限制。工具结束后的最后一条消息将单独展示，请给出一份可独立阅读的统一答复，"
            "直接回答用户问题，保留必要证据、未完成事项和交付物，不重复过程旁白、调用清单或多份总结。"
        )
    prompt += "\n遵守用户指定的输出格式。用户只要 JSON、CSV、单个值等可直接解析的结果时，" "最终答复只给所需内容，不额外添加代码围栏、解释或后续建议。"
    started = user_local_now((request.extra_config or {}).get("user_timezone"))
    prompt += f"\n本轮开始时间 {started.isoformat(timespec='seconds')} ({started.tzinfo})。" "相对时间以此为准，用户指定的日期、时区和统计口径优先。多项比较使用相同的起止时间，区分滚动时长与自然日。"
    return {
        "protocol": request.protocol_type,
        "prompt": prompt,
        "tools": tools.specs,
        "contextWindow": inputs.budget.window_tokens,
        "maxTokens": inputs.budget.output_reserve_tokens,
    }


def _record_tool_receipts(events, session, payload, result):
    key = payload["id"]
    if payload["name"] == "openapi_http" and getattr(session, "builtin_http", False):
        if metadata := result.pop("openapi", None) or openapi_receipt_metadata(payload["args"], result.get("content")):
            events.openapi_receipts[key] = metadata
    if artifact := result.pop("artifact", None):
        events.artifacts[key] = artifact


def _tool_frame_context(frame, inbox, tools, session):
    read_only = False
    if inbox and frame["type"] == "tool_execution_start":
        name = frame["toolName"]
        check = getattr(session, "is_read_only_tool", None)
        read_only = name in tools.active and (name == SEARCH or (check is not None and check(name)))
    metadata = None
    if frame["type"] == "tool_execution_start" and frame["toolName"] == "openapi_http" and getattr(session, "builtin_http", False):
        metadata = openapi_metadata(frame["args"], session.discovered_endpoints)
    return read_only, metadata


async def _drive(ctx, events, session):
    request = ctx.request
    if (model_input := getattr(session, "model_input", None)) and model_input != request.user_message:
        request = request.model_copy(update={"user_message": model_input})
    tools = ToolRegistry(session)
    inputs = Context(request, session.evidence, registry=tools)
    limit = _budget(request)
    ready = asyncio.Event()
    inbox = active_inbox.get()
    pending = {}
    stop = None

    async def handle(kind, payload):
        nonlocal stop
        if stop is not None:
            raise RunError("本轮运行已结束")
        if kind == "model":
            await ready.wait()
            ready.clear()
            async with aclosing(_model_turn(ctx, inputs, payload, events, limit, request, inbox)) as stream:
                async for part in stream:
                    yield part
            if inbox:
                await inbox.deliver(proc.stdin)
        elif kind == "tool":
            key = payload["id"]
            await pending.setdefault(key, asyncio.Event()).wait()
            session.config["configurable"]["step_index"] = ctx.steps
            result = await tools.call(payload["name"], payload["args"], key)
            _record_tool_receipts(events, session, payload, result)
            if getattr(session, "expects_file", False):
                events.defer_text = True
            if result.get("stop") or session.terminal is not None:
                stop = session.terminal or result["content"]
                result["stop"] = True
            elif inbox and not events.waiting:
                await inbox.deliver(proc.stdin)
            yield result
        else:
            raise RunError("未知的 Pi 扩展请求")

    async with pi_process.launch() as (proc, reader, writer, first):
        config = _pi_config(session, request, tools, inputs)
        await pi_process.send(writer, {"id": first["id"], "data": config})
        await pi_process.send(writer, {"id": first["id"], "done": True})
        async with asyncio.timeout(30):
            await pi_process.configure(proc, ctx.run_id)
        ctx.state = State.RUNNING
        await pi_process.send(proc.stdin, {"type": "prompt", "id": ctx.run_id, "message": request.user_message or "请分析附件"})

        async def consume():
            feedback_sent = False
            while True:
                frame = await pi_process.read_frame(proc.stdout)
                if inbox and inbox.receive(frame):
                    continue
                read_only, metadata = _tool_frame_context(frame, inbox, tools, session)
                await events.accept(frame, tools.active, read_only=read_only, openapi=metadata)
                if frame["type"] == "turn_start":
                    if limit and ctx.used >= limit:
                        session.terminal = await session.pause_budget()
                        return
                    if request.max_model_calls > 0 and ctx.calls >= request.max_model_calls:
                        raise RunError("已达本轮模型调用上限")
                    ready.set()
                elif frame["type"] == "tool_execution_start":
                    pending.setdefault(frame["toolCallId"], asyncio.Event()).set()
                elif frame["type"] == "tool_execution_end" and stop is not None:
                    return
                elif frame["type"] == "agent_settled":
                    if frame.get("aborted"):
                        raise asyncio.CancelledError
                    if not feedback_sent and (feedback := _delivery_feedback(ctx, events, session, limit)):
                        feedback_sent = True
                        await pi_process.send(proc.stdin, {"type": "prompt", "id": f"{ctx.run_id}-feedback", "message": feedback})
                        continue
                    return

        rpc = asyncio.create_task(consume())
        bridge = asyncio.create_task(pi_process.serve(reader, writer, handle))
        try:
            finished, _ = await asyncio.wait((rpc, bridge), return_when=asyncio.FIRST_COMPLETED)
            for task in finished:
                task.result()
        finally:
            for task in (bridge, rpc):
                task.cancel()
            await asyncio.gather(bridge, rpc, return_exceptions=True)
    return stop or session.terminal or events.answer


async def _execute(ctx, events):
    from apps.opspilot.services.pi_tools import ToolSession

    async with ToolSession(ctx.request, events.custom) as session:
        events.defer_text = (
            bool(session.analysis_prefix) or session.target_operation or session.expects_file or bool(session.workspace and session.workspace.has_ppt)
        )
        try:
            answer = session.terminal if session.terminal is not None else await _drive(ctx, events, session)
        except TimeoutError as exc:
            answer = session.analysis_failed()
            if not answer:
                session.flush_held_canvas_delivery()
                raise RunError("智能体执行超时") from exc
        else:
            answer = session.finalize_answer(answer)
        if not answer:
            raise RunError("模型未返回有效回答")
        reason = "stop" if session.terminal is not None else events.reason or "stop"
    ctx.state = State.WAITING if events.waiting else State.COMPLETED
    if session.rejected:
        ctx.state = State.REJECTED
    elif session.terminal_failed:
        ctx.state = State.FAILED
    elif notice := getattr(ctx.request, "_ppt_user_notice", ""):
        answer = notice
    return RunEvent("done", {"state": ctx.state, "text": answer, "finish_reason": reason})


async def run(request: RunRequest):
    queue = asyncio.Queue(maxsize=100)
    ctx = RunContext(request)
    events = Events(ctx, queue)

    async def produce():
        try:
            result = await _execute(ctx, events)
        except OrganizationChoiceRequired as exc:
            result = exc
        except asyncio.CancelledError:
            ctx.state = State.CANCELLED
            if asyncio.current_task().cancelling():
                raise
            result = RunEvent("cancelled")
        except Exception as exc:
            if not isinstance(exc, RunError):
                # SDK exceptions can include full requests and credentials.
                logger.error(
                    "event=pi_run_failed run_id=%s failed_stage=%s error_type=%s",
                    ctx.run_id,
                    ctx.state.value,
                    type(exc).__name__,
                    exc_info=safe_exception_info(exc),
                )
            ctx.state = State.FAILED
            message = str(exc) if isinstance(exc, RunError) else "智能体执行失败，请检查模型和工具配置"
            result = RunEvent("error", {"message": message})
        await queue.put(result)

    yield RunEvent("start", {"id": ctx.run_id})
    task = asyncio.create_task(produce())
    try:
        while True:
            event = await queue.get()
            if isinstance(event, Exception):
                raise event
            yield event
            if event.type in {"done", "error", "cancelled"}:
                break
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
