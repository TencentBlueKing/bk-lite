import logging

import pytest

from apps.core.logger import SafeLogException
from apps.opspilot.tasks import channel

MARKER = "private-im-test-marker"


@pytest.mark.parametrize("stage", ["load_channel", "execute", "deliver", "mark_completed"])
def test_im_retry_marks_failed_and_keeps_only_one_safe_traceback(mocker, caplog, stage):
    caplog.set_level(logging.INFO, logger="opspilot")
    task = channel.process_skill_channel_wechat_message
    mocker.patch.object(channel, "_run_in_native_thread", side_effect=lambda run: run())
    handler = mocker.patch("apps.opspilot.services.skill_channel_wechat.SkillChannelWechatUtils").return_value
    load = mocker.patch("apps.opspilot.models.SkillChannel.objects.filter")
    execute = mocker.patch("apps.opspilot.services.skill_channel_chat_service.execute_skill_channel_im_sync", return_value=MARKER)
    deliver = mocker.patch("apps.opspilot.services.skill_channel_im_media.deliver_skill_channel_im_reply")
    stages = {"load_channel": load, "execute": execute, "deliver": deliver, "mark_completed": handler.mark_message_completed}
    error = ValueError(MARKER)
    stages[stage].side_effect = error
    retry = mocker.patch.object(task, "retry", return_value=RuntimeError("retry"))

    with pytest.raises(RuntimeError, match="retry"):
        task.run(31, "mid\r\n", MARKER, "sender", {"config": MARKER})

    retry.assert_called_once_with(exc=error)
    handler.mark_message_failed.assert_called_once_with("mid\r\n")
    assert handler.mark_message_completed.called == (stage == "mark_completed")
    assert deliver.called == (stage in ("deliver", "mark_completed"))
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert len(errors) == 1
    record = errors[0]
    assert record.msg == "skill %s 消息处理失败 channel_id=%s msg_id=%s failed_stage=%s error_type=%s"
    assert record.args == ("wechat", 31, "mid\\r\\n", stage, "ValueError")
    assert record.getMessage() == record.msg % record.args
    assert record.exc_info[0] is SafeLogException
    assert str(record.exc_info[1]) == "ValueError"
    frames = []
    tb = error.__traceback__
    while tb:
        frames.append(tb)
        tb = tb.tb_next
    assert record.exc_info[2] in frames
    formatted = logging.Formatter().format(record)
    assert "Traceback" in formatted
    assert MARKER not in formatted
    assert MARKER not in caplog.text


@pytest.mark.parametrize("online", [True, False])
def test_feishu_empty_answer_and_offline_status_in_native_thread(mocker, caplog, online):
    caplog.set_level(logging.INFO, logger="opspilot")
    handler = mocker.patch("apps.opspilot.services.skill_channel_feishu.SkillChannelFeishuUtils").return_value
    query = mocker.patch("apps.opspilot.models.SkillChannel.objects.filter").return_value
    query.select_related.return_value.first.return_value = object() if online else None
    execute = mocker.patch("apps.opspilot.services.skill_channel_chat_service.execute_skill_channel_im_sync", return_value="")
    deliver = mocker.patch("apps.opspilot.services.skill_channel_im_media.deliver_skill_channel_im_reply")
    config = {"message_session_id": "group", "config": MARKER}
    result = channel.process_skill_channel_feishu_message.run(41, "mid", MARKER, "sender", config)

    deliver.assert_not_called()
    assert config == {"message_session_id": "group", "config": MARKER}
    records = [r for r in caplog.records if r.name == "opspilot" and r.msg.startswith("skill %s")]
    assert len(records) == 1
    record = records[0]
    if online:
        assert result == {"accepted": True, "channel_id": 41, "msg_id": "mid"}
        assert execute.call_args.kwargs["session_id"] == "group"
        assert execute.call_args.kwargs["feishu_text_choice"] is True
        handler.mark_message_completed.assert_called_once_with("mid")
        handler.mark_message_failed.assert_not_called()
        assert record.msg == "skill %s 处理完成 channel_id=%s msg_id=%s"
        assert record.args == ("feishu", 41, "mid")
    else:
        assert result == {"skipped": True}
        execute.assert_not_called()
        handler.mark_message_completed.assert_not_called()
        handler.mark_message_failed.assert_called_once_with("mid")
        assert record.msg == "skill %s 跳过：渠道不存在或已下线 channel_id=%s"
        assert record.args == ("feishu", 41)
    assert logging.Formatter().format(record) == record.msg % record.args
    assert MARKER not in caplog.text
