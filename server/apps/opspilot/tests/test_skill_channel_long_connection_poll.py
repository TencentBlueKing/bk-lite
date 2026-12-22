"""长连接轮询在数据库断连后的恢复。不连接真实飞书或企微。"""

import logging
import runpy
import sys
import threading
import traceback
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.db import OperationalError, connection, connections

from apps.core.logger import SafeLogException
from apps.opspilot.management.commands import run_im_long_connection as im
from apps.opspilot.management.commands.run_im_long_connection import FEISHU_CLEANUP_TEMPLATE, FEISHU_LOOP_TEMPLATE, WECOM_LOOP_TEMPLATE
from apps.opspilot.services.skill_channel_long_connection_poll import STAGE_LOAD_CHANNELS, STAGE_PUMP, STAGE_RECONCILE, poll_long_connection_once

SECRET_SENTINEL = "db-password-should-not-be-logged"
POLL_MODULE = "apps.opspilot.services.skill_channel_long_connection_poll"


def _poll(load, reconcile, pump, *, loop_template=FEISHU_LOOP_TEMPLATE, cleanup_template=FEISHU_CLEANUP_TEMPLATE):
    return poll_long_connection_once(
        load,
        reconcile,
        pump,
        loop_failed_template=loop_template,
        cleanup_failed_template=cleanup_template,
    )


def _patch_close(monkeypatch, closes):
    def close():
        closes.append("close")

    monkeypatch.setattr(f"{POLL_MODULE}.close_old_connections", close)


def _assert_single_error(caplog, template, stage, error_type, exc):
    errors = [record for record in caplog.records if record.levelno >= logging.ERROR and record.name == "opspilot"]
    assert len(errors) == 1
    record = errors[0]
    assert record.msg == template
    assert record.args == (stage, error_type)
    rendered = record.getMessage()
    formatted = logging.Formatter("%(levelname)s %(name)s %(message)s").format(record)
    traceback_text = "".join(traceback.format_exception(*record.exc_info))
    assert rendered == template % (stage, error_type)
    for text in (rendered, formatted, traceback_text, caplog.text, str(record.args)):
        assert SECRET_SENTINEL not in text
    assert record.exc_info[0] is SafeLogException
    assert str(record.exc_info[1]) == error_type
    assert record.exc_info[2] is exc.__traceback__
    assert SECRET_SENTINEL in str(exc)


def test_load_failure_closes_connection_and_skips_later_stages(monkeypatch, caplog):
    closes = []
    seen = {}
    _patch_close(monkeypatch, closes)
    caplog.set_level(logging.DEBUG, logger="opspilot")

    def load():
        exc = OperationalError(f"password={SECRET_SENTINEL}")
        seen["exc"] = exc
        raise exc

    def reconcile(_channels):
        raise AssertionError("load failure must not reconcile")

    def pump():
        raise AssertionError("load failure must not pump")

    _poll(load, reconcile, pump)

    assert closes == ["close", "close"]
    _assert_single_error(caplog, FEISHU_LOOP_TEMPLATE, STAGE_LOAD_CHANNELS, "OperationalError", seen["exc"])


def test_reconcile_failure_skips_pump(monkeypatch, caplog):
    closes = []
    seen = {}
    _patch_close(monkeypatch, closes)
    caplog.set_level(logging.DEBUG, logger="opspilot")

    def load():
        return ["channel"]

    def reconcile(channels):
        assert channels == ["channel"]
        exc = OperationalError(f"password={SECRET_SENTINEL}")
        seen["exc"] = exc
        raise exc

    def pump():
        raise AssertionError("reconcile failure must not pump")

    _poll(load, reconcile, pump)

    assert closes == ["close", "close"]
    _assert_single_error(caplog, FEISHU_LOOP_TEMPLATE, STAGE_RECONCILE, "OperationalError", seen["exc"])


def test_pump_failure_runs_once(monkeypatch, caplog):
    closes = []
    seen = {}
    pumps = []
    _patch_close(monkeypatch, closes)
    caplog.set_level(logging.DEBUG, logger="opspilot")

    def load():
        return ["channel"]

    def reconcile(channels):
        assert channels == ["channel"]

    def pump():
        pumps.append("pump")
        exc = OperationalError(f"password={SECRET_SENTINEL}")
        seen["exc"] = exc
        raise exc

    _poll(load, reconcile, pump)
    _poll(load, reconcile, lambda: pumps.append("next"))

    assert pumps == ["pump", "next"]
    assert closes == ["close", "close", "close", "close"]
    _assert_single_error(caplog, FEISHU_LOOP_TEMPLATE, STAGE_PUMP, "OperationalError", seen["exc"])


