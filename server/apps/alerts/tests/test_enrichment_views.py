# -- coding: utf-8 --
"""告警丰富规则 L1.5 视图集与序列化器测试。"""

import pytest

# ============================================================
# Task 1: EnrichmentRuleModelSerializer
# ============================================================


@pytest.mark.django_db
def test_serializer_roundtrips_all_rule_fields():
    from apps.alerts.serializers.enrichment import EnrichmentRuleModelSerializer

    payload = {
        "name": "测试规则",
        "is_active": True,
        "match_rules": [],
        "provider_type": "cmdb",
        "input_binding": {"model_id": "resource_type", "inst_uuid": "resource_id"},
        "provider_config": {},
        "output_projection": [{"source": "responsible_person", "as": "owner"}],
        "on_multiple": "first",
        "namespace": "cmdb",
    }
    s = EnrichmentRuleModelSerializer(data=payload)
    assert s.is_valid(), s.errors
    obj = s.save()
    assert obj.input_binding == {"model_id": "resource_type", "inst_uuid": "resource_id"}
    assert obj.output_projection == [{"source": "responsible_person", "as": "owner"}]


@pytest.mark.django_db
def test_serializer_rejects_bad_on_multiple():
    from apps.alerts.serializers.enrichment import EnrichmentRuleModelSerializer

    s = EnrichmentRuleModelSerializer(data={"name": "x", "on_multiple": "nonsense"})
    assert not s.is_valid()
    assert "on_multiple" in s.errors


@pytest.mark.django_db
def test_serializer_rejects_legacy_id_binding_and_empty_projection():
    from apps.alerts.serializers.enrichment import EnrichmentRuleModelSerializer

    base = {
        "name": "旧配置",
        "provider_type": "cmdb",
        "namespace": "legacy_cmdb",
        "input_binding": {"model_id": "resource_type", "_id": "resource_id"},
        "output_projection": [{"source": "owner"}],
    }
    legacy_binding = EnrichmentRuleModelSerializer(data=base)
    empty_projection = EnrichmentRuleModelSerializer(
        data={
            **base,
            "input_binding": {"model_id": "resource_type", "inst_uuid": "resource_id"},
            "output_projection": [],
        }
    )

    assert not legacy_binding.is_valid()
    assert "input_binding" in legacy_binding.errors
    assert not empty_projection.is_valid()
    assert "output_projection" in empty_projection.errors


def test_serializer_accepts_cmdb_id_input_binding():
    from apps.alerts.serializers.enrichment import EnrichmentRuleModelSerializer

    binding = EnrichmentRuleModelSerializer().validate_input_binding({"model_id": "resource_type", "inst_uuid": "cmdb_id"})
    assert binding == {"model_id": "resource_type", "inst_uuid": "cmdb_id"}


def test_serializer_accepts_dotted_projection_alias():
    from apps.alerts.serializers.enrichment import EnrichmentRuleModelSerializer

    serializer = EnrichmentRuleModelSerializer()
    dotted = [{"source": "application.inst_name"}]
    renamed = [{"source": "application.operator", "as": "application.operator"}]
    custom = [{"source": "application.inst_name", "as": "app_name"}]
    assert serializer.validate_output_projection(dotted) == dotted
    assert serializer.validate_output_projection(renamed) == renamed
    assert serializer.validate_output_projection(custom) == custom


def test_serializer_rejects_invalid_dotted_projection_alias():
    from rest_framework.exceptions import ValidationError

    from apps.alerts.serializers.enrichment import EnrichmentRuleModelSerializer

    serializer = EnrichmentRuleModelSerializer()
    for invalid in (
        [{"source": "application.inst_name", "as": "application."}],
        [{"source": "application.inst_name", "as": ".operator"}],
        [{"source": "application.inst_name", "as": "app..name"}],
        [{"source": "1app.name"}],
    ):
        with pytest.raises(ValidationError):
            serializer.validate_output_projection(invalid)


def test_namespace_still_rejects_dots():
    from rest_framework.exceptions import ValidationError

    from apps.alerts.serializers.enrichment import EnrichmentRuleModelSerializer

    with pytest.raises(ValidationError):
        EnrichmentRuleModelSerializer().validate_namespace("cmdb.custom")


