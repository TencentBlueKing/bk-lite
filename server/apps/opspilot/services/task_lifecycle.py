"""已受理任务的只读跟踪。查询由可信工具适配器构造，模型和回执不能指定下一跳。"""

import asyncio
import math
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class TaskReading:
    phase: Literal["running", "terminal", "complete"]
    data: dict
    call_id: str = ""
    summary: str = ""


@dataclass(frozen=True)
class TaskQuery:
    args: dict
    decode: Callable[[object], TaskReading]


@dataclass(frozen=True)
class SubmittedTask:
    task_id: int
    status: TaskQuery
    detail: Callable[[TaskReading], TaskQuery]
    submitted_event: str
    output_event: str
    save: Callable[[dict, bool], dict]


def _seconds(name: str, default: float) -> float:
    try:
        seconds = float(os.getenv(name, ""))
    except ValueError:
        return default
    return seconds if math.isfinite(seconds) and seconds >= 0 else default


async def follow_task(task: SubmittedTask, read: Callable[[TaskQuery], Awaitable[TaskReading]], timeout: float) -> TaskReading:
    """仅运行中的状态允许重查。失败、取消、超时均不回到提交阶段。"""
    budget = min(timeout, _seconds("JOB_TOOL_POLL_SECONDS", 300))
    interval = max(0.05, _seconds("JOB_TOOL_POLL_INTERVAL", 2))
    async with asyncio.timeout(budget) as deadline:
        while True:
            if deadline.when() <= asyncio.get_running_loop().time():
                raise TimeoutError
            state = await read(task.status)
            if state.phase == "terminal":
                result = await read(task.detail(state))
                if result.phase != "complete":
                    raise ValueError("任务详情尚未核实")
                return result
            if state.phase == "complete":
                return state
            if asyncio.get_running_loop().time() + interval >= deadline.when():
                raise TimeoutError
            await asyncio.sleep(interval)
