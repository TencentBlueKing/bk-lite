"""OpsPilot 作业入口：组织、高危和脚本类型都由服务端决定。"""

import pytest
from django.core.cache import cache

from apps.job_mgmt.constants import DangerousLevel, ExecutionStatus, MatchType, OSType
from apps.job_mgmt.models import DangerousPath, DangerousRule, DistributionFile, JobExecution, Playbook, Script, Target
from apps.job_mgmt.nats_opspilot import job_opspilot_action
from apps.job_mgmt.services.opspilot_auth import sign_opspilot_job_request
from apps.job_mgmt.services.opspilot_gateway import (
    ACTION_DESCRIBE_SCRIPT,
    ACTION_DISTRIBUTE,
    ACTION_EXECUTE,
    ACTION_LIST_PLAYBOOK_SCRIPTS,
    ACTION_LIST_TARGETS,
    ACTION_PREVIEW,
    ACTION_QUERY,
    ACTION_REGISTER_FILES,
    ACTION_SEARCH_TARGETS,
    run_opspilot_action,
    run_opspilot_distribute,
)
from apps.system_mgmt.models import Group, GroupDataRule, Menu, Role, User, UserRule

pytestmark = pytest.mark.django_db

ACTOR = {"user": "alice", "domain": "domain.com", "team": 1, "include_children": False}


@pytest.fixture(autouse=True)
def actor_user():
    Group.objects.get_or_create(pk=ACTOR["team"], defaults={"name": "作业组织"})
    return User.objects.create(username=ACTOR["user"], domain=ACTOR["domain"], group_list=[ACTOR["team"]])


@pytest.fixture(autouse=True)
def _quiet_dispatch(monkeypatch):
    monkeypatch.setattr(
        "apps.job_mgmt.services.celery_dispatch.dispatch_celery_task",
        lambda task_func, execution: "queued",
    )

    async def _upload(*args, **kwargs):
        return None

    monkeypatch.setattr("apps.job_mgmt.services.opspilot_gateway.upload_file_to_s3", _upload)
    cache.clear()


def _target(team, name="web-1", ip="10.0.0.8", os_type=OSType.LINUX):
    credentials = (
        {"winrm_user": "test-user", "winrm_password": "test-password"}
        if os_type == OSType.WINDOWS
        else {"ssh_user": "test-user", "ssh_password": "test-password"}
    )
    return Target.objects.create(name=name, ip=ip, os_type=os_type, team=team, **credentials)


def _script(team, content="echo opspilot-ok", script_type="shell", timeout=77, params=None):
    return Script.objects.create(
        name="库脚本",
        content=content,
        script_type=script_type,
        timeout=timeout,
        params=params or [],
        team=team,
    )


def test_unavailable_node_inventory_does_not_report_an_empty_page(monkeypatch):
    def unavailable(actor):
        raise ConnectionError("backend unavailable")

    monkeypatch.setattr("apps.node_mgmt.services.node.NodeService.authorized_node_queryset", unavailable)
    signed = sign_opspilot_job_request(ACTION_LIST_TARGETS, ACTOR)
    result = run_opspilot_action(ACTION_LIST_TARGETS, signed, ACTOR, {"source": "node_mgmt", "os_type": "linux"})
    assert result["result"] is False and "节点管理" in result["message"]
    assert "data" not in result


def _execute(body, actor=ACTOR, token=None):
    signed = token if token is not None else sign_opspilot_job_request(ACTION_EXECUTE, actor)
    return run_opspilot_action(ACTION_EXECUTE, signed, actor, body)


def _library_body(script, target, **extra):
    body = {
        "mode": "library",
        "script_id": script.id,
        "target_source": "manual",
        "target_ids": [target.id],
        "params": [],
    }
    body.update(extra)
    return body


def test_approved_custom_submit_key_replays_only_the_same_actor_scope_and_payload(mocker):
    target = _target([1, 2])
    other = _target([1], name="web-2", ip="10.0.0.9")
    dispatch = mocker.patch("apps.job_mgmt.services.celery_dispatch.dispatch_celery_task", return_value="queued")
    body = {
        "mode": "custom",
        "script_type": "shell",
        "script_content": "echo approved",
        "target_source": "manual",
        "target_ids": [target.pk],
        "timeout": 47,
        "approved_submit_key": "a" * 64,
    }
    assert _execute({**body, "recover_only": True})["result"] is False
    first = _execute(body)
    assert first["result"] is True, first
    task = JobExecution.objects.get(pk=first["data"]["task_id"])
    assert task.client_request_id and task.converge_deadline_at and task.converge_deadline_at > task.created_at
    for retry in (body, {**body, "recover_only": True}):
        replay = _execute(retry)
        assert replay["result"] is True and replay["data"]["task_id"] == task.pk
    for different in (
        {"script_content": "echo not-approved"},
        {"target_ids": [other.pk]},
        {"timeout": 46},
    ):
        assert _execute({**body, **different})["result"] is False
        assert _execute({**body, **different, "recover_only": True})["result"] is False
    for actor in ({**ACTOR, "user": "bob"}, {**ACTOR, "domain": "foreign.example"}, {**ACTOR, "team": 2}):
        assert _execute({**body, "recover_only": True}, actor)["result"] is False
    dispatch.assert_called_once()
    assert JobExecution.objects.count() == 1


