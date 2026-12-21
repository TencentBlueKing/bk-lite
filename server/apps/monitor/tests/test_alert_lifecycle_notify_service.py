"""monitor.services.alert_lifecycle_notify.AlertLifecycleNotifier 规格测试。

聚焦不触 DB 的纯逻辑：渠道返回结果归一化、标题/正文/告警中心 payload 拼装、
通知对象/渠道解析、是否通知判定。用 SimpleNamespace 构造 alert/policy/channel。
告警生命周期通知映射直接影响外部告警中心数据，必须准确。
"""

from datetime import datetime, timezone
from types import SimpleNamespace

import pydantic.root_model  # noqa
import pytest

from apps.monitor.services import alert_lifecycle_notify as lifecycle_notify
from apps.monitor.services.alert_lifecycle_notify import ACTION_TO_ALERT_CENTER, LEVEL_TO_ALERT_CENTER, AlertLifecycleNotifier

pytestmark = pytest.mark.unit


def _alert(**kwargs):
    base = dict(
        id="alert-1",
        notice_type_ids=[],
        notice_users=[],
        notice_logs=[],
        content="CPU 超阈值",
        level="critical",
        monitor_instance_id="inst-1",
        monitor_instance_name="主机A",
        policy_id=7,
        value=88.5,
        status="active",
        start_event_time=datetime(2026, 1, 1, 10, 0, 0),
        end_event_time=None,
        dimensions={"k": "v"},
        metric_instance_id="m-1",
    )
    base.update(kwargs)
    return SimpleNamespace(**base)


class TestParseChannelResult:
    def test_非字典视为失败(self):
        ok, err = AlertLifecycleNotifier._parse_channel_result(None)
        assert ok is False and err == "invalid response"

    def test_归一化result为False(self):
        ok, err = AlertLifecycleNotifier._parse_channel_result({"result": False, "message": "boom"})
        assert ok is False and err == "boom"

    def test_企微errcode非零失败(self):
        ok, err = AlertLifecycleNotifier._parse_channel_result({"errcode": 40001, "errmsg": "bad token"})
        assert ok is False and err == "bad token"

    def test_飞书code非零失败(self):
        ok, err = AlertLifecycleNotifier._parse_channel_result({"code": 99, "msg": "fail"})
        assert ok is False and err == "fail"

    def test_errcode为零成功(self):
        ok, err = AlertLifecycleNotifier._parse_channel_result({"errcode": 0})
        assert ok is True and err == ""

    def test_无错误字段成功(self):
        ok, err = AlertLifecycleNotifier._parse_channel_result({"data": "x"})
        assert ok is True and err == ""

    def test_result为False无消息走默认(self):
        ok, err = AlertLifecycleNotifier._parse_channel_result({"result": False})
        assert ok is False and err == "Unknown error"


class TestBuildTitle:
    def test_带策略名(self):
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(name="磁盘策略"))
        assert notifier._build_title(_alert(), "created") == "告警产生：磁盘策略"
        assert notifier._build_title(_alert(), "upgraded") == "告警升级：磁盘策略"

    def test_无策略名仅动作标签(self):
        notifier = AlertLifecycleNotifier(policy=None)
        assert notifier._build_title(_alert(), "created") == "告警产生"

    def test_关闭有策略名(self):
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(name="磁盘策略"))
        assert notifier._build_title(_alert(), "closed") == "【告警关闭】磁盘策略"

    def test_关闭无策略名(self):
        notifier = AlertLifecycleNotifier(policy=None)
        assert notifier._build_title(_alert(), "closed") == "【告警关闭】"

    def test_恢复有策略名(self):
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(name="磁盘策略"))
        assert notifier._build_title(_alert(), "recovered") == "【告警恢复】磁盘策略"

    def test_恢复无策略名(self):
        notifier = AlertLifecycleNotifier(policy=None)
        assert notifier._build_title(_alert(), "recovered") == "【告警恢复】"

    def test_未知动作回退默认标签(self):
        notifier = AlertLifecycleNotifier(policy=None)
        assert notifier._build_title(_alert(), "weird") == "告警通知"

    def test_分派动作标题(self):
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(name="磁盘策略"))
        assert notifier._build_title(_alert(), "assigned") == "告警分派：磁盘策略"

    def test_转派动作标题(self):
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(name="磁盘策略"))
        assert notifier._build_title(_alert(), "reassigned") == "告警转派：磁盘策略"


