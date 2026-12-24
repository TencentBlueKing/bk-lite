"""监控页面写入口：恰好一条操作日志，查询入口不写。"""

import io
from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.viewsets import ModelViewSet

from apps.core.utils.current_team_scope import CurrentTeamDataScope
from apps.monitor.models import (
    Metric,
    MetricGroup,
    MonitorCondition,
    MonitorInstance,
    MonitorInstanceOrganization,
    MonitorObject,
    MonitorObjectOrganizationRule,
    MonitorObjectType,
    MonitorPlugin,
    MonitorPolicy,
    PolicyGroup,
    PolicyTemplate,
)
from apps.monitor.services.policy import PolicyService
from apps.monitor.services.policy_group import PolicyGroupService
from apps.monitor.views.collect_detect import CollectDetectViewSet
from apps.monitor.views.k3s_onboarding import K3SOnboardingViewSet
from apps.monitor.views.manual_collect import ManualCollect
from apps.monitor.views.monitor_condition import MonitorConditionViewSet
from apps.monitor.views.monitor_instance import MonitorInstanceViewSet
from apps.monitor.views.monitor_metrics import MetricGroupViewSet, MetricViewSet
from apps.monitor.views.monitor_object import MonitorObjectTypeViewSet, MonitorObjectViewSet
from apps.monitor.services import policy_lifecycle
from apps.monitor.views.monitor_policy import MonitorPolicyViewSet
from apps.monitor.views.node_mgmt import NodeMgmtView
from apps.monitor.views.organization_rule import MonitorObjectOrganizationRuleViewSet
from apps.monitor.views.plugin import MonitorPluginViewSet
from apps.monitor.views.policy_group import PolicyGroupViewSet
from apps.system_mgmt.models import Group
from apps.system_mgmt.models.operation_log import OperationLog

pytestmark = pytest.mark.django_db
factory = APIRequestFactory()

CREDENTIAL_SENTINEL = "collect-credential-sentinel-9f3a"
COMMAND_SENTINEL = "cluster-command-sentinel-9f3a"
CONFIG_SENTINEL = "policy-config-sentinel-9f3a"
TEMPLATE_SENTINEL = "snmp-template-sentinel-9f3a"


@pytest.fixture(autouse=True)
def current_team(db):
    Group.objects.get_or_create(id=1, defaults={"name": "Team 1", "parent_id": 0})


def _scope():
    return CurrentTeamDataScope(
        current_team=1,
        data_team_ids=frozenset({1}),
        include_children=False,
        username="ops",
        domain="domain.com",
        is_superuser=True,
    )


def _request(method, path, data=None):
    caller = getattr(factory, method)
    if method == "get":
        request = caller(path, data or {})
    elif method == "delete":
        request = caller(path)
    else:
        request = caller(path, {} if data is None else data, format="json")
    user = SimpleNamespace(
        username="ops",
        domain="domain.com",
        locale="zh",
        is_superuser=True,
        is_authenticated=True,
        id=1,
        pk=1,
        group_list=[1],
    )
    force_authenticate(request, user=user)
    request.user = user
    request.COOKIES["current_team"] = "1"
    return request


def _ok(response):
    if hasattr(response, "render"):
        response.render()
    assert 200 <= response.status_code < 300, getattr(response, "content", response)
    return response


def _call(view, actions, data=None, method="post", **kwargs):
    return _ok(view.as_view(actions)(_request(method, "/monitor/test/", data), **kwargs))


def _object(name):
    return MonitorObject.objects.create(name=name, display_name=name, instance_id_keys=["instance_id"])


def _plugin(obj, name, **kwargs):
    defaults = {
        "display_name": name,
        "template_id": f"tpl-{name}",
        "collector": "Telegraf",
        "collect_type": "host",
        "is_pre": False,
    }
    defaults.update(kwargs)
    plugin = MonitorPlugin.objects.create(name=name, **defaults)
    plugin.monitor_object.add(obj)
    return plugin


def _policy(obj, name="policy"):
    return MonitorPolicy.objects.create(monitor_object=obj, name=name, algorithm="avg")


def _group(obj, name="group"):
    return PolicyGroup.objects.create(organization=1, monitor_object=obj, name=name)


def _builtin_template(obj, plugin, name="CPU"):
    return PolicyTemplate.objects.create(
        key=f"builtin-{plugin.name}-{name}",
        scope_key="builtin",
        template_type=PolicyTemplate.TYPE_BUILTIN,
        organization=None,
        monitor_object=obj,
        plugin=plugin,
        name=name,
        config={"threshold": []},
    )


def _patch_scope(monkeypatch, module_path):
    monkeypatch.setattr(f"{module_path}.resolve_current_team_data_scope", lambda request: _scope())
    if module_path in {"apps.monitor.views.monitor_policy", "apps.monitor.views.monitor_instance"}:
        monkeypatch.setattr("apps.monitor.utils.actor_context.resolve_current_team_data_scope", lambda request: _scope())


def _quiet_policy(monkeypatch):
    _patch_scope(monkeypatch, "apps.monitor.views.monitor_policy")
    monkeypatch.setattr("apps.monitor.views.monitor_policy.validate_assignable_organizations", lambda *args, **kwargs: None)
    for name in ("initialize_policy", "update_or_create_task", "update_policy_organizations", "reconcile_policy_alerts"):
        monkeypatch.setattr(policy_lifecycle, name, lambda *args, **kwargs: None)
    monkeypatch.setattr(MonitorPolicyViewSet, "get_queryset", lambda self: MonitorPolicy.objects.all())
    monkeypatch.setattr(MonitorPolicyViewSet, "_ensure_template_operate_permission", lambda *args, **kwargs: None)


def _assert_secret_absent(sentinel):
    row = OperationLog.objects.get()
    rendered = f"{row.summary} {row.detail}"
    assert sentinel not in rendered


def _case_create_group(monkeypatch):
    _patch_scope(monkeypatch, "apps.monitor.views.policy_group")
    obj = _object("pg-create")
    plugin = _plugin(obj, "pg-create-plug")
    template = _builtin_template(obj, plugin)
    group = _group(obj, "父组")
    monkeypatch.setattr(PolicyGroupService, "create_from_templates", staticmethod(lambda **kwargs: group))
    _call(PolicyGroupViewSet, {"post": "create_from_templates"}, {"template_ids": [template.id], "name": "父组"})


