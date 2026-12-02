import importlib

import pytest
from django.apps import apps

from apps.console_mgmt.models import Notification
from apps.system_mgmt.models import App, CustomMenuGroup, Menu, Role


@pytest.mark.django_db
def test_itsd_identity_migration_preserves_existing_grants_and_external_itsm():
    service_desk = App.objects.create(name="it_service_desk", display_name="IT ServiceDesk", url="/itsd/portal", is_build_in=True)
    menu = Menu.objects.create(app="it_service_desk", name="ticket-View", url="/itsd/tickets")
    role = Role.objects.create(app="it_service_desk", name="handler", menu_list=[menu.id])
    group = CustomMenuGroup.objects.create(app="it_service_desk", display_name="默认菜单", menus=[{"menu_id": menu.id}])
    notice = Notification.objects.create(app_module="it_service_desk", content="待办", target_url="/itsd/tickets/1")
    external = App.objects.create(name="itsm", url="https://itsm.example.com", is_build_in=False)

    migration = importlib.import_module("apps.system_mgmt.migrations.0064_itsd_identity")
    migration.rename_service_desk_identity(apps, None)

    for item in (service_desk, menu, role, group, notice, external):
        item.refresh_from_db()
    assert service_desk.name == menu.app == role.app == group.app == notice.app_module == "itsd"
    assert service_desk.url == "/itsd/portal"
    assert role.menu_list == [menu.id]
    assert group.menus == [{"menu_id": menu.id}]
    assert external.name == "itsm"

    migration.restore_service_desk_identity(apps, None)
    service_desk.refresh_from_db()
    role.refresh_from_db()
    assert service_desk.name == role.app == "it_service_desk"
    assert role.menu_list == [menu.id]
