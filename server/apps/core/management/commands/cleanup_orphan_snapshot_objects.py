from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import router
from django.utils import timezone


class Command(BaseCommand):
    help = "清理 monitor/log 快照字段在 MinIO 中遗留的历史孤儿对象"

    TARGETS = {"monitor": "MonitorAlertMetricSnapshot", "log": "AlertSnapshot"}

    def add_arguments(self, parser):
        parser.add_argument(
            "--target",
            choices=[*self.TARGETS, "all"],
            default="all",
            help="默认扫描所有已安装的快照模块，单模块删除须明确指定目标",
        )
        parser.add_argument(
            "--delete",
            action="store_true",
            help="执行实际删除；默认仅 dry-run 统计",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=20,
            help="展示前 N 个孤儿对象样本，默认 20",
        )

    def handle(self, *args, **options):
        target = options["target"]
        should_delete = options["delete"]
        sample_limit = max(options["limit"], 0)

        # 删除前先解析全部模型，避免缺少第二个模块时只执行了一半。
        keys = self.TARGETS if target == "all" else [target]
        targets = []
        for key in keys:
            if not apps.is_installed(f"apps.{key}"):
                if should_delete or target != "all":
                    raise CommandError(f"未安装 {key}，请用 --target 指定已安装的快照模块")
                continue
            targets.append({"label": f"{key} snapshot", "model": apps.get_model(key, self.TARGETS[key]), "field_name": "snapshots"})
        if not targets:
            raise CommandError("未安装监控或日志快照模块")

        summaries = []
        for config in targets:
            summary = self._scan_target(config, should_delete=should_delete, sample_limit=sample_limit)
            summaries.append(summary)
            self._print_summary(summary, should_delete=should_delete)

        total_orphans = sum(item["orphan_count"] for item in summaries)
        total_bytes = sum(item["orphan_bytes"] for item in summaries)
        deleted_count = sum(item["deleted_count"] for item in summaries)

        footer = (
            f"完成 {'删除' if should_delete else '扫描'}: orphan_count={total_orphans}, orphan_bytes={total_bytes}, deleted_count={deleted_count}"
        )
        self.stdout.write(self.style.SUCCESS(footer))

    def _scan_target(self, config, *, should_delete, sample_limit):
        model = config["model"]
        field_name = config["field_name"]
        field = model._meta.get_field(field_name)
        storage = field.storage
        using = router.db_for_read(model)
        scan_started_at = timezone.now()
        live_paths = self._fetch_live_paths(model, field, using)
        prefix = f"{model.__name__.lower()}_"

        summary = {
            "label": config["label"],
            "bucket": storage.bucket,
            "prefix": prefix,
            "live_count": len(live_paths),
            "scanned_count": 0,
            "orphan_count": 0,
            "orphan_bytes": 0,
            "deleted_count": 0,
            "samples": [],
        }
        pending_deletes = []

        for obj in storage.client.list_objects(storage.bucket, recursive=True):
            object_name = obj.object_name
            if not self._matches_prefix(object_name, prefix):
                continue

            summary["scanned_count"] += 1
            if object_name in live_paths:
                continue

            last_modified = getattr(obj, "last_modified", None)
            if self._created_during_scan(last_modified, scan_started_at):
                continue

            summary["orphan_count"] += 1
            summary["orphan_bytes"] += obj.size

            if len(summary["samples"]) < sample_limit:
                summary["samples"].append({"path": object_name, "size": obj.size})

            if should_delete:
                pending_deletes.append(object_name)

        if should_delete and pending_deletes:
            live_paths = self._fetch_live_paths(model, field, using)
            for object_name in pending_deletes:
                if object_name in live_paths:
                    continue
                storage.delete(object_name)
                summary["deleted_count"] += 1

        return summary

    def _fetch_live_paths(self, model, field, using):
        live_paths = set()
        values = model.objects.using(using).values_list(field.attname, flat=True)
        for value in values:
            if isinstance(value, str) and value:
                live_paths.add(value)
        return live_paths

    @staticmethod
    def _created_during_scan(last_modified, scan_started_at):
        if last_modified is None:
            return False
        left = last_modified
        right = scan_started_at
        try:
            if timezone.is_aware(left) != timezone.is_aware(right):
                tz = timezone.get_current_timezone()
                if not timezone.is_aware(left):
                    left = timezone.make_aware(left, tz)
                if not timezone.is_aware(right):
                    right = timezone.make_aware(right, tz)
            return left >= right
        except (TypeError, AttributeError, ValueError, OverflowError):
            return False

    @staticmethod
    def _matches_prefix(object_name, prefix):
        return object_name.rsplit("/", 1)[-1].startswith(prefix)

    def _print_summary(self, summary, *, should_delete):
        action = "DELETE" if should_delete else "DRY-RUN"
        self.stdout.write(
            self.style.SUCCESS(
                f"[{action}] {summary['label']} bucket={summary['bucket']} prefix={summary['prefix']} "
                f"live={summary['live_count']} scanned={summary['scanned_count']} "
                f"orphans={summary['orphan_count']} orphan_bytes={summary['orphan_bytes']} "
                f"deleted={summary['deleted_count']}"
            )
        )

        for sample in summary["samples"]:
            self.stdout.write(f"  sample orphan: {sample['path']} ({sample['size']} bytes)")
