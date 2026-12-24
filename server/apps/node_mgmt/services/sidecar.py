import hashlib
import ipaddress
import json
from datetime import datetime, timezone
from string import Template

from django.core.cache import cache
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse

from apps.core.exceptions.base_app_exception import ValidationAppException
from apps.core.logger import node_logger as logger
from apps.core.utils.crypto.aes_crypto import AESCryptor
from apps.core.utils.safe_template import build_sandboxed_env
from apps.node_mgmt.constants.collector import CollectorConstants
from apps.node_mgmt.constants.controller import ControllerConstants
from apps.node_mgmt.constants.database import CloudRegionConstants, DatabaseConstants
from apps.node_mgmt.constants.installer import InstallerConstants
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.models.action import CollectorActionTask, CollectorActionTaskNode
from apps.node_mgmt.models.cloud_region import CloudRegion
from apps.node_mgmt.models.installer import ControllerTaskNode
from apps.node_mgmt.models.sidecar import Collector, CollectorConfiguration, CollectorDispatchHold, Node, NodeCollectorConfiguration, NodeOrganization
from apps.node_mgmt.services.cloudregion import RegionService
from apps.node_mgmt.services.converge_slot import action_slot_key, claim_converge_slot, install_slot_key, new_claim_token, release_converge_slot
from apps.node_mgmt.services.node_host_metadata import NodeHostMetadataRenderContext
from apps.node_mgmt.services.node_identity import assert_cloud_ip_available, nodes_for_cloud_ip
from apps.node_mgmt.services.sidecar_cache import build_configuration_etag_cache_key, invalidate_node_configuration_etags
from apps.node_mgmt.tasks.action_task import converge_collector_action_task_for_node
from apps.node_mgmt.tasks.installer import (
    _install_task_node_needs_heartbeat_converge,
    _matches_install_connectivity_target,
    converge_controller_install_connectivity_for_node,
)
from apps.node_mgmt.utils.architecture import normalize_cpu_architecture
from apps.node_mgmt.utils.crypto_helper import EncryptedJsonResponse
from apps.node_mgmt.utils.heartbeat_interval import heartbeat_interval_for
from apps.node_mgmt.utils.sidecar import format_tags_dynamic
from apps.node_mgmt.utils.step_tracker import build_step, now_iso, update_step_by_action
from apps.node_mgmt.utils.task_result_schema import apply_result_envelope, normalize_task_details


