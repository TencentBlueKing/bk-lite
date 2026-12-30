from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

# 保活 / 步内隐藏正文：走 CUSTOM，不进 TEXT_MESSAGE_*，前端静默，也不落库。
STREAM_KEEPALIVE_EVENT_NAME = "stream_keepalive"
HIDDEN_STEP_TEXT_EVENT_NAME = "planned_step_hidden_text"
PLANNED_EXECUTION_ACTIVITY_EVENT = "planned_execution_activity"
JOB_SUBMITTED_EVENT = "job_submitted"
JOB_TASK_OUTCOME_EVENT = "job_task_outcome"
EPHEMERAL_AGUI_CUSTOM_EVENT_NAMES = frozenset(
    {
        STREAM_KEEPALIVE_EVENT_NAME,
        HIDDEN_STEP_TEXT_EVENT_NAME,
        PLANNED_EXECUTION_ACTIVITY_EVENT,
        JOB_SUBMITTED_EVENT,
    }
)


def is_ephemeral_agui_custom_event(payload) -> bool:
    """识别仅用于本次连接的 SSE 事件，保存会话时应排除。"""
    if not isinstance(payload, dict):
        return False
    return payload.get("type") == "CUSTOM" and payload.get("name") in EPHEMERAL_AGUI_CUSTOM_EVENT_NAMES


class NormalizedToolCall(BaseModel):
    """规范化后的 tool_call 访问器。

    LangChain 的 tool_calls 有时是 dict（{"name","id","args"}），有时是对象
    （带 .name/.id/.args 属性）。本模型把两种形态统一为稳定字段，避免在
    调用点反复写 `tc.get(...) if isinstance(tc, dict) else getattr(...)`。

    注意：仅作只读访问用途，不改变发往 LLM/前端的 tool_call 事件结构。
    """

    name: str = ""
    id: str = ""
    args: Dict[str, Any] = Field(default_factory=dict)
    # 保留原始对象/字典，供需要原样回写 state 的场景（如重试收窄 tool_calls）
    raw: Any = Field(default=None, exclude=True)

    model_config = ConfigDict(arbitrary_types_allowed=True)


def normalize_tool_call(tc: Any) -> NormalizedToolCall:
    """把单个 tool_call（dict 或对象）规范化为 NormalizedToolCall。"""
    if isinstance(tc, dict):
        return NormalizedToolCall(
            name=tc.get("name", "") or "",
            id=tc.get("id", "") or "",
            args=tc.get("args", {}) or {},
            raw=tc,
        )
    return NormalizedToolCall(
        name=getattr(tc, "name", "") or "",
        id=getattr(tc, "id", "") or "",
        args=getattr(tc, "args", {}) or {},
        raw=tc,
    )


def normalize_tool_calls(tool_calls: Optional[List[Any]]) -> List[NormalizedToolCall]:
    """把 tool_calls 列表整体规范化。"""
    return [normalize_tool_call(tc) for tc in (tool_calls or [])]


class ExtraConfig(BaseModel):
    """BasicLLMRequest.extra_config 的强类型视图（只读访问已知键）。

    extra_config 是一个自由格式 dict，由 chat_service 构建并通过 `**extra_config`
    传给业务工具的 configurable。前端发送的 execution_id/thread_id 等请求级
    字段必须原样保留，因此本模型用 extra="allow" 容忍任意额外键，并仅为已知键
    提供类型化访问。不要用本模型替换 dict 本身（会破坏 `**` 展开）。
    """

    model_config = ConfigDict(extra="allow")

    # 请求级字段（前端/调度注入）
    execution_id: Optional[str] = None
    thread_id: Optional[str] = None
    node_id: Optional[str] = None
    trigger_type: Optional[str] = None
    attachment_id: Optional[Any] = None
    show_think: Optional[bool] = None
    enable_rag_source: Optional[bool] = None
    enable_rag_strict_mode: Optional[bool] = None
    matched_skill_packages: List[Any] = Field(default_factory=list)
    enabled_skill_packages: List[Any] = Field(default_factory=list)
    skill_package_capabilities: List[str] = Field(default_factory=list)
    skill_package_reports: Dict[str, Any] = Field(default_factory=dict)
    skill_package_workflows: Dict[str, Any] = Field(default_factory=dict)
    skill_id: Optional[Any] = None
    skill_package_params_overlay: Optional[Dict[str, Any]] = None
    current_image_data: List[str] = Field(default_factory=list)
    input_working_tokens: Optional[int] = None
    context_window_tokens: Optional[int] = None

    # 多实例强制选择
    instance_name: Optional[str] = None
    instance_id: Optional[Any] = None
    require_choice_before_tools: bool = Field(default=False, alias="_require_choice_before_tools")
    multi_instance_options: List[Any] = Field(default_factory=list, alias="_multi_instance_options")

    @classmethod
    def from_raw(cls, raw: Optional[dict]) -> "ExtraConfig":
        """从原始 extra_config dict 构建（None/空容忍）。"""
        return cls.model_validate(raw or {})


