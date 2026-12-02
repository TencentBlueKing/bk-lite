from django.db import migrations

OLD_APP = "itsm"
NEW_APP = "it_service_desk"
APP_URL = "/itsm/portal"


def _rename(apps, schema_editor, source, target, product_name, tab_title):
    alias = schema_editor.connection.alias if schema_editor else "default"
    App = apps.get_model("system_mgmt", "App")
    app = App.objects.using(alias).filter(name=source, url=APP_URL, is_build_in=True).first()
    if app is None:
        return
    if App.objects.using(alias).filter(name=target).exists():
        raise RuntimeError(f"应用标识 {target} 已存在，无法安全迁移 {source}")

    app.name = target
    if app.display_name == ("ITSM" if target == NEW_APP else "IT ServiceDesk"):
        app.display_name = "IT ServiceDesk" if target == NEW_APP else "ITSM"
    if app.description == ("app.itsm" if target == NEW_APP else "app.it_service_desk"):
        app.description = "app.it_service_desk" if target == NEW_APP else "app.itsm"
    app.save(using=alias, update_fields=["name", "display_name", "description"])
    for model_name in ("Menu", "Role", "CustomMenuGroup"):
        apps.get_model("system_mgmt", model_name).objects.using(alias).filter(app=source).update(app=target)
    apps.get_model("console_mgmt", "Notification").objects.using(alias).filter(app_module=source, target_url__startswith="/itsm/").update(
        app_module=target
    )
    Setting = apps.get_model("itsm", "ItsmSetting")
    for setting in Setting.objects.using(alias).filter(key="basic").iterator():
        if not isinstance(setting.value, dict):
            continue
        value = dict(setting.value)
        if value.get("product_name") == product_name[0]:
            value["product_name"] = product_name[1]
        if value.get("tab_title") == tab_title[0]:
            value["tab_title"] = tab_title[1]
        if value != setting.value:
            Setting.objects.using(alias).filter(pk=setting.pk).update(value=value)

    from apps.core.utils.permission_cache import clear_all_permission_cache

    clear_all_permission_cache()


def rename_embedded_app(apps, schema_editor):
    _rename(apps, schema_editor, OLD_APP, NEW_APP, ("ITSM", "IT服务台"), ("ITSM", "IT ServiceDesk"))


def restore_embedded_app(apps, schema_editor):
    _rename(apps, schema_editor, NEW_APP, OLD_APP, ("IT服务台", "ITSM"), ("IT ServiceDesk", "ITSM"))


class Migration(migrations.Migration):
    dependencies = [
        ("system_mgmt", "0061_group_is_builtin"),
        ("console_mgmt", "0006_sla_notices"),
        ("itsm", "0034_remove_chat_and_business_objects"),
    ]

    operations = [migrations.RunPython(rename_embedded_app, restore_embedded_app)]
