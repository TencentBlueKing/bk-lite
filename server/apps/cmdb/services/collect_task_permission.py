from copy import deepcopy

from django.db.models import Q

from apps.cmdb.collection.physical_server_protocol import PHYSICAL_SERVER_MODEL_ID, resolve_physical_server_plugin_id
from apps.cmdb.constants.constants import CollectDriverTypes, CollectPluginTypes
from apps.cmdb.language.service import apply_collect_tree_translations
from apps.cmdb.models.collect_model import CollectModels
from apps.cmdb.models.custom_collect_plugin import CustomCollectPlugin
from apps.cmdb.services.collect_object_tree import get_collect_obj_tree
from apps.core.utils.permission_cache import clear_users_permission_cache
from apps.system_mgmt.models import GroupDataRule, UserRule
from apps.system_mgmt.nats.permissions import _prepare_user_rules_query

VIEW = "View"
OPERATE = "Operate"
ALL_ID = "0"
NONE_ID = "-1"
LEGACY_PLUGIN_TYPES = {choice[0] for choice in CollectPluginTypes.CHOICE}


def _as_str_id(value):
    return str(value) if value is not None else ""


def _permission_list(row):
    permission = row.get("permission") if isinstance(row, dict) else None
    if isinstance(permission, list):
        return [item for item in permission if item in {VIEW, OPERATE}]
    return []


def _union_permissions(*groups):
    merged = []
    for group in groups:
        for item in group or []:
            if item in {VIEW, OPERATE} and item not in merged:
                merged.append(item)
    if OPERATE in merged and VIEW not in merged:
        merged.insert(0, VIEW)
    return merged


def _plugin_pk(params):
    if not isinstance(params, dict):
        return None
    raw = params.get("custom_plugin_pk")
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _custom_plugin_id_map(plugin_pks):
    ids = [pk for pk in plugin_pks if pk]
    if not ids:
        return {}
    return dict(CustomCollectPlugin.objects.filter(id__in=ids).values_list("id", "plugin_id"))


def _task_fields(task):
    if isinstance(task, dict):
        params = task.get("params") if isinstance(task.get("params"), dict) else {}
        return {
            "id": task.get("id"),
            "model_id": task.get("model_id"),
            "driver_type": task.get("driver_type"),
            "task_type": task.get("task_type"),
            "params": params,
        }
    params = task.params if isinstance(getattr(task, "params", None), dict) else {}
    return {
        "id": getattr(task, "id", None),
        "model_id": getattr(task, "model_id", None),
        "driver_type": getattr(task, "driver_type", None),
        "task_type": getattr(task, "task_type", None),
        "params": params,
    }


def map_collect_object_id(task, plugin_ids=None):
    fields = _task_fields(task)
    params = fields["params"]
    plugin_pk = _plugin_pk(params)
    if plugin_pk:
        plugin_id = None
        if plugin_ids is not None:
            plugin_id = plugin_ids.get(plugin_pk)
        else:
            plugin_id = CustomCollectPlugin.objects.filter(id=plugin_pk).values_list("plugin_id", flat=True).first()
        return plugin_id or None

    model_id = fields["model_id"]
    driver_type = fields["driver_type"]
    protocol = params.get("collection_protocol")
    if model_id == PHYSICAL_SERVER_MODEL_ID:
        return resolve_physical_server_plugin_id(model_id, driver_type, protocol)
    if model_id == "ip":
        return "ip_discovery"
    return model_id or None


def collect_object_index(team_ids=None):
    index = {}
    group_ids = set()
    for group in get_collect_obj_tree(team_ids=team_ids):
        group_id = group.get("id")
        if group_id:
            group_ids.add(str(group_id))
        for child in group.get("children") or []:
            object_id = child.get("id")
            if not object_id:
                continue
            index[str(object_id)] = {
                "group_id": str(group_id),
                "object_id": str(object_id),
                "model_id": child.get("model_id"),
                "driver_type": child.get("type"),
                "task_type": child.get("task_type"),
                "custom_plugin_pk": child.get("custom_plugin_pk"),
                "credential_protocol": child.get("credential_protocol"),
            }
    return index, group_ids


def build_collect_task_permission_catalog(language=None, team_ids=None):
    tree = apply_collect_tree_translations(get_collect_obj_tree(team_ids=team_ids), language)
    children = []
    for group in tree:
        group_id = group.get("id")
        if not group_id:
            continue
        leaves = []
        for child in group.get("children") or []:
            object_id = child.get("id")
            if not object_id:
                continue
            leaves.append({"name": str(object_id), "display_name": child.get("name") or str(object_id)})
        if not leaves:
            continue
        children.append(
            {
                "name": str(group_id),
                "display_name": group.get("name") or str(group_id),
                "children": leaves,
            }
        )
    return children


