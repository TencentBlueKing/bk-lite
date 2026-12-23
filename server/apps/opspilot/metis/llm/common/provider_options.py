"""Wire-level options shared by host HTTP and standalone model clients."""

import os

# Vendor test uses requests GET /models; chat uses the OpenAI Python SDK
# (User-Agent OpenAI/Python + X-Stainless-*). Some reverse proxies return
# 403 "Your request was blocked" for the SDK while curl/Postman still work.
_OPENAI_COMPAT_USER_AGENT = "curl/8.7.1"


def openai_compat_user_agent_headers() -> dict[str, str]:
    """Public ChatOpenAI headers. Values must be str; langchain rejects omit."""
    return {"User-Agent": _OPENAI_COMPAT_USER_AGENT}


def _build_openai_thinking_extra_body(model: str, show_think: bool) -> dict:
    """Build OpenAI-compatible ``extra_body`` toggles for thinking/reasoning mode.

    DeepSeek V4（含 ``deepseek-v4-flash``）默认开启 thinking。官方 API 用
    ``thinking.type``，DashScope 等兼容网关用 ``enable_thinking``；两边都写，
    避免 ``show_think=false`` 时仍默认思考并把旁白打进正文。

    未识别的模型不写这些字段，避免官方 OpenAI 因未知参数返回 400。
    ``suppress_default_thinking`` 只强制已识别、默认会开思考的厂商族写关闭字段，
    不会给未识别模型补 ``enable_thinking`` / ``thinking``。

    Qwen3 同类：DashScope 认顶层 ``enable_thinking``，vLLM / 本地 OpenAI 兼容
    服务只认 ``chat_template_kwargs.enable_thinking``。只写顶层字段会被静默忽略，
    思考占满 ``max_tokens`` 后 ``content`` 为空。网关模型 ID ``auto`` 按 Qwen 处理。
    """
    model_lower = (model or "").lower()
    if model_lower == "auto" or "qwen" in model_lower:
        return {
            "enable_thinking": show_think,
            "chat_template_kwargs": {"enable_thinking": show_think},
        }
    if "deepseek" in model_lower:
        return {
            "thinking": {"type": "enabled" if show_think else "disabled"},
            "enable_thinking": show_think,
        }
    if "gemma" in model_lower:
        return {"chat_template_kwargs": {"enable_thinking": show_think}}
    return {}


def _isolated_thinking_extra_body(request) -> dict:
    """Thinking flags for an isolated call.

    Known families that default thinking on get an explicit disable payload.
    ``suppress_default_thinking`` forces that disable payload even when
    ``show_think`` is set. Unrecognized models, including official OpenAI ids,
    stay empty so unknown ``enable_thinking`` / ``thinking`` keys cannot 400.
    """
    extra = request.extra_config or {}
    suppress = bool(extra.get("suppress_default_thinking"))
    show_think = False if suppress else bool(extra.get("show_think", False))
    return _build_openai_thinking_extra_body(request.model, show_think)


# 部分推理/新一代模型网关拒绝自定义 temperature（即使传 1 也会 400）。
_FIXED_UNIT_TEMPERATURE_PREFIXES = ("gpt-5", "o1", "o3", "o4-mini", "kimi", "moonshot", "k3")


def _normalize_llm_model_id(model_name: str) -> str:
    name = str(model_name or "").strip().lower()
    if "/" in name:
        name = name.rsplit("/", 1)[-1]
    return name


def _is_fixed_unit_temperature_model(model_name: str, vendor_type: str = "") -> bool:
    name = _normalize_llm_model_id(model_name)
    vendor = str(vendor_type or "").strip().lower()
    if vendor in {"kimi", "moonshot"}:
        return True
    for prefix in _FIXED_UNIT_TEMPERATURE_PREFIXES:
        if name == prefix or name.startswith(f"{prefix}-") or name.startswith(f"{prefix}."):
            return True
    return False


def resolve_gateway_temperature(model_name: str, requested: float | None, vendor_type: str = "") -> float | None:
    """Return the requested temperature, or None when the gateway rejects the field.

    None means omit ``temperature`` from the HTTP body. Sending the documented
    unit value (1) is not safer: some o1 / gpt-5 / Kimi gateways still 400.
    """
    if _is_fixed_unit_temperature_model(model_name, vendor_type):
        return None
    return requested


def resolve_model_timeout(request=None, timeout=None, default: float = 300.0) -> float:
    """解析 LLM 客户端超时，允许请求级 extra_config 覆盖全局环境变量。"""
    if timeout is not None:
        raw_timeout = timeout
    else:
        extra_config = request.extra_config if request and request.extra_config else {}
        raw_timeout = os.getenv("LLM_INVOKE_TIMEOUT", "300")
        for config_key in ("timeout", "request_timeout", "llm_timeout"):
            configured_timeout = extra_config.get(config_key)
            if configured_timeout is not None:
                raw_timeout = configured_timeout
                break
    try:
        resolved_timeout = float(raw_timeout)
    except (TypeError, ValueError):
        resolved_timeout = default
    return max(resolved_timeout, 1.0)


_ANTHROPIC_DEFAULT_BASE = "https://api.anthropic.com"
_ANTHROPIC_VERSION = "2023-06-01"


def normalize_anthropic_compatible_api_base(api_base: str, vendor_type: str = "") -> str:
    """Normalize vendor Anthropic-compatible base URLs.

    DeepSeek 官方 Anthropic 兼容入口为 ``https://api.deepseek.com/anthropic``。
    若配置成 OpenAI 根地址（``https://api.deepseek.com`` / ``.../v1``），
    再拼 ``/v1/messages`` 会打到错误路径，表现为模型“收到空消息”。
    """
    base = (api_base or "").strip().rstrip("/")
    if not base or base == "https://api.openai.com":
        return "https://api.anthropic.com"
    vendor = (vendor_type or "").strip().casefold()
    if vendor == "deepseek":
        if base.endswith("/anthropic"):
            return base
        if base.endswith("/v1"):
            base = base[: -len("/v1")]
        if base.rstrip("/") == "https://api.deepseek.com":
            return "https://api.deepseek.com/anthropic"
    return base


def normalize_messages_url(api_base: str) -> str:
    """Return the /v1/messages URL for the given api_base.

    Defaults to the official Anthropic base when api_base is empty.
    """
    base = (api_base or _ANTHROPIC_DEFAULT_BASE).rstrip("/")
    return f"{base}/v1/messages"


def build_anthropic_headers(api_key: str) -> dict:
    """Build the HTTP headers required by the Anthropic messages API."""
    return {
        "x-api-key": api_key,
        "anthropic-version": _ANTHROPIC_VERSION,
        "content-type": "application/json",
    }
