from django.core.management import BaseCommand

from apps.cmdb.services.process_fingerprint import sync_builtin_process_fingerprints


class Command(BaseCommand):
    help = "同步内置进程指纹（可网段发现的配置采集对象）"

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="仅统计，不写数据库")

    def handle(self, *args, **options):
        dry_run = bool(options["dry_run"])
        result = sync_builtin_process_fingerprints(dry_run=dry_run)
        if not dry_run:
            from apps.cmdb.services.startup_seed import SEED_PROCESS, mark_seed, process_catalog_fingerprint

            mark_seed(SEED_PROCESS, process_catalog_fingerprint())
        prefix = "DRY-RUN " if dry_run else ""
        self.stdout.write(
            self.style.SUCCESS(f"{prefix}进程指纹同步完成: 新增={result['created']}, " f"未变化={result['unchanged']}, 用户占用={result['skipped_user']}")
        )
