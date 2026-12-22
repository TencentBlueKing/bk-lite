from django.core.management import BaseCommand

from apps.core.logger import node_logger as logger
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.management.utils import package_version_upload, validate_package_retention_options


class Command(BaseCommand):
    help = "controller 包文件初始化"

    def add_arguments(self, parser):
        parser.add_argument(
            "--os",
            type=str,
            help="操作系统类型",
            default="linux",
        )
        parser.add_argument(
            "--object",
            type=str,
            help="包对象",
            default="Controller",
        )
        parser.add_argument(
            "--pk_version",
            type=str,
            help="包版本号",
            default="",
        )
        parser.add_argument(
            "--file_path",
            type=str,
            help="文件路径",
            default="",
        )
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

    def handle(self, *args, **options):
        validate_package_retention_options(options)
        logger.info("controller 文件初始化开始！")

        package_version_upload("controller", options)

        logger.info("controller 文件初始化完成！")
