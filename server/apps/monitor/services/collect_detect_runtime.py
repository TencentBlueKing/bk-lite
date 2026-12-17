import base64
import os
import re
import shlex

from apps.monitor.utils.plugin_controller import Controller

DEFAULT_OUTPUT_LIMIT = 8192
_OUTPUT_BLOCK_PATTERN = re.compile(r"(?ms)^\s*\[\[outputs\.[^\]]+\]\].*?(?=^\s*\[\[|\Z)")
_SECRET_ASSIGNMENT_PATTERN = re.compile(r"(?i)\b(password|passwd|token|secret|private_key|passphrase)\s*=\s*([^\s,;]+)")


def _collect_detect_output_limit() -> int:
    try:
        value = int(os.getenv("COLLECT_DETECT_OUTPUT_LIMIT", str(DEFAULT_OUTPUT_LIMIT)))
    except (TypeError, ValueError):
        return DEFAULT_OUTPUT_LIMIT
    return value if value > 0 else DEFAULT_OUTPUT_LIMIT


def sidecar_node_render_variables(node) -> dict:
    """与 Sidecar.get_variables 的 node__* 键对齐，供探测路径做 ${node.*} 替换。"""
    ip = str(getattr(node, "ip", "") or "")
    return {
        "node__id": str(getattr(node, "id", "") or ""),
        "node__cloud_region": str(getattr(node, "cloud_region_id", "") or ""),
        "node__name": str(getattr(node, "name", "") or ""),
        "node__ip": ip,
        "node__ip_filter": ip.replace(".", "-").replace("*", "-").replace("*", ">"),
        "node__operating_system": str(getattr(node, "operating_system", "") or ""),
        "node__collector_configuration_directory": str(getattr(node, "collector_configuration_directory", "") or ""),
    }


def substitute_sidecar_node_variables(config_content: str, node) -> str:
    """探测不走 Sidecar 拉配置，用正式下发同一套 ${node.*} 替换。"""
    if node is None or not config_content:
        return config_content
    from apps.node_mgmt.services.sidecar import Sidecar

    return Sidecar.render_template(config_content, sidecar_node_render_variables(node))


def script_isolation_name_prefixes(config_id) -> list:
    """child name_prefix 可能是 bklite_script_{id}_ 或仅 {id}_，调试展示都要剥掉。"""
    text = str(config_id or "").strip()
    if not text:
        return []
    prefixes = []
    for item in (f"bklite_script_{text}_", f"{text}_"):
        if item not in prefixes:
            prefixes.append(item)
    return prefixes


def render_preflight_telegraf_config(template_content: str, context: dict) -> str:
    rendered = render_telegraf_config_template(template_content, context)
    return disable_real_outputs(rendered)


def render_telegraf_config_template(template_content: str, context: dict) -> str:
    return Controller({}).render_template(
        template_content,
        context,
        escape_toml_strings=True,
    )


def disable_real_outputs(config_content: str) -> str:
    """探测与正式采集共用同一套 input 配置；仅去掉真实 output，避免写入 VictoriaMetrics。"""
    without_outputs = _OUTPUT_BLOCK_PATTERN.sub("", config_content).rstrip()
    stdout_output = """

[[outputs.file]]
  files = ["stdout"]
  data_format = "influx"
"""
    return f"{without_outputs}{stdout_output}"


