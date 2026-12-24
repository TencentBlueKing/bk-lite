"""作业管理统一 OpenAPI 端点。"""

import os

from django.apps import apps
from django.db.models import Q

from apps.core.logger import job_logger as logger
from apps.core.openapi.decorators import openapi_expose
from apps.core.utils.viewset_utils import build_json_membership_query
from apps.job_mgmt.constants import CallbackType
from apps.job_mgmt.models import JobExecution, Playbook, Script
from apps.job_mgmt.nats_api import _run_script_execute, _validate_openapi_target_scope, job_detail_query, job_list, job_status_batch_query
from apps.job_mgmt.openapi_serializers import (
    AsyncAcceptedSerializer,
    AsyncScriptExecuteRequestSerializer,
    ExecutionHistoryRequestSerializer,
    JobDetailRequestSerializer,
    JobStatusRequestSerializer,
    PlaybookExecuteRequestSerializer,
    PlaybookListRequestSerializer,
    ScriptDescribeRequestSerializer,
    ScriptExecuteRequestSerializer,
    ScriptListRequestSerializer,
    ScriptListResponseSerializer,
    TargetListV2RequestSerializer,
    TargetSearchRequestSerializer,
)
from apps.job_mgmt.services.execution_service import ExecutionAuthorizationError, ExecutionDispatchError, ExecutionService
from apps.job_mgmt.services.opspilot_execution_history import list_executions
from apps.job_mgmt.services.opspilot_gateway import _public_param, _script_paths
from apps.job_mgmt.services.param_crypto import ParamCrypto
from apps.job_mgmt.services.target_list_v2 import query_target_list_v2
from apps.job_mgmt.utils.i18n import job_message
from apps.job_mgmt.utils.team_authz import is_team_authorized, normalize_team
from apps.system_mgmt.utils.group_utils import GroupUtils


def _ordered_team_ids(team):
    ordered = []
    for item in team or []:
        try:
            value = int(item)
        except (TypeError, ValueError):
            continue
        if value not in ordered:
            ordered.append(value)
    return ordered


def _require_single_active_team(team):
    """接受已展开的组织列表。活动组织是第一项，作业记在这个组织上。"""
    ordered = _ordered_team_ids(team)
    authorized_team_id = ordered[0] if ordered else None
    if authorized_team_id is None or not GroupUtils.active_queryset(id=authorized_team_id).exists():
        return None, {
            "result": False,
            "message": job_message(None, "error.user_no_active_team", "User is not associated with an active team"),
        }
    return authorized_team_id, None


def _visible_team_ids(team):
    ordered = _ordered_team_ids(team)
    if not ordered:
        return set()
    return set(GroupUtils.active_queryset(id__in=ordered).values_list("id", flat=True))


def _apply_library_script(payload, authorized_team_id):
    """按脚本库 ID 填充执行正文；调用方传入的 script_content/script_type 不生效。"""
    script_id = payload.get("script_id")
    if not script_id:
        return payload, None
    script = Script.objects.filter(id=script_id).first()
    if not script or not is_team_authorized(script.team, {authorized_team_id}):
        return None, {
            "result": False,
            "message": job_message(None, "error.script_not_found", "Script not found: id={id}", id=script_id),
        }
    resolved = dict(payload)
    resolved["script_type"] = script.script_type
    resolved["script_content"] = script.content
    resolved["timeout"] = script.timeout
    if not (resolved.get("name") or "").strip():
        resolved["name"] = script.name
    return resolved, None


@openapi_expose(
    path="job-mgmt/scripts",
    method="POST",
    schema=ScriptListRequestSerializer,
    response_schema=ScriptListResponseSerializer,
    inject="team_list",
    permission="script_library-View",
    permission_app="job",
    summary="分页查询当前授权组织的脚本库作业（不含脚本内容；组织口径：API 令牌绑定组织精确匹配，不级联子组织）",
)
def openapi_script_list(name="", page=1, page_size=20, *, team=None):
    """供第三方（如 ITSM 下拉）选择可执行脚本；id 为字符串，执行时回传 script_id。"""
    authorized_team_id, error = _require_single_active_team(team)
    if error:
        return error

    result = job_list({"team": [authorized_team_id], "name": name, "page": page, "page_size": page_size})
    if not result.get("result"):
        return result
    scripts = (result.get("data") or {}).get("scripts") or {}
    items = []
    for item in scripts.get("items") or []:
        items.append(
            {
                "id": str(item.get("id") or ""),
                "name": item.get("name") or "",
                "description": item.get("description") or "",
                "script_type": item.get("script_type") or "",
                "timeout": item.get("timeout") or 60,
                "is_built_in": bool(item.get("is_built_in")),
                "params": [
                    _public_param(param) for param in ParamCrypto.mask_encrypted_defaults(list(item.get("params") or [])) if isinstance(param, dict)
                ],
            }
        )
    return {"count": scripts.get("count") or 0, "items": items}


