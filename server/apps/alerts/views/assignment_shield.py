# -- coding: utf-8 --
# @File: assignment_shield.py
# @Time: 2025/6/10 15:58
# @Author: windyzhao
from django.db import transaction
from rest_framework import status
from rest_framework.response import Response

from apps.alerts.constants.constants import LogAction
from apps.alerts.filters import AlertAssignmentModelFilter, AlertShieldModelFilter
from apps.alerts.models.alert_operator import AlertAssignment, AlertReminderTask, AlertShield
from apps.alerts.models.notification_template import NotificationTemplateReference
from apps.alerts.serializers import AlertAssignmentModelSerializer, AlertShieldModelSerializer
from apps.alerts.views.rule_audit import AuditedRuleViewSet
from apps.core.decorators.api_permission import HasPermission
from apps.core.logger import alert_logger as logger
from config.drf.pagination import CustomPageNumberPagination


class AlertAssignmentModelViewSet(AuditedRuleViewSet):
    """
    告警分派策略视图集
    """

    rule_label = "告警分派策略"
    queryset = AlertAssignment.objects.all()
    serializer_class = AlertAssignmentModelSerializer
    ordering_fields = ["priority", "created_at", "id"]
    ordering = ["-priority", "-created_at", "-id"]
    filterset_class = AlertAssignmentModelFilter
    pagination_class = CustomPageNumberPagination

    @HasPermission("alert_assign-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("alert_assign-Add")
    @transaction.atomic
    def create(self, request, *args, **kwargs):
        return self._create_rule(request, request.data)

    @HasPermission("alert_assign-Edit")
    @transaction.atomic
    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        self._record_rule_change(request, LogAction.MODIFY, instance.id, instance.name)
        return super().update(request, *args, **kwargs)

    @HasPermission("alert_assign-Delete")
    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        self._record_rule_change(request, LogAction.DELETE, instance.id, instance.name)
        NotificationTemplateReference.objects.filter(source_type="assignment", source_id=str(instance.id)).delete()
        instance.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    def perform_update(self, serializer):
        """更新分派策略时，同步更新相关的提醒任务配置"""
        old_instance = self.get_object()
        old_notification_frequency = old_instance.notification_frequency

        # 保存更新
        updated_instance = serializer.save()
        new_notification_frequency = updated_instance.notification_frequency

        # 检查通知频率配置是否发生变化
        if old_notification_frequency != new_notification_frequency:
            self._update_related_reminders(updated_instance)

    def _update_related_reminders(self, assignment: AlertAssignment):
        """更新相关的提醒任务配置"""
        try:
            # 在方法内部导入以避免循环导入
            from apps.alerts.service.reminder_service import ReminderService

            # 获取所有关联的活跃提醒任务
            active_reminders = AlertReminderTask.objects.filter(assignment=assignment, is_active=True).select_related("alert")

            for reminder in active_reminders:
                alert_level = reminder.alert.level
                level_config = assignment.notification_frequency.get(alert_level, {})

                # 检查该级别是否还有配置，或配置的频率是否为0
                if not level_config or level_config.get("interval_minutes", 0) <= 0:
                    # 停止该级别的提醒任务
                    ReminderService.stop_reminder_task(reminder.alert)
                    logger.info("[AlertView] 停止级别为 %s 的告警 %s 的提醒任务", alert_level, reminder.alert.alert_id)
                else:
                    # 更新提醒配置
                    new_frequency = level_config.get("interval_minutes", 0)
                    new_max_count = level_config.get("max_count", 10)
                    ReminderService._update_reminder_task(reminder, new_frequency, new_max_count)
                    logger.info(
                        "[AlertView] 更新级别为 %s 的告警 %s 的提醒配置: 频率=%s分钟, 最大次数=%s", alert_level, reminder.alert.alert_id, new_frequency, new_max_count
                    )

            logger.info("[AlertView] 分派策略 %s 相关提醒任务配置更新完成", assignment.name)

        except Exception as e:
            logger.error("[AlertView] 更新提醒任务配置失败: assignment_id=%s, error=%s", assignment.id, e, exc_info=True)
            raise


class AlertShieldModelViewSet(AuditedRuleViewSet):
    """
    告警屏蔽策略视图集
    """

    rule_label = "告警屏蔽策略"
    queryset = AlertShield.objects.all()
    serializer_class = AlertShieldModelSerializer
    ordering_fields = ["created_at"]
    ordering = ["-created_at"]
    filterset_class = AlertShieldModelFilter
    pagination_class = CustomPageNumberPagination

    @HasPermission("shield_strategy-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("shield_strategy-Add")
    @transaction.atomic
    def create(self, request, *args, **kwargs):
        return self._create_rule(request, request.data)

    @HasPermission("shield_strategy-Edit")
    @transaction.atomic
    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        self._record_rule_change(request, LogAction.MODIFY, instance.id, instance.name)
        return super().update(request, *args, **kwargs)

    @HasPermission("shield_strategy-Delete")
    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        self._record_rule_change(request, LogAction.DELETE, instance.id, instance.name)
        instance.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
