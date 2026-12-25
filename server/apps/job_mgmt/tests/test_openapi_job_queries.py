"""统一 OpenAPI 网关：作业脚本、目标、Playbook 与历史的双租户契约。"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from rest_framework.test import APIClient

from apps.base.models import User, UserAPISecret
from apps.job_mgmt.constants import ExecutionStatus, JobType
from apps.job_mgmt.models import JobExecution, Playbook, Script, Target
from apps.system_mgmt.models import Group, Menu, Role, SystemAPIToken
from apps.system_mgmt.models import User as SystemUser

pytestmark = [pytest.mark.integration, pytest.mark.django_db]

SCRIPT_URL = "/openapi/v1/job-mgmt/script"
TARGET_SEARCH_URL = "/openapi/v1/job-mgmt/target-search"
TARGETS_URL = "/openapi/v1/job-mgmt/targets"
PLAYBOOKS_URL = "/openapi/v1/job-mgmt/playbooks"
PLAYBOOK_EXECUTE_URL = "/openapi/v1/job-mgmt/playbook-execute"
EXECUTIONS_URL = "/openapi/v1/job-mgmt/executions"
EXECUTE_URL = "/openapi/v1/job-mgmt/script-execute"
_MENUS = (
    "script_library-View",
    "quick_exec-Add",
    "job_record-View",
    "target-View",
    "playbook_library-View",
)


def _grant(system_user):
    menu_ids = []
    for name in _MENUS:
        menu, _ = Menu.objects.get_or_create(
            name=name,
            app="job",
            defaults={"display_name": name, "url": "", "menu_type": "button"},
        )
        menu_ids.append(menu.id)
    role, _ = Role.objects.get_or_create(
        name="job-openapi-query",
        app="job",
        defaults={"menu_list": menu_ids},
    )
    role.menu_list = menu_ids
    role.save(update_fields=["menu_list"])
    system_user.role_list = [role.id]
    system_user.save(update_fields=["role_list"])


def _token_user(username, domain, team):
    user = User.objects.create(username=username, domain=domain)
    system_user = SystemUser.objects.create(username=username, domain=domain, group_list=[team.id])
    _grant(system_user)
    token = UserAPISecret.generate_api_secret()
    UserAPISecret.objects.create(
        username=username,
        domain=domain,
        api_secret=UserAPISecret.hash_api_secret(token),
        team=team.id,
    )
    return user, token


@pytest.fixture
def tenant():
    team = Group.objects.create(name="job-query-a")
    other_team = Group.objects.create(name="job-query-b")
    user, token = _token_user("job-query-a", "a.test.com", team)
    other_user, other_token = _token_user("job-query-b", "b.test.com", other_team)
    own_script = Script.objects.create(
        name="本组织脚本",
        content="echo own-secret",
        script_type="shell",
        team=[team.id],
        params=[{"name": "token", "default": "plain-secret", "is_encrypted": True, "is_required": True}],
    )
    other_script = Script.objects.create(name="外组织脚本", content="echo foreign-secret", script_type="shell", team=[other_team.id])
    own_target = Target.objects.create(name="web-a", ip="10.1.0.1", os_type="linux", team=[team.id], ssh_user="qa", ssh_password="qa")
    other_target = Target.objects.create(name="web-b", ip="10.1.0.2", os_type="linux", team=[other_team.id], ssh_user="qa", ssh_password="qa")
    own_playbook = Playbook.objects.create(name="本组织剧本", version="v1.0.0", team=[team.id], file_list=[{"name": "site.yml"}])
    other_playbook = Playbook.objects.create(name="外组织剧本", version="v1.0.0", team=[other_team.id], file_list=[{"name": "site.yml"}])
    own_job = JobExecution.objects.create(
        name="own-job",
        job_type=JobType.SCRIPT,
        status=ExecutionStatus.SUCCESS,
        team=[team.id],
        created_by=user.username[:32],
        executor_user=user.username,
    )
    other_job = JobExecution.objects.create(
        name="foreign-job",
        job_type=JobType.SCRIPT,
        status=ExecutionStatus.SUCCESS,
        team=[other_team.id],
        created_by=other_user.username[:32],
        executor_user=other_user.username,
    )
    return SimpleNamespace(
        team=team,
        other_team=other_team,
        user=user,
        token=token,
        other_user=other_user,
        other_token=other_token,
        own_script=own_script,
        other_script=other_script,
        own_target=own_target,
        other_target=other_target,
        own_playbook=own_playbook,
        other_playbook=other_playbook,
        own_job=own_job,
        other_job=other_job,
    )


def _auth(token):
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


def test_api_tenant_can_describe_own_script_without_content(tenant):
    response = APIClient().post(SCRIPT_URL, {"script_id": tenant.own_script.id}, format="json", **_auth(tenant.token))

    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["id"] == str(tenant.own_script.id)
    assert data["name"] == "本组织脚本"
    assert "content" not in data
    assert "script_content" not in data
    assert data["params"][0]["default"] == "******"
    assert "plain-secret" not in str(data)
    assert "own-secret" not in str(data)


def test_api_tenant_cannot_describe_other_org_script(tenant):
    response = APIClient().post(SCRIPT_URL, {"script_id": tenant.other_script.id}, format="json", **_auth(tenant.token))

    assert response.status_code == 400
    assert "外组织脚本" not in str(response.json())
    assert "foreign-secret" not in str(response.json())


def test_script_describe_forged_team_is_rejected(tenant):
    response = APIClient().post(
        SCRIPT_URL,
        {"script_id": tenant.own_script.id, "team": [tenant.other_team.id]},
        format="json",
        **_auth(tenant.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_search_own_targets(tenant):
    response = APIClient().post(TARGET_SEARCH_URL, {"keyword": "web-a", "source": "manual"}, format="json", **_auth(tenant.token))

    assert response.status_code == 200, response.json()
    hits = response.json()["data"]["hits"]
    assert [item["id"] for item in hits] == [str(tenant.own_target.id)]
    assert str(tenant.other_target.id) not in str(hits)


def test_api_tenant_cannot_search_other_org_targets(tenant):
    response = APIClient().post(TARGET_SEARCH_URL, {"keyword": "web-a", "source": "manual"}, format="json", **_auth(tenant.other_token))

    assert response.status_code == 200, response.json()
    assert response.json()["data"]["hits"] == []


def test_target_search_forged_team_is_rejected(tenant):
    response = APIClient().post(
        TARGET_SEARCH_URL,
        {"keyword": "web-a", "team": [tenant.other_team.id]},
        format="json",
        **_auth(tenant.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_list_own_targets(tenant):
    response = APIClient().post(TARGETS_URL, {"source": "manual"}, format="json", **_auth(tenant.token))

    assert response.status_code == 200, response.json()
    ids = [item["id"] for item in response.json()["data"]["hits"]]
    assert str(tenant.own_target.id) in ids
    assert str(tenant.other_target.id) not in ids


def test_api_tenant_cannot_list_other_org_targets(tenant):
    response = APIClient().post(TARGETS_URL, {"source": "manual"}, format="json", **_auth(tenant.other_token))

    assert response.status_code == 200, response.json()
    ids = [item["id"] for item in response.json()["data"]["hits"]]
    assert str(tenant.own_target.id) not in ids
    assert str(tenant.other_target.id) in ids


def test_target_list_forged_team_is_rejected(tenant):
    response = APIClient().post(
        TARGETS_URL,
        {"source": "manual", "team": [tenant.other_team.id]},
        format="json",
        **_auth(tenant.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_list_own_playbooks_without_content(tenant):
    response = APIClient().post(PLAYBOOKS_URL, {"name": "本组织"}, format="json", **_auth(tenant.token))

    assert response.status_code == 200, response.json()
    items = response.json()["data"]["items"]
    assert [item["id"] for item in items] == [tenant.own_playbook.id]
    assert "file" not in items[0]
    assert "readme" not in items[0]
    assert items[0]["path"] == "site.yml"


def test_api_tenant_cannot_list_other_org_playbooks(tenant):
    response = APIClient().post(PLAYBOOKS_URL, {}, format="json", **_auth(tenant.other_token))

    assert response.status_code == 200, response.json()
    ids = [item["id"] for item in response.json()["data"]["items"]]
    assert tenant.own_playbook.id not in ids
    assert tenant.other_playbook.id in ids


def test_playbook_list_forged_team_is_rejected(tenant):
    response = APIClient().post(PLAYBOOKS_URL, {"team": [tenant.other_team.id]}, format="json", **_auth(tenant.token))

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_execute_own_playbook(tenant):
    created = MagicMock(id=91)
    with patch("apps.job_mgmt.openapi_api.ExecutionService.create_quick_execution", return_value=created) as create:
        response = APIClient().post(
            PLAYBOOK_EXECUTE_URL,
            {
                "playbook_id": tenant.own_playbook.id,
                "target_source": "manual",
                "target_list": [{"target_id": tenant.own_target.id}],
            },
            format="json",
            **_auth(tenant.token),
        )

    assert response.status_code == 200, response.json()
    assert response.json()["data"]["task_id"] == 91
    assert create.call_args.kwargs["team"] == [tenant.team.id]


def test_api_tenant_cannot_execute_other_org_playbook(tenant):
    with patch("apps.job_mgmt.openapi_api.ExecutionService.create_quick_execution") as create:
        response = APIClient().post(
            PLAYBOOK_EXECUTE_URL,
            {
                "playbook_id": tenant.other_playbook.id,
                "target_source": "manual",
                "target_list": [{"target_id": tenant.own_target.id}],
            },
            format="json",
            **_auth(tenant.token),
        )

    assert response.status_code == 400
    create.assert_not_called()


def test_playbook_execute_forged_team_is_rejected(tenant):
    with patch("apps.job_mgmt.openapi_api.ExecutionService.create_quick_execution") as create:
        response = APIClient().post(
            PLAYBOOK_EXECUTE_URL,
            {
                "playbook_id": tenant.own_playbook.id,
                "target_source": "manual",
                "target_list": [{"target_id": tenant.own_target.id}],
                "team": [tenant.other_team.id],
            },
            format="json",
            **_auth(tenant.token),
        )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"
    create.assert_not_called()


def test_api_tenant_can_list_own_executions_without_output(tenant):
    response = APIClient().post(EXECUTIONS_URL, {"days": 7, "limit": 20}, format="json", **_auth(tenant.token))

    assert response.status_code == 200, response.json()
    items = response.json()["data"]["items"]
    names = [item["name"] for item in items]
    assert "own-job" in names
    assert "foreign-job" not in names
    assert all("stdout" not in item and "execution_results" not in item for item in items)


def test_api_tenant_cannot_list_other_org_executions(tenant):
    response = APIClient().post(EXECUTIONS_URL, {"days": 7, "limit": 20}, format="json", **_auth(tenant.other_token))

    assert response.status_code == 200, response.json()
    names = [item["name"] for item in response.json()["data"]["items"]]
    assert "own-job" not in names
    assert "foreign-job" in names


def test_execution_history_forged_team_is_rejected(tenant):
    response = APIClient().post(
        EXECUTIONS_URL,
        {"days": 7, "team": [tenant.other_team.id]},
        format="json",
        **_auth(tenant.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_system_token_include_children_searches_child_target_and_records_acting_org(tenant):
    child = Group.objects.create(name="job-query-a-child", parent_id=tenant.team.id)
    SystemUser.objects.filter(username=tenant.user.username, domain=tenant.user.domain).update(group_list=[tenant.team.id, child.id])
    tenant.user.group_list = [tenant.team.id, child.id]
    tenant.user.save(update_fields=["group_list"])
    child_target = Target.objects.create(name="web-child", ip="10.1.0.9", os_type="linux", team=[child.id], ssh_user="qa", ssh_password="qa")
    plaintext = SystemAPIToken.generate_secret()
    SystemAPIToken.objects.create(
        system_id="opspilot-built-in",
        name="job-children",
        secret_hash=SystemAPIToken.hash_secret(plaintext),
        scope={"mode": "all"},
        enabled=True,
        created_by="admin",
        created_by_domain="domain.com",
    )
    headers = {
        **_auth(plaintext),
        "HTTP_X_BKLITE_ACTING_USER": f"{tenant.user.username}@{tenant.user.domain}",
        "HTTP_X_BKLITE_ACTING_TEAM": str(tenant.team.id),
        "HTTP_X_BKLITE_ACTING_INCLUDE_CHILDREN": "1",
    }
    search = APIClient().post(TARGET_SEARCH_URL, {"keyword": "web-child", "source": "manual"}, format="json", **headers)
    assert search.status_code == 200, search.json()
    assert [item["id"] for item in search.json()["data"]["hits"]] == [str(child_target.id)]

    with patch("apps.job_mgmt.nats_api.DangerousChecker.check_command") as mock_check, patch(
        "apps.job_mgmt.nats_api.execute_script_task.delay"
    ) as mock_delay:
        mock_check.return_value = MagicMock(can_execute=True, forbidden=[])
        mock_delay.return_value.id = "celery-child"
        executed = APIClient().post(
            EXECUTE_URL,
            {
                "name": "child-run",
                "target_source": "manual",
                "target_list": [{"target_id": child_target.id}],
                "script_type": "shell",
                "script_content": "echo child",
            },
            format="json",
            **headers,
        )

    assert executed.status_code == 200, executed.json()
    execution = JobExecution.objects.get(id=executed.json()["data"]["task_id"])
    assert execution.team == [tenant.team.id]


def test_personal_token_does_not_search_child_org_target(tenant):
    child = Group.objects.create(name="job-query-personal-child", parent_id=tenant.team.id)
    Target.objects.create(name="web-hidden-child", ip="10.1.0.8", os_type="linux", team=[child.id], ssh_user="qa", ssh_password="qa")
    response = APIClient().post(
        TARGET_SEARCH_URL,
        {"keyword": "web-hidden-child", "source": "manual"},
        format="json",
        **_auth(tenant.token),
    )

    assert response.status_code == 200, response.json()
    assert response.json()["data"]["hits"] == []


def test_target_search_cursor_covers_ip_hits_and_string_node_ids(tenant):
    from apps.node_mgmt.models import CloudRegion, Node, NodeOrganization

    region = CloudRegion.objects.create(name="query-region")
    for node_id in ["node-c", "node-b", "node-a"]:
        node = Node.objects.create(id=node_id, name="node", ip="10.1.0.1", operating_system="linux", cloud_region=region)
        NodeOrganization.objects.create(node=node, organization=tenant.team.id if node_id != "node-c" else tenant.other_team.id)
    body = {"keyword": "10.1.", "page_size": 1}
    ids = []
    for _ in range(3):
        response = APIClient().post(TARGET_SEARCH_URL, body, format="json", **_auth(tenant.token))
        assert response.status_code == 200, response.json()
        data = response.json()["data"]
        if not ids:
            assert data["count"] == 2
            assert len(data["hits"]) == 1
        ids.extend(hit["id"] for hit in data["hits"])
        body["cursor"] = data["next_cursor"]
    assert ids == [str(tenant.own_target.id), "node-a", "node-b"]
    assert body["cursor"] is None
    assert not data["has_more"]


@pytest.mark.parametrize("url", [TARGET_SEARCH_URL, TARGETS_URL])
def test_target_query_keeps_bounded_name_and_ip_candidate_count(url, tenant):
    second = Target.objects.create(name="node-10.1.", ip="192.0.2.1", os_type="linux", team=[tenant.team.id])
    body = {"keyword": "10.1.", "source": "manual", "page_size": 1}
    first = APIClient().post(url, body, format="json", **_auth(tenant.token)).json()["data"]
    assert first["count"] == 2
    assert [item["id"] for item in first["hits"]] == [str(second.id)]
    body["cursor"] = first["next_cursor"]
    last = APIClient().post(url, body, format="json", **_auth(tenant.token)).json()["data"]
    assert last["count"] == 1 and last["next_cursor"] is None
    assert [item["id"] for item in last["hits"]] == [str(tenant.own_target.id)]
