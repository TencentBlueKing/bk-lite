from django.db.models import Q
from django_filters import CharFilter, FilterSet

from apps.monitor.filters.id_filters import filter_positive_int_field
from apps.monitor.models.monitor_policy import MonitorPolicy
from apps.monitor.utils.dimension import normalize_instance_identity


def policy_instance_id_candidates(value) -> list[str]:
    """兼容裸实例 ID 与存储用 tuple 串，供策略 source 过滤使用。"""
    text = str(value or "").strip()
    if not text:
        return []
    candidates = {text}
    try:
        identity = normalize_instance_identity(text)
    except ValueError:
        return [text]
    storage_key = identity.get("storage_instance_key")
    logical_value = identity.get("logical_instance_value")
    raw_input = identity.get("raw_input")
    if storage_key not in (None, ""):
        candidates.add(str(storage_key))
    if logical_value not in (None, ""):
        candidates.add(str(logical_value))
    if raw_input not in (None, ""):
        candidates.add(str(raw_input))
    return [item for item in candidates if item]


def _normalized_source_values(values) -> set:
    if not isinstance(values, list):
        return set()
    normalized = set()
    for item in values:
        if item in (None, ""):
            continue
        normalized.add(item)
        normalized.add(str(item))
    return normalized


def source_covers_instance(source, instance_ids) -> bool:
    """仅匹配显式绑定当前实例的策略，不含组织范围策略。"""
    if not isinstance(source, dict):
        return False
    if source.get("type") != "instance":
        return False
    value_set = _normalized_source_values(source.get("values"))
    return bool(value_set.intersection(instance_ids))


def exclude_policy_group_rules(queryset):
    """策略列表只保留旧策略和单独规则，组内规则不在此出现。"""
    return queryset.filter(group_rule__isnull=True)


def filter_policy_queryset_by_instance(queryset, instance_id):
    """按实例显式绑定过滤策略，在数据库完成 JSON 匹配以便后续分页。"""
    instance_ids = set(policy_instance_id_candidates(instance_id))
    if not instance_ids:
        return queryset.none()

    lookup = Q()
    for candidate in instance_ids:
        lookup |= Q(source__contains={"type": "instance", "values": [candidate]})
        if isinstance(candidate, str) and candidate.isdigit():
            lookup |= Q(source__contains={"type": "instance", "values": [int(candidate)]})
    return queryset.filter(lookup)


class MonitorPolicyFilter(FilterSet):
    monitor_object_id = CharFilter(field_name="monitor_object", lookup_expr="exact", label="监控对象", method="filter_monitor_object_id")
    name = CharFilter(field_name="name", lookup_expr="icontains", label="策略名称")
    monitor_instance_id = CharFilter(method="filter_monitor_instance_id", label="监控实例ID")
    last_scan_result_in = CharFilter(method="filter_last_scan_result_in", label="最近扫描结果")

    @staticmethod
    def filter_monitor_object_id(queryset, _name, value):
        return filter_positive_int_field(queryset, "monitor_object", value)

    @staticmethod
    def filter_monitor_instance_id(queryset, _name, value):
        if value in (None, ""):
            return queryset
        text = str(value).strip()
        if not text:
            return queryset
        return filter_policy_queryset_by_instance(queryset, text)

    @staticmethod
    def filter_last_scan_result_in(queryset, _name, value):
        if value in (None, ""):
            return queryset
        results = [item.strip() for item in str(value).split(",") if item.strip()]
        if not results:
            return queryset
        return queryset.filter(last_scan_result__in=results)

    class Meta:
        model = MonitorPolicy
        fields = ["monitor_object_id", "name", "monitor_instance_id", "last_scan_result_in"]
