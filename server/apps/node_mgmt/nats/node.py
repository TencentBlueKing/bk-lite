import threading
import uuid
from collections import defaultdict
from datetime import timedelta

from django.db import IntegrityError, connection, transaction
from django.db.models import Count, F, Q
from django.utils import timezone as dj_timezone
from rest_framework.exceptions import ValidationError as DRFValidationError

import nats_client
from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.logger import node_logger as logger
from apps.core.utils.crypto.aes_crypto import AESCryptor
from apps.core.utils.current_team_scope import _normalize_organization_ids
from apps.core.utils.permission_utils import permission_filter
from apps.core.utils.safe_template import build_sandboxed_env
from apps.node_mgmt.constants.controller import ControllerConstants
from apps.node_mgmt.constants.database import DatabaseConstants, EnvVariableConstants
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.management.services.node_init.collector_init import import_collector
from apps.node_mgmt.models import (
    ChildConfig,
    CloudRegion,
    Collector,
    CollectorConfiguration,
    Node,
    NodeCollectorConfiguration,
    NodeOrganization,
    SidecarEnv,
)
from apps.node_mgmt.serializers.installer import ControllerInstallRequestSerializer
from apps.node_mgmt.services.cloudregion import RegionService
from apps.node_mgmt.services.installer import InstallerService
from apps.node_mgmt.services.node import NodeService
from apps.node_mgmt.services.node_status_filter import ACTIVE_WINDOW_SECONDS
from apps.node_mgmt.services.sidecar import Sidecar
from apps.node_mgmt.services.sidecar_cache import invalidate_bulk_child_config_etags, invalidate_bulk_config_node_etags
from apps.node_mgmt.tasks.installer import install_collector as install_collector_task
from apps.node_mgmt.tasks.installer import install_controller as install_controller_task
from apps.node_mgmt.utils.architecture import normalize_cpu_architecture

LEGACY_NODE_LIST_CALLSITES = frozenset(
    {
        "alerts.target_resolver",
        "cmdb.node_sync",
        "job_mgmt.connection_test",
        "job_mgmt.execution",
        "stargazer.node_info",
    }
)
PUBLIC_CLOUD_REGION_CONFIG_KEYS = (NodeConstants.SERVER_URL_KEY,)
_observed_legacy_node_list_callsites: set[str] = set()
_legacy_node_list_observation_lock = threading.Lock()


def _observe_legacy_node_list_callsite(declared_callsite: str) -> None:
    with _legacy_node_list_observation_lock:
        if declared_callsite in _observed_legacy_node_list_callsites:
            return
        _observed_legacy_node_list_callsites.add(declared_callsite)

    logger.warning(
        "legacy node_list skip_permission used; declared_callsite=%s authorization_source=untrusted_payload",
        declared_callsite,
    )