def filter_tasks_by_collect_object(queryset, object_id, team_ids=None):
    object_index, group_ids = collect_object_index(team_ids=team_ids)
    meta = object_index.get(str(object_id))
    if meta is None:
        if str(object_id) in LEGACY_PLUGIN_TYPES and str(object_id) not in group_ids:
            return queryset.filter(task_type=object_id)
        return queryset.none()

    plugin_pk = meta.get("custom_plugin_pk")
    if plugin_pk:
        return queryset.filter(params__contains={"custom_plugin_pk": int(plugin_pk)})

    queryset = queryset.exclude(params__has_key="custom_plugin_pk")
    model_id = meta.get("model_id")
    driver_type = meta.get("driver_type")
    if model_id == PHYSICAL_SERVER_MODEL_ID and driver_type == CollectDriverTypes.PROTOCOL:
        protocol = meta.get("credential_protocol") or "ipmi"
        queryset = queryset.filter(model_id=PHYSICAL_SERVER_MODEL_ID, driver_type=CollectDriverTypes.PROTOCOL)
        if protocol == "redfish":
            return queryset.filter(params__collection_protocol="redfish")
        return queryset.filter(Q(params__collection_protocol="ipmi") | Q(params__collection_protocol__isnull=True))
    if model_id == PHYSICAL_SERVER_MODEL_ID:
        return queryset.filter(model_id=PHYSICAL_SERVER_MODEL_ID, driver_type=driver_type or CollectDriverTypes.JOB)
    if str(object_id) == "ip_discovery":
        return queryset.filter(model_id="ip")
    filters = {}
    if model_id:
        filters["model_id"] = model_id
    if driver_type:
        filters["driver_type"] = driver_type
    return queryset.filter(**filters) if filters else queryset.none()


def _iter_grant_rows(rule_data):
    if not isinstance(rule_data, list):
        return
    for row in rule_data:
        if isinstance(row, dict):
            yield row


def _legacy_and_nested(task_rules):
    legacy = {}
    nested = {}
    if not isinstance(task_rules, dict):
        return legacy, nested
    for key, value in task_rules.items():
        if isinstance(value, list):
            legacy[str(key)] = value
        elif isinstance(value, dict):
            nested[str(key)] = value
    return legacy, nested


def _nested_leaf_rows(nested, object_id):
    rows = []
    for group in nested.values():
        if isinstance(group, dict) and object_id in group:
            rows.extend(list(_iter_grant_rows(group.get(object_id))))
    return rows


def _grant_from_rows(rows, task_id):
    named = []
    all_permission = []
    saw_all = False
    for row in rows:
        row_id = _as_str_id(row.get("id"))
        if row_id == NONE_ID:
            continue
        permission = _permission_list(row)
        if row_id == ALL_ID:
            saw_all = True
            all_permission = _union_permissions(all_permission, permission or [VIEW, OPERATE])
            continue
        if row_id == _as_str_id(task_id):
            named = _union_permissions(named, permission)
    if saw_all:
        return _union_permissions(all_permission, named)
    return named


def permissions_from_task_rules(task_rules, task, object_id):
    fields = _task_fields(task)
    legacy, nested = _legacy_and_nested(task_rules)
    permissions = []
    task_type = fields["task_type"]
    task_id = fields["id"]
    if task_type in legacy:
        permissions = _union_permissions(permissions, _grant_from_rows(legacy[task_type], task_id))
    for rows in legacy.values():
        named = []
        for row in _iter_grant_rows(rows):
            if _as_str_id(row.get("id")) == _as_str_id(task_id):
                named = _union_permissions(named, _permission_list(row))
        permissions = _union_permissions(permissions, named)
    if object_id:
        permissions = _union_permissions(permissions, _grant_from_rows(_nested_leaf_rows(nested, object_id), task_id))
    return permissions


def summarize_user_grants(user, current_team, include_children=False):
    username = getattr(user, "username", None)
    domain = getattr(user, "domain", None) or "domain.com"
    if not username or current_team in (None, ""):
        return {"unrestricted": False, "docs": []}
    if getattr(user, "is_superuser", False):
        return {"unrestricted": True, "docs": []}
    prepared = _prepare_user_rules_query(current_team, username, domain, "cmdb", include_children)
    user_obj, query_group_ids, _admin_teams, has_guest_group, is_admin = prepared
    if user_obj and is_admin:
        return {"unrestricted": True, "docs": []}
    if user_obj:
        query = Q(group_rule__group_id__in=query_group_ids)
        if has_guest_group:
            query |= Q(group_rule__group_name="OpsPilotGuest")
    else:
        try:
            team_id = int(current_team)
        except (TypeError, ValueError):
            return {"unrestricted": False, "docs": []}
        query = Q(group_rule__group_id=team_id) | Q(group_rule__group_name="OpsPilotGuest")
    rules = list(UserRule.objects.filter(username=username, domain=domain, group_rule__app="cmdb").filter(query).select_related("group_rule"))
    if not rules:
        return {"unrestricted": True, "docs": []}
    task_docs = [rule.group_rule.rules for rule in rules if isinstance(rule.group_rule.rules, dict) and "task" in rule.group_rule.rules]
    if not task_docs:
        return {"unrestricted": True, "docs": []}
    return {"unrestricted": False, "docs": task_docs}


