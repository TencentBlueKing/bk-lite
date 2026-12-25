"""IM 渠道旧字段名的优先级和输入副作用契约。"""

import pytest

from apps.opspilot.services.skill_channel_dingtalk import normalize_dingtalk_channel_config
from apps.opspilot.services.skill_channel_feishu import normalize_feishu_channel_config
from apps.opspilot.services.skill_channel_wechat import normalize_wechat_channel_config
from apps.opspilot.services.skill_channel_wechat_official import normalize_wechat_official_channel_config


@pytest.mark.unit
@pytest.mark.parametrize("normalize", [normalize_wechat_channel_config, normalize_wechat_official_channel_config])
def test_wechat_alias_order_and_existing_value(normalize):
    original = {"encodingAESKey": "first", "aesKey": "second", "extra": 1}
    assert normalize(original) == {**original, "aes_key": "first"}
    assert normalize({**original, "aes_key": "current"})["aes_key"] == "current"
    assert original == {"encodingAESKey": "first", "aesKey": "second", "extra": 1}


@pytest.mark.unit
def test_dingtalk_aliases_keep_existing_values():
    original = {"appKey": "legacy-id", "appSecret": "legacy-secret", "client_id": "current-id"}
    assert normalize_dingtalk_channel_config(original) == {**original, "client_secret": "legacy-secret"}
    assert "client_secret" not in original


@pytest.mark.unit
def test_feishu_aliases_keep_precedence_and_trim():
    original = {
        "appId": " legacy ",
        "appSecret": " secret ",
        "verificationToken": " token ",
        "encryptKey": " primary ",
        "encodingAESKey": " secondary ",
    }
    result = normalize_feishu_channel_config(original)
    assert result["app_id"] == "legacy"
    assert result["app_secret"] == "secret"
    assert result["verification_token"] == "token"
    assert result["encrypt_key"] == "primary"
    assert result["connectionMode"] == "webhook"
    assert original["appId"] == " legacy "