class TestBuildContent:
    def test_关闭动作含操作人与原因(self):
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(name="磁盘策略"))
        content = notifier._build_content(_alert(), "closed", operator="admin", reason="manual")
        assert content.splitlines()[0] == "【告警关闭】"
        assert "操作人：admin" in content
        assert "原因：手动关闭" in content
        assert "告警值：88.50" in content
        assert "告警内容：CPU 超阈值" in content
        assert "资源：主机A" in content
        assert "级别：critical" in content
        assert "开始时间：2026-01-01 18:00:00" in content

    def test_升级动作状态行(self):
        notifier = AlertLifecycleNotifier(policy=None)
        content = notifier._build_content(_alert(), "upgraded", "", "")
        assert content.startswith("告警内容：")
        assert "状态：告警级别已升级" in content
        assert "【告警关闭】" not in content
        assert "【告警恢复】" not in content

    def test_恢复动作状态行(self):
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(name="磁盘策略"))
        content = notifier._build_content(_alert(), "recovered", "", "")
        assert content.splitlines()[0] == "【告警恢复】"
        assert "状态：已自动恢复" in content
        assert "告警内容：CPU 超阈值" in content

    def test_分派动作状态行(self):
        notifier = AlertLifecycleNotifier(policy=None)
        content = notifier._build_content(_alert(), "assigned", "", "")
        assert content.startswith("告警内容：")
        assert "状态：已分派" in content
        assert "【告警关闭】" not in content
        assert "【告警恢复】" not in content

    def test_转派动作状态行(self):
        notifier = AlertLifecycleNotifier(policy=None)
        content = notifier._build_content(_alert(), "reassigned", "", "")
        assert content.startswith("告警内容：")
        assert "状态：已转派" in content
        assert "【告警关闭】" not in content
        assert "【告警恢复】" not in content

    def test_产生正文不含关闭或恢复前缀(self):
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(name="磁盘策略"))
        content = notifier._build_content(_alert(), "created", "", "")
        assert content.startswith("告警内容：")
        assert "【告警关闭】" not in content
        assert "【告警恢复】" not in content

    def test_未知动作正文不含关闭或恢复前缀(self):
        notifier = AlertLifecycleNotifier(policy=None)
        content = notifier._build_content(_alert(), "weird", "", "")
        assert content.startswith("告警内容：")
        assert "【告警关闭】" not in content
        assert "【告警恢复】" not in content

    def test_无实例名回退实例ID(self):
        notifier = AlertLifecycleNotifier(policy=None)
        alert = _alert(monitor_instance_name="")
        content = notifier._build_content(alert, "created", "", "")
        assert "资源：inst-1" in content

    def test_开始时间按通知人时区转换为本地墙钟(self):
        notifier = AlertLifecycleNotifier(policy=None)
        alert = _alert(start_event_time=datetime(2026, 8, 13, 1, 24, 0, tzinfo=timezone.utc))
        content = notifier._build_content(alert, "created", "", "", target_timezone="Asia/Shanghai")
        assert "开始时间：2026-08-13 09:24:00" in content
        assert "开始时间：2026-08-13 01:24:00" not in content

    def test_开始时间跟随通知人时区而不是写死上海(self):
        notifier = AlertLifecycleNotifier(policy=None)
        alert = _alert(start_event_time=datetime(2026, 8, 13, 1, 24, 0, tzinfo=timezone.utc))
        content = notifier._build_content(alert, "created", "", "", target_timezone="America/New_York")
        assert "开始时间：2026-08-12 21:24:00" in content

    @pytest.mark.parametrize(
        ("code", "label"),
        [
            ("manual", "手动关闭"),
            ("manual_instance_deleted", "删除监控实例"),
            ("policy_deleted", "删除策略"),
            ("plugin_unbound", "解除采集插件"),
            ("linked_node_removed", "采集节点已移除"),
            ("auto_cleanup_instance_deleted", "实例已自动清理"),
            ("source_closed", "告警中心关闭"),
        ],
    )
    def test_关闭原因码映射成中文且告警中心仍存原因码(self, code, label):
        policy = SimpleNamespace(name="磁盘策略", organizations=[1])
        notifier = AlertLifecycleNotifier(policy=policy)
        alert = _alert()
        content = notifier._build_content(alert, "closed", "admin", code)
        assert f"原因：{label}" in content
        payload = notifier._build_alert_center_payload(alert, "closed", "admin", code, instance_org_map={})
        assert payload["labels"]["reason"] == code

    def test_未登记关闭原因原样显示(self):
        notifier = AlertLifecycleNotifier(policy=None)
        content = notifier._build_content(_alert(), "closed", "admin", "policy_disabled")
        assert "原因：policy_disabled" in content

    def test_恢复通知不写原因行(self):
        notifier = AlertLifecycleNotifier(policy=None)
        content = notifier._build_content(_alert(), "recovered", "admin", "auto_recovered")
        assert "状态：已自动恢复" in content
        assert "原因：" not in content
        assert "auto_recovered" not in content

    def test_升级通知不写原因行(self):
        notifier = AlertLifecycleNotifier(policy=None)
        content = notifier._build_content(_alert(), "upgraded", "admin", "manual")
        assert "状态：告警级别已升级" in content
        assert "原因：" not in content

    def test_告警值位于级别之后且开始时间仍在最后(self):
        notifier = AlertLifecycleNotifier(policy=None)
        alert = _alert()
        cases = {
            "created": ("级别：critical", "告警值：88.50", "开始时间："),
            "upgraded": ("级别：critical", "告警值：88.50", "状态：告警级别已升级", "开始时间："),
            "closed": ("级别：critical", "告警值：88.50", "操作人：admin", "原因：手动关闭", "开始时间："),
            "recovered": ("级别：critical", "告警值：88.50", "状态：已自动恢复", "开始时间："),
        }
        for action, needles in cases.items():
            operator = "admin" if action == "closed" else ""
            reason = "manual" if action == "closed" else ""
            content = notifier._build_content(alert, action, operator, reason)
            positions = [content.index(item) for item in needles]
            assert positions == sorted(positions), action
            assert content.splitlines()[-1].startswith("开始时间：")

    def test_没有比较值时不写告警值(self):
        notifier = AlertLifecycleNotifier(policy=None)
        content = notifier._build_content(_alert(value=None), "created", "", "")
        assert "告警值：" not in content

    def test_无数据告警不写告警值(self):
        notifier = AlertLifecycleNotifier(policy=None)
        typed = notifier._build_content(_alert(alert_type="no_data", value=1, level="warning"), "created", "", "")
        leveled = notifier._build_content(_alert(level="no_data", value=1), "closed", "admin", "manual")
        assert "告警值：" not in typed
        assert "告警值：" not in leveled
        assert "原因：手动关闭" in leveled

    def test_比较值为零仍写告警值(self):
        notifier = AlertLifecycleNotifier(policy=None)
        content = notifier._build_content(_alert(value=0), "created", "", "")
        assert "告警值：0.00" in content

    def test_告警值带秒单位且与价值变量同格式(self):
        policy = SimpleNamespace(name="响应时间", calculation_unit="s", metric_unit="s")
        notifier = AlertLifecycleNotifier(policy=policy)
        content = notifier._build_content(_alert(value=2.03112868, level="error"), "created", "", "")
        assert "告警值：2.03s" in content

    def test_告警值百分比带百分号(self):
        policy = SimpleNamespace(name="成功率", calculation_unit="percent", metric_unit="percent")
        notifier = AlertLifecycleNotifier(policy=policy)
        content = notifier._build_content(_alert(value=95), "created", "", "")
        assert "告警值：95.00%" in content

    def test_告警值按同一单位体系换成可读档(self):
        policy = SimpleNamespace(name="磁盘", calculation_unit="bytes", metric_unit="bytes")
        notifier = AlertLifecycleNotifier(policy=policy)
        content = notifier._build_content(_alert(value=2048), "created", "", "")
        assert "告警值：2.00KiB" in content

    def test_多条件告警值使用级别条件的单位(self):
        policy = SimpleNamespace(
            name="多条件",
            calculation_unit="percent",
            metric_unit="percent",
            algorithm="",
            query_condition={
                "type": "multi",
                "queries": [
                    {"ref": "a", "role": "gate", "calculation_unit": "percent", "metric_unit": "percent", "algorithm": "avg"},
                    {"ref": "b", "role": "level", "calculation_unit": "s", "metric_unit": "s", "algorithm": "avg"},
                ],
            },
        )
        notifier = AlertLifecycleNotifier(policy=policy)
        content = notifier._build_content(_alert(value=2.5), "upgraded", "", "")
        assert "告警值：2.50s" in content
        assert "告警值：2.50%" not in content

    def test_产生通知按告警所属策略取单位(self):
        policy = SimpleNamespace(name="响应时间", calculation_unit="s", metric_unit="s")
        notifier = AlertLifecycleNotifier(policy=None, policies_by_id={7: policy})
        content = notifier._build_content(_alert(value=1.5, policy_id=7), "created", "", "")
        assert "告警值：1.50s" in content

    def test_枚举比较值显示名称(self, monkeypatch):
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(name="服务"))
        monkeypatch.setattr(notifier, "_notice_enum_map", lambda policy, primary: {1: "已停止"})
        content = notifier._build_content(_alert(value=1), "created", "", "")
        assert "告警值：已停止" in content

    @pytest.mark.parametrize(
        ("value", "threshold", "unit", "expected"),
        [
            (0.9, 1.2, "s", "告警值：0.90s"),
            (950, 1100, "mebibytes", "告警值：0.93GiB"),
        ],
    )
    def test_告警值与告警名称同一单位档(self, value, threshold, unit, expected):
        from apps.monitor.tasks.utils.policy_calculate import _format_content_numbers
        from apps.monitor.utils.unit_converter import UnitConverter

        policy = SimpleNamespace(
            name="单位档",
            calculation_unit=unit,
            metric_unit=unit,
            threshold=[{"level": "critical", "method": ">", "value": threshold}],
        )
        notifier = AlertLifecycleNotifier(policy=policy)
        content = notifier._build_content(_alert(value=value, level="critical"), "created", "", "")

        name_value, _ = _format_content_numbers([value, threshold], UnitConverter.get_display_unit(unit), source_unit=unit)
        assert expected == f"告警值：{name_value}"
        assert expected in content

    def test_阈值单位不同先换到结果单位再选档(self):
        policy = SimpleNamespace(
            name="响应时间",
            calculation_unit="s",
            metric_unit="s",
            threshold_unit="ms",
            threshold=[{"level": "critical", "method": ">", "value": 1200}],
        )
        notifier = AlertLifecycleNotifier(policy=policy)
        content = notifier._build_content(_alert(value=0.9, level="critical"), "created", "", "")
        assert "告警值：0.90s" in content

    def test_没有该级别阈值时只按告警值选档(self):
        policy = SimpleNamespace(
            name="响应时间",
            calculation_unit="s",
            metric_unit="s",
            threshold=[{"level": "warning", "method": ">", "value": 1.2}],
        )
        notifier = AlertLifecycleNotifier(policy=policy)
        content = notifier._build_content(_alert(value=0.9, level="critical"), "created", "", "")
        assert "告警值：900.00ms" in content

    def test_枚举名称读取失败只记一条告警并按数值显示(self, monkeypatch, caplog):
        import logging

        def boom(**kwargs):
            raise RuntimeError("db down secret-sentinel")

        monkeypatch.setattr("apps.monitor.models.Metric", SimpleNamespace(objects=SimpleNamespace(filter=boom)))
        policy = SimpleNamespace(name="服务", query_condition={"type": "metric", "metric_id": 5})
        notifier = AlertLifecycleNotifier(policy=policy)

        with caplog.at_level(logging.WARNING, logger="monitor"):
            content = notifier._build_content(_alert(value=1), "created", "", "")

        assert "告警值：1.00" in content
        records = [
            record
            for record in caplog.records
            if record.name == "monitor" and record.msg == "event=notice_compared_value_enum_skipped metric_id=%s failed_stage=load_enum error_type=%s"
        ]
        assert len(records) == 1
        assert records[0].levelno == logging.WARNING
        assert records[0].args == (5, "RuntimeError")
        assert records[0].getMessage() == "event=notice_compared_value_enum_skipped metric_id=5 failed_stage=load_enum error_type=RuntimeError"
        assert records[0].exc_info is None
        assert not any("secret-sentinel" in record.getMessage() for record in caplog.records)
        assert not any(record.levelno >= logging.ERROR for record in caplog.records)