class MessageTrimConfig(BaseModel):
    """会话用量估算和历史图片保留策略。"""

    enabled: bool = True
    max_single_message_tokens: int = Field(default=4000, description="单条消息最大 token 数，超出则截断尾部")
    image_retain_recent: int = Field(default=3, description="保留最近 N 条含图片的消息，更早的图片移除仅保留文字")
    trim_tool_message_prefix: str = Field(default="...(内容过长已截断，保留前 {kept} tokens)", description="截断提示模板")


class ToolVerificationSpec(BaseModel):
    """单个工具的验证规格 — 附加在工具元数据中"""

    verify_tool: str = Field(description="用于验证的工具名")
    args_mapping: Dict[str, str] = Field(
        default_factory=dict,
        description="参数映射: {verify_tool_arg: action_tool_arg}，从操作工具的参数中提取验证工具的参数",
    )
    delay_seconds: float = Field(default=0.0, description="验证前等待时间（秒），某些操作需要时间生效")
    description: str = Field(default="", description="验证说明（注入 LLM 上下文）")


class VerificationConfig(BaseModel):
    """全局验证配置 — 附加在 BasicLLMRequest 上"""

    enabled: bool = Field(default=False, description="是否启用执行后验证")
    # 工具级验证规格覆盖（优先级高于工具自带元数据）
    overrides: Dict[str, ToolVerificationSpec] = Field(
        default_factory=dict,
        description="工具名 -> 验证规格覆盖",
    )
    # 验证失败后是否注入上下文让 LLM 处理
    inject_failure_context: bool = Field(default=True, description="验证失败时注入上下文让 LLM 决策")
    # 最大验证重试次数（同一工具调用）
    max_verify_retries: int = Field(default=1, description="验证失败后最多重新验证次数")
    # 重试间隔
    retry_delay_seconds: float = Field(default=5.0, description="重新验证间隔（秒）")


class ToolRollbackSpec(BaseModel):
    """单个工具的回滚规格 — 描述如何在操作失败后恢复到操作前状态

    回滚流程：操作前拍快照 → 执行操作 → 验证结果 → 验证失败时执行回滚
    """

    snapshot_tool: Optional[str] = Field(
        default=None,
        description="操作前拍快照的工具名（None=不拍快照，回滚时由 LLM 自行决定）",
    )
    snapshot_args_mapping: Dict[str, str] = Field(
        default_factory=dict,
        description="快照工具参数映射: {snapshot_tool_arg: action_tool_arg}",
    )
    rollback_tool: Optional[str] = Field(
        default=None,
        description="回滚工具名（None=不可自动回滚，仅提示 LLM）",
    )
    rollback_args_mapping: Dict[str, str] = Field(
        default_factory=dict,
        description="回滚工具静态参数映射: {rollback_tool_arg: action_tool_arg}",
    )
    rollback_snapshot_args: Dict[str, str] = Field(
        default_factory=dict,
        description="从快照结果中提取的回滚参数: {rollback_tool_arg: json_path}，如 {'replicas': 'spec.replicas'}",
    )
    strategy: str = Field(
        default="prompt",
        description="回滚策略: auto(自动回滚) | prompt(注入上下文让LLM决定) | none(不可回滚)",
    )
    description: str = Field(default="", description="回滚说明")


class RollbackConfig(BaseModel):
    """全局回滚配置 — 附加在 BasicLLMRequest 上

    与 VerificationConfig 协作：验证失败 → 触发回滚
    """

    enabled: bool = Field(default=False, description="是否启用回滚能力")
    # 工具级回滚规格覆盖（优先级高于工具自带元数据和注册表）
    overrides: Dict[str, ToolRollbackSpec] = Field(
        default_factory=dict,
        description="工具名 -> 回滚规格覆盖",
    )
    # 验证失败时是否自动触发回滚（仅对 strategy=auto 的工具）
    auto_rollback_on_verify_fail: bool = Field(
        default=True,
        description="验证失败时自动触发回滚（strategy=auto 的工具）",
    )
    # 回滚失败后是否注入上下文让 LLM 处理
    inject_rollback_context: bool = Field(
        default=True,
        description="回滚结果（成功或失败）注入上下文让 LLM 知晓",
    )


