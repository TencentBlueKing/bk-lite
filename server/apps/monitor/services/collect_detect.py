import hashlib
import json
import time
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from rest_framework.exceptions import Throttled

from apps.monitor.models import CollectDetectTask, MonitorPlugin, MonitorPluginConfigTemplate
from apps.monitor.services.collect_detect_runtime import (
    build_telegraf_detect_execution,
    disable_real_outputs,
    env_name_is_sensitive,
    execution_result_timed_out,
    extract_referenced_env_names,
    is_valid_env_key,
    output_indicates_auth_failure,
    output_indicates_unreachable,
    region_secret_should_redact,
    render_telegraf_config_template,
    sanitize_execution_result,
    script_isolation_name_prefixes,
    stdout_has_influx_metrics,
    substitute_sidecar_node_variables,
    usable_env_text,
)
from apps.monitor.services.custom_script_plugin import (
    SCRIPT_DETECT_TIMEOUT_MARGIN,
    CustomScriptPluginService,
    assert_script_interval,
    default_script_timeout_seconds,
    normalize_script_run_as,
)
from apps.monitor.services.website_config import normalize_website_request_config
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.models import Node
from apps.node_mgmt.services.package import PackageService
from apps.rpc.exceptions import RpcTimeoutError
from apps.rpc.executor import EXECUTE_LOCAL_RPC_TIMEOUT_GRACE_SECONDS, Executor
from apps.rpc.node_mgmt import NodeMgmt

SENSITIVE_KEYS = {
    "password",
    "passwd",
    "token",
    "secret",
    "private_key",
    "private_key_content",
    "passphrase",
    "auth_password",
    "priv_password",
}

DEFAULT_TIMEOUT_SECONDS = 60
HTTP_DEFAULT_TIMEOUT_SECONDS = 120
MAX_TIMEOUT_SECONDS = 600
DEFAULT_DETECT_INTERVAL_SECONDS = 60
MAX_INFLIGHT_DETECTS_PER_NODE = 2
DEFAULT_TERMINAL_TTL_SECONDS = 30 * 24 * 60 * 60
DEFAULT_CLEANUP_BATCH_SIZE = 500
TERMINAL_STATUSES = ("success", "failed")
INFLIGHT_DETECT_STATUSES = ("pending", "running")
MISSING_STARGAZER_URL_MESSAGE = "当前云区域未配置 STARGAZER_URL，无法调试依赖 Stargazer 的采集插件。" "请在节点管理的云区域环境变量中配置后再试。"
REGION_ENV_UNAVAILABLE_MESSAGE = "无法读取当前云区域的环境变量，暂时不能调试依赖 Stargazer 的采集插件。请确认节点管理服务可用后重试。"
STARGAZER_UNREACHABLE_MESSAGE = "无法连接 Stargazer 服务，请检查云区域 STARGAZER_URL 配置与网络连通性。"
AUTH_REJECTED_MESSAGE = "探测请求被目标拒绝（鉴权失败），请检查账号、密码、AccessKey 或证书是否正确。"
EMPTY_METRICS_MESSAGE = "探测命令已执行，但未采集到有效指标。请检查认证信息、采集过滤条件，或确认目标当前存在可采集数据后重试。"
NODE_DETECT_BUSY_MESSAGE = "同一采集节点同时进行的探测已达上限（2 个），请等待当前探测完成后再试，避免打满节点和 Stargazer。"
LOCKED_REGION_ENV_KEY = "STARGAZER_URL"
NODE_DETECT_LOCK_ATTEMPTS = 4
NODE_DETECT_LOCK_RETRY_SECONDS = 0.05
NODE_DETECT_LOCK_TTL_SECONDS = 15


def probe_timeout_message(timeout) -> str:
    return f"采集探测超时（当前超时 {int(timeout)} 秒）。" "云 API / Stargazer 响应较慢时可适当加大探测超时（上限 600 秒），并避免对同一云账号并发过多探测。"


# 与正式下发 Controller.render_context 对齐；脚本 child 模板无 default 的变量缺了会渲出空 TOML。
SCRIPT_REQUIRED_RENDER_VARS = ("plugin_id", "instance_id", "instance_type", "config_id", "script", "interval")


