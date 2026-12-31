"""基线管理序列化器"""

from rest_framework import serializers

from apps.patch_mgmt.constants import ComplianceStatus, GovernanceTaskStatus, GovernanceTaskType, OSType, RequirementAssessmentStatus
from apps.patch_mgmt.models import BaselineRequirement, GovernanceTask, HostBaselineBinding, PatchBaseline
from apps.patch_mgmt.serializers.permission import PatchPermissionSerializer
from apps.patch_mgmt.services.patch_origin import source_details_for_patch, source_type_for_patch
from apps.patch_mgmt.utils.i18n import serializer_message


class BaselineRequirementSerializer(serializers.ModelSerializer):
    """基线补丁要求序列化器"""

    patch_title = serializers.CharField(source="patch.title", read_only=True)
    patch_severity = serializers.CharField(source="patch.severity", read_only=True)
    patch_severity_display = serializers.CharField(source="patch.get_severity_display", read_only=True)
    patch_os_type = serializers.CharField(source="patch.os_type", read_only=True)
    patch_kb_number = serializers.SerializerMethodField()
    patch_pkg_name = serializers.SerializerMethodField()
    patch_pkg_version = serializers.SerializerMethodField()
    patch_version = serializers.SerializerMethodField()
    patch_arch = serializers.SerializerMethodField()
    patch_condition = serializers.SerializerMethodField()
    patch_source_type = serializers.SerializerMethodField()
    patch_source_details = serializers.SerializerMethodField()

    class Meta:
        model = BaselineRequirement
        fields = [
            "id",
            "baseline",
            "patch",
            "condition",
            "patch_title",
            "patch_severity",
            "patch_severity_display",
            "patch_os_type",
            "patch_kb_number",
            "patch_pkg_name",
            "patch_pkg_version",
            "patch_version",
            "patch_arch",
            "patch_condition",
            "patch_source_type",
            "patch_source_details",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]

    def _get_detail(self, obj, attr):
        patch = obj.patch
        if patch.os_type == "windows":
            try:
                return getattr(patch.windows_detail, attr, None)
            except Exception:
                return None
        else:
            try:
                return getattr(patch.linux_detail, attr, None)
            except Exception:
                return None

    def get_patch_kb_number(self, obj):
        return self._get_detail(obj, "kb_number")

    def get_patch_pkg_name(self, obj):
        return self._get_detail(obj, "pkg_name")

    def get_patch_pkg_version(self, obj):
        return self._get_detail(obj, "pkg_version")

    def get_patch_version(self, obj):
        if obj.patch.os_type == "windows":
            products = self._get_detail(obj, "product_list")
            return ", ".join(products) if products else ""
        detail = self._get_detail(obj, "os_version_range")
        if not detail:
            detail = self._get_detail(obj, "distro_name")
        return detail or ""

    def get_patch_arch(self, obj):
        archs = self._get_detail(obj, "architectures")
        return ", ".join(archs) if archs else ""

    def get_patch_source_type(self, obj):
        return source_type_for_patch(obj.patch)

    def get_patch_source_details(self, obj):
        return source_details_for_patch(obj.patch)

    def get_patch_condition(self, obj):
        if obj.condition:
            return obj.condition
        patch = obj.patch
        if patch.os_type == "windows":
            kb = self.get_patch_kb_number(obj)
            return serializer_message(self, "message.windows_requirement", "Install {kb} or a valid superseding KB", kb=kb) if kb else ""
        else:
            pkg = self.get_patch_pkg_name(obj)
            ver = self.get_patch_pkg_version(obj)
            return serializer_message(self, "message.linux_requirement", "Package version ≥ {version}", version=ver) if pkg and ver else ""


