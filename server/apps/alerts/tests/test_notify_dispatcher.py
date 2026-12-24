"""通知收口出口(Q1)单元测试:build_channel_params + enqueue_notifications。"""

from unittest import mock

import pytest

from apps.alerts.common.notify.dispatcher import build_channel_params, enqueue_notifications
from apps.alerts.constants.constants import NotifyResultStatus
from apps.alerts.models.alert_operator import NotifyResult
from apps.alerts.tasks.tasks import sync_notify


@pytest.mark.django_db
@mock.patch("apps.alerts.common.notify.base.NotifyParamsFormat.format_content", return_value="c")
@mock.patch("apps.alerts.common.notify.base.NotifyParamsFormat.format_title", return_value="t")
def test_build_channel_params_one_per_channel(_mt, _mc):
    channels = [
        {"id": 7, "channel_type": "wechat", "name": "企微"},
        {"id": 9, "channel_type": "email", "name": "邮件"},
    ]
    params = build_channel_params(["u1", "u2"], channels, alerts=[], object_id="ALERT-1")
    assert isinstance(params, list) and len(params) == 2
    assert params[0] == {
        "username_list": ["u1", "u2"],
        "channel_type": "wechat",
        "channel_id": 7,
        "title": "t",
        "content": "c",
        "object_id": "ALERT-1",
        "notify_action_object": "alert",
    }
    assert params[1]["channel_type"] == "email" and params[1]["channel_id"] == 9


def test_build_channel_params_empty_when_no_recipients_or_channels():
    assert build_channel_params([], [{"id": 1, "channel_type": "email"}], [], "x") == []
    assert build_channel_params(["u1"], [], [], "x") == []


@pytest.mark.django_db
@mock.patch("apps.alerts.common.notify.base.NotifyParamsFormat.format_content", return_value="正文")
@mock.patch("apps.alerts.common.notify.base.NotifyParamsFormat.format_title", return_value="标题")
def test_build_channel_params_nats_builds_retry_stable_event_content(_mt, _mc):
    """托管 NATS 通道在入队前构造带幂等标识的事件内容。"""
    from apps.alerts.models.models import Alert

    alert = Alert(alert_id="ALERT-1", level="0", title="t", content="c", fingerprint="fp", team=[2])
    channels = [
        {"id": 9, "channel_type": "nats", "name": "BotA"},
        {"id": 3, "channel_type": "email", "name": "邮件"},
    ]
    params = build_channel_params(["alice", "bob"], channels, alerts=[alert], object_id="ALERT-1")

    nats = next(p for p in params if p["channel_type"] == "nats")
    assert nats["title"] == ""
    assert nats["content"]["message"] == "正文"
    assert nats["content"]["team"] == 2
    assert nats["content"]["user_ids"] == ["alice", "bob"]
    assert nats["content"]["event_id"].startswith("alert-notification:")
    assert nats["content"]["occurred_at"]
    assert nats["content"]["producer"] == "alerts"
    assert nats["content"]["object_id"] == "ALERT-1"
    assert nats["content"]["scene"] == "assignment"
    assert nats["object_id"] == "ALERT-1"
    email = next(p for p in params if p["channel_type"] == "email")
    assert email["content"] == "正文"


@pytest.mark.django_db
@mock.patch("apps.alerts.common.notify.base.NotifyParamsFormat.format_content", return_value="正文")
@mock.patch("apps.alerts.common.notify.base.NotifyParamsFormat.format_title", return_value="标题")
def test_build_channel_params_nats_skipped_when_no_single_team(_mt, _mc):
    """无单一组织上下文(空 team / 非单条告警)时跳过 NATS 通道，其他通道不受影响。"""
    from apps.alerts.models.models import Alert

    alert = Alert(alert_id="ALERT-1", level="0", title="t", content="c", fingerprint="fp", team=[])
    channels = [
        {"id": 9, "channel_type": "nats", "name": "BotA"},
        {"id": 3, "channel_type": "email", "name": "邮件"},
    ]
    params = build_channel_params(["alice"], channels, alerts=[alert], object_id="ALERT-1")

    assert all(p["channel_type"] != "nats" for p in params)
    assert any(p["channel_type"] == "email" for p in params)


@mock.patch("apps.alerts.tasks.deliver_alert_outbox.delay")
def test_enqueue_notifications_empty_is_noop(mock_delay):
    assert enqueue_notifications([]) is False
    mock_delay.assert_not_called()


@pytest.mark.django_db
@mock.patch("apps.alerts.tasks.deliver_alert_outbox.delay")
def test_enqueue_notifications_persists_outbox_in_atomic_block(mock_delay, django_capture_on_commit_callbacks):
    from apps.alerts.models import AlertOutbox

    params = [
        {
            "username_list": ["u1"],
            "channel_type": "email",
            "channel_id": 1,
            "title": "t",
            "content": "c",
            "object_id": "A",
            "notify_action_object": "alert",
        }
    ]
    with django_capture_on_commit_callbacks(execute=True):
        assert enqueue_notifications(params) is True
    record = AlertOutbox.objects.get()
    assert record.kind == "notification"
    assert record.payload == {"params": params}
    mock_delay.assert_called_once_with(record.pk)