def _case_update_notice(monkeypatch):
    _patch_scope(monkeypatch, "apps.monitor.views.policy_group")
    group = _group(_object("pg-notice"), "通知组")
    monkeypatch.setattr(PolicyGroupService, "update_notice", lambda *args, **kwargs: None)
    _call(PolicyGroupViewSet, {"post": "update_notice"}, {"group_id": group.id, "notice_type_ids": [], "notice_users": []})


def _case_copy_group(monkeypatch):
    _patch_scope(monkeypatch, "apps.monitor.views.policy_group")
    group = _group(_object("pg-copy"), "源组")
    copied = _group(group.monitor_object, "副本")
    monkeypatch.setattr(PolicyGroupService, "copy_group", lambda *args, **kwargs: copied)
    _call(PolicyGroupViewSet, {"post": "copy_group"}, {"group_id": group.id, "name": "副本"})


def _case_set_default(monkeypatch):
    _patch_scope(monkeypatch, "apps.monitor.views.policy_group")
    group = _group(_object("pg-default"), "默认组")
    monkeypatch.setattr(PolicyGroupService, "set_default", lambda *args, **kwargs: None)
    _call(PolicyGroupViewSet, {"post": "set_default"}, {"group_id": group.id})


def _case_create_standalone(monkeypatch):
    _patch_scope(monkeypatch, "apps.monitor.views.policy_group")
    obj = _object("pg-standalone")
    plugin = _plugin(obj, "pg-standalone-plug")
    template = _builtin_template(obj, plugin)
    instance = MonitorInstance.objects.create(id="('standalone',)", name="standalone", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=1)
    policy = _policy(obj, "独立策略")
    monkeypatch.setattr(PolicyGroupService, "create_standalone", lambda **kwargs: policy)
    _call(PolicyGroupViewSet, {"post": "create_standalone"}, {"instance_id": instance.id, "template_id": template.id})


def _case_create_policy(monkeypatch):
    _quiet_policy(monkeypatch)
    policy = _policy(_object("policy-create"), "新增策略对象")

    def _create(self, request, *args, **kwargs):
        return Response({"id": policy.id, "name": policy.name}, status=201)

    monkeypatch.setattr(ModelViewSet, "create", _create)
    _call(MonitorPolicyViewSet, {"post": "create"}, {"organizations": []})


def _case_update_policy(monkeypatch):
    _quiet_policy(monkeypatch)
    policy = _policy(_object("policy-update"), "编辑前")

    def _update(self, request, *args, **kwargs):
        return Response({"id": policy.id, "name": "编辑后"}, status=200)

    monkeypatch.setattr(ModelViewSet, "update", _update)
    _call(MonitorPolicyViewSet, {"put": "update"}, {"name": "编辑后", "organizations": []}, method="put", pk=policy.id)


def _case_delete_policy(monkeypatch):
    _quiet_policy(monkeypatch)
    policy = _policy(_object("policy-delete"), "待删")
    monkeypatch.setattr(policy_lifecycle, "delete_policy", lambda item, operator: item.delete())
    _call(MonitorPolicyViewSet, {"delete": "destroy"}, method="delete", pk=policy.id)


def _case_batch_delete_policy(monkeypatch):
    _quiet_policy(monkeypatch)
    policy = _policy(_object("policy-batch"), "批量")
    monkeypatch.setattr(policy_lifecycle, "delete_policy", lambda item, operator: item.delete())
    request = _request("post", "/monitor/test/", [policy.id])
    _ok(MonitorPolicyViewSet.as_view({"post": "batch_delete"})(request))


def _case_save_template(monkeypatch):
    _quiet_policy(monkeypatch)
    obj = _object("tpl-save")
    plugin = _plugin(obj, "tpl-save-plug")
    template = _builtin_template(obj, plugin, "保存")
    monkeypatch.setattr(PolicyService, "create_custom_template", staticmethod(lambda **kwargs: template))
    monkeypatch.setattr(PolicyService, "serialize_template", staticmethod(lambda item: {"id": item.id, "name": item.name, "config": CONFIG_SENTINEL}))
    _call(
        MonitorPolicyViewSet,
        {"post": "save_template"},
        {"monitor_object": obj.id, "plugin": plugin.id, "name": "保存", "config": {"query": CONFIG_SENTINEL}},
    )
    _assert_secret_absent(CONFIG_SENTINEL)


def _case_update_template(monkeypatch):
    _quiet_policy(monkeypatch)
    obj = _object("tpl-update")
    plugin = _plugin(obj, "tpl-update-plug")
    template = _builtin_template(obj, plugin, "编辑模板")
    monkeypatch.setattr(PolicyService, "get_selected_templates", staticmethod(lambda keys, organization: [template]))
    monkeypatch.setattr(PolicyService, "update_custom_template", staticmethod(lambda **kwargs: (template, 0)))
    monkeypatch.setattr(PolicyService, "serialize_template", staticmethod(lambda item: {"id": item.id, "name": item.name, "config": CONFIG_SENTINEL}))
    _call(MonitorPolicyViewSet, {"post": "update_template"}, {"template_key": template.key, "name": "编辑模板", "config": {"query": CONFIG_SENTINEL}})
    _assert_secret_absent(CONFIG_SENTINEL)


def _case_import_template(monkeypatch):
    _quiet_policy(monkeypatch)
    monkeypatch.setattr(PolicyService, "import_archive", staticmethod(lambda *args, **kwargs: {"archive": CONFIG_SENTINEL}))
    upload = SimpleUploadedFile("templates.zip", b"PK\x03\x04" + CONFIG_SENTINEL.encode())
    request = factory.post("/monitor/test/", {"file": upload}, format="multipart")
    user = SimpleNamespace(username="ops", domain="domain.com", locale="zh", is_superuser=True, is_authenticated=True, id=1, pk=1, group_list=[1])
    force_authenticate(request, user=user)
    request.user = user
    request.COOKIES["current_team"] = "1"
    _ok(MonitorPolicyViewSet.as_view({"post": "import_templates"})(request))
    _assert_secret_absent(CONFIG_SENTINEL)