def test_different_approved_custom_keys_can_create_separately_approved_runs(mocker):
    dispatch = mocker.patch("apps.job_mgmt.services.celery_dispatch.dispatch_celery_task", return_value="queued")
    target = _target([1])
    body = {"mode": "custom", "script_type": "shell", "script_content": "echo approved", "target_source": "manual", "target_ids": [target.pk]}
    first = _execute({**body, "approved_submit_key": "a" * 64})
    second = _execute({**body, "approved_submit_key": "b" * 64})
    assert first["data"]["task_id"] != second["data"]["task_id"]
    assert JobExecution.objects.filter(client_request_id__isnull=False).count() == 2
    assert dispatch.call_count == 2


def test_approved_custom_submission_race_never_dispatches_the_reused_row(mocker):
    dispatch = mocker.patch("apps.job_mgmt.services.celery_dispatch.dispatch_celery_task", return_value="queued")
    target = _target([1])
    body = {
        "mode": "custom",
        "script_type": "shell",
        "script_content": "echo approved",
        "target_source": "manual",
        "target_ids": [target.pk],
        "approved_submit_key": "c" * 64,
    }
    first = _execute(body)
    # Another caller can reach creation after an initial miss on the same committed key.
    mocker.patch("apps.job_mgmt.services.opspilot_gateway._find_approved_execution", return_value=None)
    assert _execute(body)["data"]["task_id"] == first["data"]["task_id"]
    assert _execute({**body, "script_content": "echo changed"})["result"] is False
    assert JobExecution.objects.count() == 1
    dispatch.assert_called_once()


def test_target_discovery_returns_the_recorded_type_only_for_authorized_nodes(mocker):
    from apps.node_mgmt.models import Node
    from apps.node_mgmt.models.cloud_region import CloudRegion
    from apps.node_mgmt.models.sidecar import NodeOrganization

    region = CloudRegion.objects.create(name="discovery-region")
    for node_id, node_type, team in [("alpha", "container", 1), ("beta", "host", 1), ("other", "host", 2)]:
        node = Node.objects.create(
            id=node_id, name=f"fleet-{node_id}", ip="10.0.0.12", operating_system="linux", node_type=node_type, cloud_region=region
        )
        NodeOrganization.objects.create(node=node, organization=team)
    manual = _target([1], name="fleet-container")
    list_token = sign_opspilot_job_request(ACTION_LIST_TARGETS, ACTOR)
    search_token = sign_opspilot_job_request(ACTION_SEARCH_TARGETS, ACTOR)
    hits = run_opspilot_action(ACTION_SEARCH_TARGETS, search_token, ACTOR, {"keyword": "fleet"})["data"]["hits"]
    listed = run_opspilot_action(ACTION_LIST_TARGETS, list_token, ACTOR, {"source": "node_mgmt"})["data"]["items"]
    for rows in (listed, [row for row in hits if row["source"] == "node_mgmt"]):
        assert {row["id"]: row["node_type"] for row in rows} == {"alpha": "container", "beta": "host"}
    manual_list = run_opspilot_action(ACTION_LIST_TARGETS, list_token, ACTOR, {"source": "manual"})["data"]["items"]
    assert [row for row in hits if row["source"] == "manual"] == manual_list
    assert manual_list[0]["id"] == str(manual.id)
    assert "node_type" not in manual_list[0]
    manual_search = mocker.patch("apps.job_mgmt.services.opspilot_gateway._manual_hits", side_effect=AssertionError("不能搜索其他来源"))
    scoped = run_opspilot_action(ACTION_SEARCH_TARGETS, search_token, ACTOR, {"keyword": "fleet", "source": "node_mgmt"})["data"]["hits"]
    assert {row["id"] for row in scoped} == {"alpha", "beta"}
    assert run_opspilot_action(ACTION_SEARCH_TARGETS, search_token, ACTOR, {"keyword": "fleet", "source": "all"})["result"] is False
    manual_search.assert_not_called()


def test_target_list_filters_by_os_before_pagination_for_both_sources(mocker):
    from apps.node_mgmt.models import Node
    from apps.node_mgmt.models.cloud_region import CloudRegion
    from apps.node_mgmt.models.sidecar import NodeOrganization

    mocker.patch("apps.job_mgmt.services.opspilot_gateway.MAX_PAGE_SIZE", 1)
    region = CloudRegion.objects.create(name="os-scope")
    records = [("a", OSType.WINDOWS, 1), ("b", OSType.LINUX, 1), ("c", OSType.LINUX, 2), ("d", OSType.LINUX, 1)]
    for name, os_type, team in records:
        node = Node.objects.create(id=name, name=name, ip="10.0.0.12", operating_system=os_type, cloud_region=region)
        NodeOrganization.objects.create(node=node, organization=team)
    for i, (name, os_type, team) in enumerate(reversed(records)):
        _target([team], name=name, ip=f"10.0.0.{i + 1}", os_type=os_type)

    token = sign_opspilot_job_request(ACTION_LIST_TARGETS, ACTOR)
    for source in ("manual", "node_mgmt"):
        query = {"source": source, "os_type": "linux"}
        first = run_opspilot_action(ACTION_LIST_TARGETS, token, ACTOR, query)["data"]
        assert [(row["name"], row["os"]) for row in first["items"]] == [("b", "linux")]
        assert first["has_more"] is True
        second = run_opspilot_action(ACTION_LIST_TARGETS, token, ACTOR, {**query, "cursor": first["next_cursor"]})["data"]
        assert [(row["name"], row["os"]) for row in second["items"]] == [("d", "linux")]
        assert second["has_more"] is False and second["next_cursor"] is None
        unfiltered = run_opspilot_action(ACTION_LIST_TARGETS, token, ACTOR, {"source": source})["data"]
        assert unfiltered["items"][0]["os"] == "windows"


