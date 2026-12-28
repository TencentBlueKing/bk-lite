"""Stargazer 主机采集器的 Prometheus 文本输出。"""

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any


def escape_prometheus_label_value(value: Any) -> str:
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def format_prometheus_labels(**labels: Any) -> str:
    return ",".join(f'{key}="{escape_prometheus_label_value(value)}"' for key, value in labels.items())


def metric_value(data: dict[str, Any], *keys: str, default: Any = 0) -> Any:
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    return default


def append_gauge(lines: list[str], name: str, labels: str, value: Any, timestamp: int, help_text: str = "") -> None:
    lines.append(f"# HELP {name} {help_text or name}")
    lines.append(f"# TYPE {name} gauge")
    lines.append(f"{name}{{{labels}}} {value} {timestamp}")


@dataclass
class _MetricFamily:
    help_line: str | None = None
    type_line: str | None = None
    samples: list[str] = field(default_factory=list)


def group_metric_exposition(lines: list[str]) -> list[str]:
    """按指标首次出现的顺序输出，保留首条 HELP、TYPE 和全部原始样本。"""
    families: defaultdict[str, _MetricFamily] = defaultdict(_MetricFamily)
    for line in lines:
        if line.startswith("# HELP "):
            family = families[line[7:].partition(" ")[0]]
            if family.help_line is None:
                family.help_line = line
        elif line.startswith("# TYPE "):
            family = families[line[7:].partition(" ")[0]]
            if family.type_line is None:
                family.type_line = line
        elif line:
            name = line.split("{", 1)[0].split(" ", 1)[0]
            families[name].samples.append(line)

    out: list[str] = []
    for name, family in families.items():
        out.append(family.help_line or f"# HELP {name} {name}")
        out.append(family.type_line or f"# TYPE {name} gauge")
        out.extend(family.samples)
    return out
