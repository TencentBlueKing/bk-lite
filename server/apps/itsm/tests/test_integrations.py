"""集成闭环及授权边界。"""

import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from rest_framework import serializers

from apps.base.tests.factories import UserFactory
from apps.core.openapi.identity import CallerIdentity
from apps.core.openapi.registry import OpenAPIRegistry
from apps.itsm.models.integration import Integration, IntegrationRun
from apps.itsm.services.integrations import execute, resolve_inputs, validate_config
from apps.itsm.tests.test_review_regressions import request
from apps.itsm.tests.test_review_regressions import sample as sample_fixture
from apps.itsm.views.integrations import integration_detail, integration_test, integrations
from apps.system_mgmt.models import Group, Menu, Role, User
from apps.system_mgmt.models.channel import Channel, ChannelChoices
from apps.system_mgmt.services.cloud_notify.delivery import CloudSendOutcome

sample = sample_fixture

pytestmark = pytest.mark.django_db


def req(method="get", data=None, permissions=None, domain="domain.com"):
    return request(method, data, "owner", permissions or ["data-View", "data-Edit", "data-Add", "data-Delete"], domain)


def body(response):
    assert response.status_code == 200, response.content
    return json.loads(response.content)["data"]


def script_item(**kwargs):
    return Integration.objects.create(
        name="脚本",
        kind="python",
        config={"script": "def transform(rows, params):\n    return rows\n"},
        created_by="owner",
        updated_by="owner",
        **kwargs,
    )


def test_crud_scope_and_permissions():
    item = body(integrations(req("post", {"name": "脚本", "kind": "python", "config": {"script": "def transform(rows, params):\n    return rows"}})))
    assert len(body(integrations(req()))["items"]) == 1
    assert body(integrations(req(domain="other")))["items"] == []
    assert integration_detail(req(domain="other"), item["id"]).status_code == 404
    assert integration_detail(req("put", {"name": "new"}, ["data-View"]), item["id"]).status_code == 403
    assert integration_test(req("post", {"inputs": {}}, ["data-View"]), item["id"]).status_code == 403


def test_script_uses_isolated_runner_and_records_metadata_only():
    item = script_item()
    identity = CallerIdentity("owner", "domain.com", "jwt")
    with patch("apps.itsm.services.integrations.get_transform_executor") as runner:
        runner.return_value.execute.return_value = [{"value": 3}]
        result = execute(item, {"rows": [{"secret": "hidden"}], "params": {}}, identity)
    assert result["status"] == "done"
    assert result["output"] == [{"value": 3}]
    assert "hidden" not in str(IntegrationRun.objects.values().get())
    assert runner.return_value.execute.call_args.kwargs["org_id"] == "domain.com"


def test_unavailable_script_fails_without_local_execution():
    from apps.itsm.services.transform_executor import TransformError

    item = script_item()
    with patch("apps.itsm.services.integrations.get_transform_executor") as runner:
        runner.return_value.execute.side_effect = TransformError("执行服务未配置", code="transform_runner_unavailable", status_code=503)
        result = execute(item, {}, CallerIdentity("owner", "domain.com", "jwt"))
    assert result["status"] == "failed"
    assert result["code"] == "transform_runner_unavailable"


def test_api_reuses_gateway_schema_and_permissions():
    class Input(serializers.Serializer):
        value = serializers.IntegerField()

    registry = OpenAPIRegistry()
    handler = Mock(return_value={"value": 2})
    registry.register(
        path="demo/read", method="POST", serializer_class=Input, func=handler, team_free=True, permission="demo-View", permission_app="demo"
    )
    item = Integration.objects.create(name="接口", kind="api", config={"path": "demo/read", "method": "POST"})
    with patch("apps.itsm.services.integrations.default_registry", registry):
        denied = execute(item, {"value": 1}, CallerIdentity("reader", "domain.com", "jwt"))
        assert denied["status"] == "failed"
        assert denied["code"] == "PERM_MISSING"
        assert not handler.called
        allowed = CallerIdentity("reader", "domain.com", "jwt", permission={"demo": {"demo-View"}})
        assert execute(item, {"value": "invalid"}, allowed)["code"] == "SCHEMA_INVALID"
        assert execute(item, {"value": 2}, allowed)["status"] == "done"
        handler.assert_called_once_with(value=2)


