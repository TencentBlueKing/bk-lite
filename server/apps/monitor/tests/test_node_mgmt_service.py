"""InstanceConfigService 规格测试。

聚焦节点选择校验、默认分组指标、实例属性同步、采集配置内容读取、授权助手。
NodeMgmt RPC / 权限规则为外部边界，mock。
"""

import pytest

from apps.core.exceptions.base_app_exception import BaseAppException, UnauthorizedException
from apps.core.utils.current_team_scope import CurrentTeamDataScope
from apps.monitor.constants.permission import PermissionConstants  # noqa: F401
from apps.monitor.models import CollectConfig, Metric
from apps.monitor.models.monitor_metrics import MetricGroup
from apps.monitor.models.monitor_object import MonitorInstance, MonitorInstanceOrganization, MonitorObject
from apps.monitor.models.plugin import MonitorPlugin
from apps.monitor.services.node_mgmt import InstanceConfigService

pytestmark = pytest.mark.django_db
SVC = InstanceConfigService


def _actor_context(*, teams=(1,), is_superuser=True):
    scope = CurrentTeamDataScope(
        current_team=1,
        data_team_ids=frozenset(teams),
        include_children=False,
        username="admin",
        domain="domain.com",
        is_superuser=is_superuser,
    )
    return {
        "username": scope.username,
        "domain": scope.domain,
        "current_team": scope.current_team,
        "include_children": scope.include_children,
        "is_superuser": scope.is_superuser,
        "data_scope": scope,
    }


class TestPermissionDataHelpers:
    def test_build_permission_data(self):
        ctx = {"username": "u", "domain": "d", "current_team": 1, "include_children": True}
        out = SVC._build_permission_data(ctx)
        assert out == {"username": "u", "domain": "d", "current_team": 1, "include_children": True}

    def test_build_actor_user(self):
        user = SVC._build_actor_user({"username": "u", "domain": "d"})
        assert user.username == "u" and user.domain == "d"


class TestGetPluginNodeSelector:
    def test_empty_id_returns_empty(self):
        assert SVC._get_plugin_node_selector(None) == {}

    def test_missing_plugin_raises(self):
        with pytest.raises(BaseAppException):
            SVC._get_plugin_node_selector(999999)

    def test_normalizes_selector(self):
        plugin = MonitorPlugin.objects.create(name="NSPlugin", node_selector={"is_container": True})
        assert SVC._get_plugin_node_selector(plugin.id) == {"is_container": True}


class TestValidateNodesAgainstSelector:
    def test_no_selector_noop(self):
        assert SVC._validate_nodes_against_selector([{"id": 1}], {}) is None

    def test_container_required_rejects_non_container(self):
        nodes = [{"id": "n1", "node_type": "host"}]
        with pytest.raises(BaseAppException):
            SVC._validate_nodes_against_selector(nodes, {"is_container": True})

    def test_container_required_accepts_container(self):
        from apps.node_mgmt.constants.controller import ControllerConstants

        nodes = [{"id": "n1", "node_type": ControllerConstants.NODE_TYPE_CONTAINER}]
        assert SVC._validate_nodes_against_selector(nodes, {"is_container": True}) is None


