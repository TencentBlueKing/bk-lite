from django.core.management import BaseCommand, CommandError

from apps.cmdb.services.model_identifier_rename import rename_builtin_identifiers
from apps.core.logger import cmdb_logger as logger


class Command(BaseCommand):
    help = "纠正内置模型/分类标识符拼写（harware/physcial_server/qcloud_plusar_cluster）的存量图数据迁移；默认仅评估，不写库"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="实际执行迁移（默认只输出影响面）")

    def handle(self, *args, **options):
        apply = bool(options.get("apply"))
        result = rename_builtin_identifiers(apply=apply)
        if not apply:
            self.stdout.write(self.style.WARNING("DRY-RUN：未写库。确认无误后加 --apply 执行。"))
        else:
            self.stdout.write(self.style.SUCCESS("已执行标识符迁移。"))
        self.stdout.write(f"影响面: {result['counts']}")
        logger.info("cmdb_rename_identifiers apply=%s result=%s", apply, result)
        if apply and result.get("applied") is not True:
            raise CommandError("迁移未成功完成")
