# -- coding: utf-8 --
# @File: inst_task_permission.py
# @Time: 2025/7/16 15:17
# @Author: windyzhao
from rest_framework.permissions import BasePermission

from apps.cmdb.services.collect_task_permission import OPERATE, VIEW, task_has_permission


class InstanceTaskPermission(BasePermission):
    """采集任务对象权限：按采集对象汇总后的 View / Operate 判定。"""

    @property
    def operator_actions(self):
        return [
            "update",
            "partial_update",
            "destroy",
            "exec_task",
            "set_enabled",
            "collect_now",
            "collect_run",
            "access_check",
            "unknown_soid_mappings",
            "write_unknown_devices",
        ]

    def has_object_permission(self, request, view, obj):
        required = OPERATE if view.action in self.operator_actions else VIEW
        return task_has_permission(request, obj, required)
