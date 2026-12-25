"""Job Management NATS API - 用于数据权限规则"""

import hashlib
import json
import os
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

import nats_client
from apps.core.logger import job_logger as logger
from apps.core.openapi.decorators import openapi_expose
from apps.core.utils.ssrf_validator import SSRFError, SSRFValidator
from apps.core.utils.team_utils import group_tree_allows_team
from apps.core.utils.time_util import parse_rfc3339_range_utc
from apps.core.utils.viewset_utils import build_json_membership_query
from apps.job_mgmt.constants import CallbackType, ExecutionStatus, JobType, TriggerSource
from apps.job_mgmt.models import DistributionFile, JobExecution, Playbook, Script, Target
from apps.job_mgmt.openapi_responses import TaskAcceptedResponseSerializer
from apps.job_mgmt.openapi_serializers import FileDistributeRequestSerializer
from apps.job_mgmt.services.ansible_callback_service import handle_ansible_task_callback
from apps.job_mgmt.services.celery_dispatch import dispatch_celery_task
from apps.job_mgmt.services.dangerous_checker import DangerousChecker
from apps.job_mgmt.services.execution_cancellation_service import (
    ExecutionCancellationAuthorizationError,
    ExecutionCancellationError,
    request_execution_cancel,
)
from apps.job_mgmt.services.execution_service import ExecutionAuthorizationError, ExecutionDispatchError, ExecutionService
from apps.job_mgmt.services.instance_permission import (
    actor_instance_allowed,
    denied_manual_target_ids,
    filter_actor_queryset,
    filter_manual_execution_results,
    is_automation_team_scoped_actor,
    job_instance_allowed,
    load_actor_user,
)
from apps.job_mgmt.services.nats_module_service import get_module_data, get_module_list
from apps.job_mgmt.services.param_crypto import ParamCrypto
from apps.job_mgmt.services.script_normalize import normalize_script_line_endings
from apps.job_mgmt.services.script_params_service import ScriptParamsService
from apps.job_mgmt.services.target_vault import credential_actor, uses_vault_targets
from apps.job_mgmt.tasks import distribute_files_task, execute_script_task
from apps.job_mgmt.utils.i18n import job_message
from apps.job_mgmt.utils.team_authz import is_team_authorized, normalize_team
from apps.node_mgmt.models import Node
from apps.system_mgmt.nats.common import _verify_token
from apps.system_mgmt.utils.group_utils import GroupUtils


def _validate_callback_config(callback_type: str, callback_url: str, callback_subject: str, tag: str):
    """校验回调配置，返回错误信息字符串；通过则返回 None。

    - callback_type 必须为 web/nats/both
    - web 通道（web/both）：对 callback_url 做 SSRF 校验（宽松模式，仅阻断云元数据）
    - nats 通道（nats/both）：callback_subject 必填
    """
    if callback_type not in (CallbackType.WEB, CallbackType.NATS, CallbackType.BOTH):
        return f"callback_type 必须为 web/nats/both，收到: {callback_type}"

    if CallbackType.use_web(callback_type) and callback_url:
        try:
            SSRFValidator.validate_callback(callback_url)
        except SSRFError as e:
            logger.warning(f"[{tag}] callback_url SSRF 校验失败: url={callback_url}, error={e}")
            return f"Invalid callback_url: {e}"

    if CallbackType.use_nats(callback_type) and not callback_subject:
        return "callback_type 含 nats 时 callback_subject 不能为空"

    return None


@nats_client.register
def get_job_mgmt_module_list():
    """获取作业管理模块列表"""
    return get_module_list()


@nats_client.register
def get_job_mgmt_module_data(module, child_module, page, page_size, group_id, *, team=None, query="", ids=""):
    """获取作业管理模块数据"""
    return get_module_data(module, child_module, page, page_size, group_id, team=team, query=query, ids=ids)


@nats_client.register
def job_script_detail(data: dict):
    """返回单个脚本模板的完整详情（content/script_type/params/timeout）。

    供第三方 App（如告警动作）按 id 读取脚本内容以内联执行。
    Args:
        data: {"id": <script_id>}
    Returns:
        {"result": True, "data": {id, name, script_type, content, params, timeout}} 或 {"result": False, "message": "..."}
    """
    script_id = data.get("id")
    authorized_team_ids = normalize_team(data.get("team"))
    if not authorized_team_ids:
        return {"result": False, "message": job_message(None, "error.team_required", "team is required")}
    script = Script.objects.filter(id=script_id).first()
    if not script or not (normalize_team(script.team) & authorized_team_ids):
        return {
            "result": False,
            "message": job_message(None, "error.script_not_found", "Script not found: id={id}", id=script_id),
        }
    return {
        "result": True,
        "data": {
            "id": script.id,
            "name": script.name,
            "script_type": script.script_type,
            "content": script.content,
            "params": script.params,
            "timeout": script.timeout,
        },
    }


_MAX_JOB_LIST_PAGE_SIZE = 100


def _masked_params(params):
    if not isinstance(params, list):
        return []
    return ParamCrypto.mask_encrypted_defaults(params)


def _parse_job_list_page(data: dict):
    try:
        page = int(data.get("page") or 1)
        page_size = int(data.get("page_size") or 20)
    except (TypeError, ValueError):
        return None, job_message(None, "error.page_params_invalid", "Invalid page/page_size")
    if page < 1:
        return None, job_message(None, "error.page_must_positive", "page must be greater than 0")
    if page_size < 1 or page_size > _MAX_JOB_LIST_PAGE_SIZE:
        return None, job_message(None, "error.page_size_range", "page_size must be between 1 and {max}", max=_MAX_JOB_LIST_PAGE_SIZE)
    return (page, page_size), None


def _team_owned_queryset(model, authorized_team_ids):
    queryset = model.objects.all()
    return queryset.filter(build_json_membership_query(queryset, "team", list(authorized_team_ids)))


def _async_callback_replay(callback_key, team):
    """按 callback_token 幂等回放；跨组织命中同一 key 时不得泄露 execution_id。"""
    if not callback_key:
        return None
    existing = JobExecution.objects.filter(async_callback_key=callback_key).first()
    if existing is None:
        return None
    if not is_team_authorized(existing.team, normalize_team(team)):
        return {
            "result": False,
            "message": job_message(None, "error.task_not_found", "Task does not exist"),
        }
    return {"result": True, "data": {"accepted": True, "execution_id": str(existing.id)}}


def _paginate_queryset(queryset, page, page_size):
    total = queryset.count()
    start = (page - 1) * page_size
    return total, list(queryset.order_by("-updated_at", "-id")[start : start + page_size])


def _serialize_script_job(script):
    return {
        "id": script.id,
        "job_type": "script",
        "name": script.name,
        "description": script.description,
        "script_type": script.script_type,
        "params": _masked_params(script.params),
        "timeout": script.timeout,
        "is_built_in": script.is_built_in,
    }


def _serialize_playbook_job(playbook):
    return {
        "id": playbook.id,
        "job_type": "playbook",
        "name": playbook.name,
        "description": playbook.description,
        "version": playbook.version,
        "params": _masked_params(playbook.params),
    }


@nats_client.register
def job_list(data: dict):
    """返回当前团队可执行的作业模板列表（脚本库 + Playbook），含参数定义、不含脚本/包内容。

    供第三方 App 在执行前获取作业背景信息。
    Args:
        data: {"team": [...], "name": 可选模糊搜索, "page": 默认1, "page_size": 默认20，最大100}
    Returns:
        {"result": True, "data": {"scripts": {"count", "items"}, "playbooks": {"count", "items"}}}
    """
    authorized_team_ids = normalize_team((data or {}).get("team"))
    if not authorized_team_ids:
        return {"result": False, "message": job_message(None, "error.team_required", "team is required")}

    page_info, error = _parse_job_list_page(data or {})
    if error:
        return {"result": False, "message": error}
    page, page_size = page_info

    name = (data or {}).get("name") or ""
    scripts = _team_owned_queryset(Script, authorized_team_ids)
    playbooks = _team_owned_queryset(Playbook, authorized_team_ids)
    if name:
        scripts = scripts.filter(name__icontains=name)
        playbooks = playbooks.filter(name__icontains=name)

    script_count, script_rows = _paginate_queryset(scripts, page, page_size)
    playbook_count, playbook_rows = _paginate_queryset(playbooks, page, page_size)
    return {
        "result": True,
        "data": {
            "scripts": {"count": script_count, "items": [_serialize_script_job(item) for item in script_rows]},
            "playbooks": {"count": playbook_count, "items": [_serialize_playbook_job(item) for item in playbook_rows]},
        },
    }