def _case_bulk_delete_templates(monkeypatch):
    _quiet_policy(monkeypatch)
    obj = _object("tpl-bulk")
    plugin = _plugin(obj, "tpl-bulk-plug")
    template = PolicyTemplate.objects.create(
        key="custom-bulk",
        scope_key="custom:1",
        template_type=PolicyTemplate.TYPE_CUSTOM,
        organization=1,
        monitor_object=obj,
        plugin=plugin,
        name="自定义",
        config={},
    )
    monkeypatch.setattr(PolicyService, "get_selected_templates", staticmethod(lambda keys, organization: [template]))
    _call(MonitorPolicyViewSet, {"post": "bulk_delete_templates"}, {"keys": [template.key]})


def _case_bulk_create_from_templates(monkeypatch):
    _quiet_policy(monkeypatch)
    obj = _object("tpl-bulk-create")
    policy = _policy(obj, "批量创建")

    class _Serializer:
        def is_valid(self, raise_exception=False):
            return True

        def save(self):
            return policy

    monkeypatch.setattr(MonitorPolicyViewSet, "get_serializer", lambda self, data=None: _Serializer())
    monkeypatch.setattr(MonitorPolicyViewSet, "get_bulk_policy_asset_permission_error", lambda *args, **kwargs: "")
    monkeypatch.setattr(MonitorPolicyViewSet, "get_bulk_policy_assets", lambda *args, **kwargs: [{"id": "asset-1"}])
    monkeypatch.setattr(MonitorPolicyViewSet, "enrich_bulk_policy_templates", lambda self, object_id, templates: templates)
    monkeypatch.setattr(
        "apps.monitor.views.monitor_policy.build_bulk_policy_payloads",
        lambda **kwargs: [{"schedule": {}, "organizations": []}],
    )
    _call(
        MonitorPolicyViewSet,
        {"post": "bulk_create_from_templates"},
        {"monitor_object": obj.id, "templates": [{"name": "t"}], "asset_ids": ["asset-1"], "config": {}},
    )


def _pop_onboarding_credential(data, actor_context=None):
    del actor_context
    for item in data.get("configs") or []:
        if isinstance(item, dict):
            item.pop("credential_source", None)
            item.pop("vault_credential_id", None)
            item.pop("vault_variant", None)
    return ["inst-1"]


def _case_create_integration(monkeypatch):
    _patch_scope(monkeypatch, "apps.monitor.utils.actor_context")
    monkeypatch.setattr(
        "apps.monitor.services.node_mgmt.InstanceConfigService.create_monitor_instance_by_node_mgmt",
        staticmethod(_pop_onboarding_credential),
    )
    _call(
        NodeMgmtView,
        {"post": "batch_setting_node_child_config"},
        {
            "instances": [],
            "credential": {"id": 99, "password": CREDENTIAL_SENTINEL},
            "configs": [
                {
                    "content": CREDENTIAL_SENTINEL,
                    "credential_source": "vault",
                    "vault_credential_id": "cred-9",
                    "vault_variant": "snmp",
                    "inline_fields": {"password": CREDENTIAL_SENTINEL},
                }
            ],
        },
    )
    row = OperationLog.objects.get()
    assert row.detail["credential_id"] == "cred-9"
    assert "inline_fields" not in row.detail
    assert "content" not in row.detail
    assert "configs" not in row.detail
    _assert_secret_absent(CREDENTIAL_SENTINEL)


def _case_update_collect_config(monkeypatch):
    _patch_scope(monkeypatch, "apps.monitor.utils.actor_context")
    monkeypatch.setattr("apps.monitor.services.vault_credential.apply.update_instance_collect_config", lambda *args, **kwargs: None)
    _call(
        NodeMgmtView,
        {"post": "update_instance_collect_config"},
        {
            "child": {"instance_id": "inst-9", "content": CREDENTIAL_SENTINEL},
            "credential": {
                "source": "vault",
                "vault_credential_id": "cred-11",
                "variant": "default",
                "inline_fields": {"passwd": CREDENTIAL_SENTINEL},
            },
        },
    )
    row = OperationLog.objects.get()
    assert row.detail["credential_id"] == "cred-11"
    assert "inline_fields" not in row.detail
    assert "content" not in row.detail
    _assert_secret_absent(CREDENTIAL_SENTINEL)


def test_inline_and_mixed_credentials_are_omitted(monkeypatch):
    _patch_scope(monkeypatch, "apps.monitor.utils.actor_context")
    monkeypatch.setattr(
        "apps.monitor.services.node_mgmt.InstanceConfigService.create_monitor_instance_by_node_mgmt",
        staticmethod(lambda data, actor_context=None: ["inst-inline"]),
    )
    monkeypatch.setattr("apps.monitor.services.vault_credential.apply.update_instance_collect_config", lambda *args, **kwargs: None)
    _call(
        NodeMgmtView,
        {"post": "batch_setting_node_child_config"},
        {
            "instances": [],
            "configs": [{"credential_source": "inline", "inline_fields": {"password": CREDENTIAL_SENTINEL}}],
        },
    )
    row = OperationLog.objects.get()
    assert row.summary == "创建监控接入"
    assert "credential_id" not in row.detail
    assert row.detail["instance_ids"] == ["inst-inline"]
    _assert_secret_absent(CREDENTIAL_SENTINEL)
    OperationLog.objects.all().delete()

    _call(
        NodeMgmtView,
        {"post": "batch_setting_node_child_config"},
        {
            "instances": [],
            "configs": [
                {"credential_source": "vault", "vault_credential_id": "cred-a"},
                {"credential_source": "vault", "vault_credential_id": "cred-b", "inline_fields": {"password": CREDENTIAL_SENTINEL}},
            ],
        },
    )
    row = OperationLog.objects.get()
    assert "credential_id" not in row.detail
    _assert_secret_absent(CREDENTIAL_SENTINEL)
    OperationLog.objects.all().delete()

    _call(
        NodeMgmtView,
        {"post": "update_instance_collect_config"},
        {
            "child": {"instance_id": "inst-9"},
            "credential": {"source": "inline", "vault_credential_id": "cred-11", "inline_fields": {"passwd": CREDENTIAL_SENTINEL}},
        },
    )
    row = OperationLog.objects.get()
    assert row.summary == "修改采集配置"
    assert "credential_id" not in row.detail
    _assert_secret_absent(CREDENTIAL_SENTINEL)