@pytest.mark.django_db
def test_serializer_persists_dotted_projection_alias():
    from apps.alerts.serializers.enrichment import EnrichmentRuleModelSerializer

    payload = {
        "name": "带点出参",
        "is_active": True,
        "match_rules": [],
        "provider_type": "cmdb",
        "input_binding": {"model_id": "resource_type", "inst_uuid": "resource_id"},
        "provider_config": {},
        "output_projection": [{"source": "application.inst_name", "as": "application.inst_name"}],
        "on_multiple": "first",
        "namespace": "cmdb",
    }
    serializer = EnrichmentRuleModelSerializer(data=payload)
    assert serializer.is_valid(), serializer.errors
    obj = serializer.save()
    assert obj.output_projection == [{"source": "application.inst_name", "as": "application.inst_name"}]


# ============================================================
# Task 2: EnrichmentRuleModelFilter
# ============================================================


@pytest.mark.django_db
def test_filter_by_name_icontains():
    from apps.alerts.filters.enrichment import EnrichmentRuleModelFilter
    from apps.alerts.models.enrichment import EnrichmentRule

    EnrichmentRule.objects.create(name="CMDB资源丰富", provider_type="cmdb")
    EnrichmentRule.objects.create(name="其它规则", provider_type="cmdb")
    f = EnrichmentRuleModelFilter(data={"name": "cmdb"}, queryset=EnrichmentRule.objects.all())
    assert f.qs.count() == 1
    assert f.qs.first().name == "CMDB资源丰富"


# ============================================================
# Task 3 + 4: EnrichmentRuleModelViewSet CRUD 集成测试
# ============================================================


@pytest.fixture
def superuser_client(authenticated_user):
    """api_client with is_superuser=True so HasPermission is bypassed."""
    from rest_framework.test import APIClient

    authenticated_user.is_superuser = True
    client = APIClient()
    client.force_authenticate(user=authenticated_user)
    client.cookies["current_team"] = "1"
    return client


@pytest.mark.django_db
def test_viewset_list_create_delete(superuser_client):
    # 创建
    payload = {
        "name": "视图测试规则",
        "is_active": True,
        "match_rules": [],
        "provider_type": "cmdb",
        "input_binding": {"model_id": "resource_type", "inst_uuid": "resource_id"},
        "provider_config": {},
        "output_projection": [{"source": "owner"}],
        "on_multiple": "first",
        "namespace": "cmdb_custom",
    }
    resp = superuser_client.post("/api/v1/alerts/api/enrichment/", payload, format="json")
    assert resp.status_code == 201, resp.content
    rule_id = resp.data["id"]

    # 列表 — CustomPageNumberPagination returns {"count": n, "items": [...]} under data key
    # when no page_size param, paginate_queryset returns None → no pagination wrapper
    resp = superuser_client.get("/api/v1/alerts/api/enrichment/")
    assert resp.status_code == 200
    data = resp.data
    # Without page_size, pagination is skipped; data is a list
    if isinstance(data, dict):
        names = [r["name"] for r in (data.get("items") or data.get("results") or [])]
    else:
        names = [r["name"] for r in data]
    assert "视图测试规则" in names

    # 删除 — renderer changes 204 DELETE → 200
    resp = superuser_client.delete(f"/api/v1/alerts/api/enrichment/{rule_id}/")
    assert resp.status_code in (200, 204), resp.content


@pytest.mark.django_db
def test_viewset_list_is_scoped_to_current_team(superuser_client):
    from apps.alerts.models.enrichment import EnrichmentRule

    EnrichmentRule.objects.create(name="team-1", provider_type="cmdb", team=[1])
    EnrichmentRule.objects.create(name="team-2", provider_type="cmdb", team=[2])
    EnrichmentRule.objects.create(
        name="内置-CMDB资源丰富",
        preset_key="builtin_cmdb_resource",
        provider_type="cmdb",
        team=[],
    )
    superuser_client.cookies["current_team"] = "1"

    response = superuser_client.get("/api/v1/alerts/api/enrichment/")

    assert response.status_code == 200
    data = response.json().get("data", response.json())
    items = data.get("items", data) if isinstance(data, dict) else data
    assert {item["name"] for item in items} == {"team-1", "内置-CMDB资源丰富"}


