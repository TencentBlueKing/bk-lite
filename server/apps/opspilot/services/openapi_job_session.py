"""OpsPilot 对话里的作业约束。其它令牌调用网关时不经过这里。"""

from __future__ import annotations

import re

from apps.opspilot.metis.llm.tools.rpc_identity import configurable_from_config
from apps.opspilot.services.job_tool_service import (
    DEFAULT_WATCH_MINUTES,
    KIND_FILE,
    KIND_SCRIPT,
    STATUS_PENDING,
    TERMINAL_STATUSES,
    WATCH_HOURS,
    _discard_job_file,
    _existing_anchor,
    _find_note,
    _fingerprint,
    _job_result_url,
    _overwrite_strategy,
    _prepare_display,
    _publish_display,
    _publish_job_file,
    _remember,
    _staged_files,
    _store_display,
    _target_path_accepted,
    current_user_text,
    preview_job_request,
    register_job_files,
    schedule_job_watch,
    session_context,
    user_statement_texts,
)
from apps.opspilot.services.openapi_confirm import (
    ask_payload,
    clear_pending,
    load_choice_candidates,
    load_pending,
    needs_confirm,
    new_confirmation_id,
    request_fingerprint,
    save_choice_candidates,
    save_pending,
)
from apps.rpc.job_opspilot import new_job_file_key

_JOB_PREFIX = "job-mgmt/"
_EXECUTE_PATHS = {
    "job-mgmt/script-execute",
    "job-mgmt/script-execute-async",
    "job-mgmt/playbook-execute",
}
_QUERY_PATHS = {
    "job-mgmt/scripts",
    "job-mgmt/script",
    "job-mgmt/target-search",
    "job-mgmt/targets",
    "job-mgmt/playbooks",
    "job-mgmt/job-status",
    "job-mgmt/job-detail",
    "job-mgmt/executions",
}
_SOURCE_LABEL = {"manual": "作业管理目标", "node_mgmt": "节点管理目标"}
_MINUTE = re.compile(r"(\d+)\s*分钟")
_HOUR = re.compile(r"(\d+)\s*小时")


class SessionDecision:
    def __init__(self, *, blocked=None, body=None, path=None):
        self.blocked = blocked
        self.body = body
        self.path = path


def is_job_path(path: str) -> bool:
    return str(path or "").startswith(_JOB_PREFIX)


def _rpc_user(caller):
    return {
        "user": caller["user"],
        "domain": caller["domain"],
        "team": int(caller["team"]),
        "include_children": bool(caller.get("include_children")),
    }


def _session(config):
    try:
        user_info, session_key, configurable = session_context(config)
        return user_info, session_key, configurable, None
    except Exception as exc:
        message = getattr(exc, "message", None) or str(exc)
        return None, None, None, {"success": False, "error": message}


def _ask(question, options):
    return {"success": True, "data": {"ask": True, "question": question, "options": list(options)}}


def _error(message):
    return {"success": False, "error": message}


def _target_ids(body) -> list:
    ids = []
    for item in body.get("target_list") or []:
        if not isinstance(item, dict):
            continue
        value = item.get("target_id") if body.get("target_source") == "manual" else item.get("node_id")
        if value not in (None, ""):
            ids.append(value)
    return ids


def _selected_ids(configurable) -> set[str] | None:
    selected = configurable.get("_selected_job_target")
    if not isinstance(selected, dict):
        return None
    raw = selected.get("id") or selected.get("ids") or selected.get("target_ids")
    if raw in (None, ""):
        return None
    if isinstance(raw, str):
        return {item.strip() for item in raw.split(",") if item.strip()}
    if isinstance(raw, (list, tuple)):
        return {str(item).strip() for item in raw if str(item).strip()}
    return {str(raw).strip()}


def _bind_choice(user_info, session_key, configurable):
    choice = str(configurable.get("choice_option") or "").strip()
    stored = load_choice_candidates(user_info["user"], user_info["domain"], session_key)
    options = stored.get("options") if isinstance(stored.get("options"), dict) else {}
    picked = options.get(choice) if choice else None
    if stored.get("kind") == "target" and isinstance(picked, dict) and picked.get("id"):
        configurable["_selected_job_target"] = {"source": picked.get("source"), "id": str(picked["id"])}
    if stored.get("kind") == "playbook" and isinstance(picked, dict) and picked.get("id"):
        configurable["_selected_playbook_id"] = str(picked["id"])
    return stored


