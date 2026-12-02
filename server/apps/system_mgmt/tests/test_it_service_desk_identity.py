import importlib
from types import SimpleNamespace

import pytest
from django.apps import apps

from apps.console_mgmt.models import Notification
from apps.core.decorators.api_permission import HasPermission
from apps.itsm.models import ItsmSetting
from apps.system_mgmt.models import App, CustomMenuGroup, Menu, Role


def test_service_desk_django_module_uses_renamed_app_permissions():
    request = SimpleNamespace(user=SimpleNamespace(permission={"it_service_desk": {"ticket-View"}}))
    assert HasPermission()._get_user_permissions(request, "itsm") == {"ticket-View"}


@pytest.mark.django_db
def test_embedded_service_desk_identity_migration_keeps_existing_grants_and_settings():
    legacy = App.objects.create(name="itsm", display_name="ITSM", url="/itsm/portal", is_build_in=True)
    menu = Menu.objects.create(app="itsm", name="ticket-View", display_name="工单查看", url="/itsm/tickets")
    role = Role.objects.create(app="itsm", name="handler", menu_list=[menu.id])
    group = CustomMenuGroup.objects.create(app="itsm", display_name="自定义菜单", menus=[{"menu_id": menu.id}])
    setting = ItsmSetting.objects.create(domain="domain.com", key="basic", value={"product_name": "ITSM", "tab_title": "自定义标题"})
    notice = Notification.objects.create(app_module="itsm", source="itsm", content="待办", target_url="/itsm/tickets/1")
    external_notice = Notification.objects.create(app_module="itsm", source="external", content="外部", target_url="/external/tickets/1")

    migrate = importlib.import_module("apps.system_mgmt.migrations.0062_it_service_desk_identity").rename_embedded_app
    migrate(apps, None)

    legacy.refresh_from_db()
    menu.refresh_from_db()
    role.refresh_from_db()
    group.refresh_from_db()
    setting.refresh_from_db()
    notice.refresh_from_db()
    external_notice.refresh_from_db()
    assert legacy.name == menu.app == role.app == group.app == notice.app_module == "it_service_desk"
    assert role.menu_list == [menu.id]
    assert group.menus == [{"menu_id": menu.id}]
    assert setting.value == {"product_name": "IT服务台", "tab_title": "自定义标题"}
    assert external_notice.app_module == "itsm"

    restore = importlib.import_module("apps.system_mgmt.migrations.0062_it_service_desk_identity").restore_embedded_app
    restore(apps, None)
    legacy.refresh_from_db()
    role.refresh_from_db()
    setting.refresh_from_db()
    assert legacy.name == role.app == "itsm"
    assert role.menu_list == [menu.id]
    assert setting.value["product_name"] == "ITSM"


@pytest.mark.django_db
def test_external_itsm_app_is_not_renamed():
    external = App.objects.create(name="itsm", display_name="ITSM", url="https://itsm.example.com", is_build_in=False)
    menu = Menu.objects.create(app="itsm", name="ticket-View", display_name="外部工单", url="https://itsm.example.com/tickets")

    migrate = importlib.import_module("apps.system_mgmt.migrations.0062_it_service_desk_identity").rename_embedded_app
    migrate(apps, None)

    external.refresh_from_db()
    menu.refresh_from_db()
    assert external.name == menu.app == "itsm"
