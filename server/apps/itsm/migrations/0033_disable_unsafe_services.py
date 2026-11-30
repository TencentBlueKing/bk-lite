from django.db import migrations

ACTION_KINDS = {
    "auto": {"table", "http", "integration", "job_template"},
    "manual_trigger": {"table", "http", "integration"},
    "rule_trigger": {"table", "http", "integration"},
}


def _fields(items):
    for field in items:
        yield field
        yield from _fields(field.get("children") or [])


def _unsafe(design, registry):
    for node in (design or {}).get("nodes", []):
        node_type = node.get("type")
        kind = (node.get("auto") or {}).get("kind")
        if node_type in ACTION_KINDS and (not isinstance(kind, str) or kind not in ACTION_KINDS[node_type]):
            return True
    schema = (design or {}).get("form_schema") or {}
    for field in _fields(schema.get("fields") or []):
        snapshot = (field.get("fetch") or {}).get("snapshot") or {}
        config = snapshot.get("config") or {}
        if snapshot.get("kind") != "api" or config.get("transport") == "external":
            continue
        service, separator, path = str(config.get("path") or "").strip("/").partition("/")
        method = str(config.get("method") or "GET").upper()
        if not separator or not registry.find(service, path, method):
            return True
    return False


def disable_unsafe_services(apps, schema_editor):
    from apps.core.openapi.registry import default_registry

    Service = apps.get_model("itsm", "Service")
    services = Service.objects.using(schema_editor.connection.alias).filter(is_enabled=True).select_related("workflow__current_version")
    for service in services.iterator(chunk_size=200):
        version = service.workflow.current_version
        if version and _unsafe(version.design, default_registry):
            Service.objects.using(schema_editor.connection.alias).filter(pk=service.pk, is_enabled=True).update(is_enabled=False)


class Migration(migrations.Migration):
    dependencies = [("itsm", "0032_ticket_form_template")]
    operations = [migrations.RunPython(disable_unsafe_services, migrations.RunPython.noop)]