def _lock_retry_sleep(seconds: float) -> None:
    time.sleep(seconds)


def _snapshot_timeout_seconds(task) -> int:
    snapshot = getattr(task, "request_snapshot", None)
    raw = snapshot.get("timeout") if isinstance(snapshot, dict) else None
    try:
        timeout = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT_SECONDS
    if timeout < 1:
        return DEFAULT_TIMEOUT_SECONDS
    return min(timeout, MAX_TIMEOUT_SECONDS)


def inflight_task_is_live(task, now=None) -> bool:
    """超时加 NATS 缓冲之后仍未结束的 pending/running 才占并发槽。"""
    moment = now or timezone.now()
    anchor = getattr(task, "started_at", None) or getattr(task, "created_at", None)
    if anchor is None:
        return True
    window = timedelta(seconds=_snapshot_timeout_seconds(task) + EXECUTE_LOCAL_RPC_TIMEOUT_GRACE_SECONDS)
    return moment < anchor + window


class _NodeDetectLock:
    """同一节点的探测创建临界区。锁争用或缓存不可用时退回无锁计数，不把抢锁当成已满。"""

    def __init__(self, node_id: str):
        self.node_id = str(node_id or "")
        self.key = f"monitor:collect-detect:node:{self.node_id}" if self.node_id else ""
        self.acquired = False

    def __enter__(self):
        if not self.key:
            return self
        for attempt in range(NODE_DETECT_LOCK_ATTEMPTS):
            try:
                acquired = bool(cache.add(self.key, "1", timeout=NODE_DETECT_LOCK_TTL_SECONDS))
            except Exception:
                self.acquired = False
                return self
            if acquired:
                self.acquired = True
                return self
            if attempt + 1 < NODE_DETECT_LOCK_ATTEMPTS:
                _lock_retry_sleep(NODE_DETECT_LOCK_RETRY_SECONDS)
        self.acquired = False
        return self

    def assert_capacity(self):
        if not self.node_id:
            return
        inflight = 0
        for task in CollectDetectTask.objects.filter(node_id=self.node_id, status__in=INFLIGHT_DETECT_STATUSES):
            if inflight_task_is_live(task):
                inflight += 1
        if inflight >= MAX_INFLIGHT_DETECTS_PER_NODE:
            raise Throttled(detail=NODE_DETECT_BUSY_MESSAGE)

    def __exit__(self, exc_type, exc, tb):
        if self.acquired:
            try:
                cache.delete(self.key)
            except Exception:
                pass
        return False


def _secret_values(variant, values):
    secrets = []
    for target in (variant or {}).get("_targets") or []:
        field = str(target.get("field") or "")
        lowered = field.lower()
        secret_field = bool(target.get("encrypted")) or any(
            token in lowered for token in ("password", "token", "community", "secret", "passphrase", "private_key")
        )
        if not secret_field:
            continue
        value = (values or {}).get(field)
        if value not in (None, ""):
            secrets.append(value)
    return secrets