class TestSanitizeInstancesForOnboarding:
    def test_keeps_only_authorized_node_data_as_trusted_context(self, monkeypatch):
        class NodeClient:
            @staticmethod
            def get_authorized_nodes_by_ids(node_ids, permission_data):
                assert node_ids == ["node-a"]
                return [
                    {
                        "id": "node-a",
                        "name": "北京节点",
                        "ip": "10.0.0.1",
                        "organization_ids": [1],
                    }
                ]

        monkeypatch.setattr("apps.monitor.services.node_mgmt.NodeMgmt", NodeClient)
        result = SVC._sanitize_instances_for_onboarding(
            [{"instance_name": "probe", "node_ids": ["node-a"], "probe_nodes": ["伪造节点"]}],
            _actor_context(),
        )

        assert result[0]["_trusted_nodes"] == [
            {
                "id": "node-a",
                "name": "北京节点",
                "ip": "10.0.0.1",
                "organization_ids": [1],
            }
        ]
        assert result[0]["group_ids"] == [1]

    def _patch_node(self, monkeypatch, organization_ids):
        class NodeClient:
            @staticmethod
            def get_authorized_nodes_by_ids(node_ids, permission_data):
                assert node_ids == ["node-a"]
                return [
                    {
                        "id": "node-a",
                        "name": "北京节点",
                        "ip": "10.0.0.1",
                        "organization_ids": list(organization_ids),
                    }
                ]

        monkeypatch.setattr("apps.monitor.services.node_mgmt.NodeMgmt", NodeClient)

    def _sanitize(self, group_ids, teams, organization_ids=(1, 3)):
        instance = {"instance_name": "probe", "node_ids": ["node-a"]}
        if group_ids is not None:
            instance["group_ids"] = group_ids
        return SVC._sanitize_instances_for_onboarding([instance], _actor_context(teams=teams))

    def test_keeps_submitted_parent_and_child_organizations(self, monkeypatch):
        self._patch_node(monkeypatch, [1, 3])
        result = self._sanitize([1, 6], teams=(1, 6))

        assert result[0]["group_ids"] == [1, 6]
        assert result[0]["_trusted_nodes"][0]["organization_ids"] == [1, 3]

    def test_keeps_submitted_child_organization_only(self, monkeypatch):
        self._patch_node(monkeypatch, [1, 3])
        result = self._sanitize([6], teams=(1, 6))

        assert result[0]["group_ids"] == [6]

    def test_rejects_submitted_organization_outside_scope(self, monkeypatch):
        self._patch_node(monkeypatch, [1, 3])

        with pytest.raises(UnauthorizedException, match="实例组织超出当前组织授权范围"):
            self._sanitize([1, 6], teams=(1,))

    def test_rejects_unknown_submitted_organization(self, monkeypatch):
        self._patch_node(monkeypatch, [1, 3])

        with pytest.raises(UnauthorizedException, match="实例组织超出当前组织授权范围"):
            self._sanitize([99], teams=(1, 6))
        with pytest.raises(UnauthorizedException, match="实例组织超出当前组织授权范围"):
            self._sanitize([1, 99], teams=(1, 6))

    def test_missing_group_ids_falls_back_to_authorized_node_organizations(self, monkeypatch):
        self._patch_node(monkeypatch, [1, 3])
        result = self._sanitize(None, teams=(1,))

        assert result[0]["group_ids"] == [1]

    def test_empty_group_ids_does_not_fall_back_to_node_organizations(self, monkeypatch):
        self._patch_node(monkeypatch, [1, 3])

        with pytest.raises(BaseAppException, match="organization_ids 参数不能为空") as raised:
            self._sanitize([], teams=(1, 6))
        assert not isinstance(raised.value, UnauthorizedException)

    def test_submitted_organizations_do_not_bypass_node_scope(self, monkeypatch):
        self._patch_node(monkeypatch, [3])

        with pytest.raises(UnauthorizedException, match="不在当前组织授权范围内"):
            self._sanitize([1, 6], teams=(1, 6))


class TestGetDefaultGroupMetric:
    def test_prefers_configured_metric(self):
        obj = MonitorObject.objects.create(name="Pod", level="derivative")
        plugin = MonitorPlugin.objects.create(name="PodPlugin")
        group = MetricGroup.objects.create(monitor_object=obj, monitor_plugin=plugin, name="g")
        Metric.objects.create(monitor_object=obj, monitor_plugin=plugin, metric_group=group, name="other")
        preferred = Metric.objects.create(
            monitor_object=obj,
            monitor_plugin=plugin,
            metric_group=group,
            name="pod_status_phase",
        )
        out = SVC._get_default_group_metric(obj)
        assert out.id == preferred.id

    def test_falls_back_to_first_metric(self):
        obj = MonitorObject.objects.create(name="CustomObj", level="derivative")
        plugin = MonitorPlugin.objects.create(name="CustomPlugin")
        group = MetricGroup.objects.create(monitor_object=obj, monitor_plugin=plugin, name="g")
        first = Metric.objects.create(monitor_object=obj, monitor_plugin=plugin, metric_group=group, name="m1")
        out = SVC._get_default_group_metric(obj)
        assert out.id == first.id