class NatsService:
    @staticmethod
    def _allowed_architectures(node_arch: str) -> list[str]:
        normalized_arch = normalize_cpu_architecture(node_arch)
        if normalized_arch == NodeConstants.ARM64_ARCH:
            return [NodeConstants.ARM64_ARCH]
        if normalized_arch == NodeConstants.X86_64_ARCH:
            return [NodeConstants.X86_64_ARCH, ""]
        return ["", NodeConstants.X86_64_ARCH]

    @staticmethod
    def _resolve_collector_for_node(node: Node, collector_name: str):
        node_arch = normalize_cpu_architecture(getattr(node, "cpu_architecture", ""))
        allowed_architectures = NatsService._allowed_architectures(node_arch)
        collectors = list(
            Collector.objects.filter(
                name=collector_name,
                node_operating_system=node.operating_system,
                cpu_architecture__in=allowed_architectures,
            ).order_by("cpu_architecture", "id")
        )
        return NatsService._resolve_collector_from_candidates(node, collectors)

    def _ensure_parent_configs_for_child_configs(self, configs: list):  # noqa: C901
        if not configs:
            return

        required_pairs = {(config["node_id"], config["collector_name"]) for config in configs}
        node_ids = [node_id for node_id, _ in required_pairs]
        collector_names = [collector_name for _, collector_name in required_pairs]
        existing_rows = NatsService._existing_parent_config_rows(node_ids, collector_names, required_pairs)
        node_map = {}
        if existing_rows:
            node_map = {node.id: node for node in Node.objects.filter(id__in=node_ids).select_related("cloud_region")}
            mismatched_names_by_node = {}
            for row in existing_rows:
                node = node_map.get(row["nodes__id"])
                node_arch = getattr(node, "cpu_architecture", "") if node else ""
                if not row["collector_id"] or not Sidecar.collector_architecture_matches_node(row["collector__cpu_architecture"], node_arch):
                    mismatched_names_by_node.setdefault(row["nodes__id"], set()).add(row["collector__name"])
            for node_id, names in mismatched_names_by_node.items():
                node = node_map.get(node_id)
                if not node:
                    continue
                rebind_result = Sidecar.rebind_default_parent_configs(node, collector_names=names)
                if rebind_result["failed"]:
                    failure = rebind_result["failed"][0]
                    raise BaseAppException(
                        Sidecar.architecture_mismatch_error(
                            failure["node_id"],
                            failure["collector_name"],
                            failure["node_cpu_architecture"],
                            failure["parent_collector_cpu_architecture"],
                        )
                    )
            existing_rows = NatsService._existing_parent_config_rows(node_ids, collector_names, required_pairs)

        existing_pairs = set()
        existing_any_pairs = set()
        for row in existing_rows:
            pair = (row["nodes__id"], row["collector__name"])
            existing_any_pairs.add(pair)
            node = node_map.get(row["nodes__id"])
            node_arch = getattr(node, "cpu_architecture", "") if node else ""
            if row["collector_id"] and Sidecar.collector_architecture_matches_node(row["collector__cpu_architecture"], node_arch):
                existing_pairs.add(pair)
        missing_pairs = required_pairs - existing_pairs - existing_any_pairs
        if not missing_pairs:
            return

        if not node_map:
            node_map = {node.id: node for node in Node.objects.filter(id__in=node_ids).select_related("cloud_region")}
        collectors_by_name_and_os = {}
        for collector in Collector.objects.filter(
            name__in={collector_name for _, collector_name in missing_pairs},
            node_operating_system__in={node.operating_system for node in node_map.values()},
            cpu_architecture__in={"", NodeConstants.X86_64_ARCH, NodeConstants.ARM64_ARCH},
        ).order_by("cpu_architecture", "id"):
            collectors_by_name_and_os.setdefault((collector.name, collector.node_operating_system), []).append(collector)

        resolved_pairs = []
        for node_id, collector_name in sorted(missing_pairs):
            node = node_map.get(node_id)
            if not node:
                raise BaseAppException(f"节点 {node_id} 不存在，无法为采集器 {collector_name} 创建父配置")

            collector = self._resolve_collector_from_candidates(
                node,
                collectors_by_name_and_os.get((collector_name, node.operating_system), []),
            )
            if not collector:
                raise BaseAppException(
                    "节点 %s 的采集器 %s 不存在（%s/%s）"
                    % (
                        node_id,
                        collector_name,
                        node.operating_system,
                        normalize_cpu_architecture(getattr(node, "cpu_architecture", "")) or NodeConstants.X86_64_ARCH,
                    )
                )

            if not collector.controller_default_run:
                raise BaseAppException(f"节点 {node_id} 的采集器 {collector_name} 未启用默认父配置创建(controller_default_run=False)")

            if not collector.default_config:
                raise BaseAppException(f"节点 {node_id} 的采集器 {collector_name} 缺少 default_config，无法创建父配置")

            resolved_pairs.append((node, collector))

        variables_by_region = RegionService.get_cloud_regions_envconfig({node.cloud_region_id for node, _ in resolved_pairs})

        pending_configs = []
        expected_by_name = {}
        for node, collector in resolved_pairs:
            try:
                variables = variables_by_region[node.cloud_region_id]
                default_sidecar_mode = variables.get("SIDECAR_INPUT_MODE", "nats")
                config_template = collector.default_config.get(default_sidecar_mode)
                if not config_template:
                    raise BaseAppException(f"节点 {node.id} 的采集器 {collector.name} 父配置自动创建失败，请检查 default_config、SIDECAR_INPUT_MODE 和云区域环境变量")

                if node.node_type == ControllerConstants.NODE_TYPE_CONTAINER:
                    add_config = collector.default_config.get("add_config", "")
                    if add_config:
                        config_template = config_template + "\n" + add_config

                rendered_config = build_sandboxed_env().from_string(config_template).render(variables)
                config_name = f"{collector.name}-{node.id}"
                pending_config = CollectorConfiguration(
                    id=uuid.uuid4().hex,
                    name=config_name,
                    collector=collector,
                    config_template=rendered_config,
                    is_pre=True,
                    cloud_region=node.cloud_region,
                )
                expected_by_name[config_name] = (node.id, collector.id, pending_config.id)
                pending_configs.append(pending_config)
            except BaseAppException:
                raise
            except Exception as error:
                raise BaseAppException(f"节点 {node.id} 自动创建 {collector.name} 父配置失败: {error}") from error

        configs_to_create = pending_configs
        try:
            if connection.features.supports_ignore_conflicts:
                CollectorConfiguration.objects.bulk_create(
                    configs_to_create,
                    batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE,
                    ignore_conflicts=True,
                )
            else:
                for _ in range(3):
                    try:
                        with transaction.atomic():
                            CollectorConfiguration.objects.bulk_create(
                                configs_to_create,
                                batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE,
                            )
                        break
                    except IntegrityError:
                        existing_names = set(
                            CollectorConfiguration.objects.select_for_update()
                            .filter(name__in=[config.name for config in configs_to_create])
                            .values_list("name", flat=True)
                        )
                        configs_to_create = [config for config in configs_to_create if config.name not in existing_names]
                        if not configs_to_create:
                            break
                else:
                    raise BaseAppException("批量创建采集器父配置发生重复冲突，重试后仍未收敛")
        except Exception as error:
            if isinstance(error, BaseAppException):
                raise
            raise BaseAppException(f"批量创建采集器父配置失败: {error}") from error
        created_configs = {
            item["name"]: item
            for item in CollectorConfiguration.objects.select_for_update().filter(name__in=expected_by_name).values("id", "name", "collector_id")
        }
        conflicting_config_ids = {
            created_configs[config_name]["id"]
            for config_name, (_, _, pending_config_id) in expected_by_name.items()
            if config_name in created_configs and created_configs[config_name]["id"] != pending_config_id
        }
        existing_associations = set(
            NodeCollectorConfiguration.objects.select_for_update()
            .filter(collector_config_id__in=conflicting_config_ids)
            .values_list("node_id", "collector_config_id")
        )
        node_config_associations = []
        for config_name, (node_id, collector_id, pending_config_id) in expected_by_name.items():
            created_config = created_configs.get(config_name)
            if not created_config or created_config["collector_id"] != collector_id:
                raise BaseAppException(f"节点 {node_id} 的采集器父配置名称 {config_name} 已被其他配置占用")
            if created_config["id"] != pending_config_id:
                if (node_id, created_config["id"]) not in existing_associations:
                    raise BaseAppException(f"节点 {node_id} 的采集器父配置名称 {config_name} 已被其他配置占用")
                continue
            node_config_associations.append(NodeCollectorConfiguration(node_id=node_id, collector_config_id=created_config["id"]))

        associations_to_create = node_config_associations
        try:
            if connection.features.supports_ignore_conflicts:
                NodeCollectorConfiguration.objects.bulk_create(
                    associations_to_create,
                    batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE,
                    ignore_conflicts=True,
                )
            else:
                for _ in range(3):
                    try:
                        with transaction.atomic():
                            NodeCollectorConfiguration.objects.bulk_create(
                                associations_to_create,
                                batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE,
                            )
                        break
                    except IntegrityError:
                        existing_associations = set(
                            NodeCollectorConfiguration.objects.select_for_update()
                            .filter(
                                node_id__in=[association.node_id for association in associations_to_create],
                                collector_config_id__in=[association.collector_config_id for association in associations_to_create],
                            )
                            .values_list("node_id", "collector_config_id")
                        )
                        associations_to_create = [
                            association
                            for association in associations_to_create
                            if (association.node_id, association.collector_config_id) not in existing_associations
                        ]
                        if not associations_to_create:
                            break
                else:
                    raise BaseAppException("批量关联采集器父配置发生重复冲突，重试后仍未收敛")
        except Exception as error:
            if isinstance(error, BaseAppException):
                raise
            raise BaseAppException(f"批量关联采集器父配置失败: {error}") from error

        created_pairs = set(
            NodeCollectorConfiguration.objects.select_for_update()
            .filter(
                node_id__in=node_ids,
                collector_config__collector__name__in=collector_names,
            )
            .values_list("node_id", "collector_config__collector__name")
        )
        if missing_pairs - created_pairs:
            raise BaseAppException("批量创建采集器父配置失败，请检查 default_config、SIDECAR_INPUT_MODE 和云区域环境变量")

        invalidate_bulk_config_node_etags([{"node_id": node_id} for node_id, _ in missing_pairs])

    @staticmethod
    def _resolve_collector_from_candidates(node: Node, collectors: list[Collector]):
        node_arch = normalize_cpu_architecture(getattr(node, "cpu_architecture", ""))
        if node_arch == NodeConstants.ARM64_ARCH:
            return next(
                (item for item in collectors if normalize_cpu_architecture(item.cpu_architecture) == NodeConstants.ARM64_ARCH),
                None,
            )

        x86_match = next(
            (item for item in collectors if normalize_cpu_architecture(item.cpu_architecture) == NodeConstants.X86_64_ARCH),
            None,
        )
        legacy_x86_match = next((item for item in collectors if item.cpu_architecture == ""), None)
        return x86_match or legacy_x86_match

    @staticmethod
    def _existing_parent_config_rows(node_ids, collector_names, required_pairs):
        canonical_names = [f"{collector_name}-{node_id}" for node_id, collector_name in required_pairs]
        rows = list(
            CollectorConfiguration.objects.filter(nodes__id__in=node_ids)
            .filter(Q(collector__name__in=collector_names) | Q(name__in=canonical_names))
            .values("id", "name", "nodes__id", "collector_id", "collector__name", "collector__cpu_architecture")
            .distinct()
        )
        for row in rows:
            row["collector__name"] = Sidecar.default_parent_collector_name(
                row.get("name"),
                row.get("nodes__id"),
                row.get("collector__name") or "",
            )
        return rows

    @staticmethod
    def _resolve_child_parent_config_id(base_configs: list[dict], node_id: str, collector_name: str, node_arch: str) -> str:
        exact_matches = []
        x86_matches = []
        legacy_x86_matches = []

        normalized_node_arch = normalize_cpu_architecture(node_arch)

        for item in base_configs:
            if item["nodes__id"] != node_id or item["collector__name"] != collector_name:
                continue
            if not item.get("collector_id"):
                continue

            collector_arch = normalize_cpu_architecture(item.get("collector__cpu_architecture"))
            if normalized_node_arch == NodeConstants.ARM64_ARCH:
                if collector_arch == NodeConstants.ARM64_ARCH:
                    exact_matches.append(item["id"])
                continue

            if collector_arch == NodeConstants.X86_64_ARCH:
                x86_matches.append(item["id"])
            elif item.get("collector__cpu_architecture", "") == "":
                legacy_x86_matches.append(item["id"])

        mismatched_parent_archs = []
        for item in base_configs:
            if item["nodes__id"] != node_id or item["collector__name"] != collector_name:
                continue
            if item["id"] in exact_matches or item["id"] in x86_matches or item["id"] in legacy_x86_matches:
                continue
            mismatched_parent_archs.append(item.get("collector__cpu_architecture") or ("none" if not item.get("collector_id") else "legacy"))

        if len(exact_matches) > 1:
            raise BaseAppException(
                f"Ambiguous collector configuration for node {node_id} and collector {collector_name}: multiple exact architecture matches"
            )
        if exact_matches:
            return exact_matches[0]

        if normalized_node_arch != NodeConstants.ARM64_ARCH:
            if len(x86_matches) > 1:
                raise BaseAppException(
                    f"Ambiguous collector configuration for node {node_id} and collector {collector_name}: multiple x86_64 matches"
                )
            if x86_matches:
                return x86_matches[0]

            if len(legacy_x86_matches) > 1:
                raise BaseAppException(
                    f"Ambiguous collector configuration for node {node_id} and collector {collector_name}: multiple legacy x86-compatible matches"
                )
            if legacy_x86_matches:
                return legacy_x86_matches[0]

        raise BaseAppException(
            Sidecar.architecture_mismatch_error(
                node_id,
                collector_name,
                normalized_node_arch,
                ",".join(mismatched_parent_archs) if mismatched_parent_archs else "none",
            )
        )

    @staticmethod
    def _encrypt_password_fields(env_config: dict) -> dict:
        """加密包含password的环境变量字段"""
        if not env_config or not isinstance(env_config, dict):
            return env_config

        encrypted_config = {}
        aes_obj = AESCryptor()

        for key, value in env_config.items():
            if EnvVariableConstants.SENSITIVE_FIELD_KEYWORD in key.lower() and value:
                # 对包含password的key进行加密
                encrypted_config[key] = aes_obj.encode(str(value))
            else:
                encrypted_config[key] = value

        return encrypted_config

    @staticmethod
    def _password_layers(aes_obj, value) -> list:
        """拆开密码密文。明文返回空列表；一层密文返回 [明文]；套了两层返回 [外层明文, 内层明文]。"""
        if value in (None, ""):
            return []
        outer = aes_obj.try_decode(str(value))
        if outer is None:
            return []
        inner = aes_obj.try_decode(outer)
        if inner is None:
            return [outer]
        return [outer, inner]

    @staticmethod
    def _merge_and_encrypt_env_config(old_env_config: dict, new_env_config: dict) -> dict:
        """
        合并并加密环境变量。
        密码没改（原密文，或同一明文的另一份密文）保持原值。
        已经套了两层的，收成一层。只有新明文才加密。

        :param old_env_config: 数据库中的原配置（已加密）
        :param new_env_config: 前端传来的新配置（可能包含明文或未修改的加密值）
        :return: 合并后的配置（密码字段已加密）
        """
        if not new_env_config or not isinstance(new_env_config, dict):
            return new_env_config or {}

        old_env_config = old_env_config or {}
        merged_config = {}
        aes_obj = AESCryptor()

        for key, value in new_env_config.items():
            if EnvVariableConstants.SENSITIVE_FIELD_KEYWORD not in key.lower() or not value:
                merged_config[key] = value
                continue

            old_value = old_env_config.get(key)
            new_layers = NatsService._password_layers(aes_obj, value)
            old_layers = NatsService._password_layers(aes_obj, old_value) if old_value else []
            new_plain = new_layers[-1] if new_layers else None
            old_plain = old_layers[-1] if old_layers else None
            same_secret = new_plain is not None and old_plain is not None and new_plain == old_plain

            if old_value and (value == old_value or same_secret):
                if len(old_layers) > 1:
                    merged_config[key] = aes_obj.encode(old_plain)
                else:
                    merged_config[key] = old_value
                continue

            if not old_value and new_layers:
                merged_config[key] = value if len(new_layers) == 1 else aes_obj.encode(new_plain)
                continue

            merged_config[key] = aes_obj.encode(str(value))

        return merged_config

    @transaction.atomic
    def batch_create_configs_and_child_configs(self, configs: list, child_configs: list):
        """
        批量创建配置及其子配置（带事务保护）
        :param configs: 配置列表
        :param child_configs: 子配置列表
        """
        self._batch_create_configs_internal(configs)
        self._batch_create_child_configs_internal(child_configs)

    def _batch_create_configs_internal(self, configs: list):
        """
        批量创建配置（内部方法，不带事务装饰器，由调用方控制事务）
        :param configs: 配置列表，每个配置包含以下字段：
            - id: 配置ID
            - name: 配置名称
            - content: 配置内容
            - node_id: 节点ID
            - collector_name: 采集器名称
            - env_config: 环境变量配置（可选）
        """

        cloud_regions = Node.objects.filter(id__in=[i["node_id"] for i in configs]).values(
            "id",
            "cloud_region_id",
            "operating_system",
            "cpu_architecture",
        )
        cloud_region_map = {
            i["id"]: (
                i["cloud_region_id"],
                i["operating_system"],
                normalize_cpu_architecture(i.get("cpu_architecture")),
            )
            for i in cloud_regions
        }

        collectors = Collector.objects.filter(name__in=[i["collector_name"] for i in configs]).values(
            "name",
            "node_operating_system",
            "cpu_architecture",
            "id",
        )
        collector_map = {(i["name"], i["node_operating_system"], normalize_cpu_architecture(i.get("cpu_architecture"))): i["id"] for i in collectors}

        conf_objs, node_config_assos = [], []
        for config in configs:
            cloud_region_id, operating_system, cpu_architecture = cloud_region_map[config["node_id"]]
            normalized_arch = normalize_cpu_architecture(cpu_architecture)
            if normalized_arch == NodeConstants.ARM64_ARCH:
                candidate_keys = [(config["collector_name"], operating_system, NodeConstants.ARM64_ARCH)]
            elif normalized_arch == NodeConstants.X86_64_ARCH:
                candidate_keys = [
                    (config["collector_name"], operating_system, NodeConstants.X86_64_ARCH),
                    (config["collector_name"], operating_system, ""),
                ]
            else:
                candidate_keys = [
                    (config["collector_name"], operating_system, NodeConstants.X86_64_ARCH),
                    (config["collector_name"], operating_system, ""),
                ]

            collector_id = next((collector_map.get(key) for key in candidate_keys if collector_map.get(key)), None)
            if not collector_id:
                raise BaseAppException(
                    f"Collector {config['collector_name']} not found for {operating_system}/{cpu_architecture or NodeConstants.X86_64_ARCH}"
                )

            # 加密包含password的环境变量
            encrypted_env_config = self._encrypt_password_fields(config.get("env_config", {}))

            conf_objs.append(
                CollectorConfiguration(
                    id=config["id"],
                    name=config["name"],
                    config_template=config["content"],
                    collector_id=collector_id,
                    cloud_region_id=cloud_region_id,
                    env_config=encrypted_env_config,
                )
            )
            node_config_assos.append(NodeCollectorConfiguration(node_id=config["node_id"], collector_config_id=config["id"]))

        if conf_objs:
            CollectorConfiguration.objects.bulk_create(conf_objs, batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE)
        if node_config_assos:
            NodeCollectorConfiguration.objects.bulk_create(
                node_config_assos,
                batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE,
                ignore_conflicts=True,
            )

        invalidate_bulk_config_node_etags(configs)

    @transaction.atomic
    def batch_create_configs(self, configs: list):
        """
        批量创建配置（公共接口，带事务保护）
        :param configs: 配置列表
        """
        self._batch_create_configs_internal(configs)

    def _batch_create_child_configs_internal(self, configs: list):
        """
        批量创建子配置（内部方法，不带事务装饰器，由调用方控制事务）
        :param configs: 配置列表，每个配置包含以下字段：
            - id: 子配置ID
            - collect_type: 采集类型
            - type: 配置类型
            - content: 配置内容
            - node_id: 节点ID
            - collector_name: 采集器名称
            - env_config: 环境变量配置（可选）
            - sort_order: 排序（可选）
        """

        self._ensure_parent_configs_for_child_configs(configs)

        required_pairs = {(config["node_id"], config["collector_name"]) for config in configs}
        base_configs = NatsService._existing_parent_config_rows(
            [config["node_id"] for config in configs],
            [config["collector_name"] for config in configs],
            required_pairs,
        )

        node_arch_map = {
            item["id"]: normalize_cpu_architecture(item.get("cpu_architecture"))
            for item in Node.objects.filter(id__in=[config["node_id"] for config in configs]).values("id", "cpu_architecture")
        }

        node_objs = []
        for config in configs:
            node_arch = node_arch_map.get(config["node_id"], "")
            collector_config_id = self._resolve_child_parent_config_id(
                base_configs=base_configs,
                node_id=config["node_id"],
                collector_name=config["collector_name"],
                node_arch=node_arch,
            )

            # 加密包含password的环境变量
            encrypted_env_config = self._encrypt_password_fields(config.get("env_config", {}))

            node_objs.append(
                ChildConfig(
                    id=config["id"],
                    collect_type=config["collect_type"],
                    config_type=config["type"],
                    content=config["content"],
                    collector_config_id=collector_config_id,
                    env_config=encrypted_env_config,
                    sort_order=config.get("sort_order", 0),
                    config_section=config.get("config_section", ""),
                )
            )

        if node_objs:
            try:
                ChildConfig.objects.bulk_create(node_objs, batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE)
            except IntegrityError as e:
                sample_ids = [config.id for config in node_objs[:3]]
                raise BaseAppException(f"批量创建子配置失败，可能存在重复子配置ID或无效父配置关联: count={len(node_objs)}, sample_ids={sample_ids}, error={e}") from e
            except Exception as e:
                sample_ids = [config.id for config in node_objs[:3]]
                raise BaseAppException(f"批量创建子配置失败: count={len(node_objs)}, sample_ids={sample_ids}, error={e}") from e

        invalidate_bulk_child_config_etags([{"collector_config_id": config.collector_config_id} for config in node_objs])

    @transaction.atomic
    def batch_create_child_configs(self, configs: list):
        """
        批量创建子配置（公共接口，带事务保护）
        :param configs: 配置列表
        """
        self._batch_create_child_configs_internal(configs)

    def get_child_configs_by_ids(self, ids: list):
        """根据子配置ID列表获取子配置对象"""
        child_configs = ChildConfig.objects.filter(id__in=ids).select_related("collector_config__collector")
        return [
            {
                "id": config.id,
                "collect_type": config.collect_type,
                "config_type": config.config_type,
                "content": config.content,
                "env_config": config.env_config,
                "collector_config_id": config.collector_config_id,
                "collector_name": config.collector_config.collector.name if config.collector_config.collector_id else "",
            }
            for config in child_configs
        ]

    def get_child_config_nodes_by_ids(self, ids: list, organization_ids: list):
        """批量解析子配置绑定的采集节点，并限定在调用方已授权的组织范围。"""
        if not isinstance(ids, (list, tuple, set)) or not isinstance(organization_ids, (list, tuple, set)):
            return []
        normalized_ids = sorted({str(config_id) for config_id in ids if config_id not in (None, "")})
        if not normalized_ids or not organization_ids:
            return []
        try:
            normalized_organization_ids = _normalize_organization_ids(organization_ids)
        except BaseAppException:
            return []

        cutoff = dj_timezone.now() - timedelta(seconds=ACTIVE_WINDOW_SECONDS)
        rows = (
            ChildConfig.objects.filter(
                id__in=normalized_ids,
                collector_config__nodes__nodeorganization__organization__in=normalized_organization_ids,
            )
            .values(
                "id",
                node_id=F("collector_config__nodes__id"),
                node_name=F("collector_config__nodes__name"),
                node_updated_at=F("collector_config__nodes__updated_at"),
            )
            .order_by("id", "node_name", "node_id")
            .distinct()
        )
        nodes_by_config = defaultdict(list)
        for row in rows:
            updated_at = row["node_updated_at"]
            nodes_by_config[row["id"]].append(
                {
                    "id": row["node_id"],
                    "name": row["node_name"],
                    "active": updated_at is not None and updated_at > cutoff,
                }
            )
        return [{"id": config_id, "nodes": nodes_by_config[config_id]} for config_id in sorted(nodes_by_config)]

    @staticmethod
    def _node_in_organization_scope(node_id, organization_ids):
        """目标节点必须落在调用方给出的组织范围内，否则拒绝。"""
        if not isinstance(organization_ids, (list, tuple, set, frozenset)):
            raise BaseAppException("采集节点不在组织范围内")
        normalized_organization_ids = _normalize_organization_ids(organization_ids)
        node_key = str(node_id or "").strip()
        if not node_key:
            raise BaseAppException("采集节点不在组织范围内")
        node = (
            Node.objects.filter(
                id=node_key,
                nodeorganization__organization__in=normalized_organization_ids,
            )
            .select_related("cloud_region")
            .distinct()
            .first()
        )
        if node is None:
            raise BaseAppException("采集节点不在组织范围内")
        return node

    def delete_owned_child_configs(self, config_ids):
        """删除调用方拥有的子配置；父配置没有剩余子配置时一并删除。"""
        from apps.node_mgmt.services.node_collection_exit import NodeCollectionExitService

        NodeCollectionExitService.delete_owned_configs(config_ids)

    def move_child_configs_to_node(self, config_ids, node_id, owner_config_ids, organization_ids):
        """把子配置挂到组织范围内的目标节点。"""
        from apps.node_mgmt.services.node_collection_exit import NodeCollectionExitService

        target = self._node_in_organization_scope(node_id, organization_ids)
        NodeCollectionExitService.move_configs_to_node(config_ids, target, owner_config_ids)

    def get_configs_by_ids(self, ids: list):
        """根据配置ID列表获取配置对象"""
        configs = CollectorConfiguration.objects.filter(id__in=ids)

        return [
            {
                "id": config.id,
                "name": config.name,
                "config_template": config.config_template,
                "env_config": config.env_config,
            }
            for config in configs
        ]

    def get_config_updated_at_by_ids(self, ids: list):
        """只返回配置 id 与更新时间，供日志接收状态读取发布时间。"""
        from apps.node_mgmt.services.collect_status_facts import get_config_updated_at_by_ids

        return get_config_updated_at_by_ids(ids)

    def get_collector_process_fact(self, node_id, collector_name):
        """返回节点上指定采集器的展示状态和心跳是否过期。"""
        from apps.node_mgmt.services.collect_status_facts import get_collector_process_fact

        return get_collector_process_fact(node_id, collector_name)

    def get_collector_process_facts(self, pairs: list):
        """按节点一次返回本页采集器的展示状态，不返回配置正文。"""
        from apps.node_mgmt.services.collect_status_facts import get_collector_process_facts

        return get_collector_process_facts(pairs)

    def update_child_config_content(self, id, content, env_config=None, replace_env=False):
        """更新子配置内容"""

        if not content and not env_config and not replace_env:
            raise BaseAppException("Content or env_config must be provided for update.")

        child_config = ChildConfig.objects.filter(id=id).first()
        if not child_config:
            raise BaseAppException("Child config not found.")

        if content:
            child_config.content = content

        if env_config or replace_env:
            merged_env_config = self._merge_and_encrypt_env_config(child_config.env_config, env_config or {})
            child_config.env_config = merged_env_config

        child_config.save()

    @transaction.atomic
    def compare_and_swap_child_config_content(self, id, expected_content, content):
        """锁内比较并更新子配置，冲突时返回 False 且不覆盖当前内容。"""
        if not content:
            raise BaseAppException("Content must be provided for compare-and-swap update.")
        child_config = ChildConfig.objects.select_for_update().filter(id=id).first()
        if not child_config:
            raise BaseAppException("Child config not found.")
        if child_config.content != expected_content:
            return False
        child_config.content = content
        child_config.save(update_fields=["content", "updated_at"])
        return True

    def update_config_content(self, id, content, env_config=None, replace_env=False):
        """更新配置内容"""

        if not content and not env_config and not replace_env:
            raise BaseAppException("Content or env_config must be provided for update.")

        config = CollectorConfiguration.objects.filter(id=id).first()
        if not config:
            raise BaseAppException("Configuration not found.")

        if content:
            config.config_template = content

        if env_config or replace_env:
            merged_env_config = self._merge_and_encrypt_env_config(config.env_config, env_config or {})
            config.env_config = merged_env_config

        config.save()

    def delete_child_configs(self, ids):
        """删除子配置"""
        ChildConfig.objects.filter(id__in=ids).delete()

    def delete_configs(self, ids):
        """删除配置"""
        CollectorConfiguration.objects.filter(id__in=ids).delete()


