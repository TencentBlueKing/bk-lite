"""作业执行编排服务。

将 ``views/execution.py`` 的 quick_execute / file_distribution / re_execute 中
对象校验、危险检测、参数处理、执行记录创建、任务派发整体下沉到此。
View 仅负责鉴权（解析授权 team）、序列化与响应格式化。

为什么用异常而不是返回元组：

- view 内部多个校验串联，元组分支会导致大量 ``if err: return ...`` 噪音；
- 用 :class:`ExecutionAuthorizationError` / :class:`ExecutionDispatchError` 抛出 +
  视图层一次 ``try / except`` 拦截，按异常自带的状态码返回，逻辑更线性。
"""

import json
from typing import List

from apps.job_mgmt.constants import CredentialSource, ExecutionStatus, JobType, TargetSource, TriggerSource
from apps.job_mgmt.models import DistributionFile, JobExecution, Playbook, Script, Target
from apps.job_mgmt.services.dangerous_checker import DangerousChecker
from apps.job_mgmt.services.instance_permission import job_instance_allowed
from apps.job_mgmt.services.manual_target_secret import manual_secret_ready, manual_unconfigured_message
from apps.job_mgmt.services.script_normalize import normalize_script_line_endings
from apps.job_mgmt.services.script_params_service import ScriptParamsService
from apps.job_mgmt.services.source_distribution_plan import SourceFileError, plan_sources
from apps.job_mgmt.services.target_vault import uses_vault_targets
from apps.job_mgmt.services.template_revision import TemplateRevisionService, execution_playbook_label, resolve_playbook_archive
from apps.job_mgmt.utils.team_authz import is_team_authorized, normalize_team

# 快速执行 / 文件分发的默认超时（秒），与序列化器 / 历史行为保持一致
DEFAULT_TIMEOUT = 600
DEFAULT_OVERWRITE_STRATEGY = "overwrite"


class _NodeFileSource:
    """把节点管理节点收成 plan_sources 需要的源主机形状。"""

    def __init__(self, node):
        self.id = str(node.pk)
        self.name = node.name or ""
        self.ip = node.ip or ""
        self.cloud_region_id = node.cloud_region_id
        raw = str(node.operating_system or "").lower()
        self.os_type = "windows" if raw.startswith("win") else "linux"


class ExecutionAuthorizationError(Exception):
    """业务校验失败的可控异常（view 层映射为 4xx 响应）。

    Args:
        message: 对前端返回的中文文案。
        status_code: 对应的 HTTP 状态码（400 / 403）。
    """

    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class ExecutionDispatchError(Exception):
    """Celery 派发失败（broker 不可用），view 层映射为 503。

    派发失败时执行记录已由 :func:`dispatch_celery_task` 置为 FAILED，
    避免留下 PENDING 孤立记录。
    """

    def __init__(self, message: str = "任务调度服务暂不可用，请稍后重试"):
        super().__init__(message)
        self.message = message
        self.status_code = 503


class ExecutionAlreadySubmitted(Exception):
    """另一个相同键的请求已保存作业，调用入口仍须核对身份和正文。"""

    def __init__(self, execution: JobExecution):
        super().__init__("作业提交键已存在")
        self.execution = execution