@nats_client.register
def ansible_task_callback(data: dict):
    return handle_ansible_task_callback(data)


# ============================================================
# 开放接口：供第三方 App（如补丁管理）通过 NATS 调用
# ============================================================


@nats_client.register
def job_script_execute(data: dict, **_ignored):
    """脚本执行（NATS 开放接口）。忽略调用方 kwargs，身份固定为 api。"""
    return _run_script_execute(data)


def _reject_if_workflow_execution_terminated(workflow_execution_id: str) -> str | None:
    """双闸门：关联编排执行已终止时拒绝新建作业（workflow 未安装则跳过）。"""
    execution_id = str(workflow_execution_id or "").strip()
    if not execution_id:
        return None
    try:
        from django.apps import apps

        if not apps.is_installed("apps.workflow"):
            return None
        WorkflowExecution = apps.get_model("workflow", "WorkflowExecution")
    except Exception:
        return None
    status = WorkflowExecution.objects.filter(pk=execution_id).values_list("status", flat=True).first()
    if status in {"TERMINATING", "TERMINATED"}:
        return "关联流程执行已终止，拒绝创建作业"
    return None


def openapi_submit_key(operation, team_id, user_info, key):
    if not key:
        return ""
    actor = user_info or {}
    scope = [operation, team_id, actor.get("domain"), actor.get("user"), key]
    return "openapi:" + hashlib.sha256(json.dumps(scope).encode()).hexdigest()


def _script_execute_idempotent_response(idempotency_key: str, team: list, async_fields: dict) -> dict | None:
    """同幂等键已存在时返回回放响应；键无效或不存在返回 None。"""
    if not idempotency_key:
        return None
    existing = JobExecution.objects.filter(client_request_id=idempotency_key).first()
    if existing is None:
        return None
    existing_teams = {int(value) for value in (existing.team or []) if str(value).lstrip("-").isdigit()}
    requested_teams = {int(value) for value in team if str(value).lstrip("-").isdigit()}
    if not requested_teams or not requested_teams <= existing_teams:
        return {"result": False, "message": "幂等键已存在但不属于当前组织"}
    if async_fields:
        return {"result": True, "data": {"accepted": True, "execution_id": str(existing.id), "idempotent_replay": True}}
    return {"result": True, "data": {"task_id": existing.id, "idempotent_replay": True}}


def _prepare_script_async_fields(async_ctx: dict, team: list, actor_name: str, actor_domain: str) -> tuple[dict | None, dict | None]:
    """解析异步回调上下文；成功返回 (async_fields, None)，失败返回 (None, error_response)。"""
    callback_token = async_ctx.get("callback_token") or ""
    callback_url = (async_ctx.get("callback_url") or "").strip()
    if not callback_url or not callback_token:
        return None, {"result": False, "message": "callback_context.callback_url and callback_token are required"}
    cb_err = _validate_callback_config(CallbackType.WEB, callback_url, "", "job_script_execute_async")
    if cb_err:
        return None, {"result": False, "message": cb_err}
    callback_key = hashlib.sha256(callback_token.encode("utf-8")).hexdigest()
    replay = _async_callback_replay(callback_key, team)
    if replay is not None:
        return None, replay
    timeout_seconds = int(async_ctx.get("timeout") or 3600)
    return {
        "async_callback_context": {
            "callback_url": callback_url,
            "callback_token": callback_token,
            "operator": async_ctx.get("operator") or "system",
            "timeout": timeout_seconds,
            "user": actor_name,
            "domain": actor_domain,
            "team_id": (team[0] if team else None),
        },
        "async_callback_deadline_at": timezone.now() + timedelta(seconds=timeout_seconds),
        "async_callback_key": callback_key,
    }, None


def _trusted_vault_actor(actor, team):
    teams = normalize_team(team)
    if len(teams) != 1:
        return {}
    return credential_actor(actor.get("user"), actor.get("domain"), next(iter(teams)))


def _run_script_execute(data: dict, *, trusted_actor=None):
    """
    脚本执行实现。

    Args:
        data: 请求数据，包含：
            - name: 作业名称（必填）
            - target_source: 目标来源 node_mgmt|manual（必填）
            - target_list: 目标列表（必填）
            - script_type: 脚本类型 shell|python|powershell|bat（必填）
            - script_content: 脚本内容（必填）
            - params: 参数列表（可选）
            - timeout: 超时秒数（可选，默认600）
            - team: 团队ID列表（必填）
            - callback_type: 回调通道 web|nats|both（可选，默认 web）
            - callback_url: web 通道回调地址（callback_type 含 web 时使用）
            - callback_subject: nats 通道回调主题，如 bklite.alert_job_result（callback_type 含 nats 时必填）
            - workflow_execution_id: 可选，编排执行 ID；已终止时拒绝创建
        trusted_actor: 仅网关封装传入的可信身份；NATS 入口不得传入。

    Returns:
        {"result": True, "data": {"task_id": <int>}} 或 {"result": False, "message": "..."}
    """

    # 参数校验
    name = data.get("name")
    target_source = data.get("target_source")
    target_list = data.get("target_list")
    script_type = data.get("script_type")
    script_content = data.get("script_content")
    team = data.get("team", [])
    timeout = data.get("timeout", 600)
    params = data.get("params", [])
    callback_type = data.get("callback_type", CallbackType.WEB)
    callback_url = data.get("callback_url")
    callback_subject = data.get("callback_subject")
    async_ctx = data.get("async_callback_context") if isinstance(data.get("async_callback_context"), dict) else None
    actor = trusted_actor if isinstance(trusted_actor, dict) else {}
    actor_name = actor.get("user") or "api"
    actor_domain = actor.get("domain") or "domain.com"

    terminated_message = _reject_if_workflow_execution_terminated(str(data.get("workflow_execution_id") or ""))
    if terminated_message:
        return {"result": False, "message": terminated_message}

    if not name:
        return {"result": False, "message": job_message(None, "error.name_required", "name is required")}
    if target_source not in ("node_mgmt", "manual"):
        return {"result": False, "message": job_message(None, "error.target_source_invalid", "target_source must be node_mgmt or manual")}
    if not target_list:
        return {"result": False, "message": job_message(None, "error.target_list_required", "Target list cannot be empty")}
    if script_type not in ("shell", "python", "powershell", "bat"):
        return {"result": False, "message": job_message(None, "error.script_type_invalid", "script_type must be shell/python/powershell/bat")}
    if not script_content:
        return {"result": False, "message": job_message(None, "error.script_content_required", "script_content is required")}
    if not team:
        return {"result": False, "message": job_message(None, "error.team_required", "team is required")}

    async_fields = {}
    if async_ctx:
        async_fields, async_error = _prepare_script_async_fields(async_ctx, team, actor_name, actor_domain)
        if async_error is not None:
            return async_error
        callback_url = ""
        callback_subject = ""
        callback_type = CallbackType.WEB
    else:
        # 回调配置校验（web 通道 SSRF 校验、nats 通道 subject 必填）
        cb_err = _validate_callback_config(callback_type, callback_url, callback_subject, "job_script_execute")
        if cb_err:
            return {"result": False, "message": cb_err}

    # 高危命令检测
    check_result = DangerousChecker.check_command(script_content, team)
    if not check_result.can_execute:
        forbidden_rules = [r["rule_name"] for r in check_result.forbidden]
        return {
            "result": False,
            "message": job_message(
                None,
                "error.dangerous_command_forbidden",
                "Script contains high-risk commands and cannot be executed: {rules}",
                rules=", ".join(forbidden_rules),
            ),
        }

    # 构建 params 字符串
    params_str = ScriptParamsService.params_to_string(params) if params else ""

    # 入库前规范化换行符（CRLF/CR → LF；bat/powershell 保留原样）。
    # NATS 入口绕过 REST serializer, 必须独立处理; worker 兜底仍保留。
    script_content = normalize_script_line_endings(script_content, script_type)

    idempotency_key = str(data.get("idempotency_key") or "").strip()[:255]
    idempotent_replay = _script_execute_idempotent_response(idempotency_key, team, async_fields)
    if idempotent_replay is not None:
        return idempotent_replay

    scope = _trusted_vault_actor(actor, team)
    if not scope and uses_vault_targets(target_source, target_list):
        return {"result": False, "message": "使用仓库凭据目标需要可信身份和唯一执行组织"}
    # 创建执行记录

    create_kwargs = {
        "name": name,
        "job_type": JobType.SCRIPT,
        "trigger_source": TriggerSource.API,
        "status": ExecutionStatus.PENDING,
        "script_type": script_type,
        "script_content": script_content,
        "params": params_str,
        "timeout": timeout,
        "total_count": len(target_list),
        "target_source": target_source,
        "target_list": target_list,
        "team": team,
        "callback_type": callback_type,
        "callback_url": callback_url,
        "callback_subject": callback_subject,
        "executor_user": actor_name,
        "credential_actor": scope,
        "created_by": actor_name[:32],
        "updated_by": actor_name[:32],
        "domain": actor_domain,
        "updated_by_domain": actor_domain,
        **async_fields,
    }
    if idempotency_key:
        create_kwargs["client_request_id"] = idempotency_key
    try:
        with transaction.atomic():
            execution = JobExecution.objects.create(**create_kwargs)
    except IntegrityError:
        idempotent_replay = _script_execute_idempotent_response(idempotency_key, team, async_fields)
        if idempotent_replay is not None:
            return idempotent_replay
        replay = _async_callback_replay(async_fields.get("async_callback_key"), team)
        if replay is not None:
            return replay
        raise

    # 触发异步执行（Celery Worker）
    if not dispatch_celery_task(execute_script_task, execution):
        return {
            "result": False,
            "message": job_message(None, "error.scheduler_unavailable", "Task scheduling service is temporarily unavailable; try again later"),
        }

    if async_fields:
        return {"result": True, "data": {"accepted": True, "execution_id": str(execution.id)}}
    return {"result": True, "data": {"task_id": execution.id}}


