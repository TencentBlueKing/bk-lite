"""连接测试按点测试的人解析仓库凭据。走 SkillToolsViewSet 的真实测试动作。"""

import copy
import json
from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.base.models import User
from apps.opspilot.models import LLMSkill
from apps.opspilot.services import tool_connection_vault as vault_module
from apps.opspilot.viewsets import llm_view as llm_view_module
from apps.opspilot.viewsets.llm_view import SkillToolsViewSet
from apps.system_mgmt.models import CredentialType, Group
from apps.system_mgmt.services.credential_service import create_credential, seed_builtin_types

pytestmark = pytest.mark.django_db

REJECTED = "当前凭据不可用，请改为手填或另选一份凭据。"
VIEW = "apps.opspilot.viewsets.llm_view"
SECRET = "VAULT-SECRET-9f3a"
TOKEN = "VAULT-TOKEN-9f3a"
DECOY = "TYPED-SHOULD-NOT-BE-USED"
TYPED_PASSWORD = "TYPED-PASSWORD-9f3a"
TYPED_CA = "TYPED-CA"
CA = "VAULT-CA-9f3a"
CERT = "VAULT-CERT-9f3a"
KEY = "VAULT-KEY-9f3a"
KUBECONFIG = "VAULT-KUBECONFIG-9f3a"
SLOT_KEYS = (
    "credential_source",
    "credential_id",
    "credential_name",
    "credential_actor",
    "tls_credential_source",
    "tls_credential_id",
    "tls_credential_name",
    "tls_credential_actor",
)
TLS_FIELDS = {"ca": CA, "cert": CERT, "key": KEY}


@dataclass(frozen=True)
class Projection:
    id: str
    action: str
    body: dict
    type_key: str
    fields: dict
    driver: str
    expected: dict
    tls_expected: dict | None = None