class TestSyncExistingInstanceAttrs:
    def test_empty_returns_zero(self):
        assert SVC._sync_existing_instance_attrs([]) == 0

    def test_updates_to_manual_and_active(self):
        obj = MonitorObject.objects.create(name="SyncAttrObj", level="base")
        MonitorInstance.objects.create(
            id="('h1',)",
            name="old",
            monitor_object=obj,
            auto=True,
            is_active=False,
        )
        count = SVC._sync_existing_instance_attrs(
            [{"instance_id": "('h1',)", "instance_name": "new"}],
        )
        assert count == 1
        inst = MonitorInstance.objects.get(id="('h1',)")
        assert inst.name == "new"
        assert inst.auto is False
        assert inst.is_active is True
        assert inst.is_deleted is False
        assert inst.updated_by == "system"
        assert inst.interval == 60

    def test_syncs_interval_from_payload(self):
        obj = MonitorObject.objects.create(name="SyncIntervalObj", level="base")
        MonitorInstance.objects.create(id="('h1',)", name="old", monitor_object=obj, interval=60)
        SVC._sync_existing_instance_attrs(
            [{"instance_id": "('h1',)", "instance_name": "new", "interval": 300}],
        )
        inst = MonitorInstance.objects.get(id="('h1',)")
        assert inst.interval == 300

    def test_keeps_existing_interval_when_payload_omits_it(self):
        obj = MonitorObject.objects.create(name="KeepIntervalObj", level="base")
        MonitorInstance.objects.create(id="('h1',)", name="old", monitor_object=obj, interval=300)
        SVC._sync_existing_instance_attrs(
            [{"instance_id": "('h1',)", "instance_name": "new"}],
        )
        inst = MonitorInstance.objects.get(id="('h1',)")
        assert inst.interval == 300
        assert inst.name == "new"

    def test_records_actor_as_updater(self):
        obj = MonitorObject.objects.create(name="SyncAttrActorObj", level="base")
        MonitorInstance.objects.create(
            id="('h1',)",
            name="old",
            monitor_object=obj,
            created_by="alice",
        )
        SVC._sync_existing_instance_attrs(
            [{"instance_id": "('h1',)", "instance_name": "new"}],
            actor_context=_actor_context(),
        )
        inst = MonitorInstance.objects.get(id="('h1',)")
        assert inst.created_by == "alice"
        assert inst.updated_by == "admin"

    def test_merges_summary_facts(self):
        obj = MonitorObject.objects.create(name="ProbeSyncObj", level="base")
        MonitorInstance.objects.create(id="('probe-1',)", name="old", monitor_object=obj)

        SVC._sync_existing_instance_attrs(
            [
                {
                    "instance_id": "('probe-1',)",
                    "instance_name": "friendly-name",
                    "summary_facts": {
                        "asset.ip": "2001:db8::1",
                        "probe.target": "[2001:db8::1]:443",
                    },
                }
            ],
        )

        inst = MonitorInstance.objects.get(id="('probe-1',)")
        assert inst.summary_facts == {
            "asset.ip": "2001:db8::1",
            "probe.target": "[2001:db8::1]:443",
        }


class TestBuildInstanceObjects:
    def test_fills_maintainer_from_actor(self):
        objs, assocs, ids = SVC._build_instance_objects(
            [{"instance_id": "('h1',)", "instance_name": "h1", "group_ids": [1]}],
            1,
            actor_context=_actor_context(),
        )
        assert ids == ["('h1',)"]
        assert objs[0].created_by == "admin"
        assert objs[0].updated_by == "admin"
        assert objs[0].domain == "domain.com"
        assert objs[0].updated_by_domain == "domain.com"
        assert assocs[0].organization == 1

    def test_defaults_to_system_without_actor(self):
        objs, _, _ = SVC._build_instance_objects(
            [{"instance_id": "('h1',)", "instance_name": "h1", "group_ids": [1]}],
            1,
        )
        assert objs[0].created_by == "system"
        assert objs[0].updated_by == "system"

    def test_copies_link_fields_when_present(self):
        objs, _, _ = SVC._build_instance_objects(
            [
                {
                    "instance_id": "('h1',)",
                    "instance_name": "h1",
                    "group_ids": [1],
                    "ip": "10.0.0.1",
                    "cloud_region_id": 1,
                    "node_id": "n1",
                    "cmdb_id": "ci-1",
                }
            ],
            1,
        )
        assert objs[0].ip == "10.0.0.1"
        assert objs[0].cloud_region_id == 1
        assert objs[0].node_id == "n1"
        assert objs[0].cmdb_id == "ci-1"

    def test_copies_interval_from_instance(self):
        objs, _, _ = SVC._build_instance_objects(
            [{"instance_id": "('h1',)", "instance_name": "h1", "group_ids": [1], "interval": 300}],
            1,
        )
        assert objs[0].interval == 300


