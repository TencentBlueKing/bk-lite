"""按插件注册表解析指标，保留采集器实例上的映射方法和本轮状态。"""

from abc import abstractmethod

from apps.cmdb.collection.collect_plugin.base import CollectBase, is_failed_vm_metric
from apps.cmdb.collection.plugins import get_collection_plugin
from apps.cmdb.constants.constants import CollectPluginTypes


class RegisteredMetricCollector(CollectBase):
    _PLUGIN_TYPE: str

    @property
    def _metrics(self):
        plugin_cls = get_collection_plugin(self._PLUGIN_TYPE, self.model_id)
        return plugin_cls._metrics.fget(self)

    @property
    def model_field_mapping(self):
        plugin_cls = get_collection_plugin(self._PLUGIN_TYPE, self.model_id)
        return plugin_cls.model_field_mapping.fget(self)


class OrderedCloudCollector(RegisteredMetricCollector):
    """先处理父对象，供子对象转换字段和组装关联时查找。"""

    _PLUGIN_TYPE = CollectPluginTypes.CLOUD
    MODEL_ORDER: tuple | list

    def format_data(self, data):
        self._group_metric_samples(data["result"], require_success=True)

    def _order_index(self, metric_key):
        model_id = metric_key.split("_info_gauge")[0]
        return self.MODEL_ORDER.index(model_id) if model_id in self.MODEL_ORDER else 99

    def _ordered_models(self):
        ordered = sorted(self.collection_metrics_dict.items(), key=lambda kv: self._order_index(kv[0]))
        for metric_key, metrics in ordered:
            model_id = metric_key.split("_info_gauge")[0]
            yield model_id, metrics, self.model_field_mapping.get(model_id, {})


class AccountResourceCollector(RegisteredMetricCollector):
    """按任务归集云账号下的资源。资源缺失或出错时由厂商决定快照完整性。"""

    _PLUGIN_TYPE = CollectPluginTypes.CLOUD

    @abstractmethod
    def _accept_resource(self, row):
        """检查厂商要求的资源标识。"""

    def format_metrics(self):
        # 保留成功类别，但任何资源错误都意味着本轮不可用于全量删除对账。
        if any(is_failed_vm_metric(row) for row in self.raw_data):
            self.snapshot_complete = False
        for metric_key, metrics in self.collection_metrics_dict.items():
            model_id = metric_key.split("_info_gauge")[0]
            mapping = self.model_field_mapping.get(model_id, {})
            result = []
            for row in metrics:
                if not self._accept_resource(row):
                    continue
                data = map_metric_fields(mapping, row, model_id)
                if data:
                    result.append(data)
            self.result[model_id] = result


def map_metric_fields(mapping, index_data, model_id):
    data = {}
    for field, key_or_func in mapping.items():
        if isinstance(key_or_func, tuple):
            # 采集端会过滤空值标签，可选时间字段缺失时沿用空时间转换。
            data[field] = key_or_func[0](index_data.get(key_or_func[1], ""))
        elif callable(key_or_func):
            data[field] = key_or_func(index_data, model_id=model_id)
        else:
            data[field] = index_data.get(key_or_func, "")
    return data