class PatchBaselineListSerializer(PatchPermissionSerializer):
    """基线列表序列化器"""

    os_type_display = serializers.CharField(source="get_os_type_display", read_only=True)
    last_evaluated_at = serializers.DateTimeField(read_only=True, allow_null=True, default=None)
    requirement_count = serializers.SerializerMethodField()
    requirement_names = serializers.SerializerMethodField()
    bound_host_count = serializers.SerializerMethodField()
    compliance_distribution = serializers.SerializerMethodField()
    archs = serializers.SerializerMethodField()
    is_assessing = serializers.SerializerMethodField()
    can_assess = serializers.SerializerMethodField()
    assess_disabled_reason = serializers.SerializerMethodField()
    permission_key = "patch_baseline"
    global_shared = True

    class Meta:
        model = PatchBaseline
        fields = [
            "id",
            "name",
            "os_type",
            "os_type_display",
            "description",
            "archs",
            "requirement_count",
            "requirement_names",
            "bound_host_count",
            "compliance_distribution",
            "last_evaluated_at",
            "is_assessing",
            "can_assess",
            "assess_disabled_reason",
            "team",
            "team_name",
            "permission",
            "created_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_by", "created_at", "updated_at"]

    def validate_name(self, value):
        """同 team 下名称唯一。"""
        if not value:
            return value
        request = getattr(self, "_context", {}).get("request")
        team_id = None
        if request:
            from apps.core.utils.team_utils import get_current_team

            team_id = get_current_team(request)
        qs = PatchBaseline.objects.filter(name=value)
        if team_id:
            qs = qs.filter(team__contains=[int(team_id)])
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError(
                serializer_message(self, "error.duplicate_baseline_name", "A baseline with the same name already exists")
            )
        return value

    def create(self, validated_data):
        if not validated_data.get("team"):
            request = self.context.get("request")
            if request:
                from apps.core.utils.team_utils import get_current_team

                current_team = get_current_team(request)
                if current_team:
                    validated_data["team"] = [int(current_team)]
        return super().create(validated_data)

    def get_requirement_count(self, obj):
        return obj.requirements.count()

    def get_requirement_names(self, obj):
        names = []
        for requirement in obj.requirements.all():
            patch = requirement.patch
            if patch.os_type == "windows":
                detail = getattr(patch, "windows_detail", None)
                name = getattr(detail, "kb_number", "")
            else:
                detail = getattr(patch, "linux_detail", None)
                name = getattr(detail, "pkg_name", "")
            names.append(name or patch.title)
        return names

    def get_bound_host_count(self, obj):
        return self._visible_bindings(obj).count()

    def _visible_bindings(self, obj):
        queryset = obj.host_bindings.all() if hasattr(obj.host_bindings, "all") else obj.host_bindings
        request = getattr(self, "_context", {}).get("request")
        if request is None:
            return queryset
        from apps.patch_mgmt.services.target_access import target_access_scope

        return queryset.filter(target_id__in=target_access_scope(request).queryset("View").values("id"))

    def get_compliance_distribution(self, obj):
        """按已绑定主机的合规状态聚合分布（含评估中）。"""
        bindings = list(self._visible_bindings(obj).select_related("target__baseline_binding"))
        if not bindings:
            return []

        status_meta = {
            ComplianceStatus.COMPLIANT: (serializer_message(self, "status.compliance.compliant", "Compliant"), "success", "compliant"),
            ComplianceStatus.NON_COMPLIANT: (serializer_message(self, "status.compliance.non_compliant", "Non-compliant"), "error", "non_compliant"),
            ComplianceStatus.PENDING: (serializer_message(self, "status.compliance.pending", "Pending assessment"), "default", "pending"),
            ComplianceStatus.EVALUATING: (serializer_message(self, "status.compliance.evaluating", "Assessing"), "processing", "evaluating"),
            ComplianceStatus.FAILED: (serializer_message(self, "status.compliance.failed", "Assessment failed"), "warning", "failed"),
            ComplianceStatus.UNKNOWN: (serializer_message(self, "status.compliance.unknown", "Assessment unknown"), "warning", "unknown"),
            ComplianceStatus.NOT_APPLICABLE: (
                serializer_message(self, "status.compliance.not_applicable", "Not applicable"),
                "default",
                "not_applicable",
            ),
        }
        counts = {key: 0 for key in status_meta}
        from apps.patch_mgmt.services.governance_convergence import project_target_assessment_statuses
        from apps.patch_mgmt.services.risk_service import compute_host_compliance_status

        projected_by_target = project_target_assessment_statuses(binding.target_id for binding in bindings)
        for binding in bindings:
            key = compute_host_compliance_status(
                binding.target,
                projected=projected_by_target.get(binding.target_id),
            )
            if key in counts:
                counts[key] += 1

        return [
            {"label": label, "count": counts[key], "color": color, "filter": filter_key}
            for key, (label, color, filter_key) in status_meta.items()
            if counts[key] > 0
        ]

    def get_archs(self, obj):
        from apps.patch_mgmt.models import LinuxPatchDetail, WindowsPatchDetail

        archs = set()
        prefetched = getattr(obj, "_prefetched_objects_cache", None)
        if prefetched is not None and "requirements" in prefetched:
            requirements = obj.requirements.all()
        else:
            requirements = obj.requirements.select_related("patch__windows_detail", "patch__linux_detail")
        for req in requirements:
            patch = req.patch
            if patch.os_type == "windows":
                try:
                    for arch in patch.windows_detail.architectures or []:
                        archs.add(arch)
                except WindowsPatchDetail.DoesNotExist:
                    pass
            else:
                try:
                    for arch in patch.linux_detail.architectures or []:
                        archs.add(arch)
                except LinuxPatchDetail.DoesNotExist:
                    pass
        return sorted(archs)

    def get_is_assessing(self, obj):
        return GovernanceTask.objects.filter(
            task_type=GovernanceTaskType.ASSESS,
            status__in=GovernanceTaskStatus.ACTIVE_STATES,
            risk_snapshot__contains=[{"baseline_id": obj.id}],
        ).exists()

    def get_can_assess(self, obj):
        return obj.requirements.exists() and self._operable_bindings(obj).exists() and not self.get_is_assessing(obj)

    def _operable_bindings(self, obj):
        queryset = obj.host_bindings.all() if hasattr(obj.host_bindings, "all") else obj.host_bindings
        request = getattr(self, "_context", {}).get("request")
        if request is None:
            return queryset
        from apps.patch_mgmt.services.target_access import target_access_scope

        return queryset.filter(target_id__in=target_access_scope(request).queryset("Operate").values("id"))

    def get_assess_disabled_reason(self, obj):
        if not obj.requirements.exists():
            return serializer_message(self, "error.baseline_no_requirements", "The baseline has no patch requirements")
        if not self._operable_bindings(obj).exists():
            return serializer_message(self, "error.baseline_no_targets", "The baseline has no bound targets")
        if self.get_is_assessing(obj):
            return serializer_message(self, "error.baseline_assessing", "The baseline is being assessed")
        return ""


