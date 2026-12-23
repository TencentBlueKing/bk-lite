import hashlib
import math
import re
import time
import uuid

from django.db import transaction

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.logger import monitor_logger as logger
from apps.core.models.maintainer_info import maintainer_kwargs
from apps.core.utils.current_team_scope import _normalize_organization_ids
from apps.monitor.constants.database import DatabaseConstants
from apps.monitor.constants.monitor_object import MonitorObjConstants
from apps.monitor.models.collect_config import CollectConfig
from apps.monitor.models.monitor_metrics import Metric
from apps.monitor.models.monitor_object import MonitorInstance, MonitorInstanceOrganization, MonitorObject, MonitorObjectType
from apps.monitor.models.plugin import MonitorPlugin
from apps.monitor.services.host_container_asset_ip import fill_missing_host_container_asset_ips
from apps.monitor.services.list_asset_ip import present_list_asset_ips
from apps.monitor.utils.alert_name_variables import summary_facts_with_model_ip
from apps.monitor.utils.dimension import parse_instance_id
from apps.monitor.utils.display_fields_metrics import (
    DISPLAY_SPARK_ATTR,
    DISPLAY_SPARK_MAX_POINTS,
    DISPLAY_SPARK_STEP,
    DISPLAY_SPARK_TIMEOUT_SECONDS,
    DISPLAY_SPARK_WINDOW_SECONDS,
    display_field_key,
    extract_field_bindings,
    extract_metric_bindings,
)
from apps.monitor.utils.instance import list_reporting_status
from apps.monitor.utils.last_sample import LAST_SAMPLE_LOOKBACK, last_sample_unix_seconds
from apps.monitor.utils.victoriametrics_api import VictoriaMetricsAPI
from apps.monitor.utils.vm_query_batch import run_unique_vm_queries

DISPLAY_METRICS_VM_MAX_WORKERS = 2
_PROMQL_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# 实例 status 映射短 TTL 缓存，缓解列表/轮询重复打 VM。
_INSTANCE_STATUS_CACHE_TTL_SECONDS = 15.0
_INSTANCE_STATUS_CACHE_MAX = 128
_instance_status_cache: dict[str, tuple[float, dict]] = {}
# status 查询硬上限，避免无界 series 打爆 VM；已带 topk/bottomk/limitk 的查询不改写。
STATUS_QUERY_MAX_SERIES = 10000


def _restrict_chain_problems(queryset, chain_problem):
    if not chain_problem:
        return queryset
    from apps.monitor.services.chain_status import restrict_queryset_to_chain_problems

    return restrict_queryset_to_chain_problems(queryset)