def _case_update_template_configs(monkeypatch):
    _patch_scope(monkeypatch, "apps.monitor.utils.actor_context")
    monkeypatch.setattr(
        "apps.monitor.services.collect_config_update.CollectConfigUpdateService.update_instances",
        staticmethod(lambda *args, **kwargs: {"command": COMMAND_SENTINEL}),
    )
    _call(NodeMgmtView, {"post": "update_collect_template_configs"}, {"instance_ids": ["a", "b"], "monitor_plugin_id": 3})
    _assert_secret_absent(COMMAND_SENTINEL)


def _patch_instance(monkeypatch):
    _patch_scope(monkeypatch, "apps.monitor.views.monitor_instance")
    monkeypatch.setattr(
        "apps.monitor.views.monitor_instance._ensure_operate_instances",
        lambda request, ids, *args, **kwargs: [str(item) for item in ids if item not in (None, "")],
    )
    monkeypatch.setattr("apps.monitor.views.monitor_instance._ensure_target_organizations", lambda *args, **kwargs: None)


def _case_remove_instance(monkeypatch):
    _patch_instance(monkeypatch)
    monkeypatch.setattr("apps.monitor.services.monitor_instance_removal.MonitorInstanceRemovalService.remove", lambda *args, **kwargs: None)
    _call(MonitorInstanceViewSet, {"post": "remove_monitor_instance"}, {"instance_ids": ["inst-a"]})


def _case_clear_collector(monkeypatch):
    _patch_instance(monkeypatch)
    monkeypatch.setattr("apps.monitor.services.collector_node_exit.MonitorCollectorNodeExit.clear", staticmethod(lambda instance_id: None))
    _call(MonitorInstanceViewSet, {"post": "clear_removed_collector"}, {"instance_id": "inst-a"})


def _case_reassign(monkeypatch):
    _patch_instance(monkeypatch)
    monkeypatch.setattr("apps.monitor.services.collector_node_exit.MonitorCollectorNodeExit.reassign", staticmethod(lambda *args, **kwargs: None))
    _call(MonitorInstanceViewSet, {"post": "reassign_collector_node"}, {"instance_id": "inst-a", "node_id": "node-1"})


def _case_unbind(monkeypatch):
    _patch_instance(monkeypatch)

    class _Result:
        instance_id = "inst-a"
        monitor_plugin_id = 4
        deleted_config_ids = [8]
        trimmed_policy_ids = []
        closed_alert_count = 0

    monkeypatch.setattr(
        "apps.monitor.services.monitor_plugin_unbind.MonitorPluginUnbindService.unbind", staticmethod(lambda *args, **kwargs: _Result())
    )
    _call(MonitorInstanceViewSet, {"post": "unbind_monitor_plugin"}, {"instance_id": "inst-a", "monitor_plugin_id": 4})


def _case_update_instance(monkeypatch):
    _patch_instance(monkeypatch)
    monkeypatch.setattr("apps.monitor.services.monitor_object.MonitorObjectService.update_instance", staticmethod(lambda *args, **kwargs: None))
    _call(MonitorInstanceViewSet, {"post": "update_monitor_instance"}, {"instance_id": "inst-a", "name": "web"})


def _case_push_cmdb(monkeypatch):
    _patch_instance(monkeypatch)
    monkeypatch.setattr(
        "apps.monitor.services.module_push.MonitorToCmdbPushService.push_instance",
        staticmethod(lambda *args, **kwargs: {"body": COMMAND_SENTINEL}),
    )
    _call(MonitorInstanceViewSet, {"post": "push_to_cmdb"}, {"instance_id": "inst-a"})
    assert set(OperationLog.objects.get().detail) == {"instance_id"}
    _assert_secret_absent(COMMAND_SENTINEL)


def _case_remove_orgs(monkeypatch):
    _patch_instance(monkeypatch)
    monkeypatch.setattr(
        "apps.monitor.services.monitor_object.MonitorObjectService.remove_instances_organizations", staticmethod(lambda *args, **kwargs: None)
    )
    _call(MonitorInstanceViewSet, {"post": "instances_remove_organizations"}, {"instance_ids": ["inst-a"], "organizations": [1]})


def _case_add_orgs(monkeypatch):
    _patch_instance(monkeypatch)
    monkeypatch.setattr(
        "apps.monitor.services.monitor_object.MonitorObjectService.add_instances_organizations", staticmethod(lambda *args, **kwargs: None)
    )
    _call(MonitorInstanceViewSet, {"post": "instances_add_organizations"}, {"instance_ids": ["inst-a", "inst-b"], "organizations": [1]})


def _case_set_orgs(monkeypatch):
    _patch_instance(monkeypatch)
    monkeypatch.setattr(
        "apps.monitor.services.monitor_object.MonitorObjectService.set_instances_organizations", staticmethod(lambda *args, **kwargs: None)
    )
    _call(MonitorInstanceViewSet, {"post": "set_instances_organizations"}, {"instance_ids": ["inst-a"], "organizations": [1]})


def _patch_manual(monkeypatch):
    _patch_scope(monkeypatch, "apps.monitor.views.monitor_instance")
    monkeypatch.setattr("apps.monitor.views.manual_collect._ensure_target_organizations", lambda *args, **kwargs: None)
    monkeypatch.setattr("apps.monitor.views.manual_collect._ensure_operate_instances", lambda *args, **kwargs: ["inst-k8s"])


def _case_manual_instance(monkeypatch):
    _patch_manual(monkeypatch)
    monkeypatch.setattr(
        "apps.monitor.services.manual_collect.ManualCollectService.create_manual_collect_instance",
        staticmethod(lambda *args, **kwargs: {"instance_id": "inst-k8s", "install_command": COMMAND_SENTINEL}),
    )
    _call(ManualCollect, {"post": "create_manual_instance"}, {"name": "cluster", "organizations": [1]})
    _assert_secret_absent(COMMAND_SENTINEL)


def _case_flow_asset(monkeypatch):
    _patch_manual(monkeypatch)
    obj = _object("flow-obj")
    monkeypatch.setattr("apps.monitor.services.flow_onboarding.FlowOnboardingService.lock_monitor_object", staticmethod(lambda **kwargs: None))
    monkeypatch.setattr("apps.monitor.services.flow_onboarding.FlowOnboardingService.find_reusable_asset", staticmethod(lambda **kwargs: None))
    monkeypatch.setattr(
        "apps.monitor.services.flow_onboarding.FlowOnboardingService.create_or_bind_asset",
        staticmethod(lambda **kwargs: {"instance_id": "flow-1"}),
    )
    _call(
        ManualCollect,
        {"post": "flow_asset"},
        {"monitor_object_id": obj.id, "protocol": "netflow", "cloud_region_id": 2, "ip": "10.1.0.8", "name": "flow", "organizations": [1]},
    )


