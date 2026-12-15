import pytest

from apps.opspilot.services.tool_credential_slot import (
    ManualSlot,
    VaultSlot,
    account_type,
    certificate_type,
    picker_category,
    read_slot,
    remove_secret_keys,
    write_slot,
)

pytestmark = pytest.mark.unit


def _actor(**overrides):
    actor = {"username": "ada", "domain": "example.com", "team_id": 1}
    actor.update(overrides)
    return actor


def _vault(**overrides):
    config = {
        "credential_source": "vault",
        "credential_id": "cred-1",
        "credential_name": "prod",
        "credential_actor": _actor(),
    }
    config.update(overrides)
    return config


def _drop(config, *keys):
    for key in keys:
        del config[key]
    return config


def _sample_vault():
    return VaultSlot(
        credential_id="cred-1",
        credential_name="prod",
        username="ada",
        domain="example.com",
        team_id=1,
    )


def test_absent_source_is_manual_and_drops_credential_fields():
    config = {
        "host": "db.internal",
        "password": "secret",
        "credential_id": "cred-1",
        "credential_name": "prod",
        "credential_actor": _actor(),
    }

    assert read_slot(config) == ManualSlot()
    assert read_slot({"credential_source": None, "credential_id": "cred-1"}) == ManualSlot()
    assert config["credential_id"] == "cred-1"
    assert config["password"] == "secret"


def test_explicit_manual_drops_credential_fields_on_write():
    config = {
        "credential_source": "manual",
        "credential_id": "cred-1",
        "credential_name": "prod",
        "credential_actor": _actor(),
        "password": "secret",
        "host": "db.internal",
    }

    assert read_slot(config) == ManualSlot()
    write_slot(config, ManualSlot())

    assert config == {
        "credential_source": "manual",
        "password": "secret",
        "host": "db.internal",
    }


def test_manual_slot_cannot_store_a_credential():
    with pytest.raises(TypeError):
        ManualSlot(credential_id="cred-1")


def test_vault_round_trip_keeps_binding_and_drops_extra_actor_fields():
    config = _vault()
    config["credential_actor"]["include_children"] = True
    config["host"] = "db.internal"
    config["password"] = "secret"

    slot = read_slot(config)

    assert slot == _sample_vault()
    assert config["credential_actor"]["include_children"] is True
    written = {}
    write_slot(written, slot)
    assert written == {
        "credential_source": "vault",
        "credential_id": "cred-1",
        "credential_name": "prod",
        "credential_actor": {"username": "ada", "domain": "example.com", "team_id": 1},
    }
    assert config["password"] == "secret"


def test_missing_credential_name_is_stored_empty():
    slot = read_slot(_drop(_vault(), "credential_name"))
    assert slot.credential_name == ""

    written = {}
    write_slot(written, slot)
    assert written["credential_name"] == ""

    assert read_slot(_vault(credential_name=None)).credential_name == ""


def test_write_manual_removes_vault_fields_and_keeps_secrets():
    config = _vault(password="secret", host="db.internal")

    write_slot(config, ManualSlot())

    assert config == {
        "credential_source": "manual",
        "password": "secret",
        "host": "db.internal",
    }


def test_vault_write_replaces_the_previous_binding_and_keeps_unlisted_secrets():
    config = _vault(password="secret", user="root", port=3306)
    slot = VaultSlot(
        credential_id="cred-9",
        credential_name="next",
        username="bea",
        domain="other.test",
        team_id=8,
    )

    write_slot(config, slot)

    assert config["credential_source"] == "vault"
    assert config["credential_id"] == "cred-9"
    assert config["credential_name"] == "next"
    assert config["credential_actor"] == {"username": "bea", "domain": "other.test", "team_id": 8}
    assert config["password"] == "secret"
    assert config["user"] == "root"
    remove_secret_keys(config, slot, ["user", "password", "absent"])
    assert "user" not in config
    assert "password" not in config
    assert config["port"] == 3306
    assert config["credential_id"] == "cred-9"


def test_secret_keys_stay_when_the_slot_is_manual():
    config = _vault(password="secret", user="root")

    remove_secret_keys(config, ManualSlot(), ["password", "user"])

    assert config["password"] == "secret"
    assert config["user"] == "root"
    assert config["credential_id"] == "cred-1"


def test_secret_keys_must_be_a_collection():
    config = {"password": "secret", "p": "keep"}

    with pytest.raises(ValueError):
        remove_secret_keys(config, _sample_vault(), "password")

    assert config == {"password": "secret", "p": "keep"}