class TestResolveNoticeTimezone:
    def test_取第一个通知人的账号时区(self, monkeypatch):
        class FakeQuerySet:
            def first(self):
                return SimpleNamespace(timezone="America/New_York")

        monkeypatch.setattr(
            lifecycle_notify.User.objects,
            "filter",
            lambda **kwargs: FakeQuerySet(),
        )
        notifier = AlertLifecycleNotifier(policy=None)
        assert notifier._resolve_notice_timezone(["admin", "bob"]) == "America/New_York"

    def test_查不到用户时回退上海(self, monkeypatch):
        class FakeQuerySet:
            def first(self):
                return None

        monkeypatch.setattr(
            lifecycle_notify.User.objects,
            "filter",
            lambda **kwargs: FakeQuerySet(),
        )
        notifier = AlertLifecycleNotifier(policy=None)
        assert notifier._resolve_notice_timezone(["ghost"]) == "Asia/Shanghai"

    def test_无通知人时回退上海(self):
        notifier = AlertLifecycleNotifier(policy=None)
        assert notifier._resolve_notice_timezone([]) == "Asia/Shanghai"


class TestSendNormalNoticeTimezone:
    def test_发送前按通知人时区写入开始时间(self, monkeypatch):
        notifier = AlertLifecycleNotifier(policy=None)
        alert = _alert(start_event_time=datetime(2026, 8, 13, 1, 24, 0, tzinfo=timezone.utc))
        sent = {}
        monkeypatch.setattr(notifier, "_resolve_notice_timezone", lambda users: "Asia/Shanghai")
        monkeypatch.setattr(
            lifecycle_notify.SystemMgmtUtils,
            "send_msg_with_channel",
            lambda channel_id, title, content, receivers: sent.update(content=content) or {"result": True},
        )
        notifier._send_normal_notice(1, "告警通知", ["admin"], [alert], "created", "", "")
        assert "开始时间：2026-08-13 09:24:00" in sent["content"]