def _case_update_flow_asset(monkeypatch):
    _patch_manual(monkeypatch)
    monkeypatch.setattr("apps.monitor.views.manual_collect._validate_existing_flow_instance", lambda instance_id: None)
    monkeypatch.setattr(
        "apps.monitor.services.flow_onboarding.FlowOnboardingService.update_asset", staticmethod(lambda **kwargs: {"instance_id": "flow-1"})
    )
    _call(ManualCollect, {"post": "update_flow_asset"}, {"instance_id": "flow-1", "name": "flow-edit"})


def _case_install_command(monkeypatch):
    _patch_manual(monkeypatch)
    monkeypatch.setattr(
        "apps.monitor.services.manual_collect.ManualCollectService.load_k8s_daemonset_tolerations", staticmethod(lambda instance_id: None)
    )
    monkeypatch.setattr(
        "apps.monitor.services.manual_collect.ManualCollectService.generate_install_command",
        staticmethod(lambda *args, **kwargs: COMMAND_SENTINEL),
    )
    _call(ManualCollect, {"post": "generate_install_command"}, {"instance_id": "inst-k8s", "cloud_region_id": 2})
    _assert_secret_absent(COMMAND_SENTINEL)


def _case_k3s_instance(monkeypatch):
    _patch_scope(monkeypatch, "apps.monitor.views.monitor_instance")
    monkeypatch.setattr("apps.monitor.views.k3s_onboarding._ensure_target_organizations", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        "apps.monitor.services.k3s_onboarding.K3SOnboardingService.create_instance",
        staticmethod(lambda **kwargs: {"yaml": COMMAND_SENTINEL}),
    )
    _call(
        K3SOnboardingViewSet,
        {"post": "create_instance"},
        {"monitor_object_id": 1, "instance_id": "k3s-a", "name": "k3s", "organizations": [1]},
    )
    _assert_secret_absent(COMMAND_SENTINEL)


def _case_k3s_command(monkeypatch):
    _patch_scope(monkeypatch, "apps.monitor.views.monitor_instance")
    monkeypatch.setattr("apps.monitor.views.k3s_onboarding._ensure_operate_instances", lambda *args, **kwargs: ["k3s-a"])
    monkeypatch.setattr(
        "apps.monitor.services.k3s_onboarding.K3SOnboardingService.generate_install_commands",
        staticmethod(lambda **kwargs: {"install_command": COMMAND_SENTINEL, "uninstall_command": COMMAND_SENTINEL}),
    )
    _call(K3SOnboardingViewSet, {"post": "install_command"}, {"instance_id": "k3s-a", "cloud_region_id": 2})
    _assert_secret_absent(COMMAND_SENTINEL)


def _case_create_object(monkeypatch):
    _call(MonitorObjectViewSet, {"post": "create"}, {"name": "obj-new", "display_name": "新对象"})


def _case_update_object(monkeypatch):
    obj = _object("obj-edit")
    _call(MonitorObjectViewSet, {"put": "update"}, {"name": obj.name, "display_name": "改名"}, method="put", pk=obj.id)


def _case_delete_object(monkeypatch):
    obj = _object("obj-del")
    _call(MonitorObjectViewSet, {"delete": "destroy"}, method="delete", pk=obj.id)


def _case_order_object(monkeypatch):
    monkeypatch.setattr("apps.monitor.services.monitor_object.MonitorObjectService.set_object_order", staticmethod(lambda data: None))
    _call(MonitorObjectViewSet, {"post": "order"}, [{"id": 1, "order": 1}])


def _case_visibility(monkeypatch):
    obj = _object("obj-vis")
    monkeypatch.setattr("apps.monitor.services.monitor_object.MonitorObjectService.set_object_visibility", staticmethod(lambda item, visible: None))
    _call(MonitorObjectViewSet, {"post": "visibility"}, {"is_visible": False}, pk=obj.id)


def _case_display_fields(monkeypatch):
    obj = _object("obj-fields")
    monkeypatch.setattr("apps.monitor.views.monitor_object.validate_display_fields", lambda item, fields: ["name"])
    _call(MonitorObjectViewSet, {"post": "display_fields"}, {"display_fields": ["name"]}, pk=obj.id)


def _case_create_object_type(monkeypatch):
    _call(MonitorObjectTypeViewSet, {"post": "create"}, {"id": "type-os", "name": "操作系统"})


def _case_update_object_type(monkeypatch):
    MonitorObjectType.objects.create(id="type-edit", name="旧")
    _call(MonitorObjectTypeViewSet, {"put": "update"}, {"id": "type-edit", "name": "新"}, method="put", pk="type-edit")


def _case_delete_object_type(monkeypatch):
    MonitorObjectType.objects.create(id="type-del", name="删")
    _call(MonitorObjectTypeViewSet, {"delete": "destroy"}, method="delete", pk="type-del")


def _metric_world(name):
    obj = _object(name)
    plugin = _plugin(obj, f"{name}-plug")
    group = MetricGroup.objects.create(monitor_object=obj, monitor_plugin=plugin, name="os", is_pre=False)
    metric = Metric.objects.create(
        monitor_object=obj,
        monitor_plugin=plugin,
        metric_group=group,
        name="cpu",
        display_name="cpu",
        query="up",
        unit="none",
        data_type="Number",
        is_pre=False,
    )
    return obj, plugin, group, metric


def _case_create_metric_group(monkeypatch):
    obj = _object("mg-create")
    plugin = _plugin(obj, "mg-create-plug")
    _call(MetricGroupViewSet, {"post": "create"}, {"monitor_object": obj.id, "monitor_plugin": plugin.id, "name": "net"})


def _case_update_metric_group(monkeypatch):
    _, _, group, _ = _metric_world("mg-update")
    _call(
        MetricGroupViewSet,
        {"put": "update"},
        {"monitor_object": group.monitor_object_id, "monitor_plugin": group.monitor_plugin_id, "name": "net"},
        method="put",
        pk=group.id,
    )


