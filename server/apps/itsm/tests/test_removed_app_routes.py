import pytest
from django.urls import Resolver404, resolve


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/itsm/api/chats/1/messages/",
        "/api/v1/itsm/api/biz_objects/1/records/",
    ],
)
def test_removed_app_endpoints_are_not_routed(path):
    with pytest.raises(Resolver404):
        resolve(path)