@nats_client.register
def job_file_distribute(data: dict):
    """旧版 NATS 文件分发入口；默认兼容，支持显式退役与即时回滚。"""
    if os.getenv("JOB_FILE_DISTRIBUTE_NATS_ENABLED", "1").strip().lower() not in {"1", "true", "yes", "on"}:
        logger.warning("[job_file_distribute] legacy NATS entry disabled")
        return {
            "result": False,
            "message": job_message(
                None,
                "error.legacy_nats_distribute_disabled",
                "The legacy NATS file-distribution endpoint is disabled; migrate to the OpenAPI gateway",
            ),
        }

    logger.info(
        "[job_file_distribute] legacy NATS call: team=%s, file_count=%s, target_count=%s",
        data.get("team"),
        len(data.get("file_keys") or []),
        len(data.get("target_list") or []),
    )
    return _run_file_distribute(data)


def _run_file_distribute(data: dict, *, trusted_actor=None):
    """
    文件分发（NATS 开放接口）

    Args:
        data: 请求数据，包含：
            - name: 作业名称（必填）
            - file_keys: 已上传文件的 file_key 列表（必填）
            - target_source: 目标来源（必填）
            - target_list: 目标列表（必填）
            - target_path: 目标路径（必填）
            - overwrite_strategy: 覆盖策略（可选，默认overwrite）
            - timeout: 超时秒数（可选，默认600）
            - team: 团队ID列表（必填）
            - callback_type: 回调通道 web|nats|both（可选，默认 web）
            - callback_url: web 通道回调地址（callback_type 含 web 时使用）
            - callback_subject: nats 通道回调主题，如 bklite.alert_job_result（callback_type 含 nats 时必填）
            - idempotency_key: 可选幂等键
            - workflow_execution_id: 可选，编排执行 ID；已终止时拒绝创建

    Returns:
        {"result": True, "data": {"task_id": <int>}} 或 {"result": False, "message": "..."}
    """

    name = data.get("name")
    file_keys = data.get("file_keys", [])
    target_source = data.get("target_source")
    target_list = data.get("target_list")
    target_path = data.get("target_path")
    overwrite_strategy = data.get("overwrite_strategy", "overwrite")
    timeout = data.get("timeout", 600)
    team = data.get("team", [])
    authorized_team_ids = normalize_team(team)
    callback_type = data.get("callback_type", CallbackType.WEB)
    callback_url = data.get("callback_url")
    callback_subject = data.get("callback_subject")
    actor = trusted_actor if isinstance(trusted_actor, dict) else {}
    actor_name = actor.get("user") or "api"
    actor_domain = actor.get("domain") or "domain.com"

    terminated_message = _reject_if_workflow_execution_terminated(str(data.get("workflow_execution_id") or ""))
    if terminated_message:
        return {"result": False, "message": terminated_message}

    if not name:
        return {"result": False, "message": job_message(None, "error.name_required", "name is required")}
    if not file_keys:
        return {"result": False, "message": job_message(None, "error.file_keys_required", "file_keys is required")}
    if target_source not in ("node_mgmt", "manual"):
        return {"result": False, "message": job_message(None, "error.target_source_invalid", "target_source must be node_mgmt or manual")}
    if not target_list:
        return {"result": False, "message": job_message(None, "error.target_list_required", "Target list cannot be empty")}
    if not target_path:
        return {"result": False, "message": job_message(None, "error.target_path_required", "target_path is required")}
    if not authorized_team_ids:
        return {"result": False, "message": job_message(None, "error.team_required_or_invalid", "team is required or has an invalid format")}

    # 回调配置校验（web 通道 SSRF 校验、nats 通道 subject 必填）
    cb_err = _validate_callback_config(callback_type, callback_url, callback_subject, "job_file_distribute")
    if cb_err:
        return {"result": False, "message": cb_err}

    # 高危路径检测
    check_result = DangerousChecker.check_path(target_path, team)
    if not check_result.can_execute:
        forbidden_rules = [r["rule_name"] for r in check_result.forbidden]
        return {
            "result": False,
            "message": job_message(
                None,
                "error.dangerous_path_forbidden",
                "Target path is high-risk and cannot be used for distribution: {rules}",
                rules=", ".join(forbidden_rules),
            ),
        }

    idempotency_key = str(data.get("idempotency_key") or "").strip()[:255]
    idempotent_replay = _script_execute_idempotent_response(idempotency_key, team, {})
    if idempotent_replay is not None:
        return idempotent_replay

    # 文件必须属于本次作业声明的团队，且未过期。将团队范围直接落到 ORM 查询，
    # 对跨团队文件与历史无归属文件统一 fail-closed，避免泄露其存在性。
    distribution_files = list(
        DistributionFile.objects.filter(
            file_key__in=file_keys,
            team__in=authorized_team_ids,
            expire_at__gt=timezone.now(),
        )
    )
    found_keys = {df.file_key for df in distribution_files}
    missing_keys = [k for k in file_keys if k not in found_keys]
    if missing_keys:
        return {
            "result": False,
            "message": job_message(
                None, "error.files_missing_or_expired", "Some files are missing, expired, or inaccessible: {keys}", keys=", ".join(missing_keys)
            ),
        }

    # 构建文件信息
    files_info = [{"name": df.original_name, "file_key": df.file_key} for df in distribution_files]

    scope = _trusted_vault_actor(actor, team)
    if not scope and uses_vault_targets(target_source, target_list):
        return {"result": False, "message": "使用仓库凭据目标需要可信身份和唯一执行组织"}
    create_kwargs = {
        "name": name,
        "job_type": JobType.FILE_DISTRIBUTION,
        "trigger_source": TriggerSource.API,
        "status": ExecutionStatus.PENDING,
        "files": files_info,
        "target_path": target_path,
        "overwrite_strategy": overwrite_strategy,
        "timeout": timeout,
        "total_count": len(target_list),
        "target_source": target_source,
        "target_list": target_list,
        "team": team,
        "callback_type": callback_type,
        "callback_url": callback_url,
        "callback_subject": callback_subject,
        "executor_user": actor_name,
        "credential_actor": scope,
        # 通用 MaintainerInfo 字段历史上限为 32；完整可信身份保存在
        # executor_user + domain，维护人列仅作兼容投影，避免合法长账号落库失败。
        "created_by": actor_name[:32],
        "updated_by": actor_name[:32],
        "domain": actor_domain,
        "updated_by_domain": actor_domain,
    }
    if idempotency_key:
        create_kwargs["client_request_id"] = idempotency_key
    try:
        with transaction.atomic():
            execution = JobExecution.objects.create(**create_kwargs)
    except IntegrityError:
        idempotent_replay = _script_execute_idempotent_response(idempotency_key, team, {})
        if idempotent_replay is not None:
            return idempotent_replay
        raise

    # 触发异步执行（Celery Worker）
    if not dispatch_celery_task(distribute_files_task, execution):
        return {
            "result": False,
            "message": job_message(None, "error.scheduler_unavailable", "Task scheduling service is temporarily unavailable; try again later"),
        }

    return {"result": True, "data": {"task_id": execution.id}}


