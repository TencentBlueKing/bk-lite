from dataclasses import dataclass, field
from typing import Iterable, Literal, Optional

from pydantic import BaseModel, Field


class AskUserInput(BaseModel):
    question: str = Field(description="完整的一句问句，具体、引用用户原话或当前上下文里的关键词。脱离上下文用户也能看懂。")
    question_type: Literal["single_select", "multi_select", "confirm", "text"] = Field(
        description="single_select=N选1; multi_select=N选若干; confirm=是/否; text=开放式输入"
    )
    options: list[str] | None = Field(
        default=None,
        description="single_select/multi_select 必填，选项必须来自真实查询结果，至少 2 项；类型很多时也要全部放入，前端会显示下拉框。其他类型必须为 None。禁止用纯文本列出选项。",
    )
    detail: str = Field(default="", description="和问题一起交付给用户的结果。用户要先看结果再选择时，把所问的结论与必要依据写在这里，涉及计算时给出对应算式和结果。提问前的正文不会保留。仅询问用户偏好或缺少的参数时可留空。")


class AskParameterInput(AskUserInput):
    question_type: Literal["single_select", "multi_select", "text"] = Field(description="只补充缺失的业务信息。用具体参数值单选、多选或请求用户输入。执行确认由平台生成。")


@dataclass(frozen=True)
class ChoiceOptionGuard:
    target_label: str
    allowed_options: list[str]
    allowed_aliases: set[str] = field(default_factory=set)
    single_option_message: str = ""
    block_message: str = ""


def _option_matches_allowed(option: str, allowed_options: Iterable[str], allowed_aliases: set[str]) -> bool:
    value = option.strip()
    if value in allowed_aliases:
        return True
    return any(name and (value == name or name in value) for name in allowed_options)


def validate_user_choice_options(
    *,
    question_type: str,
    options: Optional[list[str]],
    guard: Optional[ChoiceOptionGuard],
) -> str:
    if not guard or question_type not in {"single_select", "multi_select"}:
        return ""

    if guard.block_message:
        return guard.block_message

    normalized_options = options or []
    if not normalized_options:
        return ""

    allowed_options = [option for option in guard.allowed_options if option]
    if not allowed_options:
        return ""

    if len(allowed_options) == 1 and guard.single_option_message:
        return guard.single_option_message

    invalid_options = [option for option in normalized_options if not _option_matches_allowed(option, allowed_options, guard.allowed_aliases)]
    if not invalid_options:
        return ""

    allowed = "、".join(allowed_options)
    invalid = "、".join(invalid_options)
    return f"检测到 {guard.target_label}选择项不是来自真实配置，已阻止向用户展示。" f"真实可用{guard.target_label}只有：{allowed}。无效选项：{invalid}。" "请先调用工具查询真实目标位置，或仅使用真实名称重新发起选择。"