class MonitorObjectService:
    @staticmethod
    def _project_instance_identity(qs):
        return qs.only(
            "id",
            "name",
            "interval",
            "cloud_region_id",
            "ip",
            "summary_facts",
            "fallback_sampling_rate",
            "node_id",
            "cmdb_id",
            "created_at",
        )

    @staticmethod
    def validate_new_instance_name_unique(monitor_object_id, monitor_instance_name):
        if not monitor_instance_name:
            return
        exists = MonitorInstance.objects.filter(
            monitor_object_id=monitor_object_id,
            name=monitor_instance_name,
            is_deleted=False,
        ).exists()
        if exists:
            raise BaseAppException("实例名称已存在")

    @staticmethod
    def validate_update_instance_name_unique(instance, monitor_instance_name):
        if not monitor_instance_name or instance.name == monitor_instance_name:
            return
        exists = (
            MonitorInstance.objects.filter(
                monitor_object_id=instance.monitor_object_id,
                name=monitor_instance_name,
                is_deleted=False,
            )
            .exclude(id=instance.id)
            .exists()
        )
        if exists:
            raise BaseAppException("实例名称已存在")

    @staticmethod
    def clear_instance_status_cache() -> None:
        _instance_status_cache.clear()

    @staticmethod
    def get_instances_by_metric(metric: str, instance_id_keys: list):
        """获取监控对象实例"""
        if not metric:
            return {}

        from apps.monitor.utils.script_series_isolation import isolate_status_timestamp_query

        # 默认状态按原始样本时间排除脚本序列。脚本探测自己已带 collect_type，不会被改写。
        metric = isolate_status_timestamp_query(metric)
        cache_key = hashlib.md5(f"{metric}|{','.join(instance_id_keys or [])}".encode("utf-8")).hexdigest()
        now = time.monotonic()
        cached = _instance_status_cache.get(cache_key)
        if cached and now - cached[0] < _INSTANCE_STATUS_CACHE_TTL_SECONDS:
            return cached[1]

        from apps.monitor.services.metrics import Metrics

        query = metric
        if not Metrics.query_already_limited(query):
            query = f"limitk({STATUS_QUERY_MAX_SERIES}, {query})"

        metrics = VictoriaMetricsAPI().query(query, step=LAST_SAMPLE_LOOKBACK)
        instance_map = {}
        for metric_info in metrics.get("data", {}).get("result", []):
            instance_id = str(tuple(metric_info["metric"].get(i) for i in instance_id_keys))
            if not instance_id:
                continue
            _time = last_sample_unix_seconds(metric_info)
            if _time is None:
                continue
            agent_id = metric_info.get("metric", {}).get("agent_id")

            if instance_id not in instance_map:
                instance_map[instance_id] = {
                    "instance_id": instance_id,
                    "agent_id": agent_id,
                    "time": _time,
                }
            else:
                if _time > instance_map[instance_id]["time"]:
                    instance_map[instance_id] = {
                        "instance_id": instance_id,
                        "agent_id": agent_id,
                        "time": _time,
                    }

        if len(_instance_status_cache) >= _INSTANCE_STATUS_CACHE_MAX:
            _instance_status_cache.clear()
        _instance_status_cache[cache_key] = (now, instance_map)
        return instance_map

    @staticmethod
    def plugin_status_query_covers_identity(status_query, instance_id_keys) -> bool:
        """插件 status_query 必须带出对象全部身份标签，才能用来过滤实例列表。"""
        if not status_query or not instance_id_keys:
            return False
        labels = set(_PROMQL_IDENT_RE.findall(str(status_query)))
        return all(str(key) in labels for key in instance_id_keys)

    @staticmethod
    def _safe_get_instances_by_metric(metric: str, instance_id_keys: list):
        """状态存储不可用时保留数据库实例，并将实时状态降级为不可用。"""
        try:
            return MonitorObjectService.get_instances_by_metric(metric, instance_id_keys)
        except Exception:
            logger.exception("查询监控实例实时状态失败，列表将保留数据库实例并标记为不可用")
            return {}

    @staticmethod
    def _safe_fill_display_metrics(monitor_object_id, obj_metric_map, result, skip_out_keys=None, include_spark=False):
        """展示指标不可用不应阻断实例身份与基础事实列表。"""
        try:
            MonitorObjectService._fill_display_metrics(
                monitor_object_id,
                obj_metric_map,
                result,
                skip_out_keys=skip_out_keys,
                include_spark=include_spark,
            )
        except Exception:
            logger.exception("回填监控实例展示指标失败，列表将保留基础事实")

    @staticmethod
    def fill_display_metrics_for_instance_ids(monitor_object_id, instance_ids, *, include_spark=False):
        """只回填展示指标，不走列表身份/状态/排序主路径。"""
        if not instance_ids:
            return []
        obj_metric_map = MonitorObject.objects.filter(id=monitor_object_id).values(*MonitorObjConstants.OBJ_KEYS).first()
        if not obj_metric_map:
            raise BaseAppException("Monitor object does not exist")
        result = [{"instance_id": instance_id} for instance_id in instance_ids]
        MonitorObjectService._safe_fill_display_metrics(
            monitor_object_id,
            obj_metric_map,
            result,
            include_spark=include_spark,
        )
        return result

    @staticmethod
    def _filter_visible_organizations(queryset, visible_organization_ids):
        if visible_organization_ids is None:
            return queryset
        try:
            visible_organization_ids = _normalize_organization_ids(visible_organization_ids)
        except BaseAppException:
            return queryset.none()
        return queryset.filter(organization__in=visible_organization_ids)

    @staticmethod
    def add_attr(items: list, visible_organization_ids=None):
        # 状态计算, 补充组织
        org_objs = MonitorInstanceOrganization.objects.filter(monitor_instance_id__in=[i["instance_id"] for i in items])
        org_objs = MonitorObjectService._filter_visible_organizations(org_objs, visible_organization_ids)
        org_map = {}
        for org in org_objs:
            if org.monitor_instance_id not in org_map:
                org_map[org.monitor_instance_id] = set()
            org_map[org.monitor_instance_id].add(org.organization)

        for conf_info in items:
            organizations = list(org_map.get(conf_info["instance_id"], []))
            conf_info["organizations"] = organizations
            conf_info["organization"] = organizations

            if conf_info["time"]:
                conf_info["status"] = list_reporting_status(conf_info["time"])
            else:
                conf_info["status"] = "unavailable"

        MonitorObjectService._attach_operating_system(items)

    @staticmethod
    def _attach_operating_system(items: list) -> None:
        """Fill linux/windows from the bound Node so Host dashboards can hide Linux-only cards."""
        node_ids = [item.get("node_id") for item in items if item.get("node_id")]
        os_map = {}
        if node_ids:
            from apps.node_mgmt.models import Node

            os_map = {
                str(node_id): str(os_value or "").strip().lower()
                for node_id, os_value in Node.objects.filter(id__in=node_ids).values_list("id", "operating_system")
                if str(os_value or "").strip().lower() in {"linux", "windows"}
            }
        for item in items:
            if item.get("operating_system") in {"linux", "windows"}:
                continue
            item["operating_system"] = os_map.get(str(item.get("node_id") or ""), "")

    @staticmethod
    def get_monitor_instance(
        monitor_object_id,
        page,
        page_size,
        name,
        qs,
        add_metrics=False,
        monitor_plugin_id=None,
        visible_organization_ids=None,
        vm_params=None,
        instance_id=None,
        instance_ids=None,
        ordering=None,
        order="asc",
        script_attach_candidates=False,
        chain_problem=False,
    ):
        """获取监控对象实例"""
        from apps.monitor.services.instance_list_ordering import apply_ordering_to_instances, parse_ordering_params

        ordering_key, order_dir = parse_ordering_params(ordering, order)

        monitor_obj = MonitorObject.objects.filter(id=monitor_object_id).first()
        if not monitor_obj:
            raise BaseAppException("Monitor object does not exist")

        qs = qs.filter(
            monitor_object_id=monitor_object_id,
            is_deleted=False,
            is_active=True,
        )
        # 可选精确主键过滤（存储键形态，如 "('h1',)"）；与 name 模糊互不干扰。
        # instance_ids 优先于单值 instance_id，供已选资产回填等批量场景使用。
        if instance_ids:
            qs = qs.filter(id__in=list(instance_ids))
        elif instance_id:
            qs = qs.filter(id=instance_id)
        from apps.monitor.services.monitor_instance import InstanceSearch

        qs = InstanceSearch.apply_keyword_search(qs, monitor_obj, name)
        monitor_objs = MonitorObject.objects.all().values(*MonitorObjConstants.OBJ_KEYS)
        obj_metric_map = {i["name"]: i for i in monitor_objs}
        obj_metric_map = obj_metric_map.get(monitor_obj.name)
        if not obj_metric_map:
            raise BaseAppException("Monitor object default metric does not exist")

        # Process 主机 / asset.ip / Enum 指标过滤在 list 与 search 共用同一套规则。
        qs = InstanceSearch.apply_process_instance_filters(
            qs,
            monitor_obj.name,
            vm_params,
            monitor_object_id=monitor_obj.id,
        )

        instance_id_keys = obj_metric_map.get("instance_id_keys") or []
        status_query = obj_metric_map.get("default_metric", "")
        list_plugin = None
        if monitor_plugin_id:
            plugin = (
                MonitorPlugin.objects.filter(
                    id=monitor_plugin_id,
                    monitor_object=monitor_object_id,
                )
                .only("id", "status_query", "collect_type", "template_type", "template_id")
                .first()
            )
            if not plugin:
                return {"count": 0, "results": []}
            from apps.monitor.services.script_attach import script_plugin_status_probe

            list_plugin = plugin
            script_probe = script_plugin_status_probe(plugin, instance_id_keys)
            if script_probe:
                status_query = script_probe
            # 复合插件（K8S Cluster/Pod/Node）共用集群级 status_query。
            # 派生对象身份键更长，硬套插件查询会拼出 ('cluster', None) 把列表洗空。
            elif plugin.status_query and MonitorObjectService.plugin_status_query_covers_identity(
                plugin.status_query,
                instance_id_keys,
            ):
                status_query = plugin.status_query

        if script_attach_candidates:
            from apps.monitor.services.script_attach import exclude_script_only_instances

            qs = exclude_script_only_instances(qs)

        instance_map = MonitorObjectService._safe_get_instances_by_metric(
            status_query,
            instance_id_keys,
        )
        if list_plugin is not None:
            from apps.monitor.services.script_attach import plugin_filter_membership

            script_membership = plugin_filter_membership(monitor_obj, list_plugin)
            if script_membership is not None:
                # 脚本只列出已挂上这份插件的实例。卸载后过期点不再占位。
                qs = qs.filter(id__in=script_membership)
            else:
                qs = qs.filter(id__in=instance_map.keys())

        status_raw = None
        if isinstance(vm_params, dict):
            status_raw = vm_params.get("status")
        qs = InstanceSearch.apply_status_filter_to_qs(qs, instance_map, status_raw)

        # 去除重复，并按创建时间倒序。用户指定列排序时，内存排序会覆盖这一默认序。
        from apps.monitor.services.monitor_instance import order_monitor_instances

        qs = order_monitor_instances(qs.distinct())
        qs = _restrict_chain_problems(qs, chain_problem)

        count = qs.count()
        projected_qs = MonitorObjectService._project_instance_identity(qs)
        skip_out_keys = None

        if ordering_key:
            all_objs = list(projected_qs)
            # 排序阶段先用空 org_map 序列化，分页后再补组织。
            candidates = [MonitorObjectService._serialize_instance_list_item(obj, instance_map, {}) for obj in all_objs]
            fill_missing_host_container_asset_ips(candidates, monitor_obj.name)
            present_list_asset_ips(candidates, monitor_obj.name)
            filled_out_keys = apply_ordering_to_instances(
                monitor_object_id,
                obj_metric_map,
                candidates,
                ordering_key,
                order_dir,
                query_metric_values=MonitorObjectService._query_metric_values,
            )
            if page_size == -1:
                result = candidates
            else:
                start = (page - 1) * page_size
                end = start + page_size
                result = candidates[start:end]
            if filled_out_keys:
                skip_out_keys = set(filled_out_keys)
            page_ids = [item["instance_id"] for item in result]
            org_objs = MonitorInstanceOrganization.objects.filter(monitor_instance_id__in=page_ids)
            org_objs = MonitorObjectService._filter_visible_organizations(org_objs, visible_organization_ids)
            org_map = {}
            for org in org_objs:
                if org.monitor_instance_id not in org_map:
                    org_map[org.monitor_instance_id] = set()
                org_map[org.monitor_instance_id].add(org.organization)
            for item in result:
                item["organizations"] = list(org_map.get(item["instance_id"], []))
        else:
            start = (page - 1) * page_size
            end = start + page_size
            if page_size == -1:
                objs = projected_qs
            else:
                objs = projected_qs[start:end]
            org_objs = MonitorInstanceOrganization.objects.filter(monitor_instance_id__in=[obj.id for obj in objs])
            org_objs = MonitorObjectService._filter_visible_organizations(org_objs, visible_organization_ids)
            org_map = {}
            for org in org_objs:
                if org.monitor_instance_id not in org_map:
                    org_map[org.monitor_instance_id] = set()
                org_map[org.monitor_instance_id].add(org.organization)

            result = []
            for obj in objs:
                result.append(MonitorObjectService._serialize_instance_list_item(obj, instance_map, org_map))
            fill_missing_host_container_asset_ips(result, monitor_obj.name)
            present_list_asset_ips(result, monitor_obj.name)

        if add_metrics and page_size != -1:
            MonitorObjectService._safe_fill_display_metrics(
                monitor_object_id,
                obj_metric_map,
                result,
                skip_out_keys=skip_out_keys,
            )

        MonitorObjectService.add_attr(result, visible_organization_ids)
        if script_attach_candidates:
            from apps.monitor.services.script_attach import fill_script_attach_collector_nodes

            fill_script_attach_collector_nodes(result, visible_organization_ids)

        return dict(count=count, results=result)

    @staticmethod
    def _scoped_metric_query(metric_obj, target_instances):
        """按目标实例拼出与即时展示值相同的 PromQL。"""
        target_ids = [parse_instance_id(inst["instance_id"]) for inst in target_instances]
        query_parts = []
        for i, key in enumerate(metric_obj.instance_id_keys):
            values_set = {re.escape(str(item[i])) for item in target_ids if len(item) > i and item[i] is not None}
            if not values_set:
                continue
            # re.escape 的反斜杠需再做一次 PromQL 字符串转义,否则 VM 侧报 invalid syntax
            values = MonitorObjectService._escape_promql_label_value("|".join(sorted(values_set)))
            query_parts.append(f'{key}=~"{values}"')

        query = metric_obj.query.replace("__$labels__", f"{', '.join(query_parts)}")
        from apps.monitor.utils.script_series_isolation import isolate_metric_query

        return isolate_metric_query(query, metric_obj)

    @staticmethod
    def _query_metric_values(metric_obj, target_instances):
        """对 target_instances 跑该指标的 VM 查询,返回 {instance_id: value}。"""
        query = MonitorObjectService._scoped_metric_query(metric_obj, target_instances)
        vm_api = VictoriaMetricsAPI()
        metrics = vm_api.query(query)
        metric_results = metrics.get("data", {}).get("result", [])
        timestamp_map = MonitorObjectService._query_enum_metric_sample_timestamps(vm_api, query, metric_obj, metric_results)
        target_instance_ids = {inst["instance_id"] for inst in target_instances}
        selected_map = {}
        for metric in metric_results:
            labels = metric.get("metric") or {}
            raw_id = str(tuple(labels.get(i) for i in metric_obj.instance_id_keys))
            instance_id = MonitorObjectService._resolve_vm_result_instance_id(metric_obj, labels, target_instance_ids)
            value = metric["value"][1]
            sample_time = timestamp_map.get((raw_id, MonitorObjectService._vm_metric_signature(metric)))
            if MonitorObjectService._should_replace_display_metric_value(selected_map.get(instance_id), value, sample_time):
                selected_map[instance_id] = {"value": value, "sample_time": sample_time}
        return {instance_id: item["value"] for instance_id, item in selected_map.items()}

    @staticmethod
    def _query_enum_metric_sample_timestamps(vm_api, query, metric_obj, metric_results):
        if (getattr(metric_obj, "data_type", "") or "").lower() != "enum":
            return {}
        instance_counts = {}
        for metric in metric_results:
            instance_id = str(tuple(metric["metric"].get(i) for i in metric_obj.instance_id_keys))
            instance_counts[instance_id] = instance_counts.get(instance_id, 0) + 1
        if not any(count > 1 for count in instance_counts.values()):
            return {}

        timestamp_metrics = vm_api.query(f"timestamp({query})")
        timestamp_map = {}
        for metric in timestamp_metrics.get("data", {}).get("result", []):
            instance_id = str(tuple(metric["metric"].get(i) for i in metric_obj.instance_id_keys))
            try:
                timestamp = float(metric["value"][1])
            except (IndexError, TypeError, ValueError):
                continue
            timestamp_map[(instance_id, MonitorObjectService._vm_metric_signature(metric))] = timestamp
        return timestamp_map

    @staticmethod
    def _vm_metric_signature(metric):
        return tuple(sorted((key, value) for key, value in metric.get("metric", {}).items() if key != "__name__"))

    @staticmethod
    def _resolve_vm_result_instance_id(metric_obj, labels, target_instance_ids):
        """把 VM 标签还原成列表行的 instance_id，兼容裸值与 tuple 存储键。"""
        label_values = tuple(labels.get(key) for key in metric_obj.instance_id_keys)
        instance_id = str(label_values)
        if instance_id in target_instance_ids:
            return instance_id
        for value in label_values:
            value_str = str(value)
            if value_str in target_instance_ids:
                return value_str
            parsed_key = str(parse_instance_id(value_str))
            if parsed_key in target_instance_ids:
                return parsed_key
        return instance_id

    @staticmethod
    def _should_replace_display_metric_value(current, new_value, new_sample_time):
        if current is None:
            return True
        current_sample_time = current.get("sample_time")
        if new_sample_time is not None or current_sample_time is not None:
            if current_sample_time is None:
                return True
            if new_sample_time is None:
                return False
            if new_sample_time != current_sample_time:
                return new_sample_time > current_sample_time

        try:
            return float(new_value) > float(current["value"])
        except (ValueError, TypeError):
            return False

    @staticmethod
    def _build_field_query(metric_obj, labels_str):
        """按实例标签过滤条件拼出字段展示列的取数查询。"""
        query_template = (getattr(metric_obj, "query", "") or "").strip()
        from apps.monitor.utils.script_series_isolation import isolate_metric_query

        if "__$labels__" in query_template:
            built = query_template.replace("__$labels__", labels_str)
        else:
            metric_name = (getattr(metric_obj, "name", "") or "").strip()
            if metric_name:
                built = f"{metric_name}{{{labels_str}}}" if labels_str else metric_name
            else:
                built = query_template
        return isolate_metric_query(built, metric_obj)

    @staticmethod
    def query_field_label_values(metric_obj, field):
        """查询该指标全部 series 的 label 取值,返回 {instance_id: field_value}(同实例取最新样本)。

        与 ``_query_metric_field_values`` 的区别是不限定目标实例,供字段展示列的筛选取值与
        候选项收集复用。
        """
        metrics = VictoriaMetricsAPI().query(MonitorObjectService._build_field_query(metric_obj, ""))
        value_map = {}
        time_map = {}
        for metric in metrics.get("data", {}).get("result", []):
            labels = metric.get("metric", {})
            field_value = labels.get(field)
            if field_value in (None, ""):
                continue
            parts = [labels.get(key) for key in metric_obj.instance_id_keys]
            if any(part in (None, "") for part in parts):
                continue
            instance_id = str(tuple(str(part) for part in parts))
            timestamp = metric.get("value", [0])[0]
            if instance_id not in value_map or timestamp >= time_map.get(instance_id, 0):
                value_map[instance_id] = field_value
                time_map[instance_id] = timestamp
        return value_map

    @staticmethod
    def _query_metric_field_values(metric_obj, target_instances, field):
        """对 target_instances 查询指标,返回 VM label 字段值 {instance_id: field_value}。"""
        target_ids = [parse_instance_id(inst["instance_id"]) for inst in target_instances]
        query_parts = []
        for i, key in enumerate(metric_obj.instance_id_keys):
            values_set = {re.escape(str(item[i])) for item in target_ids if len(item) > i and item[i] is not None}
            if not values_set:
                continue
            values = MonitorObjectService._escape_promql_label_value("|".join(sorted(values_set)))
            query_parts.append(f'{key}=~"{values}"')

        labels_str = f"{', '.join(query_parts)}"
        query = MonitorObjectService._build_field_query(metric_obj, labels_str)
        metrics = VictoriaMetricsAPI().query(query)
        target_instance_ids = {inst["instance_id"] for inst in target_instances}
        value_map = {}
        time_map = {}
        for metric in metrics.get("data", {}).get("result", []):
            labels = metric.get("metric", {})
            field_value = labels.get(field)
            if field_value in (None, ""):
                continue
            instance_id = MonitorObjectService._resolve_vm_result_instance_id(metric_obj, labels, target_instance_ids)
            timestamp = metric.get("value", [0])[0]
            if instance_id not in value_map or timestamp >= time_map.get(instance_id, 0):
                value_map[instance_id] = field_value
                time_map[instance_id] = timestamp
        return value_map

    @staticmethod
    def _scope_status_query_to_instances(query, instances, label_key="instance_id"):
        """把 status_query 限制在本页缺该插件的实例上，避免无 instance_id 的全局 any()。"""
        primaries = set()
        for inst in instances:
            parsed = parse_instance_id(inst["instance_id"])
            if parsed and parsed[0] not in (None, ""):
                primaries.add(re.escape(str(parsed[0])))
        if not primaries:
            return query
        values = MonitorObjectService._escape_promql_label_value("|".join(sorted(primaries)))
        matcher = f'{label_key}=~"{values}"'
        key_pattern = re.compile(rf"(?:^|,)\s*{re.escape(label_key)}\s*(=~?|!=)")

        def _replacer(match):
            body = match.group(1).strip()
            if key_pattern.search(body):
                return match.group(0)
            if not body:
                return "{" + matcher + "}"
            return "{" + matcher + "," + body + "}"

        return re.sub(r"\{([^{}]*)\}", _replacer, query)

    @staticmethod
    def _merge_reported_plugin_coverage(monitor_object_id, result, instance_plugin_map, needed_plugins=None):
        """把已上报但无对应 CollectConfig 的插件并入归属，供展示列隔离使用。

        实例只要缺某个展示列插件的 CollectConfig，就要按该插件 status_query 补归属。
        不能因为已经有「别的」插件配置（如本机 Host / WMI）就整行跳过，否则仅上报的
        Host Remote 会在列表留空，详情却仍能凭上报状态画出图表。

        热路径约束：只查展示列真正用到的插件，且 status_query 必须带上本页缺该插件
        的 instance_id=~。交换机对象下几十个品牌插件不能对每个未全覆盖的插件打一次
        无界全局 any()。
        """
        if not result:
            return
        if needed_plugins is not None and not needed_plugins:
            return

        plugin_status_qs = MonitorPlugin.objects.filter(monitor_object=monitor_object_id).exclude(status_query="")
        if needed_plugins is not None:
            plugin_status_qs = plugin_status_qs.filter(name__in=needed_plugins)

        plugin_queries = []
        for plugin_name, status_query in plugin_status_qs.values_list("name", "status_query").distinct():
            query = (status_query or "").strip()
            if not query:
                continue
            missing = [inst for inst in result if plugin_name not in instance_plugin_map.get(inst["instance_id"], set())]
            if not missing:
                continue
            plugin_queries.append((plugin_name, MonitorObjectService._scope_status_query_to_instances(query, missing)))
        if not plugin_queries:
            return

        vm_api = VictoriaMetricsAPI()
        responses, errors = run_unique_vm_queries(
            (query for _, query in plugin_queries),
            lambda query: vm_api.query(query, step=LAST_SAMPLE_LOOKBACK),
            max_workers=DISPLAY_METRICS_VM_MAX_WORKERS,
        )
        for plugin_name, query in plugin_queries:
            if query in errors:
                error = errors[query]
                logger.warning(
                    "回填展示列时查询插件上报状态失败: plugin=%s",
                    plugin_name,
                    exc_info=(type(error), error, error.__traceback__),
                )
                continue
            resp = responses[query]
            reported_primary_ids = {metric["metric"].get("instance_id") for metric in resp.get("data", {}).get("result", [])}
            reported_primary_ids.discard(None)
            if not reported_primary_ids:
                continue
            for inst in result:
                if plugin_name in instance_plugin_map.get(inst["instance_id"], set()):
                    continue
                parsed = parse_instance_id(inst["instance_id"])
                primary = str(parsed[0]) if parsed else None
                if primary in reported_primary_ids:
                    instance_plugin_map.setdefault(inst["instance_id"], set()).add(plugin_name)

    @staticmethod
    def _is_enum_display_metric(metric_obj):
        return (getattr(metric_obj, "data_type", "") or "").lower() == "enum"

    @staticmethod
    def _spark_points_from_samples(samples):
        """丢掉非有限点，只留最近若干个，不补平线。"""
        points = []
        for sample in samples or []:
            if not isinstance(sample, (list, tuple)) or len(sample) < 2:
                continue
            try:
                timestamp = float(sample[0])
                value = float(sample[1])
            except (TypeError, ValueError):
                continue
            if not math.isfinite(timestamp) or not math.isfinite(value):
                continue
            points.append({"time": int(timestamp), "value": value})
        if len(points) > DISPLAY_SPARK_MAX_POINTS:
            points = points[-DISPLAY_SPARK_MAX_POINTS:]
        return points

    @staticmethod
    def _query_metric_sparks(metric_obj, target_instances):
        """同一条展示指标的近 15 分钟序列。多序列时沿用即时值的挑选规则，不改当前值。"""
        if not target_instances:
            return {}
        query = MonitorObjectService._scoped_metric_query(metric_obj, target_instances)
        end = int(time.time())
        start = end - DISPLAY_SPARK_WINDOW_SECONDS
        payload = VictoriaMetricsAPI().query_range(
            query,
            start,
            end,
            step=DISPLAY_SPARK_STEP,
            timeout=DISPLAY_SPARK_TIMEOUT_SECONDS,
        )
        if not isinstance(payload, dict):
            return {}
        series_list = (payload.get("data") or {}).get("result") or []
        target_instance_ids = {inst["instance_id"] for inst in target_instances}
        selected = {}
        for series in series_list:
            labels = series.get("metric") or {}
            instance_id = MonitorObjectService._resolve_vm_result_instance_id(metric_obj, labels, target_instance_ids)
            points = MonitorObjectService._spark_points_from_samples(series.get("values"))
            if not points:
                continue
            last = points[-1]
            current = selected.get(instance_id)
            # 数值列的瞬时查询不取 timestamp，多序列时留下较大的值。趋势跟着这条规则，
            # 不改用更晚的采样，避免迷你图和格子里的当前值来自不同拨测节点。
            if MonitorObjectService._should_replace_display_metric_value(
                None if current is None else {"value": current["value"], "sample_time": None},
                last["value"],
                None,
            ):
                selected[instance_id] = {"points": points, "value": last["value"]}
        return {instance_id: item["points"] for instance_id, item in selected.items()}

    @staticmethod
    def _attach_display_sparks(monitor_object_id, groups):
        """区间查询失败只让该指标没有 spark，瞬时值已经写在行上。"""
        for items in groups.values():
            numeric_items = [item for item in items if not MonitorObjectService._is_enum_display_metric(item[2])]
            if not numeric_items:
                continue
            union = {}
            for _, _, _, eligible in numeric_items:
                for inst in eligible:
                    union[inst["instance_id"]] = inst
            if not union:
                continue
            metric_obj = numeric_items[0][2]
            metric_name = getattr(metric_obj, "name", "") or numeric_items[0][1]
            try:
                spark_map = MonitorObjectService._query_metric_sparks(metric_obj, list(union.values()))
            except Exception as exc:
                logger.warning(
                    "event=display_metric_spark_failed failed_stage=%s error_type=%s monitor_object_id=%s metric=%s",
                    "query_range",
                    type(exc).__name__,
                    monitor_object_id,
                    metric_name,
                )
                continue
            for plugin_name, bound_metric, _, eligible in numeric_items:
                side_key = f"{DISPLAY_SPARK_ATTR}{display_field_key(plugin_name, bound_metric)}"
                for instance in eligible:
                    points = spark_map.get(instance["instance_id"])
                    if points:
                        instance[side_key] = points

    @staticmethod
    def _fill_display_metrics(monitor_object_id, obj_metric_map, result, skip_out_keys=None, include_spark=False):
        """按 display_fields 的 (plugin, metric) 绑定回填展示指标值。

        - 回填 key 用复合 key ``<plugin>::<metric>``(见 display_field_key),避免不同插件的同名
          指标互相覆盖;
        - 按插件(模板)隔离:只把“采集配置或上报状态归属该插件”的实例纳入该绑定取数,
          别的插件的实例该列留空。无 CollectConfig 但已上报的插件仍回填；已有其它插件
          配置时，也不跳过仅上报的插件。上报状态只查展示列用到的插件，并按本页缺该
          插件的实例加上 instance_id=~，避免交换机等多插件对象打无界全局查询。
        - 兼容:绑定缺 plugin(遗留配置)时按指标名匹配、不做隔离、用裸指标名回填;display_fields
          为空时退回 supplementary_indicators(裸指标名,不区分插件)。
        - ``skip_out_keys``: 排序阶段已写入的 out_key，本页补数时跳过同列重复 VM 查询。
        - ``include_spark``: 为真时给非枚举展示列补最近 15 分钟序列。未收到则不查区间。
        """
        skip_out_keys = set(skip_out_keys or ())
        display_fields = obj_metric_map.get("display_fields", [])
        bindings = extract_metric_bindings(display_fields)
        field_bindings = extract_field_bindings(display_fields)

        if not bindings and not field_bindings:
            supplementary = obj_metric_map.get("supplementary_indicators", [])
            if not supplementary:
                return
            from apps.monitor.services.script_attach import is_script_plugin

            for metric_obj in Metric.objects.filter(monitor_object_id=monitor_object_id, name__in=supplementary).select_related("monitor_plugin"):
                # 只按名字取数的旧路径不取脚本指标，同名时不让脚本值盖掉原生列。
                if metric_obj.name in skip_out_keys or is_script_plugin(metric_obj.monitor_plugin):
                    continue
                value_map = MonitorObjectService._query_metric_values(metric_obj, result)
                for instance in result:
                    instance[metric_obj.name] = value_map.get(instance["instance_id"])
            return

        # 实例 -> 其采集配置覆盖的插件名集合(用于按插件隔离)
        instance_plugin_map = {}
        cc_qs = CollectConfig.objects.filter(
            monitor_instance_id__in=[inst["instance_id"] for inst in result],
            monitor_plugin__isnull=False,
        ).values_list("monitor_instance_id", "monitor_plugin__name")
        for inst_id, plugin_name in cc_qs:
            instance_plugin_map.setdefault(inst_id, set()).add(plugin_name)

        # 派生/上报型实例(如 K8s 集群/Pod/Node 经集群内采集器上报,但 bk-lite 侧无 CollectConfig)
        # 也应纳入其「上报插件」的展示列取数;否则插件隔离会把它们一律判为 --。
        needed_plugins = {binding["plugin"] for binding in bindings + field_bindings if binding.get("plugin")}
        MonitorObjectService._merge_reported_plugin_coverage(monitor_object_id, result, instance_plugin_map, needed_plugins=needed_plugins)

        # 同名指标可能分属多个插件,按 (plugin, name) 精确取;另留 name 兜底给遗留无 plugin 的绑定
        from apps.monitor.services.script_attach import is_script_plugin

        metric_by_plugin = {}
        metric_by_name = {}
        for metric_obj in Metric.objects.filter(
            monitor_object_id=monitor_object_id,
            name__in=[b["metric"] for b in bindings + field_bindings],
        ).select_related("monitor_plugin"):
            plugin_name = metric_obj.monitor_plugin.name if metric_obj.monitor_plugin_id else ""
            metric_by_plugin[(plugin_name, metric_obj.name)] = metric_obj
            # 没写插件的旧绑定只认原生指标。脚本指标要显式绑定到脚本插件。
            if not is_script_plugin(metric_obj.monitor_plugin):
                metric_by_name.setdefault(metric_obj.name, metric_obj)

        # 先把每个绑定解析成 (plugin, metric, metric_obj, eligible)
        resolved = []
        for binding in bindings:
            plugin_name, metric_name = binding["plugin"], binding["metric"]
            out_key = display_field_key(plugin_name, metric_name)
            if out_key in skip_out_keys:
                continue
            if plugin_name:
                metric_obj = metric_by_plugin.get((plugin_name, metric_name))
                eligible = [inst for inst in result if plugin_name in instance_plugin_map.get(inst["instance_id"], set())]
            else:
                # 遗留绑定无 plugin:按名取任一插件、不隔离,保持旧行为
                metric_obj = metric_by_name.get(metric_name)
                eligible = result
            if not metric_obj or not eligible:
                continue
            resolved.append((plugin_name, metric_name, metric_obj, eligible))

        # 按「查询模板 + instance_id_keys」分组合并:同名指标(各品牌 query 相同)只发一次 VM 查询,
        # 覆盖该组所有 eligible 实例,再按各绑定的插件分发回各自实例,避免 N 个品牌 = N 次串行查询。
        groups = {}
        for item in resolved:
            metric_obj = item[2]
            # 原生插件查询相同就合并成一次。脚本指标按插件收窄，各自单独查。
            script_plugin_id = metric_obj.monitor_plugin_id if is_script_plugin(metric_obj.monitor_plugin) else None
            group_key = (script_plugin_id, metric_obj.query, tuple(metric_obj.instance_id_keys))
            groups.setdefault(group_key, []).append(item)

        for items in groups.values():
            union = {}
            for _, _, _, eligible in items:
                for inst in eligible:
                    union[inst["instance_id"]] = inst
            value_map = MonitorObjectService._query_metric_values(items[0][2], list(union.values()))
            for plugin_name, metric_name, _, eligible in items:
                out_key = display_field_key(plugin_name, metric_name)
                for instance in eligible:
                    instance[out_key] = value_map.get(instance["instance_id"])

        if include_spark:
            MonitorObjectService._attach_display_sparks(monitor_object_id, groups)

        for binding in field_bindings:
            plugin_name, metric_name, field = binding["plugin"], binding["metric"], binding["field"]
            out_key = display_field_key(plugin_name, metric_name, field)
            if out_key in skip_out_keys:
                continue
            if plugin_name:
                metric_obj = metric_by_plugin.get((plugin_name, metric_name))
                eligible = [inst for inst in result if plugin_name in instance_plugin_map.get(inst["instance_id"], set())]
            else:
                metric_obj = metric_by_name.get(metric_name)
                eligible = result
            if not metric_obj or not eligible:
                continue
            value_map = MonitorObjectService._query_metric_field_values(metric_obj, eligible, field)
            for instance in eligible:
                instance[out_key] = value_map.get(instance["instance_id"])

    @staticmethod
    def _serialize_instance_list_item(obj, instance_map, org_map):
        return {
            "instance_id": obj.id,
            "instance_id_values": list(parse_instance_id(obj.id)),
            "instance_name": obj.name or obj.id,
            "interval": obj.interval,
            "agent_id": instance_map.get(obj.id, {}).get("agent_id", ""),
            "time": instance_map.get(obj.id, {}).get("time", ""),
            "cloud_region_id": obj.cloud_region_id,
            "ip": obj.ip,
            "summary_facts": summary_facts_with_model_ip(obj.summary_facts, obj.ip),
            "fallback_sampling_rate": obj.fallback_sampling_rate,
            "node_id": obj.node_id or "",
            "cmdb_id": obj.cmdb_id or "",
            "organizations": list(org_map.get(obj.id, [])),
        }

    @staticmethod
    def _escape_promql_label_value(value):
        value_str = str(value)
        return value_str.replace("\\", "\\\\").replace('"', '\\"')

    @staticmethod
    def generate_monitor_instance_id(monitor_object_id, monitor_instance_name, interval, actor_context=None):
        """生成监控对象实例ID"""
        obj = MonitorInstance.objects.filter(monitor_object_id=monitor_object_id, name=monitor_instance_name).first()
        if obj:
            obj.interval = interval
            for key, value in maintainer_kwargs(actor_context, include_created=False).items():
                setattr(obj, key, value)
            obj.save()
            return obj.id
        else:
            # 生成一个uui
            instance_id = uuid.uuid4().hex
            MonitorInstance.objects.create(
                id=instance_id,
                name=monitor_instance_name,
                interval=interval,
                monitor_object_id=monitor_object_id,
                **maintainer_kwargs(actor_context),
            )

            return instance_id

    @staticmethod
    def check_monitor_instance(monitor_object_id, instance_info):
        """创建监控对象实例"""

        instance_id = str(tuple([instance_info["instance_id"]]))
        objs = MonitorInstance.objects.filter(id=instance_id).first()
        if objs:
            raise BaseAppException(f"实例已存在：{instance_info['instance_name']}")

    @staticmethod
    def autodiscover_monitor_instance():
        """同步监控实例数据"""
        from apps.monitor.tasks.grouping_rule import sync_instance_and_group

        sync_instance_and_group.delay()

    @staticmethod
    def set_object_order(order_data: list):
        """
        设置监控对象排序
        :param order_data: [{"type": "OS", "object_list": ["Host"]}, ...]
        """
        with transaction.atomic():
            type_updates = []
            object_updates = []

            # 仅当传入多个类型时才更新类型排序（单个类型表示只是对象内部重排）
            update_type_order = len(order_data) > 1

            # 批量收集需要更新的数据
            for idx, item in enumerate(order_data):
                type_id = item.get("type")
                object_list = item.get("object_list", [])

                # 创建或获取分类对象
                obj_type, created = MonitorObjectType.objects.get_or_create(id=type_id, defaults={"order": idx})
                if update_type_order and not created and obj_type.order != idx:
                    obj_type.order = idx
                    type_updates.append(obj_type)

                # 收集需要更新的监控对象
                for name_idx, name in enumerate(object_list):
                    objects = MonitorObject.objects.filter(name=name, type_id=type_id)
                    for obj in objects:
                        if obj.order != name_idx:
                            obj.order = name_idx
                            object_updates.append(obj)

            # 批量更新
            if type_updates:
                MonitorObjectType.objects.bulk_update(
                    type_updates,
                    ["order"],
                    batch_size=DatabaseConstants.MONITOR_OBJECT_BATCH_SIZE,
                )
            if object_updates:
                MonitorObject.objects.bulk_update(
                    object_updates,
                    ["order"],
                    batch_size=DatabaseConstants.MONITOR_OBJECT_BATCH_SIZE,
                )

    @staticmethod
    def descendant_object_ids(root_id):
        """按 parent 关系收集全部后代对象 ID，避免环导致死循环。"""
        descendant_ids = []
        frontier = [root_id]
        seen = {root_id}
        while frontier:
            children = list(MonitorObject.objects.filter(parent_id__in=frontier).exclude(id__in=seen).values_list("id", flat=True))
            descendant_ids.extend(children)
            seen.update(children)
            frontier = children
        return descendant_ids

    @staticmethod
    def set_object_visibility(obj: MonitorObject, is_visible: bool) -> None:
        """切换对象可见性，并同步全部子对象，避免父对象隐藏后子对象仍出现在视图中。"""
        target_ids = [obj.id, *MonitorObjectService.descendant_object_ids(obj.id)]
        with transaction.atomic():
            MonitorObject.objects.filter(id__in=target_ids).update(is_visible=is_visible)

    @staticmethod
    def update_instance(instance_id, name=None, organizations=None, actor_context=None, **extra_fields):
        """更新监控对象实例"""
        instance = MonitorInstance.objects.filter(id=instance_id).first()
        if not instance:
            raise BaseAppException("Monitor instance does not exist")
        if name:
            MonitorObjectService.validate_update_instance_name_unique(instance, name)
            instance.name = name
        for field in ("cloud_region_id", "ip", "fallback_sampling_rate", "auto"):
            if field in extra_fields and extra_fields[field] is not None:
                setattr(instance, field, extra_fields[field])
        for key, value in maintainer_kwargs(actor_context, include_created=False).items():
            setattr(instance, key, value)
        instance.save()

        # 更新组织信息
        if organizations is not None:
            if not organizations:
                raise BaseAppException("至少保留一个组织")
            instance.monitorinstanceorganization_set.all().delete()
            for org in organizations:
                instance.monitorinstanceorganization_set.create(organization=org)

    @staticmethod
    def remove_instances_organizations(instance_ids, organizations):
        """删除监控对象实例组织"""
        if not instance_ids or not organizations:
            return

        with transaction.atomic():
            existing = list(
                MonitorInstanceOrganization.objects.select_for_update()
                .filter(monitor_instance_id__in=instance_ids)
                .values_list("monitor_instance_id", "organization")
            )
            remaining = {}
            remove_set = set(organizations)
            for instance_id, organization in existing:
                if organization not in remove_set:
                    remaining[str(instance_id)] = remaining.get(str(instance_id), 0) + 1
            for instance_id in instance_ids:
                if remaining.get(str(instance_id), 0) < 1:
                    raise BaseAppException("不能移除最后一个组织")
            MonitorInstanceOrganization.objects.filter(monitor_instance_id__in=instance_ids, organization__in=organizations).delete()

    @staticmethod
    def add_instances_organizations(instance_ids, organizations):
        """添加监控对象实例组织"""
        if not instance_ids or not organizations:
            return

        creates = []
        for instance_id in instance_ids:
            for org in organizations:
                creates.append(MonitorInstanceOrganization(monitor_instance_id=instance_id, organization=org))
        MonitorInstanceOrganization.objects.bulk_create(creates, ignore_conflicts=True)

    @staticmethod
    def set_instances_organizations(instance_ids, organizations):
        """设置监控对象实例组织"""
        if not instance_ids:
            return
        if not organizations:
            raise BaseAppException("至少保留一个组织")

        with transaction.atomic():
            # 删除旧的组织关联
            MonitorInstanceOrganization.objects.filter(monitor_instance_id__in=instance_ids).delete()

            # 添加新的组织关联
            creates = []
            for instance_id in instance_ids:
                for org in organizations:
                    creates.append(MonitorInstanceOrganization(monitor_instance_id=instance_id, organization=org))
            if creates:
                MonitorInstanceOrganization.objects.bulk_create(creates, ignore_conflicts=True)