# ============================================================
# Task 5: metrics action 采纳漏斗
# ============================================================


@pytest.mark.django_db
def test_metrics_reports_adoption_funnel(superuser_client):
    from apps.alerts.models.enrichment import EnrichmentRule

    EnrichmentRule.objects.create(
        name="内置-CMDB资源丰富",
        preset_key="builtin_cmdb_resource",
        provider_type="cmdb",
        is_active=True,
        team=[1],
    )
    EnrichmentRule.objects.create(name="用户自建规则", provider_type="cmdb", is_active=False, team=[1])

    resp = superuser_client.get("/api/v1/alerts/api/enrichment/metrics/")
    assert resp.status_code == 200
    data = resp.data
    assert data["total_rules"] == 2
    assert data["active_rules"] == 1
    assert data["user_created_rules"] == 1  # 排除"内置-"前缀
    assert "enriched_alert_ratio" in data
    assert set(data["runtime"]) == {"batch_total", "summary", "providers"}
    assert 0.0 <= data["enriched_alert_ratio"] <= 1.0


@pytest.mark.django_db
def test_create_rejects_team_outside_current_scope(superuser_client):
    from apps.alerts.models.enrichment import EnrichmentRule

    response = superuser_client.post(
        "/api/v1/alerts/api/enrichment/",
        {"name": "越权规则", "provider_type": "cmdb", "team": [2]},
        format="json",
    )

    assert response.status_code == 400
    assert response.json()["message"].startswith("team:")
    assert not EnrichmentRule.objects.filter(name="越权规则").exists()


@pytest.mark.django_db
def test_create_rejects_namespace_collision_in_current_team(superuser_client):
    from apps.alerts.models.enrichment import EnrichmentRule

    EnrichmentRule.objects.create(name="existing", provider_type="cmdb", namespace="asset_owner", team=[1])
    response = superuser_client.post(
        "/api/v1/alerts/api/enrichment/",
        {
            "name": "collision",
            "provider_type": "cmdb",
            "namespace": "asset_owner",
            "input_binding": {"model_id": "resource_type", "inst_uuid": "resource_id"},
            "output_projection": [{"source": "owner"}],
        },
        format="json",
    )

    assert response.status_code == 400
    assert response.json()["message"].startswith("namespace:")
    assert list(EnrichmentRule.objects.filter(namespace="asset_owner").values_list("name", flat=True)) == ["existing"]


@pytest.mark.django_db
def test_superuser_can_stop_and_delete_builtin_preset(superuser_client):
    from apps.alerts.models.enrichment import EnrichmentRule

    preset = EnrichmentRule.objects.create(
        name="内置-CMDB资源丰富",
        preset_key="builtin_cmdb_resource",
        provider_type="cmdb",
        namespace="cmdb",
        input_binding={"model_id": "resource_type", "inst_uuid": "resource_id"},
        output_projection=[{"source": "owner"}],
        team=[],
    )

    patch_response = superuser_client.patch(
        f"/api/v1/alerts/api/enrichment/{preset.id}/",
        {"is_active": False},
        format="json",
    )
    delete_response = superuser_client.delete(f"/api/v1/alerts/api/enrichment/{preset.id}/")

    assert patch_response.status_code == 200
    assert patch_response.data["is_active"] is False
    assert delete_response.status_code in (200, 204)


# ============================================================
# Task 6: enrichment 字段在 Alert/Event API 可读
# ============================================================


@pytest.mark.django_db
def test_alert_serializer_exposes_enrichment_readable(authenticated_user):
    """钉死 enrichment 字段在 Alert 序列化器中可读（非 write_only）。"""
    from unittest.mock import MagicMock, patch

    from apps.alerts.models.models import Alert
    from apps.alerts.serializers.alert import AlertModelSerializer

    request = MagicMock()
    request.user = authenticated_user
    request.COOKIES = {"current_team": "0"}

    empty_rules = {"team": [], "instance": []}
    with patch("apps.core.utils.serializers.get_permission_rules", return_value=empty_rules):
        alert = Alert(enrichment={"cmdb": {"owner": "alice"}})
        data = AlertModelSerializer(alert, context={"request": request}).data
    assert data.get("enrichment") == {"cmdb": {"owner": "alice"}}