class Sidecar:
    CONVERGE_DEBOUNCE_SECONDS = 5
    CPU_ARCHITECTURE_TAG = "cpu_architecture"
    INSTALL_TASK_NODE_TAG = "install_task_node"
    SERVER_OWNED_NODE_FIELDS = frozenset(
        {
            "id",
            "name",
            "cloud_region",
            "cloud_region_id",
            "cmdb_id",
            "monitor_id",
            "push_status",
            "created_at",
            "updated_at",
            "created_by",
            "updated_by",
            "domain",
            "updated_by_domain",
        }
    )
    CLIENT_REPORTED_NODE_FIELD_TYPES = {
        "ip": str,
        "operating_system": str,
        "cpu_architecture": str,
        "architecture": str,
        "collector_configuration_directory": str,
        "metrics": dict,
        "status": dict,
        "tags": list,
        "log_file_list": list,
        "install_method": str,
        "node_type": str,
    }
    CLIENT_REPORTED_NODE_FIELDS = frozenset(CLIENT_REPORTED_NODE_FIELD_TYPES)
    BASE_CONFIG_HEADER = "# ---- BK-Lite collector base configuration (shared by all monitoring templates) ----\n"
    INSTANCE_CONFIG_HEADER = "# ---- BK-Lite instance collection configurations (per monitoring template) ----\n"

    @classmethod
    def add_config_section_headers(cls, config_template: str, has_child_configs: bool) -> str:
        """为最终下发文件标明采集器基础配置与实例采集配置的边界。"""
        merged_template = f"{cls.BASE_CONFIG_HEADER}{(config_template or '').lstrip()}"
        if has_child_configs:
            merged_template += f"\n{cls.INSTANCE_CONFIG_HEADER}"
        return merged_template

    @staticmethod
    def ensure_trailing_newline(content: str) -> str:
        """保证配置文本以换行结尾，避免 Telegraf 解析末尾空字符串失败。"""
        if content and not content.endswith("\n"):
            return f"{content}\n"
        return content

    @classmethod
    def append_child_config(cls, merged_template: str, child_config) -> str:
        """拼接一段子配置，并保证该段以换行结尾。"""
        merged_template += f"\n# {child_config.collect_type} - {child_config.config_type}\n"
        content = child_config.content
        if str(getattr(child_config, "config_type", "") or "").lower() == "postgres":
            from apps.monitor.utils.postgres_collection_switches import sanitize_postgres_child_toml

            content = sanitize_postgres_child_toml(content)
        merged_template += cls.render_template(content, child_config.env_config)
        return cls.ensure_trailing_newline(merged_template)

    @staticmethod
    def generate_etag(data):
        """根据数据生成干净的 ETag，不加引号"""
        return hashlib.md5(data.encode("utf-8")).hexdigest()

    @staticmethod
    def generate_response_etag(data, request):
        """
        根据响应数据和请求生成 ETag
        考虑加密情况，确保 ETag 基于实际发送内容
        """
        # 检查是否需要加密
        encryption_key = None
        if request:
            encryption_key = request.META.get("HTTP_X_ENCRYPTION_KEY")

        if encryption_key:
            # 如果需要加密，基于加密后的内容生成 ETag
            from apps.node_mgmt.utils.crypto_helper import encrypt_response_data

            try:
                encrypted_content = encrypt_response_data(data, encryption_key)
                return hashlib.md5(encrypted_content.encode("utf-8")).hexdigest()
            except Exception as e:
                # 加密失败，记录警告日志并回退到明文内容，使用 Django JSON 编码器处理 datetime
                logger.warning(f"Failed to encrypt response data for ETag generation: {e}")
                json_content = json.dumps(data, ensure_ascii=False, cls=DjangoJSONEncoder)
                return hashlib.md5(json_content.encode("utf-8")).hexdigest()
        else:
            # 不需要加密，基于 JSON 内容生成 ETag，使用 Django JSON 编码器处理 datetime
            json_content = json.dumps(data, ensure_ascii=False, cls=DjangoJSONEncoder)
            return hashlib.md5(json_content.encode("utf-8")).hexdigest()

    @staticmethod
    def get_node_or_404(request, node_id):
        node = Node.objects.filter(id=node_id).first()
        if not node:
            return None, EncryptedJsonResponse(status=404, data={"error": "Node not found"}, request=request)
        return node, None

    @staticmethod
    def configuration_bound_to_node(node_id, configuration_id):
        return NodeCollectorConfiguration.objects.filter(node_id=node_id, collector_config_id=configuration_id).exists()

    @staticmethod
    def get_bound_assignment_or_404(
        request,
        node_id,
        configuration_id,
        *,
        include_child_configs=False,
        include_collector=False,
    ):
        select_related_fields = ["node", "collector_config"]
        if include_collector:
            select_related_fields.append("collector_config__collector")

        queryset = NodeCollectorConfiguration.objects.filter(node_id=node_id, collector_config_id=configuration_id).select_related(
            *select_related_fields
        )
        if include_child_configs:
            queryset = queryset.prefetch_related("collector_config__childconfig_set")

        assignment = queryset.first()
        if assignment:
            return assignment, None

        node, error_response = Sidecar.get_node_or_404(request, node_id)
        if error_response:
            return None, error_response

        return None, EncryptedJsonResponse(status=404, data={"error": "Configuration not found"}, request=request)

    @staticmethod
    def get_bound_configuration_or_404(
        request,
        node_id,
        configuration_id,
        *,
        include_child_configs=False,
        include_collector=False,
    ):
        queryset = CollectorConfiguration.objects.filter(id=configuration_id, nodes__id=node_id)
        if include_collector:
            queryset = queryset.select_related("collector")
        if include_child_configs:
            queryset = queryset.prefetch_related("childconfig_set")

        configuration = queryset.first()
        if not configuration:
            return None, EncryptedJsonResponse(status=404, data={"error": "Configuration not found"}, request=request)

        return configuration, None

    @staticmethod
    def get_version(request):
        """获取版本信息"""
        return EncryptedJsonResponse({"version": "5.0.0"}, request=request)

    @staticmethod
    def get_collectors(request):
        """获取采集器列表"""

        # 获取客户端的 ETag
        if_none_match = request.headers.get("If-None-Match")
        if if_none_match:
            if_none_match = if_none_match.strip('"')

        # 从缓存中获取采集器的 ETag
        cached_etag = cache.get("collectors_etag")

        # 如果缓存的 ETag 存在且与客户端的相同，则返回 304 Not Modified
        if cached_etag and cached_etag == if_none_match:
            response = HttpResponse(status=304)
            response["ETag"] = cached_etag
            return response

        # 从数据库获取采集器列表
        collectors = list(Collector.objects.values())
        for collector in collectors:
            collector.pop("default_template")

        # 生成新的 ETag - 基于实际响应内容
        collectors_data = {"collectors": collectors}
        new_etag = Sidecar.generate_response_etag(collectors_data, request)

        # 更新缓存中的 ETag
        cache.set("collectors_etag", new_etag, ControllerConstants.E_CACHE_TIMEOUT)

        # 返回采集器列表和新的 ETag
        return EncryptedJsonResponse(collectors_data, headers={"ETag": new_etag}, request=request)

    @staticmethod
    def asso_groups(node_id: str, groups: list):
        if groups:
            NodeOrganization.objects.bulk_create(
                [NodeOrganization(node_id=node_id, organization=group) for group in groups],
                ignore_conflicts=True,
                batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE,
            )

    @staticmethod
    def _collector_status_signature(status_payload: dict) -> str:
        collectors = status_payload.get("collectors", []) if status_payload else []
        if not isinstance(collectors, list):
            collectors = []

        normalized = []
        for item in collectors:
            if not isinstance(item, dict):
                continue
            normalized.append(
                {
                    "collector_id": item.get("collector_id"),
                    "status": item.get("status"),
                }
            )

        normalized.sort(key=lambda x: str(x.get("collector_id") or ""))
        payload = json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))
        return hashlib.md5(payload.encode("utf-8")).hexdigest()

    @staticmethod
    def _is_debounce_elapsed(cache_key: str) -> bool:
        now_ts = int(datetime.now(timezone.utc).timestamp())
        last_ts = cache.get(cache_key)
        if last_ts is not None and now_ts - int(last_ts) < Sidecar.CONVERGE_DEBOUNCE_SECONDS:
            return False
        cache.set(cache_key, now_ts, timeout=Sidecar.CONVERGE_DEBOUNCE_SECONDS * 6)
        return True

    @staticmethod
    def _enqueue_converge_once(slot_key: str, task, node_id: str) -> None:
        # 队列里的任务执行时读的是库里的最新状态，同一节点再投一条没有新信息。
        token = new_claim_token()
        if not claim_converge_slot(slot_key, token):
            return
        try:
            task.delay(node_id, token)
        except Exception:
            release_converge_slot(slot_key, token)
            raise

    @staticmethod
    def trigger_converge_tasks_if_needed(
        node_id: str,
        node_ip: str,
        status_payload: dict,
        *,
        skip_action_converge: bool = False,
    ):
        # Sidecar 心跳先上报当前采集器状态，再领取本轮下发的 start/restart/stop。
        # 领取动作的这次上报仍是动作执行前的状态，不能用来结案。
        action_running_exists = (
            False
            if skip_action_converge
            else CollectorActionTaskNode.objects.filter(
                node_id=node_id,
                status="running",
            ).exists()
        )

        target_filter = Q(**{f"result__{InstallerConstants.INSTALL_NODE_ID_KEY}": node_id})
        if node_ip:
            target_filter |= Q(ip=node_ip)
        install_needs_converge = any(
            _install_task_node_needs_heartbeat_converge(task_node)
            for task_node in ControllerTaskNode.objects.filter(
                target_filter,
                status="running",
                task__type="install",
            )
            if _matches_install_connectivity_target(task_node, node_id, node_ip)
        )

        if not action_running_exists and not install_needs_converge:
            return

        if action_running_exists:
            signature = Sidecar._collector_status_signature(status_payload)
            signature_cache_key = f"node_converge_action_signature_{node_id}"
            debounce_cache_key = f"node_converge_action_debounce_{node_id}"
            last_signature = cache.get(signature_cache_key)
            if signature != last_signature or Sidecar._is_debounce_elapsed(debounce_cache_key):
                cache.set(signature_cache_key, signature, timeout=3600)
                Sidecar._enqueue_converge_once(
                    action_slot_key(node_id),
                    converge_collector_action_task_for_node,
                    node_id,
                )

        if install_needs_converge:
            debounce_cache_key = f"node_converge_install_debounce_{node_id}"
            if Sidecar._is_debounce_elapsed(debounce_cache_key):
                Sidecar._enqueue_converge_once(
                    install_slot_key(node_id),
                    converge_controller_install_connectivity_for_node,
                    node_id,
                )

    @staticmethod
    def sync_groups(node_id: str, expected_groups: list):
        """
        Incrementally sync node organization associations.
        Calculates diff between current and expected groups, then adds/removes as needed.

        :param node_id: Node ID
        :param expected_groups: List of organization IDs the node should belong to
        """
        if not expected_groups:
            # Empty report means this heartbeat did not include organizations.
            # Keep existing associations instead of wiping the last org.
            return

        expected_set = set(expected_groups)
        current_orgs = set(NodeOrganization.objects.filter(node_id=node_id).values_list("organization", flat=True))

        to_add = expected_set - current_orgs
        to_remove = current_orgs - expected_set

        if to_remove:
            removed_count, _ = NodeOrganization.objects.filter(node_id=node_id, organization__in=to_remove).delete()
            logger.info(
                "Removed %d organization associations for node %s: %s",
                removed_count,
                node_id,
                list(to_remove),
            )

        if to_add:
            NodeOrganization.objects.bulk_create(
                [NodeOrganization(node_id=node_id, organization=org) for org in to_add],
                ignore_conflicts=True,
                batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE,
            )
            logger.info(
                "Added %d organization associations for node %s: %s",
                len(to_add),
                node_id,
                list(to_add),
            )

    @staticmethod
    def _fallback_cpu_architecture(node_id: str, request_data: dict, existing_cpu_architecture: str = "") -> str:
        cpu_architecture = normalize_cpu_architecture(request_data.get("cpu_architecture"))
        if cpu_architecture:
            return cpu_architecture

        cpu_architecture = normalize_cpu_architecture(request_data.get("architecture"))
        if cpu_architecture:
            return cpu_architecture

        tags = request_data.get("tags", [])
        if tags:
            tag_data = format_tags_dynamic(tags, [Sidecar.CPU_ARCHITECTURE_TAG])
            cpu_architectures = tag_data.get(Sidecar.CPU_ARCHITECTURE_TAG, [])
            if cpu_architectures:
                normalized_tag_arch = normalize_cpu_architecture(cpu_architectures[0])
                if normalized_tag_arch:
                    return normalized_tag_arch

        existing = normalize_cpu_architecture(existing_cpu_architecture)
        if existing:
            return existing

        operating_system = str(request_data.get("operating_system", "")).lower()
        node_ip = request_data.get("ip", "")
        if not node_ip or not operating_system:
            return ""

        task_node = ControllerTaskNode.objects.filter(ip=node_ip, os=operating_system).exclude(cpu_architecture="").order_by("-id").first()
        if task_node:
            logger.info(
                "Falling back to install task CPU architecture for node %s: %s",
                node_id,
                task_node.cpu_architecture,
            )
            return normalize_cpu_architecture(task_node.cpu_architecture)

        return ""

    @staticmethod
    def _node_attr(existing_node, field, default=""):
        if existing_node is None:
            return default
        if isinstance(existing_node, dict):
            return existing_node.get(field, default)
        return getattr(existing_node, field, default)

    @staticmethod
    def _usable_management_ip(raw_ip: str) -> str:
        candidate = str(raw_ip or "").strip()
        if not candidate:
            return ""
        try:
            address = ipaddress.ip_address(candidate)
        except ValueError:
            return ""
        if address.is_link_local or address.is_loopback or address.is_unspecified:
            return ""
        return candidate

    @staticmethod
    def _install_target_ip(node_id: str) -> str:
        task_node = (
            ControllerTaskNode.objects.filter(
                **{f"result__{InstallerConstants.INSTALL_NODE_ID_KEY}": node_id},
                task__type="install",
            )
            .exclude(ip="")
            .order_by("-id")
            .first()
        )
        if not task_node:
            return ""
        return Sidecar._usable_management_ip(task_node.ip)

    @staticmethod
    def _identity_ip_conflicts(existing_node, candidate_ip: str) -> bool:
        node_id = Sidecar._node_attr(existing_node, "id")
        cloud_region_id = Sidecar._node_attr(existing_node, "cloud_region_id")
        if cloud_region_id in (None, ""):
            return False
        return any(match.id != node_id for match in nodes_for_cloud_ip(cloud_region_id, candidate_ip))

    @staticmethod
    def _adopt_existing_identity_ip(existing_node, candidate_ip: str, reported_ip: str, reason: str) -> str:
        node_id = Sidecar._node_attr(existing_node, "id")
        existing_ip = str(Sidecar._node_attr(existing_node, "ip") or "")
        if not candidate_ip or candidate_ip == existing_ip:
            return existing_ip or candidate_ip
        if Sidecar._identity_ip_conflicts(existing_node, candidate_ip):
            logger.warning(
                "Skip %s IP update for node %s because IP is taken",
                reason,
                node_id,
            )
            return existing_ip
        logger.info(
            "Update node %s IP via %s reported_ip=%s identity_ip=%s",
            node_id,
            reason,
            reported_ip,
            candidate_ip,
        )
        return candidate_ip

    @staticmethod
    def _resolve_reported_ip(node_id: str, reported_ip: str, existing_node=None) -> str:
        """Resolve Node.ip from install target, sidecar report, and persisted node type."""
        install_ip = Sidecar._install_target_ip(node_id)
        reported = str(reported_ip or "").strip()

        if existing_node is None:
            if install_ip and install_ip != reported:
                logger.info(
                    "Use install target IP for new node %s reported_ip=%s install_ip=%s",
                    node_id,
                    reported,
                    install_ip,
                )
            return install_ip or reported

        if Sidecar._node_attr(existing_node, "node_type") == ControllerConstants.NODE_TYPE_CONTAINER:
            return Sidecar._adopt_existing_identity_ip(existing_node, reported, reported, "container_report")

        existing_ip = str(Sidecar._node_attr(existing_node, "ip") or "")
        if install_ip:
            return Sidecar._adopt_existing_identity_ip(existing_node, install_ip, reported, "install_target")
        return existing_ip or reported

    @staticmethod
    def _cached_heartbeat_updates(node_id: str, node_details: dict) -> tuple[dict, str, bool]:
        """Build the bounded metadata update allowed on an ETag cache hit."""
        request_data = dict(node_details)
        existing_node = (
            Node.objects.filter(id=node_id)
            .values(
                "id",
                "ip",
                "operating_system",
                "cpu_architecture",
                "node_type",
                "cloud_region_id",
            )
            .first()
            or {}
        )
        for field in ("ip", "operating_system"):
            if not request_data.get(field):
                request_data[field] = existing_node.get(field, "")

        resolved_ip = Sidecar._resolve_reported_ip(
            node_id,
            request_data.get("ip", ""),
            existing_node=existing_node or None,
        )
        ip_changed = bool(existing_node) and resolved_ip != existing_node.get("ip", "")

        updates = {
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "status": node_details.get("status", {}),
        }
        if ip_changed:
            updates["ip"] = resolved_ip
        existing_arch = normalize_cpu_architecture(existing_node.get("cpu_architecture", ""))
        cpu_architecture = Sidecar._fallback_cpu_architecture(
            node_id,
            request_data,
            existing_node.get("cpu_architecture", ""),
        )
        if cpu_architecture and cpu_architecture != existing_arch:
            updates["cpu_architecture"] = cpu_architecture

        return updates, resolved_ip, ip_changed

    @staticmethod
    def _filter_reported_node_details(node_id: str, node_details: dict) -> dict:
        """Keep heartbeat input within fields owned by the Sidecar client."""
        if not isinstance(node_details, dict):
            raise ValidationAppException("node_details must be an object")
        invalid_fields = [
            field
            for field, value in node_details.items()
            if field in Sidecar.CLIENT_REPORTED_NODE_FIELD_TYPES and not isinstance(value, Sidecar.CLIENT_REPORTED_NODE_FIELD_TYPES[field])
        ]
        if invalid_fields or any(not isinstance(tag, str) for tag in node_details.get("tags", [])):
            raise ValidationAppException("node_details contains invalid field values")
        dropped_fields = set(node_details) - Sidecar.CLIENT_REPORTED_NODE_FIELDS
        if dropped_fields:
            server_fields = sorted(dropped_fields & Sidecar.SERVER_OWNED_NODE_FIELDS)
            unknown_field_count = len(dropped_fields - Sidecar.SERVER_OWNED_NODE_FIELDS)
            logger.warning(
                "Ignored non-client fields in Sidecar heartbeat node_id=%s server_fields=%s unknown_field_count=%d",
                node_id,
                ",".join(server_fields),
                unknown_field_count,
            )
        return {key: value for key, value in node_details.items() if key in Sidecar.CLIENT_REPORTED_NODE_FIELDS}

    @staticmethod
    def _default_collector_priority(collector_cpu_architecture: str, node_cpu_architecture: str) -> int:
        collector_arch = normalize_cpu_architecture(collector_cpu_architecture)
        node_arch = normalize_cpu_architecture(node_cpu_architecture)

        if node_arch == NodeConstants.ARM64_ARCH:
            if collector_arch == NodeConstants.ARM64_ARCH:
                return 2
            return 0

        if node_arch == NodeConstants.X86_64_ARCH:
            if collector_arch == NodeConstants.X86_64_ARCH:
                return 2
            if not collector_arch:
                return 1
            return 0

        if not collector_arch:
            return 2
        if collector_arch == NodeConstants.X86_64_ARCH:
            return 1
        return 0

    @staticmethod
    def allowed_collector_architectures(node_cpu_architecture):
        node_arch = normalize_cpu_architecture(node_cpu_architecture)
        if node_arch == NodeConstants.ARM64_ARCH:
            return [NodeConstants.ARM64_ARCH]
        if node_arch == NodeConstants.X86_64_ARCH:
            return [NodeConstants.X86_64_ARCH, ""]
        return ["", NodeConstants.X86_64_ARCH]

    @classmethod
    def _get_default_collectors_for_node(cls, node):
        node_arch = normalize_cpu_architecture(getattr(node, "cpu_architecture", ""))
        allowed_architectures = cls.allowed_collector_architectures(node_arch)
        collector_objs = Collector.objects.filter(
            controller_default_run=True,
            node_operating_system=node.operating_system,
            cpu_architecture__in=allowed_architectures,
        ).order_by("name", "cpu_architecture", "id")

        selected_collectors = {}
        for collector_obj in collector_objs:
            priority = cls._default_collector_priority(collector_obj.cpu_architecture, node_arch)
            current = selected_collectors.get(collector_obj.name)
            if current is None or priority > current[0]:
                selected_collectors[collector_obj.name] = (priority, collector_obj)

        return {name: collector for name, (_, collector) in selected_collectors.items()}

    @staticmethod
    def default_parent_collector_name(config_name, node_id, collector_name=""):
        if collector_name:
            return collector_name
        suffix = f"-{node_id}"
        if config_name and str(config_name).endswith(suffix) and len(str(config_name)) > len(suffix):
            return str(config_name)[: -len(suffix)]
        return ""

    @staticmethod
    def collector_architecture_matches_node(collector_cpu_architecture, node_cpu_architecture) -> bool:
        node_arch = normalize_cpu_architecture(node_cpu_architecture)
        collector_arch = normalize_cpu_architecture(collector_cpu_architecture)
        if node_arch == NodeConstants.ARM64_ARCH:
            return collector_arch == NodeConstants.ARM64_ARCH
        if node_arch == NodeConstants.X86_64_ARCH:
            return collector_arch == NodeConstants.X86_64_ARCH or not collector_cpu_architecture
        return collector_arch != NodeConstants.ARM64_ARCH

    @classmethod
    def rebind_default_parent_configs(cls, node, collector_names=None):
        node_arch = normalize_cpu_architecture(getattr(node, "cpu_architecture", ""))
        result = {"rebound": [], "failed": []}
        if not node_arch:
            return result

        selected_collectors = cls._get_default_collectors_for_node(node)
        configs = CollectorConfiguration.objects.filter(nodes=node, is_pre=True).select_related("collector")
        unbound = False
        for config in configs:
            collector = config.collector
            collector_name = cls.default_parent_collector_name(
                config.name,
                node.id,
                collector.name if collector else "",
            )
            if not collector_name:
                continue
            if collector_names is not None and collector_name not in collector_names:
                continue
            if config.name != f"{collector_name}-{node.id}":
                continue
            if collector and cls.collector_architecture_matches_node(collector.cpu_architecture, node_arch):
                continue

            desired_collector = selected_collectors.get(collector_name)
            parent_arch = (collector.cpu_architecture if collector else "") or "none"
            if not desired_collector:
                failure = {
                    "node_id": node.id,
                    "config_id": config.id,
                    "collector_name": collector_name,
                    "collector_id": config.collector_id,
                    "node_cpu_architecture": node_arch,
                    "parent_collector_cpu_architecture": parent_arch,
                }
                result["failed"].append(failure)
                logger.warning(
                    "event=default_parent_rebind_failed node_id=%s collector_name=%s config_id=%s node_cpu_architecture=%s parent_collector_cpu_architecture=%s failed_stage=rebind_default_parent error_type=missing_target_collector",
                    node.id,
                    collector_name,
                    config.id,
                    node_arch,
                    parent_arch,
                )
                if config.collector_id:
                    config.collector = None
                    config.save(update_fields=["collector"])
                    unbound = True
                continue

            previous_collector_id = config.collector_id
            config.collector = desired_collector
            config.save(update_fields=["collector"])
            result["rebound"].append(
                {
                    "node_id": node.id,
                    "config_id": config.id,
                    "collector_name": collector_name,
                    "previous_collector_id": previous_collector_id,
                    "collector_id": desired_collector.id,
                    "previous_collector_cpu_architecture": parent_arch,
                    "collector_cpu_architecture": desired_collector.cpu_architecture or "legacy",
                }
            )
            logger.debug(
                "event=default_parent_rebound node_id=%s config_id=%s collector_name=%s previous_collector_id=%s collector_id=%s",
                node.id,
                config.id,
                collector_name,
                previous_collector_id,
                desired_collector.id,
            )

        if result["rebound"] or unbound:
            invalidate_node_configuration_etags([node.id])
        if result["rebound"] or result["failed"]:
            logger.info(
                "event=default_parent_configs_rebound node_id=%s cpu_architecture=%s rebound_count=%s failed_count=%s",
                node.id,
                node_arch,
                len(result["rebound"]),
                len(result["failed"]),
            )
        return result

    @staticmethod
    def architecture_mismatch_error(node_id, collector_name, node_cpu_architecture, parent_collector_cpu_architecture):
        return (
            f"Collector configuration not found for node {node_id} and collector {collector_name}: "
            f"node_cpu_architecture={node_cpu_architecture or 'unknown'}, "
            f"parent_collector_cpu_architecture={parent_collector_cpu_architecture or 'unknown'}"
        )

    @staticmethod
    def _create_sidecar_node(node_id, request_data):
        """Create a Node only when (cloud_region, ip) is still free."""
        lookup_cloud_region_id = request_data.get("cloud_region_id") or CloudRegionConstants.DEFAULT_CLOUD_REGION_ID
        with transaction.atomic():
            CloudRegion.objects.select_for_update().filter(id=lookup_cloud_region_id).first()
            locked_self = Node.objects.select_for_update().filter(id=node_id).first()
            if locked_self:
                return locked_self, node_id, False
            assert_cloud_ip_available(
                lookup_cloud_region_id,
                request_data.get("ip", ""),
                lock=True,
            )
            return Node.objects.create(**request_data), node_id, True

    @staticmethod
    def _notify_collectors_node_returned(node):
        """同一节点 ID 重建后通知监控和日志挂回。与延迟推送一样在事务外，失败不阻断心跳。"""
        from apps.node_mgmt.services.node_collection_exit import log_collection_exit_failure

        organization_ids = list(NodeOrganization.objects.filter(node_id=node.id).values_list("organization", flat=True))
        try:
            from apps.monitor.services.collector_node_exit import MonitorCollectorNodeExit

            host_instance_id = MonitorCollectorNodeExit.on_node_returned(node, organization_ids)
            if host_instance_id and not str(node.monitor_id or "").strip():
                Node.objects.filter(id=node.id).filter(Q(monitor_id="") | Q(monitor_id__isnull=True)).update(monitor_id=host_instance_id)
        except Exception as exc:
            log_collection_exit_failure(node.id, "monitor_returned", exc)
        try:
            from apps.log.services.collector_node_exit import LogCollectorNodeExit

            LogCollectorNodeExit.on_node_returned(node, organization_ids)
        except Exception as exc:
            log_collection_exit_failure(node.id, "log_returned", exc)

    @staticmethod
    def _consume_deferred_module_push(node):
        """sidecar 首次建节点钩子：按安装勾选补推 CMDB/监控。失败不阻断心跳。"""
        from apps.node_mgmt.services.module_push import ModulePushService

        try:
            ModulePushService.consume_deferred_push_for_node(node)
        except Exception as exc:
            logger.exception(
                "[ModulePush] deferred consume failed node_id=%s failed_stage=deferred_consume error_type=%s",
                getattr(node, "id", None),
                type(exc).__name__,
            )

    @staticmethod
    def _refresh_existing_sidecar_node(node, node_id, request_data):
        # Existing node organization ownership is managed by the server/UI.
        # Sidecar may heartbeat with stale group tags before sidecar.yaml is
        # updated, so do not let those tags roll back user edits.
        request_data.update(updated_at=datetime.now(timezone.utc).isoformat())
        node_info = {key: val for key, val in request_data.items() if key not in ("name", "id", "cloud_region_id")}
        if not node_info.get("cpu_architecture"):
            node_info.pop("cpu_architecture", None)
        updated_count = Node.objects.filter(id=node_id).update(**node_info)
        if updated_count and request_data.get("ip", "") != node.ip:
            invalidate_node_configuration_etags([node_id])

    @staticmethod
    def _supplement_held_collector_stops(node_id, node_details):
        """心跳补一次停止。失败只记日志，不打断这份心跳。"""
        status_payload = node_details.get("status") if isinstance(node_details, dict) else None
        try:
            from apps.node_mgmt.services.collector_dispatch import supplement_held_collector_stops

            supplement_held_collector_stops(node_id, status_payload)
        except Exception as exc:
            logger.warning(
                "held collector stop supplement failed, node_id=%s, failed_stage=supplement_stop, error_type=%s",
                node_id,
                type(exc).__name__,
            )

    @staticmethod
    def update_node_client(request, node_id):
        """更新sidecar客户端信息"""

        node_details = Sidecar._filter_reported_node_details(node_id, request.data.get("node_details", {}))
        Sidecar._supplement_held_collector_stops(node_id, node_details)

        # 获取客户端发送的ETag
        if_none_match = request.headers.get("If-None-Match")
        if if_none_match:
            if_none_match = if_none_match.strip('"')

        # 从缓存中获取node的ETag
        cached_etag = cache.get(f"node_etag_{node_id}")

        # 如果缓存的ETag存在且与客户端的相同，则返回304 Not Modified
        if cached_etag and cached_etag == if_none_match:
            updates, node_ip, ip_changed = Sidecar._cached_heartbeat_updates(node_id, node_details)
            with transaction.atomic():
                updated_count = Node.objects.filter(id=node_id).update(**updates)
                if updated_count and updates.get("cpu_architecture"):
                    rebound_node = Node.objects.filter(id=node_id).first()
                    if rebound_node:
                        Sidecar.rebind_default_parent_configs(rebound_node)
            if updated_count and ip_changed:
                invalidate_node_configuration_etags([node_id])
            Sidecar.trigger_converge_tasks_if_needed(node_id, node_ip, updates["status"])

            response = HttpResponse(status=304)
            response["ETag"] = cached_etag
            return response

        if not node_details.get("operating_system"):
            raise ValidationAppException("node_details.operating_system is required")

        # 从请求体中获取数据
        request_data = dict(
            id=node_id,
            name=request.data.get("node_name", ""),
            **node_details,
        )

        # 操作系统转小写
        request_data.update(operating_system=request_data["operating_system"].lower())

        # 更新或创建 Sidecar 信息
        node = Node.objects.filter(id=node_id).first()
        previous_cpu_architecture = normalize_cpu_architecture(getattr(node, "cpu_architecture", "") if node else "")
        request_data.update(ip=Sidecar._resolve_reported_ip(node_id, request_data.get("ip", ""), existing_node=node))
        request_data.update(
            cpu_architecture=Sidecar._fallback_cpu_architecture(
                node_id,
                request_data,
                getattr(node, "cpu_architecture", "") if node else "",
            )
        )
        request_data.pop("architecture", None)

        logger.debug("sidecar node update: node_id=%s field_count=%s", node_id, len(request_data))

        # 处理标签数据
        allowed_prefixes = [
            ControllerConstants.GROUP_TAG,
            ControllerConstants.CLOUD_TAG,
            ControllerConstants.INSTALL_METHOD_TAG,
            ControllerConstants.NODE_TYPE_TAG,
            Sidecar.CPU_ARCHITECTURE_TAG,
            Sidecar.INSTALL_TASK_NODE_TAG,
        ]
        tags_data = format_tags_dynamic(request_data.get("tags", []), allowed_prefixes)

        cpu_architecture_tags = tags_data.get(Sidecar.CPU_ARCHITECTURE_TAG, [])
        if cpu_architecture_tags and not request_data.get("cpu_architecture"):
            request_data.update(cpu_architecture=normalize_cpu_architecture(cpu_architecture_tags[0]))

        # 补充云区域关联
        clouds = tags_data.get(ControllerConstants.CLOUD_TAG, [])
        if clouds and not node:
            try:
                request_data.update(cloud_region_id=int(clouds[0]))
            except (TypeError, ValueError) as exc:
                raise ValidationAppException("node_details.tags contains an invalid zone") from exc

        # 补充安装方法
        install_methods = tags_data.get(ControllerConstants.INSTALL_METHOD_TAG, [])
        if install_methods:
            if install_methods[0] in [
                ControllerConstants.AUTO,
                ControllerConstants.MANUAL,
            ]:
                request_data.update(install_method=install_methods[0])

        # 补充节点类型
        node_types = tags_data.get(ControllerConstants.NODE_TYPE_TAG, [])
        if node_types:
            request_data.update(node_type=node_types[0])

        created = False
        first_sidecar_contact = bool(node) and not node.status
        if not node:
            node, node_id, created = Sidecar._create_sidecar_node(node_id, request_data)
            if created:
                Sidecar.asso_groups(node_id, tags_data.get(ControllerConstants.GROUP_TAG, []))
                Sidecar.create_default_config(node, node_types)
                Sidecar._consume_deferred_module_push(node)

        if not created:
            if first_sidecar_contact:
                Sidecar.create_default_config(node, node_types)
                Sidecar._consume_deferred_module_push(node)
            with transaction.atomic():
                Sidecar._refresh_existing_sidecar_node(node, node_id, request_data)
                refreshed_node = Node.objects.filter(id=node_id).first()
                current_cpu_architecture = normalize_cpu_architecture(
                    getattr(refreshed_node, "cpu_architecture", "") if refreshed_node else ""
                )
                if refreshed_node and current_cpu_architecture and current_cpu_architecture != previous_cpu_architecture:
                    Sidecar.rebind_default_parent_configs(refreshed_node)
        else:
            refreshed_node = Node.objects.filter(id=node_id).first()
            current_cpu_architecture = normalize_cpu_architecture(
                getattr(refreshed_node, "cpu_architecture", "") if refreshed_node else ""
            )
            if refreshed_node and current_cpu_architecture and current_cpu_architecture != previous_cpu_architecture:
                Sidecar.rebind_default_parent_configs(refreshed_node)

        Sidecar._notify_collectors_node_returned(node)

        # 预取相关数据，减少查询次数
        new_obj = Node.objects.prefetch_related("action_set", "collectorconfiguration_set").get(id=node_id)

        # 构造响应数据
        response_data = dict(
            configuration={
                "update_interval": heartbeat_interval_for(node_id),
                "send_status": True,
            },  # 配置信息, 按节点 id 固定在 30 到 39 秒
            configuration_override=True,  # 是否覆盖配置
            actions=[],  # 采集器状态
            assignments=[],  # 采集器配置
        )

        # 节点操作信息
        action_obj = new_obj.action_set.first()
        actions_delivered = False
        if action_obj:
            actions_delivered = True
            response_data.update(actions=action_obj.action)

            for action_item in action_obj.action:
                task_id = action_item.get("task_id")
                if not task_id:
                    continue
                task_node = CollectorActionTaskNode.objects.filter(task_id=task_id, node_id=node_id).first()
                if task_node and task_node.status == "waiting":
                    task_node.status = "running"
                    task_node.result = apply_result_envelope(
                        {
                            "steps": [
                                build_step(
                                    "consume_ack",
                                    "success",
                                    "Sidecar acknowledged action",
                                    timestamp=now_iso(),
                                    details=normalize_task_details(
                                        {
                                            "delivered": True,
                                            "collector_id": action_item.get("collector_id"),
                                        },
                                        message="Sidecar acknowledged action",
                                    ),
                                ),
                                build_step(
                                    "execute_command",
                                    "running",
                                    "Execute collector action",
                                    timestamp=now_iso(),
                                ),
                            ],
                        },
                        overall_status="running",
                        final_message="Collector action acknowledged by sidecar",
                    )
                    task_node.save(update_fields=["status", "result"])

                elif task_node and task_node.status == "running":
                    result = task_node.result or {}
                    steps = result.get("steps", [])
                    consume_ack_step = next(
                        (step for step in steps if step.get("action") == "consume_ack"),
                        None,
                    )
                    if consume_ack_step and consume_ack_step.get("status") == "running":
                        update_step_by_action(
                            result,
                            "consume_ack",
                            "success",
                            "Sidecar acknowledged action",
                            details=normalize_task_details(
                                {
                                    "delivered": True,
                                    "collector_id": action_item.get("collector_id"),
                                },
                                message="Sidecar acknowledged action",
                            ),
                            timestamp=now_iso(),
                        )

                    execute_step = next(
                        (step for step in steps if step.get("action") == "execute_command"),
                        None,
                    )
                    if not execute_step:
                        steps.append(
                            build_step(
                                "execute_command",
                                "running",
                                "Execute collector action",
                                timestamp=now_iso(),
                            )
                        )

                    result["steps"] = steps
                    task_node.result = apply_result_envelope(
                        result,
                        overall_status="running",
                        final_message="Collector action acknowledged by sidecar",
                    )
                    task_node.save(update_fields=["result"])

                    CollectorActionTask.objects.filter(id=task_id, status="waiting").update(status="running")

            action_obj.delete()

        # 节点配置信息。暂不下发的采集器留在库里，但不进入这份清单。
        held_collector_ids = set(CollectorDispatchHold.objects.filter(node_id=node_id).values_list("collector_id", flat=True))
        assignments = [
            item
            for item in new_obj.collectorconfiguration_set.all()
            if item.collector_id and item.collector_id not in held_collector_ids
        ]
        if assignments:
            response_data.update(assignments=[{"collector_id": i.collector_id, "configuration_id": i.id} for i in assignments])

        # 生成新的ETag - 基于实际响应内容
        new_etag = Sidecar.generate_response_etag(response_data, request)
        # 更新缓存中的ETag
        cache.set(f"node_etag_{node_id}", new_etag, ControllerConstants.E_CACHE_TIMEOUT)

        # 返回响应
        node_status = request_data.get("status", {})
        Sidecar.trigger_converge_tasks_if_needed(
            node_id,
            new_obj.ip,
            node_status,
            skip_action_converge=actions_delivered,
        )
        return EncryptedJsonResponse(status=202, data=response_data, headers={"ETag": new_etag}, request=request)

    @staticmethod
    def get_node_config(request, node_id, configuration_id):
        """获取节点配置信息"""

        # 获取客户端发送的 ETag
        if_none_match = request.headers.get("If-None-Match")
        if if_none_match:
            if_none_match = if_none_match.strip('"')

        # 从缓存中获取配置的 ETag
        cache_key = build_configuration_etag_cache_key(node_id, configuration_id)
        cached_entry = cache.get(cache_key)

        # 缓存命中仍校验当前绑定与 Node 主机身份，避免并发旧请求复活旧配置。
        if isinstance(cached_entry, dict) and if_none_match:
            node_identity = (
                NodeCollectorConfiguration.objects.filter(node_id=node_id, collector_config_id=configuration_id)
                .values_list("node__name", "node__ip")
                .first()
            )
            if node_identity is None:
                node, error_response = Sidecar.get_node_or_404(request, node_id)
                if error_response:
                    return error_response
                return EncryptedJsonResponse(status=404, data={"error": "Configuration not found"}, request=request)

            current_host_context = NodeHostMetadataRenderContext.build(*node_identity)
            if current_host_context.matches_cache_entry(cached_entry, if_none_match):
                response = HttpResponse(status=304)
                response["ETag"] = cached_entry["etag"]
                return response

        assignment, error_response = Sidecar.get_bound_assignment_or_404(
            request,
            node_id,
            configuration_id,
            include_child_configs=True,
            include_collector=True,
        )
        if error_response:
            return error_response

        node = assignment.node
        configuration = assignment.collector_config
        host_context = NodeHostMetadataRenderContext.build(node.name, node.ip)

        collector = configuration.collector
        if collector is None:
            return EncryptedJsonResponse(status=404, data={"error": "Configuration not found"}, request=request)
        section_headers = {}
        if collector.default_config:
            section_headers = collector.default_config.get("config_section", {})

        child_configs = list(configuration.childconfig_set.all())
        # 合并子配置内容到模板。显式分段避免将采集器的全局监听/处理逻辑误认为某个实例模板。
        merged_template = Sidecar.add_config_section_headers(
            configuration.config_template,
            has_child_configs=bool(child_configs),
        )
        child_render_variables = Sidecar.collect_child_render_variables(child_configs)

        if child_configs and section_headers:
            grouped_configs = {}
            ungrouped_configs = []
            for child_config in child_configs:
                if child_config.config_section:
                    grouped_configs.setdefault(child_config.config_section, []).append(child_config)
                else:
                    ungrouped_configs.append(child_config)

            for section_key in section_headers.keys():
                configs = grouped_configs.get(section_key, [])
                if configs:
                    header = section_headers.get(section_key, "")
                    if header:
                        merged_template += header
                    for child_config in configs:
                        merged_template = Sidecar.append_child_config(merged_template, child_config)

            for child_config in ungrouped_configs:
                merged_template = Sidecar.append_child_config(merged_template, child_config)
        else:
            for child_config in child_configs:
                merged_template = Sidecar.append_child_config(merged_template, child_config)

        configuration_data = dict(
            id=configuration.id,
            collector_id=configuration.collector_id,
            name=configuration.name,
            template=merged_template,
            env_config=configuration.env_config or {},
        )
        # TODO test merged_template

        variables = Sidecar.get_variables(node)

        # 如果配置中有 env_config，则合并到变量中
        if configuration_data.get("env_config"):
            variables.update(configuration_data["env_config"])
        variables.update(child_render_variables)
        # 子配置里的网卡是用户原样输入；真正下发值只在这里按节点系统决定一次。
        variables["PACKETBEAT_DEVICE"] = Sidecar.resolve_packetbeat_device(
            variables.get("PACKETBEAT_DEVICE"),
            node.operating_system,
        )

        # 渲染配置模板
        configuration_data["template"] = Sidecar.ensure_trailing_newline(
            Sidecar.render_template(
                configuration_data["template"],
                variables,
                trusted_reserved_variables=host_context.variables,
            )
        )

        # 生成新的 ETag - 基于实际响应内容
        new_etag = Sidecar.generate_response_etag(configuration_data, request)

        # 更新缓存中的 ETag
        cache.set(cache_key, host_context.build_cache_entry(new_etag), ControllerConstants.E_CACHE_TIMEOUT)

        # 返回配置信息和新的 ETag
        return EncryptedJsonResponse(configuration_data, headers={"ETag": new_etag}, request=request)

    @staticmethod
    def get_node_config_env(request, node_id, configuration_id):
        assignment, error_response = Sidecar.get_bound_assignment_or_404(
            request,
            node_id,
            configuration_id,
            include_child_configs=True,
        )
        if error_response:
            return error_response

        node = assignment.node
        obj = assignment.collector_config

        cloud_region_secret_env = Sidecar.get_cloud_region_secret_envconfig(node)
        aes_obj = AESCryptor()

        # 合并环境变量：主配置的 env_config
        merged_env_config = {}
        if obj.env_config and isinstance(obj.env_config, dict):
            merged_env_config.update(obj.env_config)

        # 合并子配置的 env_config，按排序顺序处理
        for child_config in obj.childconfig_set.all():
            if child_config.env_config and isinstance(child_config.env_config, dict):
                merged_env_config.update(child_config.env_config)

        # 解密包含password的环境变量
        decrypted_env_config = {}
        for key, value in merged_env_config.items():
            if "password" in key.lower() and value:
                try:
                    # 对包含password的key进行解密
                    decrypted_env_config[key] = aes_obj.decode(str(value))
                except Exception as e:
                    logger.warning(
                        "Failed to decrypt password field %s: error_type=%s",
                        key,
                        type(e).__name__,
                    )
                    # 如果解密失败，可能是明文存储的，直接使用原值
                    decrypted_env_config[key] = str(value)
            else:
                decrypted_env_config[key] = str(value)

        # 合并云区域环境变量（仅 NATS_PASSWORD 和 NATS_ADMIN_PASSWORD，优先级较低，配置级的env_config会覆盖同名变量）
        final_env_config = {}
        final_env_config.update(cloud_region_secret_env)
        final_env_config.update(decrypted_env_config)

        logger.debug(
            "Merged env config for configuration %s: %s variables (NATS_PASSWORD from cloud region: %s, NATS_ADMIN_PASSWORD from cloud region: %s)",
            configuration_id,
            len(final_env_config),
            "yes" if NodeConstants.NATS_PASSWORD_KEY in cloud_region_secret_env else "no",
            "yes" if NodeConstants.NATS_ADMIN_PASSWORD_KEY in cloud_region_secret_env else "no",
        )

        return EncryptedJsonResponse(data=dict(id=configuration_id, env_config=final_env_config), request=request)

    @staticmethod
    def get_cloud_region_envconfig(node_obj):
        """获取云区域环境变量"""
        return RegionService.get_cloud_region_envconfig(node_obj.cloud_region_id)

    @staticmethod
    def get_cloud_region_secret_envconfig(node_obj):
        return RegionService.get_cloud_region_envconfig(
            node_obj.cloud_region_id,
            keys=NodeConstants.CLOUD_REGION_NATS_SECRET_KEYS,
        )

    @staticmethod
    def default_packetbeat_device(operating_system: str) -> str:
        """Windows 默认按默认路由选网卡。

        写死索引 0 会落到 WAN Miniport，link type 是 Raw，Packetbeat 8.15 直接退出；
        默认路由指向的是实际上外网的 Ethernet/Wi-Fi，换网卡、换插口也仍然成立。
        """
        return "default_route" if operating_system == "windows" else "any"

    @staticmethod
    def resolve_packetbeat_device(device, operating_system) -> str:
        """按节点系统决定 Packetbeat 实际监听的网卡。

        Windows 不接受 any，空值和 any 都会让采集器启动退出，所以回到默认路由所在网卡。
        其他系统多个网卡折叠成 any，才能采到全部网卡。
        """
        normalized_os = str(operating_system or "").strip().lower()
        is_windows = normalized_os == NodeConstants.WINDOWS_OS
        raw_device = "" if device is None else str(device)
        devices = [item.strip() for item in raw_device.split(",") if item.strip()]
        if is_windows:
            devices = [item for item in devices if item.lower() != "any"]
            if devices:
                return devices[0]
            return Sidecar.default_packetbeat_device(normalized_os)
        if len(devices) == 1:
            return devices[0]
        return "any" if devices else Sidecar.default_packetbeat_device(normalized_os)

    @staticmethod
    def get_variables(node_obj):
        """获取变量"""
        variables = Sidecar.get_cloud_region_envconfig(node_obj)
        node_dict = {
            "node__id": node_obj.id,
            "node__cloud_region": node_obj.cloud_region_id,
            "node__name": node_obj.name,
            "node__ip": node_obj.ip,
            "node__ip_filter": node_obj.ip.replace(".", "-").replace("*", "-").replace("*", ">"),
            "node__operating_system": node_obj.operating_system,
            "node__collector_configuration_directory": node_obj.collector_configuration_directory,
            "PACKETBEAT_DEVICE": Sidecar.default_packetbeat_device(node_obj.operating_system),
        }
        variables.update(node_dict)
        return variables

    @staticmethod
    def collect_child_render_variables(child_configs):
        variables = {}
        for child_config in child_configs:
            for key, value in (child_config.env_config or {}).items():
                if "__" not in key:
                    variables[key] = value
        return variables

    @staticmethod
    def render_template(template_str, variables, *, trusted_reserved_variables=None):
        """
        渲染字符串模板，将 ${变量} 替换为给定的值。

        :param template_str: 包含模板变量的字符串
        :param variables: 字典，包含变量名和对应值
        :return: 渲染后的字符串
        """
        # 排除password相关的变量渲染，走env_config渲染
        _variables = {k: v for k, v in variables.items() if "password" not in k.lower()}
        _variables = NodeHostMetadataRenderContext.prepare_template_variables(
            _variables,
            trusted_reserved_variables,
        )
        template_str = template_str.replace("node.", "node__")
        template = Template(template_str)
        return template.safe_substitute(_variables)

    @staticmethod
    def create_default_config(node, node_types):
        collector_objs = Sidecar._get_default_collectors_for_node(node).values()
        variables = Sidecar.get_cloud_region_envconfig(node)
        default_sidecar_mode = variables.get("SIDECAR_INPUT_MODE", "nats")

        resolved_node_types = set(node_types or [])
        if node.node_type:
            resolved_node_types.add(node.node_type)

        is_container_node = ControllerConstants.NODE_TYPE_CONTAINER in resolved_node_types

        for collector_obj in collector_objs:
            try:
                if collector_obj.name in CollectorConstants.DEFAULT_CONTAINER_COLLECTOR_CONFIGS:
                    if not is_container_node:
                        continue

                if not collector_obj.default_config:
                    continue

                config_template = collector_obj.default_config.get(default_sidecar_mode, None)

                if not config_template:
                    continue

                # 如果是容器节点，从 default_config 中获取附加配置并追加到模板后面
                if is_container_node:
                    add_config = collector_obj.default_config.get("add_config", "")
                    if add_config:
                        config_template = config_template + "\n" + add_config
                        logger.debug(f"Node {node.id} is a container node, appending add_config for {collector_obj.name}")

                # 渲染模板
                tpl = build_sandboxed_env().from_string(config_template)
                _config_template = tpl.render(variables)

                existing_pre_configuration = CollectorConfiguration.objects.filter(collector=collector_obj, nodes=node, is_pre=True).first()
                if existing_pre_configuration:
                    update_fields = []
                    if existing_pre_configuration.config_template != _config_template:
                        existing_pre_configuration.config_template = _config_template
                        update_fields.append("config_template")
                    if existing_pre_configuration.cloud_region_id != node.cloud_region_id:
                        existing_pre_configuration.cloud_region = node.cloud_region
                        update_fields.append("cloud_region")

                    if update_fields:
                        existing_pre_configuration.save(update_fields=update_fields)
                        logger.debug(f"Node {node.id} updated default configuration for collector {collector_obj.name}.")
                    else:
                        logger.debug(f"Node {node.id} default configuration for collector {collector_obj.name} is up to date.")
                    continue

                # 如果已经存在关联的自定义配置则跳过，避免覆盖用户配置
                if CollectorConfiguration.objects.filter(collector=collector_obj, nodes=node).exists():
                    logger.info(
                        "Node %s already has a custom configuration for collector %s, " "skipping default configuration creation.",
                        node.id,
                        collector_obj.name,
                    )
                    continue

                configuration = CollectorConfiguration.objects.create(
                    name=f"{collector_obj.name}-{node.id}",
                    collector=collector_obj,
                    config_template=_config_template,
                    is_pre=True,
                    cloud_region=node.cloud_region,
                )
                configuration.nodes.add(node)

            except Exception as e:
                logger.error(f"create node {node.id} {collector_obj.name} default configuration failed {e}")
