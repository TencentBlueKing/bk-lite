# -- coding: utf-8 --
# @File: incident_operator.py
# @Time: 2025/6/19 14:38
# @Author: windyzhao

from django.db import transaction
from django.utils import timezone

from apps.alerts.constants.constants import IncidentStatus, IncidentOperate, LogAction, LogTargetType
from apps.alerts.extensions.incident import incident_extensions
from apps.alerts.models.models import Incident
from apps.alerts.utils.operator_log import record_operator_log
from apps.core.logger import alert_logger as logger


class IncidentOperator:
    """
    事故操作类
    未分派--> 待响应 --> 处理中 --> 已关闭--> 重新打开到处理中
    """

    def __init__(self, user, allowed_incident_ids=None):
        self.user = user
        self.status_map = dict(IncidentStatus.CHOICES)
        self.allowed_incident_ids = None if allowed_incident_ids is None else {str(item) for item in allowed_incident_ids}

    def _is_incident_allowed(self, incident_id: str) -> bool:
        if self.allowed_incident_ids is None:
            return True
        return str(incident_id) in self.allowed_incident_ids

    def operate(self, action: str, incident_id: str, data: dict) -> dict:
        """
        执行事故操作
        """
        logger.info("[AlertIncident] 用户 %s 开始执行事故操作: action=%s, incident_id=%s", self.user, action, incident_id)

        func = getattr(self, f"_{action}_incident", None)
        if not func:
            logger.error("[AlertIncident] 不支持的操作类型: %s", action)
            return {
                "result": False,
                "message": f"不支持的操作类型: {action}",
                "data": {}
            }

        if not self._is_incident_allowed(incident_id):
            logger.warning("[AlertIncident] 用户 %s 无权限操作事故: incident_id=%s", self.user, incident_id)
            return {
                "result": False,
                "message": "您没有权限操作此事故",
                "data": {}
            }

        try:
            result = func(incident_id, data)
            logger.info("[AlertIncident] 事故操作执行成功: action=%s, incident_id=%s", action, incident_id)
            return result
        except Exception as e:
            logger.error("[AlertIncident] 事故操作执行失败: action=%s, incident_id=%s, error=%s", action, incident_id, e, exc_info=True)
            return {
                "result": False,
                "message": str(e),
                "data": {}
            }

    @staticmethod
    def get_incident(incident_id):
        """获取事故对象并加锁"""
        try:
            incident = Incident.objects.select_for_update().get(incident_id=incident_id)
            return incident
        except Incident.DoesNotExist:
            logger.error("[AlertIncident] 事故不存在: incident_id=%s", incident_id)
            return {
                "result": False,
                "message": "事故不存在",
                "data": {}
            }

    def _acknowledge_incident(self, incident_id: str, data: dict) -> dict:
        return self._transition(incident_id, IncidentStatus.PENDING, IncidentStatus.PROCESSING, IncidentOperate.ACKNOWLEDGE, "确认")

    def _close_incident(self, incident_id: str, data: dict) -> dict:
        return self._transition(incident_id, IncidentStatus.PROCESSING, IncidentStatus.CLOSED, IncidentOperate.CLOSE, "关闭")

    def _reopen_incident(self, incident_id: str, data: dict) -> dict:
        # 重新打开沿用历史存储的 reassign 操作码。
        return self._transition(incident_id, IncidentStatus.CLOSED, IncidentStatus.PROCESSING, IncidentOperate.REASSIGN, "重新打开")

    def _transition(self, incident_id: str, source: str, target: str, operation: str, label: str) -> dict:
        with transaction.atomic():
            incident = self.get_incident(incident_id)
            if not isinstance(incident, Incident):
                return incident
            if incident.status != source:
                return {
                    "result": False,
                    "message": f"事故当前状态为{incident.get_status_display()}，无法{label}",
                    "data": {},
                }

            incident.status = target
            incident.operate = operation
            incident.updated_at = timezone.now()
            incident.updated_by = self.user
            incident.save()

            self.operator_log(
                {
                    "action": LogAction.MODIFY,
                    "target_type": LogTargetType.INCIDENT,
                    "operator": self.user,
                    "operator_object": f"事故处理-{label}",
                    "target_id": incident.incident_id,
                    "overview": f"事故{label}, 事故[{incident.title}]状态变更: {self.status_map[source]} -> {self.status_map[target]}",
                }
            )
            if operation == IncidentOperate.CLOSE:
                transaction.on_commit(lambda incident_id=incident.id: incident_extensions.incident_closed(incident_id))
            elif operation == IncidentOperate.REASSIGN:
                transaction.on_commit(lambda incident_id=incident.id: incident_extensions.incident_reopened(incident_id))

            return {
                "result": True,
                "message": f"事故{label}成功",
                "data": {
                    "incident_id": incident_id,
                    "status": incident.status,
                    "operator": incident.operator,
                    "updated_at": timezone.localtime(incident.updated_at).strftime("%Y-%m-%d %H:%M:%S"),
                },
            }

    @staticmethod
    def operator_log(log_data: dict):
        """
        记录告警操作日志
        :param log_data: 日志数据字典
        """
        record_operator_log(**log_data)
