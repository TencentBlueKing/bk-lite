"""在干净解释器中验证 RPC 注册不会触发全站检查和重型业务初始化。"""

import os
import subprocess
import sys
from pathlib import Path


def test_listener_registers_monitor_without_loading_http_or_batch_processing():
    program = """
import django
import sys

django.setup()
from nats_client.management.commands.nats_listener import Command
from nats_client.registry import default_registry
from django.conf import settings

class Probe(Command):
    def inner_run(self, *args, **kwargs):
        assert settings.NATS_NAMESPACE + '.create_monitor_object' in default_registry.registry
        unexpected = {
            settings.ROOT_URLCONF, 'apps.monitor.tasks.services.policy_scan.scanner',
            'apps.cmdb.utils.export', 'apps.cmdb.utils.Import', 'openpyxl', 'pandas',
        }.intersection(sys.modules)
        assert not unexpected, sorted(unexpected)

Probe().run_from_argv(['manage.py', 'nats_listener'])
"""
    result = subprocess.run(
        [sys.executable, "-c", program],
        cwd=Path(__file__).resolve().parents[3],
        env={**os.environ, "DJANGO_SETTINGS_MODULE": "settings", "INSTALL_APPS": "system_mgmt,monitor,cmdb,node_mgmt,alerts,opspilot,workflow,job_mgmt,operation_analysis,log,apm"},
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stderr
