"""告警检测服务 - 负责告警事件的检测和恢复"""

from string import Template

from django.db import transaction
from django.db.models import Exists, F, OuterRef

from apps.core.logger import celery_logger as logger
from apps.monitor.models import CollectConfig, MonitorAlert, MonitorEvent, MonitorInstance
from apps.monitor.services.alert_lifecycle_events import record_lifecycle_events
from apps.monitor.services.alert_lifecycle_notify import AlertLifecycleNotifier
from apps.monitor.services.policy_multi import is_multi_query
from apps.monitor.tasks.utils.policy_calculate import calculate_alerts, vm_to_dataframe
from apps.monitor.tasks.utils.policy_calculate_multi import calculate_multi_alerts
from apps.monitor.utils.alert_name_variables import overlay_dimension_field_values
from apps.monitor.utils.dimension import (
    ScopedInstanceMatcher,
    build_dimensions,
    build_metric_template_vars,
    extract_monitor_instance_id,
    format_dimension_str,
    format_dimension_value,
    is_metric_instance_fingerprint,
    parse_instance_id,
)


class AlertDetector:
    def __init__(
        self,
        policy,
        instances_map: dict,
        baselines_map: dict,
        active_alerts,
        metric_query_service,
        parent_instances_map=None,
        resource_ip_map=None,
        display_variable_map=None,
        display_field_label_map=None,
        baseline_dimensions=None,
    ):
        self.policy = policy
        self.instances_map = instances_map
        self.baselines_map = baselines_map
        self.baseline_dimensions = baseline_dimensions or {}
        self.active_alerts = active_alerts
        self.metric_query_service = metric_query_service
        self.parent_instances_map = parent_instances_map or {}
        self.resource_ip_map = resource_ip_map or {}
        self.display_variable_map = display_variable_map or {}
        self.display_field_label_map = display_field_label_map or {}
        self._scoped_instance_matcher = ScopedInstanceMatcher(
            getattr(getattr(self.policy, "monitor_object", None), "instance_id_keys", None) or [],
            self.instances_map,
        )

    def detect_threshold_alerts(self, *, log_events=True, vm_data=None):
        if self._is_multi_policy():
            return self._detect_multi_threshold_alerts()
        trigger_count = getattr(self.policy, "trigger_count", 1) or 1
        if vm_data is None:
            vm_data = self.metric_query_service.query_comparison_metrics(self.policy.period, trigger_count)
            vm_data = self.metric_query_service.convert_metric_values(vm_data)

        group_by_keys = self._get_group_by_keys()
        df = vm_to_dataframe(
            vm_data.get("data", {}).get("result", []),
            group_by_keys,
        )

        template_context = {
            "monitor_object": self.policy.monitor_object.name if self.policy.monitor_object else "",
            "metric_name": self._get_metric_display_name(),
            "instances_map": self.instances_map,
            "instance_id_keys": group_by_keys,
            "monitor_instance_id_key": self._get_monitor_instance_id_key(),
            "dimension_name_map": self._build_dimension_name_map(),
            "display_unit": self.metric_query_service.get_display_unit(),
            "enum_value_map": self.metric_query_service.get_enum_value_map(),
            "resource_context_resolver": self._build_metric_resource_context,
            **self._content_unit_context(),
        }

        thresholds = self.metric_query_service.convert_thresholds(self.policy.threshold)
        recovery_threshold = self._converted_recovery_threshold()
        overlay_current_map, overlay_baseline_map = self.metric_query_service.query_overlay_last_values()
        template_context["overlay_current_map"] = overlay_current_map
        template_context["overlay_baseline_map"] = overlay_baseline_map
        template_context["source_display_unit"] = self.metric_query_service.get_source_display_unit()
        alert_events, info_events, hold_events = calculate_alerts(
            self.policy.alert_name,
            df,
            thresholds,
            template_context,
            n=trigger_count,
            recovery_threshold=recovery_threshold,
        )

        if self.policy.source:
            alert_events = self._filter_events_by_scope(alert_events)
            info_events = self._filter_events_by_scope(info_events)
            hold_events = self._filter_events_by_scope(hold_events)

        if log_events and alert_events:
            self._log_alert_events(alert_events, vm_data)

        return alert_events, info_events, hold_events

    def _is_multi_policy(self) -> bool:
        return is_multi_query(getattr(self.policy, "query_condition", None) or {})

    def _detect_multi_threshold_alerts(self):
        """逐条件查询后做 join。不把 VM 响应正文打进日志。"""
        trigger_count = getattr(self.policy, "trigger_count", 1) or 1
        service = self.metric_query_service
        payloads = service.query_multi_comparison_metrics(self.policy.period, trigger_count)
        conditions = []
        series_by_ref = {}
        display_units = {}
        source_units = {}
        metric_names = {}
        enum_maps = {}
        for condition in service.multi_conditions():
            ref = condition.get("ref")
            converted = service.convert_condition_values(payloads.get(ref) or {}, condition)
            series_by_ref[ref] = (converted.get("data") or {}).get("result") or []
            conditions.append(service.condition_with_converted_thresholds(condition))
            display_units[ref] = service.condition_display_unit(condition)
            source_units[ref] = service.condition_result_unit(condition)
            metric_names[ref] = service.condition_metric_name(condition)
            enum_maps[ref] = service.condition_enum_map(condition)

        group_by_keys = self._get_group_by_keys()
        template_context = {
            "monitor_object": self.policy.monitor_object.name if self.policy.monitor_object else "",
            "metric_name": self._get_metric_display_name(),
            "instances_map": self.instances_map,
            "instance_id_keys": group_by_keys,
            "monitor_instance_id_key": self._get_monitor_instance_id_key(),
            "dimension_name_map": self._build_dimension_name_map(),
            "resource_context_resolver": self._build_metric_resource_context,
            "condition_display_units": display_units,
            "condition_source_units": source_units,
            "condition_metric_names": metric_names,
            "condition_enum_maps": enum_maps,
        }
        alert_events, info_events, hold_events = calculate_multi_alerts(
            self.policy.alert_name,
            series_by_ref,
            conditions,
            template_context,
            n=trigger_count,
        )
        if self.policy.source:
            alert_events = self._filter_events_by_scope(alert_events)
            info_events = self._filter_events_by_scope(info_events)
            hold_events = self._filter_events_by_scope(hold_events)
        return alert_events, info_events, hold_events

    def _content_unit_context(self) -> dict:
        """告警文案用的当前单位。content 再按该单位在同一体系内选可读档。"""
        get_calc = getattr(self.metric_query_service, "get_effective_calculation_unit", None)
        if callable(get_calc):
            source_unit = get_calc() or ""
        else:
            source_unit = getattr(self.policy, "calculation_unit", None) or getattr(self.policy, "metric_unit", None) or ""
        overlay_source_unit = getattr(self.policy, "calculation_unit", None) or getattr(self.policy, "metric_unit", None) or ""
        return {
            "source_unit": source_unit,
            "overlay_source_unit": overlay_source_unit,
        }

    def _converted_recovery_threshold(self):
        recovery = getattr(self.policy, "recovery_threshold", None) or {}
        if not recovery.get("method") or recovery.get("value") is None:
            return None
        converted = self.metric_query_service.convert_thresholds([recovery])
        return converted[0] if converted else recovery

    def _get_metric_display_name(self):
        query_type = self.policy.query_condition.get("type")
        if query_type in {"formula", "multi"}:
            return self.policy.query_condition.get("result_name", "")

        metric = self.metric_query_service.metric
        if metric:
            return metric.display_name or metric.name
        return self.policy.query_condition.get("metric_id", "")

    def detect_no_data_alerts(self):
        if not self.policy.no_data_period or not self.policy.source:
            return []

        aggregation_metrics = self.metric_query_service.query_existence_metrics(self.policy.no_data_period)
        aggregation_result = self.metric_query_service.format_aggregation_metrics(aggregation_metrics)

        events = self._exclude_parked_no_data_events(self._build_no_data_events(aggregation_result))

        if events:
            self._log_no_data_events(events, aggregation_metrics)

        return events

    @staticmethod
    def _parked_instance_ids(instance_ids):
        """停采待处理：至少一条采集配置，且全部标记采集节点已删除。"""
        candidate_ids = [instance_id for instance_id in instance_ids if instance_id]
        if not candidate_ids:
            return set()
        any_config = CollectConfig.objects.filter(monitor_instance_id=OuterRef("pk"))
        live_config = CollectConfig.objects.filter(
            monitor_instance_id=OuterRef("pk"),
            executor_node_removed=False,
        )
        return set(
            MonitorInstance.objects.filter(id__in=candidate_ids)
            .annotate(_has_config=Exists(any_config), _has_live_config=Exists(live_config))
            .filter(_has_config=True, _has_live_config=False)
            .values_list("id", flat=True)
        )

    def _exclude_parked_no_data_events(self, events):
        if not events:
            return events
        parked_ids = self._parked_instance_ids(event.get("monitor_instance_id") for event in events)
        if not parked_ids:
            return events
        return [event for event in events if event.get("monitor_instance_id") not in parked_ids]

    def _filter_events_by_scope(self, events):
        return [
            e for e in events if (e.get("monitor_instance_id") or self._extract_monitor_instance_id(e["metric_instance_id"])) in self.instances_map
        ]

    def _extract_monitor_instance_id(self, metric_instance_id: str) -> str:
        if is_metric_instance_fingerprint(metric_instance_id):
            return self._monitor_instance_id_from_dimensions(metric_instance_id)

        resolved_id = self._match_scoped_monitor_instance(metric_instance_id)
        if resolved_id:
            return resolved_id

        method = getattr(
            type(self.metric_query_service),
            "get_monitor_instance_id_from_metric_instance_id",
            None,
        )
        if method:
            return self.metric_query_service.get_monitor_instance_id_from_metric_instance_id(metric_instance_id)

        return self._monitor_instance_id_from_dimensions(metric_instance_id) or extract_monitor_instance_id(metric_instance_id)

    def _monitor_instance_id_from_dimensions(self, metric_instance_id: str) -> str:
        dimensions = self._parse_dimensions(metric_instance_id)
        monitor_key = self._get_monitor_instance_id_key()
        value = dimensions.get(monitor_key) if isinstance(dimensions, dict) else None
        if value in (None, ""):
            return ""
        return str((value,))

    def _match_scoped_monitor_instance(self, metric_instance_id: str) -> str:
        """按对象身份键把指标维度解析回策略选择的监控实例。

        子对象的指标分组可能只保留子键（例如 pod/uid），而数据库实例 ID
        同时包含父、子身份。只在策略范围内唯一匹配时采用候选值，避免跨父对象
        同名子对象被错误归属。
        """
        if not self.instances_map or is_metric_instance_fingerprint(metric_instance_id):
            return ""

        return self._scoped_instance_matcher.resolve(
            parse_instance_id(metric_instance_id),
            self._get_group_by_keys(),
        )

    def _resolve_baseline_monitor_instance_id(self, metric_instance_id: str) -> str:
        baseline_instance_id = self.baselines_map.get(metric_instance_id, "")
        if baseline_instance_id in self.instances_map:
            return baseline_instance_id

        resolved_id = self._extract_monitor_instance_id(metric_instance_id)
        if resolved_id in self.instances_map:
            return resolved_id
        return baseline_instance_id or resolved_id

    def _build_metric_resource_context(self, metric_instance_id: str) -> dict:
        monitor_instance_id = self._extract_monitor_instance_id(metric_instance_id)
        dimensions = self._parse_dimensions(metric_instance_id)
        return {
            "monitor_instance_id": monitor_instance_id,
            **self._build_resource_context(monitor_instance_id, dimensions),
        }

    def _build_resource_context(self, monitor_instance_id: str, dimensions: dict | None = None) -> dict:
        resource_name = self.instances_map.get(monitor_instance_id, monitor_instance_id)
        display_values = overlay_dimension_field_values(
            self.display_variable_map.get(monitor_instance_id, {}),
            dimensions or {},
            self.display_field_label_map,
        )
        context = {
            "resource_id": monitor_instance_id,
            "resource_name": resource_name,
            "resource_ip": self.resource_ip_map.get(monitor_instance_id, ""),
            "parent_resource_id": "",
            "parent_resource_name": "",
            **display_values,
        }

        monitor_object = getattr(self.policy, "monitor_object", None)
        parent = getattr(monitor_object, "parent", None)
        if not getattr(monitor_object, "parent_id", None) or parent is None:
            return context

        instance_values = parse_instance_id(monitor_instance_id)
        parent_key_count = len(getattr(parent, "instance_id_keys", None) or [])
        if not parent_key_count or len(instance_values) < parent_key_count:
            return context

        parent_resource_id = str(tuple(instance_values[:parent_key_count]))
        context.update(
            parent_resource_id=parent_resource_id,
            parent_resource_name=self.parent_instances_map.get(parent_resource_id, parent_resource_id),
        )
        return context

    def _build_no_data_events(self, aggregation_result):
        events = []
        no_data_alert_name = self.policy.no_data_alert_name or "no data"
        monitor_object_name = self.policy.monitor_object.name if self.policy.monitor_object else ""
        metric_name = self._get_metric_display_name()
        no_data_level = self.policy.no_data_level or "warning"

        baseline_keys = self._get_baseline_keys()

        for metric_instance_id in baseline_keys:
            if metric_instance_id in aggregation_result:
                continue

            monitor_instance_id = self._resolve_baseline_monitor_instance_id(metric_instance_id)
            dimensions = self._parse_dimensions(metric_instance_id)
            resource_context = self._build_resource_context(monitor_instance_id, dimensions)
            resource_name = resource_context["resource_name"]
            dimension_str = self._format_dimension_str(dimensions)
            display_name = f"{resource_name} - {dimension_str}" if dimension_str else resource_name
            group_by_keys = self._get_group_by_keys()
            sub_dimension_keys = [k for k in group_by_keys if k != "instance_id"]
            dimension_value = format_dimension_value(
                dimensions,
                ordered_keys=sub_dimension_keys,
                name_map=self._build_dimension_name_map(),
            )

            template_context = {
                "metric_instance_id": metric_instance_id,
                "monitor_instance_id": monitor_instance_id,
                "instance_name": display_name,
                "resource_name": resource_name,
                "monitor_object": monitor_object_name,
                "metric_name": metric_name,
                "level": no_data_level,
                "value": "",
                "dimension_value": dimension_value,
                **resource_context,
            }
            template_context.update(self._build_metric_template_vars(dimensions))

            template = Template(no_data_alert_name)
            content = template.safe_substitute(template_context)

            events.append(
                {
                    "metric_instance_id": metric_instance_id,
                    "monitor_instance_id": monitor_instance_id,
                    "dimensions": dimensions,
                    "value": None,
                    "level": "no_data",
                    "content": content,
                }
            )
        return events

    def _parse_dimensions(self, metric_instance_id: str) -> dict:
        stored = self.baseline_dimensions.get(metric_instance_id)
        if isinstance(stored, dict) and stored:
            return stored
        if is_metric_instance_fingerprint(metric_instance_id):
            return {}
        keys = self._get_group_by_keys()
        return build_dimensions(metric_instance_id, keys)

    def _get_group_by_keys(self) -> list:
        method = getattr(type(self.metric_query_service), "get_result_group_by", None)
        if method:
            return self.metric_query_service.get_result_group_by()

        instance_id_keys = getattr(self.metric_query_service, "instance_id_keys", None)
        if self.policy.query_condition.get("type") == "formula" and isinstance(instance_id_keys, (list, tuple)) and instance_id_keys:
            return list(instance_id_keys)
        return self.policy.group_by or []

    def _get_monitor_instance_id_key(self) -> str:
        method = getattr(type(self.metric_query_service), "get_monitor_instance_id_key", None)
        if method:
            return self.metric_query_service.get_monitor_instance_id_key()

        group_by_keys = self._get_group_by_keys()
        if getattr(self.policy, "collect_type", "") == "trap":
            return "source"
        if "instance_id" in group_by_keys:
            return "instance_id"
        return group_by_keys[0] if group_by_keys else ""

    def _format_dimension_str(self, dimensions: dict) -> str:
        return format_dimension_str(dimensions)

    def _build_metric_template_vars(self, dimensions: dict) -> dict:
        return build_metric_template_vars(dimensions)

    def _build_dimension_name_map(self) -> dict:
        metric = self.metric_query_service.metric
        if not metric:
            return {}

        name_map = {}
        for item in metric.dimensions or []:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            if not name:
                continue
            display_name = item.get("display_name") or item.get("description") or name
            name_map[name] = display_name

        return name_map

    def _log_alert_events(self, alert_events, vm_data):
        logger.info(f"=======alert events: {alert_events}")
        logger.info(f"=======alert events search result: {vm_data}")
        logger.info(f"=======alert events resource scope: {self.instances_map.keys()}")

    def _log_no_data_events(self, events, aggregation_metrics):
        logger.info(f"-------no data events: {events}")
        logger.info(f"-------no data events search result: {aggregation_metrics}")
        logger.info(f"-------no data events resource scope: {self.instances_map.keys()}")

    def count_events(self, alert_events, info_events):
        alerts_map = {self._get_alert_metric_instance_id(alert): alert.id for alert in self.active_alerts if alert.alert_type == "alert"}

        info_alert_ids = {alerts_map[event["metric_instance_id"]] for event in info_events if event["metric_instance_id"] in alerts_map}

        alert_alert_ids = {alerts_map[event["metric_instance_id"]] for event in alert_events if event["metric_instance_id"] in alerts_map}

        self._increment_info_count(info_alert_ids)
        self._clear_info_count(alert_alert_ids)

    def _get_alert_metric_instance_id(self, alert) -> str:
        if alert.metric_instance_id:
            return alert.metric_instance_id
        return str((alert.monitor_instance_id,))

    def _clear_info_count(self, alert_ids):
        if not alert_ids:
            return
        MonitorAlert.objects.filter(id__in=list(alert_ids)).update(info_event_count=0)

    def _increment_info_count(self, alert_ids):
        if not alert_ids:
            return
        MonitorAlert.objects.filter(id__in=list(alert_ids)).update(info_event_count=F("info_event_count") + 1)

    def _recovery_values_from_info_events(self, alerts, info_events):
        if not info_events:
            return {}
        values_by_metric = {}
        for event in info_events:
            metric_instance_id = event.get("metric_instance_id")
            if metric_instance_id is None or "value" not in event:
                continue
            values_by_metric[metric_instance_id] = event["value"]
        values_by_alert_id = {}
        for alert in alerts:
            metric_instance_id = self._get_alert_metric_instance_id(alert)
            if metric_instance_id in values_by_metric:
                values_by_alert_id[alert.id] = values_by_metric[metric_instance_id]
        return values_by_alert_id

    def recover_threshold_alerts(self, info_events=None):
        if self.policy.recovery_condition <= 0:
            return []

        alert_ids = [alert.id for alert in self.active_alerts if alert.alert_type == "alert"]

        end_time = self.policy.last_run_time
        operation_log = {
            "action": "recovered",
            "reason": "auto_recovered",
            "operator": "system",
            "time": end_time.isoformat() if end_time else None,
        }
        notifier = AlertLifecycleNotifier(self.policy)
        with transaction.atomic():
            alerts_to_recover = list(
                MonitorAlert.objects.select_for_update()
                .filter(
                    id__in=alert_ids,
                    status="new",
                    info_event_count__gte=self.policy.recovery_condition,
                )
                .order_by("id")
            )
            if not alerts_to_recover:
                return []
            for alert in alerts_to_recover:
                alert.status = "recovered"
                alert.end_event_time = end_time
                alert.operator = "system"
                alert.operation_logs = (alert.operation_logs or []) + [operation_log]
                alert.alert_center_notified = False
            MonitorAlert.objects.bulk_update(
                alerts_to_recover,
                fields=["status", "end_event_time", "operator", "operation_logs", "alert_center_notified"],
            )
            recovered_events = record_lifecycle_events(
                alerts_to_recover,
                MonitorEvent.Action.RECOVERED,
                event_time=end_time,
                operator="system",
                reason="auto_recovered",
                values_by_alert_id=self._recovery_values_from_info_events(alerts_to_recover, info_events),
            )
            notifier.enqueue_alert_center_deliveries(
                alerts_to_recover,
                "recovered",
                operator="system",
                reason="auto_recovered",
            )
            transaction.on_commit(
                lambda alerts=tuple(alerts_to_recover): notifier.notify_alerts(
                    alerts,
                    action="recovered",
                    operator="system",
                    reason="auto_recovered",
                )
            )
            return recovered_events

    def recover_no_data_alerts(self):
        if not self.policy.no_data_recovery_period:
            logger.debug(f"Policy {self.policy.id}: no_data_recovery_period not configured, skip recovery")
            return []

        aggregation_metrics = self.metric_query_service.query_existence_metrics(self.policy.no_data_recovery_period)
        logger.debug(f"Policy {self.policy.id}: no_data recovery query returned {len(aggregation_metrics.get('data', {}).get('result', []))} results")

        aggregation_result = self.metric_query_service.format_aggregation_metrics(aggregation_metrics)

        metric_instance_ids_with_data = set(aggregation_result.keys())
        logger.debug(f"Policy {self.policy.id}: metric_instance_ids_with_data = {metric_instance_ids_with_data}")

        no_data_alerts = [alert for alert in self.active_alerts if alert.alert_type == "no_data"]
        logger.debug(f"Policy {self.policy.id}: found {len(no_data_alerts)} active no_data alerts")

        alerts_to_recover = []
        for alert in no_data_alerts:
            alert_metric_id = self._get_alert_metric_instance_id(alert)
            should_recover = alert_metric_id in metric_instance_ids_with_data
            logger.debug(f"Policy {self.policy.id}: alert {alert.id} metric_id={alert_metric_id}, " f"in_data_set={should_recover}")
            if should_recover:
                alerts_to_recover.append(alert)

        if alerts_to_recover:
            end_time = self.policy.last_run_time
            operation_log = {
                "action": "recovered",
                "reason": "auto_recovered",
                "operator": "system",
                "time": end_time.isoformat() if end_time else None,
            }
            notifier = AlertLifecycleNotifier(self.policy)
            with transaction.atomic():
                candidate_ids = [alert.id for alert in alerts_to_recover]
                alerts_to_recover = list(
                    MonitorAlert.objects.select_for_update().filter(id__in=candidate_ids, status="new", alert_type="no_data").order_by("id")
                )
                if not alerts_to_recover:
                    return []
                for alert in alerts_to_recover:
                    alert.status = "recovered"
                    alert.end_event_time = end_time
                    alert.operator = "system"
                    alert.operation_logs = (alert.operation_logs or []) + [operation_log]
                    alert.alert_center_notified = False
                MonitorAlert.objects.bulk_update(
                    alerts_to_recover,
                    fields=["status", "end_event_time", "operator", "operation_logs", "alert_center_notified"],
                )
                recovered_events = record_lifecycle_events(
                    alerts_to_recover,
                    MonitorEvent.Action.RECOVERED,
                    event_time=end_time,
                    operator="system",
                    reason="auto_recovered",
                )
                notifier.enqueue_alert_center_deliveries(
                    alerts_to_recover,
                    "recovered",
                    operator="system",
                    reason="auto_recovered",
                )
                transaction.on_commit(
                    lambda alerts=tuple(alerts_to_recover): notifier.notify_alerts(
                        alerts,
                        action="recovered",
                        operator="system",
                        reason="auto_recovered",
                    )
                )
            logger.info(f"Policy {self.policy.id}: recovered {len(alerts_to_recover)} no_data alerts")
            return recovered_events
        logger.debug(f"Policy {self.policy.id}: no no_data alerts to recover")
        return []

    def _get_baseline_keys(self) -> set:
        if self.baselines_map:
            return set(self.baselines_map)
        if self._policy_belongs_to_group():
            return set()
        return set(self.instances_map)

    def _policy_belongs_to_group(self) -> bool:
        cached = getattr(self, "_is_group_rule", None)
        if cached is not None:
            return cached
        from apps.monitor.models import PolicyGroupRule

        self._is_group_rule = PolicyGroupRule.objects.filter(policy_id=self.policy.id).exists()
        return self._is_group_rule
