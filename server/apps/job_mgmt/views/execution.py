"""作业执行视图"""

from django.http import StreamingHttpResponse
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.core.logger import job_logger as logger
from apps.core.utils.drf_response import drf_error
from apps.core.utils.module_scope import effective_module_privilege
from apps.core.utils.viewset_utils import AuthViewSet
from apps.job_mgmt.constants import ExecutionStatus
from apps.job_mgmt.filters.execution import JobExecutionFilter
from apps.job_mgmt.models import JobExecution, Playbook, Script, Target
from apps.job_mgmt.serializers.execution import (
    FileDistributionSerializer,
    JobExecutionDetailSerializer,
    JobExecutionListSerializer,
    QuickExecuteSerializer,
)
from apps.job_mgmt.services.execution_cancellation_service import (
    ExecutionCancellationAuthorizationError,
    ExecutionCancellationError,
    request_execution_cancel,
)
from apps.job_mgmt.services.execution_service import ExecutionAuthorizationError, ExecutionDispatchError, ExecutionService
from apps.job_mgmt.services.execution_stream_service import (
    JOB_LOG_MAX_AGE_SECONDS,
    JOB_LOG_MAX_BYTES,
    JOB_LOG_STREAM_NAME,
    JOB_LOG_SUBJECTS,
    snapshot_sse_from_results,
    stream_execution_events,
)
from apps.job_mgmt.services.instance_permission import denied_manual_target_ids, filter_manual_execution_results, job_instance_allowed
from apps.job_mgmt.services.target_vault import request_credential_actor
from apps.job_mgmt.utils.team_authz import normalize_authorized_team_ids
from apps.job_mgmt.views.instance_access import authorize_job_instance
from apps.system_mgmt.utils.operation_log_utils import log_operation
from config.drf.renderers import CustomRenderer, EventStreamRenderer
from nats_client.clients import ensure_stream_sync