class TestBuildAlertCenterPayload:
    def test_字段映射与等级转换(self):
        policy = SimpleNamespace(name="策略X", organizations=[1, 2])
        notifier = AlertLifecycleNotifier(policy=policy)
        alert = _alert(end_event_time=datetime(2026, 1, 1, 11, 0, 0))
        payload = notifier._build_alert_center_payload(alert, "recovered", "op", "rsn", instance_org_map={})

        assert payload["external_id"] == "alert-1"
        assert payload["rule_id"] == "7"
        assert payload["title"] == "CPU 超阈值"
        assert payload["level"] == LEVEL_TO_ALERT_CENTER["critical"] == "0"
        assert payload["action"] == ACTION_TO_ALERT_CENTER["recovered"] == "recovery"
        assert payload["value"] == 88.5
        assert payload["start_time"] == str(int(alert.start_event_time.timestamp()))
        assert payload["end_time"] == str(int(alert.end_event_time.timestamp()))
        assert payload["resource_id"] == "inst-1"
        assert payload["resource_name"] == "主机A"
        # 实例无组织映射 -> 回退策略组织
        assert payload["organizations"] == [1, 2]
        assert payload["labels"]["policy_name"] == "策略X"
        assert payload["labels"]["operator"] == "op"
        assert payload["labels"]["reason"] == "rsn"
        assert payload["labels"]["status"] == "active"

    def test_实例摘要写入通知标签且不覆盖策略字段(self):
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(name="策略X", organizations=[1]))
        alert = _alert()
        payload = notifier._build_alert_center_payload(
            alert,
            "created",
            "",
            "",
            monitor_identity_map={
                "inst-1": {
                    "notification_labels": {
                        "ip": "10.1.2.3",
                        "policy_name": "不应覆盖",
                        "probe": {"target": "https://shop.example/health"},
                        "collector": {"nodes": "北京节点"},
                    }
                }
            },
        )
        assert payload["labels"]["ip"] == "10.1.2.3"
        assert payload["labels"]["probe"]["target"] == "https://shop.example/health"
        assert payload["labels"]["collector"]["nodes"] == "北京节点"
        assert payload["labels"]["policy_name"] == "策略X"

    def test_未知动作默认created且value为None(self):
        notifier = AlertLifecycleNotifier(policy=None)
        alert = _alert(value=None, start_event_time=None)
        payload = notifier._build_alert_center_payload(alert, "unknown", "", "")
        assert payload["action"] == "created"
        assert payload["value"] is None
        assert payload["start_time"] is None

    def test_实例组织优先于策略组织(self):
        policy = SimpleNamespace(name="P", organizations=[99])
        notifier = AlertLifecycleNotifier(policy=policy)
        alert = _alert()
        payload = notifier._build_alert_center_payload(alert, "created", "", "", instance_org_map={"inst-1": [5, 6]})
        assert payload["organizations"] == [5, 6]


