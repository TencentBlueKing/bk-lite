"""控制台用户偏好。

允许的偏好标识写在这里。调用方不能自行增加类型，内容按类型校验。
"""

from apps.console_mgmt.models import UserPreference
from apps.system_mgmt.models import Group

ACTIVE_GROUP = "active_group"
CONSOLE_LAYOUT = "console_layout"
CONSOLE_LAYOUTS = ("classic", "app-top")


class PreferenceRejected(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def account_of(user):
    username = getattr(user, "username", "") or ""
    domain = getattr(user, "domain", None) or "domain.com"
    return username, domain


def _iter_group_ids(nodes):
    for node in nodes or []:
        if isinstance(node, dict):
            raw = node.get("id")
            if raw is not None and raw != "":
                try:
                    yield int(raw)
                except (TypeError, ValueError):
                    pass
            yield from _iter_group_ids(node.get("subGroups"))
        else:
            try:
                yield int(node)
            except (TypeError, ValueError):
                continue


def selectable_group_ids(user):
    ids = set(_iter_group_ids(getattr(user, "group_list", None)))
    if not (getattr(user, "is_superuser", False) or getattr(user, "is_auditor", False)):
        ids.update(_iter_group_ids(getattr(user, "module_group_tree", None)))
    return ids


def save_active_group(user, raw_group_id):
    username, domain = account_of(user)
    if not username:
        raise PreferenceRejected("unauthenticated")
    try:
        group_id = int(raw_group_id)
    except (TypeError, ValueError):
        raise PreferenceRejected("invalid_group")
    if group_id not in selectable_group_ids(user):
        raise PreferenceRejected("group_not_selectable")
    if not Group.objects.filter(id=group_id, is_delete=False).exists():
        raise PreferenceRejected("group_not_selectable")
    UserPreference.objects.update_or_create(
        username=username,
        domain=domain,
        key=ACTIVE_GROUP,
        defaults={"content": {"group_id": str(group_id)}},
    )


def read_active_group_id(username, domain):
    """返回仍存在的组织 id。组织记录已经不在时删掉这一行。归档组织保留并返回。"""
    row = UserPreference.objects.filter(
        username=username,
        domain=domain or "domain.com",
        key=ACTIVE_GROUP,
    ).first()
    if row is None:
        return None
    raw = (row.content or {}).get("group_id")
    try:
        group_id = int(raw)
    except (TypeError, ValueError):
        row.delete()
        return None
    if not Group.objects.filter(id=group_id).exists():
        row.delete()
        return None
    return str(group_id)


def save_console_layout(user, raw_layout):
    username, domain = account_of(user)
    if not username:
        raise PreferenceRejected("unauthenticated")
    if raw_layout not in CONSOLE_LAYOUTS:
        raise PreferenceRejected("invalid_layout")
    UserPreference.objects.update_or_create(
        username=username,
        domain=domain,
        key=CONSOLE_LAYOUT,
        defaults={"content": {"layout": raw_layout}},
    )


def read_console_layout(username, domain):
    row = UserPreference.objects.filter(
        username=username,
        domain=domain or "domain.com",
        key=CONSOLE_LAYOUT,
    ).first()
    if row is None:
        return None
    layout = (row.content or {}).get("layout")
    if layout not in CONSOLE_LAYOUTS:
        return None
    return layout


def delete_preferences_for_accounts(accounts):
    """删除这些账号的全部偏好行。accounts 是 (username, domain) 列表。"""
    if not accounts:
        return
    from django.db.models import Q

    query = Q()
    for username, domain in accounts:
        query |= Q(username=username, domain=domain or "domain.com")
    UserPreference.objects.filter(query).delete()


def preference_visible(request):
    """API Key 不读取偏好。没有 token 的控制台会话要读。"""
    from apps.core.services.legacy_third_login_service import extract_bearer_token
    from apps.system_mgmt.utils.login_session import TOKEN_USE_EXTERNAL, decode_claims

    if getattr(request, "api_pass", False):
        return False
    token = extract_bearer_token(request)
    if not token:
        return True
    try:
        claims = decode_claims(token)
    except Exception:
        return True
    return claims.get("token_use") != TOKEN_USE_EXTERNAL