class JobExecutionViewSet(AuthViewSet):
    """作业执行视图集"""

    queryset = JobExecution.objects.all()
    serializer_class = JobExecutionListSerializer
    filterset_class = JobExecutionFilter
    search_fields = ["name"]
    ORGANIZATION_FIELD = "team"
    permission_key = "job_execution"
    http_method_names = ["get", "post"]  # 只允许查看和创建，不允许修改删除

    def get_serializer_class(self):
        if self.action == "retrieve":
            return JobExecutionDetailSerializer
        elif self.action == "quick_execute":
            return QuickExecuteSerializer
        elif self.action == "file_distribution":
            return FileDistributionSerializer
        return JobExecutionListSerializer

    def _get_authorized_team_ids(self, request):
        """当前用户有权访问的团队 ID 集合；超管返回 None（不做团队归属限制）。

        用于 quick_execute / file_distribution 在按 ID 加载 Script / Playbook /
        Target / DistributionFile 后校验对象归属，防止跨团队越权引用（BL-NEW-002）。
        """
        user = getattr(request, "user", None)
        if getattr(user, "is_superuser", False) or effective_module_privilege(user, "job") == "admin":
            return None
        return normalize_authorized_team_ids(getattr(user, "group_list", []))

    def _resolve_execution_team(self, request, data):
        """确定本次执行归属的 team，并校验用户对其有权限。

        - 请求体显式传 team：必须全部落在用户可管理范围内，否则 PermissionDenied。
        - 未传 team：回退到已校验权限的 current_team。
        禁止信任请求体 team 越权指定他人团队（BL-NEW-002）。
        """
        current_team = self._validate_current_team_permission(request)
        requested_team = data.get("team", [])
        if requested_team:
            self._validate_org_field_permission(request, requested_team)
            return requested_team
        return [current_team]

    def _permission_scope(self, request):
        return {
            "permission_user": getattr(request, "user", None),
            "permission_team": self._parse_current_team_cookie(request),
            "include_children": request.COOKIES.get("include_children", "0") == "1",
        }

    def _deny_related_operate(self, request, instance, permission_key):
        _, denied = authorize_job_instance(self, request, view_only=False, instance=instance, permission_key=permission_key)
        return denied

    def _deny_manual_target_operate(self, request, data):
        if data.get("target_source") != "manual":
            source_ids = []
        else:
            source_ids = [item.get("target_id") for item in data.get("target_list") or [] if item.get("target_id")]
        extra_ids = list(data.get("source_target_ids") or [])
        if data.get("source_target_id"):
            extra_ids.append(data["source_target_id"])
        target_ids = [item_id for item_id in [*source_ids, *extra_ids] if item_id]
        if not target_ids:
            return None
        for target in Target.objects.filter(id__in=target_ids):
            denied = self._deny_related_operate(request, target, "target")
            if denied is not None:
                return denied
        return None

    def _deny_quick_execute_instances(self, request, data):
        if data.get("script_id"):
            script = Script.objects.filter(id=data["script_id"]).first()
            if script is not None:
                denied = self._deny_related_operate(request, script, "script")
                if denied is not None:
                    return denied
        if data.get("playbook_id"):
            playbook = Playbook.objects.filter(id=data["playbook_id"]).first()
            if playbook is not None:
                denied = self._deny_related_operate(request, playbook, "playbook")
                if denied is not None:
                    return denied
        return self._deny_manual_target_operate(request, data)

    @HasPermission("job_record-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def _redact_unauthorized_related_detail(self, request, instance, data):
        """执行详情不得带出当前用户无权查看的脚本、Playbook 或目标。"""
        if not isinstance(data, dict) or data.get("result") is False:
            return data
        user = getattr(request, "user", None)
        current_team = self._parse_current_team_cookie(request)
        include_children = request.COOKIES.get("include_children", "0") == "1"
        if instance.script_id and not job_instance_allowed(
            user, current_team, "script", instance.script, operate=False, include_children=include_children
        ):
            data["script"] = None
            data["script_content"] = ""
            data["params"] = []
        if instance.playbook_id and not job_instance_allowed(
            user, current_team, "playbook", instance.playbook, operate=False, include_children=include_children
        ):
            data["playbook"] = None
        if instance.target_source == "manual":
            related_targets = instance.target_list or data.get("target_list") or []
            data["target_list"] = self._visible_manual_targets(request, related_targets)
            data["execution_results"] = filter_manual_execution_results(
                data.get("execution_results"),
                self._denied_manual_target_ids(request, related_targets),
            )
        return data

    def _manual_target_access(self, request, target_list):
        user = getattr(request, "user", None)
        current_team = self._parse_current_team_cookie(request)
        include_children = request.COOKIES.get("include_children", "0") == "1"
        target_ids = [item.get("target_id") for item in target_list or [] if isinstance(item, dict) and item.get("target_id")]
        targets = {target.id: target for target in Target.objects.filter(id__in=target_ids)}
        visible_targets = []
        for item in target_list or []:
            target_id = item.get("target_id") if isinstance(item, dict) else None
            target = targets.get(target_id)
            if target is None:
                continue
            if job_instance_allowed(user, current_team, "target", target, operate=False, include_children=include_children):
                visible_targets.append(item)
        return visible_targets, denied_manual_target_ids(user, current_team, target_list, include_children=include_children)

    def _visible_manual_targets(self, request, target_list):
        visible_targets, _denied_ids = self._manual_target_access(request, target_list)
        return visible_targets

    def _denied_manual_target_ids(self, request, target_list):
        _visible_targets, denied_ids = self._manual_target_access(request, target_list)
        return denied_ids

    def _visible_execution_results(self, request, execution):
        results = execution.execution_results or []
        if execution.target_source != "manual":
            return results
        return filter_manual_execution_results(results, self._denied_manual_target_ids(request, execution.target_list))

    @HasPermission("job_record-View")
    def retrieve(self, request, *args, **kwargs):
        response = super().retrieve(request, *args, **kwargs)
        if getattr(response, "data", None) is None:
            return response
        instance = self.get_object()
        response.data = self._redact_unauthorized_related_detail(request, instance, response.data)
        return response

    @action(detail=False, methods=["post"])
    @HasPermission("quick_exec-Add")
    def quick_execute(self, request):
        """
        快速执行（统一入口）

        支持三种模式：
        1. 作业模版 - 脚本库：指定 script_id
        2. 作业模版 - Playbook：指定 playbook_id
        3. 临时输入：指定 script_type + script_content
        """
        serializer = QuickExecuteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # BL-NEW-002：禁止信任请求体 team 越权；按服务端授权 team 校验所引用对象。
        authorized_team_ids = self._get_authorized_team_ids(request)
        team = self._resolve_execution_team(request, data)
        username = request.user.username if request.user else ""
        denied = self._deny_quick_execute_instances(request, data)
        if denied is not None:
            return denied

        try:
            execution = ExecutionService.create_quick_execution(
                data=data,
                team=team,
                authorized_team_ids=authorized_team_ids,
                username=username,
                credential_actor=request_credential_actor(request),
                timeout_explicit="timeout" in request.data,
                **self._permission_scope(request),
            )
        except (ExecutionAuthorizationError, ExecutionDispatchError) as e:
            return Response({"error": e.message, "message": e.message}, status=e.status_code)

        playbook_name = execution.playbook.name if execution.playbook_id else execution.name
        log_operation(request, "execute", "job", f"快速执行作业: {playbook_name}")

        return Response(
            JobExecutionDetailSerializer(execution, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=False, methods=["post"])
    @HasPermission("file_dist-Add")
    def file_distribution(self, request):
        """
        文件分发

        使用 JSON 请求体，传入已上传文件的 ID 列表进行分发。

        请求体 (application/json):
        {
            "name": "部署配置文件",
            "file_ids": [1, 2, 3],
            "target_source": "node_mgmt",
            "target_list": [{"node_id": "xxx", "name": "xxx", "ip": "1.2.3.4", "os": "linux"}],
            "target_path": "/etc/nginx/",
            "overwrite_strategy": "overwrite",
            "timeout": 600,
            "team": [1]
        }
        """
        serializer = FileDistributionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # BL-NEW-002：禁止信任请求体 team 越权；按服务端授权 team 校验所引用对象。
        authorized_team_ids = self._get_authorized_team_ids(request)
        team = self._resolve_execution_team(request, data)
        username = request.user.username if request.user else ""
        denied = self._deny_manual_target_operate(request, data)
        if denied is not None:
            return denied

        try:
            execution = ExecutionService.create_file_distribution(
                data=data,
                team=team,
                authorized_team_ids=authorized_team_ids,
                username=username,
                credential_actor=request_credential_actor(request),
                **self._permission_scope(request),
            )
        except (ExecutionAuthorizationError, ExecutionDispatchError) as e:
            return Response({"error": e.message, "message": e.message}, status=e.status_code)

        log_operation(request, "execute", "job", "文件分发")

        return Response(
            JobExecutionDetailSerializer(execution, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["get"])
    @HasPermission("job_record-View")
    def targets(self, request, pk=None):
        """
        获取执行目标明细列表
        """
        execution, denied = authorize_job_instance(self, request, view_only=True)
        if denied is not None:
            return denied
        return Response(self._visible_execution_results(request, execution))

    @action(
        detail=True,
        methods=["get"],
        renderer_classes=[CustomRenderer, EventStreamRenderer],
    )
    @HasPermission("job_record-View")
    def stream(self, request, pk=None):
        """SSE 实时流式输出：非终态走 JetStream 实时回放+tail，终态走结果快照。"""
        execution, denied = authorize_job_instance(self, request, view_only=True)
        if denied is not None:
            return denied
        visible_targets = execution.target_list or []
        if execution.target_source == "manual":
            visible_targets = self._visible_manual_targets(request, visible_targets)
        target_keys = [(t.get("node_id") or str(t.get("target_id", ""))) for t in visible_targets]
        visible_results = self._visible_execution_results(request, execution)

        if execution.status in ExecutionStatus.TERMINAL_STATES:
            logger.info(
                "[stream] SSE 连接(终态快照): execution_id=%s status=%s targets=%s",
                execution.id,
                execution.status,
                target_keys,
            )
            generator = snapshot_sse_from_results(visible_results)
        else:
            logger.info(
                "[stream] SSE 连接(实时): execution_id=%s status=%s targets=%s",
                execution.id,
                execution.status,
                target_keys,
            )
            try:
                ensure_stream_sync(JOB_LOG_STREAM_NAME, JOB_LOG_SUBJECTS, JOB_LOG_MAX_AGE_SECONDS, JOB_LOG_MAX_BYTES)
            except Exception as e:
                logger.warning(f"[stream] JetStream 流声明失败(降级继续): execution_id={execution.id}, error={e}")
            generator = stream_execution_events(execution.id, target_keys)

        response = StreamingHttpResponse(generator, content_type="text/event-stream")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        response.stop_on_client_disconnect = True
        return response

    @action(detail=True, methods=["post"])
    @HasPermission("job_record-Edit")
    def cancel(self, request, pk=None):
        """
        取消执行（按当前状态 CAS 分流，消除竞态与"假取消"）

        - PENDING：worker 尚未取走，CAS 直接置 CANCELLED 终态；
        - RUNNING：已在执行，CAS 置 CANCELLING 过渡态（非终态，等真实结果回写后收敛为
          CANCELLED），并调度兜底收敛任务；Runner 检查点会据此停止后续目标；
        - 终态 / 取消中：拒绝（400）；
        - CAS 未命中（状态被并发改变）：按最新状态拒绝（400）。

        L0: 无论 PENDING/RUNNING，都尽力 revoke 队列中尚未取走的 Celery 任务（失败不阻断）。
        """
        execution, denied = authorize_job_instance(self, request, view_only=False)
        if denied is not None:
            return denied
        try:
            execution, message = request_execution_cancel(
                execution.id,
                authorized_team_ids=self._get_authorized_team_ids(request),
            )
        except ExecutionCancellationAuthorizationError as error:
            return drf_error(str(error), status=status.HTTP_403_FORBIDDEN)
        except ExecutionCancellationError as error:
            return drf_error(str(error), status=status.HTTP_400_BAD_REQUEST)
        log_operation(request, "execute", "job", f"取消执行: {execution.id}")
        return Response({"message": message, "status": execution.status})

    @action(detail=True, methods=["post"])
    @HasPermission("job_record-Edit")
    def re_execute(self, request, pk=None):
        """
        重新执行

        基于现有执行记录创建一个新的执行任务，使用相同的参数重新执行。
        """
        original, denied = authorize_job_instance(self, request, view_only=False)
        if denied is not None:
            return denied
        username = request.user.username if request.user else ""
        # BL-NEW-002 / #3403：与 quick_execute 一致，按服务端授权 team 校验原作业归属
        authorized_team_ids = self._get_authorized_team_ids(request)

        try:
            execution = ExecutionService.create_re_execution(
                original=original,
                username=username,
                authorized_team_ids=authorized_team_ids,
                credential_actor=request_credential_actor(request),
                **self._permission_scope(request),
            )
        except (ExecutionAuthorizationError, ExecutionDispatchError) as e:
            return Response({"error": e.message, "message": e.message}, status=e.status_code)

        return Response(
            JobExecutionDetailSerializer(execution, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )
