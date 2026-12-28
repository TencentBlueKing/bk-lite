# -- coding: utf-8 --
"""火山引擎采集映射。子资源按 resource_id 对账，关系只增不删。"""
from apps.cmdb.collection.collect_plugin.registered import AccountResourceCollector


class VolcengineCollectMetrics(AccountResourceCollector):
    _MODEL_ID = "volcengine_account"
    _ACCOUNT = "volcengine_account"
    _ECS_BIND = "EcsInstance"
    _CLB_BIND = "ClbInstance"

    def check_task_id(self, instance_id):
        _, task_id = str(instance_id).split("_", 1)
        return task_id == str(self.task_id)

    @staticmethod
    def to_int(value):
        if value in (None, ""):
            return 0
        return int(value)

    @staticmethod
    def set_instance_inst_name(data, *args, **kwargs):
        return f"{data['resource_name']}({data['resource_id']})"

    def set_asso_instances(self, data, *args, **kwargs):
        model_id = kwargs["model_id"]
        relations = [
            {
                "model_id": self._ACCOUNT,
                "inst_name": self.inst_name,
                "asst_id": "belong",
                "model_asst_id": f"{model_id}_belong_{self._ACCOUNT}",
            }
        ]
        if model_id != "volcengine_eip":
            return relations
        bind_type = str(data.get("bind_instance_type") or "")
        bind_id = str(data.get("bind_instance_id") or "")
        target = ""
        if bind_type == self._ECS_BIND:
            target = "volcengine_ecs"
        elif bind_type == self._CLB_BIND:
            target = "volcengine_clb"
        if not target or not bind_id:
            return relations
        peer = ""
        for row in self.result.get(target, []):
            if str(row.get("resource_id") or "") == bind_id:
                peer = row.get("inst_name") or ""
                break
        if not peer:
            return relations
        relations.append(
            {
                "model_id": target,
                "inst_name": peer,
                "asst_id": "connect",
                "model_asst_id": f"volcengine_eip_connect_{target}",
            }
        )
        return relations

    def format_data(self, data):
        for row in data["result"]:
            metric = row["metric"]
            name = metric["__name__"]
            sample = row["value"]
            if not self.check_task_id(metric.get("instance_id", "")):
                continue
            timestamp, value = sample[0], sample[1]
            if not self._accept_sample_time(timestamp):
                break
            self.collection_metrics_dict[name].append(dict(index_key=name, index_value=value, **metric))

    def _accept_resource(self, row):
        if str(row.get("collect_status", "")).lower() == "failed" or row.get("cmdb_collect_error"):
            return False
        if not row.get("resource_name") or not row.get("resource_id"):
            self.snapshot_complete = False
            return False
        return True
