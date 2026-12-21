import re

from django.utils import timezone

from apps.core.logger import celery_logger as logger
from apps.core.models.maintainer_info import maintainer_kwargs
from apps.monitor.constants.database import DatabaseConstants
from apps.monitor.constants.monitor_object import MonitorObjConstants
from apps.monitor.models.monitor_object import MonitorInstance, MonitorInstanceOrganization, MonitorObject
from apps.monitor.services.auto_discovery_lifecycle import AutoDiscoveryLifecycleService
from apps.monitor.services.child_instance_discovery import (
    copy_parent_organizations,
    format_vm_step,
    inject_promql_label_matchers,
    parent_promql_labels,
)
from apps.monitor.utils.victoriametrics_api import VictoriaMetricsAPI

# 只有发现查询在 by(...) 里显式列出 resource_name 的对象才按它命名。原始选择器带回的同名标签不算。
RESOURCE_NAME_GROUPING_RE = re.compile(r"\bby\s*\([^)]*\bresource_name\b")


class SyncInstance:
    FULL_SYNC_STEP = "10m"
    _NON_MODEL_KEYS = ("organization_id", "parent_instance_id", "name_from_resource")

    def __init__(self, parent_instance_id=None):
        self.parent_instance_id = parent_instance_id
        self.parent_instance = None
        if parent_instance_id:
            self.parent_instance = (
                MonitorInstance.objects.filter(
                    id=parent_instance_id,
                    is_deleted=False,
                    is_active=True,
                )
                .select_related("monitor_object")
                .first()
            )
        self.monitor_map = self.get_monitor_map()
        self.failed_monitor_object_ids = set()
        self.successful_monitor_object_ids = set()

    @property
    def is_scoped(self):
        return self.parent_instance_id is not None

    def get_monitor_map(self):
        monitor_objs = MonitorObject.objects.all()
        return {i.name: i.id for i in monitor_objs}

    def _query_step(self):
        if not self.is_scoped:
            return self.FULL_SYNC_STEP
        interval = getattr(self.parent_instance, "interval", None)
        return format_vm_step(interval)

    def _child_object_filter(self):
        if not self.is_scoped:
            return {}
        if self.parent_instance is None:
            return {"id__in": []}
        return {
            "parent_id": self.parent_instance.monitor_object_id,
            "level": "derivative",
        }

    @staticmethod
    def parse_organization_id(metric_info):
        organization_id = metric_info.get("metric", {}).get("organization_id")
        if organization_id in (None, ""):
            return None
        try:
            return int(organization_id)
        except (TypeError, ValueError):
            return None

    def get_instance_map_by_metrics(self):
        """通过查询指标获取实例信息"""
        instances_map = {}
        if self.is_scoped and self.parent_instance is None:
            return instances_map
        monitor_objs = MonitorObject.objects.filter(**self._child_object_filter()).values(
            *MonitorObjConstants.OBJ_KEYS,
            "level",
            "parent_id",
            "parent__instance_id_keys",
        )
        active_parent_instances = set(MonitorInstance.objects.filter(is_deleted=False, is_active=True).values_list("monitor_object_id", "id"))
        scoped_labels = parent_promql_labels(self.parent_instance) if self.is_scoped else {}
        query_step = self._query_step()

        for monitor_info in monitor_objs:
            if monitor_info["name"] not in self.monitor_map:
                continue
            query = monitor_info["default_metric"]
            if not query:
                continue
            names_from_resource = bool(RESOURCE_NAME_GROUPING_RE.search(query))
            if scoped_labels:
                query = inject_promql_label_matchers(query, scoped_labels)
            try:
                metrics = VictoriaMetricsAPI().query(query, step=query_step)
            except Exception:
                monitor_object_id = self.monitor_map[monitor_info["name"]]
                self.failed_monitor_object_ids.add(monitor_object_id)
                logger.exception("监控-实例发现查询失败，跳过本对象且保留其现有实例: " f"{monitor_info['name']}")
                continue
            self.successful_monitor_object_ids.add(self.monitor_map[monitor_info["name"]])

            # 记录当前监控对象发现的实例数量
            current_monitor_instance_count = 0

            for metric_info in metrics.get("data", {}).get("result", []):
                metric_labels = metric_info.get("metric", {})
                if monitor_info["level"] == "derivative":
                    parent_keys = monitor_info["parent__instance_id_keys"] or []
                    parent_values = tuple(metric_labels.get(key) for key in parent_keys)
                    parent_identity = (monitor_info["parent_id"], str(parent_values))
                    if not parent_keys or any(value in (None, "") for value in parent_values) or parent_identity not in active_parent_instances:
                        continue
                else:
                    parent_values = ()
                instance_id = tuple(metric_info["metric"].get(i) for i in monitor_info["instance_id_keys"])
                resource_name = str(metric_labels.get("resource_name") or "").strip() if names_from_resource else ""
                if resource_name:
                    instance_name = resource_name[: MonitorObjConstants.INSTANCE_NAME_MAX_LENGTH]
                    name_from_resource = True
                else:
                    instance_name = "__".join([str(i) for i in instance_id])
                    name_from_resource = False
                if not instance_id:
                    continue
                instance_id = str(instance_id)
                instances_map[instance_id] = {
                    "id": instance_id,
                    "name": instance_name,
                    "monitor_object_id": self.monitor_map[monitor_info["name"]],
                    "auto": True,
                    "is_deleted": False,
                    "organization_id": self.parse_organization_id(metric_info),
                    "parent_instance_id": str(parent_values) if parent_values else "",
                    "name_from_resource": name_from_resource,
                }
                current_monitor_instance_count += 1

            obj_msg = f"监控-实例发现{monitor_info['name']},数量:{current_monitor_instance_count}"
            logger.info(obj_msg)
        return instances_map

    @staticmethod
    def build_organization_relations(instance_ids, metrics_instance_map):
        return [
            MonitorInstanceOrganization(
                monitor_instance_id=instance_id,
                organization=metrics_instance_map[instance_id]["organization_id"],
            )
            for instance_id in instance_ids
            if metrics_instance_map[instance_id].get("organization_id") is not None
        ]

    def _existing_ids_among(self, candidate_ids):
        """只确认本轮发现的 ID 是否已存在，避免为了对账装入全部实例主键。"""
        present = set()
        ordered = [instance_id for instance_id in candidate_ids if instance_id]
        batch_size = DatabaseConstants.BULK_CREATE_BATCH_SIZE
        for offset in range(0, len(ordered), batch_size):
            present.update(MonitorInstance.objects.filter(id__in=ordered[offset : offset + batch_size]).values_list("id", flat=True))
        return present

    # 查询库中已有的实例
    def get_exist_instance_set(self):
        exist_instances = MonitorInstance.objects.filter().values("id")
        return {i["id"] for i in exist_instances}

    def sync_monitor_instances(self):
        metrics_instance_map = self.get_instance_map_by_metrics()  # VM 指标采集
        vm_all = set(metrics_instance_map.keys())
        all_existing_ids = self._existing_ids_among(vm_all)

        deleted_qs = MonitorInstance.objects.filter(auto=True, is_deleted=True).exclude(monitor_object_id__in=self.failed_monitor_object_ids)
        if self.is_scoped:
            deleted_qs = deleted_qs.filter(monitor_object_id__in=self.successful_monitor_object_ids)
        table_deleted = set(deleted_qs.values_list("id", flat=True))

        # 计算增删改集合
        # add_set: VM中新出现的实例 - 所有已存在的实例（不管手动还是自动），避免主键冲突
        add_set = vm_all - all_existing_ids
        # update_set: VM中出现 且 数据库中已删除的自动发现实例（需要恢复）
        update_set = vm_all & table_deleted
        # 显式标记删除且未重新上报的实例沿用原有物理删除语义。
        # 预热/专用路径不跑全量 cleanup，避免和 10 分钟对账双写 missing_duration。
        delete_set = set() if self.is_scoped else table_deleted - vm_all
        logger.info(f"监控实例同步 - 新增:{len(add_set)}, 恢复:{len(update_set)}, 物理删除:{len(delete_set)}")

        if delete_set:
            from apps.monitor.services.monitor_instance_removal import MonitorInstanceRemovalService

            delete_ids = list(delete_set)
            for offset in range(0, len(delete_ids), MonitorInstanceRemovalService.MAX_BATCH_SIZE):
                MonitorInstanceRemovalService.remove(delete_ids[offset : offset + MonitorInstanceRemovalService.MAX_BATCH_SIZE])

        # 新增实例（完全不存在于数据库的）
        if add_set:
            create_instances = [
                MonitorInstance(
                    **{key: value for key, value in metrics_instance_map[instance_id].items() if key not in self._NON_MODEL_KEYS},
                    last_seen_at=timezone.now(),
                    **maintainer_kwargs(),
                )
                for instance_id in add_set
            ]
            MonitorInstance.objects.bulk_create(create_instances, batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE)
            organization_relations = self.build_organization_relations(add_set, metrics_instance_map)
            if organization_relations:
                MonitorInstanceOrganization.objects.bulk_create(
                    organization_relations,
                    batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE,
                    ignore_conflicts=True,
                )
            logger.info(f"新增自动发现实例: {len(create_instances)}")

        # 恢复已删除的自动发现实例（使用 filter().update() 而不是 bulk_update）
        if update_set:
            updated_count = MonitorInstance.objects.filter(id__in=update_set, is_deleted=True, auto=True).update(
                is_deleted=False,
                is_active=True,
                last_seen_at=timezone.now(),
                missing_duration_seconds=0,
                **maintainer_kwargs(include_created=False),
            )
            organization_relations = self.build_organization_relations(update_set, metrics_instance_map)
            if organization_relations:
                MonitorInstanceOrganization.objects.bulk_create(
                    organization_relations,
                    batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE,
                    ignore_conflicts=True,
                )
            logger.info(f"恢复已删除的自动发现实例: {updated_count}")

        self._refresh_resource_names(metrics_instance_map)

        if self.is_scoped:
            observed_ids = set(metrics_instance_map.keys())
            if observed_ids:
                MonitorInstance.objects.filter(
                    id__in=observed_ids,
                    auto=True,
                    is_deleted=False,
                ).update(
                    is_active=True,
                    last_seen_at=timezone.now(),
                    missing_duration_seconds=0,
                )
            copy_parent_organizations(self.parent_instance_id, add_set | update_set)
            return {"added": len(add_set), "restored": len(update_set)}

        self._inherit_missing_parent_organizations(metrics_instance_map)
        AutoDiscoveryLifecycleService.reconcile(
            metrics_instance_map,
            self.successful_monitor_object_ids,
            timezone.now(),
        )
        return {"added": len(add_set), "restored": len(update_set)}

    def _refresh_resource_names(self, metrics_instance_map):
        """自动发现实例的名称跟随 resource_name。没有该标签的对象保持原名。"""
        desired = {
            instance_id: item["name"] for instance_id, item in metrics_instance_map.items() if item.get("name_from_resource") and item.get("name")
        }
        if not desired:
            return 0
        now = timezone.now()
        changed = []
        for batch in self._batches(desired):
            for row in MonitorInstance.objects.filter(id__in=batch, auto=True, is_deleted=False).only("id", "name"):
                new_name = desired[row.id]
                if row.name == new_name:
                    continue
                row.name = new_name
                row.updated_at = now
                changed.append(row)
        if changed:
            MonitorInstance.objects.bulk_update(
                changed,
                ["name", "updated_at"],
                batch_size=DatabaseConstants.BULK_UPDATE_BATCH_SIZE,
            )
        return len(changed)

    def _inherit_missing_parent_organizations(self, metrics_instance_map):
        """全量对账里，还没有组织的派生实例继承父实例的组织。已有组织的不覆盖。"""
        parent_by_child = {
            instance_id: item["parent_instance_id"] for instance_id, item in metrics_instance_map.items() if item.get("parent_instance_id")
        }
        if not parent_by_child:
            return 0
        assigned = set()
        for batch in self._batches(parent_by_child):
            assigned.update(MonitorInstanceOrganization.objects.filter(monitor_instance_id__in=batch).values_list("monitor_instance_id", flat=True))
        missing = {child: parent for child, parent in parent_by_child.items() if child not in assigned}
        if not missing:
            return 0
        parent_organizations = {}
        for batch in self._batches(set(missing.values())):
            for parent_id, organization in MonitorInstanceOrganization.objects.filter(monitor_instance_id__in=batch).values_list(
                "monitor_instance_id",
                "organization",
            ):
                parent_organizations.setdefault(parent_id, []).append(organization)
        relations = [
            MonitorInstanceOrganization(monitor_instance_id=child, organization=organization)
            for child, parent in missing.items()
            for organization in parent_organizations.get(parent, [])
        ]
        if relations:
            MonitorInstanceOrganization.objects.bulk_create(
                relations,
                batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE,
                ignore_conflicts=True,
            )
        return len(relations)

    @staticmethod
    def _batches(ids):
        ordered = sorted(ids)
        size = DatabaseConstants.BULK_CREATE_BATCH_SIZE
        for offset in range(0, len(ordered), size):
            yield ordered[offset : offset + size]

    def run(self):
        """更新监控实例"""
        return self.sync_monitor_instances()
