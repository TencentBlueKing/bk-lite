"""运营分析 created_by / updated_by 与登录用户名同为 150。

列宽用数据库内省的字符长度断言，SQLite 和 PostgreSQL 都能读到。
保存回读仍依赖当前测试库是否强制 varchar 长度。
"""

import importlib
import json
import uuid

import pytest
from django.core.exceptions import ValidationError
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from rest_framework import status
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.base.models import User
from apps.core.models.maintainer_info import MaintainerInfo
from apps.log.models.log_group import LogGroup
from apps.operation_analysis.models.carousel import CanvasCarousel
from apps.operation_analysis.models.datasource_models import DataConnection, DataSourceAPIModel, DataSourceTag, NameSpace
from apps.operation_analysis.models.maintainer import OPERATOR_USERNAME_MAX_LENGTH, OperationAnalysisMaintainerInfo
from apps.operation_analysis.models.models import Architecture, Dashboard, Directory, NetworkTopology, Report, Screen, Topology
from apps.operation_analysis.views import view as view_module
from apps.operation_analysis.views.carousel_view import CanvasCarouselViewSet

OPERATOR_MODELS = (
    Directory,
    Dashboard,
    Topology,
    Architecture,
    Screen,
    Report,
    NetworkTopology,
    NameSpace,
    DataSourceTag,
    DataConnection,
    DataSourceAPIModel,
    CanvasCarousel,
)
USERNAME_LENGTHS = (33, 100, 150)


def _username(length, prefix):
    assert 1 <= len(prefix) <= length <= OPERATOR_USERNAME_MAX_LENGTH
    return prefix * length


def _user(username):
    user = User.objects.create_user(
        username=username,
        password="testpass123",
        domain="domain.com",
        locale="en",
        group_list=[{"id": 1, "name": "Default Team"}],
        roles=["admin"],
    )
    user.is_superuser = True
    user.save(update_fields=["is_superuser"])
    return user


def _request(method, path, user, data=None):
    factory = APIRequestFactory()
    call = getattr(factory, method)
    request = call(path) if data is None else call(path, data=data, format="json")
    request.COOKIES["current_team"] = "1"
    request.COOKIES["include_children"] = "0"
    force_authenticate(request, user=user)
    return request


def _body(response):
    if hasattr(response, "render"):
        response.render()
    content = getattr(response, "rendered_content", None) or getattr(response, "content", b"")
    return json.loads(content)


def _data(response):
    body = _body(response)
    if isinstance(body, dict) and "data" in body:
        return body["data"]
    return body


def _token():
    return uuid.uuid4().hex[:12]


def _build(model, username):
    token = _token()
    operators = {"created_by": username, "updated_by": username}
    if model is Directory:
        return model(name=f"dir-{token}", groups=[1], **operators)
    if model in {Dashboard, Topology, Architecture, Screen, Report}:
        return model(name=f"canvas-{token}", groups=[1], **operators)
    if model is NetworkTopology:
        directory = Directory.objects.create(name=f"nt-dir-{token}", groups=[1], **operators)
        return model(
            name=f"nt-{token}",
            groups=[1],
            directory=directory,
            base_url="https://weops.example.com",
            **operators,
        )
    if model is NameSpace:
        return model(name=f"ns-{token}", account="account", password="secret", domain="nats.example:4222", **operators)
    if model is DataSourceTag:
        return model(tag_id=f"tag-{token}", name=f"tag-{token}", **operators)
    if model is DataConnection:
        return model(name=f"conn-{token}", connection_type=DataConnection.TYPE_MYSQL, groups=[1], **operators)
    if model is DataSourceAPIModel:
        return model(name=f"ds-{token}", rest_api=f"monitor/{token}", groups=[1], **operators)
    if model is CanvasCarousel:
        return model(name=f"carousel-{token}", groups=[1], **operators)
    raise AssertionError(model)


