"""MLOps 内置工具的两份发布记录名单。

构造参数、工具说明和运行时配置都走这张表。空名单不写键。
"""

import json
from dataclasses import dataclass
from typing import Any, Optional


@dataclass(frozen=True)
class MlopsBinding:
    tool_name: str
    config_key: str
    param_description: str
    unbound_message: str
    label: str


MLOPS_BINDINGS: tuple[MlopsBinding, ...] = (
    MlopsBinding(
        tool_name="mlops_predict_timeseries",
        config_key="serving_ids",
        param_description="已绑定的时序预测服务 ID 列表",
        unbound_message="智能体还没有绑定时序预测服务",
        label="时序预测服务",
    ),
    MlopsBinding(
        tool_name="mlops_predict_log_clustering",
        config_key="log_clustering_serving_ids",
        param_description="已绑定的日志聚类发布记录 ID 列表",
        unbound_message="智能体还没有绑定日志聚类发布记录",
        label="日志聚类发布记录",
    ),
)


def constructor_params() -> list[dict]:
    return [
        {
            "name": binding.config_key,
            "type": "string",
            "required": False,
            "description": binding.param_description,
        }
        for binding in MLOPS_BINDINGS
    ]


def binding_for(tool_name: str) -> MlopsBinding:
    for binding in MLOPS_BINDINGS:
        if binding.tool_name == tool_name:
            return binding
    raise KeyError(tool_name)


def parse_serving_ids(raw: Any) -> list[int]:
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            raw = json.loads(text)
        except json.JSONDecodeError:
            raw = [part.strip() for part in text.split(",") if part.strip()]
    if isinstance(raw, int) and not isinstance(raw, bool):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    parsed = []
    for item in raw:
        try:
            if isinstance(item, bool):
                continue
            parsed.append(int(item))
        except (TypeError, ValueError):
            continue
    return parsed


def resolve_bound_serving(configurable: dict, binding: MlopsBinding, serving_id: Optional[int]) -> tuple[Optional[dict], str]:
    bound = parse_serving_ids((configurable or {}).get(binding.config_key))
    if not bound:
        return None, binding.unbound_message
    names = _serving_names(binding, bound)
    if len(bound) == 1:
        chosen = bound[0]
    else:
        try:
            chosen = int(serving_id)
        except (TypeError, ValueError):
            chosen = None
        if chosen not in bound:
            options = "、".join(f"{item}:{names.get(item, '')}" for item in bound)
            return None, f"serving_id 必须是已绑定的服务之一：{options}"
    return {"id": chosen, "name": names.get(chosen, "")}, ""


def prompts_by_tool(tool_kwargs: Optional[dict]) -> dict[str, str]:
    kwargs = tool_kwargs or {}
    prompts = {}
    for binding in MLOPS_BINDINGS:
        bound = parse_serving_ids(kwargs.get(binding.config_key))
        if not bound:
            prompts[binding.tool_name] = f"尚未绑定{binding.label}。"
            continue
        names = _serving_names(binding, bound)
        listed = "、".join(f"{item}:{names.get(item, '')}" for item in bound)
        if len(bound) == 1:
            prompts[binding.tool_name] = f"已绑定的{binding.label}（id:名称）：{listed}。当前只有一个，调用时不用传 serving_id。"
        else:
            prompts[binding.tool_name] = f"已绑定的{binding.label}（id:名称）：{listed}。调用时必须传列表中的 serving_id。"
    return prompts


def copy_mlops_bindings(extra_config: dict, mlops_kwargs: Optional[dict]) -> None:
    source = mlops_kwargs or {}
    for binding in MLOPS_BINDINGS:
        raw = source.get(binding.config_key)
        if raw is None or raw == "":
            continue
        if not parse_serving_ids(raw):
            continue
        extra_config[binding.config_key] = raw


def _serving_names(binding: MlopsBinding, serving_ids: list[int]) -> dict[int, str]:
    # 发布记录模型导入时会初始化 MinIO 存储，和现有时序名称查询一样不放在模块导入路径上。
    if binding.config_key == "serving_ids":
        from apps.mlops.models.timeseries_predict import TimeSeriesPredictServing as model
    else:
        from apps.mlops.models.log_clustering import LogClusteringServing as model

    rows = model.objects.filter(id__in=serving_ids).values("id", "name")
    return {row["id"]: row["name"] for row in rows}
