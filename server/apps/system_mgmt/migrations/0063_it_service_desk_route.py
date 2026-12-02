from django.db import migrations


def _move_route(apps, schema_editor, source, target):
    alias = schema_editor.connection.alias if schema_editor else "default"
    App = apps.get_model("system_mgmt", "App")
    Menu = apps.get_model("system_mgmt", "Menu")
    app = App.objects.using(alias).filter(name="it_service_desk", url=f"{source}/portal", is_build_in=True).first()
    if app is None:
        return
    app.url = f"{target}/portal"
    app.save(using=alias, update_fields=["url"])
    for menu in Menu.objects.using(alias).filter(app="it_service_desk", url__startswith=f"{source}/").iterator():
        menu.url = target + menu.url[len(source) :]
        menu.save(using=alias, update_fields=["url"])

    from apps.core.utils.permission_cache import clear_all_permission_cache

    clear_all_permission_cache()


def move_service_desk_route(apps, schema_editor):
    _move_route(apps, schema_editor, "/itsm", "/itsd")


def restore_service_desk_route(apps, schema_editor):
    _move_route(apps, schema_editor, "/itsd", "/itsm")


class Migration(migrations.Migration):
    dependencies = [("system_mgmt", "0062_it_service_desk_identity")]

    operations = [migrations.RunPython(move_service_desk_route, restore_service_desk_route)]
