import importlib

import pytest
from django.apps import apps

from apps.system_mgmt.models import App, Menu


@pytest.mark.django_db
def test_service_desk_route_migration_updates_only_embedded_links():
    service_desk = App.objects.create(name="it_service_desk", url="/itsm/portal", is_build_in=True)
    menu = Menu.objects.create(app="it_service_desk", name="ticket-View", url="/itsm/tickets")
    external = App.objects.create(name="itsm", url="https://itsm.example.com", is_build_in=False)
    external_menu = Menu.objects.create(app="itsm", name="ticket-View", url="https://itsm.example.com/tickets")

    migration = importlib.import_module("apps.system_mgmt.migrations.0063_it_service_desk_route")
    migration.move_service_desk_route(apps, None)

    for item in (service_desk, menu, external, external_menu):
        item.refresh_from_db()
    assert service_desk.url == "/itsd/portal"
    assert menu.url == "/itsd/tickets"
    assert external.url == "https://itsm.example.com"
    assert external_menu.url == "https://itsm.example.com/tickets"

    migration.restore_service_desk_route(apps, None)
    service_desk.refresh_from_db()
    menu.refresh_from_db()
    assert service_desk.url == "/itsm/portal"
    assert menu.url == "/itsm/tickets"
