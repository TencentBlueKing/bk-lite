from django.db import migrations, models


def backfill_zone_name(apps, schema_editor):
    CloudRegion = apps.get_model("node_mgmt", "CloudRegion")
    for region in CloudRegion.objects.all().iterator():
        zone_name = (region.zone_name or "").strip() or region.name
        if region.zone_name != zone_name:
            region.zone_name = zone_name
            region.save(update_fields=["zone_name"])


def noop_reverse(apps, schema_editor):
    return None


class Migration(migrations.Migration):
    dependencies = [
        ("node_mgmt", "0057_collectorconfiguration_collector_nullable"),
    ]

    operations = [
        migrations.AddField(
            model_name="cloudregion",
            name="zone_name",
            field=models.CharField(blank=True, default="", max_length=100, verbose_name="云区域运行身份"),
        ),
        migrations.RunPython(backfill_zone_name, noop_reverse),
        migrations.AlterField(
            model_name="cloudregion",
            name="zone_name",
            field=models.CharField(max_length=100, unique=True, verbose_name="云区域运行身份"),
        ),
    ]
