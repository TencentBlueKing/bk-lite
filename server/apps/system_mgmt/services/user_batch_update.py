"""用户批量追加组织、角色和实例规则。不走单用户覆盖保存。"""

from django.core.cache import cache
from django.db import transaction
from django.http import JsonResponse

from apps.core.logger import system_mgmt_logger as logger
from apps.core.utils.module_scope import ModuleRoleGrantError, ModuleRoleIdentityTransitionError, sanitize_submitted_roles
from apps.core.utils.permission_cache import clear_user_permission_cache
from apps.system_mgmt.models import Group, GroupDataRule, Role, User, UserRule
from apps.system_mgmt.services.platform_roles import ensure_platform_auditor_role
from apps.system_mgmt.utils.group_utils import GroupUtils
from apps.system_mgmt.utils.operation_log_utils import log_operation

REJECTED_FIELDS = {
    "is_superuser",
    "is_auditor",
    "username",
    "display_name",
    "lastName",
    "email",
    "phone",
    "locale",
    "timezone",
    "password",
    "disabled",
    "groups",
    "roles",
    "rules",
    "user_id",
}


def _json_error(message, status):
    return JsonResponse({"result": False, "message": message}, status=status)


def _as_bool(value, default=False):
    if value is None:
        return default, None
    if isinstance(value, bool):
        return value, None
    return None, "overwrite_conflicts"


def _normalize_id_list(raw_ids):
    if raw_ids is None:
        return [], []
    if not isinstance(raw_ids, list):
        return None, ["__not_list__"]
    normalized = []
    invalid = []
    seen = set()
    for raw_id in raw_ids:
        try:
            item_id = int(raw_id)
        except (TypeError, ValueError):
            invalid.append(raw_id)
            continue
        if item_id in seen:
            continue
        seen.add(item_id)
        normalized.append(item_id)
    return normalized, invalid


def _ordered_unique(values):
    result = []
    seen = set()
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def _existing_group_ids(user):
    result = []
    seen = set()
    for item in user.group_list or []:
        raw = item.get("id") if isinstance(item, dict) else item
        try:
            group_id = int(raw)
        except (TypeError, ValueError):
            continue
        if group_id in seen:
            continue
        seen.add(group_id)
        result.append(group_id)
    return result


def _existing_role_ids(user):
    role_ids = []
    for raw_id in user.role_list or []:
        try:
            role_ids.append(int(raw_id))
        except (TypeError, ValueError):
            continue
    return _ordered_unique(role_ids)


def _user_rules_by_org_app(user):
    mapping = {}
    rules = UserRule.objects.filter(username=user.username, domain=user.domain).select_related("group_rule")
    for user_rule in rules:
        group_rule = user_rule.group_rule
        mapping.setdefault((group_rule.group_id, group_rule.app), []).append(group_rule)
    return mapping


def _failed_item(user_id, reason, username=""):
    return {"id": user_id, "username": username, "reason": reason}