@nats_client.register
def cloudregion_tls_env_by_node_id(node_id):
    """根据节点ID获取对应的边车环境变量配置"""
    # 先查询节点获取云区域ID
    node = Node.objects.filter(id=node_id).first()
    if not node:
        return {
            "NATS_PROTOCOL": "nats",
            "NATS_TLS_CA_FILE": "",
            "NATS_TLS_CA_WIN_FILE": "",
        }

    # 查询该云区域下的所有环境变量
    objs = SidecarEnv.objects.filter(
        key__in=["NATS_PROTOCOL", "NATS_TLS_CA_FILE", "NATS_TLS_CA_WIN_FILE"],
        cloud_region_id=node.cloud_region_id,
    )

    # 返回环境变量字典，默认值
    result = {
        "NATS_PROTOCOL": "nats",
        "NATS_TLS_CA_FILE": "",
        "NATS_TLS_CA_WIN_FILE": "",
    }

    # 用查询到的值覆盖默认值
    for obj in objs:
        result[obj.key] = obj.value

    return result


@nats_client.register
def cloud_region_list():
    """获取云区域列表"""
    objs = CloudRegion.objects.all()
    return [{"id": obj.id, "name": obj.name, "zone_name": obj.routing_name} for obj in objs]


@nats_client.register
def get_cloud_region_envconfig(cloud_region_id: str):
    """
    获取云区域的所有环境变量配置
    :param cloud_region_id: 云区域 ID
    :return: 环境变量字典
    """
    objs = SidecarEnv.objects.filter(cloud_region_id=cloud_region_id)
    variables = {}
    aes_obj = AESCryptor()

    for obj in objs:
        if obj.type == "secret":
            # 如果是密文，解密后使用
            try:
                value = aes_obj.decode(obj.value)
                variables[obj.key] = value
            except Exception as e:
                # 解密失败，记录警告日志并使用原值
                logger.warning(
                    "Failed to decrypt secret env variable %s: error_type=%s",
                    obj.key,
                    type(e).__name__,
                )
                variables[obj.key] = obj.value
        else:
            # 如果是普通变量，直接使用
            variables[obj.key] = obj.value

    return variables