def _quote_powershell_literal(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def build_telegraf_detect_execution(
    operating_system: str,
    executable_path: str,
    config_file_name: str,
    config_content: str,
) -> tuple[str, str]:
    if operating_system == "linux":
        config_path = f"/tmp/{config_file_name}"
        quoted_path = shlex.quote(config_path)
        quoted_telegraf = shlex.quote(executable_path)
        command = (
            "set -e\n"
            f"trap 'rm -f {quoted_path}' EXIT\n"
            f"cat > {quoted_path} <<'BK_LITE_TELEGRAF_PREFLIGHT_EOF'\n"
            f"{config_content}\n"
            "BK_LITE_TELEGRAF_PREFLIGHT_EOF\n"
            f"{quoted_telegraf} --once --config {quoted_path}"
        )
        return command, "sh"

    if operating_system == "windows":
        encoded_content = base64.b64encode(config_content.encode("utf-8")).decode("ascii")
        quoted_name = _quote_powershell_literal(config_file_name)
        quoted_telegraf = _quote_powershell_literal(executable_path)
        command = (
            "$ErrorActionPreference = 'Stop'\n"
            f"$configPath = Join-Path $env:TEMP {quoted_name}\n"
            "$telegrafExitCode = 1\n"
            "try {\n"
            f"  [IO.File]::WriteAllBytes($configPath, [Convert]::FromBase64String('{encoded_content}'))\n"
            f"  & {quoted_telegraf} --once --config $configPath\n"
            "  $telegrafExitCode = $LASTEXITCODE\n"
            "} finally {\n"
            "  Remove-Item -LiteralPath $configPath -Force -ErrorAction SilentlyContinue\n"
            "}\n"
            "exit $telegrafExitCode"
        )
        return command, "powershell"

    raise ValueError(f"不支持的节点操作系统: {operating_system}")


def sanitize_execution_result(raw_result, sensitive_values=None, output_limit=None) -> dict:
    """成功判定只信任执行器返回的 success / exit_code，不做 stdout/stderr 文案推断。"""
    if output_limit is None:
        output_limit = _collect_detect_output_limit()
    sensitive_values = [str(item) for item in (sensitive_values or []) if item not in (None, "")]
    if not isinstance(raw_result, dict):
        stdout, stdout_truncated = _redact_and_truncate(raw_result, sensitive_values, output_limit)
        return {
            "success": True,
            "stdout": stdout,
            "stderr": "",
            "exit_code": 0,
            "code": "",
            "stdout_truncated": stdout_truncated,
            "stderr_truncated": False,
        }

    stdout = raw_result.get("stdout", raw_result.get("result", ""))
    stderr = raw_result.get("stderr", raw_result.get("error", ""))
    stdout, stdout_truncated = _redact_and_truncate(stdout, sensitive_values, output_limit)
    stderr, stderr_truncated = _redact_and_truncate(stderr, sensitive_values, output_limit)

    success = bool(raw_result.get("success"))
    exit_code = raw_result.get("exit_code")
    if exit_code is None:
        exit_code = 0 if success else 1
    else:
        try:
            exit_code = int(exit_code)
        except (TypeError, ValueError):
            exit_code = 0 if success else 1
        success = exit_code == 0

    return {
        "success": success,
        "stdout": stdout,
        "stderr": stderr,
        "exit_code": exit_code,
        "code": raw_result.get("code", ""),
        "stdout_truncated": stdout_truncated,
        "stderr_truncated": stderr_truncated,
    }


def _redact_and_truncate(value, sensitive_values, output_limit):
    text = "" if value is None else str(value)
    text = _SECRET_ASSIGNMENT_PATTERN.sub(lambda match: f"{match.group(1)}=***", text)
    for sensitive_value in sensitive_values:
        text = text.replace(sensitive_value, "***")

    if len(text) <= output_limit:
        return text, False

    return text[:output_limit] + "\n...[truncated]", True


_ENV_PLACEHOLDER_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_ENV_KEY_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_INFLUX_FIELD_VALUE_PATTERN = re.compile(
    r"^(?:-?\d+(?:\.\d+)?(?:i|u)?|true|false|t|f|\"(?:\\.|[^\"\\])*\")$",
    re.IGNORECASE,
)
_AUTH_FAILURE_PATTERN = re.compile(
    r"(?:\b401\s+unauthorized\b|\b403\s+forbidden\b|"
    r"\bhttp(?:/\d(?:\.\d)?)?\s+40[13]\b|"
    r"\bstatus(?:\s+code)?[=:\s]+40[13]\b|"
    r"\bunauthorized\b|\bauthentication\s+(?:failed|error)\b|"
    r"\bauthorization\s+failed\b|\binvalid\s+credentials\b|"
    r"\baccess[_\s-]?denied\b|\binvalid\s+accesskey\b|"
    r"\bsignaturedoesnotmatch\b)",
    re.IGNORECASE,
)
_UNREACHABLE_PATTERN = re.compile(
    r"(?:connection refused|connection reset by peer|no such host|"
    r"name or service not known|temporary failure in name resolution|"
    r"could not resolve host|i/o timeout|dial tcp|connectex|"
    r"network is unreachable|connection timed out|"
    r"lookup\s+\S+:\s*(?:no such host|name or service not known))",
    re.IGNORECASE,
)
_SHORT_REGION_VALUES = {"0", "1", "true", "false", "yes", "no", "on", "off"}
_ENV_NAME_SENSITIVE_PARTS = {
    "password",
    "passwd",
    "pwd",
    "token",
    "secret",
    "private",
    "passphrase",
    "community",
    "credential",
    "bearer",
    "accesskey",
    "key",
    "cert",
    "certificate",
    "tls",
}
_ENV_NAME_SENSITIVE_PHRASES = (
    "api_key",
    "access_key",
    "client_id",
    "secret_id",
    "private_key",
)


def extract_referenced_env_names(config_content: str) -> set:
    """渲染后的 TOML 里实际出现的 ${VAR}。只认合法环境变量名。"""
    if not config_content:
        return set()
    return {name for name in _ENV_PLACEHOLDER_PATTERN.findall(config_content) if is_valid_env_key(name)}


def is_valid_env_key(key) -> bool:
    return bool(_ENV_KEY_PATTERN.fullmatch(str(key or "")))


def usable_env_text(value):
    """None 与含 NUL 的值不能进入进程环境。"""
    if value is None:
        return None
    if isinstance(value, bool):
        text = "true" if value else "false"
    else:
        text = str(value)
    if "\x00" in text or not text.strip():
        return None
    return text


def env_name_is_sensitive(name) -> bool:
    """按键名片段判断是不是凭据，避免把 REGION / STARGAZER_URL 整段打进脱敏。"""
    lowered = str(name or "").lower()
    if any(phrase in lowered for phrase in _ENV_NAME_SENSITIVE_PHRASES):
        return True
    parts = [part for part in re.split(r"[^a-z0-9]+", lowered) if part]
    return any(part in _ENV_NAME_SENSITIVE_PARTS for part in parts)


def region_secret_should_redact(value) -> bool:
    """短开关值会把 stdout 指标里的 1/0/true 替换成 ***，不能进脱敏集合。"""
    if value in (None, ""):
        return False
    text = str(value)
    if "\x00" in text:
        return False
    if text.casefold() in _SHORT_REGION_VALUES:
        return False
    return True


_CONNECT_STATUS_NAMES = frozenset({"ConnectStatus", "ConnectStatus_gauge"})
_CONNECT_STATUS_FIELDS = ("gauge", "value", "ConnectStatus", "ConnectStatus_gauge")
_PROMETHEUS_CONNECT_STATUS = re.compile(r"^(ConnectStatus(?:_gauge)?)(?:\{[^}]*\})?\s+" r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)")


def stdout_has_influx_metrics(stdout) -> bool:
    """脱敏和截断之前判断原始 stdout 是否至少有一行 Influx 指标。"""
    if stdout in (None, ""):
        return False
    for raw_line in str(stdout).splitlines():
        if _is_influx_metric_line(raw_line):
            return True
    return False


def connect_status_values(stdout) -> list[float]:
    """抽出 ConnectStatus 采样。没有该指标时返回空列表。"""
    values = []
    for raw_line in str(stdout or "").splitlines():
        value = _connect_status_value(raw_line)
        if value is not None:
            values.append(value)
    return values


def connect_status_all_down(stdout) -> bool:
    """出现 ConnectStatus 且值全是 0。没有该指标时不是失败。"""
    values = connect_status_values(stdout)
    return bool(values) and all(value == 0 for value in values)


def _connect_status_value(raw_line: str):
    line = str(raw_line or "").strip()
    if not line or line.startswith("#"):
        return None
    prometheus = _PROMETHEUS_CONNECT_STATUS.match(line)
    if prometheus:
        return _parse_metric_number(prometheus.group(2))
    split_at = _first_unescaped_space(line)
    if split_at is None:
        return None
    head = line[:split_at]
    fields = _strip_influx_timestamp(line[split_at + 1 :].strip())
    measurement = _measurement_name(head)
    if measurement in _CONNECT_STATUS_NAMES:
        return _connect_field_value(fields)
    if measurement != "prometheus":
        return None
    metric_name = _influx_tags(head).get("__name__")
    if metric_name not in _CONNECT_STATUS_NAMES:
        return None
    return _connect_field_value(fields)


def _connect_field_value(fields: str):
    numbers = {}
    for part in _split_unescaped(fields, ","):
        key, separator, raw_value = _split_once_unescaped(part, "=")
        if not separator:
            continue
        number = _parse_metric_number(raw_value)
        if number is None:
            continue
        numbers[_unescape_influx_token(key)] = number
    for key in _CONNECT_STATUS_FIELDS:
        if key in numbers:
            return numbers[key]
    if len(numbers) == 1:
        return next(iter(numbers.values()))
    return None


def _influx_tags(head: str) -> dict:
    tags = {}
    parts = _split_unescaped(head, ",")
    for part in parts[1:]:
        key, separator, value = _split_once_unescaped(part, "=")
        if not separator:
            continue
        tags[_unescape_influx_token(key)] = _unescape_influx_token(value)
    return tags


def _parse_metric_number(raw_value):
    text = str(raw_value or "").strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        text = text[1:-1].strip()
    if len(text) >= 2 and text[-1] in {"i", "u"}:
        text = text[:-1]
    try:
        number = float(text)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number


def output_indicates_auth_failure(stdout, stderr) -> bool:
    return _AUTH_FAILURE_PATTERN.search(_diagnostic_text(stdout, stderr)) is not None


def output_indicates_unreachable(stdout, stderr) -> bool:
    return _UNREACHABLE_PATTERN.search(_diagnostic_text(stdout, stderr)) is not None


def execution_result_timed_out(raw_result) -> bool:
    if not isinstance(raw_result, dict):
        return False
    code = str(raw_result.get("code") or "").lower()
    if "timeout" in code:
        return True
    stderr = str(raw_result.get("stderr") or raw_result.get("error") or "").lower()
    return "context deadline exceeded" in stderr or "execution timeout" in stderr


def _diagnostic_text(stdout, stderr) -> str:
    """鉴权/连通性只看 stderr 和非指标 stdout，避免 result_code 被当成 HTTP 状态。"""
    lines = [str(stderr or "")]
    for raw_line in str(stdout or "").splitlines():
        if _is_influx_metric_line(raw_line):
            continue
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lines.append(raw_line)
    return "\n".join(lines)


def _is_influx_metric_line(raw_line: str) -> bool:
    line = str(raw_line or "").strip()
    if not line or line.startswith("#"):
        return False
    split_at = _first_unescaped_space(line)
    if split_at is None:
        return False
    head = line[:split_at]
    tail = line[split_at + 1 :].strip()
    if not head or head[0] in {",", "="}:
        return False
    if not _measurement_name(head):
        return False
    fields = _strip_influx_timestamp(tail)
    return _influx_fields_valid(fields)


def _measurement_name(head: str) -> str:
    chars = []
    escaped = False
    for char in head:
        if escaped:
            chars.append(char)
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if char == ",":
            break
        chars.append(char)
    return "".join(chars).strip()


def _strip_influx_timestamp(tail: str) -> str:
    last_space = None
    escaped = False
    in_quotes = False
    for index, char in enumerate(tail):
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if char == '"':
            in_quotes = not in_quotes
            continue
        if char == " " and not in_quotes:
            last_space = index
    if last_space is None:
        return tail
    maybe_timestamp = tail[last_space + 1 :]
    if re.fullmatch(r"-?\d+", maybe_timestamp):
        return tail[:last_space].rstrip()
    return tail


def _influx_fields_valid(fields: str) -> bool:
    if not fields or "=" not in fields:
        return False
    parts = _split_unescaped(fields, ",")
    if not parts:
        return False
    for part in parts:
        if not part:
            return False
        key, separator, value = _split_once_unescaped(part, "=")
        if not separator:
            return False
        if not _unescape_influx_token(key):
            return False
        if _INFLUX_FIELD_VALUE_PATTERN.fullmatch(value or "") is None:
            return False
    return True


def _unescape_influx_token(token: str) -> str:
    chars = []
    escaped = False
    for char in str(token or ""):
        if escaped:
            chars.append(char)
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        chars.append(char)
    return "".join(chars).strip()


def _first_unescaped_space(text: str):
    escaped = False
    in_quotes = False
    for index, char in enumerate(text):
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if char == '"':
            in_quotes = not in_quotes
            continue
        if char == " " and not in_quotes:
            return index
    return None


def _split_unescaped(text: str, separator: str) -> list:
    parts = []
    buf = []
    escaped = False
    in_quotes = False
    for char in text:
        if escaped:
            buf.append(char)
            escaped = False
            continue
        if char == "\\":
            buf.append(char)
            escaped = True
            continue
        if char == '"':
            in_quotes = not in_quotes
            buf.append(char)
            continue
        if char == separator and not in_quotes:
            parts.append("".join(buf))
            buf = []
            continue
        buf.append(char)
    parts.append("".join(buf))
    return parts


def _split_once_unescaped(text: str, separator: str):
    buf = []
    escaped = False
    in_quotes = False
    for index, char in enumerate(text):
        if escaped:
            buf.append(char)
            escaped = False
            continue
        if char == "\\":
            buf.append(char)
            escaped = True
            continue
        if char == '"':
            in_quotes = not in_quotes
            buf.append(char)
            continue
        if char == separator and not in_quotes:
            return "".join(buf), separator, text[index + 1 :]
        buf.append(char)
    return text, "", ""
