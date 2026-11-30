from apps.core.openapi.registry import default_registry

ACTION_KINDS = {
    "auto": frozenset({"table", "http", "integration", "job_template"}),
    "manual_trigger": frozenset({"table", "http", "integration"}),
    "rule_trigger": frozenset({"table", "http", "integration"}),
}


def supports_action(node_type, kind):
    return isinstance(kind, str) and kind in ACTION_KINDS[node_type]


def unsupported_action(design):
    return next(
        (
            node
            for node in (design or {}).get("nodes", [])
            if node.get("type") in ACTION_KINDS and not supports_action(node["type"], (node.get("auto") or {}).get("kind"))
        ),
        None,
    )


def missing_platform_api(design):
    def fields(items):
        for field in items:
            yield field
            yield from fields(field.get("children") or [])

    schema = (design or {}).get("form_schema") or {}
    for field in fields(schema.get("fields") or []):
        snapshot = (field.get("fetch") or {}).get("snapshot") or {}
        config = snapshot.get("config") or {}
        if snapshot.get("kind") != "api" or config.get("transport") == "external":
            continue
        service, separator, path = str(config.get("path") or "").strip("/").partition("/")
        method = str(config.get("method") or "GET").upper()
        if not separator or not default_registry.find(service, path, method):
            return True
    return False