def _parse_request(request, loader):
    payload = request.data if isinstance(request.data, dict) else {}
    rejected = sorted(field for field in REJECTED_FIELDS if field in payload)
    if rejected:
        return None, _json_error(loader.get("error.batch_update_identity_fields_forbidden"), 400)

    user_ids = payload.get("user_ids")
    if not isinstance(user_ids, list) or not user_ids:
        return None, _json_error(loader.get("error.user_ids_list_required"), 400)

    from apps.system_mgmt.viewset.user_viewset import UserViewSet

    normalized_user_ids, invalid_user_ids = UserViewSet._normalize_user_ids(user_ids)
    if invalid_user_ids:
        return None, _json_error(loader.get("error.invalid_user_ids").format(ids=invalid_user_ids), 400)

    group_ids, invalid_group_ids = _normalize_id_list(payload.get("group_ids"))
    if group_ids is None or invalid_group_ids:
        return None, _json_error(loader.get("error.invalid_group_ids").format(ids=invalid_group_ids or payload.get("group_ids")), 400)

    role_ids, invalid_role_ids = _normalize_id_list(payload.get("role_ids"))
    if role_ids is None or invalid_role_ids:
        return None, _json_error(loader.get("error.invalid_role_ids").format(ids=invalid_role_ids or payload.get("role_ids")), 400)

    rule_ids, invalid_rule_ids = _normalize_id_list(payload.get("rule_ids"))
    if rule_ids is None or invalid_rule_ids:
        return None, _json_error(loader.get("error.batch_update_invalid_rule_ids").format(ids=invalid_rule_ids or payload.get("rule_ids")), 400)

    overwrite_conflicts, overwrite_error = _as_bool(payload.get("overwrite_conflicts"), False)
    if overwrite_error:
        return None, _json_error(loader.get("error.batch_update_invalid_overwrite"), 400)

    if not group_ids and not role_ids and not rule_ids:
        return None, _json_error(loader.get("error.batch_update_empty_changes"), 400)

    if group_ids:
        active_ids = set(GroupUtils.active_queryset(id__in=group_ids).values_list("id", flat=True))
        missing = [group_id for group_id in group_ids if group_id not in active_ids]
        if missing:
            return None, _json_error(loader.get("error.invalid_group_ids").format(ids=missing), 400)

    if role_ids:
        existing_role_ids = set(Role.objects.filter(id__in=role_ids).values_list("id", flat=True))
        missing_roles = [role_id for role_id in role_ids if role_id not in existing_role_ids]
        if missing_roles:
            return None, _json_error(loader.get("error.invalid_role_ids").format(ids=missing_roles), 400)
        admin_role = Role.objects.filter(name="admin", app="").first()
        auditor_role_id = ensure_platform_auditor_role().id
        identity_role_ids = {auditor_role_id}
        if admin_role:
            identity_role_ids.add(admin_role.id)
        if identity_role_ids.intersection(role_ids):
            return None, _json_error(loader.get("error.batch_update_identity_fields_forbidden"), 400)

    submitted_rules = []
    if rule_ids:
        rule_map = {rule.id: rule for rule in GroupDataRule.objects.filter(id__in=rule_ids)}
        missing_rules = [rule_id for rule_id in rule_ids if rule_id not in rule_map]
        if missing_rules:
            return None, _json_error(loader.get("error.batch_update_invalid_rule_ids").format(ids=missing_rules), 400)
        seen_org_app = {}
        for rule_id in rule_ids:
            rule = rule_map[rule_id]
            key = (rule.group_id, rule.app)
            previous = seen_org_app.get(key)
            if previous is not None and previous != rule_id:
                return None, _json_error(loader.get("error.batch_update_duplicate_org_app_rule"), 400)
            seen_org_app[key] = rule_id
            submitted_rules.append(rule)

    return {
        "user_ids": normalized_user_ids,
        "group_ids": group_ids,
        "role_ids": role_ids,
        "rules": submitted_rules,
        "overwrite_conflicts": overwrite_conflicts,
    }, None


def _classify_user(view, request, user, parsed, loader):
    from apps.system_mgmt.viewset.user_viewset import _resolve_synced_user_groups, _validate_local_user_group_changes

    is_valid, _error_response = view._validate_target_user_permission(request, user)
    if not is_valid:
        return {"status": "failed", "reason": "no_permission"}

    existing_groups = _existing_group_ids(user)
    existing_group_set = set(existing_groups)
    new_group_ids = [group_id for group_id in parsed["group_ids"] if group_id not in existing_group_set]
    merged_groups = existing_groups + new_group_ids

    if new_group_ids:
        if view._validate_group_scope_for_request(request, new_group_ids, loader):
            return {"status": "failed", "reason": "grant_scope_insufficient"}

        synced_new_ids = set(Group.objects.filter(id__in=new_group_ids, sync_source__isnull=False).values_list("id", flat=True))
        if user.sync_source_id is None:
            local_error = _validate_local_user_group_changes(merged_groups, user.group_list, loader=loader)
            if local_error or synced_new_ids:
                return {"status": "failed", "reason": "cannot_join_org"}
        else:
            if synced_new_ids:
                return {"status": "failed", "reason": "cannot_join_org"}
            privileged = False
            _merged, _new_local, group_error = _resolve_synced_user_groups(user, merged_groups, loader, privileged)
            if group_error:
                return {"status": "failed", "reason": "cannot_join_org"}

    existing_roles = _existing_role_ids(user)
    merged_roles = _ordered_unique(existing_roles + parsed["role_ids"])
    try:
        merged_roles = sanitize_submitted_roles(
            request.user,
            merged_roles,
            existing_ids=existing_roles,
            identity_transition=False,
        )
    except (ModuleRoleGrantError, ModuleRoleIdentityTransitionError):
        return {"status": "failed", "reason": "grant_scope_insufficient"}

    if parsed["rules"]:
        rule_org_ids = _ordered_unique(rule.group_id for rule in parsed["rules"])
        if view._validate_group_scope_for_request(request, rule_org_ids, loader):
            return {"status": "failed", "reason": "grant_scope_insufficient"}

    target_group_set = set(merged_groups)
    existing_rules = _user_rules_by_org_app(user)
    conflicts = []
    pending_rules = []
    overwrite_rules = []
    for rule in parsed["rules"]:
        if rule.group_id not in target_group_set:
            return {"status": "failed", "reason": "cannot_join_org"}
        current_rules = existing_rules.get((rule.group_id, rule.app), [])
        different_rules = [item for item in current_rules if item.id != rule.id]
        if different_rules:
            current = different_rules[0]
            conflicts.append(
                {
                    "user_id": user.id,
                    "username": user.username,
                    "group_id": rule.group_id,
                    "app": rule.app,
                    "current_rule_id": current.id,
                    "current_rule_name": current.name,
                    "submitted_rule_id": rule.id,
                    "submitted_rule_name": rule.name,
                }
            )
            overwrite_rules.append(rule)
            continue
        if current_rules:
            continue
        pending_rules.append(rule)

    if conflicts:
        return {
            "status": "conflict",
            "conflicts": conflicts,
            "merged_groups": merged_groups,
            "merged_roles": merged_roles,
            "pending_rules": pending_rules,
            "overwrite_rules": overwrite_rules,
        }

    return {
        "status": "ready",
        "merged_groups": merged_groups,
        "merged_roles": merged_roles,
        "pending_rules": pending_rules,
        "overwrite_rules": [],
    }