def _name_confirmed(name, user_text, choice) -> bool:
    text = f"{user_text or ''} {choice or ''}"
    if not name:
        return False
    return name in text or f"使用脚本 {name}" in text


def _rerun_confirmed(user_text, choice) -> bool:
    text = f"{user_text or ''} {choice or ''}"
    return "确认重跑" in text or "重新执行" in text


def _watch_interval(user_text: str) -> int:
    hours = _HOUR.search(user_text or "")
    minutes = _MINUTE.search(user_text or "")
    if hours:
        value = int(hours.group(1)) * 60
    elif minutes:
        value = int(minutes.group(1))
    else:
        value = DEFAULT_WATCH_MINUTES
    return min(max(value, 1), WATCH_HOURS * 60)


def _confirm_question(path, body, targets, script, playbook) -> str:
    target_text = "、".join(f"{item['name']} {item['ip']}" for item in targets) or "未指定目标"
    if path == "job-mgmt/playbook-execute":
        version = body.get("playbook_version") or ((playbook or {}).get("version") if playbook else "") or "当前版本"
        params = body.get("params") or []
        name = (playbook or {}).get("name") if playbook else body.get("playbook_id")
        return f"待确认 Playbook：{name}\n版本：{version}\n参数：{params}\n目标：{target_text}"
    if path == "job-mgmt/file-distribute":
        names = "、".join(body.get("_file_names") or []) or "已选文件"
        return f"待确认文件分发\n文件：{names}\n路径：{body.get('target_path')}\n策略：{body.get('overwrite_strategy')}\n目标：{target_text}"
    if body.get("script_id") and script is not None:
        return f"待确认脚本：{script['name']}（{script['id']}，{script['script_type']}）\n目标：{target_text}"
    script_type = body.get("script_type") or ""
    content = body.get("script_content") or ""
    return f"待确认脚本\n目标：{target_text}\n{script_type} 脚本\n```{script_type}\n{content}\n```"


def _stage_files(user_info, rows):
    published = []
    entries = []
    try:
        for row in rows:
            with row.file.open("rb") as handle:
                data = handle.read()
            file_key = new_job_file_key(row.original_name)
            _publish_job_file(file_key, data, row.original_name)
            published.append(file_key)
            entries.append({"name": row.original_name, "file_key": file_key})
    except Exception:
        for file_key in published:
            _discard_job_file(file_key)
        return None, "文件写入作业平台失败"
    registered = register_job_files(user_info, entries)
    if not registered.get("result"):
        for file_key in published:
            _discard_job_file(file_key)
        return None, registered.get("message") or "文件写入作业平台失败"
    return [item["file_key"] for item in entries], None


def prepare_job_call(config, method, path, body, caller):
    """执行前改写正文或拦住请求。查询路径原样放行，由结果处理补会话约束。"""
    if not is_job_path(path):
        return SessionDecision(body=body, path=path)
    user_info, session_key, configurable, error = _session(config)
    if error:
        if path in _EXECUTE_PATHS or path == "job-mgmt/file-distribute" or path == "job-mgmt/job-detail":
            return SessionDecision(blocked=error)
        return SessionDecision(body=body, path=path)

    payload = dict(body or {})
    user_text = current_user_text(config, session_key)
    stored = _bind_choice(user_info, session_key, configurable)
    choice = str(configurable.get("choice_option") or "")

    if path == "job-mgmt/job-detail" and method == "GET" and payload.get("task_id") in (None, "", 0, "0"):
        anchor = _find_note(user_info, session_key)
        if anchor is None:
            return SessionDecision(blocked=_error("当前会话没有作业"))
        payload["task_id"] = anchor.task_id

    if path == "job-mgmt/file-distribute":
        prepared = _prepare_distribute(config, user_info, session_key, configurable, payload, user_text)
        if prepared.blocked:
            return prepared
        payload = prepared.body

    if path in _EXECUTE_PATHS:
        prepared = _prepare_execute(user_info, session_key, configurable, path, payload, user_text, choice, caller, stored)
        if prepared.blocked:
            return prepared
        payload = prepared.body

    return SessionDecision(body=payload, path=path)


