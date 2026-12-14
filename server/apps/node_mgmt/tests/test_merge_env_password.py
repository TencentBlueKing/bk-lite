"""编辑采集配置时，同一密码的另一份密文不能再加密一层。"""

from apps.core.utils.crypto.aes_crypto import AESCryptor
from apps.node_mgmt.nats.node import NatsService


def _merge(old_env, new_env):
    return NatsService._merge_and_encrypt_env_config(old_env, new_env)


def test_sibling_ciphertext_keeps_stored_password():
    aes = AESCryptor()
    password = "oracle-secret"
    stored = aes.encode(password)
    sibling = aes.encode(password)
    assert stored != sibling

    merged = _merge(
        {"PASSWORD": stored, "HOST": "172.16.3.82"},
        {"PASSWORD": sibling, "HOST": "172.16.3.83"},
    )

    assert merged["PASSWORD"] == stored
    assert aes.decode(merged["PASSWORD"]) == password
    assert merged["HOST"] == "172.16.3.83"


def test_unchanged_ciphertext_stays_byte_for_byte():
    aes = AESCryptor()
    stored = aes.encode("keep-me")

    merged = _merge({"PASSWORD": stored}, {"PASSWORD": stored})

    assert merged["PASSWORD"] == stored


def test_new_plaintext_is_encrypted_once():
    aes = AESCryptor()
    stored = aes.encode("old-secret")

    merged = _merge({"ENV_PASSWORD": stored}, {"ENV_PASSWORD": "new-secret"})

    assert merged["ENV_PASSWORD"] != stored
    assert merged["ENV_PASSWORD"] != "new-secret"
    assert aes.decode(merged["ENV_PASSWORD"]) == "new-secret"
    assert aes.try_decode(aes.decode(merged["ENV_PASSWORD"])) is None


def test_double_wrapped_password_unwraps_to_one_layer():
    aes = AESCryptor()
    password = "oracle-secret"
    inner = aes.encode(password)
    wrapped = aes.encode(inner)

    merged = _merge({"PASSWORD": wrapped}, {"PASSWORD": inner})

    assert aes.decode(merged["PASSWORD"]) == password
    assert aes.try_decode(aes.decode(merged["PASSWORD"])) is None


def test_resaving_double_wrapped_ciphertext_unwraps():
    aes = AESCryptor()
    password = "oracle-secret"
    wrapped = aes.encode(aes.encode(password))

    merged = _merge({"PASSWORD": wrapped}, {"PASSWORD": wrapped})

    assert aes.decode(merged["PASSWORD"]) == password
    assert aes.try_decode(aes.decode(merged["PASSWORD"])) is None


def test_empty_password_is_not_encrypted():
    merged = _merge({"PASSWORD": "cipher"}, {"PASSWORD": ""})

    assert merged["PASSWORD"] == ""
