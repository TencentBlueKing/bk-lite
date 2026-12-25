"""节点发行包对监控内置插件的只读访问。导出命令可离线使用源码，不要求启动监控。"""

import json
from collections.abc import Iterator
from pathlib import Path

from django.conf import settings


def plugin_directories(collector: str | None = None) -> Iterator[Path]:
    try:
        from apps.monitor.constants.plugin import PluginConstants
    except ModuleNotFoundError as exc:
        if exc.name != "apps.monitor":
            raise
        return

    seen = set()
    for directory in (PluginConstants.DIRECTORY, PluginConstants.ENTERPRISE_DIRECTORY):
        root = Path(settings.BASE_DIR) / directory
        if collector is not None:
            root /= collector
        if not root.is_dir():
            continue
        for path in root.rglob("metrics.json"):
            if path.parent not in seen:
                seen.add(path.parent)
                yield path.parent


def plugin_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def plugin_definitions(collector: str | None = None) -> Iterator[tuple[Path, dict]]:
    for directory in plugin_directories(collector):
        metrics = plugin_json(directory / "metrics.json")
        if metrics:
            yield directory, metrics


def release_templates(directory: Path):
    from apps.monitor.management.utils import parse_template_filename

    for path in sorted(directory.glob("*.j2")):
        name, kind, file_type = parse_template_filename(path.name)
        if name and kind in {"child", "base"}:
            yield name, kind, file_type, path.read_bytes()
