"""将 IM 渠道配置中的旧字段名补到当前字段名。"""

from typing import Any


def fill_channel_config_aliases(config: dict[str, Any] | None, aliases: dict[str, tuple[str, ...]]) -> dict[str, Any]:
    result = dict(config or {})
    for target, source_keys in aliases.items():
        if result.get(target):
            continue
        for source in source_keys:
            if result.get(source):
                result[target] = result[source]
                break
    return result
