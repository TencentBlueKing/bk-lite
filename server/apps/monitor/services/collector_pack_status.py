"""监控插件采集器包状态：仅 Exporter 经 NATS 查询节点管理。"""

from apps.core.logger import monitor_logger as logger
from apps.rpc.node_mgmt import NodeMgmt


def _payload(applicable, status, collector, imported_package_version=""):
    return {
        "applicable": applicable,
        "status": status,
        "collector": collector,
        "imported_package_version": imported_package_version or "",
    }


def _pick_item(items, collector):
    if not isinstance(items, list):
        return None
    for item in items:
        if isinstance(item, dict) and item.get("name") == collector:
            return item
    return None


class CollectorPackStatusService:
    @staticmethod
    def get_status(plugin):
        collector = (plugin.collector or "").strip()
        collect_type = (plugin.collect_type or "").strip().lower()
        if collect_type != "exporter":
            return _payload(False, "not_applicable", collector)

        if not collector:
            return _payload(True, "missing", "")

        try:
            items = NodeMgmt().get_collector_pack_status([collector])
        except Exception as exc:
            logger.warning(
                "event=collector_pack_status_rpc_failed plugin_id=%s collector=%s failed_stage=nats_query error_type=%s",
                getattr(plugin, "id", None),
                collector,
                type(exc).__name__,
            )
            return _payload(True, "unknown", collector)

        item = _pick_item(items, collector)
        version = ""
        if isinstance(item, dict):
            version = item.get("imported_package_version") or ""
            if item.get("has_imported_package"):
                return _payload(True, "ready", collector, version)
        return _payload(True, "missing", collector, version)
