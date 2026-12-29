"""快照记录服务 - 负责告警生命周期的指标快照记录"""

from datetime import datetime, timedelta, timezone

from django.db import transaction

from apps.core.logger import celery_logger as logger
from apps.core.logger import safe_exception_info
from apps.monitor.models import MonitorAlertMetricSnapshot, MonitorAlertSnapshotPoint, MonitorEventRawData
from apps.monitor.services.alert_snapshot_policy import should_record_point
from apps.monitor.services.policy_methods import COMPARE_MODE_ABSOLUTE, period_to_seconds
from apps.monitor.services.policy_multi import first_level_query, is_multi_query
from apps.monitor.tasks.utils.policy_calculate import _parse_finite_float
from apps.monitor.utils.dimension import is_metric_instance_fingerprint, metric_instance_storage_key, parse_instance_id


class SnapshotRecorder:
    """快照记录服务"""

    def __init__(self, policy, instances_map: dict, active_alerts, metric_query_service):
        self.policy = policy
        self.instances_map = instances_map
        self.active_alerts = active_alerts
        self.metric_query_service = metric_query_service
        self._overlay_value_maps = None

    def _get_alert_metric_instance_id(self, alert) -> str:
        """获取告警的 metric_instance_id，兼容旧数据"""
        if alert.metric_instance_id:
            return alert.metric_instance_id
        return str((alert.monitor_instance_id,))

    def record_snapshots_for_active_alerts(self, info_events=None, event_objs=None, new_alerts=None):
        """为活跃告警创建或更新指标快照 - 合并告警下所有事件的快照数据"""
        all_active_alerts = list(self.active_alerts)
        if new_alerts:
            all_active_alerts.extend(new_alerts)

        if not all_active_alerts:
            return

        instance_raw_data_map = self._build_instance_raw_data_map(event_objs, info_events)
        level_map = self._build_instance_level_map(info_events)

        event_map = {}
        if event_objs:
            for event_obj in event_objs:
                event_map.setdefault(event_obj.alert_id, []).append(event_obj)

        new_alert_ids = {alert.id for alert in new_alerts} if new_alerts else set()
        scan_time = self.policy.last_run_time
        header_map = self._load_snapshot_headers([alert.id for alert in all_active_alerts])
        recording_alerts = []
        record_plan = {}

        for alert in all_active_alerts:
            metric_id = self._get_alert_metric_instance_id(alert)
            is_new_alert = alert.id in new_alert_ids
            related_events = event_map.get(alert.id, [])
            always_record = bool(related_events) or is_new_alert
            header = header_map.get(alert.id) or {}
            last_point_time = _aware_datetime(header.get("last_point_time"))
            last_level = header.get("last_point_level") or None
            scan_level = self._scan_level_for_alert(alert, metric_id, instance_raw_data_map, level_map)
            if not always_record and not should_record_point(
                alert_id=alert.id,
                started_at=alert.start_event_time or alert.created_at,
                scan_time=scan_time,
                last_point_time=last_point_time,
                last_level=last_level,
                level=scan_level,
            ):
                continue
            recording_alerts.append(alert)
            record_plan[alert.id] = {
                "related_events": related_events,
                "is_new_alert": is_new_alert,
                "scan_level": scan_level,
                "has_header": alert.id in header_map,
            }

        fallback_raw_data_map = self._query_fallback_raw_data_map(recording_alerts, instance_raw_data_map)

        pending_headers = []
        pending_points = []
        pending_header_updates = []
        for alert in recording_alerts:
            plan = record_plan[alert.id]
            metric_id = self._get_alert_metric_instance_id(alert)
            is_no_data_alert = alert.alert_type == "no_data"
            # 无数据告警只保留「告警前一个点 + 之后的空窗」。阈值窗口里残留的
            # 采样点（info/event raw_data）不能按 metric_instance_id 贴过来。
            raw_data = {} if is_no_data_alert else instance_raw_data_map.get(metric_id, {})
            used_fallback = False
            if not raw_data and not is_no_data_alert:
                raw_data = fallback_raw_data_map.get(metric_id, {})
                used_fallback = bool(raw_data)

            related_events = plan["related_events"]
            is_new_alert = plan["is_new_alert"]
            point_level = None if used_fallback else plan["scan_level"]
            # 无数据告警即使没有 raw_data 也需要记录快照（记录"仍然无数据"状态）
            if not (related_events or raw_data or is_new_alert or is_no_data_alert):
                continue
            try:
                built_points = self._build_alert_snapshot_points(
                    alert,
                    related_events,
                    raw_data,
                    scan_time,
                    is_new_alert,
                    is_no_data_alert,
                    point_level,
                    create_header=not plan["has_header"],
                )
            except Exception as exc:
                logger.error(
                    "event=alert_snapshot_write_failed alert_id=%s policy_id=%s failed_stage=snapshot_build error_type=%s",
                    alert.id,
                    self.policy.id,
                    type(exc).__name__,
                    exc_info=safe_exception_info(exc),
                )
                continue
            if not built_points:
                continue
            if not plan["has_header"]:
                pending_headers.append(
                    MonitorAlertMetricSnapshot(
                        alert_id=alert.id,
                        policy_id=self.policy.id,
                        monitor_instance_id=alert.monitor_instance_id,
                        snapshots="",
                    )
                )
            pending_points.extend(built_points)
            latest = max(built_points, key=lambda point: point.snapshot_time)
            latest_level = (latest.data or {}).get("level")
            if not latest_level:
                latest_level = (header_map.get(alert.id) or {}).get("last_point_level") or ""
            pending_header_updates.append(
                {
                    "alert_id": alert.id,
                    "last_point_time": latest.snapshot_time,
                    "last_point_level": latest_level,
                }
            )

        if pending_headers or pending_points or pending_header_updates:
            self._persist_snapshot_points(pending_headers, pending_points, pending_header_updates)

    def _build_instance_raw_data_map(self, event_objs, info_events):
        """构建 metric_instance_id 到原始数据的映射"""
        instance_raw_data_map = {}

        if event_objs:
            event_ids = [event_obj.id for event_obj in event_objs]
            raw_data_objs = MonitorEventRawData.objects.filter(event_id__in=event_ids).select_related("event")

            for raw_data_obj in raw_data_objs:
                event = raw_data_obj.event
                metric_id = event.metric_instance_id or str((event.monitor_instance_id,))
                instance_raw_data_map[metric_id] = raw_data_obj.data

        if info_events:
            for event in info_events:
                metric_id = event.get("metric_instance_id", "")
                if not metric_id:
                    monitor_id = event.get("monitor_instance_id", "")
                    metric_id = str((monitor_id,)) if monitor_id else ""
                if event.get("raw_data") and metric_id not in instance_raw_data_map:
                    instance_raw_data_map[metric_id] = event["raw_data"]

        return instance_raw_data_map

    def _metric_id_from_scan_event(self, event):
        metric_id = event.get("metric_instance_id", "")
        if metric_id:
            return metric_id
        monitor_id = event.get("monitor_instance_id", "")
        return str((monitor_id,)) if monitor_id else ""

    def _build_instance_level_map(self, info_events):
        level_map = {}
        if not info_events:
            return level_map
        for event in info_events:
            metric_id = self._metric_id_from_scan_event(event)
            if metric_id and event.get("level"):
                level_map[metric_id] = event["level"]
        return level_map

    def _scan_level_for_alert(self, alert, metric_id, instance_raw_data_map, level_map):
        if alert.alert_type == "no_data":
            return "no_data"
        if metric_id in instance_raw_data_map:
            return level_map.get(metric_id)
        return None

    def _load_snapshot_headers(self, alert_ids):
        if not alert_ids:
            return {}
        rows = MonitorAlertMetricSnapshot.objects.filter(alert_id__in=alert_ids).values(
            "alert_id",
            "last_point_time",
            "last_point_level",
        )
        return {row["alert_id"]: row for row in rows}

    def _query_fallback_raw_data_map(self, alerts, instance_raw_data_map):
        """只为本轮取不到 raw_data 的历史阈值告警按实例范围补查。

        - 只把 miss 的告警所属监控实例编进 selector，不整库拉取；
        - 结果 key 按当前 group_by 构造，历史 metric_instance_id 维度数不一致
          （group_by 已变更）时直接跳过，避免每轮必走且永远命中不了的空转。
        """
        group_by_keys = list(self.metric_query_service.get_result_group_by() or [])
        wanted = set()
        instance_ids = []
        mismatched = 0
        for alert in alerts:
            if alert.alert_type == "no_data":
                continue
            metric_id = self._get_alert_metric_instance_id(alert)
            if instance_raw_data_map.get(metric_id):
                continue
            if not is_metric_instance_fingerprint(metric_id) and len(parse_instance_id(metric_id)) != len(group_by_keys):
                mismatched += 1
                continue
            wanted.add(metric_id)
            instance_ids.append(alert.monitor_instance_id)

        if mismatched:
            logger.debug(
                "event=snapshot_fallback_skipped policy_id=%s reason=group_by_mismatch count=%s",
                self.policy.id,
                mismatched,
            )
        if not wanted:
            return {}

        if self._is_multi():
            return self._query_multi_fallback_raw_data_map(wanted, list(dict.fromkeys(instance_ids)))

        data = self.metric_query_service.query_policy_window_metrics(self.policy.period, list(dict.fromkeys(instance_ids)))
        fallback_raw_data_map = {}
        for metric_info in data.get("data", {}).get("result", []):
            current_metric_id = metric_instance_storage_key(tuple(metric_info["metric"].get(key) for key in group_by_keys))
            if current_metric_id in wanted:
                fallback_raw_data_map[current_metric_id] = metric_info
        return fallback_raw_data_map

    def _build_alert_snapshot_points(
        self,
        alert,
        event_objs,
        raw_data,
        snapshot_time,
        is_new_alert=False,
        is_no_data_alert=False,
        point_level=None,
        create_header=False,
    ):
        points = []
        if is_new_alert and create_header:
            metric_id = self._get_alert_metric_instance_id(alert)
            pre_alert_snapshot = self._build_pre_alert_snapshot(metric_id, snapshot_time, monitor_instance_id=alert.monitor_instance_id)
            if pre_alert_snapshot:
                points.append(self._point_from_data(alert.id, pre_alert_snapshot, snapshot_time=pre_alert_snapshot.get("snapshot_time")))
                logger.debug(
                    "event=alert_snapshot_pre_alert_added alert_id=%s metric_instance_id=%s",
                    alert.id,
                    metric_id,
                )

        if is_no_data_alert:
            raw_data = {}

        if event_objs:
            for event_obj in event_objs:
                event_snapshot = {
                    "type": "event",
                    "event_id": event_obj.id,
                    "event_time": event_obj.event_time.isoformat() if event_obj.event_time else None,
                    "snapshot_time": snapshot_time.isoformat(),
                    "raw_data": raw_data,
                    "level": event_obj.level,
                    **self._snapshot_compare_fields(alert, raw_data, event_obj),
                }
                points.append(self._point_from_data(alert.id, event_snapshot, snapshot_time=snapshot_time, event_id=event_obj.id))
                logger.debug(
                    "event=alert_snapshot_event_added alert_id=%s event_id=%s",
                    alert.id,
                    event_obj.id,
                )
        elif raw_data:
            info_snapshot = {
                "type": "info",
                "snapshot_time": snapshot_time.isoformat(),
                "raw_data": raw_data,
                "level": point_level,
                **self._snapshot_compare_fields(alert, raw_data),
            }
            points.append(self._point_from_data(alert.id, info_snapshot, snapshot_time=snapshot_time))
            logger.debug(
                "event=alert_snapshot_info_added alert_id=%s snapshot_time=%s",
                alert.id,
                snapshot_time.isoformat(),
            )
        elif is_no_data_alert:
            snapshot_time_str = snapshot_time.isoformat()
            no_data_snapshot = {
                "type": "no_data",
                "event_time": snapshot_time_str,
                "snapshot_time": snapshot_time_str,
                "raw_data": {},
                "level": "no_data",
            }
            points.append(self._point_from_data(alert.id, no_data_snapshot, snapshot_time=snapshot_time))
            logger.debug(
                "event=alert_snapshot_no_data_added alert_id=%s snapshot_time=%s",
                alert.id,
                snapshot_time_str,
            )
        return points

    def _point_from_data(self, alert_id, data, snapshot_time, event_id=""):
        parsed_time = snapshot_time if isinstance(snapshot_time, datetime) else _parse_snapshot_time(snapshot_time)
        return MonitorAlertSnapshotPoint(
            alert_id=alert_id,
            point_type=data.get("type") or "info",
            snapshot_time=parsed_time,
            event_id=event_id or data.get("event_id") or "",
            data=data,
        )

    def _persist_snapshot_points(self, pending_headers, pending_points, pending_header_updates):
        try:
            with transaction.atomic():
                if pending_headers:
                    MonitorAlertMetricSnapshot.objects.bulk_create(pending_headers)
                if pending_points:
                    MonitorAlertSnapshotPoint.objects.bulk_create(pending_points, ignore_conflicts=True)
                if pending_header_updates:
                    headers = {
                        row.alert_id: row
                        for row in MonitorAlertMetricSnapshot.objects.filter(alert_id__in=[item["alert_id"] for item in pending_header_updates]).only(
                            "id", "alert_id", "last_point_time", "last_point_level"
                        )
                    }
                    to_update = []
                    for item in pending_header_updates:
                        header = headers.get(item["alert_id"])
                        if header is None:
                            continue
                        header.last_point_time = item["last_point_time"]
                        header.last_point_level = item["last_point_level"]
                        to_update.append(header)
                    if to_update:
                        MonitorAlertMetricSnapshot.objects.bulk_update(to_update, ["last_point_time", "last_point_level"])
            logger.debug(
                "event=alert_snapshot_saved policy_id=%s alert_count=%s point_count=%s",
                self.policy.id,
                len(pending_header_updates),
                len(pending_points),
            )
        except Exception as exc:
            logger.error(
                "event=alert_snapshot_write_failed policy_id=%s failed_stage=snapshot_write error_type=%s",
                self.policy.id,
                type(exc).__name__,
                exc_info=safe_exception_info(exc),
            )

    def _build_pre_alert_snapshot(self, metric_instance_id, current_snapshot_time, monitor_instance_id=None):
        """构建告警前快照数据；只查该告警所属实例，不按策略全范围拉取。"""
        period_seconds = period_to_seconds(self.policy.period)
        pre_alert_time = datetime.fromtimestamp(current_snapshot_time.timestamp() - period_seconds, tz=timezone.utc)

        min_time = datetime.now(timezone.utc) - timedelta(days=7)
        if pre_alert_time < min_time:
            logger.warning(
                "event=alert_snapshot_pre_alert_skipped policy_id=%s reason=too_early metric_instance_id=%s",
                self.policy.id,
                metric_instance_id,
            )
            return None

        group_by_keys = self.metric_query_service.get_result_group_by()
        instance_ids = [monitor_instance_id] if monitor_instance_id else None

        if self._is_multi():
            try:
                raw_data = self._query_multi_raw_for_instance(
                    metric_instance_id,
                    instance_ids,
                    end_timestamp=int(pre_alert_time.timestamp()),
                )
            except Exception as exc:
                logger.error(
                    "event=alert_snapshot_pre_alert_query_failed policy_id=%s failed_stage=pre_alert_query error_type=%s",
                    self.policy.id,
                    type(exc).__name__,
                )
                return None
            if not raw_data:
                logger.warning(
                    "event=alert_snapshot_pre_alert_missing policy_id=%s metric_instance_id=%s",
                    self.policy.id,
                    metric_instance_id,
                )
                return None
            snapshot = {
                "type": "pre_alert",
                "snapshot_time": pre_alert_time.isoformat(),
                "raw_data": raw_data,
            }
            snapshot.update(self._compare_fields_for_raw(metric_instance_id, raw_data))
            return snapshot

        try:
            pre_alert_metrics = self.metric_query_service.query_policy_window_metrics(
                self.policy.period,
                instance_ids=instance_ids,
                end_timestamp=int(pre_alert_time.timestamp()),
            )
        except Exception as e:
            logger.error(
                "event=alert_snapshot_pre_alert_query_failed policy_id=%s failed_stage=pre_alert_query error_type=%s",
                self.policy.id,
                type(e).__name__,
            )
            return None

        raw_data = {}
        for metric_info in pre_alert_metrics.get("data", {}).get("result", []):
            current_metric_id = metric_instance_storage_key(tuple(metric_info["metric"].get(key) for key in group_by_keys))

            if current_metric_id == metric_instance_id:
                raw_data = metric_info
                break

        if not raw_data:
            logger.warning(
                "event=alert_snapshot_pre_alert_missing policy_id=%s metric_instance_id=%s",
                self.policy.id,
                metric_instance_id,
            )
            return None

        logger.debug(
            "event=alert_snapshot_pre_alert_built policy_id=%s metric_instance_id=%s",
            self.policy.id,
            metric_instance_id,
        )
        snapshot = {
            "type": "pre_alert",
            "snapshot_time": pre_alert_time.isoformat(),
            "raw_data": raw_data,
        }
        snapshot.update(self._compare_fields_for_raw(metric_instance_id, raw_data))
        return snapshot

    def _overlay_maps(self):
        if self._overlay_value_maps is None:
            self._overlay_value_maps = self.metric_query_service.query_overlay_last_values()
        return self._overlay_value_maps

    def _snapshot_compare_fields(self, alert, raw_data, event_obj=None):
        metric_id = self._get_alert_metric_instance_id(alert)
        event_value = getattr(event_obj, "value", None) if event_obj is not None else None
        return self._compare_fields_for_raw(metric_id, raw_data, event_value)

    def _is_multi(self) -> bool:
        return is_multi_query(getattr(self.policy, "query_condition", None) or {})

    def _query_multi_fallback_raw_data_map(self, wanted, instance_ids):
        fallback = {}
        for metric_instance_id in wanted:
            raw_data = self._query_multi_raw_for_instance(metric_instance_id, instance_ids)
            if raw_data:
                fallback[metric_instance_id] = raw_data
        return fallback

    def _query_multi_raw_for_instance(self, metric_instance_id, instance_ids, end_timestamp=None):
        payloads = self.metric_query_service.query_multi_window_metrics(
            self.policy.period,
            instance_ids=instance_ids,
            end_timestamp=end_timestamp,
        )
        converted = {}
        for condition in self.metric_query_service.multi_conditions():
            ref = condition.get("ref")
            converted[ref] = self.metric_query_service.convert_condition_values(
                payloads.get(ref) or {"data": {"result": []}},
                condition,
            )
        return self._assemble_multi_raw(converted, metric_instance_id)

    def _assemble_multi_raw(self, payloads_by_ref, metric_instance_id):
        conditions = self.metric_query_service.multi_conditions()
        if not conditions:
            return {}
        anchor = conditions[0]
        anchor_group_by = list(anchor.get("group_by") or [])
        anchor_item = None
        for item in (payloads_by_ref.get(anchor.get("ref")) or {}).get("data", {}).get("result", []):
            key = metric_instance_storage_key(tuple((item.get("metric") or {}).get(label) for label in anchor_group_by))
            if key == metric_instance_id:
                anchor_item = item
                break
        if anchor_item is None:
            return {}
        series = {anchor.get("ref"): anchor_item}
        condition_values = {}
        anchor_value = _last_series_value(anchor_item)
        if anchor_value is not None:
            condition_values[anchor.get("ref")] = anchor_value
        for condition in conditions[1:]:
            ref = condition.get("ref")
            group_by = list(condition.get("group_by") or [])
            join_key = tuple((anchor_item.get("metric") or {}).get(label) for label in group_by)
            matched = None
            for item in (payloads_by_ref.get(ref) or {}).get("data", {}).get("result", []):
                item_key = tuple((item.get("metric") or {}).get(label) for label in group_by)
                if item_key == join_key:
                    matched = item
                    break
            if matched is None:
                return {}
            series[ref] = matched
            value = _last_series_value(matched)
            if value is not None:
                condition_values[ref] = value
        return {"series": series, "condition_values": condition_values}

    def _compare_fields_for_raw(self, metric_instance_id, raw_data, event_value=None):
        if isinstance(raw_data, dict) and isinstance(raw_data.get("series"), dict):
            return self._multi_compare_fields(raw_data, event_value)
        compared = _parse_finite_float(event_value)
        if compared is None:
            values = (raw_data or {}).get("values") or []
            if values and isinstance(values[-1], (list, tuple)) and len(values[-1]) >= 2:
                compared = _parse_finite_float(values[-1][1])
        current_map, baseline_map = self._overlay_maps()
        current = current_map.get(metric_instance_id)
        baseline = baseline_map.get(metric_instance_id)
        compare_mode = getattr(self.policy, "compare_mode", None) or COMPARE_MODE_ABSOLUTE
        if compare_mode in ("", COMPARE_MODE_ABSOLUTE) and compared is not None:
            current = compared
            baseline = None
        result_unit = self.metric_query_service.get_effective_calculation_unit() or ""
        return {
            "current_value": current,
            "baseline_value": baseline,
            "compared_value": compared,
            "result_unit": result_unit,
        }

    def _multi_compare_fields(self, raw_data, event_value=None):
        primary = first_level_query(getattr(self.policy, "query_condition", None) or {})
        ref = primary.get("ref")
        series = (raw_data.get("series") or {}).get(ref) or {}
        compared = _parse_finite_float(event_value)
        if compared is None:
            compared = _last_series_value(series)
        condition_values = raw_data.get("condition_values") or {}
        result_unit = ""
        if primary and hasattr(self.metric_query_service, "condition_result_unit"):
            result_unit = self.metric_query_service.condition_result_unit(primary) or ""
        return {
            "current_value": compared,
            "baseline_value": None,
            "compared_value": compared,
            "result_unit": result_unit,
            "condition_values": condition_values,
        }


def _last_series_value(series_item):
    values = (series_item or {}).get("values") or []
    if values and isinstance(values[-1], (list, tuple)) and len(values[-1]) >= 2:
        return _parse_finite_float(values[-1][1])
    return None


def _parse_snapshot_time(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return _aware_datetime(value)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return _aware_datetime(parsed)


def _aware_datetime(value):
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value
