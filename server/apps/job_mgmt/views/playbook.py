"""Playbook视图"""

import io
import zipfile

from django.db import transaction
from django.http import FileResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.viewset_utils import AuthViewSet
from apps.job_mgmt.filters.playbook import PlaybookFilter
from apps.job_mgmt.models import Playbook, PlaybookRevision
from apps.job_mgmt.serializers.organization_batch import OrganizationAdjustmentSerializer
from apps.job_mgmt.serializers.playbook import (
    PlaybookBatchDeleteSerializer,
    PlaybookCreateSerializer,
    PlaybookDetailSerializer,
    PlaybookListSerializer,
    PlaybookUpdateSerializer,
    PlaybookUpgradeSerializer,
    extract_file_from_archive,
)
from apps.job_mgmt.services.error_response import exception_to_response
from apps.job_mgmt.services.template_revision import (
    DEFAULT_PAGE_SIZE,
    RevisionAlreadyCurrent,
    RevisionNotFound,
    TemplateRevisionService,
    annotate_current_revision_label,
    parse_page,
    resolve_playbook_archive,
)
from apps.job_mgmt.utils.i18n import job_message
from apps.job_mgmt.views.instance_access import authorize_job_instance
from apps.job_mgmt.views.organization_batch import OrganizationBatchMixin
from apps.job_mgmt.views.script import authorize_job_template
from apps.system_mgmt.utils.operation_log_utils import log_operation


def _revision_as_of(raw):
    """返回 (截止时间, 是否无法解析)。空值表示不限制。"""
    text = (raw or "").strip()
    if not text:
        return None, False
    parsed = parse_datetime(text)
    if parsed is None:
        return None, True
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed, False


