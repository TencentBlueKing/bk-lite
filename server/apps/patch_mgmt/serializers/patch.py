"""补丁库序列化器"""

import re

from django.db import transaction
from rest_framework import serializers

from apps.patch_mgmt.constants import PackageManagerType
from apps.patch_mgmt.models import LinuxPatchDetail, Patch, WindowsPatchDetail
from apps.patch_mgmt.serializers.permission import PatchPermissionSerializer
from apps.patch_mgmt.services.patch_origin import source_details_for_patch, source_type_for_patch
from apps.patch_mgmt.services.windows_versions import catalog_build_for_product
from apps.patch_mgmt.utils.architecture import X86_64, UnsupportedArchitecture, normalize_architectures, validate_os_architecture
from apps.patch_mgmt.utils.i18n import serializer_message


class WindowsPatchDetailSerializer(serializers.ModelSerializer):
    """Windows 补丁详情序列化器（支持读写）"""

    def validate_architectures(self, values):
        try:
            normalized = [validate_os_architecture("windows", value, allow_blank=False) for value in values]
            return list(dict.fromkeys(normalized))
        except UnsupportedArchitecture as exc:
            raise serializers.ValidationError(
                serializer_message(
                    self,
                    "error.unsupported_architecture",
                    "Windows currently supports x86_64 only",
                )
            ) from exc

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if not attrs.get("architectures"):
            attrs["architectures"] = [X86_64]
        return attrs

    class Meta:
        model = WindowsPatchDetail
        fields = ["kb_number", "product_list", "architectures", "ms_bulletin"]
        extra_kwargs = {"kb_number": {"validators": []}}


class LinuxPatchDetailSerializer(serializers.ModelSerializer):
    """Linux 补丁详情序列化器（支持读写）"""

    repo_type = serializers.CharField(required=False, allow_blank=True)

    def validate_repo_type(self, value):
        repo_type = PackageManagerType.normalize(value)
        valid_values = {choice[0] for choice in PackageManagerType.CHOICES}
        if repo_type not in valid_values:
            raise serializers.ValidationError(serializer_message(self, "error.invalid_choice", "Not a valid choice."))
        return repo_type

    def validate_architectures(self, values):
        try:
            return normalize_architectures(values)
        except UnsupportedArchitecture as exc:
            raise serializers.ValidationError(
                serializer_message(self, "error.unsupported_architecture", "Only x86_64 and ARM64 are supported")
            ) from exc

    class Meta:
        model = LinuxPatchDetail
        fields = [
            "pkg_name",
            "pkg_version",
            "packages",
            "distro_name",
            "os_version_range",
            "architectures",
            "repo_type",
        ]
        read_only_fields = ["packages"]