class ExecutionService:
    """作业执行业务编排（无状态，纯类方法）。"""

    # ---------------- 目标 / 文件 / 模板对象校验 ---------------- #

    @staticmethod
    def _require_instance_operate(instance, permission_key, permission_user, permission_team, include_children, message):
        if permission_user is None:
            return
        if not job_instance_allowed(
            permission_user,
            permission_team,
            permission_key,
            instance,
            operate=True,
            include_children=include_children,
        ):
            raise ExecutionAuthorizationError(message, status_code=403)

    @staticmethod
    def validate_manual_targets(
        target_list,
        authorized_team_ids,
        *,
        error_label: str = "执行",
        credential_actor=None,
        permission_user=None,
        permission_team=None,
        include_children=False,
    ) -> List[Target]:
        """校验 manual 来源的目标存在且属于授权团队。

        Args:
            target_list: 目标条目列表，每项含 ``target_id`` 字段。
            authorized_team_ids: 当前用户授权团队集合，超管传 ``None``。
            error_label: 错误文案动词，如 "执行" / "分发"。
        """
        target_ids = [t.get("target_id") for t in target_list if t.get("target_id")]
        if not target_ids:
            return []
        targets = list(Target.objects.filter(id__in=target_ids))
        if len(targets) != len(set(target_ids)):
            raise ExecutionAuthorizationError("部分目标不存在", status_code=400)
        if any(not is_team_authorized(t.team, authorized_team_ids) for t in targets):
            raise ExecutionAuthorizationError(f"部分目标不属于当前用户的团队，无权{error_label}", status_code=403)
        for target in targets:
            ExecutionService._require_instance_operate(
                target,
                "target",
                permission_user,
                permission_team,
                include_children,
                f"部分目标不在当前数据权限范围内，无权{error_label}",
            )
        for target in targets:
            if target.credential_source == CredentialSource.CREDENTIAL and (credential_actor or {}).get("current_team") not in normalize_team(
                target.team
            ):
                raise ExecutionAuthorizationError("仓库凭据目标不属于当前执行组织或缺少可信身份", status_code=403)
            if not manual_secret_ready(target):
                raise ExecutionAuthorizationError(manual_unconfigured_message(target.name))
        return targets

    @staticmethod
    def validate_distribution_files(file_ids, authorized_team_ids) -> List[DistributionFile]:
        """校验文件存在且属于授权团队。"""
        distribution_files = list(DistributionFile.objects.filter(id__in=file_ids))
        if len(distribution_files) != len(set(file_ids)):
            raise ExecutionAuthorizationError("部分文件不存在或已过期", status_code=400)
        if any(not is_team_authorized(df.team, authorized_team_ids) for df in distribution_files):
            raise ExecutionAuthorizationError("部分文件不属于当前用户的团队，无权分发", status_code=403)
        return distribution_files

    @staticmethod
    def fetch_authorized_script(script_id, authorized_team_ids, *, permission_user=None, permission_team=None, include_children=False) -> Script:
        """按 ID 加载脚本并校验团队归属与实例 Operate。"""
        script = Script.objects.filter(id=script_id).first()
        if not script or not is_team_authorized(script.team, authorized_team_ids):
            raise ExecutionAuthorizationError("脚本不存在或无权访问", status_code=403)
        ExecutionService._require_instance_operate(script, "script", permission_user, permission_team, include_children, "脚本不存在或无权访问")
        return script

    @staticmethod
    def fetch_authorized_playbook(
        playbook_id, authorized_team_ids, *, permission_user=None, permission_team=None, include_children=False
    ) -> Playbook:
        """按 ID 加载 Playbook 并校验团队归属与实例 Operate。"""
        playbook = Playbook.objects.filter(id=playbook_id).first()
        if not playbook or not is_team_authorized(playbook.team, authorized_team_ids):
            raise ExecutionAuthorizationError("Playbook 不存在或无权访问", status_code=403)
        ExecutionService._require_instance_operate(playbook, "playbook", permission_user, permission_team, include_children, "Playbook 不存在或无权访问")
        return playbook

    # ---------------- 危险命令 / 路径检测 ---------------- #

    @staticmethod
    def check_dangerous_command(script_content: str, team) -> None:
        check_result = DangerousChecker.check_command(script_content, team)
        if not check_result.can_execute:
            forbidden_rules = [r["rule_name"] for r in check_result.forbidden]
            raise ExecutionAuthorizationError(
                f"脚本包含高危命令，禁止执行: {', '.join(forbidden_rules)}",
                status_code=400,
            )

    @staticmethod
    def check_dangerous_path(target_path: str, team) -> None:
        check_result = DangerousChecker.check_path(target_path, team)
        if not check_result.can_execute:
            forbidden_rules = [r["rule_name"] for r in check_result.forbidden]
            raise ExecutionAuthorizationError(
                f"目标路径为高危路径，禁止分发: {', '.join(forbidden_rules)}",
                status_code=400,
            )

    # ---------------- 文件分发：文件信息构建 ---------------- #

    @classmethod
    def _source_destinations(cls, target_source, target_list, teams, actor, permission_user=None, permission_team=None, include_children=False):
        """按实际路由 ID 重建接收快照，不让请求体中的 IP/区域参与同机判定。"""
        manual = target_source == TargetSource.MANUAL
        key = "target_id" if manual else "node_id"
        ids = [str(t.get(key) or "") for t in target_list]
        if not all(ids) or len(set(ids)) != len(ids) or (manual and not all(s.isdecimal() for s in ids)):
            raise ExecutionAuthorizationError(f"接收目标必须包含有效且唯一的 {key}")
        if manual:
            hosts = cls.validate_manual_targets(
                target_list,
                teams,
                error_label="分发",
                credential_actor=actor,
                permission_user=permission_user,
                permission_team=permission_team,
                include_children=include_children,
            )
        else:
            from apps.node_mgmt.models import Node

            hosts = Node.objects.filter(pk__in=ids)
            if teams is not None:
                hosts = hosts.filter(nodeorganization__organization__in=teams).distinct()
        snapshots = {
            str(h.pk): {
                key: h.pk,
                "name": h.name,
                "ip": h.ip,
                "cloud_region_id": h.cloud_region_id,
                "os": h.os_type if manual else h.operating_system,
            }
            for h in hosts
        }
        if not all(pk in snapshots for pk in ids):
            raise ExecutionAuthorizationError("部分接收目标不存在或无权访问", status_code=403)
        return [snapshots[pk] for pk in ids]

    @classmethod
    def _load_source_nodes(cls, ids, teams):
        from apps.node_mgmt.models import Node

        wanted = [str(pk).strip() for pk in dict.fromkeys(ids)]
        wanted = [pk for pk in wanted if pk]
        if not wanted:
            raise ExecutionAuthorizationError("请选择节点管理中的源目标")
        hosts = Node.objects.filter(pk__in=wanted)
        if teams is not None:
            hosts = hosts.filter(nodeorganization__organization__in=teams).distinct()
        by_id = {str(host.pk): host for host in hosts}
        if any(pk not in by_id for pk in wanted):
            raise ExecutionAuthorizationError("部分源目标不存在、不属于当前目标来源或无权访问", status_code=403)
        return [_NodeFileSource(by_id[pk]) for pk in wanted]

    @classmethod
    def _distribution_files(
        cls, data, authorized_team_ids, target_list, credential_actor, permission_user=None, permission_team=None, include_children=False
    ) -> list:
        if data.get("file_source") != "target":
            return cls.build_files_info(cls.validate_distribution_files(data["file_ids"], authorized_team_ids))
        ids = data.get("source_node_ids") or []
        if ids:
            sources = cls._load_source_nodes(ids, authorized_team_ids)
            try:
                markers = plan_sources(sources, data["source_file_path"], target_list, data.get("group_by_source"))
            except SourceFileError as exc:
                raise ExecutionAuthorizationError(str(exc)) from exc
            for marker, source in zip(markers, sources):
                marker["source_node_id"] = source.id
                marker["source_os"] = source.os_type
            return markers
        ids = data.get("source_target_ids") or [data["source_target_id"]]
        source_targets = cls.validate_manual_targets(
            [{"target_id": pk} for pk in ids],
            authorized_team_ids,
            error_label="读取",
            credential_actor=credential_actor,
            permission_user=permission_user,
            permission_team=permission_team,
            include_children=include_children,
        )
        by_id = {target.id: target for target in source_targets}
        try:
            return plan_sources([by_id[pk] for pk in dict.fromkeys(ids)], data["source_file_path"], target_list, data.get("group_by_source"))
        except SourceFileError as exc:
            raise ExecutionAuthorizationError(str(exc)) from exc

    @staticmethod
    def build_files_info(distribution_files) -> list:
        """从 :class:`DistributionFile` 列表生成 JobExecution.files 用的简化结构。"""
        return [{"name": df.original_name, "file_key": df.file_key} for df in distribution_files]

    @staticmethod
    def _source_params(files):
        if not files or files[0].get("source_kind") != "target":
            return {}
        return {"params": json.dumps({"source_target_ids": [f["source_target_id"] for f in files], "group_by_source": files[0]["group_by_source"]})}

    # ---------------- 任务派发 ---------------- #

    @staticmethod
    def _dispatch_or_raise(execution: JobExecution) -> None:
        """按 job_type 派发 Celery 任务；broker 不可用时抛 :class:`ExecutionDispatchError`。

        ``tasks`` / ``celery_dispatch`` 采用惰性导入打破
        ``services.__init__ → execution_service → tasks → services.__init__`` 的循环依赖。
        """
        from apps.job_mgmt.services.celery_dispatch import dispatch_celery_task
        from apps.job_mgmt.tasks import distribute_files_task, execute_playbook_task, execute_script_task

        task_map = {
            JobType.SCRIPT: execute_script_task,
            JobType.PLAYBOOK: execute_playbook_task,
            JobType.FILE_DISTRIBUTION: distribute_files_task,
        }
        task_func = task_map.get(execution.job_type)
        if task_func is None or not dispatch_celery_task(task_func, execution):
            raise ExecutionDispatchError()

    # ---------------- 创建 + 派发：三个入口 ---------------- #

    @classmethod
    def create_quick_execution(
        cls,
        *,
        data,
        team,
        authorized_team_ids,
        username,
        timeout_explicit,
        credential_actor=None,
        client_request_id=None,
        permission_user=None,
        permission_team=None,
        include_children=False,
    ) -> JobExecution:
        """快速执行：校验对象 → 危险检测 → 创建执行记录 → 派发任务。

        Args:
            data: 已校验的 QuickExecuteSerializer.validated_data。
            team: 已鉴权的本次执行归属 team（list）。
            authorized_team_ids: 当前用户授权团队集合（超管为 None）。
            username: 执行人。
            timeout_explicit: 请求体是否显式传了 timeout（决定是否回退脚本默认超时）。
            client_request_id: 交互自定义脚本已确认提交的幂等键，只能由可信入口给出。
        """
        target_source = data["target_source"]
        target_list = data["target_list"]
        if target_source == TargetSource.MANUAL:
            cls.validate_manual_targets(
                target_list,
                authorized_team_ids,
                error_label="执行",
                credential_actor=credential_actor,
                permission_user=permission_user,
                permission_team=permission_team,
                include_children=include_children,
            )

        script = (
            cls.fetch_authorized_script(
                data["script_id"],
                authorized_team_ids,
                permission_user=permission_user,
                permission_team=permission_team,
                include_children=include_children,
            )
            if data.get("script_id")
            else None
        )
        playbook = (
            cls.fetch_authorized_playbook(
                data["playbook_id"],
                authorized_team_ids,
                permission_user=permission_user,
                permission_team=permission_team,
                include_children=include_children,
            )
            if data.get("playbook_id")
            else None
        )
        if client_request_id and (script or playbook):
            raise ExecutionAuthorizationError("作业提交键只用于已确认的自定义脚本")

        name = data["name"]
        timeout = data.get("timeout", DEFAULT_TIMEOUT)
        if script is not None and not timeout_explicit:
            # 未显式传 timeout 时回退到脚本库定义的超时时间
            timeout = script.timeout
        submitted_params = list(data.get("params") or [])
        default_source = script
        # Playbook 未改参数按当前定义回填；加密默认值在作业平台解密，不从流程定义读取。
        if (
            default_source is None
            and playbook is not None
            and submitted_params
            and all(isinstance(item, dict) and isinstance(item.get("is_modified"), bool) for item in submitted_params)
        ):
            default_source = playbook
        resolved_params = ScriptParamsService.resolve_params(submitted_params, script=default_source)

        if playbook is not None:
            # Playbook 模式：params 存为 JSON 字符串，保留完整 key-value 关系。
            # 点名历史版本时不补当前包快照，避免空版本或同日版本号改跑升级后的包。
            requested_label = (data.get("playbook_version") or "").strip()
            if playbook.file and not requested_label:
                TemplateRevisionService.ensure_playbook_history(playbook)
            stored_label = execution_playbook_label(playbook, requested_label)
            if stored_label is None:
                raise ExecutionAuthorizationError("指定的 Playbook 版本不存在", status_code=400)
            if requested_label and resolve_playbook_archive(playbook, stored_label, not_after=data.get("playbook_as_of")) is None:
                raise ExecutionAuthorizationError("执行时的 Playbook 版本快照不存在", status_code=400)
            params = json.dumps(ScriptParamsService.params_to_dict(resolved_params), ensure_ascii=False)
            execution = JobExecution.objects.create(
                name=name,
                job_type=JobType.PLAYBOOK,
                status=ExecutionStatus.PENDING,
                playbook=playbook,
                playbook_version=stored_label,
                params=params,
                timeout=timeout,
                total_count=len(target_list),
                target_source=target_source,
                target_list=target_list,
                team=team,
                executor_user=username,
                credential_actor=credential_actor or {},
                created_by=username,
                updated_by=username,
            )
        else:
            # 脚本模式（脚本库 或 临时输入）
            script_content = script.content if script is not None else data.get("script_content", "")
            script_type = script.script_type if script is not None else data.get("script_type", "")
            cls.check_dangerous_command(script_content, team)
            attrs = dict(
                name=name,
                job_type=JobType.SCRIPT,
                status=ExecutionStatus.PENDING,
                script=script,
                params=ScriptParamsService.params_to_string(resolved_params),
                script_type=script_type,
                script_content=script_content,
                timeout=timeout,
                total_count=len(target_list),
                target_source=target_source,
                target_list=target_list,
                team=team,
                executor_user=username,
                credential_actor=credential_actor or {},
                created_by=username,
                updated_by=username,
            )
            if client_request_id:
                from apps.job_mgmt.services.execution_timeout_service import ExecutionTimeoutService

                attrs["converge_deadline_at"] = ExecutionTimeoutService.pending_deadline()
                execution, created = JobExecution.objects.get_or_create(client_request_id=client_request_id, defaults=attrs)
                if not created:
                    raise ExecutionAlreadySubmitted(execution)
            else:
                execution = JobExecution.objects.create(**attrs)

        cls._dispatch_or_raise(execution)
        return execution

    @classmethod
    def create_file_distribution(
        cls, *, data, team, authorized_team_ids, username, credential_actor=None, permission_user=None, permission_team=None, include_children=False
    ) -> JobExecution:
        """文件分发：校验目标 / 文件 → 危险路径检测 → 创建执行记录 → 派发任务。"""
        target_source = data["target_source"]
        target_list = data["target_list"]
        target_path = data["target_path"]

        if data.get("file_source") == "target":
            target_list = cls._source_destinations(
                target_source,
                target_list,
                authorized_team_ids,
                credential_actor,
                permission_user=permission_user,
                permission_team=permission_team,
                include_children=include_children,
            )
        elif target_source == TargetSource.MANUAL:
            cls.validate_manual_targets(
                target_list,
                authorized_team_ids,
                error_label="分发",
                credential_actor=credential_actor,
                permission_user=permission_user,
                permission_team=permission_team,
                include_children=include_children,
            )
        files = cls._distribution_files(
            data,
            authorized_team_ids,
            target_list,
            credential_actor,
            permission_user=permission_user,
            permission_team=permission_team,
            include_children=include_children,
        )
        cls.check_dangerous_path(target_path, team)

        execution = JobExecution.objects.create(
            name=data["name"],
            job_type=JobType.FILE_DISTRIBUTION,
            status=ExecutionStatus.PENDING,
            files=files,
            **cls._source_params(files),
            target_path=target_path,
            overwrite_strategy=data.get("overwrite_strategy", DEFAULT_OVERWRITE_STRATEGY),
            timeout=data.get("timeout", DEFAULT_TIMEOUT),
            total_count=len(target_list),
            target_source=target_source,
            target_list=target_list,
            team=team,
            executor_user=username,
            credential_actor=credential_actor or {},
            created_by=username,
            updated_by=username,
        )
        cls._dispatch_or_raise(execution)
        return execution

    @classmethod
    def create_re_execution(
        cls,
        *,
        original: JobExecution,
        username: str,
        authorized_team_ids,
        credential_actor=None,
        permission_user=None,
        permission_team=None,
        include_children=False,
    ) -> JobExecution:
        """重新执行：基于原执行记录创建新执行并派发。

        与 quick_execute / file_distribution 一致，执行前校验调用者对原作业 team
        （及引用的 script / playbook）有权限，消除跨团队水平越权重执行（#3403）。
        ``authorized_team_ids`` 为 ``None`` 表示超管，放行一切。
        """
        # 团队归属校验（须在创建/派发前）
        if not is_team_authorized(original.team, authorized_team_ids):
            raise ExecutionAuthorizationError("无权重新执行该作业", status_code=403)
        cls._require_instance_operate(original, "job_execution", permission_user, permission_team, include_children, "无权重新执行该作业")
        if original.script and not is_team_authorized(original.script.team, authorized_team_ids):
            raise ExecutionAuthorizationError("原关联脚本不属于当前用户的团队，无权执行", status_code=403)
        if original.script:
            cls._require_instance_operate(original.script, "script", permission_user, permission_team, include_children, "原关联脚本不在当前数据权限范围内，无权执行")
        if original.playbook and not is_team_authorized(original.playbook.team, authorized_team_ids):
            raise ExecutionAuthorizationError("原关联 Playbook 不属于当前用户的团队，无权执行", status_code=403)
        if original.playbook:
            cls._require_instance_operate(
                original.playbook, "playbook", permission_user, permission_team, include_children, "原关联 Playbook 不在当前数据权限范围内，无权执行"
            )

        target_list = original.target_list or []
        if not target_list:
            raise ExecutionAuthorizationError("原执行目标已不存在", status_code=400)

        if original.target_source == TargetSource.MANUAL:
            manual_ids = [item.get("target_id") for item in target_list if isinstance(item, dict) and item.get("target_id")]
            for target in Target.objects.filter(id__in=manual_ids):
                if not manual_secret_ready(target):
                    raise ExecutionAuthorizationError(manual_unconfigured_message(target.name))
                cls._require_instance_operate(
                    target,
                    "target",
                    permission_user,
                    permission_team,
                    include_children,
                    "部分目标不在当前数据权限范围内，无权执行",
                )

        if uses_vault_targets(original.target_source, target_list):
            cls.validate_manual_targets(
                target_list,
                authorized_team_ids,
                credential_actor=credential_actor,
                permission_user=permission_user,
                permission_team=permission_team,
                include_children=include_children,
            )

        if original.job_type == JobType.FILE_DISTRIBUTION:
            files = original.files or []
            sources = [f for f in files if f.get("source_kind") == "target"]
            if sources:
                target_list = cls._source_destinations(
                    original.target_source,
                    target_list,
                    authorized_team_ids,
                    credential_actor,
                    permission_user=permission_user,
                    permission_team=permission_team,
                    include_children=include_children,
                )
                node_ids = list(dict.fromkeys(f["source_node_id"] for f in sources if f.get("source_node_id")))
                source_payload = {
                    "file_source": "target",
                    "source_file_path": sources[0]["source_file_path"],
                    "group_by_source": sources[0].get("group_by_source"),
                }
                if node_ids:
                    source_payload["source_node_ids"] = node_ids
                else:
                    source_payload["source_target_ids"] = list(dict.fromkeys(f["source_target_id"] for f in sources))
                files = cls._distribution_files(
                    source_payload,
                    authorized_team_ids,
                    target_list,
                    credential_actor,
                    permission_user=permission_user,
                    permission_team=permission_team,
                    include_children=include_children,
                )
            execution = JobExecution.objects.create(
                name=original.name,
                job_type=JobType.FILE_DISTRIBUTION,
                trigger_source=TriggerSource.MANUAL,
                status=ExecutionStatus.PENDING,
                files=files,
                **cls._source_params(files),
                target_path=original.target_path,
                overwrite_strategy=original.overwrite_strategy,
                timeout=original.timeout,
                total_count=len(target_list),
                target_source=original.target_source,
                target_list=target_list,
                team=original.team,
                executor_user=username,
                credential_actor=credential_actor or {},
                created_by=username,
                updated_by=username,
            )
        elif original.job_type == JobType.PLAYBOOK:
            if not original.playbook:
                raise ExecutionAuthorizationError("原关联 Playbook 已不存在", status_code=400)
            recorded_label = (original.playbook_version or "").strip()
            recorded = resolve_playbook_archive(original.playbook, recorded_label, not_after=original.created_at)
            if recorded is None:
                raise ExecutionAuthorizationError("原执行没有 Playbook 版本快照，不能重跑", status_code=400)
            execution = JobExecution.objects.create(
                name=original.name,
                job_type=JobType.PLAYBOOK,
                trigger_source=TriggerSource.MANUAL,
                status=ExecutionStatus.PENDING,
                playbook=original.playbook,
                playbook_version=recorded_label,
                params=original.params,
                timeout=original.timeout,
                total_count=len(target_list),
                target_source=original.target_source,
                target_list=target_list,
                team=original.team,
                executor_user=username,
                credential_actor=credential_actor or {},
                created_by=username,
                updated_by=username,
            )
        else:
            # 脚本执行（Playbook 暂不做高危检测，与原实现一致）
            cls.check_dangerous_command(original.script_content, original.team)
            # re_execute 复制历史 JobExecution.script_content 时规范化,
            # 避免历史脏数据(CRLF)被原样带入新副本;
            # worker 兜底仍保留, 此处为入库前主修复
            script_content = normalize_script_line_endings(original.script_content or "", original.script_type or "")
            execution = JobExecution.objects.create(
                name=original.name,
                job_type=JobType.SCRIPT,
                trigger_source=TriggerSource.MANUAL,
                status=ExecutionStatus.PENDING,
                script=original.script,
                params=original.params,
                script_type=original.script_type,
                script_content=script_content,
                timeout=original.timeout,
                total_count=len(target_list),
                target_source=original.target_source,
                target_list=target_list,
                team=original.team,
                executor_user=username,
                credential_actor=credential_actor or {},
                created_by=username,
                updated_by=username,
            )

        cls._dispatch_or_raise(execution)
        return execution
