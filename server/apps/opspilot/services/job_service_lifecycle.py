"""以已确认的原生服务接口执行单个服务的重启和状态核验。"""

import re
import shlex
from dataclasses import dataclass

_SERVICE = r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,63}"
_PID = re.compile(r"[1-9][0-9]{0,9}")
_DISCOVERY_HEADER = "OPSPILOT_SERVICE_DISCOVERY_V1"
_DISCOVERY_END = "OPSPILOT_SERVICE_DISCOVERY_END"
_CHINESE_RESTART = re.compile(
    rf"(?:请(?:帮我)?)?\s*(?:在\s*(?:Linux\s*(?:系统|主机|服务器|节点)|(?:所选|指定|目标)(?:主机|服务器|节点))\s*(?:上|中|内)?\s*)?"
    rf"(?:进行\s*)?(?:重启|重新启动)\s*(?P<service>{_SERVICE})\s*(?:服务)?\s*(?:并且?|然后|后)\s*(?:自动)?\s*"
    r"(?:查看|检查|查询|核验|确认|验证)\s*(?:该|其)?\s*(?:服务)?\s*(?:当前)?\s*(?:运行)?状态(?:的运维任务)?[。.!！]?",
    re.IGNORECASE,
)
_ENGLISH_RESTART = re.compile(
    rf"(?:please\s+)?restart\s+(?:the\s+)?(?P<service>{_SERVICE})(?:\s+service)?\s+(?:and|then)\s+"
    r"(?:automatically\s+)?(?:check|show|verify)\s+(?:its\s+|the\s+)?(?:current\s+)?(?:running\s+|service\s+)?status"
    r"(?:\s+on\s+Linux)?[.!]?",
    re.IGNORECASE,
)

_SYSTEMD_PARSE = r"""
    local field value seen='' id='' loaded='' active='' substate='' native_pid=''
    while IFS='=' read -r field value; do
        case " $seen " in *" $field "*) return 1 ;; esac
        seen="$seen $field"
        case "$field" in
            Id) id=$value ;;
            LoadState) loaded=$value ;;
            ActiveState) active=$value ;;
            SubState) substate=$value ;;
            MainPID) native_pid=$value ;;
            *) return 1 ;;
        esac
    done <<< "$reply"
    [[ "$id" == "$expected" ]] || return 1
    [[ "$loaded" == loaded ]] || return 1
    [[ "$active" == active ]] || return 1
    [[ "$substate" == running ]] || return 1
""".strip(
    "\n"
)

_SUPERVISOR_PARSE = r"""
    local row extra id state label native_pid details
    {
        IFS= read -r row || return 1
        if IFS= read -r extra; then return 1; fi
    } <<< "$reply"
    read -r id state label native_pid details <<< "$row"
    [[ "$id" == "$expected" ]] || return 1
    [[ "$state" == RUNNING ]] || return 1
    [[ "$label" == pid ]] || return 1
    native_pid=${native_pid%,}
""".strip(
    "\n"
)


@dataclass(frozen=True)
class ServiceOperation:
    arguments: dict[str, str | bool]
    status_query: str


@dataclass(frozen=True)
class _ServiceAdapter:
    name: str
    query_prefix: tuple[str, ...]
    restart_prefix: tuple[str, ...]
    response_parser: str
    default_suffix: str = ""

    def object_name(self, service: str) -> str:
        return service if service.endswith(self.default_suffix) else service + self.default_suffix

    def status_query(self, service: str) -> str:
        return shlex.join([*self.query_prefix, self.object_name(service)])

    def restart_command(self, service: str) -> str:
        return shlex.join([*self.restart_prefix, self.object_name(service)])

    def pid_reader(self, service: str) -> str:
        query = self.status_query(service)
        return "\n".join(
            (
                f"read_{self.name}_pid() {{",
                f"    local expected={shlex.quote(self.object_name(service))} reply",
                "    reply=$(",
                "        if command -v timeout >/dev/null 2>&1; then",
                f"            command timeout 5 {query} 2>/dev/null",
                "        else",
                f"            command {query} 2>/dev/null",
                "        fi | head -c 4097",
                "    ) || return $?",
                '    [[ "${#reply}" -le 4096 ]] || return 1',
                self.response_parser,
                '    [[ "$native_pid" =~ ^[1-9][0-9]{0,9}$ ]] || return 1',
                '    printf "%s\\n" "$native_pid"',
                "}",
            )
        )


_SYSTEMD = _ServiceAdapter(
    "systemd",
    (
        "systemctl",
        "--no-ask-password",
        "--no-pager",
        "show",
        "-p",
        "Id",
        "-p",
        "LoadState",
        "-p",
        "ActiveState",
        "-p",
        "SubState",
        "-p",
        "MainPID",
        "--",
    ),
    ("systemctl", "--no-ask-password", "restart", "--"),
    _SYSTEMD_PARSE,
    ".service",
)
_SUPERVISOR = _ServiceAdapter("supervisor", ("supervisorctl", "status"), ("supervisorctl", "restart"), _SUPERVISOR_PARSE)
_ADAPTERS = (_SYSTEMD, _SUPERVISOR)
_QUERY_SETUP = "set -o pipefail\nexport LC_ALL=C"


