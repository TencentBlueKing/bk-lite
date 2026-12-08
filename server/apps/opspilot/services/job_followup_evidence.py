"""为同一作业请求保留已确认执行的逐目标回执。"""

import hashlib
import re
import shlex

_RECEIPT_LIMIT = 4
_TARGET_LIMIT = 64
_RECEIPT_OUTPUT_BYTES = 12 * 1024
_STREAM_BYTES = 4 * 1024
_SCRIPT_BYTES = 4 * 1024
_TERMINAL_RESULTS = {"success", "failed", "timeout", "cancelled"}
_LEGACY_RESULTS = {"成功": "success", "失败": "failed", "部分失败": "failed"}
_STREAMS = ("stdout", "stderr")
_QUERY_TEXT_BYTES = 512
_QUERY_LINE_BYTES = 512
_QUERY_RESULT_ROWS = 64
_EXECUTABLE = re.compile(r"[\w./+-]+")
_LITERAL_ARGUMENT = re.compile(r"[\w./:@%+=, -]+")
_PROBE_DIGEST = re.compile(r"[0-9a-f]{64}")
_DISCOVERY_COMMANDS = frozenset(
    "command type which whereis realpath readlink basename dirname "
    "ps pgrep pidof pstree top htop kill killall pkill uname hostname id who w uptime date "
    "echo printf true false test env printenv cat head tail grep egrep fgrep sed awk mawk gawk nawk "
    "cut tr sort uniq wc tee find sh bash dash ash zsh ksh fish perl ruby node nodejs "
    "xargs sudo su exec eval source builtin time timeout stdbuf nice nohup setsid chroot setpriv".split()
)
_DISCOVERY_ROW = re.compile(r"(?:==.*==|/\S+|[0-9]+(?:\s+[0-9]+)*(?:\s+\S+)?)")
_QUERY_ERROR = re.compile(
    r"\berror\s*:|\b(?:no such|could not find|not (?:found|registered|loaded)|"
    r"does not exist|unknown (?:service|unit|process|object)|permission denied|connection refused)\b"
    r"|未找到|找不到|不存在|未注册|权限不足|拒绝访问|无法连接",
    re.I,
)
_OBJECT_IDENTIFIER_CHARACTERS = r"[\w./:@-]"
_LOCATION_VALUE = re.compile(r"(?:\.{0,2}/|[a-z][a-z0-9+.-]*://)", re.I)


def _target_scope(executed_args: dict) -> tuple[str, list[str]] | None:
    source = executed_args.get("target_source")
    target_ids = executed_args.get("target_ids")
    if not isinstance(source, str) or not 0 < len(source) <= 32:
        return None
    if isinstance(target_ids, str):
        target_ids = target_ids.split(",", _TARGET_LIMIT)
    if not isinstance(target_ids, (list, tuple)) or not 0 < len(target_ids) <= _TARGET_LIMIT:
        return None
    if not all(type(value) in (int, str) for value in target_ids):
        return None
    ids = [str(value).strip() for value in target_ids]
    if not all(0 < len(value) <= 128 for value in ids) or len(set(ids)) != len(ids):
        return None
    return source, ids


def _target_key(target: dict) -> tuple[str, str]:
    return target.get("name") or "", target.get("ip") or ""


def _target_keys(targets: object, expected_count: int) -> set[tuple[str, str]]:
    if not isinstance(targets, list) or len(targets) != expected_count or not all(isinstance(item, dict) for item in targets):
        return set()
    keys = [_target_key(target) for target in targets]
    if not all(all(isinstance(field, str) and len(field) <= 256 for field in key) and any(key) for key in keys):
        return set()
    unique = set(keys)
    return unique if len(unique) == expected_count else set()