class PatchListSerializer(PatchPermissionSerializer):
    """补丁列表序列化器

    列表即返回 windows_detail/linux_detail（KB/产品/架构、包版本/系统版本/repo 类型等），
    使补丁库表格无需逐行再查详情即可展示这些字段；viewset 已 select_related 避免 N+1。
    同时支持在 create/update 时传入 windows_detail/linux_detail 一并保存。
    """

    os_type_display = serializers.CharField(source="get_os_type_display", read_only=True)
    patch_type_display = serializers.CharField(source="get_patch_type_display", read_only=True)
    severity_display = serializers.CharField(source="get_severity_display", read_only=True)
    pkg_status_display = serializers.CharField(source="get_pkg_status_display", read_only=True)
    windows_detail = WindowsPatchDetailSerializer(required=False, allow_null=True)
    linux_detail = LinuxPatchDetailSerializer(required=False, allow_null=True)
    sources = serializers.PrimaryKeyRelatedField(many=True, read_only=True)
    source_type = serializers.SerializerMethodField()
    source_details = serializers.SerializerMethodField()
    baseline_requirement_count = serializers.SerializerMethodField()
    package_info = serializers.SerializerMethodField()
    permission_key = "patch"
    global_shared = True

    class Meta:
        model = Patch
        fields = [
            "id",
            "title",
            "os_type",
            "os_type_display",
            "patch_type",
            "patch_type_display",
            "severity",
            "severity_display",
            "pkg_status",
            "pkg_status_display",
            "cve_list",
            "applicable_scope",
            "sources",
            "source_type",
            "source_details",
            "package_info",
            "windows_detail",
            "linux_detail",
            "released_at",
            "last_synced_at",
            "team",
            "team_name",
            "permission",
            "created_by",
            "created_at",
            "updated_at",
            "baseline_requirement_count",
        ]
        read_only_fields = ["id", "last_synced_at", "created_by", "created_at", "updated_at"]

    def get_source_type(self, obj):
        return source_type_for_patch(obj)

    def get_source_details(self, obj):
        return source_details_for_patch(obj)

    def get_baseline_requirement_count(self, obj):
        annotated = getattr(obj, "_baseline_requirement_count", None)
        if annotated is not None:
            return annotated
        return obj.baseline_requirements.count()

    def get_package_info(self, obj):
        if obj.os_type != "windows":
            return None
        try:
            detail = obj.windows_detail
        except WindowsPatchDetail.DoesNotExist:
            return None
        if not detail.package_original_name:
            return None
        return {
            "file_name": detail.package_original_name,
            "file_size": detail.package_size,
            "sha256": detail.package_sha256,
            "extension": detail.package_extension,
            "dotnet_version": detail.package_dotnet_version,
        }

    def validate(self, attrs):
        attrs = super().validate(attrs)
        os_type = attrs.get("os_type", getattr(self.instance, "os_type", None))
        linux_detail = attrs.get("linux_detail")
        if os_type == "linux" and (self.instance is None or linux_detail is not None):
            existing = None
            if self.instance is not None:
                try:
                    existing = self.instance.linux_detail
                except LinuxPatchDetail.DoesNotExist:
                    pass
            values = {
                "pkg_name": getattr(existing, "pkg_name", ""),
                "pkg_version": getattr(existing, "pkg_version", ""),
                "distro_name": getattr(existing, "distro_name", ""),
                "os_version_range": getattr(existing, "os_version_range", ""),
                "architectures": getattr(existing, "architectures", []),
                "repo_type": getattr(existing, "repo_type", ""),
            }
            if linux_detail:
                values.update(linux_detail)
            labels = {
                "pkg_name": "包名",
                "pkg_version": "包版本",
                "distro_name": "发行版",
                "os_version_range": "系统版本范围",
                "architectures": "架构",
                "repo_type": "包管理器",
            }
            missing = [label for field, label in labels.items() if not values.get(field)]
            existing_complete = existing is not None and all(getattr(existing, field, None) for field in labels)
            # 新建补丁和原本完整的补丁必须保持元数据完整；历史不完整记录允许
            # 继续编辑，评估时会安全归为 unknown，避免升级后突然无法维护旧数据。
            if missing and (self.instance is None or existing is None or existing_complete):
                raise serializers.ValidationError(
                    {
                        "linux_detail": serializer_message(
                            self,
                            "error.linux_metadata_missing",
                            "Linux 补丁元数据缺少：{fields}",
                            fields=", ".join(missing),
                        )
                    }
                )
        windows_detail = attrs.get("windows_detail")
        if os_type != "windows" or windows_detail is None:
            return attrs

        raw_kb = str(windows_detail.get("kb_number") or "").strip()
        match = re.fullmatch(r"(?i:KB)(\d+)", raw_kb)
        if not match:
            raise serializers.ValidationError(
                {
                    "windows_detail": {
                        "kb_number": serializer_message(
                            self,
                            "error.invalid_kb_number",
                            "KB number must start with KB followed by digits",
                        )
                    }
                }
            )

        kb_number = f"KB{match.group(1)}"
        duplicate = WindowsPatchDetail.objects.filter(kb_number__iexact=kb_number)
        if self.instance:
            duplicate = duplicate.exclude(patch=self.instance)
        if duplicate.exists():
            raise serializers.ValidationError(
                {
                    "windows_detail": {
                        "kb_number": serializer_message(
                            self,
                            "error.duplicate_kb",
                            "{kb} already exists and cannot be created again",
                            kb=kb_number,
                        )
                    }
                }
            )
        windows_detail["kb_number"] = kb_number
        products = windows_detail.get("product_list") or []
        if not isinstance(products, list):
            raise serializers.ValidationError(
                {
                    "windows_detail": {
                        "product_list": serializer_message(
                            self,
                            "error.invalid_windows_version",
                            "Applicable version must be a list",
                        )
                    }
                }
            )
        catalog_products = [str(item) for item in products if catalog_build_for_product(str(item))]
        if len(catalog_products) > 1:
            raise serializers.ValidationError(
                {
                    "windows_detail": {
                        "product_list": serializer_message(
                            self,
                            "error.multiple_windows_versions",
                            "A Windows patch package applies to only one Windows Server version",
                        )
                    }
                }
            )
        return attrs

    def create(self, validated_data):
        windows_detail_data = validated_data.pop("windows_detail", None)
        linux_detail_data = validated_data.pop("linux_detail", None)
        patch = super().create(validated_data)
        self._save_detail(patch, windows_detail_data, linux_detail_data)
        return patch

    def update(self, instance, validated_data):
        windows_detail_data = validated_data.pop("windows_detail", None)
        linux_detail_data = validated_data.pop("linux_detail", None)
        patch = super().update(instance, validated_data)
        self._save_detail(patch, windows_detail_data, linux_detail_data)
        return patch

    def _save_detail(self, patch, windows_detail_data, linux_detail_data):
        if patch.os_type == "windows" and windows_detail_data:
            existing = WindowsPatchDetail.objects.filter(patch=patch).first()
            new_kb = str(windows_detail_data.get("kb_number") or "").strip().upper()
            if existing and new_kb and str(existing.kb_number or "").strip().upper() != new_kb:
                windows_detail_data = {**windows_detail_data, "update_ids": []}
            WindowsPatchDetail.objects.update_or_create(patch=patch, defaults=windows_detail_data)
        if patch.os_type == "linux" and linux_detail_data:
            with transaction.atomic():
                detail = LinuxPatchDetail.objects.select_for_update().filter(patch=patch).first()
                defaults = dict(linux_detail_data)
                if detail is not None and detail.packages:
                    packages = [dict(item) if isinstance(item, dict) else item for item in detail.packages]
                    if packages and isinstance(packages[0], dict):
                        packages[0]["name"] = defaults.get("pkg_name", detail.pkg_name)
                        packages[0]["version"] = defaults.get("pkg_version", detail.pkg_version)
                        defaults["packages"] = packages
                LinuxPatchDetail.objects.update_or_create(patch=patch, defaults=defaults)


class PatchDetailSerializer(PatchListSerializer):
    """补丁详情序列化器"""

    class Meta(PatchListSerializer.Meta):
        fields = PatchListSerializer.Meta.fields + [
            "applicable_rules",
            "dependency_ids",
            "replacement_ids",
            "updated_by",
            "updated_at",
        ]


class PatchBatchDeleteSerializer(serializers.Serializer):
    """批量删除补丁入参。"""

    ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        allow_empty=False,
        max_length=500,
    )

    def validate_ids(self, value):
        return list(dict.fromkeys(value))
