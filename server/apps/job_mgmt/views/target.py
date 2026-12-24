"""目标管理视图"""

import time
import uuid
from urllib.parse import quote

from django.http import HttpResponse
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.logger import job_logger as logger
from apps.core.logger import safe_exception_info
from apps.core.utils.module_scope import client_id_from_request
from apps.core.utils.platform_scope import has_unrestricted_org_scope
from apps.core.utils.team_utils import get_current_team
from apps.core.utils.viewset_utils import AuthViewSet
from apps.job_mgmt.constants import CredentialSource, OSType, SSHCredentialType, WinRMTransport
from apps.job_mgmt.filters.target import TargetFilter
from apps.job_mgmt.models import Target, TargetTeamConcurrentUpdateError
from apps.job_mgmt.serializers.organization_batch import OrganizationAdjustmentSerializer
from apps.job_mgmt.serializers.target import TargetSerializer, TargetTestConnectionSerializer
from apps.job_mgmt.services.error_response import exception_to_response
from apps.job_mgmt.services.execution_base_service import ExecutionTaskBaseService
from apps.job_mgmt.services.manual_target_secret import is_unconfigured_manual_message, manual_secret_ready, manual_unconfigured_message
from apps.job_mgmt.services.target_import import TargetImportRowError, import_target_workbook
from apps.job_mgmt.services.target_import_excel import TEMPLATE_FILENAME, TargetImportFileError, build_target_import_template
from apps.job_mgmt.services.target_vault import request_credential_actor
from apps.job_mgmt.utils.i18n import job_message
from apps.job_mgmt.views.organization_batch import OrganizationBatchMixin
from apps.node_mgmt.models import CloudRegion
from apps.rpc.ansible import AnsibleExecutor
from apps.rpc.executor import Executor
from apps.rpc.node_mgmt import NodeMgmt
from apps.rpc.system_mgmt import SystemMgmt
from apps.system_mgmt.services.instance_rule_cleanup import remove_organization_instance_rules
from apps.system_mgmt.utils.operation_log_utils import log_operation


def _get_executor_node(cloud_region_id: int) -> str:
    """
    根据云区域ID获取执行节点

    Args:
        cloud_region_id: 云区域ID

    Returns:
        节点ID

    Raises:
        ValueError: 未找到可用的执行节点
    """
    node_mgmt = NodeMgmt()
    result = node_mgmt.node_list(
        {
            "cloud_region_id": cloud_region_id,
            "is_container": True,
            "page": 1,
            "page_size": 1,
            "skip_permission": True,
            "legacy_callsite": "job_mgmt.connection_test",
        }
    )
    if not isinstance(result, dict):
        raise ValueError(f"云区域 {cloud_region_id} 下未找到可用的执行节点")
    nodes = result.get("nodes", [])
    if not nodes:
        raise ValueError(f"云区域 {cloud_region_id} 下未找到可用的执行节点")
    return nodes[0]["id"]


def _parse_ssh_test_result(result) -> tuple[bool, str, str, dict]:
    """解析 SSH 测试连接返回结果，兼容字符串与字典两种格式"""
    if isinstance(result, str):
        return ("success" in result, result, "", {})

    if isinstance(result, dict):
        success = result.get("success", False)
        stdout = result.get("result", "")
        error = result.get("error", "")
        return success, str(stdout), str(error), result

    return False, str(result), f"未知返回类型: {type(result).__name__}", {}


def _build_ssh_test_failure_message(result: dict, fallback_error: str, fallback_stdout: str) -> str:
    """根据执行器返回的阶段与分类构造更友好的测试连接失败文案"""
    merged_result = dict(result or {})
    if fallback_error and not merged_result.get("error"):
        merged_result["error"] = fallback_error
    if fallback_stdout and not merged_result.get("result"):
        merged_result["result"] = fallback_stdout
    return ExecutionTaskBaseService.normalize_executor_error(merged_result, "连接测试失败")


def _build_actor_context(request):
    current_team = get_current_team(request)
    if current_team in (None, ""):
        raise BaseAppException("缺少 current_team 参数")

    try:
        current_team = int(current_team)
    except (TypeError, ValueError):
        raise BaseAppException("current_team 参数非法")

    return {
        "username": request.user.username,
        "domain": request.user.domain,
        "current_team": current_team,
        "app": client_id_from_request(request),
        "include_children": request.COOKIES.get("include_children", "0") == "1",
        "is_superuser": request.user.is_superuser,
    }


