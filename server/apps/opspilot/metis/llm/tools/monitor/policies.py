"""监控策略查询和经确认后的修改。"""

from typing import Any, Dict, Optional

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.opspilot.metis.llm.tools.monitor.utils import call_monitor_rpc, wrap_error
from apps.opspilot.utils.pending_question import allows_user_questions

MONITOR_POLICY_WRITE_TOOLS = frozenset(
    {
        "monitor_preview_policy_change",
        "monitor_apply_policy_change",
    }
)

_PREVIEW_HINT = (
    "把 summary 原样告诉用户，并调用 request_user_choice，question_type 用 confirm。"
    "用户没确认之前不要调用 monitor_apply_policy_change，也不要说已经保存。"
    "用户确认后，用这次的 action、payload 和 confirm_token 原样调用 monitor_apply_policy_change。"
    "策略组里的规则用组动作，不要改走单策略。"
)


def _runtime_extra(config: Optional[RunnableConfig]) -> dict:
    configurable = config.get("configurable") if isinstance(config, dict) else None
    if not isinstance(configurable, dict):
        return {}
    request = configurable.get("graph_request")
    extra = getattr(request, "extra_config", None) if request is not None else None
    if not isinstance(extra, dict):
        extra = configurable.get("extra_config")
    return extra if isinstance(extra, dict) else {}


def _refuse_unattended(config: Optional[RunnableConfig]):
    if allows_user_questions(_runtime_extra(config)):
        return None
    return wrap_error("当前会话不能修改监控策略")


@tool(description=("列出当前组织可见的监控策略组。子组织只读。" "先用它确认要改的是哪一组，再用组 id 查看规则。同名策略组用 id 区分。"))
def monitor_list_policy_groups(
    monitor_object_id: Optional[int] = None,
    name: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    config: RunnableConfig = None,
) -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {"page": page, "page_size": page_size}
    if isinstance(monitor_object_id, int) and not isinstance(monitor_object_id, bool):
        kwargs["monitor_object_id"] = monitor_object_id
    if isinstance(name, str) and name.strip():
        kwargs["name"] = name.strip()
    return call_monitor_rpc("list_monitor_policy_groups", config, **kwargs)


@tool(description=("查看一个策略组的规则、检测频率、通知和是否只读。" "规则 id 用于修改该规则的告警条件。组内规则不是单策略。"))
def monitor_get_policy_group(group_id: int, config: RunnableConfig = None) -> Dict[str, Any]:
    if isinstance(group_id, bool) or not isinstance(group_id, int) or group_id < 1:
        return wrap_error("group_id 必须是正整数")
    return call_monitor_rpc("get_monitor_policy_group", config, group_id=group_id)


@tool(description=("列出单策略。组内规则不会出现在这里。" "同名时用返回的 id 操作，不要按名称删除或修改。"))
def monitor_list_standalone_policies(
    monitor_object_id: Optional[int] = None,
    name: Optional[str] = None,
    instance_id: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    config: RunnableConfig = None,
) -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {"page": page, "page_size": page_size}
    if isinstance(monitor_object_id, int) and not isinstance(monitor_object_id, bool):
        kwargs["monitor_object_id"] = monitor_object_id
    if isinstance(name, str) and name.strip():
        kwargs["name"] = name.strip()
    if isinstance(instance_id, str) and instance_id.strip():
        kwargs["instance_id"] = instance_id.strip()
    return call_monitor_rpc("list_standalone_monitor_policies", config, **kwargs)


@tool(description=("查看一条单策略的告警条件。" "如果结果说明它属于策略组，停止按单策略修改，改用返回的 group_id 走策略组。"))
def monitor_get_standalone_policy(policy_id: int, config: RunnableConfig = None) -> Dict[str, Any]:
    if isinstance(policy_id, bool) or not isinstance(policy_id, int) or policy_id < 1:
        return wrap_error("policy_id 必须是正整数")
    return call_monitor_rpc("get_standalone_monitor_policy", config, policy_id=policy_id)


@tool(description=("查看一台实例所在的策略组，以及覆盖它的单策略。" "instance_id 用监控实例 id，不要用名称或 IP。"))
def monitor_get_instance_policy(instance_id: str, config: RunnableConfig = None) -> Dict[str, Any]:
    if not isinstance(instance_id, str) or not instance_id.strip():
        return wrap_error("instance_id 不能为空")
    return call_monitor_rpc("get_monitor_instance_policy", config, instance_id=instance_id.strip())


@tool(description=("列出某个监控对象上可以用来编写告警条件的指标。" "编写条件时 metric_id 必须来自这里。不要编造指标，也不要写查询语句。"))
def monitor_list_condition_metrics(monitor_object_id: int, config: RunnableConfig = None) -> Dict[str, Any]:
    if isinstance(monitor_object_id, bool) or not isinstance(monitor_object_id, int) or monitor_object_id < 1:
        return wrap_error("monitor_object_id 必须是正整数")
    return call_monitor_rpc("list_monitor_condition_metrics", config, monitor_object_id=monitor_object_id)


@tool(
    description=(
        "预览一次监控策略修改，不保存。"
        "action 只能是 create_standalone、update_standalone、delete_standalone、"
        "create_group、create_group_rule、update_group_rule、update_group_detection、"
        "update_group_notice、update_group_enable、join_group、leave_group、delete_group。"
        "告警条件从 monitor_list_condition_metrics 选已有指标，再写比较方式、阈值、级别和连续周期。"
        "不要写查询语句。策略组规则只改这条规则的条件，机器、检测频率和通知用组动作。"
        "组内规则禁止使用 update_standalone 或 delete_standalone。"
        "返回 summary 后必须 request_user_choice（question_type=confirm）。用户没确认不要保存。"
    )
)
def monitor_preview_policy_change(action: str, payload: dict, config: RunnableConfig = None) -> Dict[str, Any]:
    refused = _refuse_unattended(config)
    if refused:
        return refused
    if not isinstance(action, str) or not action.strip():
        return wrap_error("action 不能为空")
    if not isinstance(payload, dict):
        return wrap_error("payload 必须是对象")
    result = call_monitor_rpc(
        "preview_monitor_policy_change",
        config,
        action=action.strip(),
        payload=payload,
    )
    if result.get("success"):
        result["_next_step_hint"] = _PREVIEW_HINT
    return result


@tool(
    description=("按刚才预览的同一份 action、payload 和 confirm_token 保存监控策略。" "只有用户通过 request_user_choice 确认之后才能调用。" "没确认、内容与预览不一致、或这是策略组规则却用了单策略动作时，都不要说已经保存。")
)
def monitor_apply_policy_change(
    action: str,
    payload: dict,
    confirm_token: str,
    config: RunnableConfig = None,
) -> Dict[str, Any]:
    refused = _refuse_unattended(config)
    if refused:
        return refused
    extra = _runtime_extra(config)
    if extra.get("selected_choice") is not True or extra.get("choice_option") != "yes":
        return wrap_error("请先用 request_user_choice 让用户确认。用户没确认不要保存，也不要说已经保存。")
    if not isinstance(confirm_token, str) or not confirm_token.strip():
        return wrap_error("请使用预览返回的 confirm_token")
    if not isinstance(action, str) or not isinstance(payload, dict):
        return wrap_error("保存内容必须与预览一致")
    return call_monitor_rpc(
        "apply_monitor_policy_change",
        config,
        action=action.strip(),
        payload=payload,
        confirm_token=confirm_token.strip(),
    )