class PlaybookViewSet(OrganizationBatchMixin, AuthViewSet):
    """Playbook视图集"""

    queryset = Playbook.objects.all()
    serializer_class = PlaybookDetailSerializer
    filterset_class = PlaybookFilter
    search_fields = ["name", "version"]
    ORGANIZATION_FIELD = "team"
    permission_key = "playbook"

    batch_delete_serializer_class = PlaybookBatchDeleteSerializer
    batch_delete_log_label = "作业"

    batch_delete_fields = ("id", "team", "file")

    def pre_batch_delete(self, instances):
        """删除前先清理当前包和历史包，避免数据库记录消失后存储残留。"""
        for playbook in instances:
            playbook.delete_storage_files()

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.action in ("update", "partial_update", "destroy", "restore_revision", "upgrade"):
            return queryset.select_for_update()
        if self.action in ("list", "retrieve"):
            queryset = annotate_current_revision_label(queryset, PlaybookRevision, "playbook")
        return queryset

    def get_serializer_class(self):
        if self.action == "list":
            return PlaybookListSerializer
        elif self.action == "retrieve":
            return PlaybookDetailSerializer
        elif self.action == "create":
            return PlaybookCreateSerializer
        elif self.action in ["update", "partial_update"]:
            return PlaybookUpdateSerializer
        elif self.action == "upgrade":
            return PlaybookUpgradeSerializer
        elif self.action == "adjust_organizations":
            return OrganizationAdjustmentSerializer
        elif self.action == "batch_delete":
            return PlaybookBatchDeleteSerializer
        return PlaybookDetailSerializer

    @HasPermission("playbook_library-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("playbook_library-View")
    def retrieve(self, request, *args, **kwargs):
        response = super().retrieve(request, *args, **kwargs)
        label = (request.query_params.get("revision") or "").strip()
        if not label:
            return response
        payload = getattr(response, "data", None)
        if payload is None or (isinstance(payload, dict) and payload.get("result") is False):
            return response
        playbook = self.get_object()
        not_after, invalid = _revision_as_of(request.query_params.get("as_of"))
        package = None if invalid else resolve_playbook_archive(playbook, label, not_after=not_after)
        if package is None:
            response.data["readme"] = ""
            response.data["file_list"] = []
            response.data["params"] = []
            response.data["revision_missing"] = True
            return response
        response.data["readme"] = package.readme
        response.data["file_list"] = package.file_list
        response.data["params"] = package.params
        response.data["revision_label"] = package.label
        return response

    @HasPermission("playbook_library-Add")
    def create(self, request, *args, **kwargs):
        """
        创建 Playbook（文件上传）

        上传 ZIP 文件，后端自动提取文件名作为 Playbook 名称。

        请求体 (multipart/form-data):
        {
            "file": <ZIP 文件>,  // 必填，支持 .zip, .tar.gz, .tgz
            "version": "v1.0.0",  // 可选，默认 v1.0.0
            "team": [1, 2]  // 可选，团队 ID 列表
        }

        返回:
        {
            "id": 1,
            "name": "my-playbook",  // 从文件名自动提取
            "version": "v1.0.0",
            "file_name": "my-playbook.zip",
            "file_key": "playbooks/2026/03/05/my-playbook.zip",
            "bucket_name": "job-mgmt-private",
            "file_size": 12345,
            "team": [1, 2],
            "created_by": "admin",
            "created_at": "2026-03-05T12:00:00Z",
            "updated_by": "admin",
            "updated_at": "2026-03-05T12:00:00Z"
        }
        """
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # 校验用户是否有目标组织的权限
        team = serializer.validated_data.get("team", [])
        self._validate_org_field_permission(request, team)

        instance = serializer.save()

        # 返回完整的对象信息
        response_serializer = PlaybookDetailSerializer(instance, context={"request": request})
        log_operation(request, "create", "job", f"新增作业: {instance.name}")
        return Response(response_serializer.data, status=status.HTTP_201_CREATED)

    @HasPermission("playbook_library-Edit")
    @transaction.atomic
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @HasPermission("playbook_library-Delete")
    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    @action(detail=False, methods=["get"])
    @HasPermission("playbook_library-View")
    def selection_ids(self, request):
        return self.get_selection_ids(request)

    @action(detail=False, methods=["post"])
    @HasPermission("playbook_library-Edit")
    def adjust_organizations(self, request):
        return self.perform_organization_adjustment(request)

    @action(detail=False, methods=["post"])
    @HasPermission("playbook_library-Delete")
    def batch_delete(self, request):
        """批量删除 Playbook（先清理 MinIO 文件再删数据库记录，见 ``pre_batch_delete``）"""
        return self.perform_batch_delete(request)

    @action(detail=True, methods=["post"])
    @HasPermission("playbook_library-Edit")
    @transaction.atomic
    def upgrade(self, request, pk=None):
        """
        更新 Playbook 版本

        上传新的 ZIP 文件，可选填写新版本号。
        不填写版本号则自动在当前版本上 +0.0.1。

        请求体 (multipart/form-data):
        {
            "file": <ZIP 文件>,  // 必填
            "version": "v1.1.0"  // 可选，不填则自动 +0.0.1
        }
        """
        instance = self.get_object()
        access_error = self._validate_update_access(request, instance, request.data)
        if access_error is not None:
            return access_error
        serializer = self.get_serializer(instance, data=request.data)
        serializer.is_valid(raise_exception=True)
        instance = serializer.update(instance, serializer.validated_data)

        response_serializer = PlaybookDetailSerializer(instance, context={"request": request})
        log_operation(request, "update", "job", f"升级作业: {instance.name}")
        return Response(response_serializer.data, status=status.HTTP_200_OK)

    @action(detail=True, methods=["get"])
    @HasPermission("playbook_library-View")
    def download(self, request, pk=None):
        """
        下载 Playbook 文件

        返回 Playbook 压缩包文件流
        """
        instance, denied = authorize_job_instance(self, request, view_only=True)
        if denied is not None:
            return denied

        if not instance.file:
            return Response(
                {"detail": job_message(request, "error.file_not_found", "File not found")},
                status=status.HTTP_404_NOT_FOUND,
            )

        file_handle = instance.file.open("rb")
        response = FileResponse(file_handle, as_attachment=True, filename=instance.file_name)
        return response

    @action(detail=False, methods=["get"])
    @HasPermission("playbook_library-View")
    def download_template(self, request):
        """下载 Playbook 模板压缩包。"""
        buffer = io.BytesIO()

        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
            zip_file.writestr(
                "playbook-template/playbook.yml",
                "---\n- name: Example Playbook\n  hosts: all\n  gather_facts: false\n\n  roles:\n    - example\n",
            )
            zip_file.writestr(
                "playbook-template/README.md",
                "# Playbook 模板示例\n\n"
                "这是一个可直接运行的 Playbook 模板。\n\n"
                "## 目录说明\n\n"
                "- `playbook.yml`：Playbook 入口文件（`hosts: all`，由系统自动注入目标主机）\n"
                "- `README.md`：Playbook 说明文档\n"
                "- `roles/example/tasks/main.yml`：任务示例\n"
                "- `roles/example/vars/main.yml`：变量与参数说明（行尾注释）\n\n"
                "## 参数说明（供平台展示）\n\n"
                "执行参数从 `roles/*/vars/main.yml` 解析。\n\n"
                "请在参数**同一行行尾**用 `#` 写说明，平台会用于快速执行的参数提示；"
                "不支持上一行或多行注释。\n\n"
                "示例：\n\n"
                "```yaml\n"
                'message: "Hello from playbook template"  # 发送给目标的问候语\n'
                "```\n\n"
                "## 执行说明\n\n"
                "上传后在「快速执行」中选择目标主机即可运行，系统会自动生成 inventory。\n\n"
                "## 自定义建议\n\n"
                "1. 按业务需要修改 `roles/example/tasks/main.yml`\n"
                "2. 在 `vars/main.yml` 中补充变量，并在行尾用 `#` 写上参数说明\n"
                "3. 如果需要多角色，可以在 `roles/` 下继续增加目录\n",
            )
            zip_file.writestr(
                "playbook-template/roles/example/tasks/main.yml",
                '---\n- name: Print hello message\n  debug:\n    msg: "{{ message }}"\n',
            )
            zip_file.writestr(
                "playbook-template/roles/example/vars/main.yml",
                '---\nmessage: "Hello from playbook template"  # 发送给目标的问候语\n',
            )
            zip_file.writestr("playbook-template/roles/example/templates/.gitkeep", "")

        buffer.seek(0)
        return FileResponse(buffer, as_attachment=True, filename="playbook-template.zip", content_type="application/zip")

    @action(detail=True, methods=["get"], url_path="revisions")
    @HasPermission("playbook_library-View")
    def revisions(self, request, pk=None):
        """版本列表。没有历史时用当前内容补一条。"""
        instance, denied = authorize_job_template(self, request, view_only=True)
        if denied is not None:
            return denied
        try:
            page, page_size = parse_page(request.query_params.get("page", 1), request.query_params.get("page_size", DEFAULT_PAGE_SIZE))
        except ValueError:
            return Response(
                {"detail": job_message(request, "error.revision_page_invalid", "Invalid pagination parameters")},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(TemplateRevisionService.list_playbook_revisions(instance, page, page_size))

    @action(detail=True, methods=["get"], url_path=r"revisions/(?P<revision_id>[0-9]+)/compare")
    @HasPermission("playbook_library-View")
    def compare_revision(self, request, pk=None, revision_id=None):
        """所选版本与当前版本对比。"""
        instance, denied = authorize_job_template(self, request, view_only=True)
        if denied is not None:
            return denied
        try:
            payload = TemplateRevisionService.compare_playbook(instance, int(revision_id))
        except RevisionNotFound:
            return Response(
                {"detail": job_message(request, "error.revision_not_found", "Revision not found")},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(payload)

    @action(detail=True, methods=["post"], url_path=r"revisions/(?P<revision_id>[0-9]+)/restore")
    @HasPermission("playbook_library-Edit")
    @transaction.atomic
    def restore_revision(self, request, pk=None, revision_id=None):
        """恢复到所选版本，并追加一条新的日期版本。"""
        instance, denied = authorize_job_template(self, request, view_only=False)
        if denied is not None:
            return denied
        revision = PlaybookRevision.objects.filter(playbook=instance, pk=revision_id).first()
        if revision is None:
            return Response(
                {"detail": job_message(request, "error.revision_not_found", "Revision not found")},
                status=status.HTTP_404_NOT_FOUND,
            )
        operator = getattr(request.user, "username", "") or ""
        try:
            instance = TemplateRevisionService.restore_playbook(instance, revision, operator)
        except RevisionAlreadyCurrent:
            return Response(
                {"error": job_message(request, "error.revision_already_current", "This revision is already current")},
                status=status.HTTP_400_BAD_REQUEST,
            )
        log_operation(request, "update", "job", f"恢复作业版本: {instance.name} -> {revision.label}")
        return Response(PlaybookDetailSerializer(instance, context={"request": request}).data)

    @action(detail=True, methods=["get"])
    @HasPermission("playbook_library-View")
    def preview_file(self, request, pk=None):
        """
        预览 Playbook 压缩包内的单个文件

        请求参数:
            file_path (query): 文件在压缩包内的相对路径

        返回:
        {
            "file_name": "main.yml",
            "file_path": "roles/example/tasks/main.yml",
            "content": "---\\n- name: Print hello\\n  debug:\\n    msg: \\"{{ message }}\\"",
            "file_type": "yaml",
            "file_size": 128
        }

        错误码:
            400: 缺少参数、非法路径、二进制文件
            404: 文件不存在
            413: 文件过大
        """
        instance, denied = authorize_job_instance(self, request, view_only=True)
        if denied is not None:
            return denied

        # 获取 file_path 参数
        file_path = request.query_params.get("file_path")
        if not file_path:
            return Response(
                {"detail": job_message(request, "error.file_path_required", "file_path is required")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        label = (request.query_params.get("revision") or "").strip()
        not_after, invalid = _revision_as_of(request.query_params.get("as_of"))
        if not label:
            archive = instance
        elif invalid:
            archive = None
        else:
            archive = resolve_playbook_archive(instance, label, not_after=not_after)
        archive_file = archive.file if archive is not None else None
        if not archive_file:
            return Response(
                {"detail": job_message(request, "error.playbook_file_not_found", "Playbook file not found")},
                status=status.HTTP_404_NOT_FOUND,
            )

        try:
            result = extract_file_from_archive(archive_file, file_path)
            return Response(result, status=status.HTTP_200_OK)
        except ValueError as e:
            error_msg = str(e)
            # 解析特殊错误格式
            if "|" in error_msg:
                msg, file_size = error_msg.split("|", 1)
                return Response(
                    {"detail": msg, "file_size": int(file_size)},
                    status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                )
            elif "不存在" in error_msg:
                return Response({"detail": error_msg}, status=status.HTTP_404_NOT_FOUND)
            else:
                return Response({"detail": error_msg}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return exception_to_response(
                e,
                context="[playbook.preview]",
                default_message=job_message(request, "error.preview_failed", "Preview failed"),
                body_key="detail",
                request=request,
            )