def test_target_list_filters_by_node_type_before_pagination(mocker):
    from apps.node_mgmt.models import Node
    from apps.node_mgmt.models.cloud_region import CloudRegion
    from apps.node_mgmt.models.sidecar import NodeOrganization

    mocker.patch("apps.job_mgmt.services.opspilot_gateway.MAX_PAGE_SIZE", 1)
    region = CloudRegion.objects.create(name="type-scope")
    for name, node_type, team in [("a", "host", 1), ("b", "container", 1), ("c", "container", 2), ("d", "container", 1)]:
        node = Node.objects.create(id=name, name=name, ip="10.0.0.12", operating_system="linux", node_type=node_type, cloud_region=region)
        NodeOrganization.objects.create(node=node, organization=team)
    _target([1])

    token = sign_opspilot_job_request(ACTION_LIST_TARGETS, ACTOR)
    query = {"source": "node_mgmt", "node_type": "container"}
    first = run_opspilot_action(ACTION_LIST_TARGETS, token, ACTOR, query)["data"]
    assert [(row["id"], row["node_type"]) for row in first["items"]] == [("b", "container")]
    assert first["has_more"]
    second = run_opspilot_action(ACTION_LIST_TARGETS, token, ACTOR, {**query, "cursor": first["next_cursor"]})["data"]
    assert [(row["id"], row["node_type"]) for row in second["items"]] == [("d", "container")]
    assert not second["has_more"]
    for body in ({**query, "source": "manual"}, {**query, "node_type": "unknown"}):
        assert run_opspilot_action(ACTION_LIST_TARGETS, token, ACTOR, body)["result"] is False


def test_exact_target_search_returns_only_matching_authorized_candidates():
    from apps.node_mgmt.models import Node
    from apps.node_mgmt.models.cloud_region import CloudRegion
    from apps.node_mgmt.models.sidecar import NodeOrganization

    region = CloudRegion.objects.create(name="exact-search")
    for node_id, name, address, node_type, team in [
        ("n1", "worker", "10.0.0.1", "container", 1),
        ("n2", "worker", "10.0.0.2", "host", 1),
        ("n3", "worker-new", "10.0.0.3", "container", 1),
        ("n4", "worker", "10.0.0.4", "container", 2),
        ("n-v6", "ipv6", "2001:0DB8:0::a", "container", 1),
    ]:
        node = Node.objects.create(id=node_id, name=name, ip=address, operating_system="linux", node_type=node_type, cloud_region=region)
        NodeOrganization.objects.create(node=node, organization=team)
    manual = _target([1], name="worker", ip="10.0.0.10")
    _target([2], name="worker", ip="10.0.0.11")
    _target([1], name="worker-copy", ip="10.0.0.12")

    token = sign_opspilot_job_request(ACTION_SEARCH_TARGETS, ACTOR)

    def hits(keyword, **extra):
        return run_opspilot_action(ACTION_SEARCH_TARGETS, token, ACTOR, {"keyword": keyword, "exact_keyword": True, **extra})["data"]["hits"]

    assert {(row["source"], row["id"]) for row in hits("worker")} == {("manual", str(manual.pk)), ("node_mgmt", "n1"), ("node_mgmt", "n2")}
    assert [row["id"] for row in hits("worker", node_type="container")] == ["n1"]
    assert [row["id"] for row in hits("n2")] == ["n2"]
    assert [row["id"] for row in hits(str(manual.pk), source="manual")] == [str(manual.pk)]
    assert [row["id"] for row in hits("2001:db8::a", source="node_mgmt")] == ["n-v6"]
    assert [row["id"] for row in hits("10.0.0.1")] == ["n1"]
    assert hits("work") == []
    assert hits("n4") == []


def test_exact_target_search_failure_does_not_report_a_unique_or_empty_match(mocker, caplog):
    _target([1], name="worker")
    mocker.patch("apps.node_mgmt.services.node.NodeService.authorized_node_queryset", side_effect=ConnectionError("private-connection-details"))
    token = sign_opspilot_job_request(ACTION_SEARCH_TARGETS, ACTOR)
    result = run_opspilot_action(ACTION_SEARCH_TARGETS, token, ACTOR, {"keyword": "worker", "exact_keyword": True})
    assert result["result"] is False
    assert "节点管理" in result["message"] and "data" not in result
    logs = [record for record in caplog.records if record.msg.startswith("event=opspilot_job_target_search_failed")]
    assert len(logs) == 1
    assert logs[0].msg == "event=opspilot_job_target_search_failed failed_stage=exact_search error_type=%s source=%s"
    assert logs[0].args == ("ConnectionError", "node_mgmt")
    assert logs[0].getMessage() == "event=opspilot_job_target_search_failed failed_stage=exact_search error_type=ConnectionError source=node_mgmt"
    assert not logs[0].exc_info and "private-connection-details" not in caplog.text


