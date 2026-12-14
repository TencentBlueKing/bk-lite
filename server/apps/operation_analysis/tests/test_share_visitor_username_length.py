"""分享人、访问人和订阅操作者字段与登录用户名同为 150。

列宽用数据库内省的字符长度断言。域字段仍是 100。
system_mgmt.User.username 仍是 100，测试不写入超长账号。
"""

import importlib
import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.core.exceptions import ValidationError
from django.db import connection
from django.utils import timezone

from apps.operation_analysis.models.maintainer import OPERATOR_USERNAME_MAX_LENGTH
from apps.operation_analysis.models.models import Dashboard, Directory, Screen
from apps.operation_analysis.models.share_models import DashboardShareLink, DashboardShareSession, ScreenDisplayGrant
from apps.operation_analysis.models.subscription_models import (
    DashboardReportExecution,
    DashboardReportExecutionSnapshot,
    DashboardReportSubscription,
)
from apps.operation_analysis.services.display_service import create_grant
from apps.operation_analysis.services.share_service import ShareLinkInvalid, create_or_get_share, exchange_share, resolve_link
from apps.operation_analysis.services.subscription_service import DashboardSubscriptionService
from apps.system_mgmt.models.user import User as SystemUser

USERNAME_LENGTHS = (33, 100, 150)
PERSON_FIELDS = (
    (DashboardShareLink, "sharer_username", "operation_analysis_dashboard_share_link"),
    (DashboardShareSession, "visitor_username", "operation_analysis_dashboard_share_session"),
    (ScreenDisplayGrant, "sharer_username", "operation_analysis_screen_display_grant"),
    (DashboardReportSubscription, "creator", "operation_analysis_dashboard_report_subscription"),
    (DashboardReportSubscription, "deleted_by", "operation_analysis_dashboard_report_subscription"),
    (DashboardReportSubscription, "terminated_by", "operation_analysis_dashboard_report_subscription"),
    (DashboardReportSubscription, "last_lifecycle_actor", "operation_analysis_dashboard_report_subscription"),
    (DashboardReportExecution, "creator", "operation_analysis_dashboard_report_execution"),
    (DashboardReportExecutionSnapshot, "creator_id", "operation_analysis_dashboard_report_execution_snapshot"),
)


def _name(length, prefix):
    return prefix * length


def _column_max_length(table, column):
    """varchar 列的字符上限。SQLite 用 display_size，PostgreSQL 优先 display_size。"""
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


def _validate(obj, field_name):
    exclude = [field.name for field in obj._meta.fields if field.name != field_name]
    obj.full_clean(exclude=exclude, validate_unique=False)


@pytest.mark.django_db
def test_share_and_subscription_person_fields_are_150_and_domains_stay_100():
    for model, field_name, table in PERSON_FIELDS:
        assert model._meta.get_field(field_name).max_length == OPERATOR_USERNAME_MAX_LENGTH
        assert _column_max_length(table, field_name) == OPERATOR_USERNAME_MAX_LENGTH

    assert DashboardShareLink._meta.get_field("sharer_domain").max_length == 100
    assert DashboardShareSession._meta.get_field("visitor_domain").max_length == 100
    assert DashboardReportSubscription._meta.get_field("creator_domain").max_length == 100
    assert DashboardReportSubscription._meta.get_field("deleted_by_domain").max_length == 100
    assert _column_max_length("operation_analysis_dashboard_share_link", "sharer_domain") == 100
    assert SystemUser._meta.get_field("username").max_length == 100

    migration = importlib.import_module("apps.operation_analysis.migrations.0044_widen_share_visitor_username")
    assert migration.Migration.dependencies == [("operation_analysis", "0043_widen_operator_username")]
    seen = set()
    for operation in migration.Migration.operations:
        assert operation.__class__.__name__ == "AlterField"
        assert operation.field.max_length == OPERATOR_USERNAME_MAX_LENGTH
        seen.add((operation.model_name, operation.name))
    assert seen == {
        ("dashboardsharelink", "sharer_username"),
        ("dashboardsharesession", "visitor_username"),
        ("screendisplaygrant", "sharer_username"),
        ("dashboardreportsubscription", "creator"),
        ("dashboardreportsubscription", "deleted_by"),
        ("dashboardreportsubscription", "terminated_by"),
        ("dashboardreportsubscription", "last_lifecycle_actor"),
        ("dashboardreportexecution", "creator"),
        ("dashboardreportexecutionsnapshot", "creator_id"),
    }