@openapi_expose(
    path="job-mgmt/targets-v2",
    method="POST",
    schema=TargetListV2RequestSerializer,
    inject="team_list",
    permission="target-View",
    permission_app="job",
    summary="按调用方授权组织键集分页查询作业目标（最多 100 条）",
)
def openapi_target_list_v2(name="", ip="", os_type="", page_size=20, cursor=None, *, team=None):
    """由统一网关认证、审计并注入不可伪造的精确团队集合。"""
    if os.getenv("JOB_TARGET_LIST_V2_ENABLED", "false").lower() not in {"1", "true", "yes"}:
        return {"result": False, "message": "target list v2 is not enabled"}
    caller_team = set(GroupUtils.active_queryset(id__in=normalize_team(team)).values_list("id", flat=True))
    if not caller_team:
        return {
            "result": False,
            "message": job_message(
                None,
                "error.org_access_no_active_team",
                "No access to this organization: user is not associated with an active team",
            ),
        }
    result = query_target_list_v2(
        {"name": name, "ip": ip, "os_type": os_type, "page_size": page_size, "cursor": cursor},
        caller_team,
    )
    if not result.get("result"):
        return result
    return result.get("data") or {}


@openapi_expose(
    path="job-mgmt/script-execute",
    method="POST",
    schema=ScriptExecuteRequestSerializer,
    inject="team_list_with_user",
    permission="quick_exec-Add",
    permission_app="job",
    summary="提交脚本执行作业（组织口径：API 令牌绑定组织精确匹配，不级联子组织）",
)
def openapi_script_execute(
    name="",
    target_source="",
    target_list=None,
    script_type="",
    script_content="",
    params=None,
    timeout=600,
    script_id=None,
    *,
    team=None,
    user_info=None,
):
    """经统一网关绑定可信组织后复用脚本执行实现。"""
    authorized_team_id, error = _require_single_active_team(team)
    if error:
        return error

    payload, resolve_error = _apply_library_script(
        {
            "name": name,
            "target_source": target_source,
            "target_list": target_list or [],
            "script_type": script_type,
            "script_content": script_content,
            "params": params or [],
            "timeout": timeout,
            "script_id": script_id,
        },
        authorized_team_id,
    )
    if resolve_error:
        return resolve_error

    scope_error = _validate_openapi_target_scope(payload["target_source"], payload["target_list"], _visible_team_ids(team))
    if scope_error:
        id_field = "target_id" if payload["target_source"] == "manual" else "node_id"
        target_ids = [item.get(id_field) for item in payload["target_list"]]
        logger.warning(
            "[openapi_script_execute] scope rejected: user=%s domain=%s team=%s " "target_source=%s target_count=%s target_ids=%s reason=%s",
            (user_info or {}).get("user", ""),
            (user_info or {}).get("domain", ""),
            authorized_team_id,
            payload["target_source"],
            len(target_ids),
            target_ids[:20],
            scope_error,
        )
        return {"result": False, "message": scope_error}

    result = _run_script_execute(
        {
            "name": payload["name"],
            "target_source": payload["target_source"],
            "target_list": payload["target_list"],
            "script_type": payload["script_type"],
            "script_content": payload["script_content"],
            "params": payload["params"] or [],
            "timeout": payload["timeout"],
            "team": [authorized_team_id],
            "callback_type": CallbackType.WEB,
            "callback_url": "",
        },
        trusted_actor=user_info,
    )
    if not result.get("result"):
        return result
    return result.get("data") or {}


