"""日志页面写入口：恰好一条操作日志，查询入口不写。"""

from types import SimpleNamespace

import pytest
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.viewsets import ModelViewSet

from apps.log.models.log_group import LogGroup, SearchCondition
from apps.log.models.policy import Policy
from apps.log.views.collect_config import CollectConfigViewSet, CollectInstanceViewSet
from apps.log.views.extractor import LogExtractorViewSet
from apps.log.views.k8s_collect import K8sCollectViewSet
from apps.log.views.log_group import LogGroupViewSet
from apps.log.views.policy import PolicyViewSet
from apps.log.views.search import SearchConditionViewSet
from apps.system_mgmt.models.operation_log import OperationLog

pytestmark = pytest.mark.django_db
factory = APIRequestFactory()

CONFIG_SENTINEL = "log-page-config-sentinel-9f3a"
COMMAND_SENTINEL = "log-page-command-sentinel-9f3a"
QUERY_SENTINEL = "log-query-sentinel-9f3a"


def _request(method, path, data=None):
    caller = getattr(factory, method)
    if method in {"get", "delete"}:
        request = caller(path, data or {})
    else:
        request = caller(path, {} if data is None else data, format="json")
    user = SimpleNamespace(username="ops", domain="domain.com", locale="zh", is_superuser=True, is_authenticated=True, id=1, pk=1, group_list=[1])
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
    return _ok(view.as_view(actions)(_request(method, "/log/test/", data), **kwargs))


def _instance():
    return SimpleNamespace(id="inst-1", collect_type_id=1, name="web")


def _patch_collect(monkeypatch):
    instance = _instance()
    monkeypatch.setattr(
        CollectInstanceViewSet,
        "_authorize_instances",
        lambda self, request, ids, **kwargs: ([instance], None),
    )
    monkeypatch.setattr(CollectInstanceViewSet, "_authorize_target_organizations", lambda *args, **kwargs: None)
    monkeypatch.setattr(CollectInstanceViewSet, "_extract_batch_instance_organizations", lambda self, data: [1])
    return instance


def _assert_absent(sentinel):
    row = OperationLog.objects.get()
    assert sentinel not in f"{row.summary} {row.detail}"


def _case_batch_create(monkeypatch):
    _patch_collect(monkeypatch)
    monkeypatch.setattr("apps.log.services.collect_type.CollectTypeService.batch_create_collect_configs", staticmethod(lambda data: None))
    _call(
        CollectInstanceViewSet,
        {"post": "batch_create"},
        {"collect_type_id": 1, "instances": [{"name": "a"}], "configs": [{"content": CONFIG_SENTINEL}]},
    )
    _assert_absent(CONFIG_SENTINEL)


def _case_remove(monkeypatch):
    _patch_collect(monkeypatch)
    _call(CollectInstanceViewSet, {"post": "remove_collect_instance"}, {"instance_ids": ["inst-1"]})


def _case_clear(monkeypatch):
    _patch_collect(monkeypatch)
    monkeypatch.setattr("apps.log.services.collector_node_exit.LogCollectorNodeExit.clear", staticmethod(lambda instance_id: None))
    _call(CollectInstanceViewSet, {"post": "clear_removed_collector"}, {"instance_id": "inst-1"})


def _case_reassign(monkeypatch):
    _patch_collect(monkeypatch)
    scope = SimpleNamespace(username="ops", domain="domain.com", current_team=1, include_children=False, is_superuser=True)
    monkeypatch.setattr("apps.log.services.access_scope.LogAccessScopeService.get_data_scope", staticmethod(lambda request: scope))
    monkeypatch.setattr("apps.log.services.collector_node_exit.LogCollectorNodeExit.reassign", staticmethod(lambda *args, **kwargs: None))
    _call(CollectInstanceViewSet, {"post": "reassign_collector_node"}, {"instance_id": "inst-1", "node_id": "node-1"})


def _case_instance_update(monkeypatch):
    _patch_collect(monkeypatch)
    monkeypatch.setattr("apps.log.services.collect_type.CollectTypeService.update_instance", staticmethod(lambda *args, **kwargs: None))
    _call(CollectInstanceViewSet, {"post": "instance_update"}, {"instance_id": "inst-1", "name": "web"})


