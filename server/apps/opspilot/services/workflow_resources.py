"""流程设计和执行共用的 OpsPilot 资源范围，每次按当前组织重新查询。"""

from apps.core.utils.viewset_utils import build_json_membership_query


def models(organization_id: int, **lookup):
    from apps.opspilot.models import LLMModel

    queryset = LLMModel.objects.filter(enabled=True, vendor__enabled=True)
    return queryset.filter(build_json_membership_query(queryset, "team", [organization_id]), **lookup)


def skills(organization_id: int, **lookup):
    from apps.opspilot.models import LLMSkill

    queryset = LLMSkill.objects.filter(
        is_template=False,
        llm_model__isnull=False,
        llm_model__enabled=True,
        llm_model__vendor__enabled=True,
    )
    return queryset.filter(build_json_membership_query(queryset, "usage_team", [organization_id]), **lookup)


def memory_spaces(organization_id: int, **lookup):
    from apps.opspilot.models import MemorySpace

    queryset = MemorySpace.objects.all()
    return queryset.filter(build_json_membership_query(queryset, "team", [organization_id]), **lookup)
