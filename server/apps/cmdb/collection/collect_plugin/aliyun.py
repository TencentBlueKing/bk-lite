# -- coding: utf-8 --
# @File: aliyun.py
# @Time: 2025/11/12 14:02
# @Author: windyzhao
from datetime import datetime, timedelta, timezone

from apps.cmdb.collection.collect_plugin.base import CollectBase
from apps.cmdb.collection.collect_plugin.registered import AccountResourceCollector


class AliyunCollectMetrics(AccountResourceCollector):
    _MODEL_ID = "aliyun_account"

    def __init__(self, inst_name, inst_id, task_id, *args, **kwargs):
        super().__init__(inst_name, inst_id, task_id, *args, **kwargs)
        self.model_resource_id_mapping = {}

    def check_task_id(self, instance_id):
        # 只要是同一个account 就认为是同一个task 为了保证不同的区域的数据能在同一个地方采集上来
        # TODO 做下架需要修改逻辑 保证task_id
        _, task_id = instance_id.split("_", 1)
        return task_id == str(self.task_id)

    @staticmethod
    def convert_datetime_format(time_str):
        # 阿里云采集端已将 UTC 转成不带时区的北京时间，不能再标记为 UTC。
        formatted = CollectBase.convert_datetime_format(time_str)
        if not formatted:
            return ""
        return datetime.fromisoformat(formatted).replace(tzinfo=timezone(timedelta(hours=8))).isoformat()

    @staticmethod
    def optional_int(value):
        # Kafka Serverless 没有 DiskSize/IoMax*，Prometheus 会丢掉空标签；缺失按 0 入库。
        if value is None or value == "":
            return 0
        return int(value)

    @staticmethod
    def set_instance_inst_name(data, *args, **kwargs):
        # {resource_name}（{resource_id}）
        inst_name = f"{data['resource_name']}({data['resource_id']})"
        return inst_name

    def set_asso_instances(self, data, *args, **kwargs):
        model_id = kwargs["model_id"]
        result = [
            {"model_id": "aliyun_account", "inst_name": self.inst_name, "asst_id": "belong", "model_asst_id": f"{model_id}_belong_aliyun_account"}
        ]
        return result

    def format_data(self, data):
        for row in data["result"]:
            metric = row["metric"]
            name = metric["__name__"]
            sample = row["value"]
            if not self.check_task_id(metric["instance_id"]):
                continue
            timestamp, value = sample[0], sample[1]
            if not self._accept_sample_time(timestamp):
                break
            sample_data = dict(index_key=name, index_value=value, **metric)
            self.collection_metrics_dict[name].append(sample_data)

    def _accept_resource(self, row):
        return bool(row.get("resource_name"))