@nats_client.register
def get_cloud_region_public_config(cloud_region_id: str):
    """只返回允许跨业务模块读取的非敏感云区域配置。"""
    return RegionService.get_cloud_region_envconfig(
        cloud_region_id,
        keys=PUBLIC_CLOUD_REGION_CONFIG_KEYS,
    )


@nats_client.register
def get_cloud_region_proxy_address(cloud_region_id: str, organization_ids: list = None):
    """
    获取云区域代理地址
    优先从 CloudRegion.proxy_address 读取，若为空则回退到环境变量 PROXY_ADDRESS
    :param cloud_region_id: 云区域 ID
    :param organization_ids: 组织 ID 列表，非空时校验云区域归属
    :return: 代理地址
    """
    if organization_ids:
        has_access = NodeOrganization.objects.filter(
            node__cloud_region_id=cloud_region_id,
            organization__in=organization_ids,
        ).exists()
        if not has_access:
            return ""

    proxy_address = CloudRegion.objects.filter(id=cloud_region_id).values_list("proxy_address", flat=True).first() or ""
    if proxy_address:
        return proxy_address

    env_var = SidecarEnv.objects.filter(
        cloud_region_id=cloud_region_id,
        key=EnvVariableConstants.PROXY_ADDRESS_KEY,
    ).first()
    if not env_var:
        return ""

    if env_var.type == EnvVariableConstants.TYPE_SECRET and env_var.value:
        aes_obj = AESCryptor()
        try:
            return aes_obj.decode(env_var.value)
        except Exception as e:
            logger.warning(
                "Failed to decrypt proxy env variable %s: error_type=%s",
                env_var.key,
                type(e).__name__,
            )

    return env_var.value or ""


