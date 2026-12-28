# -- coding: utf-8 --
# @File: colletc_service.py
# @Time: 2025/3/3 15:23
# @Author: windyzhao
import copy
import uuid
from contextlib import nullcontext

from celery import current_app
from django.conf import settings
from django.db import transaction
from django.utils.timezone import now

from apps.cmdb.collection.round_sync import uses_vm_reconciliation
from apps.cmdb.constants.constants import (
    INSTANCE,
    OPERATOR_COLLECT_TASK,
    CollectDriverTypes,
    CollectPluginTypes,
    CollectRunStatusType,
    DataCleanupStrategy,
)
from apps.cmdb.graph.drivers.graph_client import GraphClient
from apps.cmdb.models import CREATE_INST, DELETE_INST, EXECUTE, UPDATE_INST
from apps.cmdb.models.change_record import COLLECT_AUTOMATION_CHANGE
from apps.cmdb.models.collect_model import CollectModels
from apps.cmdb.node_configs.config_factory import NodeParamsFactory
from apps.cmdb.services.collect_credential_contract import API_SECRET_MASK
from apps.cmdb.services.collect_credential_pool_service import CollectCredentialPoolService
from apps.cmdb.services.collect_hit_state_service import CollectHitStateService
from apps.cmdb.services.collection_offset_policy import restore_owned_offsets, supports_task
from apps.cmdb.services.collection_offset_service import CollectionOffsetService
from apps.cmdb.services.encrypt_collect_password import get_collect_model_passwords
from apps.cmdb.services.instance_identity import optional_inst_uuid
from apps.cmdb.services.unique_write_lock import UniqueWriteLockService
from apps.cmdb.services.vmware_collection_scope import VmwareCollectionScope
from apps.cmdb.tasks.celery_tasks import sync_collect_task
from apps.cmdb.utils.base import get_current_team_from_request
from apps.cmdb.utils.change_record import create_change_record
from apps.core.exceptions.base_app_exception import BaseAppException, ValidationAppException
from apps.core.logger import cmdb_logger as logger
from apps.core.logger import safe_exception_info
from apps.core.utils.celery_utils import CeleryUtils, crontab_format
from apps.core.utils.web_utils import WebUtils
from apps.rpc.node_mgmt import NodeMgmt
from apps.rpc.stargazer import Stargazer