def _validate_openapi_target_scope(target_source, target_list, authorized_team_ids):
    """校验网关目标均属于可信身份绑定组织。"""
    id_field = "target_id" if target_source == "manual" else "node_id"
    target_ids = [item.get(id_field) for item in target_list]
    if any(not target_id for target_id in target_ids) or len(set(target_ids)) != len(target_ids):
        return f"目标列表必须包含唯一的 {id_field}"

    if target_source == "manual":
        targets = list(Target.objects.filter(id__in=target_ids))
        authorized = len(targets) == len(target_ids) and all(is_team_authorized(item.team, authorized_team_ids) for item in targets)
    else:
        authorized = Node.objects.filter(
            id__in=target_ids,
            nodeorganization__organization__in=authorized_team_ids,
        ).distinct().count() == len(target_ids)
    if not authorized:
        return "部分目标不存在或无权访问该组织的目标"
    return None


def _validate_openapi_distribute_scope(file_keys, target_source, target_list, authorized_team_ids):
    """校验网关文件与目标均属于可信身份绑定组织。"""
    files = list(DistributionFile.objects.filter(file_key__in=file_keys))
    if len({item.file_key for item in files}) != len(set(file_keys)) or any(not is_team_authorized(item.team, authorized_team_ids) for item in files):
        return "部分文件不存在、已过期或无权访问该组织的文件"
    return _validate_openapi_target_scope(target_source, target_list, authorized_team_ids)


def _validate_openapi_source_scope(target_source, source_node_ids, source_target_ids, authorized_team_ids):
    """校验源主机属于可信身份绑定组织。缺失与越权使用同一文案。"""
    if target_source == "manual":
        source_ids = list(source_target_ids or [])
        targets = list(Target.objects.filter(id__in=source_ids))
        authorized = len(targets) == len(set(source_ids)) and all(is_team_authorized(item.team, authorized_team_ids) for item in targets)
    else:
        source_ids = list(source_node_ids or [])
        authorized = Node.objects.filter(
            id__in=source_ids,
            nodeorganization__organization__in=authorized_team_ids,
        ).distinct().count() == len(set(source_ids))
    if not authorized:
        return "部分源目标不存在或无权访问该组织的源目标"
    return None


def _reject_openapi_file_scope(user_info, authorized_team_id, file_keys, target_source, target_list, scope_error):
    id_field = "target_id" if target_source == "manual" else "node_id"
    logger.warning(
        "[openapi_file_distribute] scope rejected: user=%s domain=%s team=%s file_keys=%s target_source=%s target_ids=%s reason=%s",
        (user_info or {}).get("user", ""),
        (user_info or {}).get("domain", ""),
        authorized_team_id,
        file_keys,
        target_source,
        [item.get(id_field) for item in target_list],
        scope_error,
    )
    return {"result": False, "message": scope_error}


def _reject_openapi_source_scope(user_info, authorized_team_id, target_source, target_list, source_ids, scope_error):
    id_field = "target_id" if target_source == "manual" else "node_id"
    logger.warning(
        "[openapi_file_distribute] source scope rejected: user=%s domain=%s team=%s target_source=%s target_count=%s source_count=%s reason=%s",
        (user_info or {}).get("user", ""),
        (user_info or {}).get("domain", ""),
        authorized_team_id,
        target_source,
        len([item.get(id_field) for item in target_list]),
        len(source_ids),
        scope_error,
    )
    return {"result": False, "message": scope_error}


def _dangerous_path_message(target_path, team):
    check_result = DangerousChecker.check_path(target_path, team)
    if check_result.can_execute:
        return None
    forbidden_rules = [rule["rule_name"] for rule in check_result.forbidden]
    return job_message(
        None,
        "error.dangerous_path_forbidden",
        "Target path is high-risk and cannot be used for distribution: {rules}",
        rules=", ".join(forbidden_rules),
    )


def _openapi_execution_actor(user_info):
    actor = user_info if isinstance(user_info, dict) else {}
    actor_name = actor.get("user") or "api"
    return actor, actor_name, actor.get("domain") or "domain.com"


def _run_openapi_source_file_distribute(
    *,
    name,
    target_source,
    target_list,
    target_path,
    overwrite_strategy,
    timeout,
    source_node_ids,
    source_target_ids,
    source_file_path,
    group_by_source,
    authorized_team_id,
    user_info,
    authorized_team_ids=None,
    idempotency_key="",
):
    """从授权范围内的源主机拉取文件，再按网关作业口径落库并派发。"""
    team = [authorized_team_id]
    visible = set(authorized_team_ids or {authorized_team_id})
    path_error = _dangerous_path_message(target_path, team)
    if path_error:
        return {"result": False, "message": path_error}

    actor, actor_name, actor_domain = _openapi_execution_actor(user_info)
    scope = _trusted_vault_actor(actor, team)
    try:
        destinations = ExecutionService._source_destinations(target_source, target_list, visible, scope)
        files = ExecutionService._distribution_files(
            {
                "file_source": "target",
                "source_node_ids": source_node_ids or [],
                "source_target_ids": source_target_ids or [],
                "source_file_path": source_file_path,
                "group_by_source": group_by_source,
            },
            visible,
            destinations,
            scope,
        )
    except ExecutionAuthorizationError as exc:
        return {"result": False, "message": exc.message}

    create_kwargs = dict(
        name=name,
        job_type=JobType.FILE_DISTRIBUTION,
        trigger_source=TriggerSource.API,
        status=ExecutionStatus.PENDING,
        files=files,
        **ExecutionService._source_params(files),
        target_path=target_path,
        overwrite_strategy=overwrite_strategy,
        timeout=timeout,
        total_count=len(destinations),
        target_source=target_source,
        target_list=destinations,
        team=team,
        callback_type=CallbackType.WEB,
        callback_url="",
        executor_user=actor_name,
        credential_actor=scope,
        created_by=actor_name[:32],
        updated_by=actor_name[:32],
        domain=actor_domain,
        updated_by_domain=actor_domain,
    )
    if idempotency_key:
        execution, created = JobExecution.objects.get_or_create(client_request_id=idempotency_key, defaults=create_kwargs)
        if not created:
            return _script_execute_idempotent_response(idempotency_key, team, {})
    else:
        execution = JobExecution.objects.create(**create_kwargs)
    if not dispatch_celery_task(distribute_files_task, execution):
        return {
            "result": False,
            "message": job_message(None, "error.scheduler_unavailable", "Task scheduling service is temporarily unavailable; try again later"),
        }
    return {"result": True, "data": {"task_id": execution.id}}


