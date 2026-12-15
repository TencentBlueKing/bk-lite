from django.core.management import BaseCommand

from apps.cmdb.services.port_fingerprint import sync_builtin_port_fingerprints


class Command(BaseCommand):
    help = "同步内置端口指纹（可网段发现的配置采集对象监听口）"

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="仅统计，不写数据库")

    def handle(self, *args, **options):
        dry_run = bool(options["dry_run"])
        result = sync_builtin_port_fingerprints(dry_run=dry_run)
        if not dry_run:
            from apps.cmdb.services.startup_seed import SEED_PORT, mark_seed, port_catalog_fingerprint

            mark_seed(SEED_PORT, port_catalog_fingerprint())
        prefix = "DRY-RUN " if dry_run else ""
        self.stdout.write(
            self.style.SUCCESS(f"{prefix}端口指纹同步完成: 新增={result['created']}, " f"未变化={result['unchanged']}, 用户占用={result['skipped_user']}")
        )
