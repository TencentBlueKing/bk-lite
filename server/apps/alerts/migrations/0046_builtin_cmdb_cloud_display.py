from django.db import migrations

PRESET_KEY = "builtin_cmdb_resource"
CLOUD_DISPLAY = "cloud_display"


def add_cloud_display(apps, schema_editor):
    rule_model = apps.get_model("alerts", "EnrichmentRule")
    for rule in rule_model.objects.filter(preset_key=PRESET_KEY):
        projection = list(rule.output_projection or [])
        if any(isinstance(item, dict) and item.get("source") == CLOUD_DISPLAY for item in projection):
            continue
        projection.append({"source": CLOUD_DISPLAY})
        rule.output_projection = projection
        rule.save(update_fields=["output_projection"])


def noop(apps, schema_editor):
    return


class Migration(migrations.Migration):
    dependencies = [
        ("alerts", "0045_notification_template_content_channel_id"),
    ]

    operations = [
        migrations.RunPython(add_cloud_display, noop),
    ]
