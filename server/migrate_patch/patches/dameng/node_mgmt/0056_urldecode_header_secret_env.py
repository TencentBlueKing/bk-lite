# 达梦补丁：分页锁改为 list_locked_batch，避免 LIMIT + FOR UPDATE。
from urllib.parse import unquote

from django.db import connections, migrations, transaction

from apps.core.logger import node_logger as logger
from apps.core.utils.crypto.aes_crypto import AESCryptor
from migrate_patch.patches.lock_compat import list_locked_batch

BATCH_SIZE = 100


def _env_names_for_field(field):
    from apps.monitor.services.vault_credential.secret_encoding import field_secret_names

    return {name.upper() for name in field_secret_names(field)}


def _key_matches_names(key, names):
    upper = str(key or "").upper()
    if upper in names:
        return True
    return any(upper.startswith(f"{name}__") for name in names)


def _legacy_encoded(field, collect_type, config_type):
    from apps.monitor.services.vault_credential.mapper import should_url_encode_secret

    return should_url_encode_secret(
        field.get("name"),
        collect_type,
        [config_type] if config_type else [],
        bool(field.get("encrypted")),
    )


def _plugin_decode_plan(plugin, collect_type, config_type):
    """Return env key names that were URL-encoded before and must now be restored."""
    from apps.monitor.models import MonitorPluginConfigTemplate, MonitorPluginUITemplate
    from apps.monitor.services.vault_credential.secret_encoding import collect_templates_for_plugin, secret_needs_url_encode

    if plugin is None:
        return set()
    plugin_id = getattr(plugin, "id", plugin)
    ui_row = MonitorPluginUITemplate.objects.filter(plugin_id=plugin_id).first()
    ui = ui_row.content if ui_row is not None and isinstance(ui_row.content, dict) else {}
    templates = list(MonitorPluginConfigTemplate.objects.filter(plugin_id=plugin_id).values_list("content", flat=True))
    if not templates:
        templates = collect_templates_for_plugin(plugin, ui)
    decode_names = set()
    for field in ui.get("form_fields") or []:
        if not isinstance(field, dict) or not field.get("encrypted"):
            continue
        if not _legacy_encoded(field, collect_type or ui.get("collect_type"), config_type):
            continue
        decided = secret_needs_url_encode(field, templates)
        if decided is False:
            decode_names.update(_env_names_for_field(field))
    return decode_names


def urldecode_header_secret_env_config(env_config, cryptor, decode_names):
    """Decrypt secrets that are no longer URL-encoded, undo encodeURIComponent, re-encrypt."""
    if not isinstance(env_config, dict) or not env_config or not decode_names:
        return env_config, 0

    rewritten = 0
    updated = dict(env_config)
    for key, value in env_config.items():
        if not _key_matches_names(key, decode_names) or not value:
            continue
        try:
            plaintext = cryptor.decode(str(value))
        except Exception as error:
            logger.debug(
                "event=header_secret_urldecode_skip key=%s failed_stage=aes_decode error_type=%s",
                key,
                type(error).__name__,
            )
            continue
        decoded = unquote(plaintext)
        if decoded == plaintext:
            continue
        updated[key] = cryptor.encode(decoded)
        rewritten += 1
    return updated, rewritten


def urldecode_stored_header_secrets(apps, schema_editor):
    """Restore plaintext for encrypted secrets that are not embedded in URL/DSN.

    Host/Hyper-V keep encoded values because collectors still unquote when
    credential_encoding=url. MongoDB/Postgres/MSSQL keep encoded DSN passwords.
    Literal percent sequences in passwords that were previously encoded remain
    round-trip safe: ``%40`` was stored as ``%2540``.
    """
    database_alias = schema_editor.connection.alias
    cryptor = AESCryptor()
    child_config = apps.get_model("node_mgmt", "ChildConfig")
    collect_config = apps.get_model("monitor", "CollectConfig")

    scanned = 0
    rewritten_rows = 0
    rewritten_fields = 0
    last_pk = ""
    plan_cache = {}
    while True:
        with transaction.atomic(using=database_alias):
            rows = list_locked_batch(
                child_config.objects.using(database_alias).filter(pk__gt=last_pk).order_by("pk"),
                BATCH_SIZE,
                connections[database_alias],
            )
            if not rows:
                break
            config_ids = [row.pk for row in rows]
            plugin_by_id = {
                str(item["id"]): item["monitor_plugin"]
                for item in collect_config.objects.using(database_alias).filter(pk__in=config_ids).values("id", "monitor_plugin")
            }
            plugins = {}
            plugin_ids = {pid for pid in plugin_by_id.values() if pid}
            if plugin_ids:
                monitor_plugin = apps.get_model("monitor", "MonitorPlugin")
                plugins = {plugin.id: plugin for plugin in monitor_plugin.objects.using(database_alias).filter(pk__in=plugin_ids)}
            for row in rows:
                scanned += 1
                plugin = plugins.get(plugin_by_id.get(str(row.pk)))
                cache_key = (getattr(plugin, "id", None), row.collect_type, row.config_type)
                if cache_key not in plan_cache:
                    plan_cache[cache_key] = _plugin_decode_plan(plugin, row.collect_type, row.config_type)
                updated, rewritten = urldecode_header_secret_env_config(row.env_config, cryptor, plan_cache[cache_key])
                if rewritten:
                    row.env_config = updated
                    row.save(update_fields=["env_config"], using=database_alias)
                    rewritten_rows += 1
                    rewritten_fields += rewritten
            last_pk = rows[-1].pk

    logger.info(
        "event=header_secret_urldecode_completed child_scanned=%s child_rows=%s child_fields=%s",
        scanned,
        rewritten_rows,
        rewritten_fields,
    )


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("node_mgmt", "0055_alter_collectoractiontask_action"),
        ("monitor", "0089_policy_scan_and_notice_state"),
    ]

    operations = [
        migrations.RunPython(urldecode_stored_header_secrets, migrations.RunPython.noop),
    ]
