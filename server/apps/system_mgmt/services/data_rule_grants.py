"""Save and copy helpers for data-permission rules.

The stored list can hold an all-instances grant and specific grants together.
This module does not interpret team as a permission.
"""

import copy

from apps.system_mgmt.models import GroupDataRule

_NONE_GRANT = {"id": "-1", "name": "specific", "permission": []}


def copy_allowed(source_app, source_org, app, org_id) -> bool:
    try:
        same_org = int(source_org) == int(org_id)
    except (TypeError, ValueError):
        return False
    return source_app == app and same_org


def iter_catalog_leaves(nodes, prefix=()):
    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        name = node.get("name")
        if name in (None, ""):
            continue
        path = prefix + (str(name),)
        children = node.get("children") or []
        if children:
            yield from iter_catalog_leaves(children, path)
        else:
            yield path


def fill_unadded_types(rules, catalog):
    """State every catalog leaf missing from rules as no instances.

    A leaf that is already present, including an explicit empty list, is left
    unchanged. Rows that are not passed through this function are not rewritten.
    """
    document = copy.deepcopy(rules) if isinstance(rules, dict) else {}
    for path in iter_catalog_leaves(catalog):
        _place_missing(document, path)
    return document


def _place_missing(document, path):
    current = document
    for part in path[:-1]:
        nxt = current.get(part) if isinstance(current, dict) else None
        if nxt is None:
            nxt = {}
            current[part] = nxt
        if not isinstance(nxt, dict):
            return
        current = nxt
    leaf = path[-1]
    if not isinstance(current, dict) or leaf in current:
        return
    current[leaf] = [dict(_NONE_GRANT)]


def copy_rule(source, *, app, org_id, name):
    """Insert one row with the stored rules when app and org both match.

    Returns None and inserts nothing otherwise. Does not fill unadded types
    and does not rewrite identities.
    """
    if source is None or not copy_allowed(source.app, source.group_id, app, org_id):
        return None
    if not str(name or "").strip():
        return None
    return GroupDataRule.objects.create(
        name=name,
        description=source.description,
        group_id=source.group_id,
        group_name=source.group_name,
        app=source.app,
        rules=copy.deepcopy(source.rules),
    )
