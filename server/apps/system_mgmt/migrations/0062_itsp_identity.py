from django.db import migrations


def _rename(apps, schema_editor, sources, target, target_route, product_name, tab_title):
    alias = schema_editor.connection.alias if schema_editor else "default"
    App = apps.get_model("system_mgmt", "App")
    app = App.objects.using(alias).filter(name__in=sources, is_build_in=True).first()
    if app is None:
        return
    if App.objects.using(alias).filter(name=target).exclude(pk=app.pk).exists():
        raise RuntimeError(f"应用标识 {target} 已存在，无法安全迁移 {app.name}")

    source = app.name
    old_route = "/" + app.url.strip("/").split("/")[0]
    if old_route not in ("/itsm", "/itsd", "/itsp"):
        raise RuntimeError(f"服务台入口 {app.url} 无法安全迁移")
    app.name = target
    app.url = f"{target_route}/portal"
    if app.display_name in ("ITSM", "IT ServiceDesk", "IT SERVICE PORTAL"):
        app.display_name = "IT SERVICE PORTAL" if target == "itsp" else "ITSM"
    if app.description in ("app.itsm", "app.it_service_desk", "app.itsd", "app.itsp"):
        app.description = f"app.{target}"
    app.save(using=alias, update_fields=["name", "url", "display_name", "description"])

    Menu = apps.get_model("system_mgmt", "Menu")
    for menu in Menu.objects.using(alias).filter(app=source).iterator():
        menu.app = target
        if menu.url == old_route or menu.url.startswith(f"{old_route}/"):
            menu.url = target_route + menu.url[len(old_route) :]
        menu.save(using=alias, update_fields=["app", "url"])
    for model_name in ("Role", "CustomMenuGroup"):
        apps.get_model("system_mgmt", model_name).objects.using(alias).filter(app=source).update(app=target)

    Notification = apps.get_model("console_mgmt", "Notification")
    notices = Notification.objects.using(alias).filter(app_module=source)
    if source == "itsm":
        notices = notices.filter(target_url__startswith=f"{old_route}/")
    for notice in notices.iterator():
        notice.app_module = target
        if notice.target_url.startswith(f"{old_route}/"):
            notice.target_url = target_route + notice.target_url[len(old_route) :]
        notice.save(using=alias, update_fields=["app_module", "target_url"])

    Setting = apps.get_model("itsm", "ItsmSetting")
    for setting in Setting.objects.using(alias).filter(key="basic").iterator():
        if not isinstance(setting.value, dict):
            continue
        value = dict(setting.value)
        if value.get("product_name") in ("ITSM", "IT服务台"):
            value["product_name"] = product_name
        if value.get("tab_title") in ("ITSM", "IT ServiceDesk", "IT SERVICE PORTAL"):
            value["tab_title"] = tab_title
        if value != setting.value:
            Setting.objects.using(alias).filter(pk=setting.pk).update(value=value)

    from apps.core.utils.permission_cache import clear_all_permission_cache

    clear_all_permission_cache()


def rename_service_portal(apps, schema_editor):
    _rename(apps, schema_editor, ("itsm", "it_service_desk", "itsd"), "itsp", "/itsp", "IT服务台", "IT服务台")


def restore_service_portal(apps, schema_editor):
    _rename(apps, schema_editor, ("itsp",), "itsm", "/itsm", "ITSM", "ITSM")


class Migration(migrations.Migration):
    dependencies = [
        ("system_mgmt", "0061_group_is_builtin"),
        ("console_mgmt", "0006_sla_notices"),
        ("itsm", "0034_remove_chat_and_business_objects"),
    ]

    operations = [migrations.RunPython(rename_service_portal, restore_service_portal)]
