import re

DEFAULT_MAX_SERIES = 20
HARD_MAX_SERIES = 500
_LEGEND_TOKEN = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")


def clamp_max_series(value) -> int:
    """Default 20 if missing/invalid; clamp to [1, 500]."""
    if value is None:
        return DEFAULT_MAX_SERIES
    try:
        n = int(value)
    except (TypeError, ValueError):
        return DEFAULT_MAX_SERIES
    if n < 1:
        return 1
    if n > HARD_MAX_SERIES:
        return HARD_MAX_SERIES
    return n


def format_series_legend(metric: dict) -> str:
    if not metric:
        return "series"
    name = metric.get("__name__")
    labels = {k: v for k, v in metric.items() if k != "__name__"}
    if not labels:
        return name if name else "series"
    label_parts = ",".join(f'{k}="{v}"' for k, v in sorted(labels.items()))
    if name:
        return f"{name}{{{label_parts}}}"
    return f"{{{label_parts}}}"


def apply_legend(template: str, metric: dict, series_count: int) -> str:
    """图例按这条序列的标签替换。没填图例时用指标名。

    ``{{device}}`` 取该序列的标签。没有这种记号时，一条序列用整句图例；
    多条序列在图例后接上标签，避免同名叠成一条线。
    """
    text = (template or "").strip()
    labels = metric if isinstance(metric, dict) else {}
    if not text:
        return format_series_legend(labels)
    if not _LEGEND_TOKEN.search(text):
        if series_count <= 1:
            return text
        return f"{text} {format_series_legend(labels)}"

    def replace(match: re.Match) -> str:
        key = match.group(1)
        if key == "__name__":
            return str(labels.get("__name__") or "")
        return str(labels.get(key) or "")

    rendered = _LEGEND_TOKEN.sub(replace, text).strip()
    return rendered or format_series_legend(labels)