@pytest.mark.parametrize("provider", ["aliyun", "tencent"])
def test_notification_gateway_preserves_template_parameters(sample, provider):
    from apps.itsm.services.integrations import run_for_ticket

    ticket, _ = sample
    team = Group.objects.create(name="工单通知")
    roles = []
    for app, name in [("itsp", "workflow-Edit"), ("system-manager", "channel_list-Edit")]:
        menu, _ = Menu.objects.get_or_create(app=app, name=name)
        roles.append(Role.objects.create(app=app, name="工单通知", menu_list=[menu.id]).id)
    actor = UserFactory(username=f"notify-{provider}", domain=ticket.domain, group_list=[team.id])
    user = User.objects.create(username=actor.username, domain=ticket.domain, group_list=[team.id], role_list=roles, phone="13800138000")
    named = {"sn": "${ticket.sn}", "title": "${form.title}"}
    ordered = ["${form.title}", "${ticket.sn}"]
    if provider == "aliyun":
        config = {"access_key_id": "test", "access_key_secret": "test", "template_code": "SMS_1", "parameters": [{"name": "sn"}, {"name": "title"}]}
        expected = {"sn": ticket.sn, "title": ticket.form_data["title"]}
    else:
        config = {"secret_id": "test", "secret_key": "test", "sdk_app_id": "test", "template_id": "1", "parameters": [{}, {}]}
        expected = [ticket.form_data["title"], ticket.sn]
    channel = Channel.objects.create(
        name="工单短信", channel_type=ChannelChoices.SMS, team=[team.id], config={**config, "provider": provider, "sign_name": "服务台"}
    )
    api = validate_config("api", {"path": "system-mgmt/notification-channels/send", "method": "POST"})
    item = Integration.objects.create(name="工单短信", kind="api", config=api)
    inputs = {"channel_id": channel.id, "channel_type": "sms", "content": "工单提醒", "receivers": [str(user.id)]}
    node = {"integration_id": item.id, "inputs": inputs}
    with patch("apps.system_mgmt.services.cloud_notify.delivery.call_provider", return_value=CloudSendOutcome("accepted")) as send:
        inputs["template_params"] = named if provider == "aliyun" else ordered
        status, result = run_for_ticket(ticket, node, operator=actor.username)
        assert status == "done", result
        assert send.call_args.args[3] == expected
        inputs["template_params"] = ordered if provider == "aliyun" else named
        assert run_for_ticket(ticket, node, operator=actor.username)[0] == "failed"
        send.assert_called_once()


def test_disabled_and_cross_domain_never_execute():
    item = script_item(is_enabled=False)
    with patch("apps.itsm.services.integrations.get_transform_executor") as runner:
        with pytest.raises(ValueError):
            execute(item, {}, CallerIdentity("owner", "domain.com", "jwt"))
        item.is_enabled = True
        with pytest.raises(PermissionError):
            execute(item, {}, CallerIdentity("owner", "other", "jwt"))
        assert not runner.called


def test_validate_python_and_todo_config():
    for config in [{"script": "x" * 100001}, {"script": "def broken("}, {"script": ""}]:
        with pytest.raises(ValueError):
            validate_config("python", config)
    with pytest.raises(ValueError):
        validate_config("todo", {"url": "http://127.0.0.1/private"})


def test_parameter_binding_preserves_types_and_rejects_missing(sample):
    ticket, _ = sample
    assert resolve_inputs({"amount": "${form.amount}", "sn": "${ticket.sn}"}, ticket) == {"amount": 100, "sn": ticket.sn}
    with pytest.raises(ValueError):
        resolve_inputs({"v": "${form.missing}"}, ticket)