class ApprovalConfig(BaseModel):
    """人工审批配置 — 控制危险工具调用前的人类确认"""

    enabled: bool = Field(default=False, description="是否启用审批")
    # 需要审批的工具名列表（空列表=该节点所有工具都需审批）
    tools: List[str] = Field(default_factory=list, description="需要审批的工具名列表，空=全部工具")
    # 审批等待超时
    timeout_seconds: int = Field(default=300, description="审批等待超时（秒）")
    # 超时降级策略
    timeout_fallback: str = Field(default="skip", description="超时降级策略: skip|deny|allow")
    # 无人值守（定时任务）场景策略
    unattended_strategy: str = Field(default="skip", description="无人值守策略: skip|deny|allow")
    # 是否发通知
    notify: bool = Field(default=True, description="是否发送通知（无论审批结果）")
    # 轮询间隔
    poll_interval_seconds: float = Field(default=1.0, description="轮询 Redis 间隔（秒）")


class BasicLLMResponse(BaseModel):
    message: str
    total_tokens: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    llm_call_count: int = 0
    token_usage_calls: List[Dict[str, Any]] = Field(default_factory=list)
    finish_reason: Optional[str] = None
    output_truncated: bool = False
    browser_steps: List[str] = []  # browser_use 步骤信息，格式: ["step1 xxx", "step2 xxx", ..., "最终结果: xxx"]


class ChatHistory(BaseModel):
    event: str
    message: str
    image_data: List[str] = []


class ToolsServer(BaseModel):
    name: str
    url: str = ""
    transport: str = ""
    command: str = ""
    args: list = []
    extra_param_prompt: dict = {}
    extra_tools_prompt: str = ""
    enable_auth: bool = False
    auth_token: str = ""


class BasicLLMRequest(BaseModel):
    skip_ssl_verify: bool = False
    openai_api_base: str = "https://api.openai.com"
    openai_api_key: str = Field(default="", repr=False)
    model: str = "gpt-4o"
    protocol_type: str = "openai"  # "openai" 或 "anthropic"
    vendor_type: str = ""

    system_message_prompt: str = ""
    enable_suggest: bool = False
    enable_query_rewrite: bool = False
    temperature: Optional[float] = None
    max_output_tokens: int = Field(default=0, description="单次输出 token 上限（0=provider 默认）")

    user_message: str = ""

    chat_history: List[ChatHistory] = []

    user_id: Optional[str] = ""
    thread_id: Optional[str] = ""

    naive_rag_request: List[Any] = []

    extra_config: Optional[dict] = {}

    def typed_extra_config(self) -> "ExtraConfig":
        """返回 extra_config 的强类型只读视图（已知键带类型，未知键容忍保留）。"""
        return ExtraConfig.from_raw(self.extra_config)

    graph_user_message: Optional[str] = ""

    tools_servers: List[ToolsServer] = []

    locale: str = "en"  # 用户语言设置，用于 browser-use 输出国际化

    max_model_calls: int = Field(default=0, description="单次请求模型调用硬上限（0=不限制）")
    max_tokens_budget: int = Field(default=0, description="累计 token 预算上限（0=不限制）")
    soft_budget_ratio: float = Field(default=0.8, description="软预算比例（0-1），达到时注入 wrap-up 提示；1.0=禁用软预算")
    # 消息裁剪配置
    message_trim_config: MessageTrimConfig = Field(default_factory=MessageTrimConfig, description="消息裁剪配置")

    # 人工审批配置
    approval_config: ApprovalConfig = Field(default_factory=ApprovalConfig, description="人工审批配置")

    # 执行后验证配置
    verification_config: VerificationConfig = Field(default_factory=VerificationConfig, description="执行后验证配置")

    # 回滚配置
    rollback_config: RollbackConfig = Field(default_factory=RollbackConfig, description="操作回滚配置")

    compaction_enabled: bool = Field(default=True, description="是否按阈值提前裁剪历史消息")
    compaction_max_token_threshold: int = Field(default=0, description="历史裁剪阈值，0 表示按模型上下文窗口计算")