class CollectModelService(object):
    TASK = "apps.cmdb.tasks.celery_tasks.sync_collect_task"
    NAME = "sync_collect_task"
    # 周期任务达到该分钟阈值时，触发一次“下发后 4 分钟补跑”
    DELAY_SYNC_THRESHOLD_MINUTES = 15
    # 延迟补跑等待时长（秒）
    DELAY_SYNC_COUNTDOWN_SECONDS = 4 * 60

    # 采集任务快照不纳入超大字段 collect_data / format_data / collect_digest，
    # 避免单条变更记录膨胀到 MB 级。
    _SNAPSHOT_FIELDS = (
        "id",
        "name",
        "task_type",
        "driver_type",
        "model_id",
        "is_interval",
        "enabled",
        "cycle_value_type",
        "cycle_value",
        "scan_cycle",
        "ip_range",
        "instances",
        "access_point",
        "credential",
        "timeout",
        "exec_status",
        "task_id",
        "params",
        "plugin_id",
        "input_method",
        "data_cleanup_strategy",
        "expire_days",
        "team",
        "is_system",
        "is_visible",
        "system_code",
    )

    @classmethod
    def _snapshot_task(cls, instance):
        """将采集任务序列化为可入库的快照 dict。"""
        if not instance:
            return {}
        snapshot = {field: getattr(instance, field, None) for field in cls._SNAPSHOT_FIELDS}
        exec_time = getattr(instance, "exec_time", None)
        snapshot["exec_time"] = exec_time.isoformat() if exec_time else None
        return snapshot

    @staticmethod
    def _safe_int(value):
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _node_mgmt_client():
        return NodeMgmt()

    @staticmethod
    def should_sync_node_params(instance):
        return not instance.is_k8s

    @staticmethod
    def _selection_instance_id(value):
        if isinstance(value, bool) or value in (None, ""):
            return None
        if isinstance(value, int):
            return value
        text = str(value).strip()
        if text.isdigit():
            return int(text)
        return None

    @classmethod
    def _selection_identity(cls, item):
        if not isinstance(item, dict):
            return None, None
        inst_uuid = optional_inst_uuid(item.get("inst_uuid"))
        inst_id = None
        for key in ("_id", "inst_id", "instance_id"):
            inst_id = cls._selection_instance_id(item.get(key))
            if inst_id is not None:
                break
        return inst_uuid, inst_id

    @classmethod
    def resolve_live_selected_assets(cls, instances):
        """下发前按 UUID 或实例 ID 重查已选资产。查到的实例覆盖任务里保存的副本。"""
        if not isinstance(instances, list):
            return instances
        from apps.cmdb.services.instance import InstanceManage

        uuids = []
        inst_ids = []
        for item in instances:
            inst_uuid, inst_id = cls._selection_identity(item)
            if inst_uuid:
                uuids.append(inst_uuid)
            elif inst_id is not None:
                inst_ids.append(inst_id)
        if not uuids and not inst_ids:
            return instances

        by_uuid = {}
        if uuids:
            for row in InstanceManage.query_entity_by_uuids(list(dict.fromkeys(uuids))) or []:
                inst_uuid = optional_inst_uuid(row.get("inst_uuid"))
                if inst_uuid:
                    by_uuid[inst_uuid] = row
        by_id = {}
        if inst_ids:
            for row in InstanceManage.query_entity_by_ids(list(dict.fromkeys(inst_ids))) or []:
                inst_id = cls._selection_instance_id(row.get("_id"))
                if inst_id is not None:
                    by_id[inst_id] = row

        resolved = []
        for item in instances:
            if not isinstance(item, dict):
                resolved.append(item)
                continue
            inst_uuid, inst_id = cls._selection_identity(item)
            if inst_uuid is None and inst_id is None:
                resolved.append(item)
                continue
            live = by_uuid.get(inst_uuid) if inst_uuid else by_id.get(inst_id)
            if not live:
                identity = {}
                if inst_uuid:
                    identity["inst_uuid"] = inst_uuid
                if inst_id is not None:
                    identity["_id"] = inst_id
                resolved.append(identity)
                logger.warning(
                    "event=collect_task_selected_asset_missing inst_uuid=%s inst_id=%s",
                    inst_uuid or "",
                    inst_id if inst_id is not None else "",
                )
                continue
            resolved.append(dict(live))
        return resolved

    @classmethod
    def _instances_reference_asset(cls, instances, inst_uuid, inst_id):
        if isinstance(instances, dict):
            if inst_uuid and inst_uuid in {optional_inst_uuid(item) for item in instances.get("subnet_uuids") or []}:
                return True
            if inst_id is not None and inst_id in {cls._selection_instance_id(item) for item in instances.get("subnet_ids") or []}:
                return True
            return False
        if not isinstance(instances, list):
            return False
        for item in instances:
            selected_uuid, selected_id = cls._selection_identity(item)
            if inst_uuid and selected_uuid == inst_uuid:
                return True
            if inst_id is not None and selected_id == inst_id:
                return True
        return False

    @classmethod
    def tasks_selecting_asset(cls, *, inst_uuid=None, inst_id=None):
        inst_uuid = optional_inst_uuid(inst_uuid)
        inst_id = cls._selection_instance_id(inst_id)
        if inst_uuid is None and inst_id is None:
            return []
        matched_ids = [
            task_id
            for task_id, instances in CollectModels.objects.values_list("id", "instances")
            if cls._instances_reference_asset(instances, inst_uuid, inst_id)
        ]
        if not matched_ids:
            return []
        return list(CollectModels.objects.filter(id__in=matched_ids))

    @classmethod
    def reproject_tasks_for_asset(cls, asset):
        """已选资产变化后重新下发。下发内容以实时查询为准，不回写任务里的资产副本。"""
        if not isinstance(asset, dict):
            return
        inst_uuid = optional_inst_uuid(asset.get("inst_uuid"))
        inst_id = cls._selection_instance_id(asset.get("_id"))
        for task in cls.tasks_selecting_asset(inst_uuid=inst_uuid, inst_id=inst_id):
            if not task.enabled or not cls.should_sync_node_params(task):
                continue
            try:
                cls.project_collect_task(task, replace=True)
            except Exception as exc:
                logger.error(
                    "event=collect_task_asset_reproject_failed task_id=%s inst_uuid=%s inst_id=%s failed_stage=%s error_type=%s",
                    task.id,
                    inst_uuid or "",
                    inst_id if inst_id is not None else "",
                    "replace_node_config",
                    type(exc).__name__,
                    exc_info=safe_exception_info(exc),
                )

    @classmethod
    def should_register_sync_beat(cls, instance):
        """配置制品由 Telegraf 调度；VM 对账任务由全局守门调度。"""
        return instance.task_type != CollectPluginTypes.CONFIG_FILE and not uses_vm_reconciliation(instance)

    @staticmethod
    def has_permission(request, instance, view_self):
        """
        检查用户是否有权限操作该实例
        """

        user = request.user
        current_team = get_current_team_from_request(request)
        include_children = request.COOKIES.get("include_children", "0") == "1"
        has_permission = view_self.get_has_permission(user, instance, current_team, include_children=include_children)
        if not has_permission:
            raise BaseAppException("您没有操作该采集任务的权限！")

    @staticmethod
    def delete_team(instance_id, old_team, new_team, view_self):
        """
        删除权限规则中的组织
        主要用于更新时删除组织权限
        """
        delete_team = [i for i in old_team if i not in new_team]
        view_self.delete_rules(instance_id, delete_team)

    @staticmethod
    def format_params(data):
        CollectModelService.validate_scan_cycle(data.get("scan_cycle") or {})
        not_required = ["access_point", "ip_range", "instances", "credential", "plugin_id", "params"]
        is_interval, scan_cycle = crontab_format(data["scan_cycle"]["value_type"], data["scan_cycle"]["value"])
        params = {
            "name": data["name"],
            "task_type": data["task_type"],
            "driver_type": data["driver_type"],
            "model_id": data["model_id"],  # 也就是id
            "timeout": data["timeout"],
            "input_method": data["input_method"],
            "is_interval": is_interval,
            "cycle_value": data["scan_cycle"]["value"],
            "cycle_value_type": data["scan_cycle"]["value_type"],
            "team": data["team"],  # 把组织单独抽出来，方便权限控制
            "expire_days": data.get("expire_days", 0),
            "data_cleanup_strategy": data.get("data_cleanup_strategy", DataCleanupStrategy.NO_CLEANUP),
        }

        for key in not_required:
            if key == "instances" and key in data:
                params[key] = data[key]
                continue
            if key == "ip_range" and "ip_range" in data:
                # 扫描生成路径会显式传空串以清掉旧 IP 段；falsy 判断会把这次更新吞掉。
                params[key] = data.get(key) or ""
                continue
            if key == "credential" and data.get("driver_type") == CollectDriverTypes.JOB and key in data and data.get(key) in (None, [], ()):
                # Job 任务可以显式清空凭据；空列表必须保留，不能被 falsy 判断吞掉。
                params[key] = []
                continue
            if data.get(key):
                params[key] = data[key]

        if is_interval and scan_cycle:
            params["scan_cycle"] = scan_cycle

        return params, is_interval, scan_cycle

    @staticmethod
    def validate_scan_cycle(scan_cycle: dict) -> None:
        if not isinstance(scan_cycle, dict):
            return
        if scan_cycle.get("value_type") != "cycle":
            return

        value = scan_cycle.get("value")
        try:
            interval_minutes = int(value)
        except (TypeError, ValueError) as exc:
            raise BaseAppException("周期任务最小执行间隔为1分钟") from exc

        if interval_minutes < 1:
            raise BaseAppException("周期任务最小执行间隔为1分钟")

    @staticmethod
    def _get_snapshot_item(snapshot):
        if isinstance(snapshot, dict):
            return snapshot
        if isinstance(snapshot, list) and snapshot:
            item = snapshot[0]
            if isinstance(item, dict):
                return item
        return {}

    @staticmethod
    def _get_cloud_region_id_by_node(node_id):
        if node_id in (None, ""):
            return None
        rows = CollectModelService._node_mgmt_client().get_nodes_by_ids([str(node_id)])
        if not isinstance(rows, list) or not rows:
            return None
        node = rows[0] if isinstance(rows[0], dict) else {}
        return CollectModelService._safe_int(node.get("cloud_region_id"))

    @staticmethod
    def _get_cloud_region_name(cloud_id):
        if cloud_id in (None, ""):
            return ""
        rows = CollectModelService._node_mgmt_client().cloud_region_list()
        cloud_id = CollectModelService._safe_int(cloud_id)
        if cloud_id is None or not isinstance(rows, list):
            return ""
        for item in rows:
            if not isinstance(item, dict):
                continue
            if CollectModelService._safe_int(item.get("id")) == cloud_id:
                return str(item.get("zone_name") or item.get("name") or "").strip()
        return ""

    @classmethod
    def _resolve_host_cloud_meta(cls, params=None, access_point=None, instances=None, prefer_access_point=False):
        params = params if isinstance(params, dict) else {}
        access_point_item = cls._get_snapshot_item(access_point)
        instance_item = cls._get_snapshot_item(instances)

        access_point_cloud = access_point_item.get("cloud") or access_point_item.get("cloud_id") or access_point_item.get("cloud_region")
        access_point_cloud_name = access_point_item.get("cloud_name") or access_point_item.get("cloud_region_name")

        task_cloud = params.get("cloud") or instance_item.get("cloud") or instance_item.get("cloud_id")
        task_cloud_name = params.get("cloud_name") or instance_item.get("cloud_name")

        if prefer_access_point:
            if access_point_cloud not in (None, ""):
                cloud = access_point_cloud
                cloud_name = access_point_cloud_name or ""
            else:
                cloud = task_cloud
                cloud_name = task_cloud_name
        else:
            cloud = task_cloud or access_point_cloud
            cloud_name = task_cloud_name or access_point_cloud_name

        if cloud in (None, ""):
            node_id = access_point_item.get("id") or access_point_item.get("node_id")
            cloud = cls._get_cloud_region_id_by_node(node_id)

        if not cloud_name:
            cloud_name = cls._get_cloud_region_name(cloud)

        parsed = cls._safe_int(cloud)
        if parsed is not None:
            cloud = parsed
        elif cloud not in (None, ""):
            cloud = None

        return cloud, cloud_name

    @classmethod
    def enrich_host_cloud_snapshot_payload(cls, data):
        if not isinstance(data, dict) or data.get("task_type") != CollectPluginTypes.HOST:
            return False

        params = data.get("params")
        if not isinstance(params, dict):
            params = {}

        instances = data.get("instances")
        if not isinstance(instances, list):
            instances = []

        cloud, cloud_name = cls._resolve_host_cloud_meta(
            params=params,
            access_point=data.get("access_point"),
            instances=instances,
            prefer_access_point=True,
        )

        changed = False
        parsed = cls._safe_int(cloud)
        if parsed is not None:
            cloud = parsed
        if cloud not in (None, "") and params.get("cloud") != cloud:
            params["cloud"] = cloud
            changed = True
        if cloud_name and params.get("cloud_name") != cloud_name:
            params["cloud_name"] = cloud_name
            changed = True

        for instance_item in instances:
            if not isinstance(instance_item, dict):
                continue
            if cloud not in (None, "") and instance_item.get("cloud") != cloud:
                instance_item["cloud"] = cloud
                changed = True
            if cloud_name and instance_item.get("cloud_name") != cloud_name:
                instance_item["cloud_name"] = cloud_name
                changed = True

        data["params"] = params
        data["instances"] = instances
        return changed

    @classmethod
    def repair_host_cloud_snapshot(cls, instance, persist=True):
        if not instance or not instance.is_host:
            return False

        payload = {
            "task_type": instance.task_type,
            "access_point": copy.deepcopy(instance.access_point),
            "instances": copy.deepcopy(instance.instances),
            "params": copy.deepcopy(instance.params),
        }
        changed = cls.enrich_host_cloud_snapshot_payload(payload)
        if not changed:
            cloud, cloud_name = cls._resolve_host_cloud_meta(
                params=payload["params"],
                access_point=payload["access_point"],
                instances=payload["instances"],
                prefer_access_point=False,
            )
            if cloud not in (None, "") and payload["params"].get("cloud") != cloud:
                payload["params"]["cloud"] = cloud
                changed = True
            if cloud_name and payload["params"].get("cloud_name") != cloud_name:
                payload["params"]["cloud_name"] = cloud_name
                changed = True
            for instance_item in payload["instances"]:
                if not isinstance(instance_item, dict):
                    continue
                if cloud not in (None, "") and instance_item.get("cloud") != cloud:
                    instance_item["cloud"] = cloud
                    changed = True
                if cloud_name and instance_item.get("cloud_name") != cloud_name:
                    instance_item["cloud_name"] = cloud_name
                    changed = True
            if not changed:
                return False

        instance.params = payload["params"]
        instance.instances = payload["instances"]
        if persist:
            instance.save(update_fields=["params", "instances"])
        return True

    @staticmethod
    def format_update_credential(instance, data):
        """
        格式化更新时的凭据参数
        """
        credential = data.get("credential")
        if getattr(instance, "model_id", "") == "ssl_cer" and not credential:
            # format_params 会丢掉空列表。证书任务没有凭据，更新名称或周期时写回 []。
            data["credential"] = []
            return
        task_type = getattr(instance, "task_type", "")
        if getattr(instance, "driver_type", "") == CollectDriverTypes.JOB and "credential" in data and not credential:
            data["credential"] = []
            return
        if not credential and not instance.is_k8s and task_type != CollectPluginTypes.IP:
            raise BaseAppException("采集凭据不能为空！")
        old_credential = instance.decrypt_credentials
        if credential is None:
            data["credential"] = old_credential
            return
        encrypted_fields = set(
            get_collect_model_passwords(
                collect_model_id=getattr(instance, "model_id", ""),
                driver_type=getattr(instance, "driver_type", None),
            )
        )

        def without_masked_secrets(item):
            return {key: value for key, value in item.items() if not (key in encrypted_fields and value == API_SECRET_MASK)}

        def merge_credential(old_item, new_item):
            source = new_item.get("credential_source") or "inline"
            old_source = old_item.get("credential_source") or "inline"
            if source == "vault":
                # 引用模式只接收本次表单的动态字段和仓库 ID，不继承旧手填认证字段。
                managed_fields = CollectCredentialPoolService.vault_managed_fields(new_item)
                merged = {key: value for key, value in without_masked_secrets(new_item).items() if key not in managed_fields}
                if getattr(instance, "model_id", "") == "network_config_file":
                    # 特权密码属于当前任务候选，换选登录凭据时仍按掩码保留。
                    if (
                        new_item.get("vault_type_key") in {"platform_api", "ssh"}
                        and new_item.get("enable_password") == API_SECRET_MASK
                        and old_source == "vault"
                    ):
                        merged["enable_password"] = old_item.get("enable_password", "")
                else:
                    merged.pop("enable_password", None)
                if new_item.get("service_password") == API_SECRET_MASK and old_source == "vault" and old_item.get("service_password"):
                    merged["service_password"] = old_item.get("service_password", "")
                return merged
            if old_source == "vault":
                # 从仓库切回一次性认证必须重填认证值；旧引用绝不参与新候选合并。
                secret_fields = {"password", "private_key", "accessSecret", "access_secret", "secret_key", "token", "community", "authkey"}
                if not any(new_item.get(field) not in (None, "", API_SECRET_MASK) for field in secret_fields) and not (
                    str(new_item.get("version") or "").lower() == "v3"
                    and str(new_item.get("level") or "").lower() == "noauthnopriv"
                    and new_item.get("username")
                ):
                    raise BaseAppException("切换为一次性认证后请重新填写认证字段！")
                return without_masked_secrets(new_item)
            merged = dict(old_item)
            merged.pop("vault_credential_id", None)
            merged.update(without_masked_secrets(new_item))
            return merged

        # 云任务编辑页提交的是单个凭据对象，库里已是凭据池时按单项池合并，避免冲掉密钥。
        if isinstance(credential, dict) and isinstance(old_credential, list):
            credential = [credential]

        if isinstance(credential, list):
            old_pool = old_credential if isinstance(old_credential, list) else []
            legacy_single_credential = dict(old_credential) if isinstance(old_credential, dict) and len(credential) == 1 else {}
            legacy_single_credential.pop("credential_id", None)
            old_pool_map = {item.get("credential_id"): dict(item) for item in old_pool if isinstance(item, dict) and item.get("credential_id")}
            primary_old = dict(old_pool[0]) if old_pool and isinstance(old_pool[0], dict) else dict(legacy_single_credential)
            merged_pool = []
            for item in credential:
                if not isinstance(item, dict):
                    raise BaseAppException("采集凭据格式错误！")
                credential_id = item.get("credential_id")
                if credential_id and credential_id in old_pool_map:
                    merged = dict(old_pool_map[credential_id])
                elif len(credential) == 1:
                    merged = dict(old_pool_map.get(credential_id) or primary_old)
                else:
                    merged = dict(old_pool_map.get(credential_id) or {})
                merged = merge_credential(merged, item)
                merged_pool.append(merged)
            data["credential"] = merged_pool
            return

        if not isinstance(old_credential, dict):
            old_credential = {}
        if not isinstance(credential, dict):
            raise BaseAppException("采集凭据格式错误！")
        data["credential"] = merge_credential(old_credential, credential)

    @classmethod
    def schedule_first_collection_if_needed(
        cls,
        instance,
        old_instance=None,
        reason="create",
    ):
        from apps.cmdb.services.first_collection_orchestrator import FirstCollectionOrchestrator

        return FirstCollectionOrchestrator.schedule(
            instance,
            old_task=old_instance,
            reason=reason,
        )

    @classmethod
    def schedule_delayed_sync_if_needed(cls, instance, is_interval):
        # 仅对开启周期巡检的任务生效
        if not is_interval:
            return
        # 仅“循环分钟”类型才有明确分钟阈值；定点任务不参与补跑策略
        if instance.cycle_value_type != "cycle":
            return

        try:
            cycle_minutes = int(instance.cycle_value or 0)
        except (TypeError, ValueError):
            logger.warning(
                "采集任务周期值非法，跳过延迟补跑: task_id=%s, cycle_value=%s",
                instance.id,
                instance.cycle_value,
            )
            return

        if cycle_minutes < cls.DELAY_SYNC_THRESHOLD_MINUTES:
            return

        # 事务提交后再发 Celery，避免数据库回滚后任务已投递
        transaction.on_commit(
            lambda task_id=instance.id: current_app.send_task(
                cls.TASK,
                args=[task_id],
                countdown=cls.DELAY_SYNC_COUNTDOWN_SECONDS,
            )
        )
        logger.info(
            "已注册采集任务延迟补跑: task_id=%s, countdown=%s, cycle_minutes=%s",
            instance.id,
            cls.DELAY_SYNC_COUNTDOWN_SECONDS,
            cycle_minutes,
        )

    @staticmethod
    def is_schedule_config_changed(old_instance, new_instance):
        # update 仅在调度配置变化时才补跑，避免普通字段编辑导致重复触发
        return any(
            [
                old_instance.is_interval != new_instance.is_interval,
                old_instance.cycle_value_type != new_instance.cycle_value_type,
                str(old_instance.cycle_value or "") != str(new_instance.cycle_value or ""),
                str(old_instance.scan_cycle or "") != str(new_instance.scan_cycle or ""),
            ]
        )

    @staticmethod
    def _is_network_collect_task(instance) -> bool:
        return getattr(instance, "model_id", None) == "network" or getattr(instance, "task_type", None) == CollectPluginTypes.SNMP

    @classmethod
    def push_butch_node_params(cls, instance):
        """
        格式化调用node的参数 并推送
        """
        if cls._is_network_collect_task(instance):
            from apps.cmdb.services.network_collection_reconcile import reconcile_network_collection_configs

            logger.debug("[CollectTask] Network 双通道对账推送 task_id=%s", instance.id)
            reconcile_network_collection_configs(instance, delete=False)
            logger.debug("[CollectTask] Network 双通道对账完成 task_id=%s", instance.id)
            return
        node = NodeParamsFactory.get_node_params(instance)
        node_params = node.main()
        logger.debug("[CollectTask] 推送节点参数 task_id=%s", instance.id)
        node_mgmt = NodeMgmt()
        node_mgmt.batch_add_node_child_config(node_params)
        logger.debug("[CollectTask] 推送节点参数完成 task_id=%s", instance.id)

    @classmethod
    def delete_butch_node_params(cls, instance):
        """
        格式化调用node的参数 并删除
        """
        if cls._is_network_collect_task(instance):
            from apps.cmdb.services.network_collection_reconcile import reconcile_network_collection_configs

            logger.debug("[CollectTask] Network 双通道对账删除 task_id=%s", instance.id)
            reconcile_network_collection_configs(instance, delete=True)
            logger.debug("[CollectTask] Network 双通道删除完成 task_id=%s", instance.id)
            return
        node = NodeParamsFactory.get_node_params(instance, resolve_credentials=False)
        node_params = node.main(operator="delete")
        logger.debug("[CollectTask] 删除节点参数 task_id=%s", instance.id)
        node_mgmt = NodeMgmt()
        node_mgmt.delete_child_configs(node_params)
        logger.debug("[CollectTask] 删除节点参数完成 task_id=%s", instance.id)

    @staticmethod
    def resolve_enabled(data, *, previous=None):
        """创建缺省为开；更新缺省保留原值。只接受布尔值。"""
        if not isinstance(data, dict) or "enabled" not in data:
            if previous is None:
                return True
            return bool(getattr(previous, "enabled", True))
        value = data.get("enabled")
        if not isinstance(value, bool):
            raise ValidationAppException("启用开关必须是布尔值")
        return value

    @classmethod
    def _sync_projection_beat(cls, task, *, enabled):
        task_name = f"{cls.NAME}_{task.id}"
        register = bool(enabled) and bool(getattr(task, "is_interval", False)) and cls.should_register_sync_beat(task)
        scan_cycle = getattr(task, "scan_cycle", None)
        if register and scan_cycle:
            CeleryUtils.create_or_update_periodic_task(
                name=task_name,
                crontab=scan_cycle,
                args=[task.id],
                task=cls.TASK,
            )
            return
        CeleryUtils.delete_periodic_task(task_name)

    @classmethod
    def _apply_task_projection(cls, task, *, previous=None, replace=False):
        """按调用方给出的任务对象投递节点配置和 K8s Beat。"""
        enabled = bool(getattr(task, "enabled", True))
        cls._sync_projection_beat(task, enabled=enabled)
        if not cls.should_sync_node_params(task):
            return
        if not enabled:
            cls.delete_butch_node_params(previous or task)
            return
        original_instances = getattr(task, "instances", None)
        try:
            task.instances = cls.resolve_live_selected_assets(original_instances)
            if replace:
                cls.delete_butch_node_params(previous or task)
            cls.push_butch_node_params(task)
        finally:
            task.instances = original_instances

    @classmethod
    def project_collect_task(cls, task, *, previous=None, replace=False):
        """投递一次；若投递期间任务被改写，按最新行再投递一轮。"""
        revision = getattr(task, "updated_at", None) if isinstance(task, CollectModels) else None
        cls._apply_task_projection(task, previous=previous, replace=replace)
        if revision is None or not getattr(task, "pk", None):
            return
        latest = CollectModels.objects.filter(pk=task.pk).first()
        if latest is not None and latest.updated_at != revision:
            cls._apply_task_projection(latest, replace=replace)

    @staticmethod
    def _request_payload(request, payload=None):
        if payload is not None:
            return payload
        return request.data

    @staticmethod
    def _bind_vault_credentials(request, pool, old_pool=(), *, force_rebind=False):
        """绑定操作者范围由服务端写入；浏览器提交的身份字段不可信。"""
        old_by_id = {item.get("credential_id"): item for item in old_pool if isinstance(item, dict)}
        for item in pool:
            if item.get("credential_source") != "vault":
                item.pop("vault_actor_context", None)
                continue
            old = old_by_id.get(item.get("credential_id")) or {}
            if not force_rebind and old.get("credential_source") == "vault" and old.get("vault_credential_id") == item.get("vault_credential_id"):
                item["vault_actor_context"] = old.get("vault_actor_context") or {}
            else:
                item["vault_actor_context"] = {
                    "username": request.user.username,
                    "domain": request.user.domain,
                    "current_team": get_current_team_from_request(request),
                }

    @classmethod
    def create(cls, request, view_self, payload=None, *, credential_pool_max_size=CollectCredentialPoolService.MAX_POOL_SIZE):
        source = cls._request_payload(request, payload)
        from apps.cmdb.services.collect_task_permission import can_create_collect_task

        if not can_create_collect_task(request, source if isinstance(source, dict) else {}):
            from apps.core.exceptions.base_app_exception import ForbiddenException

            raise ForbiddenException("您没有新建该采集任务的权限！")
        formatted = cls.format_params(source)
        create_data, is_interval = formatted[0], formatted[1]
        enabled = cls.resolve_enabled(source, previous=None)
        create_data["enabled"] = enabled
        if create_data.get("credential"):
            create_data["credential"] = CollectCredentialPoolService.normalize_pool(create_data["credential"])
            cls._bind_vault_credentials(request, create_data["credential"])
            create_data["credential"] = CollectCredentialPoolService.assign_versions([], create_data["credential"])
            CollectCredentialPoolService.validate_pool_shape(create_data["credential"], max_size=credential_pool_max_size)
        cls.enrich_host_cloud_snapshot_payload(create_data)

        restore_owned_offsets(create_data)
        # 偏移与任务一起提交；外部配置仍在提交后下发。
        with transaction.atomic(), VmwareCollectionScope.serialize_save(create_data), CollectionOffsetService.serialize(create_data):
            serializer = view_self.get_serializer(data=create_data)
            serializer.is_valid(raise_exception=True)
            view_self.perform_create(serializer)
            instance = serializer.instance
            CollectionOffsetService.apply(instance)

            def sync_external_resources():
                from apps.cmdb.services.first_collection_orchestrator import FirstCollectionOrchestrator

                try:
                    # 新建没有旧投影：开启时只下发，关闭时删除可能残留的同 ID 配置。
                    cls.project_collect_task(instance, replace=False)
                    if enabled and is_interval and cls.should_register_sync_beat(instance):
                        cls.schedule_delayed_sync_if_needed(instance=instance, is_interval=is_interval)
                    if first_collection_run is not None:
                        FirstCollectionOrchestrator.mark_config_ready_and_dispatch(first_collection_run.id)
                except Exception as exc:  # noqa: BLE001 - Post-commit external sync must remain compensatable.
                    logger.error(
                        "event=collect_task_external_sync_failed task_id=%s operation=create failed_stage=post_commit_sync error_type=%s",
                        instance.id,
                        type(exc).__name__,
                        exc_info=safe_exception_info(exc),
                    )
                    if first_collection_run is None:
                        raise BaseAppException("采集任务已保存，但外部资源同步失败，请重新保存任务后重试") from None

            # 只有所有 DB 操作都成功，才创建变更记录
            create_change_record(
                operator=request.user.username,
                model_id=instance.model_id,
                label="采集任务",
                _type=CREATE_INST,
                message=f"创建采集任务. 任务名称: {instance.name}",
                inst_id=instance.id,
                model_object=OPERATOR_COLLECT_TASK,
                scenario=COLLECT_AUTOMATION_CHANGE,
                after_data=cls._snapshot_task(instance),
            )
            first_collection_run = cls.schedule_first_collection_if_needed(instance=instance, reason="create")
            if (
                (is_interval and cls.should_register_sync_beat(instance))
                or cls.should_sync_node_params(instance)
                or uses_vm_reconciliation(instance)
                or first_collection_run is not None
            ):
                # DB 事务提交后再同步外部系统，避免回滚后留下幽灵周期任务或节点配置。
                # VM 对账任务也需要 on_commit 以幂等清理遗留 beat。
                transaction.on_commit(sync_external_resources)

        return instance.id

    @classmethod
    def _bump_network_channel_versions(cls, old_instance, update_data):
        """共享字段变更升双通道版本；仅拓扑字段变更只升拓扑版本。"""
        if not cls._is_network_collect_task(old_instance):
            return
        params = dict(update_data.get("params") or old_instance.params or {})
        old_params = dict(old_instance.params or {})
        shared_changed = any(
            [
                update_data.get("credential") is not None,
                update_data.get("instances") is not None,
                update_data.get("ip_range") is not None,
                update_data.get("access_point") is not None,
                update_data.get("timeout") is not None,
            ]
        )
        topo_keys = (
            "has_network_topo",
            "topology_protocols",
            "topology_fallback_strategy",
            "min_confidence",
            "topology_interval_minutes",
            "topology_interval_mode",
        )
        topo_changed = any(old_params.get(k) != params.get(k) for k in topo_keys)
        if shared_changed:
            params["device_channel_config_version"] = int(old_params.get("device_channel_config_version") or 1) + 1
            params["topology_channel_config_version"] = int(old_params.get("topology_channel_config_version") or 1) + 1
        elif topo_changed:
            params["topology_channel_config_version"] = int(old_params.get("topology_channel_config_version") or 1) + 1
            params.setdefault(
                "device_channel_config_version",
                int(old_params.get("device_channel_config_version") or 1),
            )
        else:
            return
        update_data["params"] = params

    @classmethod
    def update(
        cls,
        request,
        view_self,
        payload=None,
        *,
        credential_pool_max_size=CollectCredentialPoolService.MAX_POOL_SIZE,
        scan_append=False,
    ):
        initial = view_self.get_object()
        source = cls._request_payload(request, payload)
        # 错峰任务本来就会拿这把保存锁。其他扫描追加复用同一把，避免再套一把相反顺序的锁。
        append_lock = nullcontext()
        if scan_append and not (supports_task(initial) or supports_task(source)):
            append_lock = UniqueWriteLockService.hold([CollectionOffsetService.LOCK_KEY])
        with (
            transaction.atomic(),
            VmwareCollectionScope.serialize_save(initial, data=source),
            CollectionOffsetService.serialize(initial, data=source),
            append_lock,
        ):
            return cls._update_under_lock(
                request,
                view_self,
                payload,
                credential_pool_max_size=credential_pool_max_size,
                scan_append=scan_append,
            )

    @staticmethod
    def _merge_scan_append(instance, source):
        """扫描追加只在保存锁内把本次增量并进刚读到的实例和凭据。"""
        from apps.cmdb.services.scan_collect_task import merge_credential_items, merge_instance_payloads

        source["instances"] = merge_instance_payloads(instance.instances, source.get("instances"))
        source["credential"] = merge_credential_items(
            instance.model_id,
            instance.decrypt_credentials,
            source.get("credential"),
        )

    @classmethod
    def _update_under_lock(cls, request, view_self, payload, *, credential_pool_max_size, scan_append=False):
        # 取得分配锁后重新读取任务，避免使用锁前的偏移/周期/权限状态。
        instance = view_self.get_object()
        old_instance = copy.deepcopy(instance)
        source = cls._request_payload(request, payload)
        if scan_append:
            cls._merge_scan_append(instance, source)

        cls.has_permission(request, instance, view_self)
        formatted = cls.format_params(source)
        update_data, is_interval = formatted[0], formatted[1]
        enabled = cls.resolve_enabled(source, previous=instance)
        update_data["enabled"] = enabled
        cls.format_update_credential(instance, update_data)
        if update_data.get("credential"):
            old_pool = CollectCredentialPoolService.normalize_pool(instance.decrypt_credentials)
            new_pool = CollectCredentialPoolService.normalize_pool(update_data["credential"])
            cls._bind_vault_credentials(
                request,
                new_pool,
                old_pool,
                force_rebind=set(update_data.get("team") or []) != set(instance.team or []),
            )
            new_pool = CollectCredentialPoolService.assign_versions(old_pool, new_pool)
            CollectCredentialPoolService.validate_pool_shape(new_pool, max_size=credential_pool_max_size)
            update_data["credential"] = new_pool
            credential_pool_diff = CollectCredentialPoolService.diff_pool(old_pool, new_pool)
        else:
            credential_pool_diff = ([], [], [])
        cls.enrich_host_cloud_snapshot_payload(update_data)
        restore_owned_offsets(update_data, old_instance)
        cls._bump_network_channel_versions(old_instance, update_data)
        # 使用数据库事务保证原子性
        with transaction.atomic():
            serializer = view_self.get_serializer(instance, data=update_data, partial=True)
            serializer.is_valid(raise_exception=True)
            view_self.perform_update(serializer)
            CollectionOffsetService.apply(instance, previous=old_instance)

            def sync_external_resources():
                from apps.cmdb.services.first_collection_orchestrator import FirstCollectionOrchestrator

                try:
                    # 更新先按保存前的任务删除旧投影，再按当前启用状态下发。
                    cls.project_collect_task(instance, previous=old_instance, replace=True)
                    schedule_follow_up = schedule_changed or first_collection_run is not None
                    if enabled and is_interval and cls.should_register_sync_beat(instance) and schedule_follow_up:
                        cls.schedule_delayed_sync_if_needed(instance=instance, is_interval=is_interval)
                    if first_collection_run is not None:
                        FirstCollectionOrchestrator.mark_config_ready_and_dispatch(first_collection_run.id)
                except Exception as exc:  # noqa: BLE001 - Post-commit external sync must remain compensatable.
                    logger.error(
                        "event=collect_task_external_sync_failed task_id=%s operation=update failed_stage=post_commit_sync error_type=%s",
                        instance.id,
                        type(exc).__name__,
                        exc_info=safe_exception_info(exc),
                    )
                    if first_collection_run is None:
                        raise BaseAppException("采集任务已保存，但外部资源同步失败，请重新保存任务后重试") from None

            schedule_changed = cls.is_schedule_config_changed(
                old_instance=old_instance,
                new_instance=instance,
            )
            first_collection_run = cls.schedule_first_collection_if_needed(
                instance=instance,
                old_instance=old_instance,
                reason="update",
            )

            cls.delete_team(instance.id, old_instance.team, source["team"], view_self)
            invalidated_credential_ids = list(dict.fromkeys(credential_pool_diff[1] + credential_pool_diff[2]))
            cleared_hit_count = CollectHitStateService.clear_by_credential_ids(instance.id, invalidated_credential_ids)
            logger.info(
                "[CollectCredentialPool] update task_id=%s added=%s removed=%s edited=%s cleared_hit_count=%s",
                instance.id,
                credential_pool_diff[0],
                credential_pool_diff[1],
                credential_pool_diff[2],
                cleared_hit_count,
            )
            # 只有所有 DB 操作都成功，才创建变更记录
            create_change_record(
                operator=request.user.username,
                model_id=instance.model_id,
                label="采集任务",
                _type=UPDATE_INST,
                message=f"修改采集任务. 任务名称: {instance.name}",
                inst_id=instance.id,
                model_object=OPERATOR_COLLECT_TASK,
                scenario=COLLECT_AUTOMATION_CHANGE,
                before_data=cls._snapshot_task(old_instance),
                after_data=cls._snapshot_task(instance),
            )
            # Updates must always reconcile external resources: disabling a
            # schedule still needs the callback to remove its previous beat.
            transaction.on_commit(sync_external_resources)

        return instance.id

    @classmethod
    def destroy(cls, request, view_self):
        instance = view_self.get_object()
        cls.has_permission(request, instance, view_self)
        instance_id = instance.id
        instance_name = instance.name
        model_id = instance.model_id

        # 复制实例数据用于RPC调用
        instance_copy = copy.deepcopy(instance)

        # 使用数据库事务保证原子性
        # 注意：对于删除操作，先清理外部资源，再删除数据库记录更安全
        # 这样即使外部清理失败，数据库记录还在，可以重试
        with transaction.atomic():
            try:
                # 先清理外部资源（在事务内，失败会回滚）
                task_name = f"{cls.NAME}_{instance_id}"
                CeleryUtils.delete_periodic_task(task_name)

                # RPC 调用：删除节点参数
                if cls.should_sync_node_params(instance_copy):
                    cls.delete_butch_node_params(instance_copy)

                # 图中资产实例只把所属配置任务字段置空，不删除字段或实例。
                cls.clear_instance_collect_task(instance_id)
            except Exception as e:
                # 外部资源清理失败，记录错误并抛出异常，触发事务回滚
                logger.error(
                    "[CollectTask] 删除采集任务时外部资源清理失败，事务将回滚 task_name=%s, error=%s",
                    instance_name,
                    e,
                    exc_info=True,
                )
                raise BaseAppException(f"删除采集任务失败：{str(e)}")

            # 外部资源清理成功后，再删除数据库记录
            instance.delete()
            create_change_record(
                operator=request.user.username,
                model_id=model_id,
                label="采集任务",
                _type=DELETE_INST,
                message=f"删除采集任务. 任务名称: {instance_name}",
                inst_id=instance_id,
                model_object=OPERATOR_COLLECT_TASK,
                scenario=COLLECT_AUTOMATION_CHANGE,
                before_data=cls._snapshot_task(instance_copy),
            )

        cls.delete_team(instance_copy.id, instance_copy.team, [], view_self)

        return instance_id

    @classmethod
    def clear_instance_collect_task(cls, task_id):
        """把图中 collect_task 等于当前任务 ID 的值置空，保留字段，兼容 int/str 两种历史写入。"""
        task_id_int = int(task_id)
        match_params = [
            [{"field": "collect_task", "type": "int=", "value": task_id_int}],
            [{"field": "collect_task", "type": "str=", "value": str(task_id_int)}],
        ]
        entity_ids = []
        seen = set()
        with GraphClient() as ag:
            for params in match_params:
                instances, _ = ag.query_entity(INSTANCE, params)
                for instance in instances or []:
                    inst_id = instance.get("_id")
                    if inst_id is None or inst_id in seen:
                        continue
                    seen.add(inst_id)
                    entity_ids.append(inst_id)
            if entity_ids:
                ag.batch_update_node_properties(INSTANCE, entity_ids, {"collect_task": ""})

    @classmethod
    def _normalize_cloud_regions(cls, model_id, regions):
        if model_id != "qcloud":
            return regions
        return [
            {
                **region,
                "resource_name": region.get("resource_name") or region.get("RegionName") or region.get("Region") or "",
                "resource_id": region.get("resource_id") or region.get("Region") or region.get("RegionName") or "",
            }
            for region in regions
        ]

    @classmethod
    def list_regions(cls, credential, cloud_name):
        # if settings.DEBUG:
        #     cloud_name = f"{cloud_name}_local"
        instance_id = f"{cloud_name}_stargazer"
        stargazer = Stargazer(instance_id=instance_id)
        result = stargazer.list_regions(credential)
        regions = result.get("regions", {}) if isinstance(result, dict) else {}
        if result.get("success") and regions.get("success"):
            region_result = cls._normalize_cloud_regions(credential.get("model_id"), regions.get("result", []))
            return {"success": True, "result": region_result, "message": ""}
        regions = result.get("regions", {})
        return {
            "success": False,
            "result": regions.get("result", []),
            "message": regions.get("message", "获取区域失败"),
        }

    @classmethod
    def set_enabled(cls, request, view_self):
        """列表开关：只改启用状态，并按该状态撤回或重新下发采集配置。"""
        from apps.core.models.maintainer_info import maintainer_kwargs

        enabled = cls.parse_required_enabled(cls._request_payload(request))
        visible = view_self.get_object()
        with transaction.atomic():
            instance = CollectModels.objects.select_for_update().get(pk=visible.pk)
            cls.has_permission(request, instance, view_self)
            changed = bool(instance.enabled) != enabled
            if changed:
                before_snapshot = cls._snapshot_task(instance)
                maintainer = maintainer_kwargs(
                    operator=getattr(request.user, "username", None),
                    domain=getattr(request.user, "domain", None),
                    include_created=False,
                )
                for field_name, field_value in maintainer.items():
                    setattr(instance, field_name, field_value)
                instance.enabled = enabled
                instance.save(update_fields=["enabled", "updated_at", *maintainer.keys()])
                create_change_record(
                    operator=request.user.username,
                    model_id=instance.model_id,
                    label="采集任务",
                    _type=UPDATE_INST,
                    message=f"{'启用' if enabled else '关闭'}采集任务. 任务名称: {instance.name}",
                    inst_id=instance.id,
                    model_object=OPERATOR_COLLECT_TASK,
                    scenario=COLLECT_AUTOMATION_CHANGE,
                    before_data=before_snapshot,
                    after_data=cls._snapshot_task(instance),
                )
                logger.info("event=collect_task_enabled_changed task_id=%s enabled=%s", instance.id, enabled)
            task_id = instance.id

            def sync_external_resources(task_id=task_id):
                try:
                    current = CollectModels.objects.filter(pk=task_id).first()
                    if current is None:
                        return
                    cls.project_collect_task(current, replace=True)
                except Exception as exc:  # noqa: BLE001 - Post-commit external sync must remain compensatable.
                    logger.error(
                        "event=collect_task_external_sync_failed task_id=%s operation=set_enabled failed_stage=post_commit_sync error_type=%s",
                        task_id,
                        type(exc).__name__,
                        exc_info=safe_exception_info(exc),
                    )
                    raise BaseAppException("采集任务已保存，但外部资源同步失败，请重新保存任务后重试", log=False) from None

            transaction.on_commit(sync_external_resources)

        return {"id": task_id, "enabled": enabled}

    @staticmethod
    def parse_required_enabled(data):
        if not isinstance(data, dict) or "enabled" not in data or not isinstance(data.get("enabled"), bool):
            raise ValidationAppException("启用开关必须是布尔值")
        return data["enabled"]

    @classmethod
    def exec_task(cls, instance, operator):
        """
        执行任务
        """
        if isinstance(instance, CollectModels) and instance.pk:
            with transaction.atomic():
                locked_instance = CollectModels.objects.select_for_update().get(pk=instance.pk)
                return cls._exec_task_after_lock(locked_instance, operator)
        return cls._exec_task_after_lock(instance, operator)

    @classmethod
    def _exec_task_after_lock(cls, instance, operator):
        if not bool(getattr(instance, "enabled", True)) and not bool(getattr(instance, "is_system", False)):
            return WebUtils.response_error(error_message="任务已关闭", status_code=400)
        if getattr(instance, "task_type", None) == CollectPluginTypes.CONFIG_FILE:
            return WebUtils.response_error(error_message="配置文件采集仅支持周期执行", status_code=400)
        if instance.exec_status == CollectRunStatusType.RUNNING:
            return WebUtils.response_error(error_message="任务正在执行中!无法重复执行！", status_code=400)
        from apps.cmdb.models.collect_access_check import CollectAccessCheck

        if CollectAccessCheck.objects.filter(task_id=instance.pk, status="running").exists():
            return WebUtils.response_error(
                {"error_code": "check_running"},
                error_message="连通性测试进行中",
                status_code=409,
            )
        before_snapshot = cls._snapshot_task(instance)
        cls.repair_host_cloud_snapshot(instance)
        execution_id = uuid.uuid4().hex
        instance.exec_time = now()
        instance.exec_status = CollectRunStatusType.RUNNING
        instance.task_id = execution_id
        instance.format_data = {}
        instance.collect_data = {}
        instance.collect_digest = {}
        instance.save()
        node_config_id = getattr(instance, "node_mgmt_config_id", None)
        node_config_version = getattr(instance, "node_mgmt_config_version", None)
        if not settings.DEBUG:
            transaction.on_commit(
                lambda task_id=instance.id, token=execution_id: cls._dispatch_manual_execution(
                    task_id,
                    token,
                    node_config_id,
                    node_config_version,
                )
            )
        else:
            sync_collect_task(
                instance.id,
                execution_id,
                node_config_id,
                node_config_version,
                resolve_latest_round=True,
            )

        create_change_record(
            operator=operator,
            model_id=instance.model_id,
            label="采集任务",
            _type=EXECUTE,
            message=f"执行采集任务. 任务名称: {instance.name}",
            inst_id=instance.id,
            model_object=OPERATOR_COLLECT_TASK,
            scenario=COLLECT_AUTOMATION_CHANGE,
            before_data=before_snapshot,
            after_data=cls._snapshot_task(instance),
        )

        return WebUtils.response_success({"id": instance.id, "execution_id": execution_id})

    @staticmethod
    def _dispatch_manual_execution(task_id, execution_id, node_config_id, node_config_version):
        try:
            sync_collect_task.delay(
                task_id,
                execution_id,
                node_config_id,
                node_config_version,
                resolve_latest_round=True,
            )
        except Exception:
            CollectModels.objects.filter(
                id=task_id,
                task_id=execution_id,
                exec_status=CollectRunStatusType.RUNNING,
            ).update(
                exec_status=CollectRunStatusType.ERROR,
                execution_claim_token=None,
                collect_digest={"message": "采集任务下发失败，请稍后重试"},
            )
            logger.exception(
                "[CollectTask] 手动采集任务下发失败 task_id=%s execution_id=%s",
                task_id,
                execution_id,
            )
