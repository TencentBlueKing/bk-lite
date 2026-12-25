# -- coding: utf-8 --
# @File: base.py
# @Time: 2025/3/25 17:15
# @Author: windyzhao
import re
from abc import ABCMeta, abstractmethod
from datetime import datetime, timezone

from apps.cmdb.collection.collect_util import timestamp_gt_one_day_ago
from apps.cmdb.collection.query_vm import Collection
from apps.cmdb.models import CollectModels
from apps.core.logger import cmdb_logger as logger


def is_failed_vm_metric(row):
    """识别仅用于原始详情展示、不能进入 CMDB 计算的失败指标。"""
    metric = row.get("metric", {}) if isinstance(row, dict) else {}
    return str(metric.get("collect_status", "")).lower() == "failed" or bool(metric.get("cmdb_collect_error")) or bool(metric.get("collect_error"))


class CollectBase(metaclass=ABCMeta):
    """标准化指标；清理统一由任务策略、来源归属和完整快照判定。"""

    _MODEL_ID = None  # 插件根模型标识，不用于决定是否清理子模型

    def __init__(self, inst_name, inst_id, task_id, *args, collect_inst=None, **kwargs):
        self._collect_inst = collect_inst
        self.inst_id = inst_id
        self.task_id = task_id
        self.inst_name = inst_name
        self._instance_id = f"cmdb_{self.task_id}"
        self.round_ts = kwargs.pop("round_ts", None)
        self.round_completed_at = kwargs.pop("round_completed_at", None)
        self.snapshot_complete = kwargs.pop("snapshot_complete", None)
        if self.round_ts is None and collect_inst is not None:
            self.round_ts = getattr(collect_inst, "_sync_round_ts", None)
        if self.round_completed_at is None and collect_inst is not None:
            self.round_completed_at = getattr(collect_inst, "_sync_round_completed_at", None)
        if self.snapshot_complete is None and collect_inst is not None:
            self.snapshot_complete = getattr(collect_inst, "_sync_snapshot_complete", None)
        if not self.inst_name:
            self.inst_name = self._resolve_inst_name_from_task() or self.inst_name
        assert self.check_metrics(), "请定义_metrics"
        from apps.cmdb.services.pc_discovery import pc_metric_aliases

        self.collection_metrics_dict = pc_metric_aliases(self._metrics)
        try:
            # [T, C] 已由 VM 查询限定时，该轮次可能是恢复窗口内的历史快照，
            # 不能再用“距当前时间超过一天”把它丢弃。
            self.timestamp_gt = (
                self.round_ts is not None and self.round_completed_at is not None and float(self.round_completed_at) >= float(self.round_ts)
            )
        except (TypeError, ValueError):
            self.timestamp_gt = False
        self.asso = "assos"
        self.result = {}
        self.raw_data = []

    def _resolve_inst_name_from_task(self) -> str:
        task_inst_data = self.get_collect_inst().instances
        # 多实例任务没有单一 inst_name；回填第一台会让后续主机/组件全部挂到同一 CI。
        if not isinstance(task_inst_data, list) or len(task_inst_data) != 1:
            return ""
        first_item = task_inst_data[0]
        if not isinstance(first_item, dict):
            return ""
        return str(first_item.get("inst_name") or "")

    @property
    @abstractmethod
    def _metrics(self):
        """指标名称"""
        raise NotImplementedError

    def check_metrics(self):
        return hasattr(self, "_metrics")

    def _accept_sample_time(self, timestamp):
        """只检查首个候选样本。已有轮次时间边界或已通过检查时，保留后续历史样本。"""
        if self.timestamp_gt:
            return True
        if timestamp_gt_one_day_ago(timestamp):
            return False
        self.timestamp_gt = True
        return True

    def _metric_samples(self, rows, *, require_success):
        for row in rows:
            metric = row["metric"]
            name = metric["__name__"]
            sample = row["value"]
            timestamp, value = sample[0], sample[1]
            if not self._accept_sample_time(timestamp):
                break
            if require_success and metric.get("collect_status", "failed") == "failed":
                continue
            yield name, value, metric

    def _group_metric_samples(self, rows, *, require_success):
        for name, value, metric in self._metric_samples(rows, require_success=require_success):
            sample = dict(index_key=name, index_value=value, **metric)
            self.collection_metrics_dict[name].append(sample)

    @abstractmethod
    def format_data(self, data):
        """格式化数据"""
        raise NotImplementedError

    @abstractmethod
    def format_metrics(self):
        """格式化指标"""
        raise NotImplementedError

    def prom_sql(self):
        from apps.cmdb.services.pc_discovery import vm_query_metric_name

        names = [vm_query_metric_name(metric) for metric in self._metrics]
        if not names:
            return ""
        if len(names) == 1:
            return "{}{{instance_id='{}'}}".format(names[0], self._instance_id)
        # VictoriaMetrics 把 (A or B)[短窗口] 当成隐式子查询，完成轮次窗口会得到空结果。
        pattern = "|".join(re.escape(name) for name in names)
        return f"{{__name__=~\"^({pattern})$\",instance_id='{self._instance_id}'}}"

    def get_collect_inst(self):
        if self._collect_inst is not None:
            return self._collect_inst
        instance = CollectModels.objects.get(id=self.task_id)
        return instance

    @property
    def model_id(self):
        instance = self.get_collect_inst()
        return instance.model_id

    def query_data(self):
        """查询数据"""
        sql = self.prom_sql()
        collection = Collection()
        if self.round_ts is None:
            data = collection.query(sql)
        else:
            data = collection.query(
                sql,
                min_timestamp=self.round_ts,
                max_timestamp=self.round_completed_at,
            )
        return data.get("data", [])

    def run(self):
        """执行"""
        data = self.query_data()
        # 原始详情保留失败指标，CMDB 计算只处理成功返回的数据。
        self.raw_data = list(data.get("result", []))
        if any(is_failed_vm_metric(row) for row in self.raw_data):
            self.snapshot_complete = False
        success_data = dict(data)
        success_data["result"] = [row for row in self.raw_data if not is_failed_vm_metric(row)]
        self.format_data(success_data)
        if self._collects_pc():
            # 企业插件按字面量 pc_info 分桶，认不出 VM 里的 pc_info_gauge。
            # 这里直接用查询结果对账，缺完成标记时仍写入已上报的 PC。
            self._write_pc_snapshots(success_data["result"])
        else:
            self.format_metrics()
        return self.result

    def _collects_pc(self) -> bool:
        from apps.cmdb.services.pc_discovery import PC_QUERY_METRIC_NAMES

        names = {str(name) for name in self._metrics}
        return bool(names.intersection(PC_QUERY_METRIC_NAMES) or names.intersection(PC_QUERY_METRIC_NAMES.values()))

    def _write_pc_snapshots(self, result_rows):
        from apps.cmdb.services.pc_discovery import reconcile_pc_vm_result

        format_data = reconcile_pc_vm_result(
            self.get_collect_inst(),
            result_rows,
            reader_factory=getattr(self, "round_metadata_reader_factory", None),
        )
        task_key = getattr(self, "TASK_FORMAT_DATA_KEY", "__task_format_data__")
        self.result[task_key] = format_data

    @staticmethod
    def convert_datetime_format(time_str):
        if not time_str:
            return ""
        try:
            # 解析为 datetime 对象
            dt = datetime.strptime(time_str, "%Y-%m-%d %H:%M:%S")
            # 添加微秒并设置为 UTC 时区
            dt_utc = dt.replace(tzinfo=timezone.utc)
            # 转换为 ISO 8601 格式
            iso_format = dt_utc.isoformat()
        except Exception as err:
            logger.error("==Time Change Error! error={}==".format(err))
            iso_format = ""

        return iso_format
