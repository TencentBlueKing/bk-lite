from dataclasses import dataclass

from apps.cmdb.constants.constants import PERMISSION_MODEL
from apps.cmdb.utils.permission_util import CmdbRulesFormatUtil
from apps.core.openapi.team_context import SecretTeamContext
from apps.core.utils.permission_utils import get_permission_rules

from .errors import CMDBOpenAPIError


@dataclass(frozen=True)
class CMDBOpenAPIContext(SecretTeamContext):
    code_prefix = "cmdb"
    error_type = CMDBOpenAPIError

    @property
    def user_groups(self):
        return [{"id": org_id} for org_id in self.org_ids]

    def require_feature(self, permission: str):
        if getattr(self.user, "is_superuser", False):
            return
        if "cmdb--admin" in (getattr(self.user, "roles", None) or []):
            return
        user_permissions = getattr(self.user, "permission", {}) or {}
        if permission not in set(user_permissions.get("cmdb", set())):
            raise CMDBOpenAPIError("cmdb.permission.denied", "权限不足", 403)

    def permission_map(self, model_id: str, permission_type: str):
        if getattr(self.user, "is_superuser", False):
            return {org_id: {"permission_instances_map": {}, "inst_names": []} for org_id in self.org_ids}
        if permission_type == PERMISSION_MODEL:
            return CmdbRulesFormatUtil.format_user_context_permissions(
                self.user,
                self.team_id,
                self.include_children,
                model_id,
                permission_type,
            )
        key = f"{permission_type}.{model_id}" if model_id else permission_type
        rules = get_permission_rules(
            user=self.user,
            current_team=self.team_id,
            app_name="cmdb",
            permission_key=key,
            include_children=self.include_children,
        )
        return CmdbRulesFormatUtil.build_permission_rule_map(
            user_teams=list(self.org_ids),
            permission_rules=rules if isinstance(rules, dict) else {},
            fallback_team_id=self.team_id,
        )