@openapi_expose(
    path="job-mgmt/script-execute-async",
    method="POST",
    schema=AsyncScriptExecuteRequestSerializer,
    response_schema=AsyncAcceptedSerializer,
    inject="team_list_with_user",
    permission="quick_exec-Add",
    permission_app="job",
    summary="异步提交脚本执行，完成后经网关回调调用方（组织口径：API 令牌绑定组织精确匹配，不级联子组织）",
)
def openapi_script_execute_async(
    name="",
    target_source="",
    target_list=None,
    script_type="",
    script_content="",
    params=None,
    timeout=600,
    callback_context=None,
    script_id=None,
    *,
    team=None,
    user_info=None,
):
    """经统一网关绑定可信组织后提交脚本，终态按 callback_context 回传。"""
    authorized_team_id, error = _require_single_active_team(team)
    if error:
        return error

    payload, resolve_error = _apply_library_script(
        {
            "name": name,
            "target_source": target_source,
            "target_list": target_list or [],
            "script_type": script_type,
            "script_content": script_content,
            "params": params or [],
            "timeout": timeout,
            "script_id": script_id,
        },
        authorized_team_id,
    )
    if resolve_error:
        return resolve_error

    scope_error = _validate_openapi_target_scope(payload["target_source"], payload["target_list"], _visible_team_ids(team))
    if scope_error:
        id_field = "target_id" if payload["target_source"] == "manual" else "node_id"
        target_ids = [item.get(id_field) for item in payload["target_list"]]
        logger.warning(
            "[openapi_script_execute_async] scope rejected: user=%s domain=%s team=%s " "target_source=%s target_count=%s target_ids=%s reason=%s",
            (user_info or {}).get("user", ""),
            (user_info or {}).get("domain", ""),
            authorized_team_id,
            payload["target_source"],
            len(target_ids),
            target_ids[:20],
            scope_error,
        )
        return {"result": False, "message": scope_error}

    result = _run_script_execute(
        {
            "name": payload["name"],
            "target_source": payload["target_source"],
            "target_list": payload["target_list"],
            "script_type": payload["script_type"],
            "script_content": payload["script_content"],
            "params": payload["params"] or [],
            "timeout": payload["timeout"],
            "team": [authorized_team_id],
            "callback_type": CallbackType.WEB,
            "callback_url": "",
            "async_callback_context": callback_context,
        },
        trusted_actor=user_info,
    )
    if not result.get("result"):
        return result
    data = result.get("data") or {}
    if data.get("accepted") is True:
        return {"accepted": True, "execution_id": str(data.get("execution_id") or "")}
    return {"accepted": True, "execution_id": str(data.get("task_id") or "")}


@openapi_expose(
    path="job-mgmt/job-status",
    method="POST",
    schema=JobStatusRequestSerializer,
    inject="team_list",
    permission="job_record-View",
    permission_app="job",
    summary="批量查询作业状态（跨组织任务按不存在返回；组织口径：API 令牌绑定组织精确匹配，不级联子组织）",
)
def openapi_job_status(task_ids, *, team=None):
    """经统一网关绑定可信组织后查询作业状态，非本组织任务伪装为不存在。"""
    authorized_team_id, error = _require_single_active_team(team)
    if error:
        return error

    result = job_status_batch_query({"task_ids": task_ids})
    if not result.get("result"):
        return result

    owned_ids = {
        execution.id for execution in JobExecution.objects.filter(id__in=task_ids) if is_team_authorized(execution.team, {authorized_team_id})
    }
    items = []
    for item in result.get("data") or []:
        task_id = item.get("task_id")
        if task_id not in owned_ids:
            items.append({"task_id": task_id, "status": "not_found"})
        else:
            items.append(item)
    return items


@openapi_expose(
    path="job-mgmt/job-detail",
    method="GET",
    schema=JobDetailRequestSerializer,
    inject="team_list",
    permission="job_record-View",
    permission_app="job",
    summary="查询作业执行详情（跨组织与不存在统一按不存在返回；组织口径：API 令牌绑定组织精确匹配，不级联子组织）",
)
def openapi_job_detail(task_id, *, team=None):
    """经统一网关绑定可信组织后查询作业详情，跨组织与不存在不区分。"""
    authorized_team_id, error = _require_single_active_team(team)
    if error:
        return error

    result = job_detail_query({"task_id": task_id, "team": [authorized_team_id]})
    if not result.get("result"):
        return {"result": False, "message": job_message(None, "error.task_not_found", "Task not found")}
    return result.get("data") or {}


def _script_queryset(team_id):
    queryset = Script.objects.all()
    return queryset.filter(build_json_membership_query(queryset, "team", [team_id]))


def _playbook_queryset(team_id):
    queryset = Playbook.objects.all()
    return queryset.filter(build_json_membership_query(queryset, "team", [team_id]))