@nats_client.register
def node_list(query_data: dict):
    """获取节点列表"""
    organization_ids = query_data.get("organization_ids")
    cloud_region_id = query_data.get("cloud_region_id")
    name = query_data.get("name")
    ip = query_data.get("ip")
    os = query_data.get("os")
    page = query_data.get("page", 1)
    page_size = query_data.get("page_size", 10)
    is_active = query_data.get("is_active")
    is_manual = query_data.get("is_manual")
    is_container = query_data.get("is_container")
    permission_data = query_data.get("permission_data", {})
    skip_permission = query_data.get("skip_permission", False)
    keyword = query_data.get("keyword")
    sink_child_config = query_data.get("sink_child_config")
    if skip_permission:
        declared_callsite = query_data.get("legacy_callsite")
        if not isinstance(declared_callsite, str) or declared_callsite not in LEGACY_NODE_LIST_CALLSITES:
            declared_callsite = "unknown"
        _observe_legacy_node_list_callsite(declared_callsite)
    return NodeService.get_node_list(
        organization_ids,
        cloud_region_id,
        name,
        ip,
        os,
        page,
        page_size,
        is_active,
        is_manual,
        is_container,
        permission_data,
        skip_permission,
        keyword=keyword,
        sink_child_config=sink_child_config,
    )