def _case_set_orgs(monkeypatch):
    _patch_collect(monkeypatch)
    monkeypatch.setattr("apps.log.services.collect_type.CollectTypeService.set_instances_organizations", staticmethod(lambda *args, **kwargs: None))
    _call(CollectInstanceViewSet, {"post": "set_organizations"}, {"instance_ids": ["inst-1"], "organizations": [1]})


def _case_update_config(monkeypatch):
    _patch_collect(monkeypatch)
    monkeypatch.setattr(CollectConfigViewSet, "_validate_update_config_targets", lambda *args, **kwargs: None)
    monkeypatch.setattr("apps.log.services.collect_type.CollectTypeService.update_instance_config_v2", staticmethod(lambda *args, **kwargs: None))
    _call(
        CollectConfigViewSet,
        {"post": "update_instance_collect_config"},
        {"instance_id": "inst-1", "collect_type_id": 1, "child": {"id": "cfg", "content": CONFIG_SENTINEL}},
    )
    _assert_absent(CONFIG_SENTINEL)


def _case_k8s_instance(monkeypatch):
    _patch_collect(monkeypatch)
    monkeypatch.setattr(
        "apps.log.services.k8s_collect.K8sLogCollectService.create_k8s_collect_instance",
        staticmethod(lambda data: {"instance_id": "k8s-1", "command": COMMAND_SENTINEL}),
    )
    _call(K8sCollectViewSet, {"post": "create_instance"}, {"name": "cluster", "organizations": [1], "collect_type_id": 1})
    _assert_absent(COMMAND_SENTINEL)


def _case_k8s_command(monkeypatch):
    _patch_collect(monkeypatch)
    monkeypatch.setattr(
        "apps.log.services.k8s_collect.K8sLogCollectService.generate_install_command", staticmethod(lambda *args, **kwargs: COMMAND_SENTINEL)
    )
    _call(K8sCollectViewSet, {"post": "generate_install_command"}, {"instance_id": "inst-1", "cloud_region_id": 2})
    _assert_absent(COMMAND_SENTINEL)


def _case_k8s_setting(monkeypatch):
    _patch_collect(monkeypatch)
    monkeypatch.setattr(
        "apps.log.services.k8s_collect.K8sLogCollectService.save_setting",
        staticmethod(lambda instance_id, data: {"namespaces": CONFIG_SENTINEL}),
    )
    monkeypatch.setattr(
        "apps.log.services.k8s_collect.K8sLogCollectService.generate_install_command", staticmethod(lambda *args, **kwargs: COMMAND_SENTINEL)
    )
    _call(K8sCollectViewSet, {"post": "collect_setting"}, {"instance_id": "inst-1", "cloud_region_id": 2})
    _assert_absent(COMMAND_SENTINEL)
    _assert_absent(CONFIG_SENTINEL)


def _case_create_group(monkeypatch):
    monkeypatch.setattr(LogGroupViewSet, "_authorize_write", lambda *args, **kwargs: None)
    monkeypatch.setattr("apps.log.services.access_scope.LogAccessScopeService.validate_organizations", staticmethod(lambda *args, **kwargs: None))
    _call(LogGroupViewSet, {"post": "create"}, {"id": "group-1", "name": "应用日志", "organizations": [1]})


def _case_update_group(monkeypatch):
    LogGroup.objects.create(id="group-2", name="旧分组")
    monkeypatch.setattr(LogGroupViewSet, "get_queryset", lambda self: LogGroup.objects.all())
    monkeypatch.setattr(LogGroupViewSet, "_authorize_write", lambda *args, **kwargs: None)
    _call(LogGroupViewSet, {"put": "update"}, {"id": "group-2", "name": "新分组"}, method="put", pk="group-2")


def _case_delete_group(monkeypatch):
    LogGroup.objects.create(id="group-3", name="删分组")
    monkeypatch.setattr(LogGroupViewSet, "get_queryset", lambda self: LogGroup.objects.all())
    monkeypatch.setattr(LogGroupViewSet, "_authorize_write", lambda *args, **kwargs: None)
    _call(LogGroupViewSet, {"delete": "destroy"}, method="delete", pk="group-3")


def _case_create_condition(monkeypatch):
    monkeypatch.setattr("apps.log.views.search.get_current_team", lambda request: "1")
    monkeypatch.setattr("apps.log.services.access_scope.LogAccessScopeService.resolve_scope", staticmethod(lambda request, groups: None))
    _call(SearchConditionViewSet, {"post": "create"}, {"name": "错误日志", "condition": {"query": QUERY_SENTINEL, "log_groups": []}})
    _assert_absent(QUERY_SENTINEL)


