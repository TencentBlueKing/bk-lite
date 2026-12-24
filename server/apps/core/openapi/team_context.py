"""已认证的 OpenAPI 组织身份。模块各自检查菜单和数据权限。"""

from dataclasses import dataclass
from typing import ClassVar


@dataclass(frozen=True)
class SecretTeamContext:
    user: object
    team_id: int
    org_ids: tuple = ()
    include_children: bool = False
    error_type: ClassVar[type[Exception]]
    code_prefix: ClassVar[str]

    def __post_init__(self):
        if not self.org_ids:
            object.__setattr__(self, "org_ids", (self.team_id,))

    @classmethod
    def error(cls, code: str, message: str, status_code: int) -> Exception:
        return cls.error_type(f"{cls.code_prefix}.{code}", message, status_code)

    @classmethod
    def from_gateway(cls, *, user_info, team_ids):
        from apps.base.models import User
        from apps.core.backends import APISecretAuthBackend
        from apps.system_mgmt.utils.group_utils import GroupUtils

        ordered = []
        for item in team_ids or []:
            try:
                value = int(item)
            except (TypeError, ValueError):
                continue
            if value not in ordered:
                ordered.append(value)
        if not ordered:
            raise cls.error("auth.invalid_team", "用户未关联活动团队", 400)
        active_ids = set(GroupUtils.active_queryset(id__in=ordered).values_list("id", flat=True))
        active_ordered = [item for item in ordered if item in active_ids]
        if not active_ordered:
            raise cls.error("auth.invalid_team", "用户未关联活动团队", 400)
        team_id = active_ordered[0]
        include_children = bool((user_info or {}).get("include_children"))

        username = (user_info or {}).get("user") or ""
        domain = (user_info or {}).get("domain") or ""
        try:
            user = User.objects.get(username=username, domain=domain)
        except User.DoesNotExist as exc:
            raise cls.error("auth.authentication_required", "需要认证", 401) from exc

        # 权限快照仍按 acting 组织计算。数据范围使用网关已经展开的组织列表。
        user._api_secret_team_scope = True
        user._api_secret_team = team_id
        APISecretAuthBackend()._populate_user_permissions(user, team_id)
        user.group_list = [{"id": org_id} for org_id in active_ordered]
        return cls(
            user=user,
            team_id=team_id,
            org_ids=tuple(active_ordered),
            include_children=include_children,
        )

    @classmethod
    def from_request(cls, request):
        if not getattr(request, "api_pass", False):
            raise cls.error("auth.api_secret_required", "必须使用 API Secret", 403)
        groups = getattr(request.user, "group_list", []) or []
        if len(groups) != 1:
            raise cls.error("auth.invalid_team", "API Secret 团队绑定无效", 403)
        raw_team = groups[0].get("id") if isinstance(groups[0], dict) else groups[0]
        try:
            team_id = int(raw_team)
        except (TypeError, ValueError):
            raise cls.error("auth.invalid_team", "API Secret 团队绑定无效", 403) from None
        return cls(user=request.user, team_id=team_id)
