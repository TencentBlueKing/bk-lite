from rest_framework import status
from rest_framework.response import Response

from apps.alerts.constants.constants import LogAction, LogTargetType
from apps.alerts.utils.operator_log import record_operator_log
from config.drf.viewsets import ModelViewSet

_RULE_ACTIONS = {LogAction.ADD: "创建", LogAction.MODIFY: "修改", LogAction.DELETE: "删除"}


class AuditedRuleViewSet(ModelViewSet):
    """规则视图保留各自的权限和事务入口，创建后记录新名称，修改和删除前记录原名称。"""

    rule_label: str

    def _record_rule_change(self, request, action, rule_id, name):
        verb = _RULE_ACTIONS[action]
        record_operator_log(
            action=action,
            target_type=LogTargetType.SYSTEM,
            operator=request.user.username,
            operator_object=f"{self.rule_label}-{verb}",
            target_id=rule_id,
            overview=f"{verb}{self.rule_label}[{name}]",
        )

    def _create_rule(self, request, payload):
        serializer = self.get_serializer(data=payload)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        headers = self.get_success_headers(serializer.data)
        self._record_rule_change(request, LogAction.ADD, serializer.data["id"], serializer.data["name"])
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)