def _case_update_condition(monkeypatch):
    monkeypatch.setattr("apps.log.views.search.get_current_team", lambda request: "1")
    condition = SearchCondition.objects.create(name="旧条件", condition={"query": QUERY_SENTINEL, "log_groups": []}, organization=1)
    monkeypatch.setattr(SearchConditionViewSet, "get_queryset", lambda self: SearchCondition.objects.all())
    monkeypatch.setattr("apps.log.services.access_scope.LogAccessScopeService.resolve_scope", staticmethod(lambda request, groups: None))
    _call(
        SearchConditionViewSet,
        {"put": "update"},
        {"name": "新条件", "condition": {"query": QUERY_SENTINEL, "log_groups": []}},
        method="put",
        pk=condition.id,
    )
    _assert_absent(QUERY_SENTINEL)


def _case_delete_condition(monkeypatch):
    monkeypatch.setattr("apps.log.views.search.get_current_team", lambda request: "1")
    condition = SearchCondition.objects.create(name="删条件", condition={}, organization=1)
    monkeypatch.setattr(SearchConditionViewSet, "get_queryset", lambda self: SearchCondition.objects.all())
    _call(SearchConditionViewSet, {"delete": "destroy"}, method="delete", pk=condition.id)


def _policy():
    return Policy.objects.create(name="策略", alert_type="keyword", alert_name="告警", alert_level="warning")


def _quiet_policy(monkeypatch):
    monkeypatch.setattr(PolicyViewSet, "get_queryset", lambda self: Policy.objects.all())
    monkeypatch.setattr(PolicyViewSet, "_authorize_policy", lambda *args, **kwargs: None)
    monkeypatch.setattr(PolicyViewSet, "_authorize_target_organizations", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        PolicyViewSet, "_validate_organizations_payload", lambda self, organizations, required=False: (list(organizations or [1]), None)
    )
    monkeypatch.setattr(PolicyViewSet, "update_or_create_task", lambda *args, **kwargs: None)
    monkeypatch.setattr(PolicyViewSet, "_refresh_response_data", lambda self, response, instance: response)


def _case_create_policy(monkeypatch):
    _quiet_policy(monkeypatch)
    policy = _policy()

    def _create(self, request, *args, **kwargs):
        return Response({"id": policy.id, "name": policy.name}, status=201)

    monkeypatch.setattr(ModelViewSet, "create", _create)
    _call(PolicyViewSet, {"post": "create"}, {"name": "策略", "organizations": [1]})


def _case_update_policy(monkeypatch):
    _quiet_policy(monkeypatch)
    policy = _policy()

    def _update(self, request, *args, **kwargs):
        return Response({"id": policy.id, "name": policy.name}, status=200)

    monkeypatch.setattr(ModelViewSet, "update", _update)
    _call(PolicyViewSet, {"put": "update"}, {"name": "策略"}, method="put", pk=policy.id)


def _case_delete_policy(monkeypatch):
    _quiet_policy(monkeypatch)
    policy = _policy()
    _call(PolicyViewSet, {"delete": "destroy"}, method="delete", pk=policy.id)


def _case_enable_policy(monkeypatch):
    _quiet_policy(monkeypatch)
    policy = _policy()

    class _Task:
        enabled = False

        def save(self):
            self.enabled = True

    monkeypatch.setattr("apps.log.views.policy.PeriodicTask.objects.get", lambda **kwargs: _Task())
    _call(PolicyViewSet, {"post": "enable"}, {"enabled": True}, pk=policy.id)


def _case_disable_policy(monkeypatch):
    _quiet_policy(monkeypatch)
    policy = _policy()

    class _Task:
        enabled = True

        def save(self):
            self.enabled = False

    monkeypatch.setattr("apps.log.views.policy.PeriodicTask.objects.get", lambda **kwargs: _Task())
    _call(PolicyViewSet, {"post": "enable"}, {"enabled": False}, pk=policy.id)


