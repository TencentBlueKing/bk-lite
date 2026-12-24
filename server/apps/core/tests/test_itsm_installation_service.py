import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "installed, switch, enabled",
    [
        ("", "", False),
        ("", "true", True),
        ("system_mgmt", "true", False),
        ("itsm", "", True),
    ],
)
def test_service_desk_activation_controls_api_and_beat(installed, switch, enabled):
    program = """
import django
django.setup()
from django.apps import apps
from django.conf import settings
from django.urls import get_resolver
from apps.core.openapi.registry import default_registry

enabled = apps.is_installed("apps.itsm")
assert ("itsm-private" in settings.MINIO_PRIVATE_BUCKETS) == enabled
assert any(key.startswith('itsm-') for key in settings.CELERY_BEAT_SCHEDULE) == enabled
assert ('itsp' in default_registry.services()) == enabled
assert 'itsm' not in default_registry.services()
assert any(str(route.pattern) == 'api/v1/itsm/' for route in get_resolver().url_patterns) == enabled
print('desk-enabled' if enabled else 'desk-disabled')
"""
    env = {**os.environ, "ENABLE_CELERY": "true", "DJANGO_SETTINGS_MODULE": "settings", "INSTALL_APPS": installed}
    env["ITSP_ENABLED"] = switch
    result = subprocess.run(
        [sys.executable, "-c", program], cwd=Path(__file__).resolve().parents[3], env=env, capture_output=True, text=True, timeout=90
    )
    assert result.returncode == 0, result.stderr[-1500:]
    assert ("desk-enabled" if enabled else "desk-disabled") in result.stdout.splitlines()