def _case_delete_metric_group(monkeypatch):
    _, _, group, metric = _metric_world("mg-delete")
    metric.delete()
    _call(MetricGroupViewSet, {"delete": "destroy"}, method="delete", pk=group.id)


def _case_order_metric_group(monkeypatch):
    _, _, group, _ = _metric_world("mg-order")
    _call(MetricGroupViewSet, {"post": "set_order"}, [{"id": group.id, "sort_order": 2}])


def _case_create_metric(monkeypatch):
    obj, plugin, group, _ = _metric_world("metric-create")
    _call(
        MetricViewSet,
        {"post": "create"},
        {
            "monitor_object": obj.id,
            "monitor_plugin": plugin.id,
            "metric_group": group.id,
            "name": "mem",
            "display_name": "mem",
            "query": "mem",
            "unit": "none",
            "data_type": "Number",
        },
    )


def _case_update_metric(monkeypatch):
    obj, plugin, group, metric = _metric_world("metric-update")
    _call(
        MetricViewSet,
        {"put": "update"},
        {
            "monitor_object": obj.id,
            "monitor_plugin": plugin.id,
            "metric_group": group.id,
            "name": metric.name,
            "display_name": "cpu2",
            "query": metric.query,
            "unit": "none",
            "data_type": "Number",
        },
        method="put",
        pk=metric.id,
    )


def _case_delete_metric(monkeypatch):
    _, _, _, metric = _metric_world("metric-delete")
    _call(MetricViewSet, {"delete": "destroy"}, method="delete", pk=metric.id)


def _case_batch_delete_metric(monkeypatch):
    _, plugin, _, metric = _metric_world("metric-batch-del")
    _call(MetricViewSet, {"post": "batch_delete"}, {"ids": [metric.id], "monitor_plugin": plugin.id})


def _case_batch_update_metric(monkeypatch):
    _, plugin, _, metric = _metric_world("metric-batch-upd")
    _call(MetricViewSet, {"post": "batch_update"}, {"monitor_plugin": plugin.id, "items": [{"id": metric.id, "display_name": "cpu3"}]})


def _case_import_metric(monkeypatch):
    obj, plugin, _, _ = _metric_world("metric-import")
    monkeypatch.setattr(
        "apps.monitor.views.monitor_metrics.import_metric_catalog",
        lambda **kwargs: {"created": [1], "updated": [], "skipped": [], "dry_run": False, "query": CONFIG_SENTINEL},
    )
    _call(
        MetricViewSet,
        {"post": "import_catalog"},
        {"monitor_plugin": plugin.id, "monitor_object": obj.id, "metrics": [{"name": "cpu", "query": CONFIG_SENTINEL}]},
    )
    _assert_secret_absent(CONFIG_SENTINEL)


def _case_order_metric(monkeypatch):
    _, _, _, metric = _metric_world("metric-order")
    _call(MetricViewSet, {"post": "set_order"}, [{"id": metric.id, "sort_order": 3}])


def _case_create_plugin(monkeypatch):
    obj = _object("plug-new-obj")
    _call(
        MonitorPluginViewSet,
        {"post": "create"},
        {"name": "plug-new", "collector": "Telegraf", "collect_type": "host", "template_id": "tpl-plug-new", "monitor_object": [obj.id]},
    )


def _case_update_plugin(monkeypatch):
    plugin = _plugin(_object("plug-edit-obj"), "plug-edit")
    _call(
        MonitorPluginViewSet,
        {"put": "update"},
        {
            "name": plugin.name,
            "collector": "Telegraf",
            "collect_type": "host",
            "template_id": plugin.template_id,
            "description": "edited",
            "monitor_object": [plugin.monitor_object.get().id],
        },
        method="put",
        pk=plugin.id,
    )


def _case_delete_plugin(monkeypatch):
    plugin = _plugin(_object("plug-del-obj"), "plug-del", template_type="api")
    monkeypatch.setattr(
        "apps.monitor.services.policy_group.PolicyGroupService.retire_policies_for_plugins", staticmethod(lambda *args, **kwargs: None)
    )
    _call(MonitorPluginViewSet, {"delete": "destroy"}, method="delete", pk=plugin.id)


def _case_import_plugin(monkeypatch):
    monkeypatch.setattr("apps.monitor.services.plugin.MonitorPluginService.import_monitor_plugin", staticmethod(lambda data: None))
    _call(MonitorPluginViewSet, {"post": "import_monitor_object"}, {"name": "imported", "content": CONFIG_SENTINEL})
    _assert_secret_absent(CONFIG_SENTINEL)


def _case_restore_plugin(monkeypatch):
    _patch_scope(monkeypatch, "apps.monitor.utils.actor_context")
    plugin = _plugin(_object("plug-restore-obj"), "plug-restore")
    monkeypatch.setattr("apps.node_mgmt.utils.package_permission.require_collector_pack_write", lambda request: None)
    monkeypatch.setattr(
        "apps.node_mgmt.services.collector_release.service.CollectorReleaseService.restore_builtin",
        staticmethod(lambda *args, **kwargs: {"script": CONFIG_SENTINEL}),
    )
    _call(MonitorPluginViewSet, {"post": "restore_builtin"}, {}, pk=plugin.id)
    _assert_secret_absent(CONFIG_SENTINEL)


def _case_collect_template(monkeypatch):
    plugin = _plugin(_object("plug-snmp-obj"), "plug-snmp", template_type="snmp")
    monkeypatch.setattr(
        "apps.monitor.services.custom_snmp_plugin.CustomSnmpPluginService.update_collect_template",
        staticmethod(lambda plugin, content: {"content": TEMPLATE_SENTINEL}),
    )
    request = factory.put("/monitor/test/", {"content": TEMPLATE_SENTINEL}, format="json")
    user = SimpleNamespace(username="ops", domain="domain.com", locale="zh", is_superuser=True, is_authenticated=True, id=1, pk=1, group_list=[1])
    force_authenticate(request, user=user)
    request.user = user
    _ok(MonitorPluginViewSet.as_view({"put": "collect_template"})(request, pk=plugin.id))
    _assert_secret_absent(TEMPLATE_SENTINEL)