class TestGetConfigContent:
    def _mk_config(self, is_child, file_type):
        obj = MonitorObject.objects.create(name=f"CCObj-{is_child}-{file_type}", level="base")
        plugin = MonitorPlugin.objects.create(name=f"CCPlugin-{is_child}-{file_type}")
        inst = MonitorInstance.objects.create(id=f"('cc-{is_child}-{file_type}',)", name="i", monitor_object=obj)
        return CollectConfig.objects.create(
            id=f"cfg-{is_child}-{file_type}",
            monitor_instance=inst,
            monitor_plugin=plugin,
            collector="Telegraf",
            collect_type="snmp",
            config_type="child" if is_child else "base",
            file_type=file_type,
            is_child=is_child,
        )

    def test_empty_ids(self):
        assert SVC.get_config_content([]) == {}

    def test_child_toml_config(self, mocker):
        cfg = self._mk_config(is_child=True, file_type="toml")
        node = mocker.patch("apps.monitor.services.node_mgmt.NodeMgmt")
        node.return_value.get_child_configs_by_ids.return_value = [{"id": cfg.id, "content": '[[inputs.snmp]]\nagents=["x"]'}]
        out = SVC.get_config_content([cfg.id])
        assert "child" in out
        assert isinstance(out["child"]["content"], dict)

    def test_child_toml_redacts_snmp_community(self, mocker):
        cfg = self._mk_config(is_child=True, file_type="toml")
        node = mocker.patch("apps.monitor.services.node_mgmt.NodeMgmt")
        node.return_value.get_child_configs_by_ids.return_value = [{"id": cfg.id, "content": '[[inputs.snmp]]\ncommunity = "lab-readonly-42"\n'}]
        out = SVC.get_config_content([cfg.id])
        content = out["child"]["content"]

        def _communities(value):
            found = []
            if isinstance(value, dict):
                for key, item in value.items():
                    if str(key).lower() == "community":
                        found.append(item)
                    found.extend(_communities(item))
            elif isinstance(value, list):
                for item in value:
                    found.extend(_communities(item))
            return found

        values = _communities(content)
        assert values
        assert all(item == "***" for item in values)
        assert "lab-readonly-42" not in str(content)

    def test_restore_redacted_community_from_existing_child(self):
        from apps.monitor.services.node_mgmt import _restore_config_secrets

        old = {"inputs": {"snmp": [{"community": "lab-readonly-42", "agent": "udp://1.1.1.1:161"}]}}
        new = {"inputs": {"snmp": [{"community": "***", "agent": "udp://1.1.1.1:161"}]}}
        restored = _restore_config_secrets(new, old)
        assert restored["inputs"]["snmp"][0]["community"] == "lab-readonly-42"

    def test_base_yaml_config(self, mocker):
        cfg = self._mk_config(is_child=False, file_type="yaml")
        node = mocker.patch("apps.monitor.services.node_mgmt.NodeMgmt")
        node.return_value.get_configs_by_ids.return_value = [{"id": cfg.id, "config_template": "key: value"}]
        out = SVC.get_config_content([cfg.id])
        assert "base" in out
        assert out["base"]["content"] == {"key": "value"}

    def test_invalid_file_type_raises(self, mocker):
        cfg = self._mk_config(is_child=True, file_type="ini")
        node = mocker.patch("apps.monitor.services.node_mgmt.NodeMgmt")
        node.return_value.get_child_configs_by_ids.return_value = [{"id": cfg.id, "content": "x"}]
        with pytest.raises(BaseAppException):
            SVC.get_config_content([cfg.id])


class TestEnsureInstanceAccess:
    def test_missing_instance_raises(self):
        with pytest.raises(BaseAppException):
            SVC._ensure_instance_access("('missing',)")

    def test_superuser_returns_instance(self):
        obj = MonitorObject.objects.create(name="EIAObj", level="base")
        instance = MonitorInstance.objects.create(id="('h1',)", name="h1", monitor_object=obj)
        MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=1)
        inst = SVC._ensure_instance_access("('h1',)", actor_context=_actor_context())
        assert inst.id == "('h1',)"

    def test_no_actor_context_returns_instance(self):
        obj = MonitorObject.objects.create(name="EIAObj2", level="base")
        MonitorInstance.objects.create(id="('h2',)", name="h2", monitor_object=obj)
        inst = SVC._ensure_instance_access("('h2',)", actor_context=None)
        assert inst.id == "('h2',)"


