import logging

import pytest

from apps.core.exceptions.base_app_exception import BaseAppException


def test_user_facing_message_and_data_are_kept_out_of_construction_log(caplog):
    message = "synthetic-exception-body"
    data = {"detail": "synthetic-exception-data"}
    error = BaseAppException(message, data)

    with pytest.raises(BaseAppException) as caught:
        raise error
    assert caught.value is error
    assert str(error) == message
    assert error.response_data() == {"result": False, "code": "0000000", "message": message, "data": data}
    assert error.response_data()["data"] is data

    record, = caplog.records
    assert record.levelno == logging.ERROR
    formatted = logging.Formatter().format(record)
    assert message not in formatted
    assert data["detail"] not in formatted
    assert record.msg == "app_exception error_type=%s error_code=%s"
    assert record.args == ("BaseAppException", "0000000")
    assert record.exc_info is None
    caplog.clear()
    assert str(BaseAppException(message, data, log=False)) == message
    assert not caplog.records