def test_success_closes_before_and_after_without_an_error(monkeypatch, caplog):
    trace = []
    _patch_close(monkeypatch, trace)
    caplog.set_level(logging.DEBUG, logger="opspilot")

    def load():
        trace.append("load")
        return ["channel"]

    def reconcile(channels):
        trace.append(("reconcile", tuple(channels)))

    def pump():
        trace.append("pump")

    _poll(load, reconcile, pump)

    assert trace == ["close", "load", ("reconcile", ("channel",)), "pump", "close"]
    assert [record for record in caplog.records if record.levelno >= logging.ERROR] == []


def test_cleanup_failure_does_not_replace_the_loop_error(monkeypatch, caplog):
    seen = {}
    calls = {"n": 0}

    def close():
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError(f"dsn={SECRET_SENTINEL}")

    monkeypatch.setattr(f"{POLL_MODULE}.close_old_connections", close)
    caplog.set_level(logging.DEBUG, logger="opspilot")

    def load():
        exc = OperationalError(f"password={SECRET_SENTINEL}")
        seen["exc"] = exc
        raise exc

    _poll(load, lambda _channels: None, lambda: None)

    _assert_single_error(caplog, FEISHU_LOOP_TEMPLATE, STAGE_LOAD_CHANNELS, "OperationalError", seen["exc"])
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING and record.name == "opspilot"]
    assert len(warnings) == 1
    assert warnings[0].msg == FEISHU_CLEANUP_TEMPLATE
    assert warnings[0].args == ("RuntimeError",)
    assert warnings[0].exc_info is None
    assert SECRET_SENTINEL not in warnings[0].getMessage()