class TestGetInstanceConfigs:
    def test_groups_configs_by_plugin_and_type(self, mocker):
        obj = MonitorObject.objects.create(name="GICObj", level="base")
        plugin = MonitorPlugin.objects.create(name="GICPlugin")
        inst = MonitorInstance.objects.create(id="('h1',)", name="h1", monitor_object=obj)
        CollectConfig.objects.create(
            id="gic-base",
            monitor_instance=inst,
            monitor_plugin=plugin,
            collector="Telegraf",
            collect_type="snmp",
            config_type="base",
            file_type="toml",
            is_child=False,
        )
        # get_config_content 已单测，这里 stub 掉避免触达 NodeMgmt
        mocker.patch(
            "apps.monitor.services.node_mgmt.InstanceConfigService.get_config_content",
            return_value={"base": {"content": {}}},
        )
        items = SVC.get_instance_configs("('h1',)")
        assert len(items) == 1
        assert items[0]["instance_id"] == "('h1',)"
        assert items[0]["config_ids"] == ["gic-base"]
        assert "config_content" in items[0]


class TestCreateDefaultRule:
    def test_no_children_returns_empty(self):
        obj = MonitorObject.objects.create(name="CDRObj", level="base")
        assert SVC.create_default_rule(obj.id, "('h1',)", [1]) == []

    def test_creates_rule_for_child(self):
        from apps.monitor.models import MonitorObjectOrganizationRule

        parent = MonitorObject.objects.create(name="CDRParent", level="base")
        child = MonitorObject.objects.create(name="CDRChild", level="derivative", parent=parent)
        plugin = MonitorPlugin.objects.create(name="CDRPlugin")
        group = MetricGroup.objects.create(monitor_object=child, monitor_plugin=plugin, name="g")
        Metric.objects.create(monitor_object=child, monitor_plugin=plugin, metric_group=group, name="m")
        rule_ids = SVC.create_default_rule(parent.id, "('h1',)", [5])
        assert len(rule_ids) == 1
        rule = MonitorObjectOrganizationRule.objects.get(id=rule_ids[0])
        assert rule.monitor_object_id == child.id
        assert rule.organizations == [5]
        assert rule.rule["filter"][0]["value"] == "h1"


class TestDefaultRuleSources:
    @pytest.mark.parametrize("single", [True, False])
    def test_rule_order_organizations_fallback_and_logs(self, single, mocker):
        from apps.monitor.models import MonitorObjectOrganizationRule

        logger = mocker.patch("apps.monitor.services.node_mgmt.logger")
        parent = MonitorObject.objects.create(name="Cluster", level="base")
        children = [MonitorObject.objects.create(name=name, level="derivative", parent=parent) for name in ("Pod", "Node", "Empty")]
        group_ids = [9, 4]
        plugin = MonitorPlugin.objects.create(name="source")
        selected = {}
        for child in children[:2]:
            group = MetricGroup.objects.create(monitor_object=child, monitor_plugin=plugin, name="group")
            first = Metric.objects.create(monitor_object=child, metric_group=group, name="fallback")
            second = Metric.objects.create(monitor_object=child, metric_group=group, name="pod_status_phase")
            selected[child.id] = second.pk if child.name == "Pod" else first.pk

        first_id = "('LOG_SENTINEL', 'part')"
        instances = [{"instance_id": first_id, "group_ids": group_ids}]
        if single:
            ids = SVC.create_default_rule(parent.pk, first_id, group_ids)
        else:
            instances.append({"instance_id": "('second',)", "group_ids": [1]})
            ids = SVC._batch_create_default_rules(instances, parent.pk)

        rules = MonitorObjectOrganizationRule.objects.in_bulk(ids)
        assert len(ids) == len(rules) == len(instances) * 2
        for n, instance in enumerate(instances):
            rows = [rules[key] for key in ids[n * 2 : n * 2 + 2]]
            assert {row.monitor_object_id for row in rows} == set(selected)
            for row in rows:
                assert row.monitor_instance_id == instance["instance_id"]
                assert row.organizations == instance["group_ids"]
                assert row.rule == {
                    "type": "metric",
                    "metric_id": selected[row.monitor_object_id],
                    "filter": [{"name": "instance_id", "method": "=", "value": "second" if n else "LOG_SENTINEL"}],
                }
        expected = [
            f"子对象 {children[1].id} 默认分组指标 node_status_condition 不存在，回退到首个指标",
            f"子对象 {children[2].id} 没有关联指标，跳过规则创建",
        ]
        if not single:
            expected.append("批量创建默认规则数量: 4")
        assert sorted(call.args[0] % call.args[1:] for call in logger.method_calls) == sorted(expected)
        assert {call.args for call in logger.warning.call_args_list} == {
            ("子对象 %s 默认分组指标 %s 不存在，回退到首个指标", children[1].id, "node_status_condition"),
            ("子对象 %s 没有关联指标，跳过规则创建", children[2].id),
        }
        if single:
            logger.info.assert_not_called()
        else:
            logger.info.assert_called_once_with("批量创建默认规则数量: %s", 4)
        assert "LOG_SENTINEL" not in str(logger.method_calls)
        logger.exception.assert_not_called()

    def test_empty_logical_key_keeps_single_and_batch_validation_order(self):
        parent = MonitorObject.objects.create(name="parent", level="base")
        MonitorObject.objects.create(name="Empty", level="derivative", parent=parent)
        with pytest.raises(IndexError):
            SVC.create_default_rule(parent.pk, "()", [1])
        assert SVC._batch_create_default_rules([{"instance_id": "()", "group_ids": [1]}], parent.pk) == []