@openapi_expose(
    path="job-mgmt/script",
    method="POST",
    schema=ScriptDescribeRequestSerializer,
    inject="team_list",
    permission="script_library-View",
    permission_app="job",
    summary="查询一个脚本的参数定义，不返回脚本正文",
)
def openapi_script_describe(script_id, *, team=None):
    authorized_team_id, error = _require_single_active_team(team)
    if error:
        return error
    script = _script_queryset(authorized_team_id).filter(id=script_id).first()
    if script is None:
        return {"result": False, "message": "脚本不存在或不属于当前组织"}
    masked = ParamCrypto.mask_encrypted_defaults(list(script.params or []))
    return {
        "id": str(script.id),
        "name": script.name,
        "script_type": script.script_type,
        "timeout": script.timeout,
        "params": [_public_param(item) for item in masked if isinstance(item, dict)],
    }


def _manual_hits(visible, keyword, os_type, page_size, cursor):
    query = {"page_size": page_size, "cursor": int(cursor) if str(cursor).isdigit() else None, "os_type": os_type}
    if keyword:
        query["name"] = keyword
    result = query_target_list_v2(query, visible)
    items = []
    if result.get("result"):
        for item in (result.get("data") or {}).get("items") or []:
            items.append(
                {
                    "source": "manual",
                    "id": str(item["target_id"]),
                    "name": item["name"],
                    "ip": item["ip"],
                    "os": item.get("os_type") or "",
                }
            )
    if keyword:
        ip_query = {"page_size": page_size, "ip": keyword, "os_type": os_type}
        ip_result = query_target_list_v2(ip_query, visible)
        seen = {item["id"] for item in items}
        if ip_result.get("result"):
            for item in (ip_result.get("data") or {}).get("items") or []:
                if str(item["target_id"]) not in seen:
                    items.append(
                        {
                            "source": "manual",
                            "id": str(item["target_id"]),
                            "name": item["name"],
                            "ip": item["ip"],
                            "os": item.get("os_type") or "",
                        }
                    )
    return items


def _node_hits(visible, keyword, os_type, page_size, cursor):
    if not apps.is_installed("apps.node_mgmt"):
        return []
    from apps.node_mgmt.models import Node

    queryset = Node.objects.filter(nodeorganization__organization__in=visible).distinct()
    if keyword:
        queryset = queryset.filter(Q(name__icontains=keyword) | Q(ip__icontains=keyword))
    if os_type:
        queryset = queryset.filter(operating_system=os_type)
    if str(cursor).isdigit():
        queryset = queryset.filter(id__gt=int(cursor))
    rows = list(queryset.order_by("id").values("id", "name", "ip", "operating_system")[:page_size])
    return [
        {
            "source": "node_mgmt",
            "id": str(row["id"]),
            "name": row["name"],
            "ip": row["ip"],
            "os": row.get("operating_system") or "",
        }
        for row in rows
    ]


@openapi_expose(
    path="job-mgmt/target-search",
    method="POST",
    schema=TargetSearchRequestSerializer,
    inject="team_list",
    permission="target-View",
    permission_app="job",
    summary="按名称或 IP 搜索当前可见组织的作业目标和节点目标",
)
def openapi_target_search(keyword="", source="", os_type="", page_size=20, cursor="", *, team=None):
    authorized_team_id, error = _require_single_active_team(team)
    if error:
        return error
    visible = _visible_team_ids(team)
    hits = []
    if source in ("", "manual"):
        hits.extend(_manual_hits(visible, keyword, os_type, page_size, cursor))
    if source in ("", "node_mgmt"):
        hits.extend(_node_hits(visible, keyword, os_type, page_size, cursor))
    return {"count": len(hits), "hits": hits[:page_size]}


@openapi_expose(
    path="job-mgmt/targets",
    method="POST",
    schema=TargetSearchRequestSerializer,
    inject="team_list",
    permission="target-View",
    permission_app="job",
    summary="分页列出当前可见组织的目标",
)
def openapi_target_list(keyword="", source="", os_type="", page_size=20, cursor="", *, team=None):
    if source not in ("manual", "node_mgmt"):
        return {"result": False, "message": "先选择作业管理目标或节点管理目标"}
    return openapi_target_search(keyword=keyword, source=source, os_type=os_type, page_size=page_size, cursor=cursor, team=team)


