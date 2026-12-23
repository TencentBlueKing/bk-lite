# -- coding: utf-8 --
# @File: job_collect.py
# @Time: 2025/11/12 15:09
# @Author: windyzhao
from apps.cmdb.collection.collect_tasks.custom_script import CustomScriptCollect
from apps.cmdb.collection.collect_tasks.registry import RegisteredCollect
from apps.cmdb.constants.constants import CollectPluginTypes


class JobCollect(object):
    def __init__(self, task, default_metrics=None):
        self.task = task
        self.default_metrics = default_metrics

    @property
    def collect_manage(self):
        return {
            CollectPluginTypes.HOST: self.collect_registered,
            CollectPluginTypes.DB: self.collect_registered,
            CollectPluginTypes.MIDDLEWARE: self.collect_registered,
            CollectPluginTypes.CUSTOM_SCRIPT: self.collect_custom_script,
            CollectPluginTypes.VM: self.collect_registered,
        }

    def get_instance(self):
        instance = self.task.instances[0] if self.task.instances else None
        return instance

    def collect_registered(self):
        return RegisteredCollect(self.task.id, task=self.task)()

    def collect_custom_script(self):
        return CustomScriptCollect(self.task.id, task=self.task)()

    def main(self):
        return self.collect_manage[self.task.task_type]()