@openapi_expose(
    path="job-mgmt/file-distribute",
    method="POST",
    schema=FileDistributeRequestSerializer,
    response_schema=TaskAcceptedResponseSerializer,
    inject="team_list_with_user",
    permission="file_dist-Add",
    permission_app="job",
    summary=(
        "提交文件分发作业。已上传文件只传 file_keys；从源主机拉取不要传 file_keys，"
        "节点管理传 source_node_ids，目标管理传 source_target_ids，并传 source_file_path。"
        "target_source=node_mgmt 时 target_list 只填 node_id，manual 时只填 target_id。"
        "字段或来源不匹配返回 SCHEMA_INVALID，目标不在授权组织返回 TEAM_OUT_OF_SCOPE，"
        "源路径或同机单源不合法返回 BUSINESS_REJECTED"
        "（组织口径：API 令牌绑定组织精确匹配，不级联子组织）"
    ),
)
def openapi_file_distribute(
    name,
    target_source,
    target_list,
    target_path,
    file_keys=None,
    overwrite_strategy="overwrite",
    timeout=600,
    source_node_ids=None,
    source_target_ids=None,
    source_file_path="",
    group_by_source=None,
    idempotency_key="",
    *,
    team=None,
    user_info=None,
):
    """经统一网关绑定可信组织后提交文件分发。只传 file_keys 的旧调用保持原路径。"""
    ordered_team_ids = []
    for item in team or []:
        try:
            value = int(item)
        except (TypeError, ValueError):
            continue
        if value not in ordered_team_ids:
            ordered_team_ids.append(value)
    authorized_team_id = ordered_team_ids[0] if ordered_team_ids else None
    authorized_team_ids = set(GroupUtils.active_queryset(id__in=ordered_team_ids).values_list("id", flat=True)) if ordered_team_ids else set()
    if authorized_team_id is None or authorized_team_id not in authorized_team_ids:
        return {"result": False, "message": job_message(None, "error.user_no_active_team", "User is not associated with an active team")}

    submit_key = openapi_submit_key("file", authorized_team_id, user_info, idempotency_key)
    file_keys = list(file_keys or [])
    file_team_ids = {authorized_team_id}
    if source_node_ids or source_target_ids:
        scope_error = _validate_openapi_target_scope(target_source, target_list, authorized_team_ids)
        if scope_error is None:
            scope_error = _validate_openapi_source_scope(target_source, source_node_ids, source_target_ids, authorized_team_ids)
        if scope_error:
            return _reject_openapi_source_scope(
                user_info,
                authorized_team_id,
                target_source,
                target_list,
                list(source_target_ids or source_node_ids or []),
                scope_error,
            )
        result = _run_openapi_source_file_distribute(
            name=name,
            target_source=target_source,
            target_list=target_list,
            target_path=target_path,
            overwrite_strategy=overwrite_strategy,
            timeout=timeout,
            source_node_ids=source_node_ids,
            source_target_ids=source_target_ids,
            source_file_path=source_file_path,
            group_by_source=group_by_source,
            idempotency_key=submit_key,
            authorized_team_id=authorized_team_id,
            authorized_team_ids=authorized_team_ids,
            user_info=user_info,
        )
    else:
        scope_error = _validate_openapi_distribute_scope(file_keys, target_source, target_list, file_team_ids)
        if scope_error is None:
            scope_error = _validate_openapi_target_scope(target_source, target_list, authorized_team_ids)
        if scope_error:
            return _reject_openapi_file_scope(
                user_info,
                authorized_team_id,
                file_keys,
                target_source,
                target_list,
                scope_error,
            )
        actor, _, _ = _openapi_execution_actor(user_info)
        scope = _trusted_vault_actor(actor, [authorized_team_id])
        try:
            target_list = ExecutionService._source_destinations(target_source, target_list, authorized_team_ids, scope)
        except ExecutionAuthorizationError as exc:
            return {"result": False, "message": exc.message}
        result = _run_file_distribute(
            {
                "idempotency_key": submit_key,
                "name": name,
                "file_keys": file_keys,
                "target_source": target_source,
                "target_list": target_list,
                "target_path": target_path,
                "overwrite_strategy": overwrite_strategy,
                "timeout": timeout,
                "team": [authorized_team_id],
                # 新入口暂不接受调用方控制的出站回调；调用方通过查询接口获取结果。
                "callback_type": CallbackType.WEB,
                "callback_url": "",
            },
            trusted_actor=user_info,
        )
    if not result.get("result"):
        return result
    return result.get("data") or {}


@nats_client.register
def job_status_batch_query(data: dict):
    """
    批量查询作业状态（NATS 开放接口）

    Args:
        data: {"task_ids": [1, 2, 3]}

    Returns:
        {"result": True, "data": [{"task_id": 1, "status": "success", ...}, ...]}
    """
    task_ids = data.get("task_ids", [])
    if not task_ids:
        return {"result": False, "message": job_message(None, "error.task_ids_required", "task_ids is required")}

    executions = JobExecution.objects.filter(id__in=task_ids)
    execution_map = {e.id: e for e in executions}

    results = []
    for task_id in task_ids:
        execution = execution_map.get(task_id)
        if execution:
            results.append(
                {
                    "task_id": execution.id,
                    "status": execution.status,
                    "total_count": execution.total_count,
                    "success_count": execution.success_count,
                    "failed_count": execution.failed_count,
                }
            )
        else:
            results.append({"task_id": task_id, "status": "not_found"})

    return {"result": True, "data": results}


def _build_job_detail_payload(execution, *, include_sensitive: bool):
    payload = {
        "task_id": execution.id,
        "name": execution.name,
        "job_type": execution.job_type,
        "status": execution.status,
        "timeout": execution.timeout,
        "started_at": execution.started_at.isoformat() if execution.started_at else None,
        "finished_at": execution.finished_at.isoformat() if execution.finished_at else None,
        "total_count": execution.total_count,
        "success_count": execution.success_count,
        "failed_count": execution.failed_count,
    }
    if not include_sensitive:
        payload.update({"detail_limited": True, "requires_team": True})
        return payload
    payload.update(
        {
            "detail_limited": False,
            "requires_team": False,
            "script_type": execution.script_type,
            "script_content": execution.script_content,
            "target_list": execution.target_list,
            "execution_results": execution.execution_results,
        }
    )
    return payload


@nats_client.register
def job_detail_query(data: dict):
    """
    查询单个作业详情（NATS 开放接口）

    Args:
        data: {"task_id": 123, "team": [1]}。兼容旧调用 {"task_id": 123}，
              但旧调用只返回不含脚本明文/执行结果的安全元数据。

    Returns:
        {"result": True, "data": {...}} 或 {"result": False, "message": "..."}
    """
    task_id = data.get("task_id")
    team = normalize_team(data.get("team", []))
    if not task_id:
        return {"result": False, "message": job_message(None, "error.task_id_required", "task_id is required")}

    try:
        execution = JobExecution.objects.get(id=task_id)
    except JobExecution.DoesNotExist:
        return {"result": False, "message": job_message(None, "error.task_not_found", "Task not found")}

    if not team:
        return {"result": True, "data": _build_job_detail_payload(execution, include_sensitive=False)}

    if not is_team_authorized(execution.team, team):
        return {"result": False, "message": job_message(None, "error.task_query_denied", "You are not allowed to query this task")}

    return {"result": True, "data": _build_job_detail_payload(execution, include_sensitive=True)}