@openapi_expose(
    path="job-mgmt/playbooks",
    method="POST",
    schema=PlaybookListRequestSerializer,
    inject="team_list",
    permission="playbook_library-View",
    permission_app="job",
    summary="列出当前组织的 Playbook，不返回文件内容",
)
def openapi_playbook_list(name="", path="", page=1, page_size=20, *, team=None):
    authorized_team_id, error = _require_single_active_team(team)
    if error:
        return error
    queryset = _playbook_queryset(authorized_team_id)
    if name:
        queryset = queryset.filter(name__icontains=name)
    matched = []
    wanted = str(path or "").replace("\\", "/").strip().lstrip("/")
    for playbook in queryset.order_by("-updated_at", "-id"):
        paths = _script_paths(playbook.file_list)
        if wanted:
            paths = [item for item in paths if wanted in item]
        if wanted and not paths:
            continue
        masked = ParamCrypto.mask_encrypted_defaults(list(playbook.params or []))
        matched.append(
            {
                "id": playbook.id,
                "name": playbook.name,
                "version": playbook.version,
                "path": paths[0] if paths else "",
                "paths": paths,
                "params": [_public_param(item) for item in masked if isinstance(item, dict)],
            }
        )
    page = max(int(page or 1), 1)
    page_size = min(max(int(page_size or 20), 1), 100)
    start = (page - 1) * page_size
    return {"count": len(matched), "items": matched[start : start + page_size]}


@openapi_expose(
    path="job-mgmt/playbook-execute",
    method="POST",
    schema=PlaybookExecuteRequestSerializer,
    inject="team_list_with_user",
    permission="quick_exec-Add",
    permission_app="job",
    summary="提交 Playbook 执行。不传版本时使用当前版本",
)
def openapi_playbook_execute(
    name="",
    target_source="manual",
    target_list=None,
    playbook_id=None,
    script_id=None,
    script_content="",
    playbook_version="",
    params=None,
    timeout=600,
    *,
    team=None,
    user_info=None,
):
    authorized_team_id, error = _require_single_active_team(team)
    if error:
        return error
    if script_id or script_content or not playbook_id:
        return {"result": False, "message": "script_id、playbook_id、script_content 只能有一个"}
    if target_source != "manual":
        return {"result": False, "message": "Playbook 执行仅支持目标管理主机"}
    scope_error = _validate_openapi_target_scope(target_source, target_list or [], _visible_team_ids(team))
    if scope_error:
        return {"result": False, "message": scope_error}
    playbook = _playbook_queryset(authorized_team_id).filter(id=playbook_id).first()
    if playbook is None:
        return {"result": False, "message": "Playbook 不存在或不属于当前组织"}
    actor = user_info if isinstance(user_info, dict) else {}
    submitted = []
    for item in params or []:
        if isinstance(item, dict):
            submitted.append({**item, "is_modified": item.get("is_modified", True)})
    try:
        execution = ExecutionService.create_quick_execution(
            data={
                "name": (name or playbook.name)[:256],
                "target_source": target_source,
                "target_list": target_list or [],
                "team": [authorized_team_id],
                "timeout": timeout,
                "params": submitted,
                "playbook_id": playbook_id,
                "playbook_version": playbook_version or "",
            },
            team=[authorized_team_id],
            authorized_team_ids=_visible_team_ids(team),
            username=actor.get("user") or "api",
            timeout_explicit=True,
        )
    except (ExecutionAuthorizationError, ExecutionDispatchError) as exc:
        return {"result": False, "message": exc.message}
    return {"task_id": execution.id}


@openapi_expose(
    path="job-mgmt/executions",
    method="POST",
    schema=ExecutionHistoryRequestSerializer,
    inject="team_list_with_user",
    permission="job_record-View",
    permission_app="job",
    summary="列出活动组织里当前用户能看到的作业历史，默认最近 7 天，不带脚本输出",
)
def openapi_execution_history(script_id=None, scheduled_task_id=None, days=7, limit=20, cursor=None, *, team=None, user_info=None):
    authorized_team_id, error = _require_single_active_team(team)
    if error:
        return error
    actor = user_info if isinstance(user_info, dict) else {}
    body = {"days": days, "limit": limit}
    if script_id:
        body["script_id"] = script_id
    if scheduled_task_id:
        body["scheduled_task_id"] = scheduled_task_id
    if cursor:
        body["cursor"] = cursor
    result = list_executions(
        {"team": authorized_team_id, "user": actor.get("user") or "", "domain": actor.get("domain") or ""},
        body,
    )
    if not result.get("result"):
        return result
    return result.get("data") or {}
