import pytest

from apps.mlops import nats_api
from apps.mlops.constants import TrainJobStatus
from apps.mlops.models.log_clustering import LogClusteringServing, LogClusteringTrainJob
from apps.system_mgmt.models.menu import Menu
from apps.system_mgmt.models.role import Role
from apps.system_mgmt.models.user import Group, User

pytestmark = [pytest.mark.django_db, pytest.mark.integration]


def _serving(team, *, name=None, port=3000, builtin=False):
    label = name or f"serving-{team}"
    train_job = LogClusteringTrainJob.objects.create(
        name=f"job-{label}",
        description="",
        team=[team],
        status=TrainJobStatus.COMPLETED,
        algorithm="Spell",
        dataset_version=None,
        hyperopt_config={},
        is_builtin=builtin,
    )
    return LogClusteringServing.objects.create(
        name=name or f"serving-{team}",
        description="",
        team=[team],
        train_job=train_job,
        model_version="latest",
        status="inactive",
        container_info={"port": port} if port else {},
        is_builtin=builtin,
    )


def _actor(*, with_permission=True, username="cluster-user"):
    menu = Menu.objects.create(
        name="log_clustering-Predict",
        display_name="Predict",
        url="/mlops/log-predict",
        app="mlops",
    )
    role = Role.objects.create(name=f"role-{username}", app="mlops", menu_list=[menu.id] if with_permission else [])
    group_row = Group.objects.create(name=f"team-{username}", parent_id=0)
    user = User.objects.create(
        username=username,
        display_name=username,
        email=f"{username}@example.com",
        password="x",
        domain="domain.com",
        group_list=[group_row.id],
        role_list=[role.id],
    )
    return {
        "username": user.username,
        "domain": user.domain,
        "team_id": group_row.id,
        "locale": "zh-Hans",
    }, group_row.id


def _patch_team_contains(monkeypatch):
    original = LogClusteringServing.objects.filter

    def _filter(**kwargs):
        team_id = kwargs.pop("team__contains", None)
        queryset = original(**kwargs)
        if team_id is None:
            return queryset
        matched = [row.id for row in queryset if team_id in (row.team or [])]
        return original(id__in=matched)

    monkeypatch.setattr(LogClusteringServing.objects, "filter", _filter)


def _record_posts(monkeypatch):
    posts = []

    class FakeResponse:
        status_code = 200
        text = ""

        def json(self):
            return {"success": True, "summary": {"unknown_logs": 0}}

    def _post(*args, **kwargs):
        posts.append(kwargs.get("json"))
        return FakeResponse()

    monkeypatch.setattr("apps.mlops.views.log_clustering.requests.post", _post)
    monkeypatch.setattr(
        "apps.mlops.views.log_clustering.build_predict_url",
        lambda serving_id, container_info: "http://fake/predict",
    )
    return posts


def test_predict_log_clustering_rejects_missing_permission_before_http(monkeypatch):
    posts = _record_posts(monkeypatch)
    actor, team_id = _actor(with_permission=False)
    serving = _serving(team_id)

    result = nats_api.predict_log_clustering_serving(serving.id, ["disk error"], config={"window": 3}, actor_context=actor)

    assert result["result"] is False
    assert result["message"] == "没有日志聚类预测权限"
    assert posts == []


def test_predict_log_clustering_rejects_other_organization_before_http(monkeypatch):
    posts = _record_posts(monkeypatch)
    actor, _team_id = _actor(username="org-a")
    other = Group.objects.create(name="team-other", parent_id=0)
    serving = _serving(other.id)

    result = nats_api.predict_log_clustering_serving(serving.id, ["disk error"], actor_context=actor)

    assert result["result"] is False
    assert result["message"] == "预测服务不在当前组织"
    assert posts == []


def test_predict_log_clustering_posts_the_request_container(monkeypatch):
    posts = _record_posts(monkeypatch)
    actor, team_id = _actor(username="ok-cluster")
    serving = _serving(team_id)

    result = nats_api.predict_log_clustering_serving(
        serving.id,
        ["disk error"],
        config={"return_details": False, "max_samples": 5},
        actor_context=actor,
    )

    assert result["result"] is True
    assert posts == [{"request": {"data": ["disk error"], "config": {"return_details": False, "max_samples": 5}}}]


def test_binding_list_keeps_only_log_servings_that_can_predict(monkeypatch):
    monkeypatch.delenv("MLOPS_PRESET_BASE_URL", raising=False)
    _patch_team_contains(monkeypatch)
    _actor_row, team_id = _actor(username="binding-list")
    ready = _serving(team_id, name="ready")
    _serving(team_id, name="no-port", port=0)
    _serving(team_id, name="preset", port=0, builtin=True)

    listed = nats_api.get_mlops_module_data(
        "serving",
        "log_clustering_serving",
        1,
        50,
        team_id,
        actor_context={"is_superuser": False, "group_list": [team_id], "locale": "zh-Hans"},
        predictable_only=True,
    )

    assert listed["result"] is True
    assert {item["name"] for item in listed["items"]} == {ready.name}

    monkeypatch.setenv("MLOPS_PRESET_BASE_URL", "http://mlops-preset:3000")
    with_preset = nats_api.get_mlops_module_data(
        "serving",
        "log_clustering_serving",
        1,
        50,
        team_id,
        actor_context={"is_superuser": False, "group_list": [team_id], "locale": "zh-Hans"},
        predictable_only=True,
    )
    assert {item["name"] for item in with_preset["items"]} == {"ready", "preset"}