@nats_client.register
def get_nodes_by_ips(query_data: dict):
    """按 IP 集合查询 Job 执行所需的最小节点信息。"""
    if not isinstance(query_data, dict):
        raise BaseAppException("query_data 必须是对象")
    if any(key in query_data for key in ("organization_ids", "permission_data", "skip_permission")):
        raise BaseAppException("不允许通过消息参数覆盖节点查询权限")
    _validate_node_info_query_shape(query_data)
    organization_ids = _collect_task_organization_ids(query_data.get("collect_task_id"))
    return NodeService.get_nodes_by_ips(
        query_data.get("ips"),
        organization_ids=organization_ids,
        cloud_region_id=query_data.get("cloud_region_id"),
    )


def get_authorized_execution_targets_by_ids(node_ids: list, permission_data: dict = None):
    """同进程自动化集成接口；不注册为可远程伪造身份的 NATS handler。"""
    return NodeService.get_authorized_execution_targets_by_ids(node_ids, permission_data or {})


def get_authorized_execution_targets_by_ips(ips: list, permission_data: dict = None):
    """同进程自动化集成接口；按当前操作者权限精确匹配 IP。"""
    return NodeService.get_authorized_execution_targets_by_ips(ips, permission_data or {})


def _validate_node_info_query_shape(query_data):
    allowed_keys = {
        "ips",
        "collect_task_id",
        "cloud_region_id",
    }
    if set(query_data) - allowed_keys:
        raise BaseAppException("节点查询包含未知参数")
    ips = query_data.get("ips")
    if not isinstance(ips, list):
        raise BaseAppException("ips 必须是 IP 列表")
    if not ips or len(ips) > NodeService.NODE_LIST_PAGE_SIZE_MAX:
        raise BaseAppException(f"单次必须查询 1 到 {NodeService.NODE_LIST_PAGE_SIZE_MAX} 个 IP")
    if any(not isinstance(ip, str) or not ip.strip() or len(ip) > 64 for ip in ips):
        raise BaseAppException("ips 只能包含有界非空 IP 字符串")


def _collect_task_organization_ids(collect_task_id):
    """从服务端可信任务记录解析组织范围，不信任 RPC 消息体中的组织字段。"""
    if type(collect_task_id) not in (int, str):
        raise BaseAppException("collect_task_id 参数非法")
    try:
        task_id = int(str(collect_task_id).strip())
    except (TypeError, ValueError) as error:
        raise BaseAppException("collect_task_id 参数非法") from error
    if task_id <= 0:
        raise BaseAppException("collect_task_id 参数非法")

    from apps.cmdb.models import CollectModels
    from apps.cmdb.models.scan_model import ScanExecution

    task = CollectModels.objects.filter(id=task_id, driver_type="job").only("team").first()
    team = task.team if task is not None else None
    if team is None:
        execution = ScanExecution.objects.select_related("task").filter(id=task_id).only("id", "task__team").first()
        if execution is None:
            raise BaseAppException("Job 采集任务不存在")
        team = execution.task.team
    if not team:
        raise BaseAppException("Job 采集任务缺少组织范围")
    organization_ids = list(_normalize_organization_ids(team))
    if not organization_ids:
        raise BaseAppException("Job 采集任务缺少组织范围")
    return organization_ids


