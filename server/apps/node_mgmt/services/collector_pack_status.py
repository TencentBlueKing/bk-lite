from apps.node_mgmt.models import Collector


def get_collector_pack_status(collector_names: list) -> list:
    names = _normalize_names(collector_names)
    if not names:
        return []

    versions_by_name = {}
    for row in Collector.objects.filter(name__in=names).values("id", "name", "imported_package_version").order_by("id"):
        versions_by_name.setdefault(row["name"], []).append(row["imported_package_version"] or "")

    return [_status_item(name, versions_by_name.get(name, [])) for name in names]


def _normalize_names(collector_names):
    if not isinstance(collector_names, (list, tuple)):
        return []
    seen = set()
    names = []
    for item in collector_names:
        if not isinstance(item, str):
            continue
        name = item.strip()
        if not name or name in seen:
            continue
        seen.add(name)
        names.append(name)
    return names


def _status_item(name, versions):
    imported_version = next((version for version in versions if version.strip()), "")
    return {
        "name": name,
        "found": bool(versions),
        "has_imported_package": bool(imported_version),
        "imported_package_version": imported_version,
    }