@pytest.mark.django_db
@pytest.mark.parametrize("length", USERNAME_LENGTHS)
def test_person_fields_save_and_reload_long_username(length):
    username = _name(length, "u")
    token = uuid.uuid4().hex[:10]
    link = DashboardShareLink(
        dashboard_instance_id=1,
        tenant_domain="domain.com",
        space_id=1,
        sharer_username=username,
        sharer_domain="domain.com",
    )
    _validate(link, "sharer_username")
    link.save()
    link.refresh_from_db()
    assert link.sharer_username == username

    session = DashboardShareSession(
        share_link=link,
        visitor_username=username,
        visitor_domain="domain.com",
        expires_at=timezone.now() + timedelta(hours=1),
    )
    _validate(session, "visitor_username")
    session.save()
    session.refresh_from_db()
    assert session.visitor_username == username

    screen = Screen.objects.create(name=f"screen-{token}", groups=[1])
    grant = ScreenDisplayGrant(
        screen=screen,
        duration_days=7,
        expires_at=timezone.now() + timedelta(days=7),
        tenant_domain="domain.com",
        space_id=1,
        sharer_username=username,
        sharer_domain="domain.com",
    )
    _validate(grant, "sharer_username")
    grant.save()
    grant.refresh_from_db()
    assert grant.sharer_username == username

    subscription = DashboardReportSubscription(
        creator=username,
        name=f"sub-{token}",
        recipient_email="ops@example.com",
        status=DashboardReportSubscription.Status.PAUSED,
        deleted_by=username,
        terminated_by=username,
        last_lifecycle_actor=username,
    )
    for field_name in ("creator", "deleted_by", "terminated_by", "last_lifecycle_actor"):
        _validate(subscription, field_name)
    subscription.save()
    subscription.refresh_from_db()
    assert subscription.creator == username
    assert subscription.deleted_by == username
    assert subscription.terminated_by == username
    assert subscription.last_lifecycle_actor == username

    execution = DashboardReportExecution(creator=username)
    _validate(execution, "creator")
    execution.save()
    execution.refresh_from_db()
    assert execution.creator == username

    snapshot = DashboardReportExecutionSnapshot(
        execution=execution,
        creator_id=username,
        subscription_id=subscription.id,
        subscription_name=subscription.name,
        recipient_email="ops@example.com",
    )
    _validate(snapshot, "creator_id")
    snapshot.save()
    snapshot.refresh_from_db()
    assert snapshot.creator_id == username
    assert len(snapshot.creator_id) == length


@pytest.mark.django_db
def test_person_fields_reject_username_longer_than_login_limit():
    username = "u" * (OPERATOR_USERNAME_MAX_LENGTH + 1)
    link = DashboardShareLink(
        dashboard_instance_id=1,
        tenant_domain="domain.com",
        space_id=1,
        sharer_username=username,
        sharer_domain="domain.com",
    )
    with pytest.raises(ValidationError) as caught:
        _validate(link, "sharer_username")
    assert "sharer_username" in caught.value.message_dict


def _system_user(username):
    user = SystemUser(
        username=username,
        domain="domain.com",
        display_name="Sharer",
        email=f"sharer-{len(username)}@example.com",
        password="x",
        group_list=[{"id": 1}],
        role_list=[],
    )
    exclude = [field.name for field in user._meta.fields if field.name != "username"]
    user.full_clean(exclude=exclude)
    user.save()
    return user


