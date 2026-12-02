import importlib

import pytest
from django.apps import apps

from apps.console_mgmt.models import Notification
from apps.itsm.models import ItsmSetting
from apps.system_mgmt.models import App, CustomMenuGroup, Menu, Role


@pytest.mark.django_db
@pytest.mark.parametrize("source,route", [("itsm", "/itsm"), ("it_service_desk", "/itsd"), ("itsd", "/itsd")])
def test_itsp_migration_preserves_existing_grants_and_changes_links(source, route):
    app = App.objects.create(name=source, display_name="ITSM", url=f"{route}/portal", is_build_in=True)
    menu = Menu.objects.create(app=source, name="ticket-View", url=f"{route}/tickets")
    role = Role.objects.create(app=source, name="handler", menu_list=[menu.id])
    group = CustomMenuGroup.objects.create(app=source, display_name="默认菜单", menus=[{"menu_id": menu.id}])
    notice = Notification.objects.create(app_module=source, content="待办", target_url=f"{route}/tickets/1")
    setting = ItsmSetting.objects.create(domain="domain.com", key="basic", value={"product_name": "ITSM", "tab_title": "ITSM"})

    migration = importlib.import_module("apps.system_mgmt.migrations.0062_itsp_identity")
    migration.rename_service_portal(apps, None)

    for item in (app, menu, role, group, notice, setting):
        item.refresh_from_db()
    assert app.name == menu.app == role.app == group.app == notice.app_module == "itsp"
    assert app.url == "/itsp/portal"
    assert app.display_name == "IT SERVICE PORTAL"
    assert menu.url == "/itsp/tickets"
    assert notice.target_url == "/itsp/tickets/1"
    assert role.menu_list == [menu.id]
    assert group.menus == [{"menu_id": menu.id}]
    assert setting.value == {"product_name": "IT服务台", "tab_title": "IT服务台"}

    migration.restore_service_portal(apps, None)
    app.refresh_from_db()
    menu.refresh_from_db()
    role.refresh_from_db()
    assert app.name == menu.app == role.app == "itsm"
    assert app.url == "/itsm/portal"
    assert role.menu_list == [menu.id]


@pytest.mark.django_db
def test_itsp_migration_does_not_change_external_itsm_app():
    external = App.objects.create(name="itsm", url="https://itsm.example.com", is_build_in=False)
    notice = Notification.objects.create(app_module="itsm", source="external", content="外部", target_url="/external/tickets/1")

    migration = importlib.import_module("apps.system_mgmt.migrations.0062_itsp_identity")
    migration.rename_service_portal(apps, None)

    external.refresh_from_db()
    notice.refresh_from_db()
    assert external.name == notice.app_module == "itsm"
