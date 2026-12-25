# -- coding: utf-8 --
# @File: protocol_collect.py
# @Time: 2025/11/12 14:02
# @Author: windyzhao
from apps.cmdb.collection.collect_plugin.base import CollectBase, is_failed_vm_metric
from apps.cmdb.collection.plugins import get_collection_plugin
from apps.cmdb.collection.plugins.base import bind_collection_mapping
from apps.cmdb.constants.constants import CollectPluginTypes


class ProtocolCollectMetrics(CollectBase):
    @property
    def _metrics(self):
        plugin_cls = get_collection_plugin(CollectPluginTypes.PROTOCOL, self.model_id)
        return list(getattr(plugin_cls, "metric_names", ()))

    def get_inst_name(self, data):
        return f"{data['ip_addr']}-{self.model_id}-{data['port']}"

    @property
    def model_field_mapping(self):
        plugin_cls = get_collection_plugin(CollectPluginTypes.PROTOCOL, self.model_id)
        mappings = getattr(plugin_cls, "field_mappings", None)
        if mappings:
            return {model_id: bind_collection_mapping(self, mapping) for model_id, mapping in mappings.items()}
        return {self.model_id: bind_collection_mapping(self, getattr(plugin_cls, "field_mapping", {}))}

    def format_data(self, data):
        for name, value, metric in self._metric_samples(data["result"], require_success=False):
            if "collect_status" not in metric or is_failed_vm_metric({"metric": metric}):
                continue
            self.collection_metrics_dict[name].append(dict(index_key=name, index_value=value, **metric))

    def format_metrics(self):
        """格式化数据"""
        for metric_key, metrics in self.collection_metrics_dict.items():
            result = []
            model_id = metric_key[: -len("_info_gauge")] if metric_key.endswith("_info_gauge") else self.model_id
            mapping = self.model_field_mapping.get(model_id, self.model_field_mapping.get(self.model_id, {}))
            for index_data in metrics:
                data = {}
                for field, key_or_func in mapping.items():
                    if isinstance(key_or_func, tuple):
                        data[field] = key_or_func[0](index_data[key_or_func[1]])
                    elif callable(key_or_func):
                        data[field] = key_or_func(index_data)
                    else:
                        data[field] = index_data.get(key_or_func, "")
                if model_id == self.model_id:
                    if data:
                        result.append(data)
                elif data.get("inst_name"):
                    result.append(data)
            self.result[model_id] = result