@nats_client.register
def job_task_terminate(data=None, task_id=None, **kwargs):
    if isinstance(data, dict):
        task_id = data.get("task_id", task_id)
        caller_token = data.get("caller_token", kwargs.get("caller_token", ""))
    else:
        caller_token = kwargs.get("caller_token", "")
    if task_id is None:
        task_id = kwargs.get("task_id")
    if isinstance(task_id, str):
        normalized_task_id = task_id.strip()
        if normalized_task_id.isdecimal():
            try:
                task_id = int(normalized_task_id)
            except ValueError:
                task_id = None
    if isinstance(task_id, bool) or not isinstance(task_id, int) or not 1 <= task_id <= 2**63 - 1:
        return {"result": False, "message": job_message(None, "error.task_id_invalid", "task_id must be a positive integer or its string form")}
    if not caller_token:
        return {"result": False, "message": job_message(None, "error.caller_token_required", "caller_token is required")}

    try:
        caller = _verify_token(caller_token)
    except Exception:
        return {"result": False, "message": "Unauthorized: invalid caller_token"}

    caller_team = normalize_team(getattr(caller, "group_list", []))
    if not caller_team:
        logger.warning("[job_task_terminate] 服务端团队归属校验失败: task_id=%s", task_id)
        return {"result": False, "message": job_message(None, "error.cancel_denied", "You are not allowed to cancel this task")}

    try:
        execution, message = request_execution_cancel(task_id, authorized_team_ids=caller_team)
    except JobExecution.DoesNotExist:
        return {"result": False, "message": job_message(None, "error.task_not_found", "Task not found")}
    except ExecutionCancellationAuthorizationError as error:
        logger.warning("[job_task_terminate] 锁内团队归属校验失败: task_id=%s", task_id)
        return {"result": False, "message": str(error)}
    except ExecutionCancellationError as error:
        return {"result": False, "message": str(error)}
    return {
        "result": True,
        "data": {"task_id": execution.id, "status": execution.status, "message": message},
    }


@nats_client.register
def job_target_list(data: dict):
    """
    查询目标列表（NATS 开放接口）

    供第三方 App 获取可用目标，用于构建 target_list 参数。

    Args:
        data: 请求数据，包含：
            - name: 按名称模糊搜索（可选）
            - ip: 按IP模糊搜索（可选）
            - os_type: 按系统类型过滤 linux|windows（可选）
            - page: 页码（可选，默认1）
            - page_size: 每页数量（可选，默认20，传 -1 返回全部）

    Returns:
        {"result": True, "data": {"count": N, "items": [...]}}
    """
    name = data.get("name")
    ip = data.get("ip")
    os_type = data.get("os_type")
    page = data.get("page", 1)
    page_size = data.get("page_size", 20)

    queryset = Target.objects.all()

    if name:
        queryset = queryset.filter(name__icontains=name)
    if ip:
        queryset = queryset.filter(ip__icontains=ip)
    if os_type:
        queryset = queryset.filter(os_type=os_type)

    total_count = queryset.count()

    if page_size == -1:
        targets = queryset.order_by("-id")
    else:
        start = (page - 1) * page_size
        end = start + page_size
        targets = queryset.order_by("-id")[start:end]

    items = []
    for t in targets:
        items.append(
            {
                "target_id": t.id,
                "name": t.name,
                "ip": str(t.ip),
                "os_type": t.os_type,
                "cloud_region_id": t.cloud_region_id,
            }
        )

    return {"result": True, "data": {"count": total_count, "items": items}}


def _job_usage_team_ids(user_info):
    user_info = user_info or {}
    team = user_info.get("team")
    if team in (None, ""):
        return None
    try:
        current_team = int(team)
    except (TypeError, ValueError):
        return None
    if not group_tree_allows_team(user_info.get("group_tree"), current_team):
        return None
    if user_info.get("include_children"):
        return GroupUtils.get_group_with_descendants(current_team)
    return [current_team]


def _empty_job_usage():
    return {
        "result": True,
        "data": {
            "job_count": 0,
            "template_count": 0,
            "execution_count": 0,
            "success_count": 0,
            "execution_success_rate": 0,
        },
        "message": "",
    }


@nats_client.register
def get_job_usage_statistics(user_info=None, time=None, **kwargs):
    """作业数、模板数，以及时间窗内成功执行 / 总执行。超管仍按选中组织收窄。"""
    team_ids = _job_usage_team_ids(user_info)
    if team_ids is None:
        return _empty_job_usage()
    try:
        start, end = parse_rfc3339_range_utc(time if time is not None else kwargs.get("time"))
    except ValueError as exc:
        return {"result": False, "data": {}, "message": str(exc)}

    script_qs = _team_owned_queryset(Script, team_ids)
    playbook_qs = _team_owned_queryset(Playbook, team_ids)
    execution_qs = _team_owned_queryset(JobExecution, team_ids).filter(created_at__gte=start, created_at__lt=end)
    if not (user_info or {}).get("is_superuser"):
        actor = {
            "user": str((user_info or {}).get("user") or (user_info or {}).get("username") or "").strip(),
            "domain": str((user_info or {}).get("domain") or "domain.com").strip(),
            "authorized_team_ids": set(team_ids),
        }
        if not actor["user"] or _automation_user_denied(actor) is not None:
            return _empty_job_usage()
        script_qs = _filter_automation_queryset(script_qs, actor, "script", team_ids)
        playbook_qs = _filter_automation_queryset(playbook_qs, actor, "playbook", team_ids)
        execution_qs = _filter_automation_queryset(execution_qs, actor, "job_execution", team_ids)
    execution_count = execution_qs.count()
    success_count = execution_qs.filter(status=ExecutionStatus.SUCCESS).count()
    return {
        "result": True,
        "data": {
            "job_count": script_qs.count(),
            "template_count": playbook_qs.count(),
            "execution_count": execution_count,
            "success_count": success_count,
            "execution_success_rate": round(success_count / execution_count * 100, 1) if execution_count else 0,
        },
        "message": "",
    }


def _automation_actor_context(actor_context):
    if not isinstance(actor_context, dict):
        return None
    authorized_team_ids = normalize_team(actor_context.get("authorized_team_ids"))
    username = str(actor_context.get("username") or "").strip()
    domain = str(actor_context.get("domain") or "domain.com").strip()
    if not authorized_team_ids or not username:
        return None
    return {
        "authorized_team_ids": authorized_team_ids,
        "user": username[:150],
        "domain": domain[:255],
    }


def _automation_permission_actor(actor, team_id):
    return {"user": actor["user"], "domain": actor["domain"], "team": team_id}


def _automation_user_denied(actor):
    if is_automation_team_scoped_actor(actor):
        return None
    if load_actor_user(actor) is None:
        return {"result": False, "message": "无权访问当前组织的作业资源"}
    return None


def _filter_automation_queryset(queryset, actor, permission_key, team_ids):
    if is_automation_team_scoped_actor(actor):
        return queryset
    if load_actor_user(actor) is None:
        return queryset.none()
    visible = queryset.none()
    for team_id in team_ids:
        scoped = queryset.filter(build_json_membership_query(queryset, "team", [team_id]))
        visible = visible | filter_actor_queryset(scoped, _automation_permission_actor(actor, team_id), permission_key)
    return visible


def _automation_manual_targets_allowed(actor, team_ids, target_source, target_list, *, operate):
    if target_source != "manual" or is_automation_team_scoped_actor(actor):
        return True
    target_ids = [item.get("target_id") for item in target_list or [] if isinstance(item, dict) and item.get("target_id")]
    for target in Target.objects.filter(id__in=target_ids):
        if not any(actor_instance_allowed(_automation_permission_actor(actor, team_id), "target", target, operate=operate) for team_id in team_ids):
            return False
    return True


