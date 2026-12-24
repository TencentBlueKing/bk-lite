"""OpsPilot 作业入口。

身份只来自已校验的签名。请求体中的组织、用户、执行人和脚本正文（脚本库）全部忽略。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timedelta
from ipaddress import ip_address
from itertools import islice

from asgiref.sync import async_to_sync
from django.core.files.base import ContentFile
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from apps.core.logger import job_logger as logger
from apps.core.utils.viewset_utils import build_json_membership_query
from apps.job_mgmt.constants import ExecutionStatus, JobType, TriggerSource
from apps.job_mgmt.models import DistributionFile, JobExecution, Playbook, Script, Target
from apps.job_mgmt.services.dangerous_checker import DangerousChecker
from apps.job_mgmt.services.execution_service import ExecutionAlreadySubmitted, ExecutionAuthorizationError, ExecutionDispatchError, ExecutionService
from apps.job_mgmt.services.instance_permission import actor_instance_allowed, filter_actor_queryset, filter_manual_execution_results, load_actor_user
from apps.job_mgmt.services.opspilot_execution_history import list_executions
from apps.job_mgmt.services.param_crypto import MASKED_DEFAULT, ParamCrypto
from apps.job_mgmt.services.target_vault import credential_actor
from apps.job_mgmt.utils.team_authz import is_team_authorized
from apps.node_mgmt.utils.s3 import upload_file_to_s3
from apps.rpc.jetstream import JetStreamService
from apps.rpc.job_opspilot import (
    ACTION_DESCRIBE_SCRIPT,
    ACTION_DISTRIBUTE,
    ACTION_EXECUTE,
    ACTION_LIST_EXECUTIONS,
    ACTION_LIST_PLAYBOOK_SCRIPTS,
    ACTION_LIST_SCRIPTS,
    ACTION_LIST_TARGETS,
    ACTION_PREVIEW,
    ACTION_QUERY,
    ACTION_REGISTER_FILES,
    ACTION_SEARCH_TARGETS,
    is_job_file_key,
    verify_opspilot_job_request,
)
from apps.system_mgmt.models import User as SystemUser
from apps.system_mgmt.utils.group_utils import GroupUtils

ALLOWED_SCRIPT_TYPES = ("shell", "python", "powershell", "bat")
SCRIPT_OS = {
    "shell": "linux",
    "python": "linux",
    "powershell": "windows",
    "bat": "windows",
}
OS_LABEL = {"linux": "Linux", "windows": "Windows"}
OS_SCRIPT_TYPES = {"linux": "shell、python", "windows": "powershell、bat"}
JOB_NODE_TYPES = ("host", "container")
CUSTOM_TIMEOUT_SECONDS = 600
MAX_PAGE_SIZE = 20
SEARCH_LIMIT = 20
_APPROVED_SUBMIT_KEY = re.compile(r"[0-9a-f]{64}")


def _int_env(name, default):
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _max_upload_bytes() -> int:
    return _int_env("JOB_MAX_UPLOAD_FILE_SIZE_MB", 1024) * 1024 * 1024


def _deny():
    return {"result": False, "message": "作业请求签名无效"}


def _verified_actor(action, token, user_info):
    try:
        payload = verify_opspilot_job_request(token, action, user_info)
    except PermissionDenied:
        return None
    return {
        "team": payload["team_id"],
        "user": payload["user"],
        "domain": payload["domain"],
        "include_children": payload["include_children"] is True,
        "is_superuser": False,
    }


def _rule_names(items) -> list[str]:
    names = []
    for item in items or []:
        name = item.get("rule_name") if isinstance(item, dict) else None
        if name and name not in names:
            names.append(name)
    return names


def _danger_gate(check_result, confirmed: bool):
    if check_result.has_forbidden:
        return {"result": False, "code": "forbidden", "rules": _rule_names(check_result.forbidden)}
    if check_result.has_warning and not confirmed:
        return {"result": False, "code": "confirm", "rules": _rule_names(check_result.warnings)}
    return None


def _public_param(param: dict) -> dict:
    default = param.get("default")
    encrypted = bool(param.get("is_encrypted"))
    has_default = default not in (None, "")
    item = {
        "name": param.get("name") or "",
        "required": bool(param.get("is_required")),
        "type": param.get("type") or "text",
        "options": list(param.get("options") or []),
        "has_default": has_default,
        "encrypted": encrypted,
    }
    if has_default:
        item["default"] = MASKED_DEFAULT if encrypted else default
    return item


def _script_queryset(team_id, actor):
    queryset = Script.objects.all()
    queryset = queryset.filter(build_json_membership_query(queryset, "team", [team_id]))
    return filter_actor_queryset(queryset, actor, "script")


def _playbook_queryset(team_id, actor):
    queryset = Playbook.objects.all()
    queryset = queryset.filter(build_json_membership_query(queryset, "team", [team_id]))
    return filter_actor_queryset(queryset, actor, "playbook")


def _permission_scope(actor):
    user = load_actor_user(actor)
    if user is None:
        raise ExecutionAuthorizationError("无权访问当前组织的作业资源", status_code=403)
    return {"permission_user": user, "permission_team": actor["team"], "include_children": False}


def _script_paths(file_list) -> list[str]:
    """把 Playbook 文件树收成可选的 yml/yaml 路径，不带文件内容。"""

    found = []

    def add(path):
        if path.lower().endswith((".yml", ".yaml")) and path not in found:
            found.append(path)

    def join(prefix, name):
        cleaned = str(name or "").replace("\\", "/").strip("/")
        if not cleaned or any(part in {"", ".", ".."} for part in cleaned.split("/")):
            return ""
        return f"{prefix}/{cleaned}" if prefix else cleaned

    def walk(nodes, prefix):
        if isinstance(nodes, str):
            path = join(prefix, nodes)
            if path:
                add(path)
            return
        if not isinstance(nodes, list):
            return
        for node in nodes:
            if isinstance(node, str):
                walk(node, prefix)
                continue
            if not isinstance(node, dict):
                continue
            path = join(prefix, node.get("name"))
            children = node.get("children")
            if node.get("type") == "directory" or isinstance(children, list):
                walk(children or [], path or prefix)
                continue
            if path:
                add(path)

    walk(file_list, "")
    return found


def _playbook_public_param(param):
    if not isinstance(param, dict) or not str(param.get("name") or "").strip():
        return None
    if "is_required" in param or param.get("type"):
        return _public_param(param)
    default = param.get("default")
    has_default = default not in (None, "") and not isinstance(default, (dict, list))
    item = {
        "name": str(param.get("name")),
        "required": False,
        "type": "text",
        "options": [],
        "has_default": has_default,
        "encrypted": False,
    }
    if has_default:
        item["default"] = default
    return item


def _positive_ids(values) -> list[int] | None:
    if isinstance(values, str):
        values = [item for item in values.split(",") if item.strip()]
    if not isinstance(values, list) or not values:
        return None
    parsed = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            return None
        if isinstance(value, str) and not value.strip().isdecimal():
            return None
        number = int(value)
        if number <= 0 or number in parsed:
            return None
        parsed.append(number)
    return parsed


def _node_permission(actor):
    return {
        "username": actor["user"],
        "domain": actor["domain"],
        "current_team": actor["team"],
        "include_children": actor.get("include_children") is True,
        "is_superuser": False,
    }


def _search_nodes(actor, keyword: str) -> list[dict]:
    try:
        from apps.node_mgmt.nats.node import _authorized_node_queryset

        queryset = _authorized_node_queryset(
            {
                "user": actor["user"],
                "domain": actor["domain"],
                "team": actor["team"],
                "include_children": False,
                "is_superuser": False,
            }
        )
        if keyword:
            queryset = queryset.filter(Q(name__icontains=keyword) | Q(ip__icontains=keyword))
        rows = list(queryset.order_by("id").values("id", "name", "ip", "operating_system", "node_type")[:SEARCH_LIMIT])
    except Exception as exc:
        logger.warning(
            "event=opspilot_job_node_search_failed failed_stage=search_nodes error_type=%s",
            type(exc).__name__,
        )
        return []
    return [
        {
            "source": "node_mgmt",
            "id": str(row["id"]),
            "name": row["name"],
            "ip": str(row["ip"] or ""),
            "os": str(row["operating_system"] or ""),
            "node_type": row["node_type"],
        }
        for row in rows
    ]


def _list_nodes(actor, cursor: str, os_type: str = "", node_type: str = "") -> dict:
    try:
        from apps.node_mgmt.nats.node import _authorized_node_queryset

        queryset = _authorized_node_queryset(
            {
                "user": actor["user"],
                "domain": actor["domain"],
                "team": actor["team"],
                "include_children": False,
                "is_superuser": False,
            }
        )
        if os_type:
            queryset = queryset.filter(operating_system=os_type)
        if node_type:
            queryset = queryset.filter(node_type=node_type)
        if cursor:
            queryset = queryset.filter(id__gt=cursor)
        rows = list(queryset.order_by("id").values("id", "name", "ip", "operating_system", "node_type")[: MAX_PAGE_SIZE + 1])
    except Exception as exc:
        logger.warning(
            "event=opspilot_job_node_list_failed failed_stage=list_nodes error_type=%s",
            type(exc).__name__,
        )
        return {"result": False, "message": "无法读取节点管理目标清单，请稍后重试。"}
    has_more = len(rows) > MAX_PAGE_SIZE
    rows = rows[:MAX_PAGE_SIZE]
    page = {
        "items": [
            {
                "source": "node_mgmt",
                "id": str(row["id"]),
                "name": row["name"],
                "ip": str(row["ip"] or ""),
                "os": str(row["operating_system"] or ""),
                "node_type": row["node_type"],
            }
            for row in rows
        ],
        "next_cursor": str(rows[-1]["id"]) if has_more else None,
        "has_more": has_more,
    }
    return {"result": True, "data": page}


def _manual_target_queryset(actor):
    return filter_actor_queryset(Target.objects.filter(team_memberships__team_id=actor["team"]), actor, "target")


def _manual_hits(team_id, keyword: str, actor) -> list[dict]:
    found = {}
    queryset = _manual_target_queryset(actor)
    for field in ("name", "ip"):
        rows = queryset.filter(**{f"{field}__icontains": keyword}).order_by("-id").values("id", "name", "ip", "os_type")[:SEARCH_LIMIT]
        for row in rows:
            found[row["id"]] = {
                "source": "manual",
                "id": str(row["id"]),
                "name": row["name"],
                "ip": str(row["ip"]),
                "os": row.get("os_type") or "",
            }
    return list(found.values())[:SEARCH_LIMIT]


def _actor_visible_teams(actor):
    team = int(actor["team"])
    if actor.get("include_children") is not True:
        return {team}
    user = SystemUser.objects.filter(username=actor["user"], domain=actor["domain"]).first()
    groups = list(getattr(user, "group_list", None) or [])
    expanded = GroupUtils.get_user_authorized_child_groups(groups, team, include_children=True)
    visible = {team}
    for item in expanded or []:
        try:
            visible.add(int(item))
        except (TypeError, ValueError):
            continue
    return visible


def _preview_targets(source, target_list):
    rows = []
    for item in target_list or []:
        if source == "node_mgmt":
            rows.append(
                {
                    "id": str(item.get("node_id")),
                    "name": item.get("name") or "",
                    "ip": str(item.get("ip") or ""),
                    "os": str(item.get("os") or ""),
                    "source": "node_mgmt",
                }
            )
        else:
            rows.append(
                {
                    "id": str(item.get("target_id")),
                    "name": item.get("name") or "",
                    "ip": str(item.get("ip") or ""),
                    "os": str(item.get("os") or ""),
                    "source": "manual",
                }
            )
    return rows


def _resolve_targets(actor, source, raw_ids, allowed_teams=None, *, operate=True):
    team_id = actor["team"]
    allowed = set(allowed_teams) if allowed_teams else {team_id}
    if source == "manual":
        ids = _positive_ids(raw_ids)
        if not ids:
            return None, "目标不能为空"
        rows = list(Target.objects.filter(id__in=ids))
        if len(rows) != len(ids) or any(not is_team_authorized(row.team, allowed) for row in rows):
            return None, "目标不存在或不属于当前组织"
        if any(not actor_instance_allowed(actor, "target", row, operate=operate) for row in rows):
            return None, "目标不存在或不属于当前组织"
        by_id = {row.id: row for row in rows}
        target_list = [
            {
                "target_id": by_id[item_id].id,
                "name": by_id[item_id].name,
                "ip": str(by_id[item_id].ip),
                "os": by_id[item_id].os_type or "",
            }
            for item_id in ids
        ]
    elif source == "node_mgmt":
        if isinstance(raw_ids, str):
            raw_ids = [item.strip() for item in raw_ids.split(",") if item.strip()]
        if not isinstance(raw_ids, list) or not raw_ids:
            return None, "目标不能为空"
        node_ids = []
        for item in raw_ids:
            text = str(item).strip()
            if not text or text in node_ids:
                return None, "目标不能为空"
            node_ids.append(text)
        from apps.node_mgmt.services.node import NodeService

        found = NodeService.get_authorized_execution_targets_by_ids(node_ids, _node_permission(actor))
        by_id = {str(item["id"]): item for item in found}
        if any(item_id not in by_id for item_id in node_ids):
            return None, "目标不存在或不属于当前组织"
        for item in found:
            organizations = {int(org) for org in item.get("organization_ids") or [] if str(org).isdecimal()}
            if not organizations.intersection(allowed):
                return None, "目标不存在或不属于当前组织"
        target_list = [
            {
                "node_id": by_id[item_id]["id"],
                "name": by_id[item_id]["name"],
                "ip": by_id[item_id]["ip"],
                "os": by_id[item_id].get("operating_system") or "",
                "cloud_region_id": by_id[item_id].get("cloud_region_id"),
            }
            for item_id in node_ids
        ]
    else:
        return None, "目标来源只能是作业管理目标或节点管理目标"
    from apps.job_mgmt.nats_api import _validate_openapi_target_scope

    scope_error = _validate_openapi_target_scope(source, target_list, allowed)
    if scope_error:
        return None, "目标不存在或不属于当前组织"
    return target_list, None


def _library_params(script, choices):
    definitions = [item for item in (script.params or []) if isinstance(item, dict)]
    if not definitions:
        return [], None
    if not isinstance(choices, list) or len(choices) != len(definitions):
        return None, {"result": False, "code": "need_params", "params": [_public_param(item) for item in definitions]}
    by_name = {}
    for choice in choices:
        if not isinstance(choice, dict) or not choice.get("name"):
            return None, {"result": False, "code": "need_params", "params": [_public_param(item) for item in definitions]}
        by_name[choice["name"]] = choice
    params = []
    for definition in definitions:
        name = definition.get("name") or ""
        choice = by_name.get(name)
        if choice is None or type(choice.get("use_default")) is not bool:
            return None, {"result": False, "code": "need_params", "params": [_public_param(item) for item in definitions]}
        params.append(
            {
                "name": name,
                "value": "" if choice["use_default"] else str(choice.get("value") or ""),
                "is_modified": not choice["use_default"],
            }
        )
    return params, None


def _stamp_actor(execution, actor):
    execution.domain = actor["domain"]
    execution.updated_by_domain = actor["domain"]
    execution.trigger_source = TriggerSource.API
    execution.executor_user = actor["user"][:128]
    execution.created_by = actor["user"][:32]
    execution.updated_by = actor["user"][:32]
    execution.save(
        update_fields=[
            "domain",
            "updated_by_domain",
            "trigger_source",
            "executor_user",
            "created_by",
            "updated_by",
            "updated_at",
        ]
    )


def _created(execution):
    return {"result": True, "data": {"task_id": execution.id}}


def list_scripts(actor, body):
    name = str(body.get("name") or "").strip()
    try:
        page = int(body.get("page") or 1)
    except (TypeError, ValueError):
        page = 1
    if page < 1:
        page = 1
    queryset = _script_queryset(actor["team"], actor)
    if name:
        queryset = queryset.filter(name__icontains=name)
    total = queryset.count()
    rows = list(queryset.order_by("-updated_at", "-id")[(page - 1) * MAX_PAGE_SIZE : page * MAX_PAGE_SIZE])
    return {
        "result": True,
        "data": {
            "count": total,
            "items": [
                {
                    "id": row.id,
                    "name": row.name,
                    "script_type": row.script_type,
                    "timeout": row.timeout,
                    "params": [_public_param(item) for item in ParamCrypto.mask_encrypted_defaults(list(row.params or [])) if isinstance(item, dict)],
                }
                for row in rows
            ],
        },
    }


def list_playbook_scripts(actor, body):
    name = str(body.get("name") or "").strip()
    path = str(body.get("path") or "").replace("\\", "/").strip().lstrip("/")[:256]
    try:
        page = int(body.get("page") or 1)
    except (TypeError, ValueError):
        page = 1
    if page < 1:
        page = 1
    queryset = _playbook_queryset(actor["team"], actor)
    if name:
        queryset = queryset.filter(name__icontains=name)
    matched = []
    for playbook in queryset.order_by("-updated_at", "-id"):
        paths = _script_paths(playbook.file_list)
        if path:
            paths = [item for item in paths if path in item]
        if path and not paths:
            continue
        params = []
        for item in playbook.params or []:
            public = _playbook_public_param(item)
            if public is not None:
                params.append(public)
        matched.append(
            {
                "id": playbook.id,
                "name": playbook.name,
                "version": playbook.version,
                "paths": paths,
                "params": params,
            }
        )
    start = (page - 1) * MAX_PAGE_SIZE
    return {
        "result": True,
        "data": {
            "count": len(matched),
            "items": matched[start : start + MAX_PAGE_SIZE],
        },
    }


def describe_script(actor, body):
    script_id = _positive_ids([body.get("script_id")])
    if not script_id:
        return {"result": False, "message": "脚本不存在或不属于当前组织"}
    script = _script_queryset(actor["team"], actor).filter(id=script_id[0]).first()
    if script is None:
        return {"result": False, "message": "脚本不存在或不属于当前组织"}
    if "target_source" in body or "target_ids" in body:
        _, error = _resolve_targets(actor, body.get("target_source"), body.get("target_ids"), operate=False)
        if error:
            return {
                "result": False,
                "error": "invalid_target_reference",
                "message": error,
                "suggestion": (
                    "从用户指定来源的目标查询结果中找到原目标，将该记录的 source 和 id 用于 target_source 和 target_ids，再重试。" "如果缺少查询结果，可查询同一来源。找不到原目标时停止，不要向用户索要内部 ID。"
                ),
            }
    masked = ParamCrypto.mask_encrypted_defaults(list(script.params or []))
    return {
        "result": True,
        "data": {
            "id": script.id,
            "name": script.name,
            "script_type": script.script_type,
            "timeout": script.timeout,
            "params": [_public_param(item) for item in masked if isinstance(item, dict)],
        },
    }


def _ip_value(text):
    try:
        return ip_address(text)
    except ValueError:
        return None


def _exact_target_hits(actor, source, keyword, node_type):
    from apps.node_mgmt.nats.node import _authorized_node_queryset

    node_source = source == "node_mgmt"
    if node_source:
        queryset = _authorized_node_queryset(actor)
        if node_type:
            queryset = queryset.filter(node_type=node_type)
        fields = ("operating_system", "node_type")
        primary_key = keyword
    else:
        queryset = _manual_target_queryset(actor)
        fields = ("os_type",)
        primary_key = int(keyword) if keyword.isdecimal() and 0 < int(keyword) <= 2**63 - 1 else None

    identity = Q(name=keyword)
    if primary_key is not None:
        identity |= Q(pk=primary_key)
    address = _ip_value(keyword)
    predicate = identity
    if address is not None:
        predicate |= Q(ip=str(address))
    legacy_ipv6 = node_source and address is not None and address.version == 6
    if legacy_ipv6:
        predicate |= Q(ip__contains=":")
    rows = queryset.filter(predicate).order_by("id").values_list("id", "name", "ip", *fields)
    if legacy_ipv6:
        # 节点管理中的历史 IPv6 以文本保存，按地址值比较。
        rows = islice(
            (row for row in rows.iterator() if row[0] == primary_key or row[1] == keyword or _ip_value(row[2]) == address),
            SEARCH_LIMIT,
        )
    else:
        rows = rows[:SEARCH_LIMIT]
    return [
        {"source": source, "id": str(pk), "name": name, "ip": str(ip or ""), "os": os_type or "", **({"node_type": kind[0]} if kind else {})}
        for pk, name, ip, os_type, *kind in rows
    ]


def _report_target_reference_issues(references, resolved, display, ambiguous):
    ids, targets, issues = {}, [], []
    seen_references, seen_targets = set(), set()
    for reference in references:
        target_id = resolved.get(reference)
        if reference in seen_references:
            reason = "duplicate"
        elif reference in ambiguous:
            reason = "ambiguous"
        elif target_id is None:
            reason = "missing_or_unauthorized"
        elif target_id in seen_targets:
            reason = "duplicate"
        else:
            reason = None
        seen_references.add(reference)
        if reason:
            issues.append({"reference": reference, "reason": reason})
        else:
            ids[reference] = target_id
            targets.append(display[target_id])
            seen_targets.add(target_id)
    return {"result": True, "data": {"ids": ids, "targets": targets, "issues": issues}}


def _resolve_target_references(actor, source, references, *, primary_only=False, report_issues=False, node_type=""):
    from apps.node_mgmt.services.node import NodeService

    invalid = {"result": False, "error": "invalid_target_reference", "message": "无法在所选来源中唯一核实全部目标，请从该来源的授权主机清单选择。"}
    if not isinstance(references, list) or not 0 < len(references) <= NodeService.NODE_LIST_PAGE_SIZE_MAX:
        return invalid
    if not all(isinstance(ref, str) and 0 < len(ref) <= 128 for ref in references):
        return invalid
    if not report_issues and len(set(references)) != len(references):
        return invalid
    if node_type != "" and (source != "node_mgmt" or node_type not in JOB_NODE_TYPES):
        return invalid
    if source == "manual":
        queryset = _manual_target_queryset(actor)
        keys = {ref: int(ref) for ref in references if ref.isdecimal() and 0 < int(ref) <= 2**63 - 1}
    elif source == "node_mgmt":
        from apps.node_mgmt.nats.node import _authorized_node_queryset

        queryset = _authorized_node_queryset(actor)
        if node_type:
            queryset = queryset.filter(node_type=node_type)
        keys = {ref: ref for ref in references}
    else:
        return invalid

    existing = {pk: {"name": name, "ip": str(ip)} for pk, name, ip in queryset.filter(pk__in=keys.values()).values_list("pk", "name", "ip")}
    display = {str(pk): target for pk, target in existing.items()}
    resolved = {ref: str(pk) for ref, pk in keys.items() if pk in existing}
    aliases = set(references) - resolved.keys()
    ambiguous = set()
    if aliases and primary_only and not report_issues:
        return invalid
    if aliases and not primary_only:
        by_address = {}
        for ref in aliases:
            address = _ip_value(ref)
            if address is not None:
                by_address.setdefault(address, []).append(ref)
        predicate = Q(name__in=aliases)
        if by_address:
            predicate |= Q(ip__in=[str(address) for address in by_address])
            if source == "node_mgmt" and any(address.version == 6 for address in by_address):
                # 历史节点以文本保存 IPv6；不同压缩形式按地址值比较。
                predicate |= Q(ip__contains=":")
        for pk, name, stored_ip in queryset.filter(predicate).order_by().values_list("pk", "name", "ip").iterator():
            hits = [name] if name in aliases else []
            if by_address:
                hits.extend(by_address.get(_ip_value(str(stored_ip)), ()))
            for ref in hits:
                target_id = str(pk)
                if ref in resolved and resolved[ref] != target_id:
                    if not report_issues:
                        return invalid
                    ambiguous.add(ref)
                else:
                    resolved[ref] = target_id
                    display[target_id] = {"name": name, "ip": str(stored_ip)}
    if report_issues:
        return _report_target_reference_issues(references, resolved, display, ambiguous)
    if len(resolved) != len(references) or len(set(resolved.values())) != len(references):
        return invalid
    return {"result": True, "data": {"ids": resolved, "targets": [display[resolved[ref]] for ref in references]}}


def search_targets(actor, body):
    if "exact_refs" in body:
        report_issues = body.get("report_issues") is True
        return _resolve_target_references(
            actor,
            body.get("source"),
            body["exact_refs"],
            primary_only=body.get("primary_only", False),
            report_issues=report_issues,
            node_type=body.get("node_type", "") if report_issues else "",
        )
    keyword = str(body.get("keyword") or "").strip()
    if not keyword:
        return {"result": False, "code": "need_keyword", "message": "需要目标名称或 IP"}
    source = body.get("source")
    if source not in (None, "manual", "node_mgmt"):
        return {"result": False, "message": "目标来源无效"}
    if body.get("exact_keyword") is True:
        if len(keyword) > 128:
            return {"result": False, "message": "目标名称、编号或 IP 长度不能超过 128 个字符。"}
        node_type = body.get("node_type", "")
        if node_type and (node_type not in JOB_NODE_TYPES or source == "manual"):
            return {"result": False, "message": "节点类型仅适用于节点管理目标，支持主机节点和容器节点。"}
        sources = [source] if source is not None else (["node_mgmt"] if node_type else ["manual", "node_mgmt"])
        hits = []
        for matched_source in sources:
            try:
                hits.extend(_exact_target_hits(actor, matched_source, keyword, node_type))
            except Exception as exc:
                logger.warning(
                    "event=opspilot_job_target_search_failed failed_stage=exact_search error_type=%s source=%s",
                    type(exc).__name__,
                    matched_source,
                )
                label = "节点管理目标" if matched_source == "node_mgmt" else "作业管理目标"
                return {"result": False, "message": f"无法核实{label}，请稍后重试。"}
    elif source == "manual":
        hits = _manual_hits(actor["team"], keyword, actor)
    elif source == "node_mgmt":
        hits = _search_nodes(actor, keyword)
    else:
        hits = _manual_hits(actor["team"], keyword, actor) + _search_nodes(actor, keyword)
    hits = hits[:SEARCH_LIMIT]
    return {
        "result": True,
        "data": {
            "count": len(hits),
            "hits": hits,
            "ask_source": len(hits) == 0,
        },
    }


def list_targets(actor, body):
    source = body.get("source")
    cursor = str(body.get("cursor") or "").strip()
    os_type = str(body.get("os_type") or "").strip().lower()
    if os_type and os_type not in OS_LABEL:
        return {"result": False, "message": "目标操作系统仅支持 Linux 和 Windows"}
    node_type = body.get("node_type", "")
    if node_type and (node_type not in JOB_NODE_TYPES or source != "node_mgmt"):
        return {"result": False, "message": "节点类型仅适用于节点管理目标，支持主机节点和容器节点。"}
    if source == "manual":
        cursor_id = None
        if cursor:
            if not cursor.isdecimal() or int(cursor) < 1:
                return {"result": False, "message": "cursor 必须为大于 0 的整数"}
            cursor_id = int(cursor)
        queryset = _manual_target_queryset(actor)
        if os_type:
            queryset = queryset.filter(os_type=os_type)
        if cursor_id is not None:
            queryset = queryset.filter(id__lt=cursor_id)
        rows = list(queryset.order_by("-id").values("id", "name", "ip", "os_type")[: MAX_PAGE_SIZE + 1])
        has_more = len(rows) > MAX_PAGE_SIZE
        rows = rows[:MAX_PAGE_SIZE]
        return {
            "result": True,
            "data": {
                "items": [
                    {
                        "source": "manual",
                        "id": str(row["id"]),
                        "name": row["name"],
                        "ip": str(row["ip"]),
                        "os": row.get("os_type") or "",
                    }
                    for row in rows
                ],
                "next_cursor": str(rows[-1]["id"]) if has_more else None,
                "has_more": has_more,
            },
        }
    if source == "node_mgmt":
        return _list_nodes(actor, cursor, os_type, node_type)
    return {"result": False, "code": "need_source", "message": "先选择作业管理目标或节点管理目标"}


def _os_mismatch_message(script_type, target_list):
    expected = SCRIPT_OS.get(script_type)
    if not expected:
        return None
    rejected = []
    for item in target_list:
        actual = str(item.get("os") or "").strip().lower()
        if actual == expected:
            continue
        name = item.get("name") or item.get("ip") or ""
        if actual in OS_LABEL:
            rejected.append(f"{name} 是 {OS_LABEL[actual]}，只能执行 {OS_SCRIPT_TYPES[actual]}")
        else:
            rejected.append(f"{name} 的操作系统未知")
    if not rejected:
        return None
    return f"脚本类型 {script_type} 只能在 {OS_LABEL[expected]} 上执行，" f"该系统可执行 {OS_SCRIPT_TYPES[expected]}。不匹配：{'；'.join(rejected)}。没有提交作业。"


def _approved_execution_key(actor, confirmation_key):
    identity = json.dumps([actor["user"], actor["domain"], actor["team"], confirmation_key], ensure_ascii=False, separators=(",", ":"))
    return "opspilot:approved-custom:" + hashlib.sha256(identity.encode()).hexdigest()


def _find_approved_execution(request_id):
    return JobExecution.objects.filter(client_request_id=request_id).first() if request_id else None


def _approved_execution_result(execution, data, team, actor_scope):
    pk_field = "node_id" if data["target_source"] == "node_mgmt" else "target_id"
    if not (
        execution.job_type == JobType.SCRIPT
        and execution.script_id is None
        and execution.team == team
        and execution.credential_actor == actor_scope
        and execution.target_source == data["target_source"]
        and execution.script_type == data["script_type"]
        and execution.script_content == data["script_content"]
        and execution.timeout == data["timeout"]
        and [item.get(pk_field) for item in execution.target_list] == [item.get(pk_field) for item in data["target_list"]]
    ):
        return {"result": False, "code": "approval_payload_mismatch", "message": "该确认对应的脚本或目标范围不一致。"}
    return {
        "result": True,
        "data": {"task_id": execution.id, "job_name": execution.name, "idempotent_replay": True},
    }


def execute_script(actor, body):
    mode = body.get("mode")
    confirmation_key = body.get("approved_submit_key")
    recovery = body.get("recover_only", False)
    if (
        type(recovery) is not bool
        or (recovery and confirmation_key is None)
        or (
            "approved_submit_key" in body
            and (mode != "custom" or not isinstance(confirmation_key, str) or not _APPROVED_SUBMIT_KEY.fullmatch(confirmation_key))
        )
    ):
        return {"result": False, "message": "作业确认提交键无效。"}
    request_id = _approved_execution_key(actor, confirmation_key) if confirmation_key is not None else None
    source = body.get("target_source")
    target_list, error = _resolve_targets(actor, source, body.get("target_ids"))
    if error:
        return {"result": False, "message": error}
    confirmed = body.get("danger_confirmed") is True
    team = [actor["team"]]
    actor_scope = credential_actor(actor["user"], actor["domain"], actor["team"])
    if mode == "library":
        script_id = _positive_ids([body.get("script_id")])
        if not script_id:
            return {"result": False, "message": "脚本不存在或不属于当前组织"}
        try:
            script = ExecutionService.fetch_authorized_script(script_id[0], {actor["team"]}, **_permission_scope(actor))
        except ExecutionAuthorizationError:
            return {"result": False, "message": "脚本不存在或不属于当前组织"}
        mismatch = _os_mismatch_message(script.script_type, target_list)
        if mismatch:
            return {"result": False, "message": mismatch}
        gate = _danger_gate(DangerousChecker.check_command(script.content, team), confirmed)
        if gate:
            return gate
        params, param_error = _library_params(script, body.get("params"))
        if param_error:
            return param_error
        data = {
            "name": str(body.get("name") or script.name)[:256],
            "script_id": script.id,
            "target_source": source,
            "target_list": target_list,
            "params": params,
        }
        timeout_explicit = False
    elif mode == "custom":
        script_type = body.get("script_type")
        script_content = body.get("script_content")
        if script_type not in ALLOWED_SCRIPT_TYPES or not isinstance(script_content, str) or not script_content.strip():
            return {"result": False, "message": "自定义脚本只接受 shell、python、powershell、bat，并且要有正文"}
        try:
            timeout = int(body.get("timeout") or CUSTOM_TIMEOUT_SECONDS)
        except (TypeError, ValueError):
            timeout = CUSTOM_TIMEOUT_SECONDS
        if timeout <= 0:
            timeout = CUSTOM_TIMEOUT_SECONDS
        data = {
            "name": str(body.get("name") or "自定义脚本")[:256],
            "script_type": script_type,
            "script_content": script_content,
            "target_source": source,
            "target_list": target_list,
            "params": [],
            "timeout": timeout,
        }
        timeout_explicit = True
        if (existing := _find_approved_execution(request_id)) is not None:
            return _approved_execution_result(existing, data, team, actor_scope)
        if recovery:
            return {"result": False, "code": "approval_job_not_found", "message": "未查到这次确认对应的作业。"}
        mismatch = _os_mismatch_message(script_type, target_list)
        if mismatch:
            return {"result": False, "message": mismatch}
        gate = _danger_gate(DangerousChecker.check_command(script_content, team), confirmed)
        if gate:
            return gate
    else:
        return {"result": False, "message": "不支持的执行方式"}
    try:
        execution = ExecutionService.create_quick_execution(
            data=data,
            team=team,
            authorized_team_ids={actor["team"]},
            username=actor["user"][:32],
            credential_actor=actor_scope,
            timeout_explicit=timeout_explicit,
            client_request_id=request_id,
            **_permission_scope(actor),
        )
    except ExecutionAlreadySubmitted as exc:
        return _approved_execution_result(exc.execution, data, team, actor_scope)
    except ExecutionAuthorizationError as exc:
        return {"result": False, "message": exc.message}
    except serializers.ValidationError:
        return {"result": False, "message": "参数不符合脚本定义"}
    except ExecutionDispatchError:
        logger.warning("event=opspilot_job_dispatch_failed failed_stage=execute mode=%s", mode)
        if (existing := _find_approved_execution(request_id)) is not None:
            return _approved_execution_result(existing, data, team, actor_scope)
        return {"result": False, "code": "dispatch_failed", "message": "作业调度失败"}
    _stamp_actor(execution, actor)
    return _created(execution)


def _safe_filename(filename: str) -> str:
    return os.path.basename(str(filename or "").replace("\\", "/")).strip() or "file"


def _job_object_size(file_key: str):
    """确认对象已经在 NATS 对象存储里。失败时不返回正文。"""

    async def _info():
        service = JetStreamService()
        await service.connect()
        try:
            info = await service.object_store.get_info(file_key)
            return int(info.size or 0)
        finally:
            await service.close()

    try:
        return async_to_sync(_info)()
    except Exception as exc:
        logger.warning(
            "event=opspilot_job_file_stat_failed failed_stage=distribute error_type=%s",
            type(exc).__name__,
        )
        return None


def _register_uploaded_file(actor, filename: str, file_key: str) -> DistributionFile:
    if not is_job_file_key(file_key):
        raise ExecutionAuthorizationError("文件不在作业通道上")
    size = _job_object_size(file_key)
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise ExecutionAuthorizationError("文件写入作业平台失败")
    if size > _max_upload_bytes():
        raise ExecutionAuthorizationError("文件超过作业平台上传上限")
    return DistributionFile.objects.create(
        original_name=_safe_filename(filename)[:255],
        file_key=file_key,
        expire_at=timezone.now() + timedelta(days=7),
        team=actor["team"],
    )


def _store_distribution_file(actor, filename: str, data: bytes) -> DistributionFile:
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise ExecutionAuthorizationError("文件内容为空")
    if len(data) > _max_upload_bytes():
        raise ExecutionAuthorizationError("文件超过作业平台上传上限")
    safe_name = _safe_filename(filename)
    ext = ""
    if "." in safe_name:
        ext = "." + safe_name.rsplit(".", 1)[-1]
    from nanoid import generate

    now = datetime.now()
    file_key = f"job-files/{now.year}/{now.month:02d}/{now.day:02d}/{generate(size=21)}{ext}"
    async_to_sync(upload_file_to_s3)(ContentFile(bytes(data), name=safe_name), file_key)
    return DistributionFile.objects.create(
        original_name=safe_name[:255],
        file_key=file_key,
        expire_at=timezone.now() + timedelta(days=7),
        team=actor["team"],
    )


def _distribution_entries(files):
    if not isinstance(files, list) or not files:
        return None
    entries = []
    for item in files:
        if isinstance(item, (tuple, list)) and len(item) == 2 and isinstance(item[1], (bytes, bytearray)):
            entries.append({"name": item[0], "data": bytes(item[1])})
            continue
        if not isinstance(item, dict):
            return None
        name = item.get("name")
        if item.get("file_key"):
            entries.append({"name": name, "file_key": item.get("file_key")})
        elif "size" in item and "data" not in item:
            entries.append({"name": name, "size": item.get("size")})
        else:
            return None
    return entries


def distribute_files(actor, body, files):
    """确认分发后才登记作业平台文件。字节由调用方先写入 NATS 对象存储，消息里只带文件键。"""

    prepare = body.get("prepare") is True
    entries = _distribution_entries(files)
    if entries is None:
        return {"result": False, "code": "need_file", "message": "没有要分发的文件"}
    target_path = str(body.get("target_path") or "").strip()
    if not target_path:
        return {"result": False, "code": "need_path", "message": "还没有目标路径"}
    strategy = body.get("overwrite_strategy")
    if strategy not in {"overwrite", "skip"}:
        return {"result": False, "code": "need_overwrite", "message": "还没有覆盖策略"}
    target_list, error = _resolve_targets(actor, body.get("target_source"), body.get("target_ids"))
    if error:
        return {"result": False, "message": error}
    gate = _danger_gate(DangerousChecker.check_path(target_path, [actor["team"]]), body.get("danger_confirmed") is True)
    if gate:
        return gate
    if prepare:
        for entry in entries:
            size = entry.get("size")
            if type(size) is not int or size <= 0:
                return {"result": False, "code": "need_file", "message": "文件内容为空"}
            if size > _max_upload_bytes():
                return {"result": False, "message": "文件超过作业平台上传上限"}
            if not _safe_filename(entry.get("name")):
                return {"result": False, "code": "need_file", "message": "没有要分发的文件"}
        return {"result": True, "code": "ready"}
    stored = []
    try:
        for entry in entries:
            if entry.get("data") is not None:
                stored.append(_store_distribution_file(actor, entry["name"], entry["data"]))
            elif entry.get("file_key"):
                stored.append(_register_uploaded_file(actor, entry["name"], entry["file_key"]))
            else:
                return {"result": False, "code": "need_file", "message": "没有要分发的文件"}
        names = [item.original_name for item in stored]
        execution = ExecutionService.create_file_distribution(
            data={
                "name": str(body.get("name") or (names[0] if len(names) == 1 else names[0]))[:256],
                "file_ids": [item.id for item in stored],
                "target_source": body.get("target_source"),
                "target_list": target_list,
                "target_path": target_path,
                "overwrite_strategy": strategy,
                "timeout": CUSTOM_TIMEOUT_SECONDS,
            },
            team=[actor["team"]],
            authorized_team_ids={actor["team"]},
            username=actor["user"][:32],
            credential_actor=credential_actor(actor["user"], actor["domain"], actor["team"]),
            **_permission_scope(actor),
        )
    except ExecutionAuthorizationError as exc:
        return {"result": False, "message": exc.message}
    except ExecutionDispatchError:
        logger.warning("event=opspilot_job_dispatch_failed failed_stage=distribute")
        return {"result": False, "code": "dispatch_failed", "message": "作业调度失败"}
    except Exception as exc:
        logger.warning(
            "event=opspilot_job_upload_failed failed_stage=distribute error_type=%s",
            type(exc).__name__,
        )
        return {"result": False, "message": "文件写入作业平台失败"}
    _stamp_actor(execution, actor)
    return _created(execution)


def query_execution(actor, body):
    task_id = _positive_ids([body.get("task_id")])
    if not task_id:
        return {"result": False, "message": "作业不存在或不属于当前组织"}
    execution = JobExecution.objects.filter(id=task_id[0]).first()
    if execution is None or not is_team_authorized(execution.team, {actor["team"]}):
        return {"result": False, "message": "作业不存在或不属于当前组织"}
    if not actor_instance_allowed(actor, "job_execution", execution, operate=False):
        return {"result": False, "message": "作业不存在或不属于当前组织"}
    raw_results = execution.execution_results or []
    if execution.target_source == "manual":
        denied_ids = []
        target_ids = [item.get("target_id") for item in execution.target_list or [] if isinstance(item, dict) and item.get("target_id")]
        for target in Target.objects.filter(id__in=target_ids):
            if not actor_instance_allowed(actor, "target", target, operate=False):
                denied_ids.append(target.id)
        raw_results = filter_manual_execution_results(raw_results, denied_ids)
    results = []
    for item in raw_results:
        if not isinstance(item, dict):
            continue
        results.append(
            {
                "name": item.get("name") or "",
                "ip": item.get("ip") or "",
                "status": item.get("status") or "",
                "stdout": item.get("stdout") or "",
                "stderr": item.get("stderr") or "",
                "exit_code": item.get("exit_code"),
            }
        )
    return {
        "result": True,
        "data": {
            "task_id": execution.id,
            "status": execution.status,
            "terminal_source": execution.terminal_source or "",
            "created_at": execution.created_at.isoformat(),
            "started_at": execution.started_at.isoformat() if execution.started_at else None,
            "finished_at": execution.finished_at.isoformat() if execution.finished_at else None,
            "job_type": execution.job_type,
            "success_count": execution.success_count,
            "failed_count": execution.failed_count,
            "results": results,
        },
    }


def preview_request(actor, body):
    """只读预检。不创建作业，也不返回脚本正文。"""

    kind = str(body.get("kind") or "script")
    source = body.get("target_source")
    if kind == "distribute":
        target_list, _error = _resolve_targets(actor, source, body.get("target_ids"), operate=False)
        path = str(body.get("target_path") or "").strip()
        check = DangerousChecker.check_path(path, [actor["team"]])
        return {
            "result": True,
            "data": {
                "targets": _preview_targets(source, target_list or []),
                "forbidden": _rule_names(check.forbidden) if check.has_forbidden else [],
                "warnings": _rule_names(check.warnings) if check.has_warning else [],
            },
        }

    visible = _actor_visible_teams(actor)
    target_list, error = _resolve_targets(actor, source, body.get("target_ids"), visible, operate=False)
    if error:
        return {"result": False, "message": error}

    script_info = None
    playbook_info = None
    script_type = str(body.get("script_type") or "")
    content = str(body.get("script_content") or "")
    if kind == "playbook" or body.get("playbook_id"):
        ids = _positive_ids([body.get("playbook_id")])
        playbook = _playbook_queryset(actor["team"], actor).filter(id=ids[0]).first() if ids else None
        if playbook is None:
            return {"result": False, "message": "Playbook 不存在或不属于当前组织"}
        playbook_info = {"id": playbook.id, "name": playbook.name, "version": playbook.version}
    elif body.get("script_id"):
        ids = _positive_ids([body.get("script_id")])
        script = _script_queryset(actor["team"], actor).filter(id=ids[0]).first() if ids else None
        if script is None:
            return {"result": False, "message": "脚本不存在或不属于当前组织"}
        script_info = {
            "id": script.id,
            "name": script.name,
            "script_type": script.script_type,
            "same_name_count": _script_queryset(actor["team"], actor).filter(name=script.name).count(),
        }
        script_type = script.script_type
        content = script.content
    elif not content.strip() or not script_type:
        return {"result": False, "message": "自定义脚本需要 script_type 和 script_content"}

    os_error = None
    forbidden = []
    warnings = []
    if playbook_info is None:
        os_error = _os_mismatch_message(script_type, target_list)
        check = DangerousChecker.check_command(content, [actor["team"]])
        if check.has_forbidden:
            forbidden = _rule_names(check.forbidden)
        elif check.has_warning:
            warnings = _rule_names(check.warnings)

    return {
        "result": True,
        "data": {
            "targets": _preview_targets(source, target_list),
            "script": script_info,
            "playbook": playbook_info,
            "os_error": os_error,
            "forbidden": forbidden,
            "warnings": warnings,
        },
    }


def register_files(actor, body):
    """把已经写入对象存储的文件键登记到作业平台。不创建分发作业。"""

    files = body.get("files")
    if not isinstance(files, list) or not files:
        return {"result": False, "message": "没有要分发的文件"}
    stored = []
    try:
        for item in files:
            if not isinstance(item, dict):
                return {"result": False, "message": "没有要分发的文件"}
            stored.append(_register_uploaded_file(actor, item.get("name"), item.get("file_key")))
    except ExecutionAuthorizationError as exc:
        return {"result": False, "message": exc.message}
    return {"result": True, "data": {"file_keys": [row.file_key for row in stored]}}


def run_opspilot_action(action, token, user_info, body=None):
    """签名通过后才执行。调用方传来的 team、user 会被丢掉。"""

    actor = _verified_actor(action, token, user_info)
    if actor is None:
        return _deny()
    payload = dict(body or {})
    payload.pop("team", None)
    payload.pop("user", None)
    payload.pop("user_info", None)
    payload.pop("executor", None)
    handlers = {
        ACTION_LIST_SCRIPTS: list_scripts,
        ACTION_LIST_PLAYBOOK_SCRIPTS: list_playbook_scripts,
        ACTION_DESCRIBE_SCRIPT: describe_script,
        ACTION_SEARCH_TARGETS: search_targets,
        ACTION_LIST_TARGETS: list_targets,
        ACTION_EXECUTE: execute_script,
        ACTION_LIST_EXECUTIONS: list_executions,
        ACTION_QUERY: query_execution,
        ACTION_PREVIEW: preview_request,
        ACTION_REGISTER_FILES: register_files,
    }
    handler = handlers.get(action)
    if handler is None:
        return {"result": False, "message": "不支持的作业操作"}
    return handler(actor, payload)


def run_opspilot_distribute(token, user_info, body, files):
    actor = _verified_actor(ACTION_DISTRIBUTE, token, user_info)
    if actor is None:
        return _deny()
    payload = dict(body or {})
    payload.pop("team", None)
    payload.pop("user", None)
    payload.pop("user_info", None)
    return distribute_files(actor, payload, files)


# 终态常量供 OpsPilot 轮询使用，避免工具再依赖一组散落字符串。
TERMINAL_STATUSES = set(ExecutionStatus.TERMINAL_STATES)
