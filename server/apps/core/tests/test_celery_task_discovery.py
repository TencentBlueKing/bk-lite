"""在完整 Django 配置下验证 worker 自动发现定时任务。"""

import subprocess
import sys
from pathlib import Path


def test_worker_discovers_core_beat_tasks_without_http_checks(monkeypatch):
    # 在干净进程中启动，避免同一测试套件里的手动导入掩盖注册遗漏。
    program = """
import django
django.setup()
from apps.core.celery import app
from apps.core.celery_runtime import inspect_registry
from apps.core.config import CELERY_BEAT_SCHEDULE
missing = {entry["task"] for entry in CELERY_BEAT_SCHEDULE.values()} - set(inspect_registry(app))
assert not missing, missing
"""
    monkeypatch.setenv("DJANGO_SETTINGS_MODULE", "settings")
    monkeypatch.setenv("CELERY_SKIP_CHECKS", "1")
    subprocess.run(
        [sys.executable, "-c", program],
        cwd=Path(__file__).resolve().parents[3],
        check=True,
        timeout=90,
    )
