import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "ci_test_scope.py"


class TestServerScope(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        server = Path(directory.name)
        self.script = server / "scripts" / SCRIPT.name
        self.script.parent.mkdir()
        shutil.copyfile(SCRIPT, self.script)
        for app in ("alerts", "cmdb", "monitor", "core", "opspilot", "workflow"):
            (server / "apps" / app).mkdir(parents=True)

    def scope(self, *files):
        paths = b"".join(path.encode() + b"\0" for path in files)
        result = subprocess.run([sys.executable, str(self.script)], input=paths, check=True, capture_output=True)
        return result.stdout.decode().strip()

    def test_local_changes_have_one_application_scope(self):
        self.assertEqual(self.scope("server/apps/alerts/views.py", "server/apps/alerts/tests/test_入口.py"), "apps/alerts")

    def test_rename_includes_both_apps_without_unrelated_files(self):
        self.assertEqual(
            self.scope("server/apps/monitor/old.py", "server/apps/cmdb/new name.py", "web/package.json", "server/apps/job_mgmt/docs/guide.md"),
            "apps/cmdb apps/monitor",
        )

    def test_runtime_and_shared_changes_take_precedence(self):
        for path in (
            "server/apps/core/management/commands/celery_queue.py",
            "server/apps/opspilot/pi/package.json",
            "server/apps/core/tests/test_release_startup_service.py",
            "server/apps/core/tests/test_celery_runtime.py",
            "server/apps/opspilot/support-files/skill_packages/ppt-master/scripts/tool.py",
            "server/config/components/database.py",
            "server/pytest.ini",
            "server/urls.py",
            "server/asgi.py",
            "server/nats_client/clients.py",
            "server/migrate_patch/patches/dameng/alerts/0033_migrate_legacy_match_rules.py",
            "server/apps/nonexistent/deleted.py",
            "server/apps/bad\nname/task.py",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.scope("server/apps/alerts/views.py", path), "full")

    def test_shared_application_test_alone_stays_in_its_application(self):
        self.assertEqual(self.scope("server/apps/core/tests/test_logger_source_contract_pure.py"), "apps/core")

    def test_app_migration_also_verifies_database_patch_copies(self):
        self.assertEqual(
            self.scope("server/apps/alerts/migrations/0033_migrate_legacy_match_rules.py"),
            "apps/alerts apps/core/tests/test_dameng_lock_migrate_patch_copies.py",
        )

    def test_workflow_coverage_entry_point_checks_its_application(self):
        self.assertEqual(self.scope("server/scripts/test_workflow.sh"), "apps/workflow")

    def test_collector_check_runs_script_tests(self):
        self.assertEqual(self.scope("server/scripts/check_plugin_collect_detect.py"), "scripts/tests")

    def test_no_server_code_does_not_start_pytest(self):
        self.assertEqual(self.scope("server/apps/alerts/docs/guide.md", "web/package.json"), "skip")
        self.assertEqual(self.scope("server/apps/core/openapi/README.md", "server/apps/alerts/ARCHITECTURE.md"), "skip")

    def test_runtime_markdown_is_part_of_its_app(self):
        self.assertEqual(self.scope("server/apps/opspilot/support-files/prompts/agent.md"), "apps/opspilot")