def _write_user(user_id, plan, overwrite_conflicts):
    with transaction.atomic():
        user = User.objects.select_for_update().get(id=user_id)
        user.group_list = plan["merged_groups"]
        user.role_list = plan["merged_roles"]
        user.save(update_fields=["group_list", "role_list"])

        if overwrite_conflicts:
            for rule in plan.get("overwrite_rules") or []:
                UserRule.objects.filter(
                    username=user.username,
                    domain=user.domain,
                    group_rule__group_id=rule.group_id,
                    group_rule__app=rule.app,
                ).exclude(group_rule_id=rule.id).delete()
                if not UserRule.objects.filter(username=user.username, domain=user.domain, group_rule_id=rule.id).exists():
                    UserRule.objects.create(username=user.username, domain=user.domain, group_rule_id=rule.id)

        for rule in plan.get("pending_rules") or []:
            if not UserRule.objects.filter(username=user.username, domain=user.domain, group_rule_id=rule.id).exists():
                UserRule.objects.create(username=user.username, domain=user.domain, group_rule_id=rule.id)

        cache.delete(f"menus-user:{user.id}")
        clear_user_permission_cache(user.username, user.domain)
        return user.id


def batch_update_users(view, request):
    loader = view._get_loader(request)
    parsed, error_response = _parse_request(request, loader)
    if error_response:
        return error_response

    users = User.objects.filter(id__in=parsed["user_ids"])
    user_map = {user.id: user for user in users}

    failed = []
    remaining = []
    for user_id in parsed["user_ids"]:
        user = user_map.get(user_id)
        if user is None:
            failed.append(_failed_item(user_id, "user_not_found"))
            continue
        classified = _classify_user(view, request, user, parsed, loader)
        if classified["status"] == "failed":
            failed.append(_failed_item(user_id, classified["reason"], user.username))
            continue
        remaining.append((user, classified))

    conflict_items = []
    pending_user_ids = []
    for user, classified in remaining:
        pending_user_ids.append(user.id)
        if classified["status"] == "conflict":
            conflict_items.extend(classified["conflicts"])

    if conflict_items and not parsed["overwrite_conflicts"]:
        logger.info(
            "event=batch_update_users_completed total=%s success=%s failed=%s conflict=%s overwrite=%s",
            len(parsed["user_ids"]),
            0,
            len(failed),
            len(conflict_items),
            False,
        )
        return JsonResponse(
            {
                "result": True,
                "data": {
                    "total": len(parsed["user_ids"]),
                    "success_ids": [],
                    "failed": failed,
                    "conflicts": conflict_items,
                    "pending_user_ids": pending_user_ids,
                    "overwrite_required": True,
                },
            }
        )

    success_ids = []
    for user, classified in remaining:
        try:
            success_ids.append(_write_user(user.id, classified, parsed["overwrite_conflicts"]))
        except Exception as error:
            logger.exception(
                "event=batch_update_user_failed user_id=%s failed_stage=%s error_type=%s",
                user.id,
                "write_user",
                type(error).__name__,
            )
            failed.append(_failed_item(user.id, "write_failed", user.username))

    if success_ids:
        log_operation(
            request,
            "update",
            "system-manager",
            f"批量编辑用户: 成功{len(success_ids)} 失败{len(failed)} (共{len(parsed['user_ids'])}个)",
            target_type="user",
            target_name="",
            outcome="success",
        )

    logger.info(
        "event=batch_update_users_completed total=%s success=%s failed=%s conflict=%s overwrite=%s",
        len(parsed["user_ids"]),
        len(success_ids),
        len(failed),
        0,
        parsed["overwrite_conflicts"],
    )
    return JsonResponse(
        {
            "result": True,
            "data": {
                "total": len(parsed["user_ids"]),
                "success_ids": success_ids,
                "failed": failed,
                "conflicts": [],
                "pending_user_ids": [],
                "overwrite_required": False,
            },
        }
    )