def _patch_condition(monkeypatch):
    _patch_scope(monkeypatch, "apps.monitor.views.monitor_condition")
    monkeypatch.setattr("apps.monitor.views.monitor_condition.validate_assignable_organizations", lambda *args, **kwargs: None)
    monkeypatch.setattr(MonitorConditionViewSet, "get_queryset", lambda self: MonitorCondition.objects.all())


def _case_create_condition(monkeypatch):
    _patch_condition(monkeypatch)
    _call(MonitorConditionViewSet, {"post": "create"}, {"name": "cond-new", "condition": {"field": "ip"}, "organizations": [1]})


def _case_update_condition(monkeypatch):
    _patch_condition(monkeypatch)
    condition = MonitorCondition.objects.create(name="cond-edit", condition={})
    _call(
        MonitorConditionViewSet,
        {"put": "update"},
        {"name": "cond-edit", "condition": {"field": "host"}, "organizations": [1]},
        method="put",
        pk=condition.id,
    )


def _case_delete_condition(monkeypatch):
    _patch_condition(monkeypatch)
    condition = MonitorCondition.objects.create(name="cond-del", condition={})
    _call(MonitorConditionViewSet, {"delete": "destroy"}, method="delete", pk=condition.id)


def _patch_rule(monkeypatch):
    monkeypatch.setattr(
        "apps.monitor.views.organization_rule._build_actor_context",
        lambda request: {"username": "ops", "is_superuser": True, "current_team": 1, "data_scope": _scope()},
    )
    monkeypatch.setattr("apps.monitor.views.organization_rule._validate_rule_payload", lambda *args, **kwargs: None)
    monkeypatch.setattr(MonitorObjectOrganizationRuleViewSet, "get_queryset", lambda self: MonitorObjectOrganizationRule.objects.all())


def _case_create_rule(monkeypatch):
    _patch_rule(monkeypatch)
    obj = _object("rule-create")
    _call(MonitorObjectOrganizationRuleViewSet, {"post": "create"}, {"monitor_object": obj.id, "name": "规则", "organizations": [1], "rule": {}})


def _case_update_rule(monkeypatch):
    _patch_rule(monkeypatch)
    obj = _object("rule-update")
    rule = MonitorObjectOrganizationRule.objects.create(monitor_object=obj, name="旧规则", organizations=[1], rule={})
    _call(
        MonitorObjectOrganizationRuleViewSet,
        {"put": "update"},
        {"monitor_object": obj.id, "name": "新规则", "organizations": [1], "rule": {"x": 1}},
        method="put",
        pk=rule.id,
    )


def _case_delete_rule(monkeypatch):
    _patch_rule(monkeypatch)
    obj = _object("rule-delete")
    rule = MonitorObjectOrganizationRule.objects.create(monitor_object=obj, name="删规则", organizations=[1], rule={})
    monkeypatch.setattr("apps.monitor.services.organization_rule.OrganizationRule.del_organization_rule", staticmethod(lambda **kwargs: None))
    _call(MonitorObjectOrganizationRuleViewSet, {"delete": "destroy"}, method="delete", pk=rule.id)


CASES = [
    ("create_group", "create", "新建策略组", _case_create_group),
    ("update_notice", "update", "修改策略组通知", _case_update_notice),
    ("copy_group", "create", "复制策略组", _case_copy_group),
    ("set_default", "update", "设置默认策略组", _case_set_default),
    ("create_standalone", "create", "新建独立策略", _case_create_standalone),
    ("create_policy", "create", "新增策略", _case_create_policy),
    ("update_policy", "update", "编辑策略", _case_update_policy),
    ("delete_policy", "delete", "删除策略", _case_delete_policy),
    ("batch_delete_policy", "delete", "批量删除策略: 1 个", _case_batch_delete_policy),
    ("save_template", "create", "保存策略模板", _case_save_template),
    ("update_template", "update", "编辑策略模板", _case_update_template),
    ("import_template", "create", "导入策略模板", _case_import_template),
    ("bulk_delete_templates", "delete", "批量删除策略模板: 1 个", _case_bulk_delete_templates),
    ("bulk_create_from_templates", "create", "从模板批量创建策略: 1 个", _case_bulk_create_from_templates),
    ("create_integration", "create", "创建监控接入", _case_create_integration),
    ("update_collect_config", "update", "修改采集配置", _case_update_collect_config),
    ("update_template_configs", "update", "按模板更新采集配置", _case_update_template_configs),
    ("remove_instance", "delete", "删除监控实例", _case_remove_instance),
    ("update_instance", "update", "编辑监控实例", _case_update_instance),
    ("unbind_plugin", "update", "解绑监控插件", _case_unbind),
    ("reassign_node", "update", "调整采集节点", _case_reassign),
    ("clear_collector", "delete", "清理已移除采集器", _case_clear_collector),
    ("remove_orgs", "update", "修改实例组织", _case_remove_orgs),
    ("add_orgs", "update", "修改实例组织", _case_add_orgs),
    ("set_orgs", "update", "修改实例组织", _case_set_orgs),
    ("manual_instance", "create", "新建集群采集实例", _case_manual_instance),
    ("flow_asset", "create", "新建流量资产", _case_flow_asset),
    ("update_flow_asset", "update", "编辑流量资产", _case_update_flow_asset),
    ("install_command", "execute", "生成集群安装命令", _case_install_command),
    ("k3s_instance", "create", "新建集群采集实例", _case_k3s_instance),
    ("k3s_command", "execute", "生成集群安装命令", _case_k3s_command),
    ("create_object", "create", "新增监控对象", _case_create_object),
    ("update_object", "update", "编辑监控对象", _case_update_object),
    ("delete_object", "delete", "删除监控对象", _case_delete_object),
    ("order_object", "update", "调整监控对象顺序", _case_order_object),
    ("visibility", "update", "修改监控对象可见性", _case_visibility),
    ("display_fields", "update", "修改对象展示字段", _case_display_fields),
    ("create_object_type", "create", "新增监控对象类型", _case_create_object_type),
    ("update_object_type", "update", "编辑监控对象类型", _case_update_object_type),
    ("delete_object_type", "delete", "删除监控对象类型", _case_delete_object_type),
    ("create_metric_group", "create", "新增指标分组", _case_create_metric_group),
    ("update_metric_group", "update", "编辑指标分组", _case_update_metric_group),
    ("delete_metric_group", "delete", "删除指标分组", _case_delete_metric_group),
    ("order_metric_group", "update", "调整指标分组顺序", _case_order_metric_group),
    ("create_metric", "create", "新增指标", _case_create_metric),
    ("update_metric", "update", "编辑指标", _case_update_metric),
    ("delete_metric", "delete", "删除指标", _case_delete_metric),
    ("batch_delete_metric", "delete", "批量删除指标: 1 个", _case_batch_delete_metric),
    ("batch_update_metric", "update", "批量更新指标: 1 个", _case_batch_update_metric),
    ("import_metric", "create", "导入指标", _case_import_metric),
    ("order_metric", "update", "调整指标顺序", _case_order_metric),
    ("create_plugin", "create", "新增监控插件", _case_create_plugin),
    ("update_plugin", "update", "编辑监控插件", _case_update_plugin),
    ("delete_plugin", "delete", "删除监控插件", _case_delete_plugin),
    ("import_plugin", "create", "导入监控插件", _case_import_plugin),
    ("restore_plugin", "update", "恢复内置插件", _case_restore_plugin),
    ("collect_template", "update", "保存采集模板", _case_collect_template),
    ("create_condition", "create", "新增监控条件", _case_create_condition),
    ("update_condition", "update", "编辑监控条件", _case_update_condition),
    ("delete_condition", "delete", "删除监控条件", _case_delete_condition),
    ("create_rule", "create", "新增组织规则", _case_create_rule),
    ("update_rule", "update", "编辑组织规则", _case_update_rule),
    ("delete_rule", "delete", "删除组织规则", _case_delete_rule),
]