def _validate_operators(obj):
    """只校验操作者字段。其它字段的空值规则不属于这次长度修复。"""
    exclude = [field.name for field in obj._meta.fields if field.name not in {"created_by", "updated_by"}]
    obj.full_clean(exclude=exclude, validate_unique=False)


def _column_max_length(table, column):
    """varchar 列的字符上限。

    SQLite 把声明长度放在 display_size。PostgreSQL 的 psycopg2 把 varchar(n)
    放在 display_size，internal_size 常为 -1。两边都不是正整数时，再读
    information_schema。
    """
    with connection.cursor() as cursor:
        description = connection.introspection.get_table_description(cursor, table)
        matched = next(row for row in description if row.name == column)
        for size in (matched.display_size, matched.internal_size):
            if isinstance(size, int) and size > 0:
                return size
        if connection.vendor == "postgresql":
            cursor.execute(
                """
                SELECT character_maximum_length
                FROM information_schema.columns
                WHERE table_name = %s AND column_name = %s
                """,
                [table, column],
            )
            row = cursor.fetchone()
            if row and row[0]:
                return int(row[0])
    raise AssertionError(f"{table}.{column} 没有可读的字符长度: {matched!r}")


@pytest.mark.django_db
def test_operator_fields_match_username_length_only_on_ops_analysis_models():
    assert User._meta.get_field("username").max_length == OPERATOR_USERNAME_MAX_LENGTH
    assert OperationAnalysisMaintainerInfo._meta.get_field("created_by").max_length == OPERATOR_USERNAME_MAX_LENGTH
    assert OperationAnalysisMaintainerInfo._meta.get_field("updated_by").max_length == OPERATOR_USERNAME_MAX_LENGTH
    assert MaintainerInfo._meta.get_field("created_by").max_length == 32
    assert MaintainerInfo._meta.get_field("updated_by").max_length == 32
    assert LogGroup._meta.get_field("created_by").max_length == 32
    assert LogGroup._meta.get_field("updated_by").max_length == 32

    for model in OPERATOR_MODELS:
        assert model._meta.get_field("created_by").max_length == OPERATOR_USERNAME_MAX_LENGTH
        assert model._meta.get_field("updated_by").max_length == OPERATOR_USERNAME_MAX_LENGTH
        assert _column_max_length(model._meta.db_table, "created_by") == OPERATOR_USERNAME_MAX_LENGTH
        assert _column_max_length(model._meta.db_table, "updated_by") == OPERATOR_USERNAME_MAX_LENGTH

    assert _column_max_length(LogGroup._meta.db_table, "created_by") == 32
    assert _column_max_length(LogGroup._meta.db_table, "updated_by") == 32

    state = MigrationLoader(connection).project_state()
    dashboard = state.models[("operation_analysis", "dashboard")].get_field("created_by")
    log_group = state.models[("log", "loggroup")].get_field("created_by")
    assert dashboard.max_length == OPERATOR_USERNAME_MAX_LENGTH
    assert log_group.max_length == 32

    migration = importlib.import_module("apps.operation_analysis.migrations.0043_widen_operator_username")
    expected_models = {
        "architecture",
        "canvascarousel",
        "dashboard",
        "dataconnection",
        "datasourceapimodel",
        "datasourcetag",
        "directory",
        "namespace",
        "networktopology",
        "report",
        "screen",
        "topology",
    }
    seen = set()
    assert migration.Migration.dependencies == [("operation_analysis", "0042_excel_slot_query_snapshot")]
    for operation in migration.Migration.operations:
        assert operation.__class__.__name__ == "AlterField"
        assert operation.name in {"created_by", "updated_by"}
        assert operation.field.max_length == OPERATOR_USERNAME_MAX_LENGTH
        seen.add(operation.model_name)
    assert seen == expected_models


