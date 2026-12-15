from apps.system_mgmt.models import Menu, Role

PLATFORM_ADMIN_ROLE_NAMES = frozenset({"admin", "system-manager--admin"})
PLATFORM_AUDITOR_ROLE_NAMES = frozenset({"auditor", "system-manager--auditor"})
PLATFORM_IDENTITY_NORMAL = "normal"
PLATFORM_IDENTITY_SUPERUSER = "superuser"
PLATFORM_IDENTITY_AUDITOR = "auditor"


def is_platform_admin(role_names) -> bool:
    return bool(PLATFORM_ADMIN_ROLE_NAMES.intersection(role_names or []))


def is_platform_auditor(role_names) -> bool:
    return bool(PLATFORM_AUDITOR_ROLE_NAMES.intersection(role_names or []))


def ensure_platform_auditor_role() -> Role:
    role, _created = Role.objects.get_or_create(name="auditor", app="", defaults={"menu_list": [], "description": "超级审计员"})
    return role


def can_assign_platform_identities(user) -> bool:
    return bool(getattr(user, "is_superuser", False))


def platform_identity_kind(*, is_superuser: bool, is_auditor: bool) -> str:
    if is_superuser:
        return PLATFORM_IDENTITY_SUPERUSER
    if is_auditor:
        return PLATFORM_IDENTITY_AUDITOR
    return PLATFORM_IDENTITY_NORMAL


def identity_kind_from_role_ids(role_ids, admin_role_id, auditor_role_id) -> str:
    ids = set(role_ids or [])
    if admin_role_id in ids:
        return PLATFORM_IDENTITY_SUPERUSER
    if auditor_role_id in ids:
        return PLATFORM_IDENTITY_AUDITOR
    return PLATFORM_IDENTITY_NORMAL


def is_view_menu(name: str) -> bool:
    return bool(name) and name.rsplit("-", 1)[-1] == "View"


def view_permission_map() -> dict[str, list[str]]:
    perms: dict[str, list[str]] = {}
    for app, name in Menu.objects.values_list("app", "name"):
        if is_view_menu(name):
            perms.setdefault(app, []).append(name)
    return perms
