from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("operation_analysis", "0041_datasource_portable_key"),
    ]

    operations = [
        migrations.AddField(
            model_name="excelmaterializationslot",
            name="query_hash",
            field=models.CharField(blank=True, default="", max_length=64, verbose_name="查询哈希"),
        ),
        migrations.AddField(
            model_name="excelmaterializationslot",
            name="query_snapshot",
            field=models.TextField(blank=True, default="", verbose_name="查询快照"),
        ),
    ]