@pytest.mark.parametrize(("case_name", "action", "summary", "runner"), CASES, ids=[item[0] for item in CASES])
def test_page_entry_writes_one_operation_log(case_name, action, summary, runner, monkeypatch):
    del case_name
    runner(monkeypatch)
    rows = list(OperationLog.objects.all())
    assert len(rows) == 1, [(row.app, row.action_type, row.summary) for row in rows]
    row = rows[0]
    assert row.app == "monitor"
    assert row.action_type == action
    assert row.summary == summary
    assert row.outcome == OperationLog.OUTCOME_SUCCESS


def test_policy_group_enable_keeps_original_summary_and_one_row(monkeypatch):
    _patch_scope(monkeypatch, "apps.monitor.views.policy_group")
    group = _group(_object("pg-enable"), "生效组")
    monkeypatch.setattr(PolicyGroupService, "update_enable", lambda *args, **kwargs: None)
    _call(PolicyGroupViewSet, {"post": "update_enable"}, {"group_id": group.id, "enable": True})
    rows = list(OperationLog.objects.all())
    assert len(rows) == 1
    assert rows[0].summary == "策略组生效"
    assert rows[0].action_type == "update"
    assert rows[0].app == "monitor"


def test_collect_detect_keeps_original_summary_and_one_row(monkeypatch):
    task = SimpleNamespace(id=41, collector="Telegraf", collect_type="host", monitor_plugin_id=1, monitor_object_id=1, node_id="n1", status="pending")
    monkeypatch.setattr("apps.monitor.views.collect_detect._ensure_collect_detect_access", lambda request, payload: {"current_team": 1})
    monkeypatch.setattr("apps.monitor.services.collect_detect.CollectDetectService.create_task", staticmethod(lambda *args, **kwargs: task))
    view = CollectDetectViewSet()
    view.action = "create"
    view.format_kwarg = None
    request = _request("post", "/monitor/test/", {"monitor_object_id": 1})
    view.request = request
    _ok(view.create(request))
    rows = list(OperationLog.objects.all())
    assert len(rows) == 1
    assert rows[0].summary == "执行采集探测: Telegraf/host"
    assert rows[0].action_type == "execute"


@pytest.mark.parametrize("case_name", ["preview", "dry_run", "column_preference"])
def test_query_entries_write_no_operation_log(case_name, monkeypatch):
    if case_name == "preview":
        _quiet_policy(monkeypatch)
        monkeypatch.setattr(
            "apps.monitor.services.policy_dry_run.PolicyDryRunService.authorize_preview_payload", staticmethod(lambda *args, **kwargs: None)
        )
        monkeypatch.setattr("apps.monitor.services.policy_preview.PolicyPreviewService.preview", lambda self: {"expr": CONFIG_SENTINEL})
        _call(MonitorPolicyViewSet, {"post": "preview"}, {"monitor_object": 1})
    elif case_name == "dry_run":
        _quiet_policy(monkeypatch)
        monkeypatch.setattr("apps.monitor.services.policy_dry_run.PolicyDryRunService.run", lambda self: {"result": CONFIG_SENTINEL})
        _call(MonitorPolicyViewSet, {"post": "dry_run"}, {"monitor_object": 1})
    else:
        obj = _object("pref-obj")
        monkeypatch.setattr(
            "apps.monitor.views.monitor_object.UserHabit.objects.filter",
            lambda *args, **kwargs: SimpleNamespace(first=lambda: None),
        )
        _call(MonitorObjectViewSet, {"get": "view_column_preference"}, method="get", pk=obj.id)
    assert OperationLog.objects.count() == 0


def test_metric_import_dry_run_writes_no_operation_log(monkeypatch):
    obj, plugin, _, _ = _metric_world("metric-dry")
    monkeypatch.setattr(
        "apps.monitor.views.monitor_metrics.import_metric_catalog",
        lambda **kwargs: {"created": [], "updated": [], "skipped": [], "dry_run": True},
    )
    _call(
        MetricViewSet,
        {"post": "import_catalog"},
        {"monitor_plugin": plugin.id, "monitor_object": obj.id, "metrics": [{"name": "cpu"}], "dry_run": True},
    )
    assert OperationLog.objects.count() == 0


def test_template_export_writes_no_operation_log(monkeypatch):
    _quiet_policy(monkeypatch)
    monkeypatch.setattr(PolicyService, "export_archive", staticmethod(lambda keys, organization: io.BytesIO(b"zip")))
    response = MonitorPolicyViewSet.as_view({"post": "export_templates"})(_request("post", "/monitor/test/", {"keys": ["builtin-cpu"]}))
    if hasattr(response, "render"):
        response.render()
    assert response.status_code == 200
    assert OperationLog.objects.count() == 0