@pytest.mark.parametrize("failed_platform,template", [("feishu", FEISHU_LOOP_TEMPLATE), ("wecom", WECOM_LOOP_TEMPLATE)])
def test_both_platforms_poll_independently_after_database_failure(monkeypatch, caplog, failed_platform, template):
    failed = OperationalError(f"password={SECRET_SENTINEL}")
    wecom_ready = threading.Event()
    threads = {}
    redis = Mock()
    redis.get.return_value = None
    monkeypatch.setattr(im, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(im.wecom, "redis_client_from_env", lambda: redis)
    monkeypatch.setattr(f"{POLL_MODULE}.close_old_connections", lambda: None)

    def load_wecom():
        if "wecom" not in threads:
            threads["wecom"] = threading.get_ident()
            if failed_platform == "wecom":
                raise failed
        wecom_ready.set()
        return []

    def load_feishu():
        if "feishu" not in threads:
            threads["feishu"] = threading.get_ident()
            if failed_platform == "feishu":
                raise failed
            return []
        if not wecom_ready.wait(timeout=3):
            pytest.fail("企微没有继续轮询")
        raise KeyboardInterrupt

    monkeypatch.setattr(im.feishu, "load_long_connection_channels", load_feishu)
    monkeypatch.setattr(im.wecom, "load_long_connection_channels", load_wecom)
    with pytest.raises(KeyboardInterrupt):
        im.Command().execute(no_color=True, force_color=False)

    assert threads["feishu"] != threads["wecom"]
    _assert_single_error(caplog, template, STAGE_LOAD_CHANNELS, "OperationalError", failed)


def test_startup_without_sdk_or_redis(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="opspilot")
    for platform in ("feishu", "aibot"):
        monkeypatch.setitem(sys.modules, f"apps.opspilot.services.skill_channel_{platform}_long_connection_sdk", None)
    command = runpy.run_path(im.__file__)["Command"]()
    monkeypatch.setattr(im.wecom, "redis_client_from_env", lambda: None)
    monkeypatch.setattr(im.wecom, "load_long_connection_channels", lambda: [])
    monkeypatch.setattr(im.feishu, "load_long_connection_channels", Mock(side_effect=KeyboardInterrupt))
    monkeypatch.setattr(f"{POLL_MODULE}.close_old_connections", lambda: None)
    with pytest.raises(KeyboardInterrupt):
        command.handle()
    assert [(r.msg, r.args, r.getMessage()) for r in caplog.records if r.name == "opspilot"] == [
        (template, (), template)
        for template in (
            "event=im_long_connection_lock_unavailable failed_stage=lock error_type=RedisUnavailable",
            "event=im_long_connection_process_started",
        )
    ]


def test_both_platforms_connect_after_channels_are_enabled_and_close_on_exit(monkeypatch):
    redis = Mock()
    tokens = {}
    redis.get.side_effect = tokens.get
    redis.set.side_effect = lambda key, token, **kwargs: tokens.setdefault(key, token)
    monkeypatch.setattr(im.wecom, "redis_client_from_env", lambda: redis)
    monkeypatch.setattr(im, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(f"{POLL_MODULE}.close_old_connections", lambda: None)
    feishu = Mock()
    wecom = Mock()
    feishu.poll.return_value = None
    wecom.recv_json.side_effect = TimeoutError
    opened = threading.Event()
    wecom.send_json.side_effect = lambda frame: opened.set()
    feishu_sdk = Mock(open_feishu_sdk_transport=Mock(return_value=feishu))
    wecom_sdk = Mock(open_wecom_sdk_transport=Mock(return_value=wecom))
    prefix = "apps.opspilot.services.skill_channel_"
    monkeypatch.setitem(sys.modules, prefix + "feishu_long_connection_sdk", feishu_sdk)
    monkeypatch.setitem(sys.modules, prefix + "aibot_long_connection_sdk", wecom_sdk)
    allow = threading.Event()
    idle = threading.Event()
    feishu_config = {"connectionMode": "websocket", "app_id": "cli_a", "app_secret": SECRET_SENTINEL}
    wecom_config = {"connectionMode": "websocket", "websocket": {"botId": "bot", "secret": SECRET_SENTINEL}}

    def load_wecom():
        if not allow.is_set():
            idle.set()
            return []
        return [SimpleNamespace(enabled=True, id=1, channel_config=wecom_config)]

    rounds = iter(("disabled", "enabled", "stop"))

    def load_feishu():
        stage = next(rounds)
        if not idle.wait(timeout=3):
            pytest.fail("企微未启动")
        if stage == "disabled":
            allow.set()
            return []
        if stage == "stop":
            if not opened.wait(timeout=3):
                pytest.fail("企微未建立连接")
            raise KeyboardInterrupt
        return [SimpleNamespace(enabled=True, id=2, channel_config=feishu_config)]

    monkeypatch.setattr(im.feishu, "load_long_connection_channels", load_feishu)
    monkeypatch.setattr(im.wecom, "load_long_connection_channels", load_wecom)
    with pytest.raises(KeyboardInterrupt):
        im.Command().handle()

    assert set(tokens) == {im.wecom.LEADER_LOCK_KEY, im.feishu.LEADER_LOCK_KEY}
    assert len(set(tokens.values())) == 2
    feishu_sdk.open_feishu_sdk_transport.assert_called_once_with("cli_a", SECRET_SENTINEL)
    wecom_sdk.open_wecom_sdk_transport.assert_called_once_with(im.wecom.long_connection_url(), "bot", SECRET_SENTINEL)
    feishu.close.assert_called_once()
    wecom.close.assert_called_once()


@pytest.mark.django_db
def test_closed_driver_connection_recovers_on_the_next_poll(monkeypatch, caplog):
    if connection.vendor != "postgresql":
        pytest.skip("断连恢复需要 PostgreSQL")
    monkeypatch.setitem(connections.settings["default"], "CONN_MAX_AGE", 3600)
    monkeypatch.setitem(connections.settings["default"], "CONN_HEALTH_CHECKS", False)
    caplog.set_level(logging.DEBUG, logger="opspilot")
    outcome = {}

    def worker():
        from django.contrib.sessions.models import Session
        from django.db import close_old_connections
        from django.db import connection as thread_connection

        try:
            thread_connection.ensure_connection()
            raw = thread_connection.connection
            raw.close()
            calls = {"reconcile": 0, "pump": 0}

            def load():
                Session.objects.count()
                return ["channel"]

            def reconcile(channels):
                assert channels == ["channel"]
                calls["reconcile"] += 1

            def pump():
                calls["pump"] += 1

            _poll(load, reconcile, pump)
            _poll(load, reconcile, pump)
            outcome["calls"] = calls
            outcome["reopened"] = thread_connection.connection is not None and not thread_connection.connection.closed
        except Exception as exc:
            outcome["error"] = exc
        finally:
            close_old_connections()
            thread_connection.close()

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()

    assert "error" not in outcome
    assert outcome["calls"] == {"reconcile": 1, "pump": 1}
    assert outcome["reopened"] is True
    errors = [record for record in caplog.records if record.levelno >= logging.ERROR and record.name == "opspilot"]
    assert len(errors) == 1
    assert errors[0].msg == FEISHU_LOOP_TEMPLATE
    assert errors[0].args == (STAGE_LOAD_CHANNELS, "OperationalError")
    assert errors[0].getMessage() == FEISHU_LOOP_TEMPLATE % (STAGE_LOAD_CHANNELS, "OperationalError")
    assert errors[0].exc_info[0] is SafeLogException
    assert str(errors[0].exc_info[1]) == "OperationalError"
    assert errors[0].exc_info[2] is not None
    # 真实堆栈会带上 psycopg 源码行，那一行本身写着这句；日志正文和代理异常不能带上它。
    assert "the connection is closed" not in errors[0].getMessage()
    assert "the connection is closed" not in str(errors[0].exc_info[1])
