import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("cmdb", "0077_collect_access_check"),
    ]

    operations = [
        migrations.AddField(
            model_name="collectmodels",
            name="sync_status",
            field=models.CharField(blank=True, default="", help_text="最近一轮已上报结果的同步状态", max_length=16),
        ),
        migrations.AddField(
            model_name="collectmodels",
            name="sync_round",
            field=models.CharField(blank=True, default="", help_text="同步状态对应的轮次身份", max_length=128),
        ),
        migrations.CreateModel(
            name="ImmediateCollectionRun",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("stage", models.CharField(max_length=16)),
                ("round_key", models.CharField(blank=True, default="", max_length=128)),
                ("operator", models.CharField(blank=True, default="", max_length=150)),
                ("started_at", models.DateTimeField()),
                ("finished_at", models.DateTimeField(blank=True, null=True)),
                ("error_stage", models.CharField(blank=True, default="", max_length=16)),
                ("error_code", models.CharField(blank=True, default="", max_length=64)),
                ("logs", models.JSONField(blank=True, default=list)),
                (
                    "collect_task",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="immediate_collection_runs",
                        to="cmdb.collectmodels",
                    ),
                ),
            ],
            options={
                "db_table": "cmdb_immediate_collection_run",
            },
        ),
        migrations.AddConstraint(
            model_name="immediatecollectionrun",
            constraint=models.UniqueConstraint(
                condition=models.Q(("finished_at__isnull", True)),
                fields=("collect_task",),
                name="cmdb_immediate_collect_one_open",
            ),
        ),
    ]