def test_per_event_ack_legacy_path_forwards_shared_token(monkeypatch):
    notifier = AlertLifecycleNotifier(policy=SimpleNamespace(name="P", organizations=[1]))
    alert = _alert()
    sent = {}

    monkeypatch.setattr(lifecycle_notify, "ALERT_CENTER_PER_EVENT_ACK_ENABLED", True)
    monkeypatch.setattr(lifecycle_notify, "ALERT_CENTER_ACK_TOKEN", "receiver-secret")
    monkeypatch.setattr(
        "apps.monitor.services.alert_center_delivery.ALERT_CENTER_OUTBOX_ENABLED",
        False,
    )
    monkeypatch.setattr(notifier, "_build_instance_org_map", lambda alerts: {})
    monkeypatch.setattr(notifier, "_build_monitor_identity_map", lambda alerts: {})
    monkeypatch.setattr(
        lifecycle_notify.SystemMgmtUtils,
        "send_msg_with_channel",
        lambda channel_id, title, content, receivers, **kwargs: sent.update(content=content)
        or {
            "result": True,
            "data": {
                "event_results": [
                    {
                        "delivery_id": notifier._build_delivery_id(alert, "created"),
                        "status": "accepted",
                        "retryable": False,
                    }
                ]
            },
        },
    )

    results = notifier._push_to_alert_center(1, "告警中心", [alert], "created", "", "")

    assert sent["content"]["ack_mode"] == "per_event_v1"
    assert sent["content"]["ack_token"] == "receiver-secret"
    assert results[0][1]["success"] is True


