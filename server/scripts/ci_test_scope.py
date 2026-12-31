"""从 git diff --no-renames --name-only -z 选择 PR 的 Server 测试范围。"""

import re
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
SHARED = ("core/", "base/", "rpc/", "opspilot/pi/", "opspilot/harness/", "opspilot/support-files/skill_packages/ppt-master/")
RUNTIME_TESTS = {"tests/test_release_startup_service.py", "tests/test_server_test_runner_service.py"}
MIGRATION_CONTRACT = "apps/core/tests/test_dameng_lock_migrate_patch_copies.py"


def select_scope(paths):
    targets = set()
    for path in paths:
        if path == ".github/workflows/server-celery-runtime-check.yml":
            return "full"
        if not path.startswith("server/"):
            continue
        if path in {"server/scripts/test_workflow.sh", "server/.coveragerc.workflow"}:
            targets.add("apps/workflow")
            continue
        if path in {"server/scripts/check_plugin_collect_detect.py", "server/scripts/tests/test_check_plugin_collect_detect.py"}:
            targets.add("scripts/tests")
            continue
        if not path.startswith("server/apps/"):
            if path.endswith(".md"):
                continue
            return "full"
        relative = path.removeprefix("server/apps/")
        app, _, file = relative.partition("/")
        if (file.startswith("docs/") and file.endswith(".md")) or Path(file).name in {"README.md", "ARCHITECTURE.md"}:
            continue
        if not re.fullmatch(r"[a-zA-Z0-9_]+", app) or not (SERVER / "apps" / app).is_dir():
            return "full"
        if relative.startswith(SHARED) and (not file.startswith("tests/test_") or "celery" in file or file in RUNTIME_TESTS):
            return "full"
        if file.startswith("migrations/"):
            targets.add(MIGRATION_CONTRACT)
        targets.add(f"apps/{app}")
    if "apps/core" in targets:
        targets.discard(MIGRATION_CONTRACT)
    return " ".join(sorted(targets)) or "skip"


if __name__ == "__main__":
    print(select_scope(sys.stdin.buffer.read().decode(errors="replace").split("\0")))