def test_exact_references_require_distinct_authorized_same_source_targets():
    from apps.node_mgmt.models import Node
    from apps.node_mgmt.models.cloud_region import CloudRegion
    from apps.node_mgmt.models.sidecar import NodeOrganization

    token = sign_opspilot_job_request(ACTION_SEARCH_TARGETS, ACTOR)

    def lookup(source, *refs, primary_only=False):
        return run_opspilot_action(ACTION_SEARCH_TARGETS, token, ACTOR, {"exact_refs": list(refs), "source": source, "primary_only": primary_only})

    region = CloudRegion.objects.create(name="reference-region")
    for node_id, ip, team in [
        ("node-a", "10.0.0.8", 1),
        ("node-b", "10.0.0.8", 2),
        ("10.0.0.9", "10.0.1.1", 1),
        ("node-other", "10.0.0.9", 1),
        ("node-v6", "2001:0DB8:0::a", 1),
        ("would-match-prefix", "10.0.0.81", 1),
    ]:
        node = Node.objects.create(id=node_id, name=node_id, ip=ip, operating_system="linux", cloud_region=region)
        NodeOrganization.objects.create(node=node, organization=team)
    manual = _target([1], ip="10.0.0.8", name="数据节点-A")
    Node.objects.filter(pk="node-a").update(name=manual.name)
    Node.objects.filter(pk="node-b").update(name=manual.name)
    Node.objects.filter(pk="node-other").update(name="node-a")
    manual_lookup = lookup("manual", manual.name)["data"]
    assert manual_lookup["ids"] == {manual.name: str(manual.pk)}
    assert manual_lookup["targets"] == [{"name": manual.name, "ip": str(manual.ip)}]
    assert lookup("node_mgmt", manual.name, "node-other")["data"]["ids"] == {manual.name: "node-a", "node-other": "node-other"}
    assert lookup("node_mgmt", "node-a", primary_only=True)["data"]["ids"] == {"node-a": "node-a"}
    assert lookup("node_mgmt", "node-a")["data"]["ids"] == {"node-a": "node-a"}
    assert lookup("manual", str(manual.pk), primary_only=True)["data"]["ids"] == {str(manual.pk): str(manual.pk)}
    assert lookup("node_mgmt", manual.name, primary_only=True)["result"] is False
    _target([2], ip="10.0.0.8")
    manual_v6 = _target([1], ip="2001:db8::a")
    noncanonical_v6 = "2001:0db8:0000:0000:0000:0000:0000:000a"
    assert lookup("node_mgmt", "10.0.0.8", "10.0.0.9", noncanonical_v6) == {
        "result": True,
        "data": {
            "ids": {"10.0.0.8": "node-a", "10.0.0.9": "10.0.0.9", noncanonical_v6: "node-v6"},
            "targets": [{"name": manual.name, "ip": "10.0.0.8"}, {"name": "10.0.0.9", "ip": "10.0.1.1"}, {"name": "node-v6", "ip": "2001:0DB8:0::a"}],
        },
    }
    assert lookup("manual", "10.0.0.8", noncanonical_v6) == {
        "result": True,
        "data": {
            "ids": {"10.0.0.8": str(manual.pk), noncanonical_v6: str(manual_v6.pk)},
            "targets": [{"name": manual.name, "ip": "10.0.0.8"}, {"name": manual_v6.name, "ip": "2001:db8::a"}],
        },
    }

    _target([1], ip="10.0.0.8", name="duplicate")
    duplicate = Node.objects.create(id="duplicate-v6", name="duplicate", ip="2001:db8::a", operating_system="linux", cloud_region=region)
    NodeOrganization.objects.create(node=duplicate, organization=1)
    _target([2], ip="10.0.0.70", name="foreign")
    Node.objects.filter(pk="duplicate-v6").update(name=manual.name)
    _target([1], ip="10.0.0.85", name="address owner")
    _target([1], ip="10.0.0.86", name="10.0.0.85")
    for source, refs in [
        ("manual", [manual.name, str(manual.pk)]),
        ("manual", [manual.name, manual.name]),
        ("manual", ["10.0.0.85"]),
        ("manual", ["foreign"]),
        ("manual", [manual.name, "missing-name"]),
        ("manual", [manual.name[:2]]),
        ("node_mgmt", [manual.name]),
        ("node_mgmt", ["node-b"]),
        ("manual", ["10.0.0.8"]),
        ("node_mgmt", [noncanonical_v6]),
        ("manual", ["10.0.0.70"]),
        ("manual", ["10.0.0.9"]),
        ("node_mgmt", ["10.0.0.8", "10.0.0.80"]),
        ("node_mgmt", ["10.0.0"]),
        ("all", ["10.0.0.8"]),
    ]:
        result = lookup(source, *refs)
        assert result["result"] is False and result["error"] == "invalid_target_reference"
        assert "data" not in result


def test_exact_reference_report_resolves_one_hundred_authorized_nodes_in_request_order():
    from apps.node_mgmt.models import Node
    from apps.node_mgmt.models.cloud_region import CloudRegion
    from apps.node_mgmt.models.sidecar import NodeOrganization

    region = CloudRegion.objects.create(name="batch-reference-region")
    nodes = [
        Node(
            id=f"batch-node-{index}",
            name=f"批量节点 {index}",
            ip=f"192.0.2.{index}",
            operating_system="linux",
            cloud_region=region,
            node_type="container",
        )
        for index in range(100, 0, -1)
    ]
    Node.objects.bulk_create(nodes)
    NodeOrganization.objects.bulk_create([NodeOrganization(node=node, organization=1) for node in nodes])
    host = Node.objects.create(id="typed-out", name="同地址主机", ip=nodes[0].ip, operating_system="linux", cloud_region=region, node_type="host")
    NodeOrganization.objects.create(node=host, organization=1)
    token = sign_opspilot_job_request(ACTION_SEARCH_TARGETS, ACTOR)

    scope = {"source": "node_mgmt", "node_type": "container", "report_issues": True}
    report = run_opspilot_action(ACTION_SEARCH_TARGETS, token, ACTOR, {**scope, "exact_refs": [node.ip for node in nodes]})

    assert report == {
        "result": True,
        "data": {
            "ids": {node.ip: node.pk for node in nodes},
            "targets": [{"name": node.name, "ip": node.ip} for node in nodes],
            "issues": [],
        },
    }
    assert run_opspilot_action(ACTION_SEARCH_TARGETS, token, ACTOR, {**scope, "exact_refs": [host.pk], "primary_only": True}) == {
        "result": True,
        "data": {"ids": {}, "targets": [], "issues": [{"reference": host.pk, "reason": "missing_or_unauthorized"}]},
    }


