from django.db import migrations


def _rename(apps, schema_editor, source, target):
    alias = schema_editor.connection.alias if schema_editor else "default"
    App = apps.get_model("system_mgmt", "App")
    app = App.objects.using(alias).filter(name=source, url="/itsd/portal", is_build_in=True).first()
    if app is None:
        return
    if App.objects.using(alias).filter(name=target).exists():
        raise RuntimeError(f"应用标识 {target} 已存在，无法安全迁移 {source}")

    app.name = target
    if app.description == f"app.{source}":
        app.description = f"app.{target}"
    app.save(using=alias, update_fields=["name", "description"])
    for model_name in ("Menu", "Role", "CustomMenuGroup"):
        apps.get_model("system_mgmt", model_name).objects.using(alias).filter(app=source).update(app=target)
    apps.get_model("console_mgmt", "Notification").objects.using(alias).filter(app_module=source).update(app_module=target)

    from apps.core.utils.permission_cache import clear_all_permission_cache

    clear_all_permission_cache()


def rename_service_desk_identity(apps, schema_editor):
    _rename(apps, schema_editor, "it_service_desk", "itsd")


def restore_service_desk_identity(apps, schema_editor):
    _rename(apps, schema_editor, "itsd", "it_service_desk")


class Migration(migrations.Migration):
    dependencies = [("system_mgmt", "0063_it_service_desk_route")]

    operations = [migrations.RunPython(rename_service_desk_identity, restore_service_desk_identity)]