PROJECTIONS = (
    Projection(
        "mysql-cert",
        "test_mysql_connection",
        {"host": "db.example.com", "port": 3306, "password": DECOY},
        "sql",
        {"username": "vault-user", "password": SECRET},
        f"{VIEW}.test_mysql_instance",
        {"user": "vault-user", "password": SECRET},
        {"ssl_ca": CA, "ssl_cert": CERT, "ssl_key": KEY},
    ),
    Projection(
        "oracle",
        "test_oracle_connection",
        {"host": "ora.example.com", "port": 1521},
        "sql",
        {"username": "vault-user", "password": SECRET},
        f"{VIEW}.test_oracle_instance",
        {"user": "vault-user", "password": SECRET},
    ),
    Projection(
        "postgres",
        "test_postgres_connection",
        {"host": "pg.example.com", "port": 5432},
        "sql",
        {"username": "vault-user", "password": SECRET},
        f"{VIEW}.test_postgres_instance",
        {"user": "vault-user", "password": SECRET},
    ),
    Projection(
        "mssql",
        "test_mssql_connection",
        {"host": "mssql.example.com", "port": 1433},
        "sql",
        {"username": "vault-user", "password": SECRET},
        "apps.opspilot.metis.llm.tools.mssql.connection.test_mssql_instance",
        {"user": "vault-user", "password": SECRET},
    ),
    Projection(
        "jenkins",
        "test_jenkins_connection",
        {"jenkins_url": "https://ci.example.com"},
        "jenkins",
        {"username": "vault-user", "password": SECRET},
        f"{VIEW}.test_jenkins_instance",
        {"jenkins_username": "vault-user", "jenkins_password": SECRET},
    ),
    Projection(
        "ad",
        "test_ad_connection",
        {"host": "ad.example.com", "port": 636},
        "sql",
        {"username": "cn=vault,dc=example", "password": SECRET},
        "apps.opspilot.metis.llm.tools.activedirectory.connection.test_ad_instance",
        {"bind_dn": "cn=vault,dc=example", "bind_password": SECRET},
    ),
    Projection(
        "kubernetes",
        "test_kubernetes_connection",
        {},
        "kubeconfig",
        {"kubeconfig": KUBECONFIG},
        f"{VIEW}.test_kubernetes_instance",
        {"kubeconfig_data": KUBECONFIG},
    ),
    Projection(
        "redis-token",
        "test_redis_connection",
        {"url": "redis://cache.example.com:6379", "password": DECOY},
        "token",
        {"token": TOKEN},
        f"{VIEW}.test_redis_instance",
        {"username": "", "password": TOKEN},
        {"ssl_ca_certs": CA, "ssl_certfile": CERT, "ssl_keyfile": KEY},
    ),
    Projection(
        "redis-blank-username",
        "test_redis_connection",
        {"url": "redis://cache.example.com:6379", "username": ""},
        "token",
        {"token": TOKEN},
        f"{VIEW}.test_redis_instance",
        {"username": "", "password": TOKEN},
    ),
    Projection(
        "redis-username-wins",
        "test_redis_connection",
        {"url": "redis://cache.example.com:6379", "username": "page-user", "account_mode": "token"},
        "sql",
        {"username": "vault-user", "password": SECRET},
        f"{VIEW}.test_redis_instance",
        {"username": "vault-user", "password": SECRET},
    ),
    Projection(
        "redis-account-mode",
        "test_redis_connection",
        {"url": "redis://cache.example.com:6379", "account_mode": "sql"},
        "sql",
        {"username": "vault-user", "password": SECRET},
        f"{VIEW}.test_redis_instance",
        {"username": "vault-user", "password": SECRET},
    ),
    Projection(
        "es-api-key-mode",
        "test_es_connection",
        {"url": "https://es.example.com:9200", "api_key_mode": True, "account_mode": "sql"},
        "token",
        {"token": TOKEN},
        f"{VIEW}.test_es_instance",
        {"api_key": TOKEN, "username": "", "password": ""},
    ),
    Projection(
        "es-account-mode",
        "test_es_connection",
        {"url": "https://es.example.com:9200", "account_mode": "token"},
        "token",
        {"token": TOKEN},
        f"{VIEW}.test_es_instance",
        {"api_key": TOKEN},
    ),
    Projection(
        "es-sql",
        "test_es_connection",
        {"url": "https://es.example.com:9200"},
        "sql",
        {"username": "vault-user", "password": SECRET},
        f"{VIEW}.test_es_instance",
        {"username": "vault-user", "password": SECRET, "api_key": ""},
        {"ca_certs": CA, "client_cert": CERT, "client_key": KEY},
    ),
)


def _body(response):
    if hasattr(response, "data"):
        return response.data
    return json.loads(response.content.decode("utf-8"))


def _group(name):
    return Group.objects.create(name=name, parent_id=0, is_delete=False)


def _user(group, *, username, domain, superuser=True, groups=None, permission=None):
    user = User.objects.create_user(
        username=username,
        password="x",
        domain=domain,
        locale="en",
        group_list=groups if groups is not None else [{"id": group.id, "name": group.name}],
    )
    user.is_superuser = superuser
    if not superuser:
        user.roles = ["opspilot--module_admin"]
    user.save()
    if not superuser:
        user.permission = {"opspilot": permission or {"tool_list-View"}}
    return user


def _seeder(group):
    return SimpleNamespace(
        username="seeder",
        domain="domain.com",
        current_team=group.id,
        group_list=[{"id": group.id, "name": group.name}],
        is_superuser=True,
    )


def _types():
    seed_builtin_types()
    CredentialType.objects.update_or_create(
        key="tls_client",
        defaults={
            "name": "客户端证书",
            "is_builtin": False,
            "categories": ["other"],
            "fields": [
                {"id": "ca", "name": "CA", "kind": "secret", "required": False},
                {"id": "cert", "name": "证书", "kind": "secret", "required": False},
                {"id": "key", "name": "私钥", "kind": "secret", "required": False},
            ],
        },
    )
    CredentialType.objects.update_or_create(
        key="jenkins",
        defaults={
            "name": "Jenkins",
            "is_builtin": False,
            "categories": ["middleware"],
            "fields": [
                {"id": "username", "name": "用户名", "kind": "string", "required": True},
                {"id": "password", "name": "密码", "kind": "secret", "required": True},
            ],
        },
    )
    CredentialType.objects.update_or_create(
        key="kubeconfig",
        defaults={
            "name": "Kubeconfig",
            "is_builtin": False,
            "categories": ["middleware"],
            "fields": [{"id": "kubeconfig", "name": "Kubeconfig", "kind": "secret", "required": True}],
        },
    )


