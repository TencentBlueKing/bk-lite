"""多实例工具的选择和批量装配。各工具负责连接参数、校验与驱动调用。"""

import json
from collections.abc import Callable
from typing import Any

from langchain_core.runnables import RunnableConfig

from apps.opspilot.metis.llm.tools.common.credentials import (
    CredentialAdapter,
    CredentialItem,
    CredentialValidationError,
    NormalizedCredentials,
    normalize_credentials,
)

Instance = dict[str, Any]


def normalize_text(value: Any) -> str:
    return "" if value is None else str(value)


def normalize_int(value: Any, default: int) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


def instance_fields(row: Instance, fields: tuple[str, ...], fallback_name: str, fallback_id: str, port: int) -> Instance:
    values = {key: row.get(key) for key in fields}
    for key, value in values.items():
        if key == "port":
            values[key] = normalize_int(value, port)
        elif key != "ssl":
            values[key] = normalize_text(value)
    values["id"] = values["id"] or fallback_id
    values["name"] = values["name"] or fallback_name
    return values


class InstanceCredentialAdapter(CredentialAdapter):
    key: str
    label: str
    normalize: Callable[[Instance, str, str], Instance]
    reject_legacy_selection = False

    def validate(self, config: Instance) -> None:
        if not config.get("host"):
            raise CredentialValidationError(f"{self.label} host is required")

    def get_display_name(self, source: Instance, index: int) -> str:
        return source.get("name") or f"{self.label} - {index + 1}"

    def parse(self, raw: Any) -> list[Instance]:
        if not raw:
            return []
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError:
                return []
        if not isinstance(raw, list):
            return []
        # 保留原始位置编号，跳过无效行后不重排 ID。
        return [
            self.normalize(item, f"{self.label} - {index}", f"{self.key}-{index}")
            for index, item in enumerate(raw, start=1)
            if isinstance(item, dict)
        ]

    def configured(self, data: Instance) -> tuple[list[Instance], str]:
        instances = self.parse(data.get(f"{self.key}_instances"))
        return instances, normalize_text(data.get(f"{self.key}_default_instance_id"))

    def resolve(self, rows: list[Instance], default_id: str, name: str | None = None, instance_id: str | None = None) -> Instance:
        if not rows:
            raise ValueError(f"No {self.label} instances configured")
        if instance_id or name:
            field, target = ("id", instance_id) if instance_id else ("name", name)
            for row in rows:
                if row.get(field) == target:
                    return row
            raise ValueError(f"{self.label} instance not found: {target}")
        if default_id:
            for row in rows:
                if row.get("id") == default_id:
                    return row
        return rows[0]

    def single_config(self, config: RunnableConfig | None, name: str | None, instance_id: str | None) -> Instance:
        """直接连接取默认实例。旧式平铺配置不接受显式实例选择。"""
        data = config.get("configurable", {}) if config else {}
        rows, default_id = self.configured(data)
        if rows:
            return self.build_from_credential_item(self.resolve(rows, default_id, name, instance_id))
        if name or instance_id:
            raise ValueError(f"{self.label} instance selection is unavailable for legacy single-instance configuration")
        return self.build_from_flat_config(data)

    def from_runnable(self, config: RunnableConfig | None, name: str | None, instance_id: str | None) -> NormalizedCredentials:
        """批量执行未指定目标时覆盖所有实例。旧配置仍交给通用凭据校验。"""
        data = config.get("configurable", {}) if config else {}
        rows, default_id = self.configured(data)
        if not rows:
            if self.reject_legacy_selection and (name or instance_id):
                raise ValueError(f"{self.label} instance selection is unavailable for legacy single-instance configuration")
            return normalize_credentials(data, self)
        if name or instance_id:
            rows = [self.resolve(rows, default_id, name, instance_id)]
        items = [
            CredentialItem(
                index=index,
                name=row.get("name", f"{self.label} - {index + 1}"),
                raw=row,
                config=self.build_from_credential_item(row),
            )
            for index, row in enumerate(rows)
        ]
        return NormalizedCredentials(mode="single" if len(items) == 1 else "multi", legacy_single=False, items=items)

    def prompt(self, data: Instance) -> str:
        rows, default_id = self.configured(data)
        if not rows:
            return ""
        default = self.resolve(rows, default_id)
        names = ", ".join(row["name"] for row in rows if row.get("name"))
        return (
            f"已配置 {len(rows)} 个 {self.label} 实例，可用实例: {names}。"
            f"默认实例为「{default['name']}」。"
            "当用户未指定实例时，直接使用默认实例执行工具调用，无需向用户询问。"
            "仅当用户明确要求切换实例时，才在工具调用中传入 instance_name 或 instance_id 参数。"
        )
