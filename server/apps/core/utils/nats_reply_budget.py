"""NATS 单条回包的大小边界。

平台默认单条上限是 1MB。正文按 900KB 预算，给成功信封留余量。
超限直接失败，不截断，也不把超出的部分夹进结果。
"""

from __future__ import annotations

import json
from typing import Any

# 未连上服务端、读不到 INFO 里的 max_payload 时，按平台默认 1MB。
NATS_DEFAULT_MAX_PAYLOAD = 1_048_576

# 查询结果正文预算。{"success": true, "result": ...} 还要占一层信封。
NATS_REPLY_BODY_MAX_BYTES = 900_000

REPLY_TOO_LARGE_MESSAGE = "结果超出单条消息上限，请缩小范围"


class ReplyTooLarge(Exception):
    """结果放不进一条 NATS 消息。"""


def json_size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, default=str).encode("utf-8"))


class ReplyBodyBudget:
    """按 JSON 数组的真实字节累加。装不下时返回 False，调用方停止继续取数。"""

    def __init__(self, limit: int | None = None):
        self.limit = NATS_REPLY_BODY_MAX_BYTES if limit is None else limit
        self.size = 2
        self.rows: list[Any] = []

    def add(self, item: Any) -> bool:
        piece = json_size(item)
        extra = piece if not self.rows else piece + 2
        if self.size + extra > self.limit:
            return False
        self.rows.append(item)
        self.size += extra
        return True