def test_flow_runs_only_matching_tenant_integration(sample):
    from apps.itsm.services.auto_runner import run_auto_action

    ticket, _ = sample
    item = script_item()
    with (
        patch("apps.itsm.services.integrations.live_identity", return_value=CallerIdentity("owner", ticket.domain, "jwt")),
        patch("apps.itsm.services.integrations.get_transform_executor") as runner,
    ):
        runner.return_value.execute.return_value = [{"ok": True}]
        status, detail = run_auto_action(ticket, "integration", {"integration_id": item.id, "inputs": {"rows": []}}, "system")
        assert status == "done"
        assert detail["run_id"]
        assert "output" not in detail
        item.domain = "other"
        item.save()
        with pytest.raises(Integration.DoesNotExist):
            run_auto_action(ticket, "integration", {"integration_id": item.id}, "system")


def test_edit_disable_and_history_are_domain_scoped():
    item = script_item()
    response = integration_detail(req("put", {"name": "新版", "is_enabled": False}), item.id)
    assert body(response)["name"] == "新版"
    assert body(response)["is_enabled"] is False
    assert integration_test(req("post", {"inputs": {}}), item.id).status_code == 400
    assert body(integration_detail(req(), item.id))["runs"] == []
    assert integration_detail(req("put", {"name": ""}), item.id).status_code == 400
    assert integration_detail(req("delete", domain="other"), item.id).status_code == 404
    assert integration_detail(req("delete"), item.id).status_code == 200
    item.refresh_from_db()
    assert not item.is_enabled


def test_todo_token_is_encrypted_masked_and_preserved():
    with patch("apps.itsm.services.integrations.SSRFValidator.validate"):
        item = body(integrations(req("post", {"name": "待办", "kind": "todo", "config": {"url": "https://example.com/hook", "token": "test-secret"}})))
        assert item["has_token"] is True
        assert item["config"]["token"] == ""
        stored = Integration.objects.get(id=item["id"])
        assert stored.config["token"] != "test-secret"
        body(integration_detail(req("put", {"config": {"url": "https://example.com/hook", "token": ""}}), stored.id))
        stored.refresh_from_db()
        response = Mock(status_code=204)
        with patch("apps.itsm.services.todo_sync.safe_request", return_value=response) as call:
            result = body(integration_test(req("post", {"inputs": {"event": "test"}}), stored.id))
        assert result["status"] == "done"
        assert call.call_args.kwargs["headers"]["Authorization"] == "Bearer test-secret"


def test_catalog_summary_and_validation():
    from apps.itsm.views.integrations import integration_catalog

    item = script_item()
    assert integration_catalog(req(permissions=["ticket-View"])).status_code == 403
    assert "services" in body(integration_catalog(req()))
    result = body(integrations(req(data={"summary": "1"}, permissions=["workflow-View"])))
    assert "config" not in result["items"][0]
    assert integrations(req(permissions=["workflow-View"])).status_code == 403
    assert integrations(req("post", {"name": "", "kind": "python", "config": {}})).status_code == 400
    for kind, config in [("api", {"path": "missing/read"}), ("python", {"script": "x=1"}), ("unknown", {}), ("python", [])]:
        with pytest.raises(ValueError):
            validate_config(kind, config)
    assert integration_test(req("post", {"inputs": []}), item.id).status_code == 400
    with patch("apps.itsm.services.integrations.get_transform_executor") as runner:
        result = body(integration_test(req("post", {"inputs": {"rows": "invalid"}}), item.id))
        assert result["status"] == "failed"
        assert not runner.called


def test_live_identity_refuses_disabled_or_revoked_maintainer():
    from apps.itsm.services.integrations import live_identity

    item = script_item()
    with patch("apps.system_mgmt.models.User.objects.filter") as accounts:
        accounts.return_value.first.return_value = None
        with pytest.raises(PermissionError):
            live_identity(item)
    account = SimpleNamespace(group_list=[1])
    user = SimpleNamespace(is_superuser=False, permission={"itsp": set()}, roles=[])
    with (
        patch("apps.system_mgmt.models.User.objects.filter") as accounts,
        patch("apps.base.models.user.User.objects.filter") as users,
        patch("apps.system_mgmt.services.user_access.is_account_expired", return_value=False),
        patch("apps.core.backends.APISecretAuthBackend._populate_user_permissions"),
    ):
        accounts.return_value.first.return_value = account
        users.return_value.first.return_value = user
        with pytest.raises(PermissionError):
            live_identity(item)
        user.permission = {"itsp": {"data-Edit"}}
        assert live_identity(item).user == "owner"