CASES = [
    ("batch_create", "create", "新建日志采集实例", _case_batch_create),
    ("remove", "delete", "移除日志采集实例", _case_remove),
    ("clear", "delete", "清理已移除采集器", _case_clear),
    ("reassign", "update", "调整采集节点", _case_reassign),
    ("instance_update", "update", "编辑日志采集实例", _case_instance_update),
    ("set_orgs", "update", "修改采集实例组织", _case_set_orgs),
    ("update_config", "update", "修改日志采集配置", _case_update_config),
    ("create_group", "create", "新增日志分组", _case_create_group),
    ("update_group", "update", "编辑日志分组", _case_update_group),
    ("delete_group", "delete", "删除日志分组", _case_delete_group),
    ("create_condition", "create", "新增搜索条件", _case_create_condition),
    ("update_condition", "update", "编辑搜索条件", _case_update_condition),
    ("delete_condition", "delete", "删除搜索条件", _case_delete_condition),
    ("create_policy", "create", "新增日志策略", _case_create_policy),
    ("update_policy", "update", "编辑日志策略", _case_update_policy),
    ("delete_policy", "delete", "删除日志策略", _case_delete_policy),
    ("enable_policy", "execute", "启用日志策略", _case_enable_policy),
    ("disable_policy", "execute", "停用日志策略", _case_disable_policy),
    ("k8s_instance", "create", "新建日志 Kubernetes 采集实例", _case_k8s_instance),
    ("k8s_setting", "update", "保存日志 Kubernetes 采集范围", _case_k8s_setting),
    ("k8s_command", "execute", "生成日志采集安装命令", _case_k8s_command),
]


@pytest.mark.parametrize(("case_name", "action", "summary", "runner"), CASES, ids=[item[0] for item in CASES])
def test_page_entry_writes_one_operation_log(case_name, action, summary, runner, monkeypatch):
    del case_name
    runner(monkeypatch)
    rows = list(OperationLog.objects.all())
    assert len(rows) == 1, [(row.app, row.action_type, row.summary) for row in rows]
    row = rows[0]
    assert row.app == "log"
    assert row.action_type == action
    assert row.summary == summary
    assert row.outcome == OperationLog.OUTCOME_SUCCESS


def test_extractor_create_keeps_original_summary_and_one_row(monkeypatch):
    rule = SimpleNamespace(pk=3, name="解析")
    monkeypatch.setattr(LogExtractorViewSet, "_authorize_scope", lambda self, request, data, permission: (SimpleNamespace(id="inst-1"), None))

    class _Serializer:
        def __init__(self, data=None, context=None):
            self.validated_data = {"name": "解析"}

        def is_valid(self, raise_exception=False):
            return True

    monkeypatch.setattr("apps.log.views.extractor.LogExtractorSerializer", _Serializer)
    monkeypatch.setattr("apps.log.views.extractor.create_rule", lambda *args, **kwargs: (rule, 2))
    monkeypatch.setattr(LogExtractorViewSet, "_scope_log", lambda self, instance, collect_type: "instance=inst-1")
    monkeypatch.setattr(LogExtractorViewSet, "_payload", lambda self, rule, generation: {"id": rule.pk})
    _call(LogExtractorViewSet, {"post": "create"}, {"name": "解析"})
    rows = list(OperationLog.objects.all())
    assert len(rows) == 1
    assert rows[0].summary == "新增日志提取器: instance=inst-1, rule=3, name=解析, generation=2"
    assert rows[0].action_type == "create"
    assert rows[0].app == "log"


@pytest.mark.parametrize("case_name", ["collect_status", "dry_run", "k8s_setting_get"])
def test_query_entries_write_no_operation_log(case_name, monkeypatch):
    if case_name == "collect_status":
        _patch_collect(monkeypatch)
        monkeypatch.setattr("apps.log.views.collect_config.build_collect_instance_status", lambda instance: {"status": "ok"})
        _call(CollectInstanceViewSet, {"post": "collect_status"}, {"instance_id": "inst-1"})
    elif case_name == "dry_run":
        monkeypatch.setattr("apps.log.views.policy.LogPolicyDryRunService.run", lambda self: {"expr": QUERY_SENTINEL})
        monkeypatch.setattr("apps.log.views.policy.is_dry_run_response", lambda result: False)
        _call(PolicyViewSet, {"post": "dry_run"}, {"name": "试算"})
    else:
        _patch_collect(monkeypatch)
        monkeypatch.setattr(
            "apps.log.services.k8s_collect.K8sLogCollectService.get_setting", staticmethod(lambda instance_id: {"command": COMMAND_SENTINEL})
        )
        _call(K8sCollectViewSet, {"get": "collect_setting"}, {"instance_id": "inst-1"}, method="get")
    assert OperationLog.objects.count() == 0