def summarize_request_grants(request):
    cached = getattr(request, "_collect_task_grants", None) if request is not None else None
    if cached is not None:
        return cached
    user = getattr(request, "user", None) if request is not None else None
    current_team = None
    include_children = False
    if request is not None:
        from apps.cmdb.utils.base import get_current_team_from_request

        current_team = get_current_team_from_request(request, required=False)
        include_children = request.COOKIES.get("include_children", "0") == "1"
    summary = summarize_user_grants(user, current_team, include_children)
    if request is not None:
        request._collect_task_grants = summary
    return summary


def task_permission_list(task, grant_summary, plugin_ids=None):
    if grant_summary.get("unrestricted"):
        return [VIEW, OPERATE]
    object_id = map_collect_object_id(task, plugin_ids=plugin_ids)
    permissions = []
    for rules in grant_summary.get("docs") or []:
        task_rules = rules.get("task") if isinstance(rules, dict) else None
        permissions = _union_permissions(permissions, permissions_from_task_rules(task_rules, task, object_id))
    return permissions


def filter_collect_queryset_by_grants(request, queryset):
    grant_summary = summarize_request_grants(request)
    if grant_summary["unrestricted"]:
        return queryset
    tasks = list(queryset)
    plugin_ids = _custom_plugin_id_map(_plugin_pk(_task_fields(task)["params"]) for task in tasks)
    visible_ids = [task.id for task in tasks if VIEW in task_permission_list(task, grant_summary, plugin_ids)]
    if not visible_ids:
        return queryset.none()
    return queryset.filter(id__in=visible_ids)


def task_has_permission(request, task, required):
    return required in task_permission_list(task, summarize_request_grants(request))


def user_task_has_permission(user, task, current_team, include_children, required):
    return required in task_permission_list(task, summarize_user_grants(user, current_team, include_children))


def can_create_collect_task(request, payload):
    grant_summary = summarize_request_grants(request)
    if grant_summary["unrestricted"]:
        return True
    object_id = map_collect_object_id(payload)
    if not object_id:
        return False
    task_type = _task_fields(payload)["task_type"]
    for rules in grant_summary.get("docs") or []:
        task_rules = rules.get("task") if isinstance(rules, dict) else None
        legacy, nested = _legacy_and_nested(task_rules)
        if task_type in legacy:
            for row in _iter_grant_rows(legacy[task_type]):
                permission = _permission_list(row) or [VIEW, OPERATE]
                if _as_str_id(row.get("id")) == ALL_ID and OPERATE in permission:
                    return True
        for row in _iter_grant_rows(_nested_leaf_rows(nested, object_id)):
            permission = _permission_list(row) or [VIEW, OPERATE]
            if _as_str_id(row.get("id")) == ALL_ID and OPERATE in permission:
                return True
    return False


def _merge_grant_rows(existing, incoming):
    by_id = {}
    for row in list(existing or []) + list(incoming or []):
        if not isinstance(row, dict):
            continue
        row_id = _as_str_id(row.get("id"))
        if not row_id or row_id == NONE_ID:
            continue
        current = by_id.get(row_id, {"id": row_id, "name": row.get("name") or row_id, "permission": []})
        current["permission"] = _union_permissions(current.get("permission"), _permission_list(row) or [VIEW])
        if row.get("name"):
            current["name"] = row.get("name")
        by_id[row_id] = current
    if not by_id:
        return [{"id": NONE_ID, "name": "specific", "permission": []}]
    if ALL_ID in by_id:
        all_row = by_id[ALL_ID]
        named = [row for row_id, row in by_id.items() if row_id != ALL_ID]
        return [all_row, *named]
    return list(by_id.values())


def _ensure_nested_leaf(task_rules, group_id, object_id):
    group = task_rules.get(group_id)
    if not isinstance(group, dict):
        group = {}
        task_rules[group_id] = group
    if object_id not in group or not isinstance(group.get(object_id), list):
        group[object_id] = []
    return group[object_id]