@pytest.mark.django_db
def test_event_serializer_exposes_enrichment_readable(authenticated_user):
    """钉死 enrichment 字段在 Event 序列化器中可读（非 write_only）。"""
    from unittest.mock import MagicMock, patch

    from apps.alerts.models.models import Event
    from apps.alerts.serializers.event import EventModelSerializer

    request = MagicMock()
    request.user = authenticated_user
    request.COOKIES = {"current_team": "0"}

    empty_rules = {"team": [], "instance": []}
    # Mock source on an Event instance to avoid RelatedObjectDoesNotExist
    event = MagicMock(spec=Event)
    event.enrichment = {"cmdb": {"owner": "alice"}}
    event.source.name = "test-source"
    # Make it look like a model instance for the serializer
    event._state = MagicMock()
    event.pk = None

    with patch("apps.core.utils.serializers.get_permission_rules", return_value=empty_rules):
        data = EventModelSerializer(event, context={"request": request}).data
    assert data.get("enrichment") == {"cmdb": {"owner": "alice"}}


@pytest.mark.django_db
def test_cmdb_context_fields_lists_application_and_system_attrs(superuser_client):
    from unittest.mock import patch

    attrs = {
        "application": [{"attr_id": "inst_name", "attr_name": "应用名称", "attr_type": "str"}],
        "system": [{"attr_id": "operator", "attr_name": "运维人员", "attr_type": "user"}],
    }

    def search_model_attrs(**kwargs):
        params = kwargs.get("params") or kwargs
        return attrs[params["model_id"]]

    with patch("apps.alerts.views.enrichment.CMDB") as mock_cmdb:
        mock_cmdb.return_value.search_model_attrs.side_effect = search_model_attrs
        resp = superuser_client.get("/api/v1/alerts/api/enrichment/cmdb_context_fields/")
    assert resp.status_code == 200, resp.content
    groups = {item["model_id"]: item for item in resp.data["groups"]}
    assert groups["application"]["fields"][0]["source"] == "application.inst_name"
    assert groups["system"]["fields"][0]["source"] == "system.operator"


@pytest.mark.django_db
def test_cmdb_context_fields_empty_when_cmdb_unavailable(superuser_client):
    from unittest.mock import patch

    with patch("apps.alerts.views.enrichment.CMDB") as mock_cmdb:
        mock_cmdb.side_effect = RuntimeError("cmdb down")
        resp = superuser_client.get("/api/v1/alerts/api/enrichment/cmdb_context_fields/")
    assert resp.status_code == 200
    assert resp.data == {"groups": []}


@pytest.mark.django_db
def test_cmdb_context_fields_empty_when_cmdb_rpc_times_out(superuser_client, caplog):
    import logging
    from unittest.mock import patch

    from apps.rpc.exceptions import RpcTimeoutError

    with patch("apps.alerts.views.enrichment.CMDB") as mock_cmdb:
        mock_cmdb.return_value.search_model_attrs.side_effect = RpcTimeoutError("bklite", "search_model_attrs", 3)
        with caplog.at_level(logging.WARNING, logger="alert"):
            resp = superuser_client.get("/api/v1/alerts/api/enrichment/cmdb_context_fields/")
    assert resp.status_code == 200
    assert resp.data == {"groups": []}
    warning = next(record for record in caplog.records if record.name == "alert" and record.levelno == logging.WARNING)
    assert warning.msg == "[Enrichment] 读取 CMDB 模型字段失败 model_id=%s"
    assert warning.args == ("application",)
    assert warning.getMessage() == "[Enrichment] 读取 CMDB 模型字段失败 model_id=application"
    assert warning.exc_info is not None
    assert warning.exc_info[0] is RpcTimeoutError
    assert not any(record.levelno >= logging.ERROR for record in caplog.records)
    assert mock_cmdb.return_value.search_model_attrs.call_count == 1
    assert mock_cmdb.return_value.search_model_attrs.call_args.kwargs["_timeout"] == 3
