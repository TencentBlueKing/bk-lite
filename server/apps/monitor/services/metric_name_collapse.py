"""运营分析按内部名合并指标目录，并按实例有效插件重找同名指标。"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from types import SimpleNamespace

from apps.core.logger import monitor_logger as logger
from apps.monitor.constants.unit_converter import UnitConverterConstants
from apps.monitor.models import CollectConfig, Metric, MonitorPlugin
from apps.monitor.services.authorized_metric_query import (
    PROCESS_PLUGIN_QUERY_ORDER,
    AuthorizedMetricQueryError,
    AuthorizedMetricQueryService,
    _build_query,
    _greedy_range_query_chunks,
    _metric_dimension_names,
    _metric_instance_id_keys,
    _range_query_within_budget,
    _render_metric_query,
)
from apps.monitor.services.effective_plugins import MonitorEffectivePluginService
from apps.monitor.services.generic_query import GenericQueryError, _id_list
from apps.monitor.services.generic_query_limits import METRIC_INSTANCE_MAX, METRIC_SELECTION_MAX
from apps.monitor.services.script_attach import is_script_plugin, script_template_id
from apps.monitor.utils.dimension import parse_instance_id
from apps.monitor.utils.snmp_ifmib_capability import IFMIB_METRIC_CATALOG, IFMIB_ZH_DISPLAY_TEXTS
from apps.monitor.utils.vm_query_batch import run_unique_vm_queries

_IFMIB_EN_DISPLAY_TEXTS = {metric[1]: metric[2] for metric in IFMIB_METRIC_CATALOG}


def _display_symbol_to_unit_id() -> dict[str, str]:
    grouped: dict[str, list[str]] = defaultdict(list)
    for unit_id, symbol in UnitConverterConstants.DISPLAY_UNIT_MAPPING.items():
        if symbol:
            grouped[str(symbol)].append(unit_id)
    mapping = {symbol: unit_ids[0] for symbol, unit_ids in grouped.items() if len(unit_ids) == 1}
    mapping["%"] = "percent"
    return mapping


_DISPLAY_SYMBOL_TO_UNIT_ID = _display_symbol_to_unit_id()


def normalize_metric_unit(unit) -> str:
    raw = "" if unit is None else str(unit)
    stripped = raw.strip()
    if stripped.startswith("["):
        return raw
    if not stripped:
        return "none"
    folded = stripped.casefold()
    if folded == "short":
        return "counts"
    if folded in UnitConverterConstants.UNIT_ID_TO_NAME:
        return UnitConverterConstants.UNIT_ID_TO_NAME[folded]
    if stripped in _DISPLAY_SYMBOL_TO_UNIT_ID:
        return _DISPLAY_SYMBOL_TO_UNIT_ID[stripped]
    return folded


class MetricNameCollapseError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def normalize_instance_ids(value) -> list[str]:
    try:
        ids = _id_list(value)
    except GenericQueryError as exc:
        raise MetricNameCollapseError(str(exc)) from exc
    if len(ids) > METRIC_INSTANCE_MAX:
        raise MetricNameCollapseError(f"指标查询实例超过 {METRIC_INSTANCE_MAX} 个")
    return ids


def _query_service(user_info) -> tuple[AuthorizedMetricQueryService, object]:
    from apps.monitor.nats.monitor import _get_nats_actor_scope

    actor, current_team, include_children, scope_ids, is_superuser, scope_error = _get_nats_actor_scope(user_info or {})
    if scope_error:
        raise MetricNameCollapseError(scope_error.get("message") or "无权限")
    actor = SimpleNamespace(
        username=getattr(actor, "username", ""),
        domain=getattr(actor, "domain", ""),
        is_superuser=bool(is_superuser),
    )
    service = AuthorizedMetricQueryService(
        user=actor,
        current_team=current_team,
        include_children=include_children,
        organization_scope=scope_ids,
    )
    return service, actor


def authorize_instances(user_info, monitor_object_id, instance_ids):
    ids = normalize_instance_ids(instance_ids)
    if not ids:
        raise MetricNameCollapseError("实例范围不能为空")
    service, _actor = _query_service(user_info)
    try:
        return service._authorize_instances(monitor_object_id, ids)
    except AuthorizedMetricQueryError as exc:
        raise MetricNameCollapseError(str(exc)) from exc


def _collect_config_rows(monitor_object, instance_id: str):
    rows = list(
        CollectConfig.objects.filter(monitor_instance_id=instance_id).values_list(
            "monitor_instance_id",
            "monitor_plugin_id",
            "collector",
            "collect_type",
        )
    )
    parsed = parse_instance_id(instance_id)
    if not parsed:
        return rows
    keys = MonitorEffectivePluginService._get_instance_id_keys(monitor_object)
    primary = str(parsed[0])
    if len(parsed) > 1:
        parent_id = str((primary,))
        rows.extend(
            CollectConfig.objects.filter(monitor_instance_id=parent_id).values_list(
                "monitor_instance_id",
                "monitor_plugin_id",
                "collector",
                "collect_type",
            )
        )
    if keys and len(parsed) >= len(keys):
        return rows
    loose_prefix = f"('{primary}'"
    for child_id, plugin_id, collector, collect_type in (
        CollectConfig.objects.filter(monitor_instance__id__startswith=loose_prefix)
        .exclude(monitor_instance_id=instance_id)
        .values_list("monitor_instance_id", "monitor_plugin_id", "collector", "collect_type")
    ):
        child_parsed = parse_instance_id(child_id)
        if child_parsed and str(child_parsed[0]) == primary:
            rows.append((child_id, plugin_id, collector, collect_type))
    return rows


def _legacy_configured_plugin_ids(monitor_object, instance_id: str, plugins=None) -> set[int]:
    plugins = list(plugins) if plugins is not None else list(MonitorPlugin.objects.filter(monitor_object=monitor_object))
    if not plugins:
        return set()
    counts = Counter((plugin.collector, plugin.collect_type) for plugin in plugins)
    by_legacy = {(plugin.collector, plugin.collect_type): plugin.id for plugin in plugins}
    object_plugin_ids = {plugin.id for plugin in plugins}
    ids: set[int] = set()
    for _config_instance_id, plugin_id, collector, collect_type in _collect_config_rows(monitor_object, instance_id):
        if plugin_id and plugin_id in object_plugin_ids:
            ids.add(plugin_id)
            continue
        if plugin_id:
            continue
        key = (collector, collect_type)
        if counts[key] == 1 and by_legacy[key] in object_plugin_ids:
            ids.add(by_legacy[key])
    return ids


def _escape_promql_regex_value(value: str) -> str:
    regex = re.escape(str(value))
    return regex.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _inject_primary_scope(query: str, key: str, values: list[str]) -> str:
    unique = [value for value in dict.fromkeys(str(item) for item in values if item not in (None, ""))]
    if not unique:
        return query
    if len(unique) == 1:
        return MonitorEffectivePluginService._inject_label_matcher(query, key, unique[0])
    escaped = "|".join(_escape_promql_regex_value(value) for value in unique)
    matcher = f'{key}=~"{escaped}"'
    key_pattern = re.compile(rf"(?:^|,)\s*{re.escape(key)}\s*(=~?|!=)")

    def _replacer(match: re.Match) -> str:
        body = match.group(1).strip()
        if key_pattern.search(body):
            return match.group(0)
        if not body:
            return "{" + matcher + "}"
        return "{" + matcher + "," + body + "}"

    return re.sub(r"\{([^{}]*)\}", _replacer, query)


def _reported_plugin_ids_by_instance(plugins, instance_ids, instance_id_keys) -> dict[str, set[int]]:
    from apps.monitor.services import effective_plugins as effective_plugins_mod

    reported = {instance_id: set() for instance_id in instance_ids}
    parsed_map = {instance_id: parse_instance_id(instance_id) for instance_id in instance_ids}
    primary_key = instance_id_keys[0] if instance_id_keys else "instance_id"
    primaries = [str(parsed[0]) for parsed in parsed_map.values() if parsed]
    plugin_queries = []
    for plugin in plugins:
        query = (plugin.status_query or "").strip()
        if not query:
            continue
        if primaries:
            query = _inject_primary_scope(query, primary_key, primaries)
        plugin_queries.append((plugin, query))

    vm_api = effective_plugins_mod.VictoriaMetricsAPI()
    responses, errors = run_unique_vm_queries(
        (query for _, query in plugin_queries),
        lambda query: vm_api.query(query, step="20m"),
    )
    for plugin, query in plugin_queries:
        if query in errors:
            error = errors[query]
            logger.warning(
                "Failed to query monitor plugin status. plugin_id=%s instance_count=%s failed_stage=%s error_type=%s",
                plugin.id,
                len(instance_ids),
                "reported_plugin_status",
                type(error).__name__,
                exc_info=(type(error), error, error.__traceback__),
            )
            continue
        response = responses.get(query) or {}
        series = response.get("data", {}).get("result", [])
        for instance_id in instance_ids:
            parsed = parsed_map[instance_id]
            target_primary = str(parsed[0]) if parsed else None
            for metric in series:
                labels = metric.get("metric", {})
                if MonitorEffectivePluginService._series_matches_instance(
                    labels,
                    instance_id,
                    instance_id_keys,
                    parsed,
                    primary_key,
                    target_primary,
                ):
                    reported[instance_id].add(plugin.id)
                    break
    return reported


def effective_plugin_ids(monitor_object, instance_id: str, locale: str = "zh-Hans") -> set[int]:
    del locale
    return plugin_ids_by_instance(monitor_object, [instance_id]).get(instance_id, set())


def plugin_ids_by_instance(monitor_object, instance_ids, locale: str = "zh-Hans") -> dict[str, set[int]]:
    del locale
    ids = list(instance_ids)
    if not ids:
        return {}
    plugins = list(MonitorPlugin.objects.filter(monitor_object=monitor_object).distinct())
    instance_id_keys = MonitorEffectivePluginService._get_instance_id_keys(monitor_object)
    configured = {}
    for instance_id in ids:
        plugin_ids = MonitorEffectivePluginService._get_configured_plugin_ids(instance_id, instance_id_keys)
        plugin_ids |= _legacy_configured_plugin_ids(monitor_object, instance_id, plugins=plugins)
        configured[instance_id] = plugin_ids
    reported = _reported_plugin_ids_by_instance(plugins, ids, instance_id_keys)
    return {instance_id: configured[instance_id] | reported.get(instance_id, set()) for instance_id in ids}


def collapsed_display_name(metric_name: str, localized_name: str, locale: str) -> str:
    if str(locale or "").startswith("zh") and metric_name in IFMIB_ZH_DISPLAY_TEXTS:
        return IFMIB_ZH_DISPLAY_TEXTS[metric_name][0]
    if metric_name in _IFMIB_EN_DISPLAY_TEXTS and not str(locale or "").startswith("zh"):
        return _IFMIB_EN_DISPLAY_TEXTS[metric_name]
    return localized_name


def collapse_metric_rows(rows: list[dict], plugin_ids: set[int], locale: str) -> list[dict]:
    grouped: dict[str, list[dict]] = {}
    order: list[str] = []
    for row in rows:
        plugin_id = row.get("monitor_plugin")
        if plugin_id not in plugin_ids:
            continue
        if not str(row.get("query") or "").strip():
            continue
        name = row.get("name")
        if not name:
            continue
        if name not in grouped:
            grouped[name] = []
            order.append(name)
        grouped[name].append(row)

    collapsed = []
    for name in order:
        members = sorted(grouped[name], key=lambda item: item.get("id") or 0)
        representative = dict(members[0])
        display_name = collapsed_display_name(name, representative.get("display_name") or name, locale)
        representative["display_name"] = display_name
        representative["option_label"] = display_name
        representative["legacy_ids"] = [item.get("id") for item in members]
        collapsed.append(representative)

    labels = Counter(item["option_label"] for item in collapsed)
    for item in collapsed:
        if labels[item["option_label"]] > 1:
            item["option_label"] = f"{item['display_name']}（{item['name']}）"
    return collapsed


def parse_metric_ids(value) -> list:
    if value in (None, ""):
        return []
    if isinstance(value, (list, tuple)):
        items = list(value)
    else:
        items = [value]
    if len(items) > METRIC_SELECTION_MAX:
        raise MetricNameCollapseError(f"指标最多选择 {METRIC_SELECTION_MAX} 个")
    parsed = []
    for item in items:
        if item in (None, ""):
            continue
        parsed.append(item)
    return parsed


def load_requested_metrics(metric_ids, monitor_object_id=None):
    metrics = []
    seen_ids = set()
    for raw_id in metric_ids:
        try:
            metric = Metric.objects.filter(id=raw_id).select_related("monitor_object").first()
        except (TypeError, ValueError) as exc:
            raise MetricNameCollapseError("监控对象或指标不存在") from exc
        if metric is None:
            raise MetricNameCollapseError("监控对象或指标不存在")
        if monitor_object_id not in (None, "") and str(metric.monitor_object_id) != str(monitor_object_id):
            raise MetricNameCollapseError("监控对象或指标不存在")
        if metric.id in seen_ids:
            continue
        seen_ids.add(metric.id)
        metrics.append(metric)
    if not metrics:
        raise MetricNameCollapseError("监控对象或指标不存在")
    object_ids = {metric.monitor_object_id for metric in metrics}
    if len(object_ids) > 1:
        raise MetricNameCollapseError("监控对象或指标不存在")
    unique = []
    seen_names = set()
    for metric in metrics:
        if metric.name in seen_names:
            continue
        seen_names.add(metric.name)
        unique.append(metric)
    return unique


def collapsed_metric_labels(monitor_object, plugin_ids, locale: str) -> dict[str, str]:
    from apps.core.utils.loader import LanguageLoader
    from apps.monitor.constants.language import LanguageConstants

    plugin_ids = set(plugin_ids or [])
    metrics = (
        Metric.objects.filter(monitor_object=monitor_object, monitor_plugin_id__in=plugin_ids or [-1])
        .exclude(query="")
        .select_related("monitor_plugin")
        .order_by("id")
    )
    lan = LanguageLoader(app=LanguageConstants.APP, default_lang=locale)
    rows = []
    for metric in metrics:
        lan_key = f"{LanguageConstants.MONITOR_OBJECT_METRIC}.{monitor_object.name}.{metric.name}"
        display_name = lan.get(f"{lan_key}.name") or metric.display_name or metric.name
        rows.append(
            {
                "id": metric.id,
                "name": metric.name,
                "display_name": display_name,
                "query": metric.query,
                "monitor_plugin": metric.monitor_plugin_id,
            }
        )
    return {row["name"]: row["option_label"] for row in collapse_metric_rows(rows, plugin_ids, locale)}


def resolve_metrics_by_instance(
    monitor_object,
    metric_name: str,
    instance_ids,
    locale: str = "zh-Hans",
    plugin_map=None,
) -> dict[str, list[Metric]]:
    if plugin_map is None:
        plugin_map = plugin_ids_by_instance(monitor_object, instance_ids, locale=locale)
    plugin_ids = set().union(*plugin_map.values()) if plugin_map else set()
    metrics = list(
        Metric.objects.filter(
            monitor_object=monitor_object,
            name=metric_name,
            monitor_plugin_id__in=plugin_ids or [-1],
        )
        .exclude(query="")
        .select_related("monitor_plugin", "monitor_object")
        .order_by("id")
    )
    by_plugin: dict[int, list[Metric]] = defaultdict(list)
    for metric in metrics:
        by_plugin[metric.monitor_plugin_id].append(metric)
    resolved = {}
    for instance_id, plugins in plugin_map.items():
        hits = []
        seen = set()
        for plugin_id in plugins:
            for metric in by_plugin.get(plugin_id, []):
                if metric.id in seen:
                    continue
                seen.add(metric.id)
                hits.append(metric)
        resolved[instance_id] = hits
    return resolved


def _union_isolation_key(metric: Metric):
    plugin = getattr(metric, "monitor_plugin", None)
    if is_script_plugin(plugin):
        return ("script", script_template_id(plugin))
    return ("native",)


def _require_union_contract(metrics: list[Metric]) -> None:
    try:
        keys = {tuple(_metric_instance_id_keys(metric)) for metric in metrics}
    except AuthorizedMetricQueryError as exc:
        raise GenericQueryError(str(exc)) from exc
    isolations = {_union_isolation_key(metric) for metric in metrics}
    if len(keys) > 1 or len(isolations) > 1:
        raise GenericQueryError("同名多插件指标的实例标识或隔离契约不一致")


def _union_templates(metrics: list[Metric]) -> list[str]:
    def sort_key(item: Metric):
        plugin_name = getattr(item.monitor_plugin, "name", "") or ""
        try:
            return (0, PROCESS_PLUGIN_QUERY_ORDER.index(plugin_name), item.id)
        except ValueError:
            return (1, 0, item.id)

    templates = []
    seen = set()
    ordered = sorted(metrics, key=sort_key) if metrics and metrics[0].name in {"process_alive", "process_matched_count"} else metrics
    for metric in ordered:
        query = (metric.query or "").strip()
        if not query or query in seen:
            continue
        seen.add(query)
        templates.append(query)
    return templates


def _union_template(metrics: list[Metric], templates: list[str]) -> str:
    if len(templates) <= 1:
        return templates[0] if templates else (metrics[0].query or "")
    name = metrics[0].name
    if name in {"process_alive", "process_matched_count"}:
        tagged = [f'label_replace(({template}), "bk_process_src", "{index}", "", "")' for index, template in enumerate(templates)]
        grouping = "instance_id, process_name, pattern" if name == "process_matched_count" else "instance_id, process_name"
        return f"max by ({grouping}) ({' or '.join(tagged)})"
    return " or ".join(f"({template})" for template in templates)


def union_metric_query(metrics: list[Metric], instance_ids, filters, aggregation, grouping) -> str:
    representative = metrics[0]
    if len(metrics) > 1:
        _require_union_contract(metrics)
    templates = _union_templates(metrics)
    if len(templates) <= 1:
        return _build_query(representative, tuple(instance_ids), filters, aggregation, grouping)
    union = _union_template(metrics, templates)
    instance_keys = _metric_instance_id_keys(representative)
    from apps.monitor.services.authorized_metric_query import _dimension_matcher_groups
    from apps.monitor.services.metric_query_contract import build_instance_matcher_groups

    base_groups = build_instance_matcher_groups(tuple(instance_ids), instance_keys)
    dimension_groups = _dimension_matcher_groups(representative, filters)
    matcher_groups = base_groups if not dimension_groups else [list(base) + extra for base in base_groups for extra in dimension_groups]
    return _render_metric_query(representative, matcher_groups, aggregation, grouping, template=union)


def union_metric_queries(metrics: list[Metric], instance_ids, filters, aggregation, grouping) -> list[str]:
    query = union_metric_query(metrics, instance_ids, filters, aggregation, grouping)
    if _range_query_within_budget(query, card_budget=False):
        return [query]
    ids = list(instance_ids)
    if len(ids) <= 1:
        raise GenericQueryError("单个实例的指标查询超过长度上限")

    def render(chunk) -> str:
        return union_metric_query(metrics, chunk, filters, aggregation, grouping)

    def fits(item: str) -> bool:
        return _range_query_within_budget(item, card_budget=False)

    try:
        return _greedy_range_query_chunks(ids, render, fits)
    except AuthorizedMetricQueryError as exc:
        raise GenericQueryError(str(exc) or "单个实例的指标查询超过长度上限") from exc


def shared_dimension_names(metrics: list[Metric]) -> set[str]:
    if not metrics:
        return set()
    names = set(_metric_dimension_names(metrics[0]))
    for metric in metrics[1:]:
        names &= set(_metric_dimension_names(metric))
    return names


def filter_fields(filters) -> list[str]:
    if filters in (None, "", [], {}):
        return []
    items = filters
    if isinstance(filters, dict):
        items = filters.get("items") or []
    fields = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        label = str(item.get("field") if item.get("field") not in (None, "") else item.get("label") or "").strip()
        if label:
            fields.append(label)
    return fields
