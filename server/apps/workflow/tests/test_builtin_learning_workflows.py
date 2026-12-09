import pytest

from apps.workflow.models import Workflow
from apps.workflow.services.builtin_learning_workflows import (
    LEARNING_BRANCH_JOIN_KEY,
    LEARNING_CONDITION_EXITS_KEY,
    LEARNING_GROUPS_RELATION_KEY,
    LEARNING_JOIN_KEY,
    LEARNING_JOIN_TIMEOUT_SECONDS,
    build_builtin_learning_workflows,
    compile_learning_workflow,
    ensure_builtin_learning_workflows,
)
from apps.workflow.services.builtin_workflows import builtin_engine_name
from apps.workflow.services.definitions import _walk_tasks


def _by_key():
    return {item["key"]: item for item in build_builtin_learning_workflows()}


def _task(definition, reference):
    for task in definition["tasks"]:
        if task["taskReferenceName"] == reference:
            return task
    raise AssertionError(reference)


def _join_ons(tasks):
    found = []
    for task in _walk_tasks(tasks):
        if task.get("type") == "JOIN":
            found.append((task["taskReferenceName"], list(task.get("joinOn") or [])))
    return found


def test_learning_templates_keep_group_relation_and_join_shape():
    items = _by_key()
    assert [item["name"] for item in build_builtin_learning_workflows()] == [
        "Demo 实例：条件组多出口分流",
        "Demo 实例：条件组间 OR",
        "Demo 实例：汇聚三入一出",
        "Demo 实例：条件组分支后再汇聚",
    ]
    assert all("[TDD/BDD]" not in item["name"] and "学习用" not in item["name"] for item in items.values())
    assert all(item["description"].startswith("Demo 实例，") for item in items.values())
    assert all(len(item["description"]) <= 500 for item in items.values())

    exits = items[LEARNING_CONDITION_EXITS_KEY]
    fail = exits["metadata"]["condition_nodes"]["condition_a"]["exits"][1]
    assert fail["groupsRelation"] == "AND"
    assert fail["groups"][0]["logic"] == "OR"
    assert "logic" not in exits["metadata"]["condition_nodes"]["condition_a"]
    expression = _task(exits["definition"], "condition_a")["expression"]
    assert expression.startswith("($.left_0 == $.right_0) ? 'success'")
    assert "($.left_1 != $.right_1 || $.left_2.indexOf($.right_2) >= 0) ? 'fail'" in expression

    grouped = items[LEARNING_GROUPS_RELATION_KEY]
    publish = grouped["metadata"]["condition_nodes"]["condition_e"]["exits"][0]
    assert publish["groupsRelation"] == "OR"
    assert [group["logic"] for group in publish["groups"]] == ["AND", "AND"]
    grouped_expression = _task(grouped["definition"], "condition_e")["expression"]
    assert grouped_expression.startswith("(($.left_0 == $.right_0 && $.left_1 == $.right_1) || ($.left_2 == $.right_2))")
    assert _task(grouped["definition"], "condition_e")["inputParameters"]["left_2"] == "${workflow.input.force_release}"

    joined = items[LEARNING_JOIN_KEY]
    incoming = [edge["source"] for edge in joined["metadata"]["edges"] if edge["target"] == "join_z"]
    assert incoming == ["pull_hosts", "pull_ticket", "confirm_backup"]
    gate = _task(joined["definition"], "join_z")
    assert gate["timeoutSeconds"] == LEARNING_JOIN_TIMEOUT_SECONDS
    assert gate["timeoutPolicy"] == "TIME_OUT_WF"
    assert gate["joinOn"] == incoming

    mixed = items[LEARNING_BRANCH_JOIN_KEY]
    join_edges = [edge for edge in mixed["metadata"]["edges"] if edge["target"] == "join_y"]
    assert [edge["source"] for edge in join_edges] == ["approve", "backup"]
    assert all("sourceHandle" not in edge for edge in join_edges)


def test_compiled_join_waits_only_for_reachable_inputs():
    items = _by_key()
    _, joined = compile_learning_workflow(items[LEARNING_JOIN_KEY])
    assert _join_ons(joined["tasks"]) == [("join_z", ["pull_hosts", "pull_ticket", "confirm_backup"])]

    _, mixed = compile_learning_workflow(items[LEARNING_BRANCH_JOIN_KEY])
    assert _join_ons(mixed["tasks"]) == [("join_y", ["approve", "backup"])]
    assert "notify_skip" not in _join_ons(mixed["tasks"])[0][1]


@pytest.mark.django_db
def test_ensure_builtin_learning_workflows_removes_existing_demo_templates():
    demo = Workflow.objects.create(
        name="Demo 实例：汇聚三入一出",
        team=[1],
        definition={"tasks": []},
        canvas_metadata={},
        engine_name=builtin_engine_name(1, LEARNING_JOIN_KEY),
        is_builtin=True,
        status=Workflow.Status.PUBLISHED,
        current_version=1,
        enabled=True,
    )
    kept = Workflow.objects.create(
        name="Linux 主机巡检（Excel）",
        team=[1],
        definition={"tasks": []},
        canvas_metadata={},
        engine_name=builtin_engine_name(1, "health_excel"),
        is_builtin=True,
        status=Workflow.Status.PUBLISHED,
        current_version=1,
        enabled=True,
    )

    retired = ensure_builtin_learning_workflows(team_id=1, username="admin", domain="domain.com")
    again = ensure_builtin_learning_workflows(team_id=1, username="admin", domain="domain.com")

    demo.refresh_from_db()
    assert [item.pk for item in retired] == [demo.pk]
    assert again == []
    assert demo.deleted_at is not None
    assert demo.enabled is False
    assert Workflow.objects.filter(pk=demo.pk).count() == 0
    assert Workflow.objects.filter(pk=kept.pk, is_builtin=True).count() == 1