@nats_client.register
def get_nodes_with_child_config(node_ids: list, collector: str, collect_type: str):
    """查询关联了指定采集器子配置的节点。"""
    return NodeService.get_nodes_with_child_config(node_ids, collector, collect_type)


@nats_client.register
def get_child_config_assignments(node_ids: list, collector: str, collect_type: str):
    """查询节点上指定采集器子配置的分配。"""
    return NodeService.get_child_config_assignments(node_ids, collector, collect_type)


@nats_client.register
def get_node_names_by_ids(node_ids: list):
    """按节点ID批量获取节点名称。"""
    return NodeService.get_node_names_by_ids(node_ids)


@nats_client.register
def get_nodes_by_ids(node_ids: list):
    """按节点ID批量获取节点元数据。"""
    return NodeService.get_nodes_by_ids(node_ids)


@nats_client.register
def collector_list(query_data: dict):
    return []


@nats_client.register
def get_collector_pack_status(collector_names: list):
    """按采集器名称返回是否存在、是否已导入探针包。"""
    from apps.node_mgmt.services.collector_pack_status import get_collector_pack_status as query_pack_status

    return query_pack_status(collector_names)


@nats_client.register
def import_collectors(collectors: list):
    """导入采集器"""
    # logger.info(f"import_collectors: {collectors}")
    return import_collector(collectors)


@nats_client.register
def batch_create_configs_and_child_configs(configs: list, child_configs: list):
    """批量创建配置和子配置（原子性操作）"""
    NatsService().batch_create_configs_and_child_configs(configs, child_configs)


@nats_client.register
def batch_add_node_child_config(configs: list):
    """批量添加子配置"""
    # logger.info(f"batch_add_node_child_config: {configs}")
    NatsService().batch_create_child_configs(configs)


@nats_client.register
def batch_add_node_config(configs: list):
    """批量添加配置"""
    # logger.info(f"batch_add_node_config: {configs}")
    NatsService().batch_create_configs(configs)


@nats_client.register
def get_child_configs_by_ids(ids: list):
    """根据ID获取子配置"""
    return NatsService().get_child_configs_by_ids(ids)


@nats_client.register
def run_telegraf_child_configs_once(data: dict):
    """受控执行已保存的 CMDB Telegraf 子配置，不接受任意命令或配置正文。"""
    from apps.node_mgmt.services.telegraf_oneshot import TelegrafOneShotService

    required_keys = {
        "request_id",
        "config_ids",
        "expected_node_id",
        "organization_ids",
        "authorization",
    }
    if not isinstance(data, dict) or set(data) != required_keys:
        return {"request_id": "", "status": "failed", "channels": {}, "error_type": "InvalidRequest"}
    request_id = data["request_id"]
    config_ids = data["config_ids"]
    expected_node_id = data["expected_node_id"]
    authorization = data["authorization"]
    if (
        not isinstance(request_id, str)
        or not 1 <= len(request_id) <= 128
        or not isinstance(config_ids, list)
        or not 1 <= len(config_ids) <= TelegrafOneShotService.MAX_CONFIGS
        or any(not isinstance(config_id, str) for config_id in config_ids)
        or not isinstance(expected_node_id, str)
        or not 1 <= len(expected_node_id) <= 100
        or not isinstance(authorization, str)
        or not 1 <= len(authorization) <= 2048
    ):
        return {"request_id": "", "status": "failed", "channels": {}, "error_type": "InvalidRequest"}
    try:
        organization_ids = sorted(_normalize_organization_ids(data["organization_ids"]))
    except BaseAppException:
        return {"request_id": request_id, "status": "failed", "channels": {}, "error_type": "InvalidRequest"}
    if not TelegrafOneShotService.verify_authorization(
        authorization,
        request_id=request_id,
        config_ids=config_ids,
        expected_node_id=expected_node_id,
        organization_ids=organization_ids,
    ):
        return {"request_id": request_id, "status": "failed", "channels": {}, "error_type": "AuthorizationFailed"}
    return TelegrafOneShotService.run_telegraf_child_configs_once(
        request_id=request_id,
        config_ids=config_ids,
        expected_node_id=expected_node_id,
        organization_ids=organization_ids,
    )


@nats_client.register
def get_child_config_nodes_by_ids(ids: list, organization_ids: list):
    """按子配置 ID 批量获取授权组织范围内的采集节点。"""
    return NatsService().get_child_config_nodes_by_ids(ids, organization_ids)


@nats_client.register
def delete_owned_child_configs(config_ids: list):
    """删除调用方拥有的子配置；父配置没有剩余子配置时一并删除。"""
    NatsService().delete_owned_child_configs(config_ids)


@nats_client.register
def move_child_configs_to_node(config_ids: list, node_id: str, owner_config_ids: list, organization_ids: list):
    """把子配置挂到组织范围内的目标节点；目标不在范围内则拒绝。"""
    NatsService().move_child_configs_to_node(config_ids, node_id, owner_config_ids, organization_ids)


@nats_client.register
def get_configs_by_ids(ids: list):
    """根据ID获取配置"""
    return NatsService().get_configs_by_ids(ids)


@nats_client.register
def get_config_updated_at_by_ids(ids: list):
    """按配置 ID 返回更新时间，不返回配置正文或环境变量。"""
    return NatsService().get_config_updated_at_by_ids(ids)


@nats_client.register
def get_collector_process_fact(node_id, collector_name):
    """返回节点上指定采集器的展示状态，以及心跳是否超出在线窗口。"""
    return NatsService().get_collector_process_fact(node_id, collector_name)


@nats_client.register
def get_collector_process_facts(pairs: list):
    """按节点一次返回本页采集器的展示状态，不返回配置正文。"""
    return NatsService().get_collector_process_facts(pairs)


@nats_client.register
def get_authorized_nodes_by_ids(node_ids: list, permission_data: dict = None):
    """根据节点ID列表获取当前调用方有权限的节点"""
    return NodeService.get_authorized_nodes_by_ids(node_ids, permission_data)


@nats_client.register
def update_child_config_content(data: dict):
    """更新实例子配置"""
    id = data.get("id")
    content = data.get("content")
    env_config = data.get("env_config")
    replace_env = bool(data.get("replace_env"))
    if replace_env:
        NatsService().update_child_config_content(id, content, env_config, replace_env=True)
    else:
        NatsService().update_child_config_content(id, content, env_config)


def compare_and_swap_child_config_content(data: dict):
    """同进程运维命令专用：仅当内容仍等于读取快照时更新实例子配置。"""
    return NatsService().compare_and_swap_child_config_content(
        data.get("id"),
        data.get("expected_content"),
        data.get("content"),
    )


