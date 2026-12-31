from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("node_mgmt", "0058_cloudregion_zone_name"),
    ]

    operations = [
        migrations.AlterField(
            model_name="controllermanualinstallhost",
            name="node_id",
            field=models.CharField(blank=True, db_index=True, default="", max_length=100, verbose_name="节点ID"),
        ),
    ]