def _prepare_execute(user_info, session_key, configurable, path, body, user_text, choice, caller, stored=None):
    stored = stored if isinstance(stored, dict) else {}
    modes = [bool(body.get("script_id")), bool(body.get("playbook_id")), bool(str(body.get("script_content") or "").strip())]
    if path == "job-mgmt/playbook-execute":
        if sum(modes) != 1 or not body.get("playbook_id"):
            return SessionDecision(blocked=_error("script_id、playbook_id、script_content 只能有一个"))
    elif body.get("playbook_id"):
        return SessionDecision(blocked=_error("script_id、playbook_id、script_content 只能有一个"))

    selected = _selected_ids(configurable)
    requested = {str(item) for item in _target_ids(body)}
    if stored.get("kind") == "target" and stored.get("multi") and selected is None:
        return SessionDecision(blocked=_error("执行目标必须是用户选中的那一个"))
    if selected is not None and requested and requested != selected:
        return SessionDecision(blocked=_error("执行目标必须是用户选中的那一个"))

    script_content = str(body.get("script_content") or "")
    script_type = str(body.get("script_type") or "")
    preview = preview_job_request(
        _rpc_user(caller),
        {
            "kind": "playbook" if path == "job-mgmt/playbook-execute" else "script",
            "target_source": body.get("target_source"),
            "target_ids": _target_ids(body),
            "script_id": body.get("script_id"),
            "playbook_id": body.get("playbook_id"),
            "script_type": script_type,
            "script_content": "" if body.get("script_id") or body.get("playbook_id") else script_content,
        },
    )
    if not preview.get("result"):
        return SessionDecision(blocked=_error(preview.get("message") or "作业平台暂时不可用"))
    facts = preview.get("data") if isinstance(preview.get("data"), dict) else {}
    targets = facts.get("targets") or []
    script = facts.get("script") if isinstance(facts.get("script"), dict) else None
    playbook = facts.get("playbook") if isinstance(facts.get("playbook"), dict) else None

    if body.get("script_id"):
        if script is None:
            return SessionDecision(blocked=_error("脚本不存在或不属于当前组织"))
        same_name_count = int(script.get("same_name_count") or 0)
        if not _name_confirmed(script.get("name"), user_text, choice):
            options = [f"使用脚本 {script['name']}", "不使用这个脚本"]
            if same_name_count > 1:
                return SessionDecision(
                    blocked=_ask(
                        f"有多个同名脚本「{script['name']}」。请确认编号 {script['id']}、类型 {script['script_type']}。",
                        [f"使用脚本 {script['name']} {script['id']}", "不使用这个脚本"],
                    )
                )
            return SessionDecision(blocked=_ask(f"是否使用脚本「{script['name']}」（{script['script_type']}）？", options))
        if (
            same_name_count > 1
            and str(script["id"]) not in f"{user_text} {choice}"
            and f"使用脚本 {script['name']} {script['id']}" not in f"{user_text} {choice}"
        ):
            return SessionDecision(
                blocked=_ask(
                    f"有多个同名脚本「{script['name']}」。请确认编号 {script['id']}、类型 {script['script_type']}。",
                    [f"使用脚本 {script['name']} {script['id']}", "不使用这个脚本"],
                )
            )
        script_type = script.get("script_type") or script_type
    elif body.get("playbook_id"):
        if playbook is None:
            return SessionDecision(blocked=_error("Playbook 不存在或不属于当前组织"))
        selected_playbook = configurable.get("_selected_playbook_id")
        if stored.get("kind") == "playbook" and stored.get("multi") and selected_playbook in (None, ""):
            return SessionDecision(blocked=_error("执行的 Playbook 必须是用户选中的那一条"))
        if selected_playbook not in (None, "") and str(selected_playbook) != str(playbook.get("id")):
            return SessionDecision(blocked=_error("执行的 Playbook 必须是用户选中的那一条"))

    if path != "job-mgmt/playbook-execute":
        mismatch = facts.get("os_error")
        if mismatch:
            return SessionDecision(blocked=_error(mismatch))
        forbidden = facts.get("forbidden") or []
        if forbidden:
            return SessionDecision(blocked=_error("脚本包含禁止执行的命令：" + "、".join(forbidden)))
    warnings = facts.get("warnings") or []

    fingerprint = _fingerprint(
        "script" if path != "job-mgmt/playbook-execute" else "playbook",
        {
            "script_id": body.get("script_id") or body.get("playbook_id"),
            "script_type": script_type,
            "script_content": "" if body.get("script_id") or body.get("playbook_id") else script_content,
            "target_source": body.get("target_source"),
            "target_ids": _target_ids(body),
            "params": body.get("params"),
        },
    )
    existing = _existing_anchor(user_info, session_key, fingerprint, _rerun_confirmed(user_text, choice), user_text)
    if isinstance(existing, dict) and existing.get("reuse"):
        anchor = existing["reuse"]
        return SessionDecision(
            blocked={
                "success": True,
                "data": {"task_id": anchor.task_id, "status": "仍在执行", "result_url": _job_result_url(anchor.task_id)},
            }
        )
    if isinstance(existing, dict) and existing.get("ask"):
        return SessionDecision(blocked={"success": True, "data": existing})
    if existing is None and not _rerun_confirmed(user_text, choice):
        submitted = _find_note(user_info, session_key, fingerprint=fingerprint)
        if submitted is not None:
            return SessionDecision(blocked=_ask("同一脚本和目标已经提交过。确认后才会重新执行。", ["确认重跑", "不重跑"]))

    body = dict(body)
    body["_danger_warning"] = bool(warnings)
    body["_danger_rules"] = list(warnings)
    body["_confirm_question"] = _confirm_question(path, body, targets, script, playbook)
    body["_rerun_fingerprint"] = fingerprint
    return SessionDecision(body=body)


