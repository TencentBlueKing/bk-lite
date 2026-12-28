"""数值转换失败时使用调用方给定的值。取值、范围和权限判断由业务层负责。"""


def int_or_default(value, default: int | None = None) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def float_or_default(value, default: float | None = None) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