def execute_automation_script_local(data: dict, actor_context: dict):
    """同进程自动化入口：身份与组织来自已鉴权的调用上下文。"""
    actor = _automation_actor_context(actor_context)
    if actor is None:
        return {"result": False, "message": "缺少可信执行上下文"}
    requested_team_ids = normalize_team((data or {}).get("team"))
    if not requested_team_ids or not requested_team_ids <= actor["authorized_team_ids"]:
        return {"result": False, "message": "无权在目标组织执行作业"}
    target_scope_error = _validate_openapi_target_scope(
        (data or {}).get("target_source"),
        (data or {}).get("target_list") or [],
        requested_team_ids,
    )
    if target_scope_error:
        return {"result": False, "message": target_scope_error}
    denied = _automation_user_denied(actor)
    if denied is not None:
        return denied
    if not _automation_manual_targets_allowed(
        actor, requested_team_ids, (data or {}).get("target_source"), (data or {}).get("target_list") or [], operate=True
    ):
        return {"result": False, "message": "无权在目标组织执行作业"}
    return _run_script_execute(data or {}, trusted_actor=actor)


def _positive_template_id(value):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _align_template_params(definitions, submitted) -> list:
    by_name = {}
    for item in submitted or []:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if isinstance(name, str) and name and name not in by_name:
            by_name[name] = item
    ordered = []
    seen = set()
    for definition in definitions or []:
        if not isinstance(definition, dict):
            continue
        name = definition.get("name")
        if not isinstance(name, str) or not name or name in seen:
            continue
        seen.add(name)
        incoming = by_name.get(name)
        if isinstance(incoming, dict) and incoming.get("is_modified") is True:
            value = incoming.get("value", "")
            ordered.append({"name": name, "value": "" if value is None else value, "is_modified": True})
        else:
            ordered.append({"name": name, "value": "", "is_modified": False})
    return ordered


def _validation_error_message(exc: ValidationError) -> str:
    detail = exc.detail
    texts = []
    if isinstance(detail, dict):
        values = detail.values()
    elif isinstance(detail, list):
        values = detail
    else:
        values = [detail]
    for value in values:
        if isinstance(value, (list, tuple)):
            texts.extend(str(item) for item in value)
        else:
            texts.append(str(value))
    message = "; ".join(item for item in texts if item)[:500]
    return message or "作业参数非法"


def execute_automation_template_local(data: dict, actor_context: dict):
    """同进程模板执行：按可信组织加载脚本或 Playbook 的当前内容。"""
    actor = _automation_actor_context(actor_context)
    if actor is None:
        return {"result": False, "message": "缺少可信执行上下文"}
    payload = data or {}
    requested_team_ids = normalize_team(payload.get("team"))
    if not requested_team_ids or not requested_team_ids <= actor["authorized_team_ids"]:
        return {"result": False, "message": "无权在目标组织执行作业"}
    terminated_message = _reject_if_workflow_execution_terminated(str(payload.get("workflow_execution_id") or ""))
    if terminated_message:
        return {"result": False, "message": terminated_message}

    script_id = _positive_template_id(payload.get("script_id"))
    playbook_id = _positive_template_id(payload.get("playbook_id"))
    if bool(script_id) == bool(playbook_id):
        return {"result": False, "message": "script_id 与 playbook_id 不能同时存在" if script_id else "必须指定脚本或 Playbook 模板"}
    if payload.get("script_content"):
        return {"result": False, "message": "临时脚本和作业模板不能同时使用"}
    target_source = payload.get("target_source")
    target_list = payload.get("target_list") or []
    if playbook_id and (target_source == "node_mgmt" or any(isinstance(item, dict) and item.get("node_id") for item in target_list)):
        return {"result": False, "message": "Playbook 执行仅支持 Ansible 驱动的目标管理主机"}
    target_scope_error = _validate_openapi_target_scope(target_source, target_list, requested_team_ids)
    if target_scope_error:
        return {"result": False, "message": target_scope_error}

    template_id = script_id or playbook_id
    if is_automation_team_scoped_actor(actor):
        permission_scope = {}
    else:
        permission_user = load_actor_user(actor)
        if permission_user is None:
            return {"result": False, "message": "无权访问当前组织的作业资源"}
        permission_scope = {
            "permission_user": permission_user,
            "permission_team": next(iter(requested_team_ids)),
            "include_children": False,
        }
    if not _automation_manual_targets_allowed(actor, requested_team_ids, target_source, target_list, operate=True):
        return {"result": False, "message": "无权在目标组织执行作业"}
    try:
        template = (
            ExecutionService.fetch_authorized_script(script_id, requested_team_ids, **permission_scope)
            if script_id
            else ExecutionService.fetch_authorized_playbook(playbook_id, requested_team_ids, **permission_scope)
        )
        try:
            timeout = int(payload.get("timeout") or 600)
        except (TypeError, ValueError):
            return {"result": False, "message": "超时参数非法"}
        execution = ExecutionService.create_quick_execution(
            data={
                "name": str(payload.get("name") or "编排中心-作业模板")[:256],
                "target_source": target_source,
                "target_list": target_list,
                "team": list(requested_team_ids),
                "timeout": max(30, min(timeout, 3600)),
                "params": _align_template_params(getattr(template, "params", None), payload.get("params") or []),
                **({"script_id": script_id} if script_id else {"playbook_id": playbook_id}),
            },
            team=list(requested_team_ids),
            authorized_team_ids=requested_team_ids,
            username=actor["user"],
            timeout_explicit=True,
            credential_actor=_trusted_vault_actor(actor, list(requested_team_ids)),
            **permission_scope,
        )
    except ExecutionAuthorizationError as exc:
        return {"result": False, "message": exc.message}
    except ExecutionDispatchError as exc:
        return {"result": False, "message": exc.message}
    except ValidationError as exc:
        return {"result": False, "message": _validation_error_message(exc)}
    except Exception as exc:
        logger.exception(
            "automation template submit failed: failed_stage=create template_id=%s error_type=%s",
            template_id,
            type(exc).__name__,
        )
        return {"result": False, "message": "作业模板执行失败"}

    logger.info(
        "automation template submitted: kind=%s template_id=%s task_id=%s target_count=%s",
        "script" if script_id else "playbook",
        template_id,
        execution.id,
        len(target_list) if isinstance(target_list, list) else 0,
    )
    return {"result": True, "data": {"task_id": execution.id}}


def execute_automation_file_distribute_local(data: dict, actor_context: dict):
    """同进程文件分发入口：身份与组织来自已鉴权的调用上下文。"""
    actor = _automation_actor_context(actor_context)
    if actor is None:
        return {"result": False, "message": "缺少可信执行上下文"}
    requested_team_ids = normalize_team((data or {}).get("team"))
    if not requested_team_ids or not requested_team_ids <= actor["authorized_team_ids"]:
        return {"result": False, "message": "无权在目标组织执行作业"}
    file_keys = (data or {}).get("file_keys") or []
    if not isinstance(file_keys, list) or not file_keys:
        return {"result": False, "message": job_message(None, "error.file_keys_required", "file_keys is required")}
    scope_error = _validate_openapi_distribute_scope(
        file_keys,
        (data or {}).get("target_source"),
        (data or {}).get("target_list") or [],
        requested_team_ids,
    )
    if scope_error:
        return {"result": False, "message": scope_error}
    denied = _automation_user_denied(actor)
    if denied is not None:
        return denied
    if not _automation_manual_targets_allowed(
        actor, requested_team_ids, (data or {}).get("target_source"), (data or {}).get("target_list") or [], operate=True
    ):
        return {"result": False, "message": "无权在目标组织执行作业"}
    return _run_file_distribute(data or {}, trusted_actor=actor)


