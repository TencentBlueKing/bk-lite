from dataclasses import dataclass

from apps.core.openapi.team_context import SecretTeamContext

from .errors import AlertsOpenAPIError


@dataclass(frozen=True)
class AlertsOpenAPIContext(SecretTeamContext):
    code_prefix = "alerts"
    error_type = AlertsOpenAPIError

    @property
    def username(self) -> str:
        return getattr(self.user, "username", "") or ""

    def require_feature(self, permission: str):
        if getattr(self.user, "is_superuser", False):
            return
        if "alarm--admin" in (getattr(self.user, "roles", None) or []):
            return
        user_permissions = getattr(self.user, "permission", {}) or {}
        alarm_perms = set(user_permissions.get("alarm", set()) or [])
        if permission not in alarm_perms:
            raise AlertsOpenAPIError("alerts.permission.denied", "权限不足", 403)
