"""手工 Windows 补丁写入模块。

对外只暴露“新增”与“编辑”两个接口，元数据、文件、就绪状态和
存储失败恢复由模块内部统一编排。
"""

from rest_framework import serializers

from apps.patch_mgmt.constants import OSType, PackageStatus
from apps.patch_mgmt.exceptions import PatchBusinessError
from apps.patch_mgmt.models import Patch, WindowsPatchDetail
from apps.patch_mgmt.serializers.patch import PatchListSerializer
from apps.patch_mgmt.services.windows_package import (
    WindowsPackageError,
    WindowsPackageStorageError,
    attach_missing_windows_package,
    prepare_windows_package,
    replace_failed_windows_package,
    store_windows_package,
)
from apps.patch_mgmt.services.windows_supersedence import catalog_index_for_assessment, ensure_update_ids


class ManualWindowsPatchStorageFailure(Exception):
    def __init__(self, patch: Patch, detail: str):
        super().__init__(detail)
        self.patch = patch
        self.detail = detail


def _validated_serializer(*, metadata, context, instance=None) -> PatchListSerializer:
    serializer = PatchListSerializer(
        instance,
        data=metadata,
        context=context,
    )
    serializer.is_valid(raise_exception=True)
    os_type = serializer.validated_data.get(
        "os_type",
        getattr(instance, "os_type", None),
    )
    if os_type != OSType.WINDOWS:
        raise PatchBusinessError(
            "manual_windows_only",
            "Combined file writes only support manual Windows patches",
            field="os_type",
        )
    return serializer


def _declared_dotnet_version(metadata) -> str:
    windows_detail = metadata.get("windows_detail")
    if not isinstance(windows_detail, dict):
        return ""
    declared = windows_detail.pop("package_dotnet_version", "")
    return "" if declared is None else str(declared)


def _prepare_file(uploaded_file):
    try:
        return prepare_windows_package(uploaded_file)
    except WindowsPackageError as exc:
        raise serializers.ValidationError({"file": str(exc)}) from exc


def _store_prepared_package(save, patch, uploaded_file, prepared, declared_dotnet_version) -> Patch:
    try:
        save(
            patch,
            uploaded_file,
            prepared=prepared,
            declared_dotnet_version=declared_dotnet_version,
        )
    except WindowsPackageStorageError as exc:
        raise ManualWindowsPatchStorageFailure(patch, str(exc)) from exc
    except WindowsPackageError as exc:
        raise PatchBusinessError(exc.code, exc.default, params=exc.params, field="file") from exc
    _record_update_ids(patch)
    return patch


def create_manual_windows_patch(*, metadata, uploaded_file, context) -> Patch:
    """校验元数据和文件后创建补丁，成功返回已就绪记录。"""
    if uploaded_file is None:
        raise PatchBusinessError(
            "patch_file_type",
            "Select an MSU or CAB patch package",
            field="file",
        )

    declared_dotnet_version = _declared_dotnet_version(metadata)
    serializer = _validated_serializer(metadata=metadata, context=context)
    prepared = _prepare_file(uploaded_file)
    patch = serializer.save(pkg_status=PackageStatus.DOWNLOADING)
    return _store_prepared_package(store_windows_package, patch, uploaded_file, prepared, declared_dotnet_version)


def _record_update_ids(patch: Patch) -> None:
    detail = WindowsPatchDetail.objects.filter(patch=patch).first()
    if detail is None:
        return
    ensure_update_ids(detail, catalog_index_for_assessment(), allow_lookup=True)


def update_manual_windows_patch(
    *,
    patch: Patch,
    metadata,
    uploaded_file,
    context,
) -> Patch:
    """更新元数据；上次上传失败时，在同一次请求中替换文件。"""
    declared_dotnet_version = _declared_dotnet_version(metadata)
    serializer = _validated_serializer(
        metadata=metadata,
        context=context,
        instance=patch,
    )

    prepared = None
    try:
        has_package_file = bool(patch.windows_detail.package_file)
    except Exception:
        has_package_file = False
    needs_package = patch.pkg_status == PackageStatus.DOWNLOAD_FAILED or not has_package_file
    if patch.pkg_status == PackageStatus.DOWNLOAD_FAILED and uploaded_file is None:
        raise PatchBusinessError(
            "retry_patch_file",
            "The previous upload failed; select an MSU or CAB patch package again",
            field="file",
        )
    if uploaded_file is not None and not needs_package:
        raise PatchBusinessError(
            "replace_failed_only",
            "Only patches with a failed upload may replace the file",
            field="file",
        )
    if uploaded_file is not None:
        prepared = _prepare_file(uploaded_file)

    patch = serializer.save()
    from apps.patch_mgmt.services.requirement_decision import invalidate_decisions_for_patch

    invalidate_decisions_for_patch(patch.id)
    if uploaded_file is None:
        _record_update_ids(patch)
        return patch

    save = replace_failed_windows_package if patch.pkg_status == PackageStatus.DOWNLOAD_FAILED else attach_missing_windows_package
    return _store_prepared_package(save, patch, uploaded_file, prepared, declared_dotnet_version)
