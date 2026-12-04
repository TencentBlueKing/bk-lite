import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("enabled", ["False", "True"])
def test_django_check_starts_with_job_management(enabled):
    server_root = Path(__file__).resolve().parents[3]
    env = os.environ.copy()
    env.update(ENABLE_CELERY=enabled, SECRET_KEY="test-only")
    result = subprocess.run(
        [sys.executable, "manage.py", "check"],
        cwd=server_root,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr[-2000:]