@pytest.mark.django_db
@mock.patch("apps.alerts.tasks.tasks.Notify")
def test_sync_notify_records_exception_and_continues_with_next_notification(mock_notify):
    mock_notify.return_value.notify.side_effect = [
        RuntimeError("provider unavailable"),
        {"result": True},
    ]
    params = [
        {
            "username_list": ["alice"],
            "channel_type": "wechat",
            "channel_id": 1,
            "title": "first",
            "content": "first content",
            "object_id": "ALERT-FAILED",
        },
        {
            "username_list": ["bob"],
            "channel_type": "email",
            "channel_id": 2,
            "title": "second",
            "content": "second content",
            "object_id": "ALERT-SUCCESS",
        },
    ]

    results = sync_notify(params)

    assert results == [
        {"result": False, "message": "通知服务调用异常"},
        {"result": True},
    ]
    assert mock_notify.return_value.notify.call_count == 2
    failed_row = NotifyResult.objects.get(notify_object="ALERT-FAILED")
    success_row = NotifyResult.objects.get(notify_object="ALERT-SUCCESS")
    assert failed_row.notify_result == NotifyResultStatus.FAILED
    assert failed_row.failure_reason == "通知服务调用异常"
    assert "provider unavailable" not in failed_row.failure_reason
    assert success_row.notify_result == NotifyResultStatus.SUCCESS


@pytest.mark.django_db
def test_template_params_are_sent_and_mismatch_skips_channel():
    from apps.alerts.models.models import Alert
    from apps.alerts.models.notification_template import NotificationTemplate, NotificationTemplateContent
    from apps.system_mgmt.models.channel import Channel

    channel = Channel.objects.create(
        name="短信",
        channel_type="sms",
        config={"provider": "aliyun", "parameters": [{"name": "title"}]},
        description="test",
        team=[1],
    )
    template = NotificationTemplate.objects.create(name="短信模板", team=[1])
    NotificationTemplateContent.objects.create(
        template=template,
        channel_type="sms",
        channel_id=channel.id,
        subject_template="",
        body_template="",
        parameter_templates={"mode": "named", "values": {"title": "{{ alert.title }}"}},
    )
    alert = Alert(alert_id="ALERT-SMS", level="1", title="CPU 高", content="95%", fingerprint="sms-fp", team=[1])
    channels = [{"id": channel.id, "channel_type": "sms", "notification_templates": {"assignment": template.id}}]
    params = build_channel_params(["u1"], channels, [alert], "ALERT-SMS")

    assert len(params) == 1
    assert params[0]["template_params"] == {"title": "CPU 高"}
    assert params[0]["content"] == ""

    channel.config = {"provider": "aliyun", "parameters": [{"name": "title"}, {"name": "level"}]}
    channel.save(update_fields=["config"])
    skipped = build_channel_params(["u1"], channels, [alert], "ALERT-SMS")
    assert skipped == []

    unbound = build_channel_params(
        ["u1"],
        [{"id": channel.id, "channel_type": "sms"}],
        [alert],
        "ALERT-SMS",
    )
    assert unbound == []
    reasons = list(NotifyResult.objects.filter(notify_object="ALERT-SMS", notify_channel="sms").values_list("failure_reason", flat=True))
    assert any("变量" in (reason or "") or "不一致" in (reason or "") for reason in reasons)
    assert any("绑定" in (reason or "") for reason in reasons)


@pytest.mark.django_db
def test_unbound_sms_skip_logs_stable_template_and_keeps_send_params_empty(caplog):
    from apps.alerts.models.models import Alert
    from apps.system_mgmt.models.channel import Channel

    channel = Channel.objects.create(
        name="短信",
        channel_type="sms",
        config={"provider": "aliyun", "parameters": [{"name": "title"}]},
        description="test",
        team=[1],
    )
    alert = Alert(alert_id="ALERT-SMS-LOG", level="1", title="CPU 高", content="95%", fingerprint="sms-log", team=[1])
    with caplog.at_level("WARNING", logger="alert"):
        params = build_channel_params(["u1"], [{"id": channel.id, "name": "短信", "channel_type": "sms"}], [alert], "ALERT-SMS-LOG")
    assert params == []
    records = [record for record in caplog.records if record.msg == "[AlertNotify] 模板类渠道未投递: object_id=%s channel_id=%s template_id=%s failed_stage=%s error_type=%s"]
    assert len(records) == 1
    assert records[0].args == ("ALERT-SMS-LOG", channel.id, None, "render_template", "TemplateUnbound")
    rendered = records[0].getMessage()
    assert "ALERT-SMS-LOG" in rendered
    assert "secret" not in rendered
    result = NotifyResult.objects.get(notify_object="ALERT-SMS-LOG")
    assert result.notify_result == NotifyResultStatus.FAILED
    assert "绑定" in result.failure_reason
