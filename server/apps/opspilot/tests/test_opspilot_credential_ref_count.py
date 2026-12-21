"""OpsPilot 凭据引用计数。断言请求和响应。"""

import json

import pytest

from apps.opspilot.models import LLMSkill, SkillTools
from apps.opspilot.nats_credential_refs import opspilot_count_credential_refs
from apps.system_mgmt.services.credential_ref_count import (
    REF_NATS_METHODS,
    assert_credential_unreferenced,
    list_ref_chips,
)
from apps.system_mgmt.services.credential_service import CredentialServiceError

pytestmark = pytest.mark.django_db

SHARED = "crd-shared"
TLS = "crd-tls"
GHOST = "crd-ghost"
MISSING = "crd-missing"


def test_counts_each_stored_slot_once():
    """两台 MySQL 共用一个编号计 2，params 再计 1。同一实例的账号槽和证书槽计 2。"""
    LLMSkill.objects.create(
        name="ref-count-skill",
        team=[1],
        skill_prompt=json.dumps([{"credential_id": GHOST, "text": SHARED}]),
        tools=[
            {
                "name": "mysql",
                "kwargs": [
                    {
                        "key": "mysql_instances",
                        "value": [
                            {
                                "id": "db-1",
                                "credential_id": SHARED,
                                "credential_actor": {"username": "keeper", "domain": "d.example", "team_id": 1},
                            },
                            {"id": "db-2", "credential_id": SHARED, "credential_actor": "broken"},
                            {"id": "hand", "host": "db.internal", "user": "hand", "note": SHARED},
                            {"id": "blank", "credential_id": "   ", "tls_credential_id": ""},
                            "skip",
                            None,
                        ],
                    },
                    {"key": "broken_json", "value": "[not-json"},
                    {"key": "object_json", "value": json.dumps({"credential_id": GHOST})},
                ],
            },
            {
                "name": "mysql",
                "kwargs": [
                    {
                        "key": "mysql_instances",
                        "value": json.dumps(
                            [
                                "skip",
                                {
                                    "id": "db-tls",
                                    "credential_source": "manual",
                                    "credential_id": TLS,
                                    "tls_credential_id": TLS,
                                    "credential_actor": None,
                                },
                            ]
                        ),
                    }
                ],
            },
        ],
    )
    SkillTools.objects.create(
        name="ref-count-custom",
        description=f"help {GHOST}",
        team=[1],
        params={
            "intro": f"prompt {SHARED}",
            "kwargs": [
                {
                    "key": "rows",
                    "value": [
                        {
                            "credential_id": f"  {SHARED}  ",
                            "tls_credential_id": "   ",
                            "credential_actor": [],
                        }
                    ],
                }
            ],
        },
    )

    response = opspilot_count_credential_refs([SHARED, SHARED, TLS, GHOST, MISSING])

    assert response == {
        "result": True,
        "data": {"counts": {SHARED: 2 + 1, TLS: 1 + 1, GHOST: 0, MISSING: 0}},
    }


def test_rejects_invalid_credential_id_lists():
    assert opspilot_count_credential_refs(["crd"] * 101) == {"result": False, "message": "invalid"}
    assert opspilot_count_credential_refs(["crd", ""]) == {"result": False, "message": "invalid"}
    assert opspilot_count_credential_refs("crd") == {"result": False, "message": "invalid"}
    assert opspilot_count_credential_refs(None) == {"result": False, "message": "invalid"}
    assert opspilot_count_credential_refs([]) == {"result": True, "data": {"counts": {}}}


def test_ref_map_names_opspilot_count():
    assert REF_NATS_METHODS["opspilot"] == "opspilot_count_credential_refs"


def test_positive_opspilot_count_blocks_delete(monkeypatch):
    def run(_client, method, credential_ids, **options):
        count = int(method == "opspilot_count_credential_refs")
        return {"result": True, "data": {"counts": {key: count for key in credential_ids}}}

    monkeypatch.setattr("apps.system_mgmt.services.credential_ref_count.RpcClient.run", run)
    assert list_ref_chips([SHARED]) == {SHARED: [{"module": "opspilot", "count": 1}]}
    with pytest.raises(CredentialServiceError, match="in_use"):
        assert_credential_unreferenced(SHARED)
