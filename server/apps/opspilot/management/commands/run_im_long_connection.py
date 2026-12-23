"""飞书和企微共享 Django 进程，各自轮询并维护选主锁。"""

import threading
import uuid

from django.core.management.base import BaseCommand

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.services import skill_channel_aibot_long_connection as wecom
from apps.opspilot.services import skill_channel_feishu_long_connection as feishu
from apps.opspilot.services.skill_channel_long_connection_poll import poll_long_connection_once

POLL_SECONDS = 1
FEISHU_LOOP_TEMPLATE = "event=feishu_long_connection_loop_failed failed_stage=%s error_type=%s"
FEISHU_CLEANUP_TEMPLATE = "event=feishu_long_connection_db_cleanup_failed failed_stage=db_cleanup error_type=%s"
WECOM_LOOP_TEMPLATE = "event=wecom_aibot_long_connection_loop_failed failed_stage=%s error_type=%s"
WECOM_CLEANUP_TEMPLATE = "event=wecom_aibot_long_connection_db_cleanup_failed failed_stage=db_cleanup error_type=%s"


def _open_feishu(app_id, app_secret):
    from apps.opspilot.services.skill_channel_feishu_long_connection_sdk import open_feishu_sdk_transport

    return open_feishu_sdk_transport(app_id, app_secret)


def _open_wecom(url, bot_id, secret):
    from apps.opspilot.services.skill_channel_aibot_long_connection_sdk import open_wecom_sdk_transport

    return open_wecom_sdk_transport(url, bot_id, secret)


def _answer(request):
    from apps.opspilot.services.skill_channel_aibot_long_connection_agent import run_long_connection_answer

    return run_long_connection_answer(request)


def _poll(stop, load, leader, loop_template, cleanup_template):
    try:
        while not stop.is_set():
            poll_long_connection_once(
                load,
                leader.reconcile,
                leader.pump,
                loop_failed_template=loop_template,
                cleanup_failed_template=cleanup_template,
            )
            stop.wait(POLL_SECONDS)
    finally:
        leader.stop_all()


class Command(BaseCommand):
    help = "维持已启用的飞书和企微智能机器人长连接"
    requires_system_checks = []

    def handle(self, *args, **options):
        redis = wecom.redis_client_from_env()
        if redis is None:
            logger.warning("event=im_long_connection_lock_unavailable failed_stage=lock error_type=RedisUnavailable")
        feishu_leader = feishu.FeishuLongConnectionLeader(lock=feishu.new_leader_lock(redis), opener=_open_feishu, agent_runner=_answer)
        wecom_leader = wecom.WecomAibotLongConnectionLeader(
            lock=wecom.LeaderLock(redis, token=uuid.uuid4().hex), opener=_open_wecom, agent_runner=_answer
        )
        # SDK 握手可能阻塞，不能让一方重连耽误另一方续租。
        stop = threading.Event()
        worker = threading.Thread(
            target=_poll,
            args=(stop, wecom.load_long_connection_channels, wecom_leader, WECOM_LOOP_TEMPLATE, WECOM_CLEANUP_TEMPLATE),
            name="wecom-long-connection",
            daemon=True,
        )
        worker.start()
        try:
            logger.info("event=im_long_connection_process_started")
            _poll(stop, feishu.load_long_connection_channels, feishu_leader, FEISHU_LOOP_TEMPLATE, FEISHU_CLEANUP_TEMPLATE)
        finally:
            stop.set()
            worker.join(timeout=POLL_SECONDS)