def project_legacy_task_rules(rules, group_id=None):
    document = deepcopy(rules) if isinstance(rules, dict) else {}
    task_rules = document.get("task")
    if not isinstance(task_rules, dict):
        return document
    legacy, _nested = _legacy_and_nested(task_rules)
    if not legacy:
        return document

    team_ids = [group_id] if group_id not in (None, "") else None
    object_index, _group_ids = collect_object_index(team_ids=team_ids)
    named_ids = []
    for rows in legacy.values():
        for row in _iter_grant_rows(rows):
            row_id = _as_str_id(row.get("id"))
            if row_id not in {ALL_ID, NONE_ID, ""}:
                named_ids.append(row_id)
    tasks = {
        str(task.id): task
        for task in CollectModels.objects.filter(id__in=named_ids).only("id", "name", "model_id", "driver_type", "task_type", "params", "team")
    }
    plugin_ids = _custom_plugin_id_map(_plugin_pk(task.params) for task in tasks.values())

    for plugin_type, rows in legacy.items():
        all_row = None
        named_rows = []
        for row in _iter_grant_rows(rows):
            row_id = _as_str_id(row.get("id"))
            if row_id == NONE_ID:
                continue
            if row_id == ALL_ID:
                all_row = row
            else:
                named_rows.append(row)
        if all_row is not None:
            permission = _permission_list(all_row) or [VIEW, OPERATE]
            object_ids = set()
            task_qs = list(CollectModels.objects.filter(task_type=plugin_type, is_system=False))
            if group_id not in (None, ""):
                task_qs = [task for task in task_qs if str(group_id) in {str(item) for item in (task.team or [])}]
            plugin_ids.update(_custom_plugin_id_map(_plugin_pk(task.params) for task in task_qs))
            for task in task_qs:
                object_id = map_collect_object_id(task, plugin_ids=plugin_ids)
                if object_id:
                    object_ids.add(object_id)
            for object_id in object_ids:
                meta = object_index.get(object_id)
                if not meta:
                    continue
                leaf = _ensure_nested_leaf(task_rules, meta["group_id"], object_id)
                task_rules[meta["group_id"]][object_id] = _merge_grant_rows(leaf, [{"id": ALL_ID, "name": "All", "permission": permission}])
        for row in named_rows:
            task = tasks.get(_as_str_id(row.get("id")))
            if task is None:
                continue
            object_id = map_collect_object_id(task, plugin_ids=plugin_ids)
            meta = object_index.get(object_id) if object_id else None
            if not meta:
                continue
            leaf = _ensure_nested_leaf(task_rules, meta["group_id"], object_id)
            task_rules[meta["group_id"]][object_id] = _merge_grant_rows(leaf, [row])
        if isinstance(task_rules.get(plugin_type), list):
            task_rules.pop(plugin_type, None)
    document["task"] = task_rules
    return document


def prepare_cmdb_rules_for_save(submitted, stored, group_id, catalog):
    from apps.system_mgmt.services.data_rule_grants import fill_unadded_types

    merged = deepcopy(submitted) if isinstance(submitted, dict) else {}
    stored_task = stored.get("task") if isinstance(stored, dict) else None
    submitted_task = merged.get("task")
    if isinstance(stored_task, dict):
        if not isinstance(submitted_task, dict):
            merged["task"] = deepcopy(stored_task)
        else:
            for key, value in stored_task.items():
                if isinstance(value, list) and key not in submitted_task:
                    submitted_task[key] = deepcopy(value)
    projected = project_legacy_task_rules(merged, group_id=group_id)
    return fill_unadded_types(projected, catalog)


def remove_collect_task_from_rules(group_ids, instance_id):
    target = str(instance_id)
    updated_ids = []
    rules = GroupDataRule.objects.filter(group_id__in=group_ids, app="cmdb")
    for rule in rules:
        document = deepcopy(rule.rules) if isinstance(rule.rules, dict) else {}
        task_rules = document.get("task")
        if not isinstance(task_rules, dict):
            continue
        changed = False
        for key, value in list(task_rules.items()):
            if isinstance(value, list):
                next_list, row_changed = _remove_id_from_rows(value, target)
                if row_changed:
                    task_rules[key] = next_list
                    changed = True
            elif isinstance(value, dict):
                for object_id, rows in list(value.items()):
                    next_list, row_changed = _remove_id_from_rows(rows, target)
                    if row_changed:
                        value[object_id] = next_list
                        changed = True
        if changed:
            document["task"] = task_rules
            rule.rules = document
            rule.save(update_fields=["rules"])
            updated_ids.append(rule.id)
    if updated_ids:
        affected = list(UserRule.objects.filter(group_rule_id__in=updated_ids).values("username", "domain"))
        if affected:
            clear_users_permission_cache(affected)
    return len(updated_ids)


def _remove_id_from_rows(rows, target):
    if not isinstance(rows, list):
        return rows, False
    retained = [row for row in rows if not isinstance(row, dict) or _as_str_id(row.get("id")) != target]
    if len(retained) == len(rows):
        return rows, False
    return retained or [{"id": NONE_ID, "name": "specific", "permission": []}], True
