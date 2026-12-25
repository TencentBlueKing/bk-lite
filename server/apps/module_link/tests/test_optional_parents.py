import ast
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]


def _module_level_imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.append(node.module)
    return modules


def test_tasks_do_not_import_parent_services_at_module_level():
    modules = _module_level_imports(APP_ROOT / "tasks.py")
    assert modules == ["celery", "apps.core.logger"]


def test_recycle_skips_when_either_parent_missing(monkeypatch):
    from apps.module_link.tasks import recycle_expired_cmdb_monitor_tasks

    monkeypatch.setattr("django.apps.apps.is_installed", lambda name: name == "apps.cmdb")
    assert recycle_expired_cmdb_monitor_tasks() == 0

    monkeypatch.setattr("django.apps.apps.is_installed", lambda name: name == "apps.monitor")
    assert recycle_expired_cmdb_monitor_tasks() == 0

    monkeypatch.setattr("django.apps.apps.is_installed", lambda name: False)
    assert recycle_expired_cmdb_monitor_tasks() == 0


def test_installed_product_can_start_without_the_other_package():
    """仅删掉 INSTALLED_APPS 不够。安装包可能完全不含另一产品的 Python 文件。"""
    import os
    import subprocess
    import sys

    probe = """
import sys
import django
from django.apps import apps
from django.urls import get_resolver

sys.modules['apps.' + sys.argv[1]] = None
sys.modules['apps.workflow'] = None
if 'node_mgmt' not in sys.argv[3].split(','):
    sys.modules['apps.node_mgmt'] = None
django.setup()
assert apps.is_installed('apps.module_link')
assert not apps.is_installed('apps.' + sys.argv[1])
assert apps.is_installed('apps.' + sys.argv[2])
assert get_resolver().url_patterns
from apps.module_link.urls import urlpatterns
assert urlpatterns == []
if sys.argv[2] == 'monitor':
    from apps.monitor.services.node_mgmt import InstanceConfigService
    InstanceConfigService._backfill_cmdb_monitor_ids([{'instance_id': 'm1', 'cmdb_id': 'old-reference'}])
    assert 'apps.module_link.services.backfill' not in sys.modules
"""
    for product, missing, installed in (("monitor", "cmdb", "monitor,node_mgmt"), ("monitor", "cmdb", "monitor"), ("cmdb", "monitor", "cmdb")):
        env = dict(os.environ, INSTALL_APPS=installed, DJANGO_SETTINGS_MODULE="settings", DB_ENGINE="sqlite", DB_NAME=":memory:")
        subprocess.run([sys.executable, "-c", probe, missing, product, installed], cwd=APP_ROOT.parents[1], env=env, check=True, timeout=60)
