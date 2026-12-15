# -- coding: utf-8 --
from apps.cmdb.collection.collect_plugin.base import CollectBase
from apps.cmdb.collection.collect_util import timestamp_gt_one_day_ago
from apps.cmdb.collection.plugins.base import AutoRegisterCollectionPluginMixin
from apps.cmdb.constants.constants import CollectPluginTypes


class IPAMDiscoveryCollectionPlugin(AutoRegisterCollectionPluginMixin, CollectBase):
    supported_task_type = CollectPluginTypes.IP
    supported_model_id = "ip"
    plugin_source = "community"
    priority = 10
    # Stargazer 会把 ip 模型输出为 ip_info_gauge；保留旧名兼容历史样本/测试数据。
    metric_names = ("ip_info_gauge", "ip_info", "ip_scan_info_gauge", "ip_scan_info")
    SCAN_METRIC_NAMES = ("ip_scan_info_gauge", "ip_scan_info")
    TASK_FORMAT_DATA_KEY = "__task_format_data__"
    _SCAN_OUTCOMES = {"no_targets", "probe_error", "no_reply", "ok"}
    _SCAN_METHODS = {"icmp", "tcp"}

    @property
    def _metrics(self):
        return list(self.metric_names)

    def format_data(self, data):
        self._ip_scan_samples = []
        for index_data in data.get("result", []):
            metric = index_data.get("metric", {})
            if metric.get("__name__") not in self._metrics:
                continue
            value = index_data.get("value", [])
            metric_time = value[0] if value else None
            if metric_time and not self.timestamp_gt:
                if timestamp_gt_one_day_ago(metric_time):
                    break
                self.timestamp_gt = True
            if metric.get("collect_status", "failed") == "failed":
                continue
            copied = dict(metric)
            if metric.get("__name__") in self.SCAN_METRIC_NAMES:
                self._ip_scan_samples.append((metric_time or 0, copied))
                continue
            self.collection_metrics_dict[metric["__name__"]].append(copied)

    @classmethod
    def _scan_count(cls, metric: dict, key: str) -> int:
        try:
            value = int(metric.get(key) or 0)
        except (TypeError, ValueError):
            return 0
        return value if value >= 0 else 0

    @classmethod
    def _scan_summary_from_metric(cls, metric: dict) -> dict:
        outcome = str(metric.get("scan_outcome") or "")
        method = str(metric.get("scan_method") or "")
        if outcome not in cls._SCAN_OUTCOMES or method not in cls._SCAN_METHODS:
            return {}
        summary = {
            "outcome": outcome,
            "scan_method": method,
            "target_count": cls._scan_count(metric, "target_count"),
            "alive_count": cls._scan_count(metric, "alive_count"),
            "probe_error_count": cls._scan_count(metric, "probe_error_count"),
        }
        error_type = str(metric.get("error_type") or "")
        if error_type.isidentifier() and len(error_type) <= 80:
            summary["error_type"] = error_type
        return summary

    def _latest_scan_summary(self) -> dict:
        samples = getattr(self, "_ip_scan_samples", [])
        if not samples:
            return {}
        _, metric = max(samples, key=lambda item: item[0])
        return self._scan_summary_from_metric(metric)

    def format_metrics(self):
        from apps.cmdb.services import ipam_discovery

        rows = []
        for metrics in self.collection_metrics_dict.values():
            rows.extend(metrics)
        scan_summary = self._latest_scan_summary()
        summary = ipam_discovery.apply_ip_discovery_vm_rows(
            self.get_collect_inst(),
            rows,
            snapshot_complete=self.snapshot_complete,
            scan_summary=scan_summary or None,
        )
        task_format = dict(summary.get("format_data") or {})
        if scan_summary:
            task_format["ip_scan_summary"] = scan_summary
        self.result[self.model_id] = []
        self.result[self.TASK_FORMAT_DATA_KEY] = task_format

    def run(self):
        """IP 发现任务由自定义回写负责落库；这里只向 MetricsCannula 返回空 metrics。

        任务详情所需的 add/update/association 摘要挂在 self.result 的保留键上，
        由 BaseCollect.run 合并进 format_data，不进入通用对比入库流程。
        """
        data = self.query_data()
        self._ip_scan_samples = []
        self.raw_data = data.get("result", [])
        self.format_data(data)
        self.format_metrics()
        return {self.model_id: []}