class TestGetAuthorizedMonitorInstancesSuperuser:
    def test_superuser_stays_in_current_team(self, mocker):
        obj = MonitorObject.objects.create(name="AuthObj", level="base")
        current = MonitorInstance.objects.create(id="('a1',)", name="a1", monitor_object=obj)
        sibling = MonitorInstance.objects.create(id="('a2',)", name="a2", monitor_object=obj)
        MonitorInstanceOrganization.objects.create(monitor_instance=current, organization=1)
        MonitorInstanceOrganization.objects.create(monitor_instance=sibling, organization=2)
        mocker.patch(
            "apps.monitor.services.node_mgmt.get_permission_rules",
            return_value={"team": [1, 2], "instance": []},
        )

        qs = SVC._get_authorized_monitor_instances(_actor_context(), obj.id)

        assert set(qs.values_list("id", flat=True)) == {current.id}


class TestDockerCollectConfigUniqueness:
    def _setup(self):
        obj = MonitorObject.objects.create(name="DockerUniqObj", level="base")
        plugin = MonitorPlugin.objects.create(name="DockerUniqPlugin")
        return obj, plugin

    def test_second_host_with_different_instance_id_is_allowed(self):
        obj, plugin = self._setup()
        existing = MonitorInstance.objects.create(id="('hash-host-a',)", name="docker-10-20-6-209", monitor_object=obj)
        CollectConfig.objects.create(
            id="docker-cfg-a",
            monitor_instance=existing,
            monitor_plugin=plugin,
            collector="Telegraf",
            collect_type="docker",
            config_type="docker",
            file_type="toml",
        )

        new_instances, existing_instances, reclaimable_ids = SVC._prepare_instances_for_creation(
            [{"instance_id": "hash-host-b", "instance_name": "docker-10.20.5.200", "group_ids": [1]}],
            obj.id,
            "docker",
            "Telegraf",
            [{"type": "docker"}],
        )

        assert [inst["instance_id"] for inst in new_instances] == ["('hash-host-b',)"]
        assert existing_instances == []
        assert reclaimable_ids == []

    def test_same_instance_id_is_still_rejected(self):
        obj, plugin = self._setup()
        existing = MonitorInstance.objects.create(id="('hash-host-a',)", name="docker-10-20-6-209", monitor_object=obj)
        CollectConfig.objects.create(
            id="docker-cfg-dup",
            monitor_instance=existing,
            monitor_plugin=plugin,
            collector="Telegraf",
            collect_type="docker",
            config_type="docker",
            file_type="toml",
        )

        with pytest.raises(BaseAppException, match="已存在采集配置"):
            SVC._prepare_instances_for_creation(
                [{"instance_id": "hash-host-a", "instance_name": "docker-10.20.5.200", "group_ids": [1]}],
                obj.id,
                "docker",
                "Telegraf",
                [{"type": "docker"}],
            )