def test_exact_reference_report_diagnoses_issues_in_order_within_the_authorized_source():
    selected = _target([1], name="数据节点", ip="192.0.2.6")
    final = _target([1], name="末尾节点", ip="192.0.2.12")
    _target([2], name="其他组织同地址", ip=selected.ip)
    _target([2], name="其他组织专属", ip="192.0.2.20")
    _target([1], name="重名节点", ip="192.0.2.30")
    _target([1], name="重名节点", ip="192.0.2.31")
    references = [selected.ip, "其他组织专属", "不存在", "重名节点", selected.name, selected.ip, str(selected.pk), final.name]
    token = sign_opspilot_job_request(ACTION_SEARCH_TARGETS, ACTOR)
    request = {"source": "manual", "exact_refs": references}

    report = run_opspilot_action(ACTION_SEARCH_TARGETS, token, ACTOR, {**request, "report_issues": True})
    legacy = run_opspilot_action(ACTION_SEARCH_TARGETS, token, ACTOR, request)

    assert report == {
        "result": True,
        "data": {
            "ids": {selected.ip: str(selected.pk), final.name: str(final.pk)},
            "targets": [{"name": selected.name, "ip": selected.ip}, {"name": final.name, "ip": final.ip}],
            "issues": [
                {"reference": "其他组织专属", "reason": "missing_or_unauthorized"},
                {"reference": "不存在", "reason": "missing_or_unauthorized"},
                {"reference": "重名节点", "reason": "ambiguous"},
                {"reference": selected.name, "reason": "duplicate"},
                {"reference": selected.ip, "reason": "duplicate"},
                {"reference": str(selected.pk), "reason": "duplicate"},
            ],
        },
    }
    assert legacy["result"] is False and legacy["error"] == "invalid_target_reference" and "data" not in legacy


def test_exact_reference_report_preserves_primary_only_and_validates_the_entire_request(monkeypatch):
    from apps.node_mgmt.services.node import NodeService

    monkeypatch.setattr(NodeService, "NODE_LIST_PAGE_SIZE_MAX", 500)
    target = _target([1], name="仅按主键", ip="192.0.2.32")
    token = sign_opspilot_job_request(ACTION_SEARCH_TARGETS, ACTOR)

    def lookup(references, **overrides):
        request = {"source": "manual", "exact_refs": references, "primary_only": True, "report_issues": True, **overrides}
        return run_opspilot_action(ACTION_SEARCH_TARGETS, token, ACTOR, request)

    assert lookup([str(target.pk), target.name]) == {
        "result": True,
        "data": {
            "ids": {str(target.pk): str(target.pk)},
            "targets": [{"name": target.name, "ip": target.ip}],
            "issues": [{"reference": target.name, "reason": "missing_or_unauthorized"}],
        },
    }
    assert lookup([str(target.pk)], report_issues=False) == {
        "result": True,
        "data": {"ids": {str(target.pk): str(target.pk)}, "targets": [{"name": target.name, "ip": target.ip}]},
    }
    for references in ([], [str(target.pk), ""], [str(target.pk), "x" * 129], [str(target.pk), 1], [str(target.pk)] * 501):
        response = lookup(references)
        assert response["result"] is False and response["error"] == "invalid_target_reference" and "data" not in response
    assert lookup([str(target.pk)], source="all")["result"] is False
    assert lookup([str(target.pk)], node_type="host")["result"] is False
    assert lookup([str(target.pk)], report_issues=False, node_type="host")["result"] is True


def test_library_target_preflight_grants_no_execution_access():
    script = _script([1])
    target = _target([1])
    body = _library_body(script, target)
    token = sign_opspilot_job_request(ACTION_DESCRIBE_SCRIPT, ACTOR)
    description = run_opspilot_action(ACTION_DESCRIBE_SCRIPT, token, ACTOR, body)
    assert description["data"]["id"] == script.pk
    assert not JobExecution.objects.exists()

    target.team = [2]
    target.save(update_fields=["team"])
    assert _execute(body)["result"] is False
    assert not JobExecution.objects.exists()


def test_signed_manual_execution_rejects_unknown_and_view_only_users(actor_user, mocker):
    target = _target([1])
    script = _script([1])
    rule = GroupDataRule.objects.create(
        name="只读目标", app="job", group_id=1, group_name="作业组织", rules={"target": [{"id": target.pk, "permission": ["View"]}]}
    )
    UserRule.objects.create(username=actor_user.username, domain=actor_user.domain, group_rule=rule)
    dispatch = mocker.patch("apps.job_mgmt.services.celery_dispatch.dispatch_celery_task")
    token = sign_opspilot_job_request(ACTION_LIST_TARGETS, ACTOR)
    listed = run_opspilot_action(ACTION_LIST_TARGETS, token, ACTOR, {"source": "manual"})
    assert [item["id"] for item in listed["data"]["items"]] == [str(target.pk)]
    for actor in (ACTOR, {**ACTOR, "user": "missing"}):
        assert _execute(_library_body(script, target), actor)["result"] is False
    assert not JobExecution.objects.exists()
    dispatch.assert_not_called()


