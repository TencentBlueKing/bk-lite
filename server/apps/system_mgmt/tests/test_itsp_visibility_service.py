import json
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.core.management import CommandError, call_command

from apps.console_mgmt.models import UserAppSet
from apps.console_mgmt.viewsets.user_app_set import UserAppSetViewSet
from apps.system_mgmt.models import App, Menu, Role
from apps.system_mgmt.nats.clients import get_client, get_client_detail, get_user_menus

pytestmark = pytest.mark.django_db


@pytest.fixture
def portal_menu(monkeypatch):
    from apps.system_mgmt.management.commands import init_realm_resource

    menu_dir = "support-files/system_mgmt/menus"
    monkeypatch.setattr(init_realm_resource, "os", SimpleNamespace(walk=lambda _: [(menu_dir, [], ["itsm.json"])], path=init_realm_resource.os.path))


def test_disable_keeps_grants_and_external_app_without_exposing_portal(portal_menu):
    App.objects.create(name="itsm", url="/itsm/?third_login_code=bklite", is_build_in=False)
    snapshot = [{"name": "itsm", "is_build_in": False}, {"name": "itsp", "is_build_in": True}]
    saved = UserAppSet.objects.create(username="pilot", domain="domain.com", app_config_list=snapshot)
    request = SimpleNamespace(user=SimpleNamespace(username="pilot"))

    def visible():
        response = UserAppSetViewSet().current_user_apps(request)
        return [row["name"] for row in json.loads(response.content)["data"]]

    enabled = [config.name for config in apps.get_app_configs() if config.name != "apps.itsm"]
    apps.set_available_apps(enabled)
    try:
        call_command("init_realm_resource")
        assert not App.objects.filter(name="itsp").exists()
        assert not Menu.objects.filter(app="itsp").exists()
    finally:
        apps.unset_available_apps()
    call_command("init_realm_resource")
    menu = Menu.objects.get(app="itsp", name="ticket-View")
    role = Role.objects.create(app="itsp", name="pilot", menu_list=[menu.pk])
    assert visible() == ["itsm", "itsp"]
    apps.set_available_apps(enabled)
    try:
        call_command("init_realm_resource")
        assert [row["name"] for row in get_client("itsm;itsp")["data"]] == ["itsm"]
        assert not get_client_detail("itsp")["result"]
        assert get_user_menus("itsp", [], "pilot", True)["data"] == []
        assert visible() == ["itsm"]
    finally:
        apps.unset_available_apps()
    saved.refresh_from_db()
    role.refresh_from_db()
    assert saved.app_config_list == snapshot
    assert role.menu_list == [menu.pk]
    assert get_client_detail("itsp")["result"]
    assert visible() == ["itsm", "itsp"]


def test_init_never_takes_over_external_itsp(portal_menu):
    external = App.objects.create(name="itsp", url="https://example.org/", is_build_in=False)
    with pytest.raises(CommandError, match="itsp"):
        call_command("init_realm_resource")
    external.refresh_from_db()
    assert not external.is_build_in
    assert external.url == "https://example.org/"
