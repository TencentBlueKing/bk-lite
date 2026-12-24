"""A steering command belongs to exactly one live Pi process, never the next run."""

import asyncio
from contextvars import ContextVar

from asgiref.sync import sync_to_async

from . import pi_process
from .types import RunError


class SteeringInbox:
    def __init__(self, execution_id, read, acknowledge):
        self.execution_id = execution_id
        self.read = sync_to_async(read)
        self.acknowledge = sync_to_async(acknowledge)
        self.sent: dict[str, tuple[str, str]] = {}
        self.consumed: set[str] = set()
        self.receipts: dict[str, asyncio.Future] = {}

    async def deliver(self, writer):
        for instruction in await self.read(self.execution_id):
            key = str(instruction["id"])
            if key in self.sent or key in self.consumed:
                continue
            command = f"steer-{key}"
            # Correlate by a per-run ordinal even when two instructions have identical text.
            text = f"用户追加要求（{len(self.consumed) + len(self.sent) + 1}）：{instruction['message']}"
            receipt = self.receipts[command] = asyncio.get_running_loop().create_future()
            try:
                await pi_process.send(writer, {"type": "steer", "id": command, "message": text})
                if await asyncio.wait_for(receipt, timeout=5):
                    self.sent[key] = (text, instruction["message"])
            finally:
                self.receipts.pop(command, None)

    def receive(self, frame):
        receipt = self.receipts.get(frame.get("id"))
        if frame.get("type") != "response" or receipt is None:
            return False
        if not receipt.done():
            receipt.set_result(frame.get("success") and (frame.get("data") or {}).get("disposition") == "queued")
        return True

    async def confirm(self, messages):
        confirmed = []
        # Pi's RPC receipt only acknowledges enqueue. Check the post-compaction input.
        texts = set()
        for message in messages:
            if message["role"] != "user":
                continue
            content = message.get("content")
            if isinstance(content, str):
                texts.add(content)
            elif isinstance(content, list):
                texts.update(part.get("text") for part in content if part.get("type") == "text")
        for key, (text, message) in list(self.sent.items()):
            if text in texts:
                if not await self.acknowledge(self.execution_id, key):
                    raise RunError("追加指令不再属于当前任务")
                self.consumed.add(key)
                del self.sent[key]
                confirmed.append({"id": key, "message": message})
        return confirmed


active_inbox: ContextVar[SteeringInbox | None] = ContextVar("active_conversation_inbox", default=None)