class TestResolveNotice:
    def test_告警自带notice优先(self):
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(notice=True, notice_type_ids=[9], notice_users=["u9"]))
        alert = _alert(notice_type_ids=[1, 2], notice_users=["u1"])
        assert notifier._resolve_notice_type_ids(alert) == [1, 2]
        assert notifier._resolve_notice_users(alert) == ["u1"]

    def test_回退策略notice(self):
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(notice=True, notice_type_ids=[9], notice_users=["u9"]))
        alert = _alert(notice_type_ids=[], notice_users=[])
        assert notifier._resolve_notice_type_ids(alert) == [9]
        assert notifier._resolve_notice_users(alert) == ["u9"]

    def test_无策略返回空(self):
        notifier = AlertLifecycleNotifier(policy=None)
        alert = _alert(notice_type_ids=[], notice_users=[])
        assert notifier._resolve_notice_type_ids(alert) == []
        assert notifier._resolve_notice_users(alert) == []


class TestIsAlertCenterChannel:
    def test_nats告警中心渠道(self):
        ch = SimpleNamespace(channel_type="nats", config={"method_name": "receive_alert_events"})
        assert AlertLifecycleNotifier(None)._is_alert_center_channel(ch) is True

    def test_普通渠道(self):
        ch = SimpleNamespace(channel_type="wechat", config={})
        assert AlertLifecycleNotifier(None)._is_alert_center_channel(ch) is False

    def test_None渠道(self):
        assert AlertLifecycleNotifier(None)._is_alert_center_channel(None) is False


class TestIsPersonAssignChannel:
    def test_普通邮件渠道(self):
        ch = SimpleNamespace(channel_type="email", config={})
        assert AlertLifecycleNotifier(None)._is_person_assign_channel(ch) is True

    def test_nats渠道跳过(self):
        ch = SimpleNamespace(channel_type="nats", config={"method_name": "other"})
        assert AlertLifecycleNotifier(None)._is_person_assign_channel(ch) is False

    def test_告警中心渠道跳过(self):
        ch = SimpleNamespace(channel_type="nats", config={"method_name": "receive_alert_events"})
        assert AlertLifecycleNotifier(None)._is_person_assign_channel(ch) is False

    def test_None渠道跳过(self):
        assert AlertLifecycleNotifier(None)._is_person_assign_channel(None) is False