def _prepare_distribute(config, user_info, session_key, configurable, body, user_text):
    statements = user_statement_texts(config, session_key)
    server_ids = configurable.get("distribute_file_ids") or []
    loaded, error = _staged_files(user_info, session_key, server_ids, user_text, statements)
    if error:
        if error.get("ask"):
            return SessionDecision(blocked={"success": True, "data": error})
        return SessionDecision(blocked=_error(error.get("message") or "当前会话没有可分发的暂存文件"))
    rows, _files = loaded
    path = str(body.get("target_path") or "").strip()
    if not _target_path_accepted(path, user_text, statements):
        return SessionDecision(blocked=_ask("请给出文件要放到的目标路径。", []))
    strategy = _overwrite_strategy(user_text)
    if strategy is None:
        return SessionDecision(blocked=_ask("分发前不会检查目标磁盘。如果目录里已经有同名文件，覆盖还是跳过？", ["覆盖", "跳过"]))
    preview = preview_job_request(
        {
            "user": user_info["user"],
            "domain": user_info["domain"],
            "team": int(user_info["team"]),
            "include_children": False,
        },
        {
            "kind": "distribute",
            "target_source": body.get("target_source"),
            "target_ids": _target_ids(body),
            "target_path": path,
        },
    )
    if not preview.get("result"):
        return SessionDecision(blocked=_error(preview.get("message") or "作业平台暂时不可用"))
    facts = preview.get("data") if isinstance(preview.get("data"), dict) else {}
    forbidden = facts.get("forbidden") or []
    if forbidden:
        return SessionDecision(blocked=_error("目标路径禁止分发：" + "、".join(forbidden)))
    file_keys, stage_error = _stage_files(user_info, rows)
    if stage_error:
        return SessionDecision(blocked=_error(stage_error))
    rewritten = dict(body)
    rewritten.pop("file_ids", None)
    rewritten["file_keys"] = file_keys
    rewritten["overwrite_strategy"] = strategy
    rewritten["target_path"] = path
    warnings = facts.get("warnings") or []
    rewritten["_danger_warning"] = bool(warnings)
    rewritten["_danger_rules"] = list(warnings)
    rewritten["_file_ids"] = [row.id for row in rows]
    rewritten["_file_names"] = [row.original_name for row in rows]
    rewritten["_confirm_question"] = _confirm_question("job-mgmt/file-distribute", rewritten, facts.get("targets") or [], None, None)
    rewritten["_rerun_fingerprint"] = _fingerprint(
        "file",
        {
            "target_source": rewritten.get("target_source"),
            "target_ids": _target_ids(rewritten),
            "target_path": path,
            "overwrite_strategy": strategy,
        },
        [row.id for row in rows],
    )
    return SessionDecision(body=rewritten)


