import json
import os
import re
import uuid
from urllib.parse import urlsplit

import requests
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.logger import node_logger as logger
from apps.core.logger import safe_exception_info
from apps.core.utils.crypto.aes_crypto import AESCryptor
from apps.core.utils.webhook_tls import get_webhook_tls_verify
from apps.node_mgmt.constants.cloudregion_service import CloudRegionServiceConstants
from apps.node_mgmt.constants.controller import ControllerConstants
from apps.node_mgmt.constants.database import CloudRegionConstants, EnvVariableConstants
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.models import SidecarEnv
from apps.node_mgmt.models.cloud_region import CloudRegion, CloudRegionService
from apps.node_mgmt.services.sidecar_cache import build_sidecar_env_cache_key, invalidate_sidecar_env_cache
from apps.node_mgmt.utils.proxy_address import normalize_proxy_address
from apps.node_mgmt.utils.token_auth import generate_node_token
from config.components.nats import NATS_NAMESPACE

PROXY_PACKAGE_VERSION = 2
PROXY_LEAF_ENV_KEYS = (
    "PROXY_NATS_LEAF_URL",
    "PROXY_NATS_LEAF_USERNAME",
    "PROXY_NATS_LEAF_PASSWORD",
    "PROXY_NATS_SOURCE_DOMAIN",
)
WEBHOOK_ERROR_MESSAGE_RE = re.compile(r"^[A-Za-z0-9_ .:-]{1,120}$")
INCOMPATIBLE_PROXY_PACKAGE_MESSAGE = "webhookd 出包协议版本不兼容，请核对中心配置与 webhookd 版本"