def _canvas(prefix):
    token = uuid.uuid4().hex[:8]
    directory = Directory.objects.create(name=f"{prefix}-dir-{token}", groups=[1])
    return Dashboard.objects.create(
        name=f"{prefix}-dash-{token}",
        directory=directory,
        groups=[1],
        domain="domain.com",
        view_sets=[{"id": "w1"}],
    )


@pytest.mark.django_db
@pytest.mark.parametrize("length", (33, 100))
def test_share_lookup_round_trips_username_within_user_table(settings, length):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-signing-key-at-least-32-bytes"
    settings.DASHBOARD_SHARE_SESSION_AGE = 28800
    username = _name(length, "s")
    visitor_name = _name(length, "v")
    actor = _name(length, "t")
    sharer = _system_user(username)
    dashboard = _canvas(f"fit-{length}")

    shared = create_or_get_share(dashboard=dashboard, sharer=sharer, tenant_domain=dashboard.domain, space_id=1)
    assert shared.link.sharer_username == username
    session = exchange_share(
        token=shared.token,
        visitor=SimpleNamespace(username=visitor_name, domain="other.com", disabled=False),
    )
    session.refresh_from_db()
    assert session.visitor_username == visitor_name
    principal = resolve_link(shared.link)
    assert principal.user.pk == sharer.pk
    assert principal.user.username == username

    screen = Screen.objects.create(name=f"grant-{length}-{uuid.uuid4().hex[:8]}", groups=[1], domain="domain.com")
    grant = create_grant(screen=screen, sharer=sharer, space_id=1, duration_days=7)
    grant.refresh_from_db()
    assert grant.sharer_username == username

    subscription = DashboardReportSubscription.objects.create(
        resource_type="dashboard",
        resource_id=dashboard.id,
        creator=username,
        name=f"终止订阅-{length}",
        recipient_email="ops@example.com",
    )
    count = DashboardSubscriptionService.terminate_for_resource_deletion(
        resource_type="dashboard",
        resource_id=dashboard.id,
        actor=actor,
        actor_domain="domain.com",
        reason="dashboard_deleted",
    )
    assert count == 1
    subscription.refresh_from_db()
    assert subscription.terminated_by == actor


@pytest.mark.django_db
def test_share_column_stores_150_but_user_table_lookup_misses(settings):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-signing-key-at-least-32-bytes"
    username = _name(150, "s")
    absent = SystemUser(
        username=username,
        domain="domain.com",
        display_name="Sharer",
        email="long-sharer@example.com",
        password="x",
        group_list=[{"id": 1}],
    )
    with pytest.raises(ValidationError) as caught:
        absent.full_clean()
    assert "username" in caught.value.message_dict
    assert not SystemUser.objects.filter(username=username, domain="domain.com").exists()

    sharer = SimpleNamespace(username=username, domain="domain.com", disabled=False, is_superuser=True, group_list=[1])
    dashboard = _canvas("over")
    shared = create_or_get_share(dashboard=dashboard, sharer=sharer, tenant_domain=dashboard.domain, space_id=1)
    assert shared.link.sharer_username == username
    assert len(shared.link.sharer_username) == 150

    with pytest.raises(ShareLinkInvalid):
        resolve_link(shared.link)
    shared.link.refresh_from_db()
    assert shared.link.sharer_username == username
    assert shared.link.status == DashboardShareLink.Status.SHARER_PERMISSION_LOST
    assert not SystemUser.objects.filter(username=username, domain="domain.com").exists()

    screen = Screen.objects.create(name=f"grant-150-{uuid.uuid4().hex[:8]}", groups=[1], domain="domain.com")
    grant = create_grant(screen=screen, sharer=sharer, space_id=1, duration_days=7)
    grant.refresh_from_db()
    assert grant.sharer_username == username
