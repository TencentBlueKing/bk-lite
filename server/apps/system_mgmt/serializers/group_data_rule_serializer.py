from apps.core.utils.serializers import UsernameSerializer
from apps.system_mgmt.models import GroupDataRule


class GroupDataRuleSerializer(UsernameSerializer):
    class Meta:
        model = GroupDataRule
        fields = "__all__"

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if getattr(instance, "app", "") != "cmdb":
            return data
        from apps.cmdb.services.collect_task_permission import project_legacy_task_rules

        data["rules"] = project_legacy_task_rules(data.get("rules"), group_id=getattr(instance, "group_id", None))
        return data