def test_account_and_certificate_slots_stay_independent():
    config = _vault(password="secret", ca="pem", cert="client")
    certificate = VaultSlot(
        credential_id="tls-1",
        credential_name="client",
        username="ada",
        domain="example.com",
        team_id=1,
    )

    write_slot(config, certificate, certificate=True)
    remove_secret_keys(config, certificate, ["ca", "cert", "key"])

    assert config["credential_id"] == "cred-1"
    assert config["credential_source"] == "vault"
    assert config["password"] == "secret"
    assert config["tls_credential_source"] == "vault"
    assert config["tls_credential_id"] == "tls-1"
    assert config["tls_credential_name"] == "client"
    assert config["tls_credential_actor"] == {"username": "ada", "domain": "example.com", "team_id": 1}
    assert "ca" not in config
    assert "cert" not in config

    write_slot(config, ManualSlot(), certificate=True)

    assert config["credential_id"] == "cred-1"
    assert config["password"] == "secret"
    assert config["tls_credential_source"] == "manual"
    assert "tls_credential_id" not in config
    assert "tls_credential_name" not in config
    assert "tls_credential_actor" not in config


def test_certificate_vault_reads_the_tls_prefix():
    config = {
        "credential_source": "vault",
        "credential_id": "acct",
        "credential_name": "db",
        "credential_actor": _actor(),
        "tls_credential_source": "vault",
        "tls_credential_id": "tls-1",
        "tls_credential_name": "client",
        "tls_credential_actor": _actor(),
    }

    assert read_slot(config, certificate=True) == VaultSlot(
        credential_id="tls-1",
        credential_name="client",
        username="ada",
        domain="example.com",
        team_id=1,
    )


def test_certificate_vault_does_not_accept_the_account_id():
    config = {
        "tls_credential_source": "vault",
        "credential_id": "acct",
        "tls_credential_actor": _actor(),
    }

    with pytest.raises(ValueError):
        read_slot(config, certificate=True)


@pytest.mark.parametrize(
    "config",
    [
        pytest.param(_drop(_vault(), "credential_id"), id="missing-id"),
        pytest.param(_vault(credential_id=""), id="blank-id"),
        pytest.param(_vault(credential_id="   "), id="whitespace-id"),
        pytest.param(_vault(credential_id=1), id="non-string-id"),
        pytest.param(_drop(_vault(), "credential_actor"), id="missing-actor"),
        pytest.param(_vault(credential_actor=["ada"]), id="actor-not-a-dict"),
        pytest.param(_vault(credential_actor=_drop(_actor(), "username")), id="missing-username"),
        pytest.param(_vault(credential_actor=_actor(username="")), id="blank-username"),
        pytest.param(_vault(credential_actor=_actor(username="   ")), id="whitespace-username"),
        pytest.param(_vault(credential_actor=_actor(username=1)), id="non-string-username"),
        pytest.param(_vault(credential_actor=_drop(_actor(), "domain")), id="missing-domain"),
        pytest.param(_vault(credential_actor=_actor(domain="")), id="blank-domain"),
        pytest.param(_vault(credential_actor=_actor(domain="   ")), id="whitespace-domain"),
        pytest.param(_vault(credential_actor=_drop(_actor(), "team_id")), id="missing-team"),
        pytest.param(_vault(credential_actor=_actor(team_id=0)), id="zero-team"),
        pytest.param(_vault(credential_actor=_actor(team_id=-1)), id="negative-team"),
        pytest.param(_vault(credential_actor=_actor(team_id=True)), id="bool-team"),
        pytest.param(_vault(credential_actor=_actor(team_id=False)), id="false-team"),
        pytest.param(_vault(credential_actor=_actor(team_id="1")), id="string-team"),
        pytest.param(_vault(credential_actor=_actor(team_id=1.0)), id="float-team"),
        pytest.param(_vault(credential_name=1), id="non-string-name"),
        pytest.param({"credential_source": "local", "credential_id": "cred-1"}, id="unknown-source"),
        pytest.param({"credential_source": ""}, id="blank-source"),
        pytest.param({"credential_source": "  "}, id="whitespace-source"),
    ],
)
def test_read_rejects_illegal_vault_slot(config):
    original = dict(config)
    with pytest.raises(ValueError):
        read_slot(config)
    assert config == original