class TestHasSuccessfulCreatedNotice:
    def test_存在成功created记录(self):
        alert = _alert(
            notice_logs=[
                {"action": "created", "channel_id": 3, "success": True},
            ]
        )
        assert AlertLifecycleNotifier(None)._has_successful_created_notice(alert, 3) is True

    def test_渠道不匹配(self):
        alert = _alert(notice_logs=[{"action": "created", "channel_id": 99, "success": True}])
        assert AlertLifecycleNotifier(None)._has_successful_created_notice(alert, 3) is False

    def test_非created动作忽略(self):
        alert = _alert(notice_logs=[{"action": "recovered", "channel_id": 3, "success": True}])
        assert AlertLifecycleNotifier(None)._has_successful_created_notice(alert, 3) is False

    def test_非字典记录跳过(self):
        alert = _alert(notice_logs=["bad", {"action": "created", "channel_id": 3, "success": False}])
        assert AlertLifecycleNotifier(None)._has_successful_created_notice(alert, 3) is False


class TestShouldNotifyChannel:
    def _nats_channel(self):
        return SimpleNamespace(channel_type="nats", config={"method_name": "receive_alert_events"})

    def _normal_channel(self):
        return SimpleNamespace(channel_type="wechat", config={})

    def test_仅告警中心范围跳过普通渠道(self):
        notifier = AlertLifecycleNotifier(policy=None)
        assert notifier._should_notify_channel(_alert(), self._normal_channel(), 1, "created", "alert_center_only") is False

    def test_policy通知开启全部放行(self):
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(notice=True))
        assert notifier._should_notify_channel(_alert(), self._normal_channel(), 1, "created", "all_configured") is True

    def test_policy通知关闭created动作拦截(self):
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(notice=False))
        assert notifier._should_notify_channel(_alert(), self._normal_channel(), 1, "created", "all_configured") is False

    def test_policy关闭无成功created前置则拦截(self):
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(notice=False))
        alert = _alert(notice_logs=[])
        assert notifier._should_notify_channel(alert, self._normal_channel(), 1, "recovered", "all_configured") is False

    def test_policy关闭升级仅告警中心放行(self):
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(notice=False))
        alert = _alert(notice_logs=[{"action": "created", "channel_id": 1, "success": True}])
        # 普通渠道升级不放行
        assert notifier._should_notify_channel(alert, self._normal_channel(), 1, "upgraded", "all_configured") is False
        # 告警中心渠道升级放行
        assert notifier._should_notify_channel(alert, self._nats_channel(), 1, "upgraded", "all_configured") is True

    def test_policy关闭恢复有前置则放行(self):
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(notice=False))
        alert = _alert(notice_logs=[{"action": "created", "channel_id": 1, "success": True}])
        assert notifier._should_notify_channel(alert, self._normal_channel(), 1, "recovered", "all_configured") is True


class TestNotifyAlertsChannelQuery:
    def test_批量通知只查询一次渠道(self, mocker):
        channel = SimpleNamespace(id=3, channel_type="email", name="mail", config={})
        in_bulk = mocker.patch.object(lifecycle_notify.Channel.objects, "in_bulk", return_value={3: channel})
        filt = mocker.patch.object(lifecycle_notify.Channel.objects, "filter")
        notifier = AlertLifecycleNotifier(policy=SimpleNamespace(notice=True, notice_type_ids=[3], notice_users=["alice"]))
        mocker.patch.object(notifier, "enqueue_alert_center_deliveries")
        mocker.patch.object(notifier, "_send_to_channel", return_value=[])
        mocker.patch.object(notifier, "_persist_notice_logs")
        mocker.patch.object(notifier, "_reset_alert_center_flags_by_ids")

        notifier.notify_alerts(
            [_alert(notice_type_ids=[3]), _alert(id="alert-2", notice_type_ids=[3])],
            "created",
        )

        in_bulk.assert_called_once()
        filt.assert_not_called()
