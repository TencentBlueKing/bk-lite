from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("cmdb", "0079_drop_collect_sync_status"),
    ]

    operations = [
        migrations.CreateModel(
            name="ScanFingerprintBinding",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True, verbose_name="Created Time")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="Updated Time")),
                ("model_id", models.CharField(help_text="CMDB 模型 ID", max_length=128, unique=True)),
                ("attr_map", models.JSONField(default=dict, help_text="host/port/process 到属性 ID")),
                ("inst_name_template", models.CharField(blank=True, default="", help_text="实例名模板", max_length=256)),
            ],
            options={
                "verbose_name": "扫描指纹映射",
                "verbose_name_plural": "扫描指纹映射",
            },
        ),
    ]
