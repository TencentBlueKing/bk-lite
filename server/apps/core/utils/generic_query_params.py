"""运营分析通用查询的输入契约。上限、异常类型和时间格式由各数据源提供。"""

from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


def filled(value) -> bool:
    if value is None or value == "":
        return False
    return not isinstance(value, (list, dict)) or bool(value)


def slice_distribution(items: list, limit: int | None) -> list:
    return items if limit is None else items[:limit]


class QueryError(Exception):
    def __init__(self, message: str, *, status: str = "failed"):
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass(frozen=True)
class QueryParams:
    error: type[QueryError]

    def mode(self, value, allowed: Collection[str]) -> str:
        mode = str(value or "").strip()
        if not mode:
            raise self.error("分析方式不能为空")
        if mode not in allowed:
            raise self.error("分析方式不受支持")
        return mode

    def reject_unused(self, mode: str, checks: list[tuple[Any, str, tuple[str, ...]]]) -> None:
        blocked = [label for value, label, allowed in checks if mode not in allowed and filled(value)]
        if blocked:
            raise self.error("当前分析方式不支持" + "、".join(blocked))

    def _as_int(self, value, name: str) -> int:
        try:
            if isinstance(value, bool):
                raise ValueError
            return int(value)
        except (TypeError, ValueError) as exc:
            raise self.error(f"{name} 必须是整数") from exc

    def _check_size(self, size: int, max_size: int) -> None:
        if size < 1 or size > max_size:
            raise self.error(f"每页最多 {max_size} 条")

    def page(self, page, page_size, max_size: int) -> tuple[int, int]:
        if page in (None, "") or page_size in (None, ""):
            raise self.error("页码和每页条数必须同时填写")
        page_no = self._as_int(page, "page")
        size = self._as_int(page_size, "page_size")
        if page_no < 1:
            raise self.error("page 必须大于 0")
        self._check_size(size, max_size)
        return page_no, size

    def optional_page(self, page, page_size, max_size: int) -> tuple[int, int] | None:
        if page in (None, "") and page_size in (None, ""):
            return None
        return self.page(page, page_size, max_size)

    def reject_paging(self, page, page_size) -> None:
        if page not in (None, "") or page_size not in (None, ""):
            raise self.error("当前分析方式不支持分页")

    def distribution_limit(self, page, page_size, max_size: int) -> int | None:
        """分布不允许填页码，条数留空时返回全部。"""
        if page not in (None, ""):
            raise self.error("当前分析方式不支持页码")
        if page_size in (None, ""):
            return None
        size = self._as_int(page_size, "page_size")
        self._check_size(size, max_size)
        return size

    def checked_sort(self, order_by, order_dir, allowed: Collection[str]) -> tuple[str, bool] | None:
        field = "" if order_by in (None, "") else str(order_by).strip()
        direction = "" if order_dir in (None, "") else str(order_dir).strip()
        if not field and not direction:
            return None
        if not field or not direction:
            raise self.error("排序和排序方式必须同时填写")
        if direction not in {"asc", "desc"}:
            raise self.error("排序方式不受支持")
        if field not in allowed:
            raise self.error(f"不支持的排序字段: {field}")
        return field, direction == "desc"

    def parse_datetime(self, value) -> datetime:
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        text = str(value or "").strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as exc:
            raise self.error("时间格式错误") from exc
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

    def time_range(self, value, parse_datetime: Callable[[Any], datetime] | None = None) -> tuple[datetime, datetime]:
        if isinstance(value, (list, tuple)) and len(value) == 2:
            start_raw, end_raw = value
        elif isinstance(value, dict) and value.get("start") and value.get("end"):
            start_raw, end_raw = value["start"], value["end"]
        else:
            raise self.error("时间范围格式错误")
        parse = parse_datetime or self.parse_datetime
        start = parse(start_raw)
        end = parse(end_raw)
        if start >= end:
            raise self.error("开始时间必须小于结束时间")
        return start, end
