"""企微和飞书长连接共享的选主、会话与单轮执行。"""

from __future__ import annotations

import threading
import time
from abc import ABC, abstractmethod

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.services.skill_channel_tool_organization import actor_or_none, incoming_message_is_org_control
from apps.opspilot.services.user_text_limit import refusal_for_user_text

WECOM_LEADER_LOCK_KEY = "opspilot:wecom-aibot-long-connection:leader"
LEADER_LOCK_TTL_SECONDS = 30

TIMEOUT_TEXT = "处理超时，请再发一次"
UNSUPPORTED_TEXT = "当前仅支持文本消息"
FAILURE_TEXT = "处理失败，请稍后重试"
EMPTY_ANSWER_TEXT = "处理完成，但未产生可展示内容"

STREAM_DEADLINE_SECONDS = 10 * 60
# 留出发送结束帧的时间。
STREAM_FINISH_LEAD_SECONDS = 30

_RENEW_LOCK_SCRIPT = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("expire", KEYS[1], ARGV[2])
end
return 0
"""


class LeaderLock:
    """Redis 锁选出唯一持有者。只有持锁进程建立连接并续期。"""

    def __init__(self, redis, token: str, *, key: str = WECOM_LEADER_LOCK_KEY, ttl_seconds: int = LEADER_LOCK_TTL_SECONDS):
        self.redis = redis
        self.token = token
        self.key = key
        self.ttl_seconds = ttl_seconds

    def acquire_or_renew(self) -> bool:
        if self.redis is None:
            return False
        if self.held():
            return self.renew()
        return bool(self.redis.set(self.key, self.token, nx=True, ex=self.ttl_seconds))

    def held(self) -> bool:
        if self.redis is None:
            return False
        current = self.redis.get(self.key)
        if isinstance(current, bytes):
            current = current.decode("utf-8")
        return current == self.token

    def renew(self) -> bool:
        if self.redis is None:
            return False
        renewed = self.redis.eval(self._script(), 1, self.key, self.token, self.ttl_seconds)
        return bool(renewed)

    @staticmethod
    def _script() -> str:
        return _RENEW_LOCK_SCRIPT


class MonotonicClock:
    def now(self) -> float:
        return time.monotonic()


class TurnRequest:
    """每个渠道从本轮身份中独立选择知识库写入人。"""

    def __init__(self, session: LongConnectionSession, turn):
        self.session = session
        self.turn = turn
        self.channel = session.channel
        self.user_message = turn.user_message
        self.external_user_id = turn.external_user_id
        self.session_id = turn.session_id
        self.cancelled = False

    def publish(self, text: str) -> None:
        self.session.note_generated(self.turn, text or "")

    def finish(self) -> None:
        self.session.complete_turn(self.turn)

    def add_generated_file(self, filename: str, content: bytes) -> None:
        self.session.note_file(self.turn, filename, content)

    def fail(self, message: str | None = None) -> None:
        self.session.fail_turn(self.turn, message)


class LongConnectionSession(ABC):
    """锁内登记、取消和保存同一会话的轮次。发送协议与附件顺序由各渠道决定。"""

    reply_finished_log: str

    def __init__(self, channel, agent_runner, clock):
        self.channel = channel
        self.agent_runner = agent_runner
        self.clock = clock or MonotonicClock()
        self._lock = threading.Lock()
        self._turns = {}

    @abstractmethod
    def complete_turn(self, turn) -> None: ...

    @abstractmethod
    def fail_turn(self, turn, message: str | None = None) -> None: ...

    @abstractmethod
    def _send_final(self, turn, content: str) -> list[tuple[str, bytes]] | None: ...

    def _register_locked(self, request: TurnRequest) -> str | None:
        turn = request.turn
        turn.request = request
        self._turns[turn.session_key] = turn
        if incoming_message_is_org_control(self.channel, actor_or_none(self.channel, turn.external_user_id), turn.user_message):
            return None
        refusal = refusal_for_user_text(turn.user_message)
        if refusal:
            turn.closed = True
            self._turns.pop(turn.session_key, None)
        else:
            self._persist_user(turn)
        return refusal

    def tick(self) -> None:
        now = self.clock.now()
        with self._lock:
            for turn in list(self._turns.values()):
                self._apply_deadline(turn, now)

    def note_generated(self, turn, text: str) -> None:
        with self._lock:
            if turn.closed or (turn.request and turn.request.cancelled):
                return
            turn.generated = text

    def note_file(self, turn, filename: str, content: bytes) -> None:
        if not isinstance(content, bytes) or not content:
            return
        with self._lock:
            if turn.closed or (turn.request and turn.request.cancelled):
                return
            if any(existing == filename for existing, _content in turn.files):
                return
            turn.files.append((filename, content))

    def _interrupt_locked(self, turn) -> None:
        if turn.request is not None:
            turn.request.cancelled = True
        turn.closed = True
        self._turns.pop(turn.session_key, None)
        logger.info(self.reply_finished_log, self.channel.id, "interrupted")

    def _apply_deadline(self, turn, now: float) -> None:
        if turn.closed:
            return
        if now - turn.started_at < STREAM_DEADLINE_SECONDS - STREAM_FINISH_LEAD_SECONDS:
            return
        if turn.request is not None:
            turn.request.cancelled = True
        turn.closed = True
        self._send_final(turn, TIMEOUT_TEXT)
        self._persist_assistant(turn, TIMEOUT_TEXT)
        self._turns.pop(turn.session_key, None)
        logger.info(self.reply_finished_log, self.channel.id, "timeout")

    def _persist_user(self, turn) -> None:
        from apps.opspilot.models import SkillConversationMessage
        from apps.opspilot.services.skill_channel_chat_service import append_message, get_or_create_conversation

        conversation = get_or_create_conversation(self.channel, turn.external_user_id, turn.session_id or None)
        append_message(conversation, SkillConversationMessage.ROLE_USER, turn.user_message)

    def _persist_assistant(self, turn, content: str) -> None:
        from apps.opspilot.models import SkillConversationMessage
        from apps.opspilot.services.skill_channel_chat_service import append_message, get_or_create_conversation
        from apps.opspilot.services.skill_memory_service import maybe_schedule_skill_memory_write

        conversation = get_or_create_conversation(self.channel, turn.external_user_id, turn.session_id or None)
        append_message(conversation, SkillConversationMessage.ROLE_ASSISTANT, content)
        maybe_schedule_skill_memory_write(conversation)