def _credential(group, *, type_key, name, fields):
    return create_credential(
        {"name": name, "type": type_key, "group_id": group.id, "fields": fields},
        _seeder(group),
    )


def _post(action, data, user, team_id):
    factory = APIRequestFactory()
    request = factory.post("/", data=data, format="json")
    force_authenticate(request, user=user)
    request.COOKIES["current_team"] = str(team_id)
    return SkillToolsViewSet.as_view({"post": action})(request)


def _actor(user, group):
    return {"username": user.username, "domain": user.domain, "team_id": group.id}


def _forged_actor():
    return {"username": "forged-editor", "domain": "forged.example", "team_id": 999}


def _skill(group, credential, keeper):
    return LLMSkill.objects.create(
        name="bound-skill",
        team=[group.id],
        skill_prompt="保持不变",
        tools=[
            {
                "id": 8,
                "name": "mysql",
                "kwargs": [
                    {
                        "key": "mysql_instances",
                        "value": [
                            {
                                "id": "db-1",
                                "host": "db-old.internal",
                                "credential_source": "vault",
                                "credential_id": credential.credential_id,
                                "credential_name": "库内 MySQL",
                                "credential_actor": _actor(keeper, group),
                                "tls_credential_source": "manual",
                            }
                        ],
                    }
                ],
            }
        ],
    )


def _snapshot(skill):
    skill.refresh_from_db()
    return (
        skill.name,
        skill.skill_prompt,
        copy.deepcopy(skill.team),
        copy.deepcopy(skill.tools),
        skill.updated_by,
        skill.updated_by_domain,
    )


def _assert_hidden(body, *needles):
    rendered = json.dumps(body, ensure_ascii=False)
    for needle in needles:
        assert needle not in rendered


def _assert_rejected(response, *needles):
    assert response.status_code == 400
    body = _body(response)
    assert body["result"] is False
    assert body["message"] == REJECTED
    _assert_hidden(body, *needles)
    return body


def _allow_public_target(mocker):
    mocker.patch(f"{VIEW}.SSRFValidator.validate", return_value=None)


def _capture_mysql_normalize(mocker):
    seen = {}
    real = llm_view_module.normalize_mysql_instance

    def _capture(instance, *args, **kwargs):
        seen["opened"] = instance
        return real(instance, *args, **kwargs)

    mocker.patch(f"{VIEW}.normalize_mysql_instance", side_effect=_capture)
    return seen


def test_mysql_vault_connection_uses_the_signed_in_user(mocker):
    _types()
    _allow_public_target(mocker)
    seen = _capture_mysql_normalize(mocker)
    driver = mocker.patch(f"{VIEW}.test_mysql_instance", return_value=True)
    group = _group("test-mysql-home")
    tester = _user(group, username="mysql-tester", domain="testers.example")
    keeper = _user(group, username="keeper-configurer", domain="kept.example")
    credential = _credential(group, type_key="sql", name="库内 MySQL", fields={"username": "vault-user", "password": SECRET})
    skill = _skill(group, credential, keeper)
    before = _snapshot(skill)
    payload = {
        "host": "db.example.com",
        "port": 3306,
        "user": "typed-user-ignored",
        "password": DECOY,
        "ssl_ca": TYPED_CA,
        "credential_source": "vault",
        "credential_id": credential.credential_id,
        "credential_name": "CLIENT-CRED-NAME",
        "credential_actor": _forged_actor(),
        "tls_credential_source": "manual",
        "tls_credential_id": "tls-should-drop",
        "tls_credential_actor": _actor(keeper, group),
    }

    response = _post("test_mysql_connection", payload, tester, group.id)

    body = _body(response)
    assert response.status_code == 200
    assert body["result"] is True
    assert body["data"]["success"] is True
    _assert_hidden(body, SECRET, DECOY, credential.credential_id, "vault-user", "forged-editor", "keeper-configurer", "tls-should-drop")
    opened = seen["opened"]
    assert opened["user"] == "vault-user"
    assert opened["password"] == SECRET
    assert opened["ssl_ca"] == TYPED_CA
    for key in SLOT_KEYS:
        assert key not in opened
    driven = driver.call_args.args[0]
    assert driven["user"] == "vault-user"
    assert driven["password"] == SECRET
    assert driven["ssl_ca"] == TYPED_CA
    assert "credential_id" not in driven
    assert _snapshot(skill) == before


