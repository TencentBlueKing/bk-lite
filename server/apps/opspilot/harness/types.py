from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal
from uuid import uuid4

from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest, BasicLLMResponse

RunRequest = BasicLLMRequest


class State(StrEnum):
    STARTING = "starting"
    RUNNING = "running"
    TOOL = "executing_tool"
    APPROVAL = "waiting_approval"
    WAITING = "waiting_user"
    REJECTED = "rejected"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class RunResult(BasicLLMResponse):
    state: State = State.COMPLETED
    artifacts: list[dict] = []
    job_outcomes: list[dict] = []
    pending: dict | None = None


@dataclass(slots=True)
class RunContext:
    request: RunRequest
    run_id: str = field(default_factory=lambda: uuid4().hex)
    state: State = State.STARTING
    packet_tokens: int = 0
    calls: int = 0
    used: int = 0
    steps: int = 0


@dataclass(frozen=True, slots=True)
class RunEvent:
    type: Literal["start", "text", "text_end", "thinking", "tool_start", "tool_update", "tool_end", "custom", "usage", "done", "error", "cancelled"]
    data: dict = field(default_factory=dict)


class RunError(Exception):
    """Only messages safe to display to a user may cross this boundary."""