@nats_client.register
def update_config_content(data: dict):
    """更新配置内容"""
    id = data.get("id")
    content = data.get("content")
    env_config = data.get("env_config")
    replace_env = bool(data.get("replace_env"))
    if replace_env:
        NatsService().update_config_content(id, content, env_config, replace_env=True)
    else:
        NatsService().update_config_content(id, content, env_config)


@nats_client.register
def delete_child_configs(ids: list):
    """删除实例子配置"""
    NatsService().delete_child_configs(ids)


@nats_client.register
def delete_configs(ids: list):
    """删除实例子配置"""
    NatsService().delete_configs(ids)


CONTROLLER_INSTALL_FORBIDDEN_KEYS = frozenset(
    {
        "created_by",
        "domain",
        "organization_ids",
        "permission_data",
        "skip_permission",
        "user",
        "user_info",
        "username",
    }
)


def _install_collector_by_nats(data: dict):
    task_id = InstallerService.install_collector(data["collector_package"], data["nodes"])
    install_collector_task.delay(task_id)
    return {"task_id": task_id}


def _authorized_controller_install_orgs(organization_ids):
    if not isinstance(organization_ids, (list, tuple, set)):
        raise BaseAppException("organization_ids 必须是组织 ID 列表")
    return _normalize_organization_ids(organization_ids)


def _validate_controller_install_scope(nodes, authorized_orgs):
    requested_orgs = []
    node_ids = []
    for node in nodes:
        requested_orgs.extend(node.get("organizations") or [])
        node_id = node.get("node_id")
        if node_id:
            node_ids.append(str(node_id))

    try:
        requested = _normalize_organization_ids(requested_orgs)
    except BaseAppException as error:
        raise BaseAppException("目标组织不在授权范围内") from error
    if not requested.issubset(authorized_orgs):
        raise BaseAppException("目标组织不在授权范围内")

    if not node_ids:
        return

    existing_nodes = list(Node.objects.filter(id__in=node_ids).prefetch_related("nodeorganization_set"))
    for node in existing_nodes:
        node_orgs = {relation.organization for relation in node.nodeorganization_set.all()}
        if not (node_orgs & authorized_orgs):
            raise BaseAppException("无权在指定节点上安装控制器")


def _install_controller_by_nats(data: dict, organization_ids):
    if not isinstance(data, dict):
        raise BaseAppException("data 必须是对象")
    if any(key in data for key in CONTROLLER_INSTALL_FORBIDDEN_KEYS):
        raise BaseAppException("不允许通过消息参数覆盖安装身份或组织范围")

    authorized_orgs = _authorized_controller_install_orgs(organization_ids)
    serializer = ControllerInstallRequestSerializer(data=data)
    try:
        serializer.is_valid(raise_exception=True)
    except DRFValidationError as error:
        raise BaseAppException("控制器远程安装参数不合法") from error

    payload = serializer.validated_data
    _validate_controller_install_scope(payload["nodes"], authorized_orgs)
    organization_id = next(iter(authorized_orgs)) if len(authorized_orgs) == 1 else None
    task_id = InstallerService.install_controller(
        payload["cloud_region_id"],
        payload["work_node"],
        payload["package_id"],
        payload["nodes"],
        payload["cpu_architecture"],
        organization_id=organization_id,
    )
    install_controller_task.delay(task_id)
    logger.info("event=nats_install_controller_accepted task_id=%s", task_id)
    return {"task_id": task_id}


@nats_client.register
def install_collector(data: dict):
    """安装采集器"""
    return _install_collector_by_nats(data)


@nats_client.register
def install_managed_component(data: dict):
    """安装托管组件（当前复用采集器安装流程）"""
    return _install_collector_by_nats(data)


@nats_client.register
def install_controller(data: dict, organization_ids: list):
    """远程安装控制器。不含卸载、重试、手动安装或任务查询。"""
    return _install_controller_by_nats(data, organization_ids)


@nats_client.register
def node_ingest_from_source(params):
    """跨模块推送写入节点：只关联，永不新建。

    params 为 IngestEnvelope 扩展字段。NATS 方法名带 node_ 前缀，
    避免与 CMDB/Monitor ingest_from_source 冲突。
    """
    from apps.node_mgmt.services.module_ingest import NodeModuleIngestService

    return NodeModuleIngestService.ingest(dict(params or {}))


def _user_info_permission_data(user_info):
    user_info = user_info or {}
    user = user_info.get("user")
    username = user if isinstance(user, str) else getattr(user, "username", None)
    domain = user_info.get("domain") or getattr(user, "domain", None)
    if not isinstance(username, str) or not username.strip() or not isinstance(domain, str) or not domain.strip():
        return None
    return {
        "username": username,
        "domain": domain,
        "current_team": user_info.get("team"),
        "include_children": user_info.get("include_children", False),
        "is_superuser": user_info.get("is_superuser", False),
    }


def _authorized_node_queryset(user_info):
    permission_data = _user_info_permission_data(user_info)
    if not permission_data or permission_data.get("current_team") in (None, ""):
        return Node.objects.none()
    permission, scope = NodeService._build_scoped_permission(permission_data)
    if scope is None:
        return Node.objects.none()
    return (
        permission_filter(
            Node,
            permission,
            team_key="nodeorganization__organization__in",
            id_key="id__in",
        )
        .filter(nodeorganization__organization__in=scope.data_team_ids)
        .distinct()
    )


def _node_is_online(status):
    return isinstance(status, dict) and status.get("status") == 0


@nats_client.register
def get_node_usage_statistics(user_info=None, **kwargs):
    node_qs = _authorized_node_queryset(user_info)
    node_total = node_qs.count()
    online_count = sum(1 for status in node_qs.values_list("status", flat=True) if _node_is_online(status))
    cloud_region_total = node_qs.values("cloud_region_id").distinct().count()
    return {
        "result": True,
        "data": {
            "node_total": node_total,
            "collector_total": Collector.objects.count(),
            "cloud_region_total": cloud_region_total,
            "online_count": online_count,
            "online_rate": round(online_count / node_total * 100, 1) if node_total else 0,
        },
        "message": "",
    }


@nats_client.register
def get_cloud_region_node_top(user_info=None, limit=10, **kwargs):
    try:
        limit = int(limit or 10)
    except (TypeError, ValueError):
        limit = 10
    if limit <= 0:
        limit = 10
    if limit > 100:
        limit = 100
    node_qs = _authorized_node_queryset(user_info)
    rows = (
        node_qs.order_by()
        .values("cloud_region_id", "cloud_region__name")
        .annotate(count=Count("id"))
        .order_by("-count", "cloud_region__name")[:limit]
    )
    data = [
        {
            "cloud_region_id": item["cloud_region_id"],
            "cloud_region_name": item["cloud_region__name"],
            "count": item["count"],
        }
        for item in rows
    ]
    return {"result": True, "data": data, "message": ""}