def test_node_execution_intersects_instance_grants_with_the_signed_team(actor_user, mocker):
    from apps.node_mgmt.models import Node
    from apps.node_mgmt.models.cloud_region import CloudRegion
    from apps.node_mgmt.models.sidecar import NodeOrganization

    region = CloudRegion.objects.create(name="execution-region")
    for node_id, team in [("allowed", 1), ("hidden", 1), ("foreign", 2)]:
        node = Node.objects.create(id=node_id, name=node_id, ip="192.0.2.1", operating_system="linux", cloud_region=region)
        NodeOrganization.objects.create(node=node, organization=team)
    grants = [{"id": node_id, "permission": ["View", "Operate"]} for node_id in ("allowed", "foreign")]
    rule = GroupDataRule.objects.create(
        name="指定节点", app="node", group_id=1, group_name="作业组织", rules={"instance": {str(region.pk): grants}}
    )
    UserRule.objects.create(username=actor_user.username, domain=actor_user.domain, group_rule=rule)
    dispatch = mocker.patch("apps.job_mgmt.services.celery_dispatch.dispatch_celery_task", return_value="queued")
    body = {"mode": "custom", "script_type": "shell", "script_content": "echo ok", "target_source": "node_mgmt"}
    for denied in ("hidden", "foreign"):
        assert _execute({**body, "target_ids": ["allowed", denied]})["result"] is False
    assert not JobExecution.objects.exists()
    dispatch.assert_not_called()

    assert _execute({**body, "target_ids": ["allowed"]})["result"] is True
    execution = JobExecution.objects.get()
    assert execution.team == [1]
    assert [item["node_id"] for item in execution.target_list] == ["allowed"]
    dispatch.assert_called_once()


def test_unsigned_request_creates_nothing():
    script = _script([1])
    target = _target([1])
    result = _execute(_library_body(script, target), token="not-a-signature")
    assert result["result"] is False
    assert JobExecution.objects.count() == 0


def test_other_team_script_and_target_create_nothing():
    foreign_script = _script([2])
    own_target = _target([1])
    refused_script = _execute(_library_body(foreign_script, own_target))
    assert refused_script["result"] is False
    assert JobExecution.objects.count() == 0

    own_script = _script([1], content="echo own-script")
    foreign_target = _target([2], name="foreign", ip="10.9.9.9")
    refused_target = _execute(_library_body(own_script, foreign_target))
    assert refused_target["result"] is False
    assert JobExecution.objects.count() == 0


def test_request_body_cannot_replace_actor_or_library_body():
    script = _script([1], content="echo from-library")
    target = _target([1])
    result = _execute(
        _library_body(
            script,
            target,
            script_content="echo HACKED_BODY",
            team=99,
            user="mallory",
            executor="mallory",
        )
    )
    assert result["result"] is True
    execution = JobExecution.objects.get()
    assert execution.script_content == "echo from-library"
    assert execution.team == [1]
    assert execution.created_by == "alice"
    assert execution.executor_user == "alice"
    assert execution.timeout == 77


def test_forbidden_command_creates_nothing_even_when_confirmed():
    DangerousRule.objects.create(
        name="禁止标记",
        pattern="OPS_FORBIDDEN_MARKER",
        level=DangerousLevel.FORBIDDEN,
        is_enabled=True,
        team=[1],
    )
    cache.clear()
    script = _script([1], content="echo OPS_FORBIDDEN_MARKER")
    target = _target([1])
    result = _execute(_library_body(script, target, danger_confirmed=True))
    assert result["code"] == "forbidden"
    assert JobExecution.objects.count() == 0


def test_confirm_command_waits_for_explicit_confirmation():
    DangerousRule.objects.create(
        name="确认标记",
        pattern="OPS_CONFIRM_MARKER",
        level=DangerousLevel.CONFIRM,
        is_enabled=True,
        team=[1],
    )
    cache.clear()
    script = _script([1], content="echo OPS_CONFIRM_MARKER")
    target = _target([1])
    waiting = _execute(_library_body(script, target))
    assert waiting["code"] == "confirm"
    assert "确认标记" in waiting["rules"]
    assert JobExecution.objects.count() == 0

    confirmed = _execute(_library_body(script, target, danger_confirmed=True))
    assert confirmed["result"] is True
    assert JobExecution.objects.count() == 1


@pytest.mark.parametrize("script_type", ["shell", "python", "powershell", "bat"])
def test_custom_script_types_use_default_timeout(script_type):
    os_type = OSType.WINDOWS if script_type in ("powershell", "bat") else OSType.LINUX
    target = _target(
        [1],
        ip=f"10.1.0.{['shell', 'python', 'powershell', 'bat'].index(script_type) + 2}",
        os_type=os_type,
    )
    content = "print('opspilot-ok')" if script_type == "python" else "echo opspilot-ok"
    result = _execute(
        {
            "mode": "custom",
            "script_type": script_type,
            "script_content": content,
            "target_source": "manual",
            "target_ids": [target.id],
        }
    )
    assert result["result"] is True
    execution = JobExecution.objects.get()
    assert execution.script_type == script_type
    assert execution.timeout == 600
    assert execution.script_content == content


def test_script_type_must_match_target_os():
    linux = _target([1], name="linux-1", ip="10.2.0.1", os_type=OSType.LINUX)
    windows = _target([1], name="win-1", ip="10.2.0.2", os_type=OSType.WINDOWS)
    shell = _script([1], content="echo opspilot-ok", script_type="shell")
    refused = _execute(_library_body(shell, windows))
    assert refused["result"] is False
    assert "只能执行 powershell、bat" in refused["message"]
    assert "win-1 是 Windows" in refused["message"]
    assert JobExecution.objects.count() == 0

    unknown = _target([1], name="mystery", ip="10.2.0.3")
    Target.objects.filter(id=unknown.id).update(os_type="")
    unknown_result = _execute(_library_body(shell, unknown))
    assert unknown_result["result"] is False
    assert "操作系统未知" in unknown_result["message"]
    assert JobExecution.objects.count() == 0

    accepted = _execute(
        {
            "mode": "custom",
            "script_type": "bat",
            "script_content": "echo opspilot-ok",
            "target_source": "manual",
            "target_ids": [windows.id],
        }
    )
    assert accepted["result"] is True
    assert JobExecution.objects.get().script_type == "bat"
    linux_shell = _execute(_library_body(shell, linux))
    assert linux_shell["result"] is True