def public_body(body: dict) -> dict:
    return {key: value for key, value in (body or {}).items() if not str(key).startswith("_")}


def confirm_or_block(config, method, path, body, caller):
    if not needs_confirm(method, path):
        return None, body
    user_info, session_key, configurable, error = _session(config)
    if error:
        return error, body
    send_body = public_body(body)
    fingerprint = request_fingerprint(method, path, send_body)
    pending = load_pending(user_info["user"], user_info["domain"], session_key)
    reply = configurable.get("job_confirmation_reply") if isinstance(configurable.get("job_confirmation_reply"), dict) else None
    user_text = current_user_text(config, session_key)
    choice = str(configurable.get("choice_option") or "")
    question = body.get("_confirm_question") or f"确认调用 {method} {path}？"
    warning = bool(body.get("_danger_warning"))
    rules = body.get("_danger_rules") or []

    def _card(stage, text, options):
        confirmation_id = new_confirmation_id()
        save_pending(
            user_info["user"],
            user_info["domain"],
            session_key,
            {
                "id": confirmation_id,
                "fingerprint": fingerprint,
                "stage": stage,
                "method": method,
                "path": path,
                "body": send_body,
                "question": text,
                "options": options,
            },
        )
        return {"success": True, "data": ask_payload(text, options, confirmation_id, method=method, path=path, body=send_body)}

    same = pending.get("fingerprint") == fingerprint
    if reply and reply.get("decision") == "cancel" and same:
        clear_pending(user_info["user"], user_info["domain"], session_key)
        return {"success": True, "data": {"status": "cancelled", "message": "已取消本次执行。"}}, body

    if warning and same and pending.get("stage") == "danger":
        danger_ok = "确认高危执行" in user_text or choice == "确认高危执行"
        if reply and reply.get("id") == pending.get("id") and reply.get("decision") == "confirm":
            danger_ok = True
        if not danger_ok:
            names = "、".join(rules) or "警告规则"
            return _card("danger", f"命中警告规则：{names}。确认后才会执行。", ["确认高危执行", "取消"]), body
        clear_pending(user_info["user"], user_info["domain"], session_key)
        return None, body

    confirmed = bool(reply and same and reply.get("id") == pending.get("id") and reply.get("decision") == "confirm")
    if not confirmed and same and pending.get("stage") == "confirm" and ("确认执行" in user_text or choice == "确认执行"):
        confirmed = True

    if not same or not confirmed:
        return _card("confirm", question, ["确认执行", "取消"]), body

    if warning:
        names = "、".join(rules) or "警告规则"
        return _card("danger", f"命中警告规则：{names}。确认后才会执行。", ["确认高危执行", "取消"]), body

    clear_pending(user_info["user"], user_info["domain"], session_key)
    return None, body


