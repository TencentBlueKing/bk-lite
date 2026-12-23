import json
from pathlib import Path

from django.core.management import BaseCommand, CommandError
from django.db import transaction

from apps.core.logger import node_logger as logger
from apps.node_mgmt.models.sidecar import Collector, CollectorConfiguration, Node
from apps.node_mgmt.services.sidecar import Sidecar
from apps.node_mgmt.services.sidecar_cache import invalidate_node_configuration_etags
from apps.node_mgmt.utils.architecture import normalize_cpu_architecture
from apps.node_mgmt.utils.sidecar import format_tags_dynamic


class Command(BaseCommand):
    help = "按节点已登记或已上报架构重绑默认父配置"

    def add_arguments(self, parser):
        parser.add_argument("--node-id", action="append", dest="node_ids", default=[], help="指定节点ID，可重复传入")
        parser.add_argument("--dry-run", action="store_true", help="仅列出不一致项，不写入数据库")
        parser.add_argument("--record", help="写出改前记录的文件路径")
        parser.add_argument("--rollback", help="按改前记录回滚")

    def handle(self, *args, **options):
        rollback_path = options.get("rollback")
        if rollback_path:
            self._rollback(rollback_path)
            return

        nodes = list(self._target_nodes(options.get("node_ids") or []))
        mismatches = []
        for node in nodes:
            mismatches.extend(self._list_node_mismatches(node))

        self.stdout.write(f"mismatch_count={len(mismatches)}")
        for item in mismatches:
            self.stdout.write(
                "node_id={node_id} registered_cpu_architecture={registered_cpu_architecture} "
                "reported_cpu_architecture={reported_cpu_architecture} target_cpu_architecture={target_cpu_architecture} "
                "config_id={config_id} collector_name={collector_name} parent_collector_cpu_architecture={parent_collector_cpu_architecture}".format(
                    **item
                )
            )

        if options.get("dry_run"):
            self.stdout.write(self.style.SUCCESS("dry-run finished"))
            return

        record_path = options.get("record")
        if not record_path:
            raise CommandError("写入前必须通过 --record 指定改前记录路径")

        snapshot = self._snapshot(nodes, mismatches)
        Path(record_path).write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")

        rebound_count = 0
        failed_count = 0
        with transaction.atomic():
            for node in nodes:
                target_arch = self._target_architecture(node)
                if not target_arch:
                    continue
                if normalize_cpu_architecture(node.cpu_architecture) != target_arch:
                    node.cpu_architecture = target_arch
                    node.save(update_fields=["cpu_architecture", "updated_at"])
                result = Sidecar.rebind_default_parent_configs(node)
                rebound_count += len(result["rebound"])
                failed_count += len(result["failed"])

        logger.info(
            "event=repair_node_architecture_bindings_finished rebound_count=%s failed_count=%s mismatch_count=%s",
            rebound_count,
            failed_count,
            len(mismatches),
        )
        self.stdout.write(self.style.SUCCESS(f"apply finished: rebound={rebound_count} failed={failed_count} record={record_path}"))

    def _target_nodes(self, node_ids):
        queryset = Node.objects.all().order_by("id")
        if node_ids:
            queryset = queryset.filter(id__in=node_ids)
        return queryset.iterator()

    @staticmethod
    def _reported_architecture(node: Node) -> str:
        tags = node.tags if isinstance(node.tags, list) else []
        parsed = format_tags_dynamic(tags, [Sidecar.CPU_ARCHITECTURE_TAG])
        values = parsed.get(Sidecar.CPU_ARCHITECTURE_TAG, [])
        if not values:
            return ""
        return normalize_cpu_architecture(values[0])

    def _target_architecture(self, node: Node) -> str:
        return self._reported_architecture(node) or normalize_cpu_architecture(node.cpu_architecture)

    def _list_node_mismatches(self, node: Node) -> list[dict]:
        registered = normalize_cpu_architecture(node.cpu_architecture)
        reported = self._reported_architecture(node)
        target = reported or registered
        items = []
        configs = CollectorConfiguration.objects.filter(nodes=node, is_pre=True).select_related("collector")
        for config in configs:
            collector = config.collector
            collector_name = Sidecar.default_parent_collector_name(
                config.name,
                node.id,
                collector.name if collector else "",
            )
            if not collector_name or config.name != f"{collector_name}-{node.id}":
                continue
            if not collector:
                continue
            parent_arch = collector.cpu_architecture or ""
            if target and Sidecar.collector_architecture_matches_node(parent_arch, target):
                if registered == target:
                    continue
            items.append(
                {
                    "node_id": node.id,
                    "registered_cpu_architecture": registered or "",
                    "reported_cpu_architecture": reported or "",
                    "target_cpu_architecture": target or "",
                    "config_id": config.id,
                    "collector_name": collector_name,
                    "collector_id": config.collector_id,
                    "parent_collector_cpu_architecture": parent_arch or "legacy",
                    "config_template": config.config_template,
                }
            )
        if target and registered != target and not items:
            items.append(
                {
                    "node_id": node.id,
                    "registered_cpu_architecture": registered or "",
                    "reported_cpu_architecture": reported or "",
                    "target_cpu_architecture": target or "",
                    "config_id": "",
                    "collector_name": "",
                    "collector_id": "",
                    "parent_collector_cpu_architecture": "",
                    "config_template": "",
                }
            )
        return items

    def _snapshot(self, nodes, mismatches) -> dict:
        node_ids = [node.id for node in nodes]
        return {
            "nodes": [
                {
                    "node_id": node.id,
                    "cpu_architecture": node.cpu_architecture or "",
                }
                for node in nodes
            ],
            "configs": [
                {
                    "config_id": item["config_id"],
                    "node_id": item["node_id"],
                    "collector_id": item["collector_id"],
                    "collector_cpu_architecture": item["parent_collector_cpu_architecture"],
                    "config_template": item["config_template"],
                }
                for item in mismatches
                if item["config_id"]
            ],
            "node_ids": node_ids,
        }

    def _rollback(self, record_path: str):
        path = Path(record_path)
        if not path.exists():
            raise CommandError(f"改前记录不存在: {record_path}")
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        with transaction.atomic():
            for node_item in snapshot.get("nodes", []):
                Node.objects.filter(id=node_item["node_id"]).update(cpu_architecture=node_item.get("cpu_architecture") or "")
            for config_item in snapshot.get("configs", []):
                collector = Collector.objects.filter(id=config_item["collector_id"]).first()
                if not collector:
                    raise CommandError(f"回滚失败，采集器不存在: {config_item['collector_id']}")
                CollectorConfiguration.objects.filter(id=config_item["config_id"]).update(collector=collector)
        invalidate_node_configuration_etags([item["node_id"] for item in snapshot.get("nodes", [])])
        logger.info(
            "event=repair_node_architecture_bindings_rolled_back node_count=%s config_count=%s",
            len(snapshot.get("nodes", [])),
            len(snapshot.get("configs", [])),
        )
        self.stdout.write(self.style.SUCCESS("rollback finished"))
