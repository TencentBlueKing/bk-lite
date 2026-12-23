from django.db import migrations


def rename_service_portal(apps, schema_editor):
    alias = schema_editor.connection.alias if schema_editor else "default"
    App = apps.get_model("system_mgmt", "App")
    app = (
        App.objects.using(alias)
        .filter(name__in=("itsm", "it_service_desk", "itsd"), is_build_in=True, url__in=("/itsm/portal", "/itsd/portal"))
        .first()
    )
    if app is None:
        return
    if App.objects.using(alias).filter(name="itsp").exists():
        raise RuntimeError(f"应用标识 itsp 已存在，无法安全迁移 {app.name}")

    source = app.name
    old_route = app.url.removesuffix("/portal")
    app.name = "itsp"
    app.url = "/itsp/portal"
    if app.display_name in ("ITSM", "IT ServiceDesk", "IT SERVICE PORTAL"):
        app.display_name = "IT SERVICE PORTAL"
    if app.description in ("app.itsm", "app.it_service_desk", "app.itsd", "app.itsp"):
        app.description = "app.itsp"
    app.save(using=alias, update_fields=["name", "url", "display_name", "description"])

    Menu = apps.get_model("system_mgmt", "Menu")
    for menu in Menu.objects.using(alias).filter(app=source).iterator():
        menu.app = app.name
        if menu.url == old_route or menu.url.startswith(f"{old_route}/"):
            menu.url = "/itsp" + menu.url[len(old_route) :]
        menu.save(using=alias, update_fields=["app", "url"])
    for model_name in ("Role", "CustomMenuGroup"):
        apps.get_model("system_mgmt", model_name).objects.using(alias).filter(app=source).update(app=app.name)

    Notification = apps.get_model("console_mgmt", "Notification")
    notices = Notification.objects.using(alias).filter(app_module=source)
    if source == "itsm":
        notices = notices.filter(target_url__startswith=f"{old_route}/")
    for notice in notices.iterator():
        notice.app_module = app.name
        if notice.target_url.startswith(f"{old_route}/"):
            notice.target_url = "/itsp" + notice.target_url[len(old_route) :]
        notice.save(using=alias, update_fields=["app_module", "target_url"])

    Setting = apps.get_model("itsm", "ItsmSetting")
    for setting in Setting.objects.using(alias).filter(key="basic").iterator():
        if not isinstance(setting.value, dict):
            continue
        value = dict(setting.value)
        if value.get("product_name") in ("ITSM", "IT服务台"):
            value["product_name"] = "IT服务台"
        if value.get("tab_title") in ("ITSM", "IT ServiceDesk", "IT SERVICE PORTAL"):
            value["tab_title"] = "IT服务台"
        if value != setting.value:
            Setting.objects.using(alias).filter(pk=setting.pk).update(value=value)

    from apps.core.utils.permission_cache import clear_all_permission_cache

    clear_all_permission_cache()


class Migration(migrations.Migration):
    dependencies = [
        ("itsm", "0035_ticket_itsm_ticket_search_cover_idx"),
        ("system_mgmt", "0062_itsp_identity"),
    ]

    # 已执行旧 0062 的试点本来就使用 itsp，回退本迁移不能将其改回旧版外部应用的标识。
    operations = [migrations.RunPython(rename_service_portal, migrations.RunPython.noop)]
