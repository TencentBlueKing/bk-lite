"""以已确认的原生服务接口执行单个服务的重启和状态核验。"""

import re
import shlex
from dataclasses import dataclass
from typing import Literal

_SERVICE = r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,63}"
_PID = re.compile(r"[1-9][0-9]{0,9}")
_LEGACY_DISCOVERY_HEADER = "OPSPILOT_SERVICE_DISCOVERY_V1"
_DISCOVERY_HEADER = "OPSPILOT_SERVICE_DISCOVERY_V2"
_DISCOVERY_END = "OPSPILOT_SERVICE_DISCOVERY_END"
_SYSTEMD_STATES = ("active", "reloading", "inactive", "failed", "activating", "deactivating", "maintenance", "refreshing")
_SUPERVISOR_STATES = ("STOPPED", "STARTING", "RUNNING", "BACKOFF", "STOPPING", "EXITED", "FATAL", "UNKNOWN")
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

_SYSTEMD_FIELDS = r"""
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
""".strip(
    "\n"
)

_SYSTEMD_PARSE = (
    _SYSTEMD_FIELDS
    + r"""
    [[ "$loaded" == loaded ]] || return 1
    [[ "$active" == active ]] || return 1
    [[ "$substate" == running ]] || return 1
""".rstrip(
        "\n"
    )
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
class ServiceDiscoveryObservation:
    adapter: str
    query: str
    status: Literal["absent", "unavailable", "not_registered", "registered", "owner", "unknown"]
    object_name: str = ""
    native_state: str = ""
    pid: int | None = None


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


def _legacy_discovery_script(service: str) -> str:
    lines = [_QUERY_SETUP, *(adapter.pid_reader(service) for adapter in _ADAPTERS), f"printf '%s\\n' {_LEGACY_DISCOVERY_HEADER}"]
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


_SYSTEMD_OBSERVATION = (
    r"""
    case "$diagnostic" in
        "System has not been booted with systemd as init system"*|"Failed to connect to bus:"*|"Failed to get properties: Access denied"*)
            [[ "$rc" != 0 ]] || return 1
            printf 'unavailable\n'; return ;;
    esac
    if [[ "$rc" != 0 ]] && [[ "$diagnostic" == "Unit $expected could not be found." ]]; then
        printf 'not_registered %s\n' "$expected"; return
    fi
""".strip(
        "\n"
    )
    + "\n"
    + _SYSTEMD_FIELDS
    + r"""
    if [[ "$loaded" == not-found ]] && [[ "$native_pid" == 0 ]] &&
        [[ "$active" == inactive ]] && [[ "$substate" == dead ]] && [[ "$rc" =~ ^[01]$ ]]; then
        printf 'not_registered %s\n' "$id"; return
    fi
    [[ "$rc" == 0 ]] && [[ "$loaded" == loaded ]] && [[ "$native_pid" =~ ^[0-9]{1,10}$ ]] && [[ -n "$substate" ]] || return 1
    if [[ "$active" == active ]] && [[ "$substate" == running ]] && [[ "$native_pid" =~ ^[1-9][0-9]{0,9}$ ]]; then
        printf 'owner %s %s\n' "$id" "$native_pid"
    else
        case "$active" in
            ACTIVE_STATES) printf 'registered %s %s\n' "$id" "$active" ;;
            *) return 1 ;;
        esac
    fi
""".rstrip(
        "\n"
    ).replace(
        "ACTIVE_STATES", "|".join(_SYSTEMD_STATES)
    )
)

_SUPERVISOR_OBSERVATION = r"""
    local id state label native_pid details
    if [[ "$rc" != 0 ]]; then
        if [[ "$diagnostic" == "$expected: ERROR (no such process)" ]]; then
            printf 'not_registered %s\n' "$expected"; return
        fi
        case "$diagnostic" in
            unix://*" no such file"|unix://*" refused connection"|http://*" refused connection"|https://*" refused connection"|*") Unauthorized")
                printf 'unavailable\n'; return ;;
        esac
    fi
    [[ "$reply" != *"$newline"* ]] || return 1
    read -r id state label native_pid details <<< "$reply"
    [[ "$id" == "$expected" ]] || return 1
    if [[ "$state" == RUNNING ]]; then
        native_pid=${native_pid%,}
        [[ "$rc" == 0 ]] && [[ "$label" == pid ]] && [[ "$native_pid" =~ ^[1-9][0-9]{0,9}$ ]] || return 1
        printf 'owner %s %s\n' "$id" "$native_pid"
    else
        [[ "$rc" =~ ^[03]$ ]] || return 1
        case "$state" in
            INACTIVE_STATES) printf 'registered %s %s\n' "$id" "$state" ;;
            *) return 1 ;;
        esac
    fi
""".rstrip(
    "\n"
).replace(
    "INACTIVE_STATES", "|".join(state for state in _SUPERVISOR_STATES if state != "RUNNING")
)

# 保持原生 stderr 和 stdout 分离，仅解析器生成的状态行进入作业回执。
_READ_OBSERVATION = r"""
read_observation() {
    local adapter=$1 expected=$2 capture response reply rc=0 diagnostic newline='
' marker='
OPSPILOT_NATIVE_RESULT
'
    capture=$(
        {
            reply=$(query_service "$adapter" 2>&3 | head -c 4097) || rc=$?
            printf '%s%s:%s' "$marker" "$rc" "$reply"
        } 3>&1 | head -c 8225
    ) || return 1
    [[ "$capture" == *"$marker"* ]] && [[ "${#capture}" -lt 8225 ]] || return 1
    diagnostic=${capture%%"$marker"*}
    diagnostic=${diagnostic%"$newline"}
    response=${capture#*"$marker"}
    rc=${response%%:*}
    reply=${response#*:}
    [[ "$rc" =~ ^[0-9]{1,3}$ ]] && [[ "$response" != *"$marker"* ]] || return 1
    [[ "${#reply}" -le 4096 ]] && [[ "${#diagnostic}" -le 4096 ]] || return 1
    [[ "$rc" != 124 ]] || return 1
    diagnostic=${diagnostic:-$reply}
    case "$adapter" in
        systemd) systemd_observation ;;
        supervisor) supervisor_observation ;;
    esac
}
""".strip(
    "\n"
)


def service_discovery_script(service: str) -> str:
    """使用固定只读查询，回执中只输出有限的接口和对象状态。"""
    if not isinstance(service, str) or not re.fullmatch(_SERVICE, service):
        raise ValueError("服务名格式不受支持。")
    lines = [_QUERY_SETUP, "query_service() {", '    case "$1" in']
    for adapter in _ADAPTERS:
        query = adapter.status_query(service)
        lines.extend(
            (
                f"        {adapter.name})",
                "            if command -v timeout >/dev/null 2>&1; then",
                f"                command timeout 5 {query}",
                "            else",
                f"                command {query}",
                "            fi ;;",
            )
        )
    lines.extend(
        (
            "    esac",
            "}",
            f"systemd_observation() {{\n{_SYSTEMD_OBSERVATION}\n}}",
            f"supervisor_observation() {{\n{_SUPERVISOR_OBSERVATION}\n}}",
            _READ_OBSERVATION,
            f"printf '%s\\n' {_DISCOVERY_HEADER}",
        )
    )
    for adapter in _ADAPTERS:
        lines.extend(
            (
                f"if ! command -v {adapter.query_prefix[0]} >/dev/null 2>&1; then",
                f"    printf '%s\\n' '{adapter.name} absent'",
                f"elif observation=$(read_observation {adapter.name} {shlex.quote(adapter.object_name(service))}); then",
                f"    printf '%s %s\\n' {adapter.name} \"$observation\"",
                "else",
                f"    printf '%s\\n' '{adapter.name} unknown'",
                "fi",
            )
        )
    lines.append(f"printf '%s\\n' {_DISCOVERY_END}")
    return "\n".join(lines)


def is_service_discovery_script(service: str, script: object) -> bool:
    """仅接受当前固定查证脚本和已发卡的旧版定稿。"""
    if not isinstance(service, str) or not re.fullmatch(_SERVICE, service) or not isinstance(script, str):
        return False
    return script in (service_discovery_script(service), _legacy_discovery_script(service))


def service_discovery_observations(service: str, data: dict) -> tuple[ServiceDiscoveryObservation, ...]:
    """解析已绑定到固定查证脚本的有限回执。调用方先核对脚本。"""
    if not isinstance(service, str) or not re.fullmatch(_SERVICE, service) or not isinstance(data, dict):
        return ()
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
        return ()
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
        return ()
    lines = output.splitlines()
    if len(lines) != len(_ADAPTERS) + 2 or lines[0] not in {_DISCOVERY_HEADER, _LEGACY_DISCOVERY_HEADER} or lines[-1] != _DISCOVERY_END:
        return ()
    legacy = lines[0] == _LEGACY_DISCOVERY_HEADER
    records = []
    for adapter, row in zip(_ADAPTERS, lines[1:-1]):
        fields = row.split()
        if len(fields) < 2 or fields[0] != adapter.name:
            return ()
        query = adapter.status_query(service)
        status = fields[1]
        object_name = adapter.object_name(service)
        states = _SYSTEMD_STATES if adapter is _SYSTEMD else _SUPERVISOR_STATES
        if len(fields) == 2 and status in ({"absent", "unproven"} if legacy else {"absent", "unavailable", "unknown"}):
            records.append(ServiceDiscoveryObservation(adapter.name, query, "unknown" if status == "unproven" else status))
        elif fields[2:] and fields[2] == object_name and status == "owner" and len(fields) == 4 and _PID.fullmatch(fields[3]):
            running = "active" if adapter is _SYSTEMD else "RUNNING"
            records.append(ServiceDiscoveryObservation(adapter.name, query, "owner", object_name, running, int(fields[3])))
        elif not legacy and status == "not_registered" and fields[2:] == [object_name]:
            records.append(ServiceDiscoveryObservation(adapter.name, query, "not_registered", object_name))
        elif not legacy and status == "registered" and len(fields) == 4 and fields[2] == object_name and fields[3] in states:
            records.append(ServiceDiscoveryObservation(adapter.name, query, "registered", object_name, fields[3]))
        else:
            return ()
    return tuple(records)


def service_discovery_diagnostic(service: str, data: dict) -> str:
    """解释为什么真实探测不能确定唯一已运行的服务。"""
    records = service_discovery_observations(service, data)
    if not records:
        return "探测回执不完整，无法确认服务管理归属。"
    if sum(record.status == "owner" for record in records) > 1:
        return "多个原生管理接口都报告该服务处于运行中，无法唯一确认管理归属。"
    if any(record.status == "owner" for record in records):
        return ""
    observations = {
        "absent": "命令不存在",
        "unavailable": "默认管理接口不可用",
        "not_registered": "此接口未注册目标对象",
        "registered": "已识别对象，状态为 {state}，未取得运行 PID",
        "unknown": "原生查询未证实运行状态或归属",
    }
    if all(record.status == "unknown" for record in records):
        clients = "、".join(record.query.split()[0] for record in records)
        return f"已找到 {clients} 客户端，原生查询未证实该服务处于运行中并返回有效 PID。"
    return "；".join(f"{record.query.split()[0]} {observations[record.status].format(state=record.native_state)}" for record in records) + "。"


def service_discovery_has_ambiguous_owner(service: str, data: dict) -> bool:
    """同一服务有两个原生管理归属时，不能选择默认操作。"""
    return sum(record.status == "owner" for record in service_discovery_observations(service, data)) > 1


def service_operation_from_receipt(service: str, data: dict) -> ServiceOperation | None:
    """解析绑定到固定探测脚本的实际回执，只允许已核实的唯一原生归属。"""
    records = service_discovery_observations(service, data)
    owners = [adapter for adapter, record in zip(_ADAPTERS, records) if record.status == "owner"]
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