@pytest.mark.parametrize(
    "kwargs",
    [
        {"credential_id": "", "credential_name": "prod", "username": "ada", "domain": "example.com", "team_id": 1},
        {"credential_id": "   ", "credential_name": "prod", "username": "ada", "domain": "example.com", "team_id": 1},
        {"credential_id": "cred-1", "credential_name": "prod", "username": "", "domain": "example.com", "team_id": 1},
        {"credential_id": "cred-1", "credential_name": "prod", "username": "   ", "domain": "example.com", "team_id": 1},
        {"credential_id": "cred-1", "credential_name": "prod", "username": "ada", "domain": "", "team_id": 1},
        {"credential_id": "cred-1", "credential_name": "prod", "username": "ada", "domain": "   ", "team_id": 1},
        {"credential_id": "cred-1", "credential_name": "prod", "username": "ada", "domain": "example.com", "team_id": 0},
        {"credential_id": "cred-1", "credential_name": "prod", "username": "ada", "domain": "example.com", "team_id": -2},
        {"credential_id": "cred-1", "credential_name": "prod", "username": "ada", "domain": "example.com", "team_id": True},
        {"credential_id": "cred-1", "credential_name": "prod", "username": "ada", "domain": "example.com", "team_id": "1"},
        {"credential_id": "cred-1", "credential_name": "prod", "username": "ada", "domain": "example.com", "team_id": 1.0},
        {"credential_id": "cred-1", "credential_name": None, "username": "ada", "domain": "example.com", "team_id": 1},
    ],
)
def test_vault_slot_rejects_illegal_values(kwargs):
    with pytest.raises(ValueError):
        VaultSlot(**kwargs)


def test_vault_slot_requires_its_fields():
    with pytest.raises(TypeError):
        VaultSlot(credential_id="cred-1", credential_name="prod", username="ada", domain="example.com")


def test_read_and_write_reject_the_wrong_container():
    with pytest.raises(ValueError):
        read_slot(["credential_source"])
    with pytest.raises(ValueError):
        write_slot([], ManualSlot())
    with pytest.raises(TypeError):
        remove_secret_keys({}, object(), ["password"])


@pytest.mark.parametrize(
    ("tool_name", "kwargs", "type_key", "category"),
    [
        ("mysql", {}, "sql", "database"),
        ("MySQL", {}, "sql", "database"),
        ("postgres", {}, "sql", "database"),
        ("oracle", {}, "sql", "database"),
        ("mssql", {}, "sql", "database"),
        ("jenkins", {}, "jenkins", "middleware"),
        ("activedirectory", {}, "sql", "database"),
        ("redis", {}, "token", "other"),
        (" Redis ", {}, "token", "other"),
        ("redis", {"username": None}, "token", "other"),
        ("redis", {"username": ""}, "token", "other"),
        ("redis", {"username": "   "}, "token", "other"),
        ("redis", {"username": "default"}, "sql", "database"),
        ("redis", {"username": "  default  "}, "sql", "database"),
        ("elasticsearch", {}, "sql", "database"),
        ("elasticsearch", {"api_key_mode": False}, "sql", "database"),
        ("elasticsearch", {"username": ""}, "sql", "database"),
        ("elasticsearch", {"api_key_mode": True}, "token", "other"),
        ("ElasticSearch", {"api_key_mode": True}, "token", "other"),
        ("ssh", {}, "ssh", "host"),
        ("kubernetes", {}, "kubeconfig", "middleware"),
        ("mysql", {"api_key_mode": True}, "sql", "database"),
        ("redis", {"username": "default", "api_key_mode": True}, "sql", "database"),
        ("mysql", {"username": ""}, "sql", "database"),
    ],
)
def test_account_type_and_picker_category(tool_name, kwargs, type_key, category):
    resolved = account_type(tool_name, **kwargs)
    assert resolved == type_key
    assert picker_category(resolved) == category


def test_custom_account_shapes():
    assert account_type(custom="secret") == "token"
    assert picker_category(account_type(custom="secret")) == "other"
    assert account_type(custom="user_password") == "sql"
    assert picker_category(account_type(custom="user_password")) == "database"
    assert account_type(custom="secret", username="ada") == "token"
    assert account_type(custom="user_password", username="") == "sql"

    with pytest.raises(ValueError):
        account_type("mysql", custom="secret")
    with pytest.raises(ValueError):
        account_type(custom="ssh")


@pytest.mark.parametrize("tool_name", ["github", "shell", "custom", ""])
def test_unknown_tool_has_no_account_type(tool_name):
    with pytest.raises(ValueError):
        account_type(tool_name)


def test_redis_username_must_be_text():
    with pytest.raises(ValueError):
        account_type("redis", username=1)


@pytest.mark.parametrize("tool_name", ["mysql", "redis", "elasticsearch", "MySQL"])
def test_certificate_slot_is_tls_client(tool_name):
    assert certificate_type(tool_name) == "tls_client"
    assert picker_category(certificate_type(tool_name)) == "other"


@pytest.mark.parametrize(
    "tool_name",
    ["postgres", "oracle", "mssql", "jenkins", "activedirectory", "ssh", "kubernetes", "github", "custom"],
)
def test_other_tools_have_no_certificate_slot(tool_name):
    assert certificate_type(tool_name) is None


def test_unknown_picker_category_is_rejected():
    with pytest.raises(ValueError):
        picker_category("cloud")
    with pytest.raises(ValueError):
        picker_category("SQL")
