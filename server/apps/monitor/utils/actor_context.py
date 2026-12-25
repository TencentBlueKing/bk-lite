from apps.core.utils.current_team_scope import resolve_current_team_data_scope
from apps.core.utils.module_scope import client_id_from_request
from apps.core.utils.user_group import normalize_user_group_ids


def build_actor_context(request):
    scope = resolve_current_team_data_scope(request)

    return {
        "username": scope.username,
        "domain": scope.domain,
        "current_team": scope.current_team,
        "app": client_id_from_request(request),
        "include_children": scope.include_children,
        "is_superuser": scope.is_superuser,
        "group_list": normalize_user_group_ids(getattr(request.user, "group_list", [])),
        "data_scope": scope,
        "request": request,
    }