def test_mysql_vault_connection_rejects_an_editor_who_cannot_use_the_credential(mocker):
    _types()
    _allow_public_target(mocker)
    driver = mocker.patch(f"{VIEW}.test_mysql_instance", return_value=True)
    home = _group("test-deny-home")
    other = _group("test-deny-other")
    keeper = _user(home, username="keeper-configurer", domain="kept.example")
    editor = _user(
        other,
        username="outsider-editor",
        domain="out.example",
        superuser=False,
        groups=[{"id": other.id, "name": other.name}],
    )
    credential = _credential(home, type_key="sql", name="别人的库", fields={"username": "vault-user", "password": SECRET})
    skill = _skill(home, credential, keeper)
    before = _snapshot(skill)
    payload = {
        "host": "db.example.com",
        "port": 3306,
        "credential_source": "vault",
        "credential_id": credential.credential_id,
        "credential_name": "CLIENT-CRED-NAME",
        "credential_actor": _actor(keeper, home),
    }

    response = _post("test_mysql_connection", payload, editor, other.id)

    _assert_rejected(
        response,
        credential.credential_id,
        SECRET,
        "vault-user",
        "keeper-configurer",
        "kept.example",
        "别人的库",
    )
    driver.assert_not_called()
    assert _snapshot(skill) == before


def test_mysql_manual_connection_passes_the_typed_password(mocker):
    _types()
    _allow_public_target(mocker)
    seen = _capture_mysql_normalize(mocker)
    driver = mocker.patch(f"{VIEW}.test_mysql_instance", return_value=True)
    group = _group("test-manual-home")
    tester = _user(group, username="manual-tester", domain="testers.example")
    keeper = _user(group, username="keeper-configurer", domain="kept.example")
    credential = _credential(group, type_key="sql", name="库内 MySQL", fields={"username": "vault-user", "password": SECRET})
    skill = _skill(group, credential, keeper)
    before = _snapshot(skill)
    payload = {
        "host": "db.example.com",
        "port": 3306,
        "user": "typed-user",
        "password": TYPED_PASSWORD,
        "ssl_ca": TYPED_CA,
        "credential_source": "manual",
        "credential_id": credential.credential_id,
        "credential_name": "库内 MySQL",
        "credential_actor": _actor(keeper, group),
    }

    response = _post("test_mysql_connection", payload, tester, group.id)

    body = _body(response)
    assert body["result"] is True
    _assert_hidden(body, SECRET, TYPED_PASSWORD, credential.credential_id, "keeper-configurer")
    opened = seen["opened"]
    assert opened["user"] == "typed-user"
    assert opened["password"] == TYPED_PASSWORD
    for key in SLOT_KEYS:
        assert key not in opened
    driven = driver.call_args.args[0]
    assert driven["user"] == "typed-user"
    assert driven["password"] == TYPED_PASSWORD
    assert driven["password"] != SECRET
    assert _snapshot(skill) == before


