# flake8: noqa
from apps.system_mgmt.services.platform_roles import is_platform_admin, is_platform_auditor

from .common import *  # noqa: F401,F403

_WORKBENCH_APP_NAMES = ("ops-console",)


@nats_client.register
def get_user_menus(client_id, roles, username, is_superuser, is_auditor=False):
    if not App.builtin_enabled(client_id) and not App.available().filter(name=client_id).exists():
        return {"result": True, "data": []}
    client = RoleManage()
    menus = []
    is_auditor = bool(is_auditor) and not bool(is_superuser)
    if is_auditor:
        menus = [name for name in Menu.objects.filter(app=client_id).values_list("name", flat=True) if name.rsplit("-", 1)[-1] == "View"]
    elif not is_superuser:
        menu_ids = []
        role_menus = Role.objects.filter(app=client_id, id__in=roles).values_list("menu_list", flat=True)
        for i in role_menus:
            menu_ids.extend(i)
        menus = list(Menu.objects.filter(app=client_id, id__in=list(set(menu_ids))).values_list("name", flat=True))
    user_menus = client.get_all_menus(
        client_id,
        user_menus=menus,
        username=username,
        is_superuser=bool(is_superuser) and not is_auditor,
    )
    from apps.core.utils.license_capacity import filter_menu_tree

    user_menus = filter_menu_tree(client_id, user_menus)
    return {"result": True, "data": user_menus}


@nats_client.register
def get_client(client_id="", username="", domain="domain.com"):
    app_list = App.available()

    if client_id:
        app_list = app_list.filter(name__in=client_id.split(";"))

    if username:
        user = User.objects.filter(username=username, domain=domain).first()
        if not user:
            return {"result": False, "message": "User not found"}
        # 获取用户所有角色（个人角色 + 组角色）
        all_role_ids = get_user_all_roles(user)
        role_list = Role.objects.filter(id__in=all_role_ids)
        role_names = [f"{role.app}--{role.name}" if role.app else role.name for role in role_list]
        unrestricted = is_platform_admin(role_names) or is_platform_auditor(role_names)
        if not unrestricted:
            app_name_list = list(Role.objects.filter(id__in=all_role_ids).values_list("app", flat=True).distinct())
            if "" not in app_name_list:
                visible_names = set(app_name_list)
                visible_names.update(_WORKBENCH_APP_NAMES)
                app_list = app_list.filter(name__in=visible_names)
    return_data = list(app_list.order_by("id").values())
    return {"result": True, "data": return_data}


@nats_client.register
def get_client_detail(client_id):
    app_obj = App.available().filter(name=client_id).first()
    if not app_obj:
        return {"result": False, "message": "Client not found"}
    return {
        "result": True,
        "data": {
            "id": app_obj.id,
            "name": app_obj.name,
            "display_name": app_obj.display_name,
            "description": app_obj.description,
            "description_cn": app_obj.description_cn,
        },
    }