class TargetViewSet(OrganizationBatchMixin, AuthViewSet):
    """目标管理视图集"""

    queryset = Target.objects.all()
    serializer_class = TargetSerializer
    filterset_class = TargetFilter
    search_fields = ["name", "ip"]
    ORGANIZATION_FIELD = "team"
    permission_key = "target"

    normalize_membership_for_edit = True
    batch_delete_log_label = "目标"

    def get_serializer_class(self):
        if self.action == "batch_delete":
            return self.batch_delete_serializer_class
        elif self.action == "adjust_organizations":
            return OrganizationAdjustmentSerializer
        elif self.action == "test_connection":
            return TargetTestConnectionSerializer
        return TargetSerializer

    @HasPermission("target-Edit")
    def update(self, request, *args, **kwargs):
        try:
            return super().update(request, *args, **kwargs)
        except TargetTeamConcurrentUpdateError as error:
            return exception_to_response(error, context="[target.update]", request=request)

    @HasPermission("target-Delete")
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    @HasPermission("target-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("target-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("target-Add")
    def create(self, request, *args, **kwargs):
        response = super().create(request, *args, **kwargs)
        if response.status_code == status.HTTP_201_CREATED:
            target_name = response.data.get("name") if isinstance(response.data, dict) else request.data.get("name", "")
            log_operation(request, "create", "job", f"新增目标: {target_name}")
        return response

    @action(detail=False, methods=["get"])
    @HasPermission("target-View")
    def selection_ids(self, request):
        return self.get_selection_ids(request)

    @action(detail=False, methods=["post"])
    @HasPermission("target-Edit")
    def adjust_organizations(self, request):
        return self.perform_organization_adjustment(request)

    def write_changed_organizations(self, changed, operation, organization, user):
        super().write_changed_organizations(changed, operation, organization, user)
        if operation == "remove":
            remove_organization_instance_rules(app="job", module="target", organization=organization, instance_ids=[target.pk for target in changed])

    @action(detail=False, methods=["get"])
    @HasPermission("target-View")
    def query_nodes(self, request):
        """
        从节点管理查询节点列表

        直接查询 node_mgmt 的节点数据，不做同步存储，支持筛选和分页。
        返回格式与手动添加目标保持一致，方便前端统一处理。

        查询参数:
            cloud_region_id: 云区域ID (可选)
            keyword: 节点名称或IP，模糊匹配 (可选)
            name: 节点名称，模糊匹配 (可选)
            ip: IP地址，模糊匹配 (可选)
            os: 操作系统 linux/windows (可选)
            page: 页码，默认1
            page_size: 每页数量，默认20

        返回:
        {
            "result": true,
            "data": {
                "count": 100,
                "items": [
                    {
                        "id": "node-1",
                        "name": "节点1",
                        "ip": "192.168.1.100",
                        "os_type": "linux",
                        "cloud_region_id": 1,
                        "cloud_region_name": "默认区域",
                        "source": "node_mgmt"
                    }
                ]
            }
        }
        """
        # 构建查询参数
        query_data = {
            "page": int(request.query_params.get("page", 1)),
            "page_size": int(request.query_params.get("page_size", 20)),
        }

        # 可选筛选条件
        cloud_region_id = request.query_params.get("cloud_region_id")
        if cloud_region_id:
            query_data["cloud_region_id"] = int(cloud_region_id)

        keyword = request.query_params.get("keyword")
        if keyword:
            query_data["keyword"] = keyword

        name = request.query_params.get("name")
        if name:
            query_data["name"] = name

        ip = request.query_params.get("ip")
        if ip:
            query_data["ip"] = ip

        os_type = request.query_params.get("os")
        if os_type:
            query_data["os"] = os_type

        try:
            actor_context = _build_actor_context(request)
            include_children = actor_context["include_children"]
            scope_result = SystemMgmt().get_authorized_groups_scoped(actor_context, include_children=include_children)
            query_data["organization_ids"] = scope_result.get("data", [])

            if not request.user.is_superuser:
                query_data["permission_data"] = {
                    "username": request.user.username,
                    "domain": request.user.domain,
                    "current_team": actor_context["current_team"],
                    "include_children": include_children,
                }

            node_mgmt = NodeMgmt()
            result = node_mgmt.node_list(query_data)

            # 获取云区域名称映射

            cloud_regions = CloudRegion.objects.all().values("id", "name")
            cloud_region_map = {cr["id"]: cr["name"] for cr in cloud_regions}

            # 转换字段名，统一格式
            unified_items = []
            for node in result.get("nodes", []):
                cloud_region_id = node.get("cloud_region")
                unified_items.append(
                    {
                        "id": node.get("id"),
                        "name": node.get("name"),
                        "ip": node.get("ip"),
                        "os_type": node.get("operating_system", "linux"),
                        "cloud_region_id": cloud_region_id,
                        "cloud_region_name": cloud_region_map.get(cloud_region_id, ""),
                        "source": "node_mgmt",
                    }
                )

            return Response(
                {
                    "result": True,
                    "data": {
                        "count": result.get("count", 0),
                        "items": unified_items,
                    },
                }
            )
        except Exception as e:
            return exception_to_response(
                e,
                context="[query_nodes]",
                default_message=job_message(request, "error.query_nodes_failed", "Failed to query nodes"),
                request=request,
            )

    @action(detail=False, methods=["get"])
    @HasPermission("target-View")
    def cloud_regions(self, request):
        """
        获取云区域列表

        返回:
        {
            "result": true,
            "data": [
                {"id": 1, "name": "默认区域"},
                ...
            ]
        }
        """
        try:
            node_mgmt = NodeMgmt()
            result = node_mgmt.cloud_region_list()
            return Response({"result": True, "data": result})
        except Exception as e:
            return exception_to_response(
                e,
                context="[cloud_regions]",
                default_message=job_message(request, "error.query_cloud_regions_failed", "Failed to query cloud regions"),
                request=request,
            )

    @action(detail=False, methods=["get"], url_path="import_template")
    @HasPermission("target-View,target-Add,target-Edit")
    def import_template(self, request):
        """下载目标导入模板。表头固定中文，不随界面语言切换。"""
        content = build_target_import_template()
        response = HttpResponse(
            content,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f"attachment; filename=\"target-import-template.xlsx\"; filename*=UTF-8''{quote(TEMPLATE_FILENAME)}"
        return response

    @action(detail=False, methods=["post"], url_path="import", parser_classes=[MultiPartParser, FormParser])
    @HasPermission("target-Add,target-Edit")
    def import_targets(self, request):
        """按行导入目标。整文件错误返回 4xx；行级失败仍返回 200 和 failed 列表。"""
        self._validate_current_team_permission(request)

        def assert_can_update(target, org_ids):
            access_error = self._validate_update_access(request, target, {"team": org_ids})
            if access_error is not None:
                raise TargetImportRowError("无权修改该目标")

        try:
            result = import_target_workbook(
                request.FILES.get("file"),
                request,
                can_add=True,
                can_edit=True,
                assert_can_update=assert_can_update,
            )
        except TargetImportFileError as exc:
            return Response({"message": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        created_count = len(result["created"])
        updated_count = len(result["updated"])
        if created_count or updated_count:
            log_operation(
                request,
                "create" if created_count and not updated_count else "update",
                "job",
                f"导入目标: 新增{created_count}条，更新{updated_count}条",
            )
        return Response(result)

    @action(detail=False, methods=["post"])
    @HasPermission("target-Delete")
    def batch_delete(self, request):
        """批量删除目标"""
        return self.perform_batch_delete(request)

    @action(detail=False, methods=["post"])
    @HasPermission("target-Add")
    def test_connection(self, request):
        """使用新目标的草稿配置测试连接。"""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self._perform_connection_test(serializer.validated_data, actor=request_credential_actor(request))

    @action(detail=True, methods=["post"], url_path="test_connection")
    @HasPermission("target-View,target-Edit")
    def test_saved_connection(self, request, pk=None):
        target = self.get_object()
        user = request.user
        team = self._validate_current_team_permission(request)
        from apps.core.utils.module_scope import client_id_from_module

        if not has_unrestricted_org_scope(user, client_id_from_module(self.__class__.__module__)):
            include_children = request.COOKIES.get("include_children") == "1"
            if not self.get_has_permission(user, target, team, is_check=True, include_children=include_children):
                raise PermissionDenied()

        serializer = TargetTestConnectionSerializer(data=request.data, context={"saved_target": target, "request": request}, partial=True)
        serializer.is_valid(raise_exception=True)
        if getattr(serializer, "manual_secret_blocked", False):
            return Response({"success": False, "message": serializer.manual_secret_message})
        draft = serializer.validated_data
        if serializer.changes_connection(target):
            return self._test_edited_connection(request, draft, target)
        return self._perform_connection_test(draft, saved_target=target, actor=request_credential_actor(request))

    @HasPermission("target-Edit")
    def _test_edited_connection(self, request, draft, target):
        access_error = self._validate_update_access(request, target, {})
        if access_error is not None:
            raise PermissionDenied()
        return self._perform_connection_test(draft, saved_target=target, actor=request_credential_actor(request))

    @staticmethod
    def _perform_connection_test(validated_data, saved_target=None, *, actor):
        """始终按当前草稿组装连接，按来源选择认证材料。"""
        draft = validated_data
        ip = draft["ip"]
        os_type = draft.get("os_type", OSType.LINUX)
        cloud_region_id = draft["cloud_region_id"]
        vault = draft.get("credential_source") == CredentialSource.CREDENTIAL
        stored = {}
        if vault:
            target = Target(credential_source=CredentialSource.CREDENTIAL, credential_id=draft["credential_id"], os_type=os_type, ip=ip)
            # WinRM / SSH 端口和传输选项由下方草稿提供。
            try:
                stored = ExecutionTaskBaseService._build_host_credentials([target], actor=actor)[0]
            except ValueError as exc:
                return Response({"success": False, "message": str(exc)})
        elif saved_target is not None and saved_target.is_manual_credential and saved_target.os_type == os_type:
            secret_key = "winrm_password"
            if os_type == OSType.LINUX:
                secret_key = "ssh_password" if draft["ssh_credential_type"] == SSHCredentialType.PASSWORD else "ssh_key_file"
            if not draft.get(secret_key):
                if not manual_secret_ready(saved_target):
                    return Response({"success": False, "message": manual_unconfigured_message(saved_target.name)})
                try:
                    credentials = ExecutionTaskBaseService._build_host_credentials([saved_target])
                except ValueError as exc:
                    if is_unconfigured_manual_message(str(exc)):
                        return Response({"success": False, "message": str(exc)})
                    raise
                if not credentials:
                    return Response(
                        {"success": False, "message": job_message(None, "error.target_credentials_missing", "Target has no usable credentials")}
                    )
                stored = credentials[0]

        if not vault and saved_target is not None:
            if os_type == OSType.WINDOWS:
                secret_ready = bool((draft.get("winrm_user") or "") and (draft.get("winrm_password") or stored.get("password")))
            elif draft.get("ssh_credential_type", SSHCredentialType.PASSWORD) == SSHCredentialType.KEY:
                secret_ready = bool((draft.get("ssh_user") or "") and (draft.get("ssh_key_file") or stored.get("private_key_content")))
            else:
                secret_ready = bool((draft.get("ssh_user") or "") and (draft.get("ssh_password") or stored.get("password")))
            if not secret_ready:
                return Response({"success": False, "message": manual_unconfigured_message(saved_target.name)})

        if os_type == OSType.WINDOWS:
            return TargetViewSet._perform_windows_connection_test(draft, stored, vault)

        try:
            node_id = _get_executor_node(cloud_region_id)
        except ValueError as exc:
            return Response({"success": False, "message": str(exc)})

        ssh_port = draft.get("ssh_port", 22)
        if vault:
            ssh_user = stored["user"]
            password = stored.get("password")
            private_key = stored.get("private_key_content")
            passphrase = stored.get("private_key_passphrase")
        else:
            ssh_user = draft.get("ssh_user", "")
            password = private_key = passphrase = None
            if draft.get("ssh_credential_type", SSHCredentialType.PASSWORD) == SSHCredentialType.PASSWORD:
                password = draft.get("ssh_password") or stored.get("password")
            else:
                key_file = draft.get("ssh_key_file")
                private_key = key_file.read().decode("utf-8") if key_file else stored.get("private_key_content")
                passphrase = draft.get("ssh_key_passphrase") or stored.get("private_key_passphrase")

        # 执行测试命令
        try:
            executor = Executor(node_id)
            result = executor.execute_ssh(
                command="echo success",
                host=str(ip),
                username=ssh_user,
                password=password,
                private_key=private_key,
                passphrase=passphrase,
                timeout=30,
                port=ssh_port,
                connection_test=True,
            )
            # 解析结果（兼容字符串与字典）
            success, stdout, _, result_detail = _parse_ssh_test_result(result)

            if success and "success" in stdout:
                return Response(
                    {
                        "success": True,
                        "message": job_message(None, "message.connection_test_success", "Connection test succeeded"),
                    }
                )
            else:
                classification = {key: result_detail.get(key) for key in ("code", "stage", "category")}
                error_msg = _build_ssh_test_failure_message(classification, "", "")
                return Response(
                    {
                        "success": False,
                        "message": job_message(
                            None,
                            "message.connection_test_failed",
                            "Connection test failed: {detail}",
                            detail=error_msg,
                        ),
                    }
                )

        except Exception as e:
            logger.error(
                "event=job_connection_test_failed region_id=%s failed_stage=ssh error_type=%s",
                cloud_region_id,
                type(e).__name__,
                exc_info=safe_exception_info(e),
            )
            return Response(
                {
                    "success": False,
                    "message": job_message(
                        None,
                        "error.connection_test_exception",
                        "Connection test failed unexpectedly; check backend logs",
                    ),
                }
            )

    @staticmethod
    def _perform_windows_connection_test(validated_data, stored, vault):
        """通过区域内 Ansible Executor 执行一次有边界的 WinRM win_ping。"""
        cloud_region_id = validated_data.get("cloud_region_id")
        try:
            node_id = ExecutionTaskBaseService._get_ansible_node(cloud_region_id)
        except ValueError as e:
            return Response({"success": False, "message": str(e)})

        credential = {
            "host": str(validated_data["ip"]),
            "port": validated_data.get("winrm_port", 5986),
            "user": stored["user"] if vault else validated_data.get("winrm_user", ""),
            "password": stored.get("password") if vault else validated_data.get("winrm_password") or stored.get("password"),
            "connection": "winrm",
            "winrm_scheme": validated_data.get("winrm_scheme", "https"),
            "winrm_transport": validated_data.get("winrm_transport", WinRMTransport.NTLM),
            "winrm_cert_validation": validated_data.get("winrm_cert_validation", True),
        }

        task_id = f"target-connectivity-{uuid.uuid4().hex}"
        executor = AnsibleExecutor(node_id)
        try:
            accepted = executor.adhoc(
                host_credentials=[credential],
                module="ansible.windows.win_ping",
                task_id=task_id,
                timeout=30,
            )
            accepted_task_id = (accepted.get("task_id") if isinstance(accepted, dict) else None) or task_id
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                query_result = executor.task_query(accepted_task_id, timeout=5)
                if not isinstance(query_result, dict):
                    return Response(
                        {
                            "success": False,
                            "message": job_message(None, "error.winrm_result_invalid", "Unexpected WinRM test result format"),
                        }
                    )
                task_status = query_result.get("status")
                if task_status == "success":
                    return Response(
                        {
                            "success": True,
                            "message": job_message(None, "message.winrm_connection_test_success", "WinRM connection test succeeded"),
                        }
                    )
                if task_status in {"failed", "callback_failed"}:
                    return Response(
                        {
                            "success": False,
                            "message": job_message(
                                None,
                                "error.winrm_connection_test_failed",
                                "WinRM connection test failed; check executor logs",
                            ),
                        }
                    )
                time.sleep(0.2)
            return Response(
                {
                    "success": False,
                    "message": job_message(None, "error.winrm_connection_test_timeout", "WinRM connection test timed out"),
                }
            )
        except Exception as e:
            logger.error(
                "event=job_connection_test_failed region_id=%s failed_stage=winrm error_type=%s",
                cloud_region_id,
                type(e).__name__,
                exc_info=safe_exception_info(e),
            )
            return Response(
                {
                    "success": False,
                    "message": job_message(
                        None,
                        "error.winrm_connection_test_exception",
                        "WinRM connection test failed unexpectedly; check backend logs",
                    ),
                }
            )
