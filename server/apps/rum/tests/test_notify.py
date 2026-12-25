from unittest.mock import patch

import pytest

from apps.rum.services.notify import SystemMgmtNotifier


def test_notification_preserves_caller_and_propagates_rpc_error():
    error = RuntimeError("unavailable")
    with patch("apps.rpc.system_mgmt.SystemMgmt.send_msg_with_channel", side_effect=error) as send:
        with pytest.raises(RuntimeError) as caught:
            SystemMgmtNotifier().send("ch-1", "title", "body")

    assert caught.value is error
    send.assert_called_once_with("ch-1", "title", "body", [], internal_caller="lite-rum")