def _excerpt(text: object, limit: int) -> tuple[str, bool]:
    if not isinstance(text, str):
        return "", False
    if len(text) <= limit and len(text.encode("utf-8", "replace")) <= limit:
        return text, False
    half = limit // 2
    prefix = text[:half].encode("utf-8", "replace")[:half].decode("utf-8", "ignore")
    suffix = text[-half:].encode("utf-8", "replace")[-half:].decode("utf-8", "ignore")
    # 只保留完整行，避免截断的输出被当作一次真实观测。
    start = prefix.rpartition("\n")[0]
    end = suffix.partition("\n")[2]
    return "\n".join(part for part in (start, end) if part), True


def _receipt_entry(receipt: dict, expected_count: int, script: object, is_probe: object, *, additional_commands=False) -> dict | None:
    task_id = receipt.get("task_id")
    status = receipt.get("status")
    execution_status = receipt.get("execution_status")
    targets = receipt.get("targets")
    if type(task_id) is not int or task_id <= 0 or not isinstance(status, str) or status == "仍在执行":
        return None
    if not isinstance(execution_status, str):
        execution_status = _LEGACY_RESULTS.get(status)
    if execution_status not in _TERMINAL_RESULTS or not _target_keys(targets, expected_count):
        return None

    stream_limit = min(_STREAM_BYTES, _RECEIPT_OUTPUT_BYTES // (len(_STREAMS) * expected_count))
    observations = []
    for target in targets:
        name, ip = _target_key(target)
        output = {key: _excerpt(target.get(key), stream_limit) for key in _STREAMS}
        exit_code = target.get("exit_code")
        observations.append(
            {
                "name": name,
                "ip": ip,
                **{key: text for key, (text, _) in output.items()},
                "exit_code": exit_code if type(exit_code) is int else None,
                "timed_out": target.get("timed_out") is True,
                "output_limited": target.get("output_limited") is True or any(limited for _, limited in output.values()),
            }
        )

    executed_script, script_limited = _excerpt(script, _SCRIPT_BYTES)
    entry = {
        "task_id": task_id,
        "status": status if status in _LEGACY_RESULTS else execution_status,
        "execution_status": execution_status,
        "targets": observations,
        "executed_script": executed_script,
        "executed_script_limited": receipt.get("executed_script_limited") is True or script_limited,
    }
    if type(is_probe) is bool:
        entry["prepare_followup"] = is_probe
    if additional_commands or receipt.get("additional_commands") is True:
        entry["additional_commands"] = True
    return entry


def _current_receipt(receipt: dict, executed_args: dict, expected_count: int) -> dict | None:
    additional_commands = executed_args.get("include_process_tree") is True or any(
        executed_args.get(key) for key in ("verification_script", "diagnostic_script", "transition_probe")
    )
    return _receipt_entry(
        receipt,
        expected_count,
        executed_args.get("script_content"),
        executed_args.get("prepare_followup"),
        additional_commands=additional_commands,
    )


def _matches_scope(previous: object, scope: tuple[str, list[str]]) -> bool:
    return isinstance(previous, dict) and (previous.get("target_source"), previous.get("target_ids")) == scope


def _scoped_receipts(previous: object, scope: tuple[str, list[str]], current: dict | None) -> list[dict]:
    _, ids = scope
    history = {}
    if _matches_scope(previous, scope):
        items = previous.get("receipts")
        for item in items[-_RECEIPT_LIMIT:] if isinstance(items, list) else ():
            if isinstance(item, dict) and (entry := _receipt_entry(item, len(ids), item.get("executed_script"), item.get("prepare_followup"))):
                history[entry["task_id"]] = entry

    if current:
        keys = _target_keys(current["targets"], len(ids))
        history = {task_id: item for task_id, item in history.items() if _target_keys(item["targets"], len(ids)) == keys}
        history[current["task_id"]] = current
    return list(history.values())[-_RECEIPT_LIMIT:]


def record_followup_evidence(previous: object, *, receipt: dict, executed_args: dict) -> dict:
    """追加一份绑定的执行回执，在同一范围内按真实作业号去重。"""
    scope = _target_scope(executed_args)
    if not scope:
        return {}
    source, ids = scope
    current = _current_receipt(receipt, executed_args, len(ids))
    prior = _scoped_receipts(previous, scope, None)
    if current and prior and _target_keys(prior[-1]["targets"], len(ids)) != _target_keys(current["targets"], len(ids)):
        previous, prior = None, []
    history = _probe_history(previous, scope, prior)
    if current and current.get("prepare_followup") is True and (identity := probe_identity(executed_args.get("script_content"))):
        history.add(identity)
    return {
        "target_source": source,
        "target_ids": ids,
        "receipts": _scoped_receipts(previous, scope, current),
        "probe_history": sorted(history),
    }


def _probe_history(previous: object, scope: tuple[str, list[str]], receipts: list[dict]) -> set[str]:
    recorded = previous.get("probe_history") if _matches_scope(previous, scope) else None
    history = {entry for entry in recorded if isinstance(entry, str) and _PROBE_DIGEST.fullmatch(entry)} if isinstance(recorded, list) else set()
    for batch in receipts:
        if batch.get("prepare_followup") is True and not batch["executed_script_limited"] and (identity := probe_identity(batch["executed_script"])):
            history.add(identity)
    return history


def recorded_probe(previous: object, *, executed_args: dict) -> bool:
    """按目标和查询去重，诊断正文裁剪后仍保留执行痕迹。"""
    scope = _target_scope(executed_args)
    identity = probe_identity(executed_args.get("script_content"))
    return bool(scope and identity and identity in _probe_history(previous, scope, _scoped_receipts(previous, scope, None)))


def followup_evidence_for_review(evidence: object, *, receipt: dict, executed_args: dict) -> list[dict]:
    """以最新回执目标顺序，返回按目标分组的真实输出和来源。"""
    targets = receipt.get("targets") or []
    scope = _target_scope(executed_args)
    if not scope:
        return targets
    current = _current_receipt(receipt, executed_args, len(scope[1]))
    if not current:
        return targets
    indexed = [(batch, {_target_key(target): target for target in batch["targets"]}) for batch in _scoped_receipts(evidence, scope, current)]
    result = []
    for index, target in enumerate(targets):
        key = _target_key(target)
        output = {stream: [] for stream in _STREAMS}
        line_counts = dict.fromkeys(_STREAMS, 0)
        observations = []
        for batch, by_target in indexed:
            item = by_target[key]
            observation = {field: batch[field] for field in ("task_id", "status", "execution_status")}
            observation.update({field: item[field] for field in ("exit_code", "timed_out", "output_limited")})
            if "prepare_followup" in batch:
                observation["prepare_followup"] = batch["prepare_followup"]
            if index == 0:
                # 同一个作业在所有目标执行同一脚本，按作业号引用即可。
                observation.update({field: batch[field] for field in ("executed_script", "executed_script_limited")})
            for stream in _STREAMS:
                text = item[stream]
                if text:
                    output[stream].append(text)
                row_count = sum(bool(line.strip()) for line in text.splitlines())
                start = line_counts[stream] + 1
                line_counts[stream] += row_count
                observation[f"{stream}_line_count"] = row_count
                observation[f"{stream}_line_range"] = [start, line_counts[stream]] if row_count else None
            observations.append(observation)
        result.append({**target, **{stream: "\n".join(parts) for stream, parts in output.items()}, "observations": observations})
    return result


def _direct_probe_words(script: object) -> list[str]:
    if not isinstance(script, str):
        return []
    script = script.strip()
    if not script or len(script.encode("utf-8", "replace")) > _QUERY_TEXT_BYTES or len(script.splitlines()) != 1:
        return []
    try:
        words = shlex.split(script)
    except ValueError:
        return []
    if not words or not _EXECUTABLE.fullmatch(words[0]) or words[0].startswith("-"):
        return []
    executable = words[0].rsplit("/", 1)[-1]
    if (
        not executable
        or executable in _DISCOVERY_COMMANDS
        or re.fullmatch(r"python[\d.]*", executable)
        or not all(_LITERAL_ARGUMENT.fullmatch(word) for word in words[1:])
    ):
        return []
    return words


def is_direct_probe_query(script: str) -> bool:
    """判断整个脚本是否只含一个可归因的字面量查询命令。"""
    return bool(_direct_probe_words(script))


def probe_identity(script: object) -> str:
    """只归一安全的字面量参数，复合脚本的引号、换行和空白仍影响标识。"""
    if not isinstance(script, str) or not script.strip():
        return ""
    words = _direct_probe_words(script)
    key = "argv\0" + shlex.join(words) if words else "script\0" + script
    return hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()


def has_unobserved_probe_location(script: str, user_requests, targets) -> bool:
    """无明确依据时，查询应使用客户端默认配置和连接位置。"""
    words = _direct_probe_words(script)
    for index, word in enumerate(words[1:], 1):
        if word == "--":
            break
        if not word.startswith("-"):
            continue
        flag, separator, value = word.partition("=")
        if not separator:
            value = words[index + 1] if index + 1 < len(words) else ""
            if not flag.startswith("--") and _LOCATION_VALUE.match(flag[2:]):
                value = flag[2:]
        if not _LOCATION_VALUE.match(value):
            continue
        pattern = re.compile(rf"(?<![\w./:@%+~-]){re.escape(value)}(?![\w./:@%+~-])")
        if any(pattern.search(text) for text in user_requests):
            continue
        if not targets or not all(
            any(pattern.search(line) and not _QUERY_ERROR.search(line) for line in str(target.get("stdout") or "").splitlines()) for target in targets
        ):
            return True
    return False


def grounded_probe_responses(previous: object, *, receipt: dict, executed_args: dict) -> list[list[dict]]:
    """返回逐目标可归因到实际查询的标准输出行，最近的作业优先。"""
    scope = _target_scope(executed_args)
    if not scope:
        return []
    current = _current_receipt(receipt, executed_args, len(scope[1]))
    if not current:
        return []

    eligible = [
        (batch, {_target_key(item): item for item in batch["targets"]})
        for batch in reversed(_scoped_receipts(previous, scope, current))
        if batch.get("prepare_followup") is True
        and not batch.get("additional_commands")
        and not batch["executed_script_limited"]
        and is_direct_probe_query(batch["executed_script"])
    ]
    targets = current["targets"]
    per_target_limit = min(16, _QUERY_RESULT_ROWS // len(targets))
    result = []
    for target in targets:
        key = _target_key(target)
        responses = []
        for batch, by_target in eligible:
            observation = by_target[key]
            if observation["exit_code"] != 0 or observation["timed_out"] or observation["output_limited"]:
                continue
            for row in observation["stdout"].splitlines():
                line = row.strip()
                if (
                    line
                    and len(line.encode("utf-8", "replace")) <= _QUERY_LINE_BYTES
                    and not _DISCOVERY_ROW.fullmatch(line)
                    and not _QUERY_ERROR.search(line)
                ):
                    responses.append({"task_id": batch["task_id"], "command": batch["executed_script"], "output": row})
                if len(responses) == per_target_limit:
                    break
            if len(responses) == per_target_limit:
                break
        result.append(responses)
    return result


def response_identifies_object(response: dict, object_name: str) -> bool:
    """检查声明的对象以完整标识出现在实际响应中。"""
    if not isinstance(object_name, str) or not 0 < len(object_name) <= 128 or not _LITERAL_ARGUMENT.fullmatch(object_name.strip()):
        return False
    object_name = object_name.strip()
    output = response.get("output")
    words = _direct_probe_words(response.get("command"))
    if not words or not isinstance(output, str):
        return False
    escaped = re.escape(object_name)
    boundary = _OBJECT_IDENTIFIER_CHARACTERS
    pattern = rf"(?<!{boundary}){escaped}(?!{boundary})"
    if any(word == object_name or (word.startswith("-") and word.partition("=")[2] == object_name) for word in words[1:]):
        return re.search(pattern, output) is not None
    # 未指定对象的状态清单以对象列区分各行，其他行的附带提及不能算作识别。
    return re.match(rf"{escaped}(?!{boundary})", output.lstrip(" \t●○*")) is not None