def test_mysql_private_host_does_not_resolve_a_credential(mocker):
    _types()
    spy = mocker.spy(vault_module, "resolve_credential")
    driver = mocker.patch(f"{VIEW}.test_mysql_instance", return_value=True)
    group = _group("test-private-home")
    tester = _user(group, username="private-tester", domain="testers.example")
    keeper = _user(group, username="keeper-configurer", domain="kept.example")
    credential = _credential(group, type_key="sql", name="库内 MySQL", fields={"username": "vault-user", "password": SECRET})
    skill = _skill(group, credential, keeper)
    before = _snapshot(skill)
    payload = {
        "host": "10.0.0.5",
        "port": 3306,
        "credential_source": "vault",
        "credential_id": credential.credential_id,
        "credential_actor": _actor(keeper, group),
    }

    response = _post("test_mysql_connection", payload, tester, group.id)

    body = _body(response)
    assert response.status_code == 400
    assert body["result"] is False
    assert body["code"] == "NETWORK_WHITELIST_REQUIRED"
    assert body["message"] != REJECTED
    _assert_hidden(body, SECRET, credential.credential_id, "vault-user", "keeper-configurer")
    spy.assert_not_called()
    driver.assert_not_called()
    assert _snapshot(skill) == before


def test_kubernetes_vault_private_server_does_not_connect(mocker):
    _types()
    driver = mocker.patch(f"{VIEW}.test_kubernetes_instance", return_value=True)
    group = _group("test-k8s-private-home")
    tester = _user(group, username="k8s-tester", domain="testers.example")
    keeper = _user(group, username="k8s-keeper", domain="kept.example")
    kubeconfig = "apiVersion: v1\nclusters:\n- name: VAULT-KUBECONFIG-9f3a\n  cluster:\n    server: https://10.0.0.5:6443\n"
    credential = _credential(group, type_key="kubeconfig", name="内网集群", fields={"kubeconfig": kubeconfig})
    skill = _skill(group, credential, keeper)
    before = _snapshot(skill)
    payload = {
        "credential_source": "vault",
        "credential_id": credential.credential_id,
        "credential_actor": _forged_actor(),
    }

    response = _post("test_kubernetes_connection", payload, tester, group.id)

    body = _body(response)
    assert response.status_code == 400
    assert body["code"] == "NETWORK_WHITELIST_REQUIRED"
    rendered = json.dumps(body, ensure_ascii=False)
    assert "VAULT-KUBECONFIG-9f3a" not in rendered
    assert credential.credential_id not in rendered
    driver.assert_not_called()
    assert _snapshot(skill) == before


def test_mysql_certificate_type_mismatch_rejects_the_test(mocker):
    _types()
    _allow_public_target(mocker)
    driver = mocker.patch(f"{VIEW}.test_mysql_instance", return_value=True)
    group = _group("test-cert-home")
    tester = _user(group, username="cert-tester", domain="testers.example")
    keeper = _user(group, username="keeper-configurer", domain="kept.example")
    account = _credential(group, type_key="sql", name="库内 MySQL", fields={"username": "vault-user", "password": SECRET})
    skill = _skill(group, account, keeper)
    before = _snapshot(skill)
    payload = {
        "host": "db.example.com",
        "port": 3306,
        "credential_source": "vault",
        "credential_id": account.credential_id,
        "credential_actor": _forged_actor(),
        "tls_credential_source": "vault",
        "tls_credential_id": account.credential_id,
        "tls_credential_actor": _actor(keeper, group),
    }

    response = _post("test_mysql_connection", payload, tester, group.id)

    _assert_rejected(response, account.credential_id, SECRET, "vault-user", "keeper-configurer")
    driver.assert_not_called()
    assert _snapshot(skill) == before


