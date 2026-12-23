"""技能命令归一化与运行前检查。"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

_PPT_VIRTUAL_PREFIX = "/ppt-workspace"
_DOTDOT_SEGMENT_RE = re.compile(r"(?:^|[\\/\s'\"=])\.\.(?:$|[\\/\s'\"])")


def extract_skill_names_from_text(text: str, skills_root: str = "/skills") -> list[str]:
    """从命令或文件路径里抽出被访问的技能目录名(去重、保序)。"""
    if not text:
        return []
    root = skills_root.rstrip("/")
    # 统一成以 / 开头,便于匹配 ``/skills/<name>/...``
    haystack = text if text.startswith("/") else f"/{text}"
    pattern = re.compile(re.escape(root) + r"/([a-z0-9][a-z0-9-]{0,63})(?:/|$|\s|[\"'])")
    names: list[str] = []
    seen: set[str] = set()
    for match in pattern.finditer(haystack):
        name = match.group(1)
        if name not in seen:
            seen.add(name)
            names.append(name)
    return names


_EXPORT_HEAD_RE = re.compile(r"^(?:export|set)\s+", re.IGNORECASE)
_ENV_PAIR_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=(?:'[^']*'|\"[^\"]*\"|[^\s;&|]+)\s*")
_CONNECTOR_RE = re.compile(r"^(?:&&|\|\||;)\s*")


def strip_leading_env_boilerplate(command: str) -> str:
    """去掉 LLM 常写的 ``export VAR=1 && python3 ...`` 前缀。

    技能包变量已由平台注入,host(尤其 Windows)也跑不了 ``export``。
    赋值内容丢弃,不并入进程环境,避免 ``export PATH=...`` 覆盖沙箱 PATH。
    """
    stripped = str(command or "").strip()
    changed = True
    while changed and stripped:
        changed = False
        head = _EXPORT_HEAD_RE.match(stripped)
        if head:
            stripped = stripped[head.end() :]
            changed = True
        while True:
            pair = _ENV_PAIR_RE.match(stripped)
            if not pair:
                break
            stripped = stripped[pair.end() :]
            changed = True
        connector = _CONNECTOR_RE.match(stripped)
        if connector:
            stripped = stripped[connector.end() :]
            changed = True
    return stripped.strip()


_PYTHON_BASENAME_RE = re.compile(r"^python(\d+(\.\d+)*)?$", re.IGNORECASE)
_SKIP_EXEC_PREFIXES = frozenset({"env", "command", "sudo", "time", "nice", "nohup", "xargs"})


def _split_first_token(command: str) -> tuple[str, str]:
    """拆出第一个 shell token(支持单/双引号),返回 (token, rest)。"""
    text = str(command or "").lstrip()
    if not text:
        return "", ""
    if text[0] in {'"', "'"}:
        quote = text[0]
        end = text.find(quote, 1)
        if end > 0:
            return text[1:end], text[end + 1 :].lstrip()
    parts = text.split(None, 1)
    return parts[0], parts[1] if len(parts) > 1 else ""


def command_basename(token: str) -> str:
    """命令 token 的可执行文件名,兼容 /usr/bin/python3 与 Windows python.exe。"""
    name = (token or "").strip().strip("'\"").replace("\\", "/").rsplit("/", 1)[-1]
    if name.lower().endswith(".exe"):
        name = name[:-4]
    return name


def is_python_interpreter(token: str) -> bool:
    return bool(_PYTHON_BASENAME_RE.match(command_basename(token)))


def _quote_executable(path: str) -> str:
    if any(ch in path for ch in (" ", "\t")):
        return '"' + path.replace('"', '\\"') + '"'
    return path


def normalize_sandbox_executable(command: str, *, python_executable: str | None = None) -> str:
    """把 python / python3 / /usr/bin/python3 归一成当前服务解释器。

    Windows 没有 ``/usr/bin/python3``;Linux 部署上模型又常写该绝对路径。
    两边都改成 ``sys.executable``,技能脚本才能用到同一套已装依赖(如 ldap3)。
    """
    python_executable = python_executable or sys.executable
    stripped = str(command or "").strip()
    if not stripped:
        return command
    prefix: list[str] = []
    token, rest = _split_first_token(stripped)
    while token:
        base = command_basename(token)
        if base.lower() in _SKIP_EXEC_PREFIXES or "=" in token:
            prefix.append(token if "=" in token else base)
            if not rest:
                return stripped
            token, rest = _split_first_token(rest)
            continue
        break
    if not token or not is_python_interpreter(token):
        return stripped
    parts = [*prefix, _quote_executable(python_executable)]
    if rest:
        parts.append(rest)
    return " ".join(parts)


_AD_SEARCH_SCRIPT_RE = re.compile(r"/skills/[^/\s]+/scripts/ad_search\.py\b")
_AD_SEARCH_FIELD_ALIAS_RE = re.compile(
    r"(?:^|\s)--(?:field|fields|attribute|attributes|attr)(?:=|\s+)(?P<val>[^\s]+)",
    re.IGNORECASE,
)
_AD_SEARCH_TOP_RE = re.compile(r"(?:^|\s)--top(?:=|\s+)(?P<val>\d+)\b", re.IGNORECASE)
_AD_SEARCH_FILTER_PREFIX_RE = re.compile(
    r"(?:^|\s)--filter[_-]?prefix(?:=|\s+)(?P<val>[^\s]+)",
    re.IGNORECASE,
)
_AD_SEARCH_BAD_FILTER_RE = re.compile(r"(?:^|\s)--filter(?:=|\s+)(?P<val>[^\s]+)", re.IGNORECASE)
_AD_SEARCH_TYPE_USERS_RE = re.compile(r"(?:^|\s)--type(?:=|\s+)users\b", re.IGNORECASE)
_AD_SEARCH_TYPE_GROUPS_RE = re.compile(r"(?:^|\s)--type(?:=|\s+)groups\b", re.IGNORECASE)
_AD_SEARCH_TYPE_COMPUTERS_RE = re.compile(r"(?:^|\s)--type(?:=|\s+)computers\b", re.IGNORECASE)
_AD_SEARCH_QUERY_FLAG_RE = re.compile(r"(?:^|\s)--query(?:\s|=)", re.IGNORECASE)
_AD_SEARCH_TYPE_FLAG_RE = re.compile(r"(?:^|\s)--type(?:\s|=)", re.IGNORECASE)
_AD_SEARCH_HELP_RE = re.compile(r"(?:^|\s)(?:--help|-h)(?=\s|$)", re.IGNORECASE)
_STDERR_MERGE_RE = re.compile(r"\s*(?:2>&1|1>&2|2>\s*/dev/null)\s*")
_PIPE_HEAD_TAIL_RE = re.compile(
    r"\s*\|\s*(?:head|tail)(?:\s+(?:-n|--lines)=?\s*\d+|\s+-\d+)?\b",
    re.IGNORECASE,
)
_AD_SEARCH_QUERY_VALUE_RE = re.compile(
    r"""(--query)(?:=|\s+)(?P<q>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s]+)""",
    re.IGNORECASE,
)
_AD_SEARCH_LDAP_ATTR_FILTER_RE = re.compile(
    r"^\(?\s*(?P<attr>sAMAccountName|cn|displayName|mail|givenName|sn|userPrincipalName)\s*=\s*(?P<val>[^)]*?)\s*\)?$",
    re.IGNORECASE,
)


def _unwrap_ad_search_query_value(raw: str) -> str:
    """把模型误塞进 --query 的 LDAP 片段还原成关键字。

    (sAMAccountName=SM_*) 与 sAMAccountName=SM_* 都变成 SM_*。
    含逗号的 DN（CN=xx,DC=yy）不拆。
    """
    val = str(raw or "").strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in {'"', "'"}:
        val = val[1:-1]
    val = val.rstrip("\\").strip().strip('"').strip("'").strip()
    match = _AD_SEARCH_LDAP_ATTR_FILTER_RE.match(val)
    if match:
        extracted = match.group("val").strip()
        if extracted and "," not in extracted and "=" not in extracted:
            return extracted
    return val


def _rewrite_ad_search_query_token(match: re.Match[str]) -> str:
    unwrapped = _unwrap_ad_search_query_value(match.group("q"))
    if not unwrapped:
        unwrapped = "*"
    if any(ch in unwrapped for ch in (" ", '"', "'", "*", "(", ")")):
        escaped = unwrapped.replace("\\", "\\\\").replace('"', '\\"')
        return f'{match.group(1)} "{escaped}"'
    return f"{match.group(1)} {unwrapped}"


def strip_skill_stdout_viewers(command: str) -> str:
    """去掉模型爱加的 2>&1 | head，把误挂到 head 后面的脚本参数留回原命令。"""
    rewritten = _STDERR_MERGE_RE.sub(" ", str(command or ""))
    rewritten = _PIPE_HEAD_TAIL_RE.sub(" ", rewritten)
    return " ".join(rewritten.split())


def normalize_ad_search_args(command: str) -> str:
    """纠正模型对 ad_search.py 的常见错参。

    - --field/--attr → --attrs
    - --top → --limit
    - --type users/groups/computers → 单数
    - 去掉 --help/-h（用法已在技能说明里，探 help 会被管道沙箱打成 126）
    - 去掉未声明的 --filter_prefix/--filter，并把前缀落到 --query
    - --query "(sAMAccountName=SM_*)" / --query "sAMAccountName=SM_*" → --query "SM_*"
    - 缺 --query 时补 "*"
    """
    stripped = str(command or "").strip()
    if not stripped or not _AD_SEARCH_SCRIPT_RE.search(stripped):
        return command
    rewritten = _AD_SEARCH_HELP_RE.sub(" ", stripped)
    prefix_match = _AD_SEARCH_FILTER_PREFIX_RE.search(rewritten)
    prefix_val = prefix_match.group("val").strip().strip('"').strip("'") if prefix_match else ""
    rewritten = _AD_SEARCH_FILTER_PREFIX_RE.sub(" ", rewritten)
    rewritten = _AD_SEARCH_BAD_FILTER_RE.sub(" ", rewritten)
    rewritten = _AD_SEARCH_TOP_RE.sub(lambda match: f" --limit {match.group('val')}", rewritten)
    rewritten = _AD_SEARCH_FIELD_ALIAS_RE.sub(lambda match: f" --attrs {match.group('val')}", rewritten)
    rewritten = _AD_SEARCH_TYPE_USERS_RE.sub(" --type user", rewritten)
    rewritten = _AD_SEARCH_TYPE_GROUPS_RE.sub(" --type group", rewritten)
    rewritten = _AD_SEARCH_TYPE_COMPUTERS_RE.sub(" --type computer", rewritten)
    rewritten = _AD_SEARCH_QUERY_VALUE_RE.sub(_rewrite_ad_search_query_token, rewritten)
    if prefix_val:
        query_match = _AD_SEARCH_QUERY_VALUE_RE.search(rewritten)
        current = _unwrap_ad_search_query_value(query_match.group("q")) if query_match else ""
        if not current or current == "*":
            prefix_query = prefix_val if prefix_val.endswith("*") else f"{prefix_val}*"
            if query_match:
                rewritten = _AD_SEARCH_QUERY_VALUE_RE.sub(
                    lambda _m, q=prefix_query: f'--query "{q}"',
                    rewritten,
                    count=1,
                )
            else:
                rewritten = f'{rewritten.rstrip()} --query "{prefix_query}"'
    if not _AD_SEARCH_QUERY_FLAG_RE.search(rewritten):
        rewritten = f'{rewritten.rstrip()} --query "*"'
    if not _AD_SEARCH_TYPE_FLAG_RE.search(rewritten):
        rewritten = f"{rewritten.rstrip()} --type user"
    return " ".join(rewritten.split())


def prepare_execute_command(command: str) -> str:
    """execute 入口规范化:剥 export 前缀、去掉 | head，再把解释器收到当前进程 Python。"""
    return normalize_ad_search_args(normalize_sandbox_executable(strip_skill_stdout_viewers(strip_leading_env_boilerplate(command))))


def ppt_workspace_physical_path(virtual: str, workspace: Path) -> Path:
    """把 /ppt-workspace 前缀映射到工作目录内的物理路径。含 .. 或越界则拒绝。"""
    root = Path(workspace).resolve()
    path = str(virtual or "").replace("\\", "/")
    if len(path) > 1:
        path = path.rstrip("/")
    prefix = _PPT_VIRTUAL_PREFIX
    if path != prefix and not path.startswith(prefix + "/"):
        raise PermissionError(f"[sandbox] 拒绝 ppt 工作目录以外的路径 {virtual!r}")
    suffix = "" if path == prefix else path[len(prefix) + 1 :]
    parts = [part for part in suffix.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise PermissionError(f"[sandbox] 拒绝越出 ppt 工作目录的路径 {virtual!r}")
    candidate = root.joinpath(*parts) if parts else root
    resolved = candidate.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise PermissionError(f"[sandbox] 拒绝越出 ppt 工作目录的路径 {virtual!r}") from exc
    return resolved


def ppt_virtual_path_contained(path: str, workspace: Path | None) -> bool:
    """校验绝对路径是否是落在工作目录内的 /ppt-workspace 虚拟路径。"""
    if workspace is None:
        return False
    text = str(path or "")
    if text != _PPT_VIRTUAL_PREFIX and not text.startswith(_PPT_VIRTUAL_PREFIX + "/"):
        return False
    try:
        ppt_workspace_physical_path(text, workspace)
    except PermissionError:
        return False
    return True


# (规则名, 正则)。正则对整条命令字符串做大小写不敏感搜索。
# 设计取向：拦「破坏性 / 提权 / 读系统机密 / 管道执行远端脚本 / 写系统目录」这些
# 不懂的人最容易顺手踩的雷；普通技能命令（下载、转换、读写沙箱内文件）不误伤。
_DEFAULT_DENY_RULES: tuple[tuple[str, str], ...] = (
    ("递归强制删除 (rm -rf/-fr)", r"\brm\b(?=[^\n]*\s-)[^\n]*\b(?:rf|fr)\b|\brm\b\s+-[a-z]*r[a-z]*f|\brm\b\s+-[a-z]*f[a-z]*r"),
    ("删除根/家目录/通配", r"\brm\b\s+-[a-z]*\s*(?:/|~|\$HOME|/\*|\*)(?:\s|$)"),
    ("格式化文件系统 (mkfs)", r"\bmkfs(\.\w+)?\b"),
    ("裸写块设备 (dd if=)", r"\bdd\b[^\n]*\bif="),
    ("写/dev块设备", r">\s*/dev/(sd|nvme|disk|rdisk|hd)\w*"),
    ("关机/重启", r"\b(shutdown|reboot|halt|poweroff)\b|\binit\s+0\b"),
    ("强杀进程", r"\bkill\b\s+-9\b|\bkillall\b|\bpkill\b"),
    ("递归改权限/属主", r"\bch(mod|own)\b\s+-[a-z]*R"),
    ("挂载/卸载", r"\b(u?mount)\b"),
    ("fork 炸弹", r":\s*\(\s*\)\s*\{.*\|\s*:\s*&\s*\}\s*;\s*:|:\(\)\{:"),
    ("管道执行远端脚本 (curl|wget | sh)", r"\b(curl|wget)\b[^|]*\|\s*(sudo\s+)?(ba|z|d)?sh\b"),
    ("提权 (sudo/su/doas)", r"(^|[\s;&|])(sudo|doas)\b|(^|[\s;&|])su\s+"),
    ("改账户/密码", r"\b(useradd|userdel|usermod|groupadd|passwd|chpasswd|visudo)\b"),
    ("读系统机密 (/etc/shadow|passwd)", r"/etc/(shadow|gshadow|sudoers)\b|(cat|less|more|head|tail|grep|awk|sed|cp|scp|tee)\b[^\n]*/etc/passwd\b"),
    ("重定向写系统目录", r">>?\s*/(etc|usr|bin|sbin|boot|lib|lib64|sys|proc|var/lib|var/run)(/|\b)"),
    ("写/删系统目录", r"\b(tee|cp|mv|install|rm|ln)\b[^\n]*\s/(etc|usr|bin|sbin|boot|lib|lib64|sys|proc|var/lib|var/run)(/|\b)"),
    ("停服务/改自启", r"\bsystemctl\b\s+(stop|disable|mask|kill)\b|\bservice\b\s+\S+\s+(stop|restart)\b"),
    ("改防火墙/网络", r"\b(iptables|ip6tables|nft|ufw|firewall-cmd)\b"),
    ("覆盖磁盘填零/熵", r"\b(shred|wipefs|blkdiscard)\b"),
)


def _load_deny_rules() -> list[tuple[str, re.Pattern[str]]]:
    """编译默认黑名单 + 环境变量追加的自定义规则。"""
    rules: list[tuple[str, re.Pattern[str]]] = []
    for name, pattern in _DEFAULT_DENY_RULES:
        try:
            rules.append((name, re.compile(pattern, re.IGNORECASE)))
        except re.error as e:  # pragma: no cover - 静态正则不应出错
            raise ValueError("技能命令规则无效") from e
    extra = os.getenv("OPSPILOT_SHELL_DENY_EXTRA", "").strip()
    if extra:
        # 支持 ;; 或换行分隔多条
        for raw in re.split(r";;|\n", extra):
            raw = raw.strip()
            if not raw:
                continue
            try:
                rules.append(("自定义规则", re.compile(raw, re.IGNORECASE)))
            except re.error as e:
                raise ValueError("技能命令自定义规则无效") from e
    return rules


def match_denied_rule(command: str, rules: list[tuple[str, re.Pattern[str]]]) -> str | None:
    """返回第一个命中的规则名；未命中返回 None。纯函数，便于单测。"""
    if not command:
        return None
    for name, pattern in rules:
        if pattern.search(command):
            return name
    return None


_ALLOWED_COMMANDS = frozenset(
    {
        # 文件/文本
        "ls",
        "cat",
        "head",
        "tail",
        "grep",
        "find",
        "wc",
        "echo",
        "pwd",
        "less",
        "more",
        "file",
        "stat",
        "diff",
        "sort",
        "uniq",
        "cut",
        "tr",
        "tee",
        "xargs",
        # 目录/文件操作(受限,见 _BLOCKED_PATTERNS 里的 rm 限制)
        "mkdir",
        "touch",
        "mv",
        "cp",
        "ln",
        "rm",
        "chmod",
        "chown",
        # 解压/归档
        "tar",
        "unzip",
        "zip",
        "gzip",
        "gunzip",
        "zcat",
        # Python / Node 工具链
        "python3",
        "python",
        "pip",
        "pip3",
        "uv",
        "uvx",
        "node",
        "npm",
        "npx",
        "node-gyp",
        # 浏览器 / 文档工具
        "agent-browser",
        "ab",
        "playwright",
        "chromium",
        "google-chrome",
        "pdftotext",
        "pdfinfo",
        "pdftoppm",
        "qpdf",
        "wkhtmltopdf",
        "pdf2htmlEX",
        "mutool",
        "pandoc",
        # k8s
        "kubectl",
        "helm",
        "kustomize",
        "kubectx",
        "kubens",
        # 网络工具(curl/wget/ssh 等)显式不在白名单。
        # 真正出网需求由业务工具(uvx / git / npm)或 SSRF 校验过的 fetch 工具处理。
        # 其他常用
        "git",
        "date",
        "true",
        "false",
        "test",
        "[",
        "which",
        "whereis",
        "type",
    }
)
# 黑名单正则(任何匹配都拒绝)
# 收紧后比 L3 shell_tools 严:L3 只禁纯命令词,这层连管道 / 替换 / 展开一起拦。
_BLOCKED_PATTERNS = (
    r"\brm\s+(-[a-zA-Z]*r[a-zA-Z]*f|-[a-zA-Z]*f[a-zA-Z]*r|-rf|-fr)\s+/\s*",  # rm -rf /
    r"\brm\s+-rf\s+/",
    r"\brm\s+-rf\s+~",  # rm -rf ~
    r"\brm\s+-rf\s+\$HOME",
    r"\brm\s+-rf\s+/\*",
    r"\bdd\s+",
    r"\bmkfs(\.\w+)?\s+",
    r"\bformat\s+",
    r"\bshutdown\s+",
    r"\breboot\s+",
    r"\bpoweroff\s+",
    r"\bhalt\s+",
    r"\bsudo\s+",
    r"\bsu\s+",
    r"\bssh\s+",  # 远程爆破
    r"\bscp\s+",
    r"\brsync\s+",
    r"\bnc\s+",  # netcat
    r"\|\s*sh\b",
    r"\|\s*bash\b",
    r"\beval\s*\(",
    r"\bexec\s*\(",
    r"\bsource\s+",
    r"\bchmod\s+(-R\s+)?777\b",
    r"\bchown\s+(-R\s+)?root\b",
    r"\buseradd\b",
    r"\buserdel\b",
    r"\bgroupadd\b",
    r"\bpasswd\s+",
    r"\bvisudo\b",
    r"\biptables\b",
    r"\bip\s+route\b",
    r"\bifconfig\b",
    r"\bmount\s+",
    r"\bumount\s+",
    r"\bswapon\s+",
    r"\bmkfs\.ext",
    r"\b>/dev/sd",
    r"\bcrontab\s+",
    r"\bat\s+now\b",  # at 立即执行
    # S4 防御:网络工具原命令被 _ALLOWED_COMMANDS 拿掉,这里再做一次
    # 黑名单兜底防止 LLM 通过管道 `cat|curl` / `echo|curl` 之类绕开
    r"\bcurl\b",
    r"\bwget\b",
    # M6 防御:路径展开绕开路径白名单(原正则只查 /xxx,LLM 写 ~/.ssh/id_rsa
    # / $HOME/.aws/credentials / `cat $(echo /etc/passwd)` 都不触发)
    r"\$\(",  # 命令替换 $(...) 任何出现都拦
    r"`[^`]*`",  # 反引号命令替换
    r"(?:^|\s)~/[^\s'\"]*",  # ~/path 任意字符(隐藏文件 / 任意位置展开)
    r"\$HOME\b",  # $HOME 环境变量展开
    r"\$\{[A-Z_][A-Z0-9_]*\}",  # ${HOME} ${PATH} 形式
    r"(?:^|\s|\|)\$[A-Z_][A-Z0-9_]*\b",  # $PATH $USER $SECRET 等无大括号形式
)


def validate_command(original: str, ppt_workspace: Path | None = None) -> None:
    if os.getenv("OPSPILOT_SHELL_GUARD_DISABLE") != "1" and match_denied_rule(original, _load_deny_rules()):
        raise PermissionError("命令被安全策略拦截")
    for pattern in _BLOCKED_PATTERNS:
        if re.search(pattern, original):
            raise PermissionError("[sandbox] 命令被黑名单拦截")

    # 1b. 禁止重定向/管道/串联:技能脚本 JSON 已在 stdout。
    # Windows 上 `> /tmp && cat` / heredoc 会连环失败,烧掉 model_calls。
    if re.search(r"(?:>>|<<|&&|\|\||(?<![\w])>(?!>)|(?<!\|)\|(?!\|))", original):
        raise PermissionError("[sandbox] 禁止重定向/管道/命令串联(> >> << | && ||)。技能脚本结果已在 stdout,直接解析 JSON 回答用户,不要写入 /tmp 再 cat。")
    # 2. 首命令白名单(查 rewritten 的首 token,去除路径前缀)
    stripped = original.strip()
    if not stripped:
        raise PermissionError("[sandbox] 空命令")
    first_token, rest = _split_first_token(stripped)
    first_cmd = command_basename(first_token)
    tokens_rest = rest
    idx_guard = 0
    while first_cmd.lower() in _SKIP_EXEC_PREFIXES and tokens_rest and idx_guard < 16:
        idx_guard += 1
        first_token, tokens_rest = _split_first_token(tokens_rest)
        first_cmd = command_basename(first_token)
    while "=" in first_token and tokens_rest and idx_guard < 16:
        idx_guard += 1
        first_token, tokens_rest = _split_first_token(tokens_rest)
        first_cmd = command_basename(first_token)

    if first_cmd not in _ALLOWED_COMMANDS and not is_python_interpreter(first_token):
        raise PermissionError(f"[sandbox] 命令 {first_cmd!r} 不在白名单。允许的命令: {sorted(_ALLOWED_COMMANDS)}")

    # 3. 路径沙箱(只查原 command,防止 LLM 访问 host 路径)
    # 允许技能目录和临时文件。
    # /dev/null, /dev/stdout, /dev/stderr, 纯环境变量赋值, 注释
    # M9 修复:删 /proc/self/(可读 host 进程 environ 拿 SECRET_KEY/DB_PASSWORD)、
    # /dev/fd/(可反推进程打开文件)、/dev/shm/(跨进程共享内存泄露)。整个 /proc
    # 前缀都不在白名单,堵死 /proc/cpuinfo /proc/meminfo /proc/net/tcp 等。
    allowed_path_prefixes = (
        "/skills/",
        "/tmp/",
        "/dev/null",
        "/dev/stdout",
        "/dev/stderr",
    )
    if ppt_workspace is not None and _DOTDOT_SEGMENT_RE.search(original):
        raise PermissionError("[sandbox] 拒绝含 .. 的路径。ppt 工作目录不能被相对路径穿越。")
    exe_token, _ = _split_first_token(original.strip())
    exe_unix = exe_token.strip("'\"").replace("\\", "/").rstrip("/")
    for match in re.finditer(r"(?:^|\s)(/[^\s'\"]+)", original):
        path = match.group(1)
        # 解释器自身的绝对路径(Linux 上的 /usr/bin/python3 或 venv/bin/python)
        # 不是 host 文件探测;脚本参数仍要过 /skills /tmp 白名单。
        if exe_unix and path.rstrip("/") == exe_unix and (is_python_interpreter(path) or command_basename(path) in _ALLOWED_COMMANDS):
            continue
        if ppt_virtual_path_contained(path, ppt_workspace):
            continue
        if not any(path.startswith(p) for p in allowed_path_prefixes):
            raise PermissionError(f"[sandbox] 拒绝 host 路径 {path!r}。只允许 {allowed_path_prefixes} 下的路径。")

    from apps.core.utils.ssrf_validator import SSRFError, SSRFValidator

    for url in re.findall(r"https?://[^\s'\"|;&<>]+", original):
        try:
            SSRFValidator.validate_llm_endpoint(url)
        except SSRFError as e:
            raise PermissionError("[sandbox] 网络目标被 SSRF 拦截") from e