def test_api_deleted_and_executor_exception_are_recorded():
    identity = CallerIdentity("owner", "domain.com", "jwt")
    item = Integration.objects.create(name="已删除接口", kind="api", config={"path": "missing/read", "method": "POST"})
    result = execute(item, {}, identity)
    assert result["status"] == "failed"
    item = script_item()
    with patch("apps.itsm.services.integrations.get_transform_executor", side_effect=RuntimeError("internal secret")):
        result = execute(item, {}, identity)
    assert "internal secret" not in str(result)


def test_flow_output_can_be_bound_to_next_node(sample):
    from apps.itsm.services.integrations import run_for_ticket

    ticket, _ = sample
    item = script_item()
    with (
        patch("apps.itsm.services.integrations.live_identity", return_value=CallerIdentity("owner", ticket.domain, "jwt")),
        patch("apps.itsm.services.integrations.get_transform_executor") as runner,
    ):
        runner.return_value.execute.return_value = [{"amount": 200}]
        run_for_ticket(ticket, {"integration_id": item.id, "inputs": {}, "result_field": "api_result"})
    ticket.refresh_from_db()
    assert ticket.form_data["api_result"] == [{"amount": 200}]


def test_api_token_identity_keeps_scope_and_single_team():
    from apps.itsm.services.integrations import request_identity

    request_obj = req()
    request_obj.user.group_list = [{"id": 1}, {"id": 2}]
    request_obj.user._api_secret_id = 9
    request_obj.user._api_secret_team = 2
    request_obj.user._api_secret_scope = {"internal": []}
    identity = request_identity(request_obj)
    assert identity.credential_type == "api_token"
    assert identity.team_ids == [2]
    assert identity.token_scope == {"internal": []}


def test_workflow_never_borrows_integration_maintainer_identity(sample):
    from apps.itsm.services.integrations import run_for_ticket

    ticket, _ = sample
    ticket.workflow_version.updated_by = "designer"
    ticket.workflow_version.save()
    item = script_item()
    with patch("apps.itsm.services.integrations.live_identity", return_value=CallerIdentity("designer", ticket.domain, "jwt")) as identity, patch(
        "apps.itsm.services.integrations.get_transform_executor"
    ) as runner:
        runner.return_value.execute.return_value = []
        run_for_ticket(ticket, {"integration_id": item.id})
    assert identity.call_args.kwargs["actor"] == "designer"


def test_todo_changing_target_clears_previous_credential():
    with patch("apps.itsm.services.integrations.SSRFValidator.validate"):
        item = body(integrations(req("post", {"name": "待办", "kind": "todo", "config": {"url": "https://example.com/hook", "token": "fixture"}})))
        changed = body(integration_detail(req("put", {"config": {"url": "https://other.example/hook"}}), item["id"]))
        assert not changed["has_token"]
        assert Integration.objects.get(pk=item["id"]).config["token"] == ""


def test_historical_run_pages_and_status_filter():
    item = script_item()
    records = [IntegrationRun.objects.create(integration=item, status="failed" if i % 2 else "done") for i in range(44)]
    result = body(integration_detail(req(data={"run_page": 2, "run_page_size": 10, "run_status": "failed"}), item.id))
    assert result["run_count"] == 22
    assert [row["id"] for row in result["runs"]] == [row.pk for row in reversed(records[1::2])][10:20]


def test_history_cursor_keeps_next_page_stable_when_a_new_run_arrives():
    item = script_item()
    records = [IntegrationRun.objects.create(integration=item, status="done") for _ in range(14)]
    first = body(integration_detail(req(data={"run_page_size": 10}), item.pk))
    IntegrationRun.objects.create(integration=item, status="done")
    second = body(integration_detail(req(data={"run_page": 2, "run_page_size": 10, "run_after": first["run_next_cursor"]}), item.pk))
    assert [row["id"] for row in second["runs"]] == [row.pk for row in reversed(records[:4])]
