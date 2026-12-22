import re

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.logger import monitor_logger as logger
from apps.core.utils.loader import LanguageLoader
from apps.monitor.constants.language import LanguageConstants
from apps.monitor.constants.plugin import PluginConstants
from apps.monitor.models import CollectConfig, MonitorObject, MonitorPlugin
from apps.monitor.utils.dimension import parse_instance_id
from apps.monitor.utils.plugin_source import is_built_in_plugin, is_custom_plugin_template
from apps.monitor.utils.victoriametrics_api import VictoriaMetricsAPI
from apps.monitor.utils.vm_query_batch import run_unique_vm_queries


class MonitorEffectivePluginService:
    @staticmethod
    def get_effective_plugins(monitor_object_id: int, instance_id: str, locale: str = "zh-Hans") -> list[dict]:
        monitor_object = MonitorObject.objects.filter(id=monitor_object_id).first()
        if not monitor_object:
            raise BaseAppException("Monitor object does not exist")

        # Note: we intentionally do not require a MonitorInstance row here.
        # Derived / auto-discovered instances (e.g. K8s Pod and Node) report
        # metrics under an instance_id that has no MonitorInstance row of its
        # own. Their effective plugins are still fully resolvable from reported
        # metrics and collect configs (both keyed by instance_id only), so
        # requiring a row would 500 the detail view of every derived instance.
        # A bogus instance_id simply yields no configured/reported plugins below
        # and returns an empty list.

        plugins = list(MonitorPlugin.objects.filter(monitor_object=monitor_object).distinct())
        if not plugins:
            return []

        instance_id_keys = MonitorEffectivePluginService._get_instance_id_keys(monitor_object)
        configured_plugin_ids = MonitorEffectivePluginService._get_configured_plugin_ids(instance_id, instance_id_keys)
        reported_plugin_ids = MonitorEffectivePluginService._get_reported_plugin_ids(
            plugins,
            instance_id,
            instance_id_keys,
        )
        effective_plugin_ids = configured_plugin_ids | reported_plugin_ids
        if not effective_plugin_ids:
            return []

        lan = LanguageLoader(app=LanguageConstants.APP, default_lang=locale)
        data = []
        for plugin in plugins:
            if plugin.id not in effective_plugin_ids:
                continue

            is_configured = plugin.id in configured_plugin_ids
            is_reported = plugin.id in reported_plugin_ids
            item = MonitorEffectivePluginService._serialize_plugin(plugin, lan)
            item.update(
                status=PluginConstants.STATUS_NORMAL if is_reported else PluginConstants.STATUS_OFFLINE,
                collect_mode=PluginConstants.COLLECT_MODE_AUTO if is_configured else PluginConstants.COLLECT_MODE_MANUAL,
                configured=is_configured,
                config_source=MonitorEffectivePluginService._get_config_source(is_configured, is_reported),
            )
            data.append(item)

        data.sort(key=MonitorEffectivePluginService._sort_key)
        return data

    @staticmethod
    def _get_configured_plugin_ids(instance_id: str, instance_id_keys: list[str] | None = None) -> set[int]:
        """Exact instance_id match, plus multi-key child configs sharing the same primary.

        Process CollectConfig rows are keyed as ``('host_id', 'process_name')``. Host
        dashboard process metrics call this API with the host storage id
        ``('host_id',)``; without primary-prefix matching those configs never count.
        A process instance already has the full identity, so it must not inherit
        another process on the same host.
        """
        plugin_ids = set(
            CollectConfig.objects.filter(
                monitor_instance_id=instance_id,
                monitor_plugin_id__isnull=False,
            ).values_list("monitor_plugin_id", flat=True)
        )
        parsed = parse_instance_id(instance_id)
        if not parsed:
            return plugin_ids
        keys = [str(key) for key in (instance_id_keys or []) if key not in (None, "")]
        if keys and len(parsed) >= len(keys):
            return plugin_ids

        primary = str(parsed[0])
        # Loose startswith then parse — avoids host_01 matching host_011 via prefix alone.
        # monitor_instance is a FK; filter on related MonitorInstance.id (CharField PK).
        loose_prefix = f"('{primary}'"
        for monitor_instance_id, plugin_id in CollectConfig.objects.filter(
            monitor_instance__id__startswith=loose_prefix,
            monitor_plugin_id__isnull=False,
        ).values_list("monitor_instance_id", "monitor_plugin_id"):
            if monitor_instance_id == instance_id:
                continue
            child_parsed = parse_instance_id(monitor_instance_id)
            if child_parsed and str(child_parsed[0]) == primary:
                plugin_ids.add(plugin_id)
        return plugin_ids

    @staticmethod
    def _inject_label_matcher(query: str, key: str, value: str) -> str:
        """Inject ``key="value"`` into every PromQL selector to scope status queries."""
        escaped = str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        matcher = f'{key}="{escaped}"'
        key_pattern = re.compile(rf"(?:^|,)\s*{re.escape(key)}\s*(=~?|!=)")

        def _replacer(match: re.Match) -> str:
            body = match.group(1).strip()
            if key_pattern.search(body):
                return match.group(0)
            if not body:
                return "{" + matcher + "}"
            return "{" + matcher + "," + body + "}"

        return re.sub(r"\{([^{}]*)\}", _replacer, query)

    @staticmethod
    def _get_reported_plugin_ids(plugins: list[MonitorPlugin], instance_id: str, instance_id_keys: list[str]) -> set[int]:
        reported_plugin_ids = set()
        parsed = parse_instance_id(instance_id)
        primary_key = instance_id_keys[0] if instance_id_keys else "instance_id"
        target_primary = str(parsed[0]) if parsed else None
        plugin_queries = []
        for plugin in plugins:
            query = (plugin.status_query or "").strip()
            if not query:
                continue
            # Process (and other multi-key) status_query can return every series in the
            # cluster; scope by primary label so host→process metrics does not hang.
            if target_primary is not None:
                query = MonitorEffectivePluginService._inject_label_matcher(query, primary_key, target_primary)
            plugin_queries.append((plugin, query))

        vm_api = VictoriaMetricsAPI()
        responses, errors = run_unique_vm_queries(
            (query for _, query in plugin_queries),
            lambda query: vm_api.query(query, step="20m"),
        )
        for plugin, query in plugin_queries:
            if query in errors:
                error = errors[query]
                logger.warning(
                    "Failed to query monitor plugin status. plugin_id=%s instance_id=%s",
                    plugin.id,
                    instance_id,
                    exc_info=(type(error), error, error.__traceback__),
                )
                continue
            response = responses[query]

            for metric in response.get("data", {}).get("result", []):
                labels = metric.get("metric", {})
                if MonitorEffectivePluginService._series_matches_instance(
                    labels,
                    instance_id,
                    instance_id_keys,
                    parsed,
                    primary_key,
                    target_primary,
                ):
                    reported_plugin_ids.add(plugin.id)
                    break
        return reported_plugin_ids

    @staticmethod
    def _series_matches_instance(
        labels: dict,
        instance_id: str,
        instance_id_keys: list[str],
        parsed,
        primary_key: str,
        target_primary: str | None,
    ) -> bool:
        metric_instance_id = str(tuple(labels.get(key) for key in instance_id_keys))
        if metric_instance_id == instance_id:
            return True
        if target_primary is None or str(labels.get(primary_key) or "") != target_primary:
            return False
        # 主机身份查进程插件，或派生序列只带了第一维时，仍按主标签匹配。
        if parsed and instance_id_keys and len(parsed) < len(instance_id_keys):
            return True
        return any(labels.get(key) in (None, "") for key in instance_id_keys[1:])

    @staticmethod
    def _get_instance_id_keys(monitor_object: MonitorObject) -> list[str]:
        keys = getattr(monitor_object, "instance_id_keys", []) or []
        normalized_keys = [str(key) for key in keys if key not in (None, "")]
        return normalized_keys or ["instance_id"]

    @staticmethod
    def _serialize_plugin(plugin: MonitorPlugin, lan: LanguageLoader) -> dict:
        is_custom = is_custom_plugin_template(plugin.template_type)
        is_built_in = is_built_in_plugin(plugin.template_type, plugin.is_pre)
        if is_custom:
            display_name = plugin.display_name or plugin.name
            display_description = plugin.description
        else:
            plugin_key = f"{LanguageConstants.MONITOR_OBJECT_PLUGIN}.{plugin.name}"
            display_name = lan.get(f"{plugin_key}.name") or plugin.display_name or plugin.name
            display_description = lan.get(f"{plugin_key}.desc") or plugin.description

        return {
            "id": plugin.id,
            "name": plugin.name,
            "display_name": display_name,
            "display_description": display_description,
            "template_id": plugin.template_id,
            "template_type": plugin.template_type,
            "collector": plugin.collector,
            "collect_type": plugin.collect_type,
            "is_pre": plugin.is_pre,
            "is_custom": is_custom,
            "is_built_in": is_built_in,
        }

    @staticmethod
    def _get_config_source(is_configured: bool, is_reported: bool) -> str:
        if is_configured and is_reported:
            return PluginConstants.CONFIG_SOURCE_CONFIGURED_REPORTED
        if is_configured:
            return PluginConstants.CONFIG_SOURCE_CONFIGURED
        return PluginConstants.CONFIG_SOURCE_REPORTED_ONLY

    @staticmethod
    def _sort_key(item: dict):
        if item.get("is_pre"):
            category = 0
        elif not item.get("is_custom"):
            category = 1
        else:
            category = 2
        return category, item.get("id") or 0