def test_query_returns_output_without_script_body():
    def finish(task_func, execution):
        execution.status = ExecutionStatus.SUCCESS
        execution.success_count = 1
        execution.failed_count = 0
        execution.execution_results = [
            {
                "name": "web-1",
                "ip": "10.0.0.8",
                "status": ExecutionStatus.SUCCESS,
                "stdout": "STDOUT_SECRET",
                "stderr": "STDERR_SECRET",
                "exit_code": 0,
            }
        ]
        execution.save()
        return "queued"

    script = _script([1], content="echo from-library")
    target = _target([1])
    from apps.job_mgmt.services import celery_dispatch

    celery_dispatch.dispatch_celery_task = finish
    created = _execute(_library_body(script, target))
    token = sign_opspilot_job_request(ACTION_QUERY, ACTOR)
    queried = run_opspilot_action(ACTION_QUERY, token, ACTOR, {"task_id": created["data"]["task_id"], "script_content": "echo from-library"})
    assert queried["data"]["results"][0]["stdout"] == "STDOUT_SECRET"
    assert "script_content" not in queried["data"]


def _distribute(body, files=(("demo.txt", b"abc"),)):
    token = sign_opspilot_job_request(ACTION_DISTRIBUTE, ACTOR)
    return run_opspilot_distribute(token, ACTOR, body, list(files))


def test_missing_path_or_strategy_does_not_store_file():
    target = _target([1])
    missing_path = _distribute({"target_source": "manual", "target_ids": [target.id], "overwrite_strategy": "skip"})
    assert missing_path["code"] == "need_path"
    missing_strategy = _distribute({"target_source": "manual", "target_ids": [target.id], "target_path": "/data/opspilot-deliver"})
    assert missing_strategy["code"] == "need_overwrite"
    assert DistributionFile.objects.count() == 0
    assert JobExecution.objects.count() == 0


def test_forbidden_path_does_not_store_file():
    DangerousPath.objects.create(
        name="禁止目录",
        pattern="/data/blocked-opspilot",
        match_type=MatchType.EXACT,
        level=DangerousLevel.FORBIDDEN,
        is_enabled=True,
        team=[1],
    )
    cache.clear()
    target = _target([1])
    result = _distribute(
        {
            "target_source": "manual",
            "target_ids": [target.id],
            "target_path": "/data/blocked-opspilot",
            "overwrite_strategy": "skip",
            "danger_confirmed": True,
        }
    )
    assert result["code"] == "forbidden"
    assert DistributionFile.objects.count() == 0


def test_confirmed_distribute_stores_file_for_current_team():
    target = _target([1])
    result = _distribute(
        {
            "target_source": "manual",
            "target_ids": [target.id],
            "target_path": "/data/opspilot-deliver",
            "overwrite_strategy": "skip",
            "team": 99,
            "executor": "mallory",
        }
    )
    assert result["result"] is True
    stored = DistributionFile.objects.get()
    assert stored.team == 1
    execution = JobExecution.objects.get()
    assert execution.executor_user == "alice"
    assert execution.target_path == "/data/opspilot-deliver"


def test_nats_distribute_uses_file_key_not_request_bytes(monkeypatch):
    unsigned = job_opspilot_action(
        {
            "action": ACTION_DISTRIBUTE,
            "body": {"files": "abc"},
            "files": [{"name": "demo.txt", "file_key": "secrets/demo.txt"}],
        }
    )
    assert unsigned["result"] is False
    assert DistributionFile.objects.count() == 0

    target = _target([1])
    token = sign_opspilot_job_request(ACTION_DISTRIBUTE, ACTOR)
    body = {
        "target_source": "manual",
        "target_ids": [target.id],
        "target_path": "/data/opspilot-deliver",
        "overwrite_strategy": "skip",
    }
    rejected = job_opspilot_action(
        {
            "action": ACTION_DISTRIBUTE,
            "_internal_auth": token,
            "user_info": ACTOR,
            "body": body,
            "files": [{"name": "demo.txt", "file_key": "secrets/demo.txt"}],
        }
    )
    assert rejected["result"] is False
    assert DistributionFile.objects.count() == 0

    prepared = run_opspilot_distribute(token, ACTOR, {**body, "prepare": True}, [{"name": "demo.txt", "size": 4}])
    assert prepared == {"result": True, "code": "ready"}
    assert DistributionFile.objects.count() == 0

    monkeypatch.setattr("apps.job_mgmt.services.opspilot_gateway._job_object_size", lambda file_key: 4)
    accepted = job_opspilot_action(
        {
            "action": ACTION_DISTRIBUTE,
            "_internal_auth": token,
            "user_info": ACTOR,
            "body": body,
            "files": [{"name": "demo.txt", "file_key": "job-files/2026/11/04/" + ("a" * 21) + ".txt"}],
        }
    )
    assert accepted["result"] is True
    assert DistributionFile.objects.get().file_key.startswith("job-files/")
    assert DistributionFile.objects.get().team == 1


