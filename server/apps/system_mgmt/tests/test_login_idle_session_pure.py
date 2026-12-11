"""没有到期时间的凭证没有空闲截止时间。"""

from apps.system_mgmt.utils.login_session import idle_deadline


def test_token_without_expiry_has_no_idle_deadline():
    assert idle_deadline({"user_id": 1, "login_time": 1}) is None
