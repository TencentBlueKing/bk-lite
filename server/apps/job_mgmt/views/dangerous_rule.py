"""危险规则视图"""

from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.job_mgmt.constants import DangerousLevel
from apps.job_mgmt.filters.dangerous_rule import DangerousRuleFilter
from apps.job_mgmt.models import DangerousRule
from apps.job_mgmt.serializers.dangerous_rule import DangerousRuleCreateSerializer, DangerousRuleSerializer, DangerousRuleUpdateSerializer
from apps.job_mgmt.views.dangerous_base import BaseDangerousItemViewSet


class DangerousRuleViewSet(BaseDangerousItemViewSet):
    """危险规则视图集"""

    queryset = DangerousRule.objects.all()
    permission_key = "system.dangerous_rule"
    serializer_class = DangerousRuleSerializer
    filterset_class = DangerousRuleFilter
    search_fields = ["name", "pattern"]

    create_serializer_class = DangerousRuleCreateSerializer
    update_serializer_class = DangerousRuleUpdateSerializer
    dangerous_log_label = "危险规则"
    dangerous_name_field = "name"

    @HasPermission("dangerous_command-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("dangerous_command-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("dangerous_command-Add")
    def create(self, request, *args, **kwargs):
        return self.create_with_log(request, *args, **kwargs)

    @HasPermission("dangerous_command-Edit")
    def update(self, request, *args, **kwargs):
        return self.update_with_log(request, *args, **kwargs)

    @HasPermission("dangerous_command-Delete")
    def destroy(self, request, *args, **kwargs):
        return self.destroy_with_log(request, *args, **kwargs)

    @action(detail=False, methods=["GET"])
    @HasPermission("dangerous_command-View")
    def enabled_rules(self, request):
        queryset = DangerousRule.objects.filter(is_enabled=True)
        if getattr(request.user, "is_superuser", False):
            current_team = self._validate_current_team_permission(request)
            rules = [rule for rule in queryset if rule.is_builtin or not rule.team or current_team in rule.team]
        else:
            custom_queryset = self.get_queryset_by_permission(request, queryset.filter(is_builtin=False))
            if hasattr(custom_queryset, "status_code"):
                return custom_queryset
            rules = list(queryset.filter(is_builtin=True)) + list(custom_queryset)
        result = {DangerousLevel.CONFIRM: [], DangerousLevel.FORBIDDEN: []}
        for rule in rules:
            result[rule.level].append(rule.pattern)
        return Response(result)