def test_list_playbook_scripts_returns_paths_without_file_body():
    Playbook.objects.create(
        name="nginx",
        version="v1.2.0",
        team=[1],
        readme="SECRET_README",
        file_list=[
            {
                "name": "deploy",
                "type": "directory",
                "children": [
                    {"name": "playbook.yml", "type": "file", "content": "SECRET_PLAYBOOK"},
                    {"name": "README.md", "type": "file"},
                    {"name": "..", "type": "file"},
                ],
            }
        ],
        params=[{"name": "port", "default": 80, "description": "listen"}],
    )
    Playbook.objects.create(
        name="foreign",
        team=[2],
        file_list=[{"name": "playbook.yml", "type": "file"}],
    )
    token = sign_opspilot_job_request(ACTION_LIST_PLAYBOOK_SCRIPTS, ACTOR)
    denied = run_opspilot_action(ACTION_LIST_PLAYBOOK_SCRIPTS, "not-a-signature", ACTOR, {"path": "playbook.yml"})
    assert denied["result"] is False

    listed = run_opspilot_action(ACTION_LIST_PLAYBOOK_SCRIPTS, token, ACTOR, {"name": "nginx", "path": "playbook.yml"})
    assert listed["result"] is True
    assert listed["data"]["count"] == 1
    item = listed["data"]["items"][0]
    assert item["paths"] == ["deploy/playbook.yml"]
    assert item["version"] == "v1.2.0"
    assert item["params"][0]["name"] == "port"
    assert item["params"][0]["default"] == 80
    assert "readme" not in item
    assert "content" not in item
    rendered = str(listed)
    assert "SECRET_README" not in rendered
    assert "SECRET_PLAYBOOK" not in rendered


@pytest.mark.parametrize(
    "filters",
    [
        {"days": 0},
        {"limit": 101},
        {"cursor": -1},
        {"scheduled_task_id": "bad"},
        {"start_time": "2026-01-02T00:00:00Z", "end_time": "2026-01-01T00:00:00Z"},
    ],
)
def test_execution_history_rejects_invalid_filters(filters):
    from apps.rpc.job_opspilot import ACTION_LIST_EXECUTIONS

    token = sign_opspilot_job_request(ACTION_LIST_EXECUTIONS, ACTOR)
    result = run_opspilot_action(ACTION_LIST_EXECUTIONS, token, ACTOR, filters)
    assert result["result"] is False
    assert next(iter(filters)) in result["message"]


def test_execution_history_requires_signed_actor_menu_and_instance_scope(actor_user, mocker):
    from apps.rpc.job_opspilot import ACTION_LIST_EXECUTIONS

    own, _, foreign = [JobExecution.objects.create(team=[team], name="任务", job_type="script") for team in (1, 1, 2)]
    body = {"is_superuser": True, "team": 2, "user": "admin"}
    token = sign_opspilot_job_request(ACTION_LIST_EXECUTIONS, ACTOR)
    assert run_opspilot_action(ACTION_LIST_EXECUTIONS, sign_opspilot_job_request(ACTION_QUERY, ACTOR), ACTOR, body)["result"] is False
    assert run_opspilot_action(ACTION_LIST_EXECUTIONS, token, ACTOR, body)["result"] is False

    menu, _ = Menu.objects.get_or_create(app="job", name="job_record-View")
    role = Role.objects.create(app="job", name="查询指定作业", menu_list=[menu.pk])
    actor_user.role_list = [role.pk]
    actor_user.save(update_fields=["role_list"])
    rules = mocker.patch(
        "apps.job_mgmt.services.opspilot_execution_history.get_permission_rules",
        return_value={"team": [], "instance": [{"id": own.id}, {"id": foreign.id}]},
    )
    result = run_opspilot_action(ACTION_LIST_EXECUTIONS, token, ACTOR, body)
    assert [item["task_id"] for item in result["data"]["items"]] == [own.id]
    assert rules.call_args.args[1:] == (1, "job_mgmt", "job_execution")
    rules.return_value = {}
    assert run_opspilot_action(ACTION_LIST_EXECUTIONS, token, ACTOR, {})["data"]["items"] == []
    actor_user.disabled = True
    actor_user.save(update_fields=["disabled"])
    assert run_opspilot_action(ACTION_LIST_EXECUTIONS, token, ACTOR, body)["result"] is False


def test_preview_returns_library_facts_without_creating_a_job():
    script = _script([1], content="echo preview-secret")
    target = _target([1])
    token = sign_opspilot_job_request(ACTION_PREVIEW, ACTOR)
    result = run_opspilot_action(
        ACTION_PREVIEW,
        token,
        ACTOR,
        {
            "kind": "script",
            "target_source": "manual",
            "target_ids": [target.id],
            "script_id": script.id,
        },
    )
    assert result["result"] is True
    assert result["data"]["script"]["name"] == script.name
    assert result["data"]["script"]["id"] == script.id
    assert "content" not in result["data"]["script"]
    assert "echo preview-secret" not in str(result)
    assert result["data"]["targets"][0]["id"] == str(target.id)
    assert not JobExecution.objects.exists()


def test_register_files_records_keys_without_creating_a_job(monkeypatch):
    monkeypatch.setattr("apps.job_mgmt.services.opspilot_gateway._job_object_size", lambda file_key: 8)
    token = sign_opspilot_job_request(ACTION_REGISTER_FILES, ACTOR)
    file_key = "job-files/2026/12/21/abcdefghijklmnopqrstu.txt"
    result = run_opspilot_action(
        ACTION_REGISTER_FILES,
        token,
        ACTOR,
        {"files": [{"name": "demo.txt", "file_key": file_key}]},
    )
    assert result["result"] is True
    assert result["data"]["file_keys"] == [file_key]
    stored = DistributionFile.objects.get(file_key=file_key)
    assert stored.team == 1
    assert not JobExecution.objects.exists()
