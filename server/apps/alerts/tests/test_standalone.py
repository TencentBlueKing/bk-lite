import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace


def test_alerts_start_and_resolve_teams_without_cmdb_or_job_packages():
    probe = """
import sys
from types import SimpleNamespace

import django
from django.apps import apps
from django.urls import get_resolver

attempts = []
class MissingProducts:
    def find_spec(self, fullname, path, target=None):
        if fullname in {"apps.cmdb", "apps.job_mgmt"}:
            attempts.append(fullname)
            raise ModuleNotFoundError(fullname, name=fullname)

sys.meta_path.insert(0, MissingProducts())
django.setup()
assert apps.is_installed("apps.alerts")
assert get_resolver().url_patterns

from apps.alerts.enrichment.keys import BUILTIN_CMDB_PRESET, resolve_rule_binding
from apps.alerts.enrichment.providers.cmdb import lookup_ci_context
from apps.alerts.urls import urlpatterns
from apps.alerts.utils.util import encode_team_secret, decode_team_secret
from apps.alerts.views.action import verify_job_signature
from apps.rpc.job_callback import get_signed_headers

assert urlpatterns
assert decode_team_secret(encode_team_secret("fixture", 5)) == {"source_secret": "fixture", "team_id": "5"}
assert not verify_job_signature(SimpleNamespace(META={}))
payload = {"execution_id": 7}
meta = {"HTTP_" + k.upper().replace("-", "_"): v for k, v in get_signed_headers(payload).items()}
assert verify_job_signature(SimpleNamespace(META=meta, data=payload))
assert not verify_job_signature(SimpleNamespace(META=meta, data={"execution_id": 8}))
assert lookup_ci_context([5], inst_uuids=[]) == {}
rule = SimpleNamespace(preset_key=BUILTIN_CMDB_PRESET)
identity = "63e4a531-b6bb-43cc-9eae-8eb8a09f795e"
assert resolve_rule_binding({"cmdb_id": identity.upper()}, rule) == {"inst_uuid": identity}
assert resolve_rule_binding({"cmdb_id": "invalid", "monitor_id": "m1"}, rule) == {"monitor_id": "m1"}
assert not attempts, attempts
"""
    env = dict(os.environ, DJANGO_SETTINGS_MODULE="settings", INSTALL_APPS="alerts", DB_ENGINE="sqlite", DB_NAME=":memory:")
    subprocess.run([sys.executable, "-c", probe], cwd=Path(__file__).resolve().parents[3], env=env, check=True, timeout=60)


def test_installed_cmdb_receives_original_organization_scope(mocker):
    from apps.alerts.enrichment.providers.cmdb import lookup_ci_context

    lookup = mocker.Mock(return_value={"ci": []})
    mocker.patch.dict(sys.modules, {"apps.cmdb.services.ci_context": SimpleNamespace(lookup_ci_context=lookup)})
    mocker.patch("django.apps.apps.is_installed", side_effect=lambda name: name == "apps.cmdb")
    assert lookup_ci_context([5], inst_uuids=["ci"]) == {"ci": []}
    lookup.assert_called_once_with([5], inst_uuids=["ci"])