def requested_service_restart(user_requests) -> str | None:
    """只识别单条明确的重启和状态查询请求。"""
    if not isinstance(user_requests, (list, tuple)) or len(user_requests) != 1 or not isinstance(user_requests[0], str):
        return None
    request = user_requests[0].strip()
    if not request.isprintable():
        return None
    for pattern in (_CHINESE_RESTART, _ENGLISH_RESTART):
        if match := pattern.fullmatch(request):
            return match["service"]
    return None


def service_discovery_script(service: str) -> str:
    """使用固定只读命令验证候选管理接口，输出可校验的协议回执。"""
    if not isinstance(service, str) or not re.fullmatch(_SERVICE, service):
        raise ValueError("服务名格式不受支持。")
    lines = [_QUERY_SETUP, *(adapter.pid_reader(service) for adapter in _ADAPTERS), f"printf '%s\\n' {_DISCOVERY_HEADER}"]
    for adapter in _ADAPTERS:
        lines.extend(
            (
                f"if ! command -v {adapter.query_prefix[0]} >/dev/null 2>&1; then",
                f"    printf '%s\\n' '{adapter.name} absent'",
                f"elif discovered_pid=$(read_{adapter.name}_pid); then",
                f"    printf '%s %s %s %s\\n' {adapter.name} owner {shlex.quote(adapter.object_name(service))} \"$discovered_pid\"",
                "else",
                f"    printf '%s\\n' '{adapter.name} unproven'",
                "fi",
            )
        )
    lines.append(f"printf '%s\\n' {_DISCOVERY_END}")
    return "\n".join(lines)


def _service_discovery_records(service: str, data: dict) -> list[tuple[_ServiceAdapter, str]] | None:
    if not isinstance(service, str) or not re.fullmatch(_SERVICE, service) or not isinstance(data, dict):
        return None
    task_id = data.get("task_id")
    targets = data.get("targets")
    if (
        type(task_id) is not int
        or task_id <= 0
        or data.get("status") != "成功"
        or data.get("execution_status") != "success"
        or not isinstance(targets, list)
        or len(targets) != 1
        or not isinstance(targets[0], dict)
    ):
        return None
    target = targets[0]
    output = target.get("stdout")
    if (
        type(target.get("exit_code")) is not int
        or target["exit_code"] != 0
        or target.get("timed_out")
        or target.get("output_limited")
        or not isinstance(output, str)
        or len(output) > 512
        or not (target.get("name") or target.get("ip"))
        or target.get("stderr")
    ):
        return None
    lines = output.splitlines()
    if len(lines) != len(_ADAPTERS) + 2 or lines[0] != _DISCOVERY_HEADER or lines[-1] != _DISCOVERY_END:
        return None
    records = []
    for adapter, row in zip(_ADAPTERS, lines[1:-1]):
        fields = row.split()
        if fields in ([adapter.name, "absent"], [adapter.name, "unproven"]):
            records.append((adapter, fields[1]))
            continue
        if len(fields) != 4 or fields[:3] != [adapter.name, "owner", adapter.object_name(service)] or not _PID.fullmatch(fields[3]):
            return None
        records.append((adapter, "owner"))
    return records


def service_discovery_diagnostic(service: str, data: dict) -> str:
    """解释为什么真实探测不能确定唯一已运行的服务。"""
    records = _service_discovery_records(service, data)
    if records is None:
        return "探测回执不完整，无法确认服务管理归属。"
    if sum(result == "owner" for _, result in records) > 1:
        return "多个原生管理接口都报告该服务处于运行中，无法唯一确认管理归属。"
    if any(result == "owner" for _, result in records):
        return ""
    present = "、".join(adapter.query_prefix[0] for adapter, result in records if result == "unproven")
    if present:
        return f"已找到 {present} 客户端，原生查询未证实该服务处于运行中并返回有效 PID。"
    return "目标上找不到受支持的服务管理命令。"


def service_discovery_has_ambiguous_owner(service: str, data: dict) -> bool:
    """同一服务有两个原生管理归属时，不能选择默认操作。"""
    return sum(result == "owner" for _, result in _service_discovery_records(service, data) or ()) > 1


def service_operation_from_receipt(service: str, data: dict) -> ServiceOperation | None:
    """解析绑定到固定探测脚本的实际回执，只允许已核实的唯一原生归属。"""
    records = _service_discovery_records(service, data)
    owners = [adapter for adapter, result in records or () if result == "owner"]
    if len(owners) != 1:
        return None
    owner = owners[0]
    reader = owner.pid_reader(service)
    base = f"{_QUERY_SETUP}\n{reader}\nobserved_pid=$(read_{owner.name}_pid) || exit $?\n"
    confirmed_object = shlex.quote(owner.object_name(service))
    return ServiceOperation(
        arguments={
            "script_type": "shell",
            "script_content": owner.restart_command(service),
            "name": f"重启 {service} 服务并核验状态",
            "transition_probe": base + 'printf "%s\\n" "$observed_pid"',
            "verification_script": base + f'printf "%s RUNNING pid %s\\n" {confirmed_object} "$observed_pid"',
            "prepare_followup": False,
        },
        status_query=owner.status_query(service),
    )