class RegionService:
    @staticmethod
    def _get_cloud_region_or_raise(cloud_region_id: int) -> CloudRegion:
        cloud_region = CloudRegion.objects.filter(id=cloud_region_id).first()
        if not cloud_region:
            raise BaseAppException("Cloud region not found")
        return cloud_region

    @staticmethod
    def ensure_user_managed_region(cloud_region: CloudRegion) -> None:
        if cloud_region.is_default:
            raise BaseAppException("默认云区域由平台统一维护，不支持此操作")

    @staticmethod
    def get_region_service_instance_id(cloud_region_name: str, service_name: str) -> str:
        """返回云区域级服务的实例 ID。

        云区域环境通过 webhookd proxy 部署时，会将 ``ZONE_NAME`` 注入到
        ``NATS_INSTANCE_ID``，因此 region 级 ``nats-executor`` 的实例 ID
        固定等于 ``cloud_region.zone_name``；``stargazer`` 则在此基础上追加
        ``_stargazer`` 后缀。

        注意：这与节点/采集器路径中使用 ``node.id`` 作为实例 ID 的语义不同，
        两者不能混用。
        """
        if service_name == CloudRegionServiceConstants.NATS_EXECUTOR_SERVICE_NAME:
            return cloud_region_name
        if service_name == CloudRegionServiceConstants.STARGAZER_SERVICE_NAME:
            return f"{cloud_region_name}_stargazer"
        raise BaseAppException(f"Unsupported cloud region service: {service_name}")

    @staticmethod
    def _decode_env_rows(env_rows, keys=None):
        variables = {}
        selected_keys = set(keys) if keys is not None else None
        aes_obj = AESCryptor()
        for env_row in env_rows:
            if selected_keys is not None and env_row["key"] not in selected_keys:
                continue

            if env_row["type"] == "secret":
                try:
                    variables[env_row["key"]] = aes_obj.decode(env_row["value"])
                except Exception as error:
                    logger.warning(
                        "Failed to decode cloud region secret env %s for cloud region cache read: %s",
                        env_row["key"],
                        error,
                    )
                    variables[env_row["key"]] = env_row["value"]
            else:
                variables[env_row["key"]] = env_row["value"]
        return variables

    @staticmethod
    def _get_cloud_region_env_rows(cloud_region_id):
        """获取云区域环境变量"""
        cache_key = build_sidecar_env_cache_key(cloud_region_id)
        cached_env_rows = cache.get(cache_key)
        if cached_env_rows is not None:
            return cached_env_rows

        env_rows = list(SidecarEnv.objects.filter(cloud_region_id=cloud_region_id).values("key", "value", "type"))
        cache.set(cache_key, env_rows, ControllerConstants.E_CACHE_TIMEOUT)
        return env_rows

    @staticmethod
    def get_cloud_region_envconfig(cloud_region_id, keys=None):
        return RegionService._decode_env_rows(RegionService._get_cloud_region_env_rows(cloud_region_id), keys=keys)

    @staticmethod
    def get_cloud_regions_envconfig(cloud_region_ids):
        region_ids = set(cloud_region_ids)
        env_rows_by_region = {}
        missing_region_ids = []
        for region_id in region_ids:
            cached_env_rows = cache.get(build_sidecar_env_cache_key(region_id))
            if cached_env_rows is None:
                missing_region_ids.append(region_id)
            else:
                env_rows_by_region[region_id] = cached_env_rows

        if missing_region_ids:
            for region_id in missing_region_ids:
                env_rows_by_region[region_id] = []
            for env_row in SidecarEnv.objects.filter(cloud_region_id__in=missing_region_ids).values("cloud_region_id", "key", "value", "type"):
                env_rows_by_region[env_row["cloud_region_id"]].append({key: env_row[key] for key in ("key", "value", "type")})
            for region_id in missing_region_ids:
                cache.set(
                    build_sidecar_env_cache_key(region_id),
                    env_rows_by_region[region_id],
                    ControllerConstants.E_CACHE_TIMEOUT,
                )

        return {region_id: RegionService._decode_env_rows(env_rows_by_region[region_id]) for region_id in region_ids}

    @staticmethod
    def _read_proxy_leaf_config():
        return {key: (os.getenv(key) or "").strip() for key in PROXY_LEAF_ENV_KEYS}

    @staticmethod
    def _stripped_text(value):
        return str(value or "").strip()

    @staticmethod
    def _parse_webhook_json(response):
        try:
            return response.json()
        except (TypeError, ValueError):
            pass

        text = getattr(response, "text", None)
        if not isinstance(text, str):
            return None
        first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
        if not first_line:
            return None
        try:
            parsed = json.loads(first_line)
        except (TypeError, ValueError):
            return None
        # 首行回退只用于识别 webhookd buffered 失败回执，避免整体非法的 200 正文被当成成功。
        if isinstance(parsed, dict) and parsed.get("status") == "error":
            return parsed
        return None

    @staticmethod
    def _log_deploy_script_failure(cloud_region_id, failed_stage, error_type, extra_template="", extra_args=()):
        template = "event=proxy_package_failed region=%s failed_stage=%s error_type=%s"
        args = (cloud_region_id, failed_stage, error_type)
        if extra_template:
            template = template + " " + extra_template
            args = args + extra_args
        logger.error(template, *args)

    @staticmethod
    def _collect_proxy_package_missing_fields(
        *,
        server_url,
        use_v2,
        leaf_config,
        installer_username,
        installer_password,
        nats_url,
        nats_username,
        nats_password,
        nats_monitor_username,
        nats_monitor_password,
    ):
        missing_vars = []
        if not server_url:
            missing_vars.append("NODE_SERVER_URL")
        if use_v2:
            missing_vars.extend(key for key, value in leaf_config.items() if not value)
            if not installer_username:
                missing_vars.append(NodeConstants.NATS_INSTALLER_USERNAME_KEY)
            if not installer_password:
                missing_vars.append(NodeConstants.NATS_INSTALLER_PASSWORD_KEY)
        elif not nats_url:
            missing_vars.append("NATS_SERVERS")
        if not nats_username:
            missing_vars.append("NATS_ADMIN_USERNAME")
        if not nats_password:
            missing_vars.append(NodeConstants.NATS_ADMIN_PASSWORD_KEY)
        if not nats_monitor_username:
            missing_vars.append("NATS_USERNAME")
        if not nats_monitor_password:
            missing_vars.append(NodeConstants.NATS_PASSWORD_KEY)
        return missing_vars

    @staticmethod
    def _validate_proxy_package_accounts(
        cloud_region_id,
        *,
        nats_username,
        nats_monitor_username,
        use_v2,
        leaf_config,
        hub_admin_username,
        proxy_ip,
    ):
        # nats.conf 按用户名渲染独立槽位，重名会让区域 NATS 因 duplicate user 无法启动。
        if nats_username == nats_monitor_username:
            RegionService._log_deploy_script_failure(cloud_region_id, "config", "NATSAccountConflict")
            raise BaseAppException("NATS_ADMIN_USERNAME 与 NATS_USERNAME 不能相同：请为管理员和节点采集配置两个独立的 NATS 账号")

        if use_v2 and leaf_config["PROXY_NATS_LEAF_USERNAME"] == hub_admin_username:
            RegionService._log_deploy_script_failure(cloud_region_id, "config", "LeafAccountConflict")
            raise BaseAppException("PROXY_NATS_LEAF_USERNAME must use a dedicated account")

        if not proxy_ip:
            RegionService._log_deploy_script_failure(cloud_region_id, "config", "MissingProxyAddress")
            raise BaseAppException("Cloud region proxy_address not configured")

    @staticmethod
    def _build_proxy_package_payload(
        *,
        cloud_region_id,
        cloud_region_name,
        server_url,
        use_v2,
        leaf_config,
        installer_username,
        installer_password,
        nats_url,
        nats_username,
        nats_password,
        api_token,
        redis_password,
        proxy_ip,
        nats_monitor_username,
        nats_monitor_password,
        apm_nats_username,
        apm_nats_password,
        traefik_web_port,
        node_id,
    ):
        webhook_params = {
            "node_id": node_id,
            "zone_id": str(cloud_region_id),
            "zone_name": cloud_region_name,
            "server_url": server_url,
        }
        if use_v2:
            webhook_params.update(
                {
                    "proxy_package_version": PROXY_PACKAGE_VERSION,
                    "nats_leaf_url": leaf_config["PROXY_NATS_LEAF_URL"],
                    "nats_leaf_username": leaf_config["PROXY_NATS_LEAF_USERNAME"],
                    "nats_leaf_password": leaf_config["PROXY_NATS_LEAF_PASSWORD"],
                    "nats_source_domain": leaf_config["PROXY_NATS_SOURCE_DOMAIN"],
                    "nats_bucket": NATS_NAMESPACE,
                    "nats_installer_username": installer_username,
                    "nats_installer_password": installer_password,
                }
            )
        else:
            webhook_params["nats_url"] = nats_url
        webhook_params.update(
            {
                "nats_username": nats_username,
                "nats_password": nats_password,
                "api_token": api_token,
                "redis_password": redis_password,
                "proxy_ip": proxy_ip,
                "nats_monitor_username": nats_monitor_username,
                "nats_monitor_password": nats_monitor_password,
                "apm_nats_username": apm_nats_username,
                "apm_nats_password": apm_nats_password,
                "traefik_web_port": traefik_web_port,
            }
        )
        return webhook_params

    @staticmethod
    def _prepare_proxy_package_request(data: dict):
        """解析并校验出包配置，组装 v1/v2 webhookd 载荷。配置失败时不调用 webhookd。"""
        try:
            cloud_region_id = int(data["cloud_region_id"])
        except (TypeError, ValueError):
            raise BaseAppException("Invalid cloud_region_id: must be an integer")

        cloud_region = RegionService._get_cloud_region_or_raise(cloud_region_id)
        RegionService.ensure_user_managed_region(cloud_region)

        env_vars = RegionService._get_env_vars_dict(cloud_region_id)
        proxy_ip = cloud_region.pending_proxy_address or cloud_region.proxy_address
        if cloud_region.pending_proxy_address:
            env_vars = RegionService._build_pending_proxy_env_vars(
                env_vars,
                current_proxy_address=cloud_region.proxy_address,
                pending_proxy_address=cloud_region.pending_proxy_address,
            )

        # webhookd is a platform-side dependency. Prefer the server runtime
        # address because cloud-region variables may contain a Docker-internal
        # hostname that is only valid for agents in that region.
        webhook_url = os.getenv("WEBHOOK_SERVER_URL") or env_vars.get("WEBHOOK_SERVER_URL")
        if not webhook_url:
            RegionService._log_deploy_script_failure(cloud_region_id, "config", "MissingWebhookURL")
            raise BaseAppException("Webhook configuration missing")

        # 自定义区域会把 NODE_SERVER_URL / NATS_SERVERS 改成代理地址，供区域内节点访问。
        # Traefik 与 NATS leaf 的上游必须仍指向平台中心，否则代理会反代/连回自己。
        hub_env_vars = RegionService._get_env_vars_dict(CloudRegionConstants.DEFAULT_CLOUD_REGION_ID)
        server_url = hub_env_vars.get("NODE_SERVER_URL") or os.getenv("DEFAULT_ZONE_VAR_NODE_SERVER_URL")
        leaf_config = RegionService._read_proxy_leaf_config()
        use_v2 = any(leaf_config.values())
        nats_url = hub_env_vars.get("NATS_SERVERS") or os.getenv("DEFAULT_ZONE_VAR_NATS_SERVERS")
        installer_username = RegionService._stripped_text(env_vars.get(NodeConstants.NATS_INSTALLER_USERNAME_KEY))
        installer_password = RegionService._stripped_text(env_vars.get(NodeConstants.NATS_INSTALLER_PASSWORD_KEY))
        # NATS_USERNAME/NATS_PASSWORD 是区域内节点采集上报账号（受限，发 metrics.>/vector），
        # 渲染进区域 NATS 的监控槽位；区域 NATS 的管理员槽位（nats-executor/stargazer/bootstrap
        # 使用）必须取 NATS_ADMIN_USERNAME/NATS_ADMIN_PASSWORD。
        nats_username = env_vars.get("NATS_ADMIN_USERNAME") or os.getenv("NATS_ADMIN_USERNAME") or os.getenv("DEFAULT_ZONE_VAR_NATS_ADMIN_USERNAME")
        nats_password = (
            env_vars.get(NodeConstants.NATS_ADMIN_PASSWORD_KEY)
            or os.getenv(NodeConstants.NATS_ADMIN_PASSWORD_KEY)
            or os.getenv("DEFAULT_ZONE_VAR_NATS_ADMIN_PASSWORD")
        )
        nats_monitor_username = env_vars.get("NATS_USERNAME")
        nats_monitor_password = env_vars.get(NodeConstants.NATS_PASSWORD_KEY)

        missing_vars = RegionService._collect_proxy_package_missing_fields(
            server_url=server_url,
            use_v2=use_v2,
            leaf_config=leaf_config,
            installer_username=installer_username,
            installer_password=installer_password,
            nats_url=nats_url,
            nats_username=nats_username,
            nats_password=nats_password,
            nats_monitor_username=nats_monitor_username,
            nats_monitor_password=nats_monitor_password,
        )
        if missing_vars:
            RegionService._log_deploy_script_failure(
                cloud_region_id,
                "config",
                "MissingConfiguration",
                extra_template="fields=%s",
                extra_args=(", ".join(missing_vars),),
            )
            raise BaseAppException("Cloud region environment configuration is incomplete: " + ", ".join(missing_vars))

        hub_admin_username = hub_env_vars.get("NATS_ADMIN_USERNAME") or os.getenv("DEFAULT_ZONE_VAR_NATS_ADMIN_USERNAME")
        RegionService._validate_proxy_package_accounts(
            cloud_region_id,
            nats_username=nats_username,
            nats_monitor_username=nats_monitor_username,
            use_v2=use_v2,
            leaf_config=leaf_config,
            hub_admin_username=hub_admin_username,
            proxy_ip=proxy_ip,
        )

        node_id = uuid.uuid4().hex
        api_token = generate_node_token(node_id, proxy_ip, "system")
        redis_password = uuid.uuid4().hex[:12]
        apm_nats_username = f"apm_region_{cloud_region_id}"
        apm_nats_password = uuid.uuid4().hex

        if use_v2 and installer_username in {
            nats_username,
            nats_monitor_username,
            apm_nats_username,
        }:
            RegionService._log_deploy_script_failure(cloud_region_id, "config", "InstallerAccountConflict")
            raise BaseAppException("NATS_INSTALLER_USERNAME conflicts with another Proxy NATS account")

        region_executor_instance_id = RegionService.get_region_service_instance_id(
            cloud_region.routing_name,
            CloudRegionServiceConstants.NATS_EXECUTOR_SERVICE_NAME,
        )
        webhook_params = RegionService._build_proxy_package_payload(
            cloud_region_id=cloud_region_id,
            cloud_region_name=cloud_region.routing_name,
            server_url=server_url,
            use_v2=use_v2,
            leaf_config=leaf_config,
            installer_username=installer_username,
            installer_password=installer_password,
            nats_url=nats_url,
            nats_username=nats_username,
            nats_password=nats_password,
            api_token=api_token,
            redis_password=redis_password,
            proxy_ip=proxy_ip,
            nats_monitor_username=nats_monitor_username,
            nats_monitor_password=nats_monitor_password,
            apm_nats_username=apm_nats_username,
            apm_nats_password=apm_nats_password,
            traefik_web_port=env_vars.get("TRAEFIK_WEB_PORT", "443"),
            node_id=node_id,
        )
        webhook_api_url = f"{webhook_url.rstrip('/')}/infra/proxy"
        return webhook_api_url, webhook_params, cloud_region_id, region_executor_instance_id, use_v2

    @staticmethod
    def _validate_proxy_package_receipt(cloud_region_id, response, webhook_response, use_v2):
        if isinstance(webhook_response, dict) and webhook_response.get("status") == "error":
            error_msg = webhook_response.get("message")
            RegionService._log_deploy_script_failure(cloud_region_id, "webhook_response", "WebhookError")
            if isinstance(error_msg, str) and WEBHOOK_ERROR_MESSAGE_RE.fullmatch(error_msg):
                raise BaseAppException(f"Webhook error: {error_msg}")
            raise BaseAppException("Failed to generate deploy script")

        if response.status_code != 200:
            RegionService._log_deploy_script_failure(
                cloud_region_id,
                "webhook_response",
                "UnexpectedHTTPStatus",
                extra_template="status=%s body_len=%s",
                extra_args=(response.status_code, len(response.text or "")),
            )
            raise BaseAppException("Failed to generate deploy script")

        if not isinstance(webhook_response, dict):
            RegionService._log_deploy_script_failure(cloud_region_id, "webhook_response", "InvalidWebhookResponse")
            raise BaseAppException("Invalid response from webhook API")

        expected_version = PROXY_PACKAGE_VERSION if use_v2 else None
        if webhook_response.get("proxy_package_version") != expected_version:
            RegionService._log_deploy_script_failure(cloud_region_id, "webhook_response", "IncompatiblePackageVersion")
            raise BaseAppException(INCOMPATIBLE_PROXY_PACKAGE_MESSAGE)

        deploy_script = webhook_response.get("install_script")
        if webhook_response.get("status") != "success" or not isinstance(deploy_script, str) or not deploy_script.strip():
            RegionService._log_deploy_script_failure(cloud_region_id, "webhook_response", "InvalidWebhookResponse")
            raise BaseAppException("Invalid response from webhook API")
        return deploy_script

    @staticmethod
    def _request_proxy_package(webhook_api_url, webhook_params, cloud_region_id, region_executor_instance_id, use_v2):
        """请求 webhookd 并按回执顺序校验，返回安装脚本。"""
        try:
            logger.info(
                "event=proxy_package_started region=%s executor_instance_id=%s",
                cloud_region_id,
                region_executor_instance_id,
            )
            response = requests.post(
                webhook_api_url,
                json=webhook_params,
                headers={"Content-Type": "application/json"},
                timeout=CloudRegionServiceConstants.WEBHOOK_REQUEST_TIMEOUT,
                verify=get_webhook_tls_verify(),
            )
            webhook_response = RegionService._parse_webhook_json(response)
            deploy_script = RegionService._validate_proxy_package_receipt(
                cloud_region_id,
                response,
                webhook_response,
                use_v2,
            )
            logger.info("event=proxy_package_generated region=%s", cloud_region_id)
            return deploy_script
        except requests.Timeout:
            RegionService._log_deploy_script_failure(cloud_region_id, "webhook_request", "Timeout")
            raise BaseAppException("Deploy script request timeout")
        except requests.RequestException as error:
            RegionService._log_deploy_script_failure(cloud_region_id, "webhook_request", type(error).__name__)
            raise BaseAppException("Failed to connect to webhook service")
        except BaseAppException:
            raise
        except Exception as error:
            logger.error(
                "event=proxy_package_failed region=%s failed_stage=webhook_response error_type=%s",
                cloud_region_id,
                type(error).__name__,
                exc_info=safe_exception_info(error),
            )
            raise BaseAppException("Failed to generate deploy script")

    @staticmethod
    def get_deploy_script(data: dict):
        """获取云区域代理服务部署脚本，调用 webhookd /infra/proxy 接口"""
        (
            webhook_api_url,
            webhook_params,
            cloud_region_id,
            region_executor_instance_id,
            use_v2,
        ) = RegionService._prepare_proxy_package_request(data)
        return RegionService._request_proxy_package(
            webhook_api_url,
            webhook_params,
            cloud_region_id,
            region_executor_instance_id,
            use_v2,
        )

    @staticmethod
    def _get_env_vars_dict(cloud_region_id: int) -> dict:
        """获取云区域环境变量并解密密文类型"""
        env_vars = {}
        aes_crypto = AESCryptor()
        for obj in SidecarEnv.objects.filter(cloud_region_id=cloud_region_id):
            if obj.type == "secret":
                env_vars[obj.key] = aes_crypto.decode(obj.value)
            else:
                env_vars[obj.key] = obj.value
        return env_vars

    @staticmethod
    def _build_pending_proxy_env_vars(
        env_vars: dict,
        current_proxy_address: str,
        pending_proxy_address: str,
    ) -> dict:
        """为待生效地址构造脚本变量，不修改数据库中的当前配置。"""
        resolved_current_address = current_proxy_address or RegionService._get_default_proxy_address()
        resolved_env_vars = dict(env_vars)
        if not resolved_current_address:
            return resolved_env_vars

        for key in NodeConstants.PROXY_ADDRESS_REPLACE_KEYS:
            value = resolved_env_vars.get(key)
            if value:
                if not RegionService._env_value_uses_address(
                    value,
                    resolved_current_address,
                ):
                    raise BaseAppException(f"代理相关环境变量与当前地址不一致: {key}")
                resolved_env_vars[key] = RegionService._replace_address(
                    value,
                    resolved_current_address,
                    pending_proxy_address,
                )
                if not RegionService._env_value_uses_address(
                    resolved_env_vars[key],
                    pending_proxy_address,
                ):
                    raise BaseAppException(f"代理相关环境变量无法切换到待生效地址: {key}")
        resolved_env_vars[EnvVariableConstants.PROXY_ADDRESS_KEY] = pending_proxy_address
        return resolved_env_vars

    @staticmethod
    def stage_proxy_address(cloud_region_id: int, proxy_address: str) -> CloudRegion:
        try:
            normalized_proxy_address = normalize_proxy_address(proxy_address)
        except ValueError as exc:
            raise BaseAppException(str(exc))

        cloud_region = RegionService._get_cloud_region_or_raise(cloud_region_id)
        RegionService.ensure_user_managed_region(cloud_region)
        try:
            current_proxy_address = normalize_proxy_address(
                cloud_region.proxy_address,
                allow_blank=True,
            )
        except ValueError:
            current_proxy_address = cloud_region.proxy_address
        if normalized_proxy_address == current_proxy_address:
            raise BaseAppException("新代理地址不能与当前生效地址相同")

        cloud_region.pending_proxy_address = normalized_proxy_address
        cloud_region.pending_proxy_address_created_at = timezone.now()
        cloud_region.save(
            update_fields=[
                "pending_proxy_address",
                "pending_proxy_address_created_at",
                "updated_at",
            ]
        )
        return cloud_region

    @staticmethod
    def cancel_pending_proxy_address(cloud_region_id: int) -> CloudRegion:
        cloud_region = RegionService._get_cloud_region_or_raise(cloud_region_id)
        RegionService.ensure_user_managed_region(cloud_region)
        cloud_region.pending_proxy_address = None
        cloud_region.pending_proxy_address_created_at = None
        cloud_region.save(
            update_fields=[
                "pending_proxy_address",
                "pending_proxy_address_created_at",
                "updated_at",
            ]
        )
        return cloud_region

    @staticmethod
    @transaction.atomic
    def activate_pending_proxy_address(
        cloud_region_id: int,
        *,
        confirmed: bool,
    ) -> CloudRegion:
        if not confirmed:
            raise BaseAppException("请确认已在新代理主机执行部署脚本")

        cloud_region = CloudRegion.objects.select_for_update().filter(id=cloud_region_id).first()
        if not cloud_region:
            raise BaseAppException("Cloud region not found")
        RegionService.ensure_user_managed_region(cloud_region)
        if not cloud_region.pending_proxy_address:
            raise BaseAppException("没有待生效的代理地址")

        services = list(cloud_region.cloudregionservice_set.all())
        expected_services = set(CloudRegionServiceConstants.SERVICES)
        services_by_name = {service.name: service for service in services if service.name in expected_services}
        if not expected_services.issubset(services_by_name):
            raise BaseAppException("新环境尚未通过全部组件健康检查")

        # 激活属于高风险切换，不能只信任定时任务留下的历史状态。
        from apps.node_mgmt.tasks.services.cloud_service_check_health import SERVICES_FUNC

        for service_name in CloudRegionServiceConstants.SERVICES:
            health_check = SERVICES_FUNC.get(service_name)
            if not health_check:
                raise BaseAppException(f"缺少 {service_name} 的实时健康检查能力")
            live_status, live_message = health_check(cloud_region)
            if live_status != CloudRegionServiceConstants.NORMAL:
                logger.warning(
                    "Cloud region %s live health check failed for %s: %s",
                    cloud_region.id,
                    service_name,
                    live_message,
                )
                raise BaseAppException("新环境尚未通过全部组件健康检查")
            service = services_by_name[service_name]
            service.deployed_status = CloudRegionServiceConstants.DEPLOYED
            service.status = live_status
            service.message = live_message

        CloudRegionService.objects.bulk_update(
            services_by_name.values(),
            ["deployed_status", "status", "message"],
        )

        old_proxy_address = cloud_region.proxy_address
        new_proxy_address = cloud_region.pending_proxy_address
        RegionService._ensure_proxy_env_uses_address(
            cloud_region.id,
            old_proxy_address,
        )
        RegionService.sync_proxy_related_env_vars(
            cloud_region_id=cloud_region.id,
            old_proxy_address=old_proxy_address,
            new_proxy_address=new_proxy_address,
        )
        RegionService._ensure_proxy_env_uses_address(
            cloud_region.id,
            new_proxy_address,
        )
        cloud_region.proxy_address = new_proxy_address
        cloud_region.pending_proxy_address = None
        cloud_region.pending_proxy_address_created_at = None
        cloud_region.save(
            update_fields=[
                "proxy_address",
                "pending_proxy_address",
                "pending_proxy_address_created_at",
                "updated_at",
            ]
        )
        return cloud_region

    @staticmethod
    def _extract_default_address(value):
        """从默认云区域的环境变量中提取 IP 地址或域名

        Args:
            value: 环境变量值，如 "https://10.10.41.149:443" 或 "10.10.41.149:4223"

        Returns:
            str: 提取的地址，如 "10.10.41.149"
        """
        # 匹配 IP 地址或域名（不包含端口）
        # 支持以下格式：
        # 1. https://10.10.41.149:443
        # 2. 10.10.41.149:4223
        # 3. https://api.example.com:443
        # 4. https://[2001:db8::1]:443 (IPv6)

        # 先尝试匹配 IPv6 格式 [xxx]
        ipv6_match = re.search(r"\[([^\]]+)\]", value)
        if ipv6_match:
            return f"[{ipv6_match.group(1)}]"

        # 匹配普通 IP 或域名
        match = re.search(r"(?:https?://)?([^:/]+)", value)
        if match:
            return match.group(1)
        return None

    @staticmethod
    def _replace_address(value, old_address, new_address):
        """在环境变量中替换地址

        Args:
            value: 原始值，如 "https://10.10.41.149:443"
            old_address: 旧地址，如 "10.10.41.149"
            new_address: 新地址，如 "local.host"

        Returns:
            str: 替换后的值，如 "https://local.host:443"
        """
        if not old_address or not new_address:
            return value
        old_core = old_address.strip("[]")
        new_core = new_address.strip("[]")
        new_token = f"[{new_core}]" if ":" in new_core else new_core
        old_bracketed = f"[{old_core}]"
        if old_bracketed in value:
            return value.replace(old_bracketed, new_token)
        return value.replace(old_address, new_token)

    @staticmethod
    def _env_value_uses_address(value: str, proxy_address: str) -> bool:
        expected_host = proxy_address.strip("[]").lower()
        for endpoint in re.split(r"[,;]", value):
            endpoint = endpoint.strip()
            if not endpoint:
                continue
            parsed = urlsplit(endpoint if "://" in endpoint else f"//{endpoint}")
            try:
                hostname = parsed.hostname
            except ValueError:
                hostname = None
            if hostname and hostname.strip("[]").lower() == expected_host:
                return True
        return False

    @staticmethod
    def _ensure_proxy_env_uses_address(
        cloud_region_id: int,
        proxy_address: str,
    ) -> None:
        values_by_key = dict(
            SidecarEnv.objects.filter(
                cloud_region_id=cloud_region_id,
                key__in=NodeConstants.PROXY_ADDRESS_REPLACE_KEYS,
            ).values_list("key", "value")
        )
        invalid_keys = [
            key
            for key in NodeConstants.PROXY_ADDRESS_REPLACE_KEYS
            if not values_by_key.get(key)
            or not RegionService._env_value_uses_address(
                values_by_key[key],
                proxy_address,
            )
        ]
        if invalid_keys:
            raise BaseAppException("代理相关环境变量与当前地址不一致: " + ", ".join(invalid_keys))

    @staticmethod
    def _sync_proxy_address_env_var(cloud_region_id: int, proxy_address: str) -> int:
        """同步云区域代理地址环境变量 PROXY_ADDRESS。"""
        normalized_proxy_address = proxy_address or ""
        env_var, created = SidecarEnv.objects.get_or_create(
            cloud_region_id=cloud_region_id,
            key=EnvVariableConstants.PROXY_ADDRESS_KEY,
            defaults={
                "value": normalized_proxy_address,
                "type": EnvVariableConstants.TYPE_NORMAL,
                "description": "云区域代理地址",
                "is_pre": False,
            },
        )

        if created:
            logger.info(f"Created PROXY_ADDRESS env var for cloud region {cloud_region_id}: {normalized_proxy_address}")
            return 1

        update_fields = []
        if env_var.value != normalized_proxy_address:
            env_var.value = normalized_proxy_address
            update_fields.append("value")
        if env_var.type != EnvVariableConstants.TYPE_NORMAL:
            env_var.type = EnvVariableConstants.TYPE_NORMAL
            update_fields.append("type")
        if env_var.is_pre:
            env_var.is_pre = False
            update_fields.append("is_pre")
        if not env_var.description:
            env_var.description = "云区域代理地址"
            update_fields.append("description")

        if update_fields:
            env_var.save(update_fields=update_fields)
            logger.info(f"Updated PROXY_ADDRESS env var for cloud region {cloud_region_id}: {normalized_proxy_address}")
            return 1

        return 0

    @staticmethod
    def _get_default_proxy_address() -> str | None:
        """从默认云区域环境变量中提取默认代理地址。"""
        default_env_var = SidecarEnv.objects.filter(
            cloud_region_id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID,
            key=NodeConstants.SERVER_URL_KEY,
            is_pre=True,
        ).first()

        if not default_env_var:
            logger.warning("Could not find NODE_SERVER_URL in default cloud region")
            return None

        default_address = RegionService._extract_default_address(default_env_var.value)
        if not default_address:
            logger.warning("Could not extract default address from NODE_SERVER_URL")
            return None

        return default_address

    @staticmethod
    def _sync_proxy_address_replace_env_vars(
        cloud_region_id: int,
        old_proxy_address: str,
        new_proxy_address: str,
        default_proxy_address: str | None = None,
    ) -> int:
        """同步需要基于代理地址做替换的环境变量。"""
        resolved_default_proxy_address = default_proxy_address or RegionService._get_default_proxy_address()
        if not resolved_default_proxy_address:
            return 0

        old_address = old_proxy_address or resolved_default_proxy_address
        new_address = new_proxy_address or resolved_default_proxy_address

        if old_address == new_address:
            logger.info(f"Proxy address not changed for cloud region {cloud_region_id}, skip replace env vars update")
            return 0

        env_vars_to_update = SidecarEnv.objects.filter(
            cloud_region_id=cloud_region_id,
            key__in=NodeConstants.PROXY_ADDRESS_REPLACE_KEYS,
        )

        if not env_vars_to_update.exists():
            logger.warning(f"No environment variables to update for cloud region {cloud_region_id}")
            return 0

        updated_count = 0
        for env_var in env_vars_to_update:
            old_value = env_var.value
            new_value = RegionService._replace_address(old_value, old_address, new_address)

            if old_value != new_value:
                env_var.value = new_value
                env_var.save(update_fields=["value"])
                updated_count += 1
                logger.info(f"Updated {env_var.key} for cloud region {cloud_region_id}: {old_value} -> {new_value}")

        return updated_count

    @staticmethod
    def sync_proxy_related_env_vars(
        cloud_region_id: int,
        old_proxy_address: str = "",
        new_proxy_address: str = "",
        default_proxy_address: str | None = None,
    ) -> int:
        """统一同步云区域代理地址相关环境变量。"""
        updated_count = RegionService._sync_proxy_address_env_var(cloud_region_id, new_proxy_address)
        updated_count += RegionService._sync_proxy_address_replace_env_vars(
            cloud_region_id=cloud_region_id,
            old_proxy_address=old_proxy_address,
            new_proxy_address=new_proxy_address,
            default_proxy_address=default_proxy_address,
        )
        if updated_count:
            transaction.on_commit(lambda region_id=cloud_region_id: invalidate_sidecar_env_cache([region_id]))
        logger.info(f"Synchronized {updated_count} proxy-related env vars for cloud region {cloud_region_id}")
        return updated_count

    @staticmethod
    def init_env_vars(cloud_region_id):
        """初始化云区域下的环境变量

        从默认云区域复制环境变量到新创建的云区域，并替换特殊环境变量中的地址

        Args:
            cloud_region_id: 新创建的云区域ID

        Returns:
            int: 复制的环境变量数量
        """
        try:
            # 验证云区域是否存在
            cloud_region = CloudRegion.objects.filter(id=cloud_region_id).first()
            if not cloud_region:
                logger.warning(f"Cloud region not found: {cloud_region_id}")
                return 0

            # 如果没有配置代理地址，记录警告但继续执行
            proxy_address = cloud_region.proxy_address
            if not proxy_address:
                logger.warning(f"No proxy address configured for cloud region {cloud_region_id}, using default values")

            # 获取默认云区域的所有预置环境变量
            default_env_vars = SidecarEnv.objects.filter(
                cloud_region_id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID,
                is_pre=True,  # 只复制预置变量作为模板
            )

            if not default_env_vars.exists():
                logger.warning("No environment variables found in default cloud region")
                return RegionService._sync_proxy_address_env_var(cloud_region_id, proxy_address)

            # 提取默认云区域的地址（从 NODE_SERVER_URL 中提取）
            default_address = None
            if proxy_address:
                for env_var in default_env_vars:
                    if env_var.key == NodeConstants.SERVER_URL_KEY:
                        default_address = RegionService._extract_default_address(env_var.value)
                        break

                if default_address:
                    logger.info(f"Extracted default address: {default_address}, will replace with: {proxy_address}")
                else:
                    logger.warning("Could not extract default address from NODE_SERVER_URL")

            # 批量创建环境变量
            new_env_vars = []
            for env_var in default_env_vars:
                new_value = env_var.value

                # 对特殊环境变量进行地址替换
                if proxy_address and default_address and env_var.key in NodeConstants.PROXY_ADDRESS_REPLACE_KEYS:
                    new_value = RegionService._replace_address(env_var.value, default_address, proxy_address)
                    logger.info(f"Replaced {env_var.key}: {env_var.value} -> {new_value}")

                new_env_vars.append(
                    SidecarEnv(
                        key=env_var.key,
                        value=new_value,
                        type=env_var.type,
                        description=env_var.description,
                        cloud_region_id=cloud_region_id,
                        is_pre=False,  # 新云区域的变量不是预置变量，可以修改
                    )
                )

            # 使用 bulk_create 批量创建，ignore_conflicts=True 避免重复创建
            created_count = len(SidecarEnv.objects.bulk_create(new_env_vars, ignore_conflicts=True))
            created_count += RegionService.sync_proxy_related_env_vars(
                cloud_region_id=cloud_region_id,
                old_proxy_address=proxy_address,
                new_proxy_address=proxy_address,
                default_proxy_address=default_address,
            )

            logger.info(f"Initialized {created_count} environment variables for cloud region {cloud_region_id}")
            return created_count

        except Exception:
            logger.exception(f"Failed to initialize environment variables for cloud region {cloud_region_id}")
            # 不抛出异常，避免影响云区域创建流程
            return 0

    @staticmethod
    def update_env_vars_on_proxy_change(cloud_region_id, old_proxy_address, new_proxy_address):
        """当云区域的 proxy_address 修改时，更新相关环境变量

        Args:
            cloud_region_id: 云区域ID
            old_proxy_address: 旧的代理地址
            new_proxy_address: 新的代理地址

        Returns:
            int: 更新的环境变量数量
        """
        try:
            return RegionService.sync_proxy_related_env_vars(
                cloud_region_id=cloud_region_id,
                old_proxy_address=old_proxy_address or "",
                new_proxy_address=new_proxy_address or "",
            )

        except Exception:
            logger.exception(f"Failed to update environment variables for cloud region {cloud_region_id}")
            # 不抛出异常，避免影响云区域更新流程
            return 0
