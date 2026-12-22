import yaml
from django.apps import apps

from apps.core.logger import monitor_logger as logger
from apps.monitor.models import CollectConfig
from apps.monitor.services.host_deployment import HostDeploymentStatus
from apps.monitor.services.instance_facts import InstanceFactResolver
from apps.monitor.utils.alert_name_variables import ASSET_IP_FACT

JVM_OBJECT_NAME = "JVM"


def fill_missing_host_container_asset_ips(items, monitor_object_name=None):
    """列表期回填 Host 本地采集缺失的 asset.ip，不落库。

    仅走 CollectConfig(Telegraf/host) → ChildConfig → Node → 云区域展示 IP。
    容器节点无可用 node.ip 时用区域 proxy / 平台 IP；普通主机节点仍用 node.ip。
    Host Remote / k8s / 云 resource_ip 不在此路径。
    """
    if monitor_object_name not in (None, "", HostDeploymentStatus.MONITOR_OBJECT_NAME) or not apps.is_installed("apps.node_mgmt"):
        return
    try:
        _fill_missing_host_container_asset_ips(items)
    except Exception as exc:
        logger.exception(
            "event=fill_host_container_asset_ip_failed failed_stage=list_fill error_type=%s item_count=%s",
            type(exc).__name__,
            len(items or []),
        )


def _fill_missing_host_container_asset_ips(items):
    from apps.node_mgmt.services.collector_addresses import collector_addresses

    pending = _instances_missing_ip(items)
    if not pending:
        return
    configs = CollectConfig.objects.filter(
        monitor_instance_id__in=list(pending),
        collector=HostDeploymentStatus.COLLECTOR,
        collect_type=HostDeploymentStatus.COLLECT_TYPE,
        is_child=True,
    ).values_list("id", "monitor_instance_id")
    by_config = {str(config_id): instance_id for config_id, instance_id in configs}
    first_ip = {}
    for config_id, address in collector_addresses(by_config.keys(), ordered=True):
        first_ip.setdefault(by_config[config_id], address)
    _apply_addresses(pending, first_ip)


def _instances_missing_ip(items):
    pending = {}
    for item in items or []:
        instance_id = item.get("instance_id")
        if instance_id not in (None, "") and _asset_ip(item.get("summary_facts")) in (None, ""):
            pending.setdefault(instance_id, []).append(item)
    return pending


def _apply_addresses(pending, addresses):
    for instance_id, address in addresses.items():
        for item in pending.get(instance_id, []):
            facts = dict(item.get("summary_facts") or {})
            facts[ASSET_IP_FACT] = address
            item["summary_facts"] = facts


def present_list_asset_ips(items, monitor_object_name=None):
    """列表响应里补展示用 IP，不落库。

    存量 JVM 从已保存的 jmxUrl 解析；回环或未指定地址在恰好一个采集节点时改显示该节点 IP。
    """
    if not items or not apps.is_installed("apps.node_mgmt"):
        return
    try:
        _fill_jvm_asset_ips(items, monitor_object_name)
        _replace_placeholder_with_single_collector_node(items)
    except Exception as exc:
        logger.exception(
            "event=present_list_asset_ip_failed failed_stage=list_fill error_type=%s item_count=%s",
            type(exc).__name__,
            len(items or []),
        )


def _fill_jvm_asset_ips(items, monitor_object_name):
    if monitor_object_name != JVM_OBJECT_NAME:
        return
    from apps.node_mgmt.services.collector_addresses import configuration_templates

    pending = _instances_missing_ip(items)
    if not pending:
        return

    config_rows = list(
        CollectConfig.objects.filter(
            monitor_instance_id__in=list(pending),
            is_child=False,
            file_type="yaml",
        ).values_list("id", "monitor_instance_id")
    )
    if not config_rows:
        return
    instance_by_config = {str(config_id): instance_id for config_id, instance_id in config_rows}
    templates = configuration_templates(instance_by_config)
    resolved = {}
    for config_id, content in templates:
        instance_id = instance_by_config.get(str(config_id))
        if instance_id in (None, "") or instance_id in resolved:
            continue
        raw = _jmx_url(content)
        parsed = InstanceFactResolver._normalize(raw, "ip") if raw else None
        if parsed:
            resolved[instance_id] = parsed
    _apply_addresses(pending, resolved)


def _replace_placeholder_with_single_collector_node(items):
    pending = {}
    for item in items:
        instance_id = item.get("instance_id")
        current = _asset_ip(item.get("summary_facts"))
        if instance_id in (None, "") or not InstanceFactResolver.is_placeholder_ip(current):
            continue
        pending.setdefault(instance_id, []).append(item)
    if not pending:
        return

    node_ips = _single_collector_node_ips(list(pending))
    _apply_addresses(pending, {key: ip for key, ip in node_ips.items() if not InstanceFactResolver.is_placeholder_ip(ip)})


def _single_collector_node_ips(instance_ids):
    from apps.node_mgmt.services.collector_addresses import collector_addresses

    configs = CollectConfig.objects.filter(monitor_instance_id__in=instance_ids).values_list("id", "monitor_instance_id", "is_child")
    by_config = {}
    children, bases = [], []
    for config_id, instance_id, is_child in configs:
        by_config[str(config_id)] = instance_id
        (children if is_child else bases).append(config_id)

    ips_by_instance = {}
    for config_id, ip in collector_addresses(children, bases):
        ips_by_instance.setdefault(by_config[config_id], set()).add(ip)
    return {instance_id: next(iter(ips)) for instance_id, ips in ips_by_instance.items() if len(ips) == 1}


def _jmx_url(content):
    if not content:
        return None
    try:
        parsed = yaml.safe_load(content)
    except yaml.YAMLError:
        return None
    if not isinstance(parsed, dict):
        return None
    value = parsed.get("jmxUrl")
    if value in (None, ""):
        return None
    return str(value)


def _asset_ip(facts):
    return facts.get(ASSET_IP_FACT) if isinstance(facts, dict) else None