def list_automation_targets_local(data: dict, actor_context: dict):
    """同进程自动化目标查询，不把消息体中的 team 当成身份。"""
    actor = _automation_actor_context(actor_context)
    if actor is None:
        return {"result": False, "message": "缺少可信执行上下文"}
    authorized_team_ids = actor["authorized_team_ids"]
    if not authorized_team_ids:
        return {"result": False, "message": job_message(None, "error.team_required", "team is required")}
    target_ids = (data or {}).get("target_ids")
    ips = (data or {}).get("ips")
    if target_ids is not None:
        if not isinstance(target_ids, list) or not target_ids or len(target_ids) > 100:
            return {"result": False, "message": "target_ids 必须是 1 到 100 个目标 ID"}
        try:
            target_ids = [int(value) for value in target_ids]
        except (TypeError, ValueError):
            return {"result": False, "message": "target_ids 包含非法 ID"}
        if len(set(target_ids)) != len(target_ids):
            return {"result": False, "message": "target_ids 不能重复"}
    if ips is not None:
        if not isinstance(ips, list) or not ips or len(ips) > 100:
            return {"result": False, "message": "ips 必须是 1 到 100 个 IP"}
        ips = list(dict.fromkeys(str(value).strip() for value in ips if str(value).strip()))
        if not ips:
            return {"result": False, "message": "ips 不能为空"}

    try:
        page = max(1, int((data or {}).get("page", 1)))
        page_size = min(100, max(1, int((data or {}).get("page_size", 20))))
    except (TypeError, ValueError):
        return {"result": False, "message": "分页参数非法"}
    query = str((data or {}).get("query") or "").strip()[:120]

    denied = _automation_user_denied(actor)
    if denied is not None:
        return denied
    queryset = _filter_automation_queryset(_team_owned_queryset(Target, authorized_team_ids), actor, "target", authorized_team_ids)
    if target_ids is not None:
        queryset = queryset.filter(id__in=target_ids)
    if ips is not None:
        queryset = queryset.filter(ip__in=ips)
    if query:
        queryset = queryset.filter(Q(name__icontains=query) | Q(ip__icontains=query))
    count = queryset.count()
    start = (page - 1) * page_size
    end = start + page_size
    items = [
        {
            "target_id": target.id,
            "name": target.name,
            "ip": str(target.ip),
            "os_type": target.os_type,
            "cloud_region_id": target.cloud_region_id,
        }
        for target in queryset.order_by("-id")[start:end]
    ]
    return {"result": True, "data": {"count": count, "items": items}}


def get_automation_execution_statuses_local(data: dict, actor_context: dict):
    """同进程批量状态查询；越权任务与不存在任务统一返回 not_found。"""
    actor = _automation_actor_context(actor_context)
    if actor is None:
        return {"result": False, "message": "缺少可信执行上下文"}
    task_ids = (data or {}).get("task_ids")
    if not isinstance(task_ids, list) or not 1 <= len(task_ids) <= 100:
        return {"result": False, "message": "task_ids 必须是 1 到 100 个任务 ID"}
    try:
        normalized_task_ids = [int(task_id) for task_id in task_ids]
    except (TypeError, ValueError):
        return {"result": False, "message": "task_ids 包含非法 ID"}
    denied = _automation_user_denied(actor)
    if denied is not None:
        return denied
    executions = _filter_automation_queryset(
        _team_owned_queryset(JobExecution, actor["authorized_team_ids"]),
        actor,
        "job_execution",
        actor["authorized_team_ids"],
    ).filter(id__in=normalized_task_ids)
    execution_map = {execution.id: execution for execution in executions}
    return {
        "result": True,
        "data": [
            (
                {
                    "task_id": execution.id,
                    "status": execution.status,
                    "total_count": execution.total_count,
                    "success_count": execution.success_count,
                    "failed_count": execution.failed_count,
                }
                if (execution := execution_map.get(task_id))
                else {"task_id": task_id, "status": "not_found"}
            )
            for task_id in normalized_task_ids
        ],
    }


def get_automation_execution_detail_local(data: dict, actor_context: dict):
    """同进程执行详情查询；只返回可信上下文有权访问的结果。"""
    actor = _automation_actor_context(actor_context)
    if actor is None:
        return {"result": False, "message": "缺少可信执行上下文"}
    try:
        task_id = int((data or {}).get("task_id"))
    except (TypeError, ValueError):
        return {"result": False, "message": "task_id 必须是任务 ID"}
    denied = _automation_user_denied(actor)
    if denied is not None:
        return denied
    execution = (
        _filter_automation_queryset(
            _team_owned_queryset(JobExecution, actor["authorized_team_ids"]),
            actor,
            "job_execution",
            actor["authorized_team_ids"],
        )
        .filter(id=task_id)
        .first()
    )
    if execution is None:
        return {"result": False, "message": job_message(None, "error.task_not_found_or_denied", "Task not found or access denied")}
    payload = _build_job_detail_payload(execution, include_sensitive=True)
    if is_automation_team_scoped_actor(actor):
        return {"result": True, "data": payload}
    user = load_actor_user(actor)
    team_id = next(iter(actor["authorized_team_ids"]), None)
    if execution.script_id and not job_instance_allowed(user, team_id, "script", execution.script, operate=False):
        payload["script_content"] = ""
    if execution.target_source == "manual":
        visible_targets = []
        target_ids = [item.get("target_id") for item in execution.target_list or [] if isinstance(item, dict) and item.get("target_id")]
        targets = {target.id: target for target in Target.objects.filter(id__in=target_ids)}
        for item in payload.get("target_list") or []:
            target = targets.get(item.get("target_id") if isinstance(item, dict) else None)
            if target is not None and job_instance_allowed(user, team_id, "target", target, operate=False):
                visible_targets.append(item)
        payload["target_list"] = visible_targets
        payload["execution_results"] = filter_manual_execution_results(
            payload.get("execution_results"),
            denied_manual_target_ids(user, team_id, execution.target_list),
        )
    return {"result": True, "data": payload}


def cancel_automation_execution_local(data: dict, actor_context: dict):
    """同进程取消入口：身份与组织来自已鉴权的调用上下文。"""
    actor = _automation_actor_context(actor_context)
    if actor is None:
        return {"result": False, "message": "缺少可信执行上下文"}
    try:
        task_id = int((data or {}).get("task_id"))
    except (TypeError, ValueError):
        return {"result": False, "message": "task_id 必须是任务 ID"}
    denied = _automation_user_denied(actor)
    if denied is not None:
        return denied
    execution = _team_owned_queryset(JobExecution, actor["authorized_team_ids"]).filter(id=task_id).first()
    if execution is None or (
        not is_automation_team_scoped_actor(actor)
        and not any(
            actor_instance_allowed(_automation_permission_actor(actor, team_id), "job_execution", execution, operate=True)
            for team_id in actor["authorized_team_ids"]
        )
    ):
        return {"result": False, "message": job_message(None, "error.task_not_found_or_denied", "Task not found or access denied")}
    try:
        execution, message = request_execution_cancel(
            task_id,
            authorized_team_ids=set(actor["authorized_team_ids"]),
        )
    except JobExecution.DoesNotExist:
        return {"result": False, "message": job_message(None, "error.task_not_found_or_denied", "Task not found or access denied")}
    except ExecutionCancellationAuthorizationError:
        return {"result": False, "message": job_message(None, "error.task_not_found_or_denied", "Task not found or access denied")}
    except ExecutionCancellationError as error:
        return {
            "result": True,
            "data": {
                "task_id": task_id,
                "status": "skipped",
                "message": str(error),
            },
        }
    return {
        "result": True,
        "data": {
            "task_id": execution.id,
            "status": execution.status,
            "message": message,
        },
    }


# 导入即注册。放在文件末尾，避免和本模块的校验函数形成循环导入。
from apps.job_mgmt import nats_opspilot as _job_opspilot_nats  # noqa: E402,F401


@nats_client.register
def job_count_credential_refs(credential_ids):
    """按凭据仓库约定统计直接绑定的目标，不计作业和执行历史。"""
    from django.db.models import Count

    from apps.job_mgmt.constants import CredentialSource

    if not isinstance(credential_ids, list) or len(credential_ids) > 100 or any(not isinstance(key, str) or not key for key in credential_ids):
        return {"result": False, "message": "invalid"}
    counts = dict.fromkeys(credential_ids, 0)
    rows = (
        Target.objects.filter(credential_source=CredentialSource.CREDENTIAL, credential_id__in=counts)
        .values("credential_id")
        .annotate(total=Count("pk"))
    )
    counts.update((row["credential_id"], row["total"]) for row in rows)
    return {"result": True, "data": {"counts": counts}}