def test_mysql_account_type_mismatch_rejects_the_test(mocker):
    _types()
    _allow_public_target(mocker)
    driver = mocker.patch(f"{VIEW}.test_mysql_instance", return_value=True)
    group = _group("test-type-home")
    tester = _user(group, username="type-tester", domain="testers.example")
    credential = _credential(group, type_key="token", name="一段令牌", fields={"token": TOKEN})
    payload = {
        "host": "db.example.com",
        "port": 3306,
        "credential_source": "vault",
        "credential_id": credential.credential_id,
        "credential_actor": _forged_actor(),
    }

    response = _post("test_mysql_connection", payload, tester, group.id)

    _assert_rejected(response, credential.credential_id, TOKEN)
    driver.assert_not_called()


def test_redis_without_username_rejects_a_sql_credential(mocker):
    _types()
    _allow_public_target(mocker)
    driver = mocker.patch(f"{VIEW}.test_redis_instance", return_value=True)
    group = _group("test-redis-sql-home")
    tester = _user(group, username="redis-tester", domain="testers.example")
    credential = _credential(group, type_key="sql", name="Redis 账号", fields={"username": "vault-user", "password": SECRET})
    payload = {
        "url": "redis://cache.example.com:6379",
        "credential_source": "vault",
        "credential_id": credential.credential_id,
    }

    response = _post("test_redis_connection", payload, tester, group.id)

    _assert_rejected(response, credential.credential_id, SECRET, "vault-user")
    driver.assert_not_called()


def test_elasticsearch_api_key_mode_rejects_a_sql_credential(mocker):
    _types()
    _allow_public_target(mocker)
    driver = mocker.patch(f"{VIEW}.test_es_instance", return_value=True)
    group = _group("test-es-sql-home")
    tester = _user(group, username="es-tester", domain="testers.example")
    credential = _credential(group, type_key="sql", name="检索账号", fields={"username": "vault-user", "password": SECRET})
    payload = {
        "url": "https://es.example.com:9200",
        "api_key_mode": True,
        "credential_source": "vault",
        "credential_id": credential.credential_id,
    }

    response = _post("test_es_connection", payload, tester, group.id)

    _assert_rejected(response, credential.credential_id, SECRET, "vault-user")
    driver.assert_not_called()


@pytest.mark.parametrize("case", PROJECTIONS, ids=[item.id for item in PROJECTIONS])
def test_vault_connection_projects_fields_onto_the_driver(mocker, case):
    _types()
    _allow_public_target(mocker)
    driver = mocker.patch(case.driver, return_value=True)
    group = _group(f"test-project-{case.id}")
    tester = _user(group, username=f"tester-{case.id}", domain="testers.example")
    keeper = _user(group, username=f"keeper-{case.id}", domain="kept.example")
    credential = _credential(group, type_key=case.type_key, name=f"凭据-{case.id}", fields=case.fields)
    skill = _skill(group, credential, keeper)
    before = _snapshot(skill)
    payload = {
        **case.body,
        "credential_source": "vault",
        "credential_id": credential.credential_id,
        "credential_name": "CLIENT-CRED-NAME",
        "credential_actor": _forged_actor(),
    }
    hidden = [credential.credential_id, "forged-editor", "CLIENT-CRED-NAME", DECOY, *case.fields.values()]
    if case.tls_expected is not None:
        tls = _credential(group, type_key="tls_client", name=f"证书-{case.id}", fields=TLS_FIELDS)
        payload.update(
            {
                "tls_credential_source": "vault",
                "tls_credential_id": tls.credential_id,
                "tls_credential_name": "CLIENT-TLS-NAME",
                "tls_credential_actor": _actor(keeper, group),
            }
        )
        hidden.extend([tls.credential_id, keeper.username, *TLS_FIELDS.values()])

    response = _post(case.action, payload, tester, group.id)

    body = _body(response)
    assert response.status_code == 200
    assert body["result"] is True
    assert body["data"]["success"] is True
    _assert_hidden(body, *hidden)
    driven = driver.call_args.args[0]
    expected = dict(case.expected)
    if case.tls_expected is not None:
        expected.update(case.tls_expected)
    for key, value in expected.items():
        assert driven[key] == value
    assert "credential_id" not in driven
    assert driver.call_count == 1
    assert _snapshot(skill) == before
