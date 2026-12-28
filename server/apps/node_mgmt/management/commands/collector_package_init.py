from django.core.management import BaseCommand

from apps.core.logger import node_logger as logger
from apps.node_mgmt.management.utils import add_package_upload_arguments, package_version_upload, validate_package_retention_options


class Command(BaseCommand):
    help = "collector 包文件初始化"

    def add_arguments(self, parser):
        add_package_upload_arguments(parser, default_object="")

    def handle(self, *args, **options):
        validate_package_retention_options(options)
        logger.info("collector 文件初始化开始！")

        package_version_upload("collector", options)

        logger.info("collector 文件初始化完成！")