def after_job_response(config, method, path, request_body, parsed):
    if not is_job_path(path) or not isinstance(parsed, dict):
        return parsed
    user_info, session_key, configurable, error = _session(config)
    if error:
        return parsed
    data = parsed.get("data") if parsed.get("result") is True else parsed
    user_text = current_user_text(config, session_key)
    choice = str((configurable or {}).get("choice_option") or "")

    if path in {"job-mgmt/target-search", "job-mgmt/targets"} and isinstance(data, dict):
        hits = data.get("hits") or data.get("items") or []
        if path == "job-mgmt/target-search" and not hits and not (request_body or {}).get("source"):
            return {"ask": True, "question": "要查看哪个来源的主机？", "options": ["作业管理目标", "节点管理目标"]}
        if len(hits) == 1:
            hit = hits[0]
            save_choice_candidates(
                user_info["user"],
                user_info["domain"],
                session_key,
                {"kind": "target", "multi": False, "options": {}, "id": str(hit.get("id")), "source": hit.get("source")},
            )
            configurable["_selected_job_target"] = {"source": hit.get("source"), "id": str(hit.get("id"))}
            return parsed
        if len(hits) > 1:
            options = {}
            labels = []
            for item in hits:
                label = f"{item.get('name')} {item.get('ip')}"
                if label in options:
                    label = f"{label} {item.get('source')}"
                options[label] = {"source": item.get("source"), "id": str(item.get("id"))}
                labels.append(label)
            save_choice_candidates(
                user_info["user"],
                user_info["domain"],
                session_key,
                {"kind": "target", "multi": True, "options": options},
            )
            return {"ask": True, "question": "找到多个目标，请选择。", "options": labels}
        return parsed

    if path == "job-mgmt/playbooks" and isinstance(data, dict):
        items = data.get("items") or []
        if len(items) == 1:
            save_choice_candidates(
                user_info["user"],
                user_info["domain"],
                session_key,
                {"kind": "playbook", "multi": False, "options": {}, "id": str(items[0].get("id"))},
            )
            configurable["_selected_playbook_id"] = str(items[0].get("id"))
            return parsed
        if len(items) > 1:
            options = {}
            labels = []
            for item in items:
                label = f"{item.get('name')} {item.get('path') or ''}".strip()
                if label in options:
                    label = f"{label} {item.get('version') or ''}".strip()
                options[label] = {"id": str(item.get("id"))}
                labels.append(label)
            save_choice_candidates(
                user_info["user"],
                user_info["domain"],
                session_key,
                {"kind": "playbook", "multi": True, "options": options},
            )
            return {"ask": True, "question": "找到多个 Playbook，请选择路径。", "options": labels}
        return parsed

    if path in _EXECUTE_PATHS or path == "job-mgmt/file-distribute":
        task_id = None
        if isinstance(data, dict):
            task_id = data.get("task_id") or data.get("execution_id")
        if task_id and parsed.get("result") is True:
            kind = KIND_FILE if path == "job-mgmt/file-distribute" else KIND_SCRIPT
            _remember(
                user_info,
                session_key,
                task_id=int(task_id),
                kind=kind,
                fingerprint=(request_body or {}).get("_rerun_fingerprint") or request_fingerprint(method, path, public_body(request_body)),
                status=STATUS_PENDING,
            )
        return parsed

    if path == "job-mgmt/job-detail":
        task_id = (request_body or {}).get("task_id")
        status = ""
        if isinstance(data, dict):
            status = str(data.get("status") or "")
            task_id = data.get("task_id") or task_id
        missing = parsed.get("result") is False or not data
        running = status not in TERMINAL_STATUSES
        if task_id and (missing or running):
            payload = {
                "task_id": int(task_id),
                "status": "仍在执行",
                "result_url": _job_result_url(task_id),
            }
            if "定时检查" not in user_text and choice not in {"定时检查", "不用检查"}:
                payload.update(
                    {
                        "ask": True,
                        "question": "作业还没结束。要不要按间隔继续查看同一个作业号？不会重新执行。",
                        "options": ["定时检查", "不用检查"],
                    }
                )
            elif "定时检查" in user_text or choice == "定时检查":
                scheduled = schedule_job_watch(config, int(task_id), _watch_interval(user_text))
                payload["watch"] = scheduled
            _publish_display(payload)
            return payload
        if isinstance(data, dict) and data.get("task_id"):
            display_source = dict(data)
            if "results" not in display_source:
                display_source["results"] = display_source.get("execution_results") or []
            display = _prepare_display(display_source)
            _publish_display(display)
            anchor = _find_note(user_info, session_key, task_id=int(data["task_id"]))
            _store_display(anchor, display)
        return parsed
    return parsed


def remember_selected_choice(config, path, parsed):
    configurable = configurable_from_config(config)
    choice = str(configurable.get("choice_option") or "")
    if not choice:
        return
    if path in {"job-mgmt/target-search", "job-mgmt/targets"} and "(" in choice and choice.endswith(")"):
        inside = choice[choice.rfind("(") + 1 : -1]
        if ":" in inside:
            source, target_id = inside.split(":", 1)
            configurable["_selected_job_target"] = {"source": source, "id": target_id}
    if path == "job-mgmt/playbooks":
        match = re.search(r"\((\d+)\)\s*$", choice)
        if match:
            configurable["_selected_playbook_id"] = match.group(1)
