"""移动端「运维规划」标签与历史 ops_planning 别名兼容测试。"""

import pytest

from apps.opspilot.models.bot_mgmt import Bot, ChatApplication
from apps.opspilot.viewsets.chat_application_view import ChatApplicationFilter


@pytest.fixture
def bot(db):
    return Bot.objects.create(
        name="tag-alias-bot",
        team=[1],
        online=True,
        created_by="tester",
        domain="test.com",
    )


@pytest.fixture
def legacy_app(bot):
    """模拟旧版 Web 移动节点写入的 ops_planning 标签。"""
    return ChatApplication.objects.create(
        bot=bot,
        node_id="mobile-legacy",
        app_type=ChatApplication.APP_TYPE_MOBILE,
        app_name="旧版运维规划应用",
        app_description="legacy",
        app_tags=["ops_planning"],
        app_icon="",
        node_config={},
    )


def _filter_ids(tag):
    filterset = ChatApplicationFilter(data={"app_tags": tag}, queryset=ChatApplication.objects.all())
    return set(filterset.qs.values_list("id", flat=True))


@pytest.mark.django_db
def test_ops_plan_filter_matches_legacy_ops_planning(legacy_app):
    assert _filter_ids("ops_plan") == {legacy_app.id}


@pytest.mark.django_db
def test_ops_planning_filter_still_matches_legacy_value(legacy_app):
    assert _filter_ids("ops_planning") == {legacy_app.id}


@pytest.mark.django_db
def test_other_tag_filter_does_not_match_legacy_value(legacy_app):
    assert _filter_ids("automation") == set()


@pytest.mark.django_db
def test_canonical_ops_plan_tag_matches(bot):
    app = ChatApplication.objects.create(
        bot=bot,
        node_id="mobile-canonical",
        app_type=ChatApplication.APP_TYPE_MOBILE,
        app_name="新版运维规划应用",
        app_description="canonical",
        app_tags=["ops_plan"],
        app_icon="",
        node_config={},
    )

    assert _filter_ids("ops_plan") == {app.id}
