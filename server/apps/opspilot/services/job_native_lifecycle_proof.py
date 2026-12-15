"""从已核实的原生管理回执生成独立的状态和实例标识校验。"""

import re
import shlex
from dataclasses import dataclass

from apps.opspilot.services.job_followup_evidence import is_direct_probe_query

_PID_PUNCTUATION = ",;:."
_PID_TOKEN = re.compile(rf"[1-9][0-9]{{0,9}}[{re.escape(_PID_PUNCTUATION)}]?")
_RECORD_LIMIT = 512


@dataclass(frozen=True)
class NativeLifecycleProof:
    verification_script: str
    transition_probe: str


def _running_pid_row(output: object, object_name: str) -> bool:
    if not isinstance(output, str) or len(output.encode("utf-8", "replace")) > _RECORD_LIMIT or not output.replace("\t", "").isprintable():
        return False
    fields = output.split()
    return bool(
        len(fields) >= 4
        and fields[0] == object_name
        and fields[1].lower() == "running"
        and fields[2].lower() in {"pid", "pid:"}
        and _PID_TOKEN.fullmatch(fields[3])
    )


def _native_status_check(query: list[str], object_name: str, *, identity_only: bool) -> str:
    printed = "pid" if identity_only else "record"
    # 只在管道成功时输出一条有界回执，原生查询失败时不打印未验证的数据。
    return (
        "set -o pipefail\n"
        f"native_proof=$({shlex.join(query)} | LC_ALL=C awk -v object={shlex.quote(object_name)} '\n"
        '(":" $1) == (":" object) {\n'
        "    row_count++\n"
        f"    if (row_count != 1 || length($0) > {_RECORD_LIMIT}) {{ invalid = 1; next }}\n"
        "    pid = $4\n"
        f'    sub(/[{_PID_PUNCTUATION}]$/, "", pid)\n'
        "    printable = $0\n"
        '    gsub(/\\t/, "", printable)\n'
        '    if (tolower($2) != "running" || tolower($3) !~ /^pid:?$/ || pid !~ /^[1-9][0-9]*$/ || '
        "length(pid) > 10 || printable ~ /[[:cntrl:]]/) invalid = 1\n"
        "    record = $0\n"
        "}\n"
        "END {\n"
        "    if (row_count != 1 || invalid) exit 1\n"
        f"    print {printed}\n"
        "}') || {\n"
        "    native_proof_exit=$?\n"
        "    printf '%s\\n' '原生状态查询未返回唯一且可核验的运行对象及 PID。' >&2\n"
        '    exit "$native_proof_exit"\n'
        "}\n"
        "printf '%s\\n' \"$native_proof\""
    )


def derive_native_lifecycle_proof(verified_responses: list[dict], operation: str) -> NativeLifecycleProof | None:
    """同一管理接口、对象和状态格式时，由平台验证新的运行实例。"""
    if not verified_responses or not is_direct_probe_query(operation):
        return None
    operation_words = shlex.split(operation)
    if len(operation_words) != 3 or operation_words[1] != "restart":
        return None
    executable, _, object_name = operation_words
    if object_name.startswith("-"):
        return None
    first = verified_responses[0]
    command = first.get("command") if isinstance(first, dict) else None
    if not is_direct_probe_query(command):
        return None
    query = shlex.split(command)
    if query not in ([executable, "status"], [executable, "status", object_name]):
        return None
    if not all(
        isinstance(response, dict)
        and response.get("command") == command
        and response.get("object_name") == object_name
        and _running_pid_row(response.get("output"), object_name)
        for response in verified_responses
    ):
        return None
    return NativeLifecycleProof(
        verification_script=_native_status_check(query, object_name, identity_only=False),
        transition_probe=_native_status_check(query, object_name, identity_only=True),
    )