@pytest.mark.django_db
@pytest.mark.parametrize("length", USERNAME_LENGTHS)
def test_maintainer_models_save_and_reload_long_username(length):
    username = _username(length, "u")
    for model in OPERATOR_MODELS:
        obj = _build(model, username)
        _validate_operators(obj)
        obj.save()
        obj.refresh_from_db()
        assert obj.created_by == username
        assert obj.updated_by == username
        assert len(obj.created_by) == length
        assert len(obj.updated_by) == length


@pytest.mark.django_db
def test_dashboard_rejects_username_longer_than_login_limit():
    username = "u" * (OPERATOR_USERNAME_MAX_LENGTH + 1)
    dashboard = _build(Dashboard, username)
    with pytest.raises(ValidationError) as caught:
        dashboard.full_clean()
    assert "created_by" in caught.value.message_dict
    assert "updated_by" in caught.value.message_dict

    other = LogGroup(id="group-too-long", name="group", created_by="u" * 33, updated_by="u" * 33)
    with pytest.raises(ValidationError):
        other.full_clean()


@pytest.mark.django_db
@pytest.mark.parametrize("length", USERNAME_LENGTHS)
def test_dashboard_api_round_trips_long_username(length):
    creator_name = _username(length, "c")
    editor_name = _username(length, "e")
    creator = _user(creator_name)
    directory = Directory.objects.create(name=f"api-dir-{length}-{_token()}", groups=[1], created_by=creator_name, updated_by=creator_name)

    created = view_module.DashboardModelViewSet.as_view({"post": "create"})(
        _request(
            "post",
            "/dashboard/",
            creator,
            data={"name": f"api-dash-{length}-{_token()}", "groups": [1], "directory": directory.id},
        )
    )
    created_data = _data(created)
    assert created.status_code == status.HTTP_201_CREATED
    assert created_data["created_by"] == creator_name
    assert created_data["updated_by"] == creator_name

    saved = Dashboard.objects.get(pk=created_data["id"])
    assert saved.created_by == creator_name
    assert saved.updated_by == creator_name
    _validate_operators(saved)

    editor = _user(editor_name)
    updated = view_module.DashboardModelViewSet.as_view({"patch": "partial_update"})(
        _request("patch", f"/dashboard/{saved.id}/", editor, data={"desc": "edited"}),
        pk=str(saved.id),
    )
    updated_data = _data(updated)
    assert updated.status_code == status.HTTP_200_OK
    assert updated_data["created_by"] == creator_name
    assert updated_data["updated_by"] == editor_name

    saved.refresh_from_db()
    assert saved.created_by == creator_name
    assert saved.updated_by == editor_name
    assert len(saved.updated_by) == length
    _validate_operators(saved)


@pytest.mark.django_db
@pytest.mark.parametrize("length", USERNAME_LENGTHS)
def test_carousel_api_round_trips_long_username(length):
    creator_name = _username(length, "c")
    editor_name = _username(length, "e")
    creator = _user(creator_name)

    created = CanvasCarouselViewSet.as_view({"post": "create"})(
        _request(
            "post",
            "/carousel/",
            creator,
            data={"name": f"api-carousel-{length}-{_token()}", "groups": [1], "items": []},
        )
    )
    created_data = _data(created)
    assert created.status_code == status.HTTP_201_CREATED
    assert created_data["created_by"] == creator_name
    assert created_data["updated_by"] == creator_name

    saved = CanvasCarousel.objects.get(pk=created_data["id"])
    assert saved.created_by == creator_name
    assert len(saved.created_by) == length

    editor = _user(editor_name)
    updated = CanvasCarouselViewSet.as_view({"patch": "partial_update"})(
        _request("patch", f"/carousel/{saved.id}/", editor, data={"desc": "edited"}),
        pk=saved.id,
    )
    updated_data = _data(updated)
    assert updated.status_code == status.HTTP_200_OK
    assert updated_data["created_by"] == creator_name
    assert updated_data["updated_by"] == editor_name

    saved.refresh_from_db()
    assert saved.created_by == creator_name
    assert saved.updated_by == editor_name
    assert len(saved.updated_by) == length
    _validate_operators(saved)