class CollectDetectService:
    @classmethod
    def create_task(cls, payload: dict, user, organization: int):
        plugin = cls._get_supported_plugin(payload.get("monitor_plugin_id"))
        instance = payload.get("instance") or {}
        vault_plan = cls._vault_detect_plan(plugin, instance, user, organization)
        if vault_plan is not None:
            instance = vault_plan["public_instance"]
        elif plugin.collect_type == "web":
            instance = normalize_website_request_config(instance)
        instance = cls._inject_formal_config_vars(plugin, instance)
        cls._ensure_script_run_as(plugin, instance)
        if cls._is_script_plugin(plugin):
            interval_seconds = assert_script_interval(instance.get("interval"))
            instance.pop("timeout", None)
            timeout_seconds = default_script_timeout_seconds(interval_seconds)
            runtime_timeout = timeout_seconds + SCRIPT_DETECT_TIMEOUT_MARGIN
        else:
            runtime_timeout = cls._normalize_timeout(payload.get("timeout"), plugin)
        env = payload.get("env") or {}
        credential_id = ""
        if vault_plan is not None:
            env = cls._strip_vault_values(env, vault_plan["managed_names"], vault_plan["secrets"])
            credential_id = vault_plan["credential_id"]
            runtime_payload = {
                "instance": instance,
                "env": env,
                "timeout": runtime_timeout,
                "vault": vault_plan["vault"],
            }
        else:
            runtime_payload = {
                "instance": instance,
                "env": env,
                "timeout": runtime_timeout,
            }

        node_id = str(payload.get("node_id") or "")
        with _NodeDetectLock(node_id) as lock:
            lock.assert_capacity()
            task = CollectDetectTask.objects.create(
                status="pending",
                phase="validate",
                monitor_plugin_id=plugin.id,
                monitor_object_id=int(payload.get("monitor_object_id") or 0),
                collector=plugin.collector,
                collect_type=plugin.collect_type,
                node_id=node_id,
                instance_key=str(payload.get("instance_key") or instance.get("instance_id") or ""),
                request_fingerprint=cls._fingerprint(plugin.id, payload.get("node_id"), instance, credential_id=credential_id),
                created_by=getattr(user, "username", "") or "",
                organization=int(organization),
                request_snapshot={
                    "monitor_plugin_id": plugin.id,
                    "monitor_object_id": payload.get("monitor_object_id"),
                    "node_id": payload.get("node_id"),
                    "instance_key": payload.get("instance_key"),
                    "instance": cls._sanitize_mapping(instance),
                    "env": cls._sanitize_mapping(env),
                    "timeout": runtime_timeout,
                    **({"credential_id": credential_id} if credential_id else {}),
                },
            )
        from apps.monitor.tasks.collect_detect import run_collect_detect_task

        run_collect_detect_task.delay(task.id, runtime_payload)
        return task

    @classmethod
    def run_task(cls, task_id: int, runtime_payload: dict):
        task = CollectDetectTask.objects.get(id=task_id)
        task.status = "running"
        task.phase = "render_config"
        task.started_at = timezone.now()
        task.save(update_fields=["status", "phase", "started_at", "updated_at"])

        filled_values = []
        sensitive_values = []
        detect_timeout = DEFAULT_TIMEOUT_SECONDS
        try:
            plugin = cls._get_supported_plugin(task.monitor_plugin_id)
            detect_timeout = cls._normalize_timeout(runtime_payload.get("timeout"), plugin)
            instance = dict(runtime_payload.get("instance") or {})
            explicit_env = runtime_payload.get("env") or {}
            vault = runtime_payload.get("vault") if isinstance(runtime_payload.get("vault"), dict) else None
            if vault:
                try:
                    instance, filled_values = cls._fill_vault_detect_instance(plugin, instance, vault)
                except Exception as exc:
                    from apps.monitor.services.vault_credential.errors import VaultCredentialError

                    code = exc.code if isinstance(exc, VaultCredentialError) else "apply_failed"
                    task.status = "failed"
                    task.error_message = code
                    task.result = {"success": False, "stdout": "", "stderr": code, "exit_code": 1}
                    task.finished_at = timezone.now()
                    task.save(update_fields=["status", "result", "error_message", "finished_at", "updated_at"])
                    return task.result
            cls._extend_sensitive_values(sensitive_values, instance, filled_values, explicit_env, {}, {})
            if not instance.get("instance_id"):
                fallback_instance_id = task.instance_key or instance.get("instance_name") or instance.get("host")
                if fallback_instance_id:
                    instance["instance_id"] = str(fallback_instance_id)
            config_id = instance.get("config_id") or f"detect_{task.id}"
            node = Node.objects.filter(id=task.node_id).first()
            config_context = cls._inject_formal_config_vars(
                plugin,
                instance,
                config_id=config_id,
                node=node,
            )
            cls._ensure_required_render_vars(plugin, config_context)
            if cls._is_script_plugin(plugin):
                config_content = disable_real_outputs(CustomScriptPluginService.render_child_template(config_context))
            else:
                templates = cls._get_child_templates(plugin, cls._resolve_config_types(config_context, plugin))
                config_content = disable_real_outputs(
                    "\n\n".join(render_telegraf_config_template(template.content, config_context) for template in templates)
                )
            config_content = substitute_sidecar_node_variables(config_content, node)
            referenced_names = extract_referenced_env_names(config_content)
            uses_stargazer = LOCKED_REGION_ENV_KEY in referenced_names
            region_env, public_env, region_unavailable = cls._load_region_env(getattr(node, "cloud_region_id", None) if node else None)
            if uses_stargazer and (region_unavailable or not usable_env_text(region_env.get(LOCKED_REGION_ENV_KEY))):
                message = REGION_ENV_UNAVAILABLE_MESSAGE if region_unavailable else MISSING_STARGAZER_URL_MESSAGE
                code = "region_env_unavailable" if region_unavailable else "missing_stargazer_url"
                return cls._fail_detect(task, message, sensitive_values, code=code)
            env = cls._build_preflight_env(
                config_context,
                explicit_env,
                config_id,
                region_env=region_env,
                referenced_names=referenced_names,
            )
            cls._extend_sensitive_values(sensitive_values, instance, filled_values, env, region_env, public_env)
            operating_system, executable_path = cls._resolve_telegraf_runtime(task.node_id)
            config_file_name = f"bklite-telegraf-detect-{task.id}-{uuid.uuid4().hex}.toml"
            command, shell = build_telegraf_detect_execution(
                operating_system=operating_system,
                executable_path=executable_path,
                config_file_name=config_file_name,
                config_content=config_content,
            )

            task.phase = "execute_once"
            task.save(update_fields=["phase", "updated_at"])
            try:
                raw_result = Executor(task.node_id).execute_local(
                    command,
                    timeout=detect_timeout,
                    shell=shell,
                    env=env,
                )
            except Exception as exc:
                if cls._is_probe_timeout_exception(exc):
                    return cls._fail_detect(task, probe_timeout_message(detect_timeout), sensitive_values, code="timeout")
                raise
            result = sanitize_execution_result(raw_result, sensitive_values=sensitive_values)
            if plugin.collect_type == "web" and config_context.get("request_url"):
                result["request_url"] = config_context["request_url"]
            if cls._is_script_plugin(plugin):
                result["isolation_name_prefixes"] = script_isolation_name_prefixes(config_id)
            return cls._apply_execution_outcome(
                task,
                raw_result,
                result,
                timeout_seconds=detect_timeout,
                uses_stargazer=uses_stargazer,
            )
        except Exception as exc:
            if cls._is_probe_timeout_exception(exc):
                safe_message = probe_timeout_message(detect_timeout)
            else:
                safe_message = sanitize_execution_result(
                    {"success": False, "error": str(exc)},
                    sensitive_values=sensitive_values,
                )["stderr"]
            task.status = "failed"
            task.error_message = safe_message
            task.result = {"success": False, "stdout": "", "stderr": safe_message, "exit_code": 1}
            task.finished_at = timezone.now()
            task.save(update_fields=["status", "result", "error_message", "finished_at", "updated_at"])
            return task.result

    @staticmethod
    def _resolve_telegraf_runtime(node_id):
        node = Node.objects.filter(id=node_id).first()
        if not node:
            raise ValueError("采集节点不存在")
        if node.operating_system not in {NodeConstants.LINUX_OS, NodeConstants.WINDOWS_OS}:
            raise ValueError(f"不支持的节点操作系统: {node.operating_system}")

        collector = PackageService.resolve_collector_by_architecture(
            node.operating_system,
            "Telegraf",
            node.cpu_architecture,
        )
        if not collector:
            raise ValueError("未找到适用的 Telegraf 采集器")
        return node.operating_system, collector.executable_path

    @staticmethod
    def _get_supported_plugin(plugin_id):
        from apps.monitor.services.ui_template_locale import resolve_support_collect_detect

        plugin = MonitorPlugin.objects.filter(id=plugin_id).prefetch_related("monitor_object").first()
        if not plugin:
            raise ValueError("监控插件不存在")
        if not resolve_support_collect_detect(plugin, fallback=plugin.support_collect_detect):
            raise ValueError("当前插件不支持采集检测")
        if plugin.collector != "Telegraf" or plugin.template_type not in {"builtin", "script"}:
            raise ValueError("当前插件不支持采集检测")
        return plugin

    @staticmethod
    def _get_child_templates(plugin, config_types=None):
        config_types = [item for item in (config_types or []) if item]
        if config_types:
            templates = list(
                MonitorPluginConfigTemplate.objects.filter(
                    plugin=plugin,
                    config_type__in=config_types,
                    file_type="toml",
                ).order_by("id")
            )
            if templates:
                return templates

        template = (
            MonitorPluginConfigTemplate.objects.filter(
                plugin=plugin,
                config_type=plugin.collect_type,
                file_type="toml",
            )
            .order_by("id")
            .first()
        )
        if not template:
            template = (
                MonitorPluginConfigTemplate.objects.filter(
                    plugin=plugin,
                    file_type="toml",
                )
                .order_by("id")
                .first()
            )
        if not template:
            raise ValueError("未找到 Telegraf TOML 采集模板")
        return [template]

    @staticmethod
    def _resolve_config_types(instance, plugin):
        metric_type = instance.get("metric_type")
        if isinstance(metric_type, list):
            config_types = [item for item in metric_type if item]
        elif metric_type:
            config_types = [metric_type]
        else:
            config_types = [plugin.collect_type]
        if plugin.template_type == "script" or plugin.collect_type == "script":
            if "child" not in config_types:
                config_types = [*config_types, "child"]
        return config_types

    @staticmethod
    def _plugin_template_id(plugin):
        return plugin.template_id or plugin.id

    @classmethod
    def _inject_formal_config_vars(cls, plugin, instance, *, config_id=None, node=None):
        """探测渲染与正式采集共用 plugin_id / instance_type 等平台变量。"""
        context = dict(instance or {})
        if not context.get("instance_id"):
            fallback = context.get("instance_name") or context.get("host")
            if fallback:
                context["instance_id"] = str(fallback)
        if not str(context.get("instance_type") or "").strip():
            monitor_object = plugin.monitor_object.all().order_by("id").first()
            if monitor_object is not None:
                context["instance_type"] = monitor_object.name
        if config_id:
            context["config_id"] = config_id
        # 正式下发以平台值为准，覆盖实例里可能带来的空值或伪造 plugin_id。
        context["monitor_plugin_id"] = plugin.id
        context["plugin_id"] = cls._plugin_template_id(plugin)
        context["collector"] = plugin.collector
        context["collect_type"] = plugin.collect_type
        if node is not None:
            context["node_id"] = str(node.id)
            if not str(context.get("operating_system") or "").strip():
                context["operating_system"] = node.operating_system
        if not cls._is_script_plugin(plugin) and cls._interval_missing(context.get("interval")):
            context["interval"] = DEFAULT_DETECT_INTERVAL_SECONDS
        if plugin.template_type == "script" or plugin.collect_type == "script":
            if not str(context.get("script") or "").strip() and context.get("command") not in (None, ""):
                context["script"] = context["command"]
        return context

    @classmethod
    def _ensure_required_render_vars(cls, plugin, context):
        required = ("plugin_id",)
        if plugin.template_type == "script" or plugin.collect_type == "script":
            required = SCRIPT_REQUIRED_RENDER_VARS
        missing = []
        for key in required:
            value = context.get(key)
            if value is None or (isinstance(value, str) and not str(value).strip()):
                missing.append(key)
                continue
            if key == "interval":
                try:
                    if int(value) <= 0:
                        missing.append(key)
                except (TypeError, ValueError):
                    missing.append(key)
        if missing:
            raise ValueError(f"采集探测缺少必要配置: {', '.join(missing)}")
        cls._ensure_script_run_as(plugin, context)

    @staticmethod
    def _is_script_plugin(plugin) -> bool:
        return plugin.template_type == "script" or plugin.collect_type == "script"

    @classmethod
    def _ensure_script_run_as(cls, plugin, context):
        """与正式下发同一套 run_as：Windows 省略；Linux 空则省略，填写则原样保留。"""
        if not isinstance(context, dict) or not cls._is_script_plugin(plugin):
            return
        normalize_script_run_as(context)

    @classmethod
    def _sanitize_mapping(cls, value):
        if isinstance(value, dict):
            return {key: ("***" if cls._is_sensitive_key(key) else cls._sanitize_mapping(item)) for key, item in value.items()}
        if isinstance(value, list):
            return [cls._sanitize_mapping(item) for item in value]
        return value

    @classmethod
    def _build_preflight_env(cls, instance, explicit_env, config_id, region_env=None, referenced_names=None):
        """区域变量只注入模板实际引用到的键，请求 env 不能覆盖区域键和 STARGAZER_URL。"""
        region_env = region_env or {}
        referenced = set(referenced_names or [])
        env = {}
        for name in referenced:
            if name not in region_env or not is_valid_env_key(name):
                continue
            text = usable_env_text(region_env.get(name))
            if not text:
                continue
            env[name] = text
        for key, value in (instance or {}).items():
            if value in (None, ""):
                continue
            key_text = str(key)
            if key_text.startswith("ENV_"):
                env_name = key_text[4:]
                if not env_name or not is_valid_env_key(env_name):
                    continue
                target = f"{env_name.upper()}__{config_id}"
                text = usable_env_text(value)
                if text is None or target == LOCKED_REGION_ENV_KEY:
                    continue
                env[target] = text
                continue
            if not cls._is_sensitive_key(key):
                continue
            target = f"{key_text.upper()}__{config_id}"
            text = usable_env_text(value)
            if text is None or target == LOCKED_REGION_ENV_KEY:
                continue
            env[target] = text
        protected = set(region_env.keys())
        protected.add(LOCKED_REGION_ENV_KEY)
        for key, value in (explicit_env or {}).items():
            key_text = str(key)
            if key_text in protected:
                continue
            text = usable_env_text(value)
            if text is None:
                continue
            env[key_text] = text
        return env

    @staticmethod
    def _is_sensitive_key(key):
        key_lower = str(key).lower()
        return any(item in key_lower for item in SENSITIVE_KEYS)

    @staticmethod
    def _default_timeout_seconds(plugin) -> int:
        collect_type = str(getattr(plugin, "collect_type", "") or "").strip().lower()
        if collect_type == "http":
            return HTTP_DEFAULT_TIMEOUT_SECONDS
        return DEFAULT_TIMEOUT_SECONDS

    @classmethod
    def _normalize_timeout(cls, timeout, plugin=None):
        default = cls._default_timeout_seconds(plugin) if plugin is not None else DEFAULT_TIMEOUT_SECONDS
        if timeout in (None, ""):
            return default
        try:
            normalized = int(timeout)
        except (TypeError, ValueError):
            return default
        if normalized < 1:
            return default
        return min(normalized, MAX_TIMEOUT_SECONDS)

    @staticmethod
    def _interval_missing(value) -> bool:
        if value in (None, ""):
            return True
        if isinstance(value, str) and not value.strip():
            return True
        try:
            return int(value) <= 0
        except (TypeError, ValueError):
            return True

    @classmethod
    def _load_region_env(cls, cloud_region_id):
        """返回 (region_env, public_env, unavailable)。失败时不把区域变量写进日志。"""
        if cloud_region_id in (None, ""):
            return {}, {}, False
        try:
            client = NodeMgmt()
            region_env = client.get_cloud_region_envconfig(cloud_region_id) or {}
            public_env = client.get_cloud_region_public_config(cloud_region_id) or {}
        except Exception:
            return {}, {}, True
        if not isinstance(region_env, dict):
            region_env = {}
        if not isinstance(public_env, dict):
            public_env = {}
        return region_env, public_env, False

    @classmethod
    def _extend_sensitive_values(cls, bucket, instance, filled_values, env, region_env, public_env):
        def add(value):
            if value in (None, ""):
                return
            text = str(value)
            if text not in bucket:
                bucket.append(text)

        for item in filled_values or []:
            add(item)
        for key, value in (instance or {}).items():
            key_text = str(key)
            if key_text.startswith("ENV_"):
                if env_name_is_sensitive(key_text[4:]):
                    add(value)
                continue
            if cls._is_sensitive_key(key):
                add(value)
        for key, value in (env or {}).items():
            base_name = str(key).split("__", 1)[0]
            if cls._is_sensitive_key(key) or env_name_is_sensitive(base_name):
                add(value)
        secret_keys = set(region_env or {}) - set(public_env or {})
        for key in secret_keys:
            value = (region_env or {}).get(key)
            if region_secret_should_redact(value):
                add(value)
        return bucket

    @staticmethod
    def _is_probe_timeout_exception(exc) -> bool:
        if isinstance(exc, (RpcTimeoutError, TimeoutError)):
            return True
        return "timeout" in type(exc).__name__.lower()

    @classmethod
    def _fail_detect(cls, task, message, sensitive_values, *, code=""):
        safe = sanitize_execution_result(
            {"success": False, "error": message, "exit_code": 1, "code": code},
            sensitive_values=sensitive_values,
        )
        task.status = "failed"
        task.phase = "parse_output"
        task.error_message = safe["stderr"]
        task.result = safe
        task.finished_at = timezone.now()
        task.save(update_fields=["status", "phase", "result", "error_message", "finished_at", "updated_at"])
        return safe

    @classmethod
    def _apply_execution_outcome(cls, task, raw_result, result, *, timeout_seconds, uses_stargazer):
        if isinstance(raw_result, dict):
            raw_stdout = raw_result.get("stdout", raw_result.get("result", "")) or ""
            raw_stderr = raw_result.get("stderr", raw_result.get("error", "")) or ""
        else:
            raw_stdout = "" if raw_result is None else raw_result
            raw_stderr = ""
        has_metrics = stdout_has_influx_metrics(raw_stdout)
        auth_failure = bool(uses_stargazer) and output_indicates_auth_failure(raw_stdout, raw_stderr)
        unreachable = bool(uses_stargazer) and output_indicates_unreachable(raw_stdout, raw_stderr)
        timed_out = execution_result_timed_out(raw_result)
        result["has_metrics"] = bool(has_metrics)
        exit_ok = bool(result.get("success"))
        if exit_ok and has_metrics and not auth_failure and not unreachable:
            task.status = "success"
            task.error_message = ""
        elif auth_failure:
            task.status = "failed"
            task.error_message = AUTH_REJECTED_MESSAGE
            result["success"] = False
        elif unreachable:
            task.status = "failed"
            task.error_message = STARGAZER_UNREACHABLE_MESSAGE
            result["success"] = False
        elif timed_out:
            task.status = "failed"
            task.error_message = probe_timeout_message(timeout_seconds)
            result["success"] = False
        elif exit_ok:
            task.status = "success"
            result["warning_code"] = "empty_metrics"
            task.error_message = EMPTY_METRICS_MESSAGE
        else:
            task.status = "failed"
            task.error_message = result.get("stderr") or result.get("stdout") or ""
        task.result = result
        task.phase = "parse_output"
        task.finished_at = timezone.now()
        task.save(update_fields=["status", "phase", "result", "error_message", "finished_at", "updated_at"])
        return result

    @classmethod
    def _fingerprint(cls, plugin_id, node_id, instance, credential_id=""):
        safe_instance = cls._sanitize_mapping(instance)
        source_payload = {"plugin_id": plugin_id, "node_id": node_id, "instance": safe_instance}
        if credential_id:
            source_payload["credential_id"] = credential_id
        source = json.dumps(source_payload, sort_keys=True, ensure_ascii=True)
        return hashlib.sha256(source.encode("utf-8")).hexdigest()

    @classmethod
    def _vault_detect_plan(cls, plugin, instance, user, organization):
        if str((instance or {}).get("credential_source") or "") != "vault":
            return None
        from apps.core.exceptions.base_app_exception import ValidationAppException
        from apps.monitor.services.vault_credential.apply import raise_client, stored_actor
        from apps.monitor.services.vault_credential.binding import binding_for_plugin, managed_field_names
        from apps.monitor.services.vault_credential.errors import VaultCredentialError
        from apps.monitor.services.vault_credential.mapper import form_values_for_credential
        from apps.monitor.services.vault_credential.resolver import resolve_for_actor

        binding = binding_for_plugin(plugin)
        variant_key = str(instance.get("vault_variant") or "")
        variant = next((item for item in binding.get("variants") or [] if item.get("key") == variant_key), None)
        if variant is None:
            raise ValidationAppException()
        actor = stored_actor(
            {
                "username": getattr(user, "username", "") or "",
                "domain": getattr(user, "domain", "") or "",
                "current_team": organization,
            }
        )
        credential_id = str(instance.get("vault_credential_id") or "")
        try:
            resolved = resolve_for_actor(actor, credential_id, variant, form_values=instance)
            values = form_values_for_credential(resolved, variant, binding, encode=False)
        except VaultCredentialError as exc:
            raise_client(exc)
        memory = dict(instance)
        memory.update(values)
        if plugin.collect_type == "web":
            memory = normalize_website_request_config(memory)
        cls._ensure_script_run_as(plugin, memory)
        names = set(managed_field_names(binding))
        secrets = _secret_values(variant, values)
        return {
            "public_instance": cls._strip_vault_values(instance, names, secrets),
            "managed_names": names,
            "secrets": secrets,
            "credential_id": credential_id,
            "vault": {"credential_id": credential_id, "variant": variant.get("key"), "actor_context": actor},
        }

    @classmethod
    def _fill_vault_detect_instance(cls, plugin, instance, vault):
        from apps.monitor.services.vault_credential.binding import binding_for_plugin
        from apps.monitor.services.vault_credential.mapper import form_values_for_credential
        from apps.monitor.services.vault_credential.resolver import resolve_for_actor

        binding = binding_for_plugin(plugin)
        variant = next((item for item in binding.get("variants") or [] if item.get("key") == vault.get("variant")), None)
        if variant is None:
            from apps.monitor.services.vault_credential.errors import VaultCredentialError

            raise VaultCredentialError("apply_failed")
        resolved = resolve_for_actor(vault.get("actor_context") or {}, vault.get("credential_id"), variant, form_values=instance)
        values = form_values_for_credential(resolved, variant, binding, encode=False)
        filled = dict(instance)
        filled.update(values)
        if plugin.collect_type == "web":
            filled = normalize_website_request_config(filled)
        return filled, _secret_values(variant, values)

    @staticmethod
    def _strip_vault_values(value, names, secrets):
        secret_values = {str(item) for item in secrets or [] if item not in (None, "")}
        if isinstance(value, dict):
            cleaned = {}
            for key, item in value.items():
                if key in names or key in {"credential_source", "vault_credential_id", "vault_variant"}:
                    continue
                cleaned[key] = CollectDetectService._strip_vault_values(item, names, secrets)
            return cleaned
        if isinstance(value, list):
            return [CollectDetectService._strip_vault_values(item, names, secrets) for item in value]
        if isinstance(value, str) and value in secret_values:
            return ""
        return value

    @classmethod
    def purge_terminal_tasks(cls, now=None) -> int:
        if not getattr(settings, "COLLECT_DETECT_TASK_CLEANUP_ENABLED", True):
            return 0

        current = now or timezone.now()
        ttl_seconds = int(getattr(settings, "COLLECT_DETECT_TASK_TTL_SECONDS", DEFAULT_TERMINAL_TTL_SECONDS))
        batch_size = int(getattr(settings, "COLLECT_DETECT_TASK_CLEANUP_BATCH_SIZE", DEFAULT_CLEANUP_BATCH_SIZE))
        cutoff = current - timedelta(seconds=ttl_seconds)
        stale_ids = list(
            CollectDetectTask.objects.filter(
                status__in=TERMINAL_STATUSES,
                finished_at__lt=cutoff,
            ).values_list(
                "id", flat=True
            )[:batch_size]
        )
        if not stale_ids:
            return 0
        deleted, _ = CollectDetectTask.objects.filter(id__in=stale_ids).delete()
        return deleted
