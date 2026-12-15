import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("node_mgmt", "0053_controller_uninstall_version"),
    ]

    operations = [
        migrations.CreateModel(
            name="CollectorDispatchHold",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True, verbose_name="Created Time")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="Updated Time")),
                (
                    "collector",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to="node_mgmt.collector",
                        verbose_name="采集器",
                    ),
                ),
                (
                    "node",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to="node_mgmt.node",
                        verbose_name="节点",
                    ),
                ),
            ],
            options={
                "verbose_name": "采集器暂不下发",
                "verbose_name_plural": "采集器暂不下发",
                "unique_together": {("node", "collector")},
            },
        ),
        migrations.AddField(
            model_name="collectortask",
            name="collector_id",
            field=models.CharField(blank=True, db_index=True, default="", max_length=100, verbose_name="采集器ID"),
        ),
    ]