class PatchBaselineDetailSerializer(PatchBaselineListSerializer):
    """基线详情序列化器（含要求清单）"""

    requirements = BaselineRequirementSerializer(many=True, read_only=True)

    class Meta(PatchBaselineListSerializer.Meta):
        fields = PatchBaselineListSerializer.Meta.fields + ["requirements"]


class HostBaselineBindingSerializer(PatchPermissionSerializer):
    """主机基线绑定序列化器"""

    target_name = serializers.CharField(source="target.name", read_only=True)
    target_ip = serializers.CharField(source="target.ip", read_only=True)
    baseline_name = serializers.CharField(source="baseline.name", read_only=True)
    permission_key = "patch_target"

    def get_permission(self, instance):
        return super().get_permission(instance.target)

    class Meta:
        model = HostBaselineBinding
        fields = [
            "id",
            "target",
            "target_name",
            "target_ip",
            "baseline",
            "baseline_name",
            "permission",
            "created_by",
            "created_at",
        ]
        read_only_fields = ["id", "created_by", "created_at"]


class BaselineSaveSerializer(serializers.Serializer):
    """基线主体与要求集的复合保存参数。"""

    name = serializers.CharField(max_length=128)
    os_type = serializers.ChoiceField(choices=OSType.CHOICES, required=False)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    patch_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=False)
    expected_updated_at = serializers.DateTimeField(required=False)

    def __init__(self, *args, creating=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["os_type"].required = creating
        self.fields["expected_updated_at"].required = not creating


class BaselineComplianceObjectsQuerySerializer(serializers.Serializer):
    """基线合规矩阵左侧对象列表参数。"""

    perspective = serializers.ChoiceField(choices=("host", "patch"), default="host")
    page = serializers.IntegerField(min_value=1, default=1)
    page_size = serializers.IntegerField(default=-1)

    def validate_page_size(self, value):
        if value == -1 or 1 <= value <= 100:
            return value
        raise serializers.ValidationError("page_size must be -1 or between 1 and 100")


class BaselineComplianceDetailsQuerySerializer(serializers.Serializer):
    """基线合规矩阵右侧选中对象明细参数。"""

    perspective = serializers.ChoiceField(choices=("host", "patch"), default="host")
    selected_id = serializers.IntegerField(min_value=1)
    page = serializers.IntegerField(min_value=1, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=100, default=20)
    search = serializers.CharField(required=False, allow_blank=True, max_length=128, default="")
    status = serializers.ChoiceField(
        required=False,
        allow_blank=True,
        choices=(
            RequirementAssessmentStatus.SATISFIED,
            RequirementAssessmentStatus.MISSING,
            RequirementAssessmentStatus.NOT_APPLICABLE,
            RequirementAssessmentStatus.UNKNOWN,
            "pending_confirm",
            "declined",
            ComplianceStatus.PENDING,
            ComplianceStatus.EVALUATING,
            ComplianceStatus.FAILED,
        ),
        default="",
    )
