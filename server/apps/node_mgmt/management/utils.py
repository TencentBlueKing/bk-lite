from pathlib import Path

from django.core.files import File
from django.core.management.base import CommandError

from apps.core.logger import node_logger as logger
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.models import PackageVersion
from apps.node_mgmt.services.package import PackageService
from apps.node_mgmt.services.package_retention import run_retention


def add_package_upload_arguments(parser, *, default_object: str):
    parser.add_argument("--os", type=str, help="操作系统类型", default="linux")
    parser.add_argument("--object", type=str, help="包对象", default=default_object)
    parser.add_argument("--pk_version", type=str, help="包版本号", default="")
    parser.add_argument("--file_path", type=str, help="文件路径", default="")
    parser.add_argument(
        "--cpu_architecture",
        type=str,
        choices=[NodeConstants.X86_64_ARCH, NodeConstants.ARM64_ARCH],
        default=NodeConstants.X86_64_ARCH,
        help="CPU架构",
    )
    parser.add_argument("--force-upload", action="store_true", help="即使版本记录已存在也重新上传对象")
    parser.add_argument("--keep-versions", type=int, default=None, help="上传结束后只保留该组最近 N 个系统版本")
    parser.add_argument("--dry-run", action="store_true", help="只打印清理计划，必须与 --keep-versions 同时使用")


def validate_package_retention_options(options):
    keep_versions = options.get("keep_versions")
    dry_run = bool(options.get("dry_run", False))
    if dry_run and keep_versions is None:
        raise CommandError("--dry-run 必须与 --keep-versions 同时使用")
    if keep_versions is not None and keep_versions < 1:
        raise CommandError("--keep-versions 必须是正整数")


def _retain_if_requested(_type, options, current_package_id):
    keep_versions = options.get("keep_versions")
    if keep_versions is None or not current_package_id:
        return
    run_retention(
        _type,
        options["os"],
        options.get("cpu_architecture", ""),
        options["object"],
        keep_versions,
        current_package_id,
        bool(options.get("dry_run", False)),
    )


def package_version_upload(_type, options):
    _os = options["os"]
    _object = options["object"]
    cpu_architecture = options.get("cpu_architecture", "")
    version = options["pk_version"]
    file_path = options["file_path"]
    force_upload = options.get("force_upload", False)

    if not (_object and version and file_path):
        logger.error("object, version, file_path 不能为空")
        return

    path_obj = Path(file_path)
    file_name = path_obj.name

    data = {
        "os": _os,
        "cpu_architecture": cpu_architecture,
        "type": _type,
        "object": _object,
        "version": version,
        "name": file_name,
        "created_by": "system",
        "updated_by": "system",
    }

    pk_v = PackageVersion.objects.filter(os=_os, cpu_architecture=cpu_architecture, object=_object, version=version).first()
    if pk_v and not force_upload:
        logger.warning(
            "包版本已存在，跳过上传 package_type=%s os=%s cpu_architecture=%s object=%s version=%s",
            _type,
            _os,
            cpu_architecture,
            _object,
            version,
        )
        _retain_if_requested(_type, options, pk_v.pk)
        return

    # upload_file 自己落库。覆盖已有版本时必须传入 existing_package，
    # 否则 _reserve_pending 会再插入同一唯一键。
    # 不传 description / 覆盖时不传 updated_by，避免把已有描述和更新人写成空或 system。
    upload_data = data
    if pk_v is not None:
        upload_data = {key: value for key, value in data.items() if key != "updated_by"}

    # Keep controller packages on disk while JetStream uploads them in chunks.
    # These packages can exceed 1 GB, so materializing the whole file here can
    # exhaust the management process before the upload starts.
    with path_obj.open("rb") as source_file:
        uploaded = PackageService.upload_file(
            File(source_file, name=file_name),
            upload_data,
            existing_package=pk_v,
        )

    current_package_id = getattr(uploaded, "pk", None)
    if pk_v:
        pk_v.name = file_name
        pk_v.save(update_fields=["name", "updated_at"])
        logger.info(f"{_type} 版本对象已覆盖上传")
        _retain_if_requested(_type, options, current_package_id or pk_v.pk)
        return data

    _retain_if_requested(_type, options, current_package_id)
    return data
