from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("monitor", "0088_collectconfig_plugin_unique"),
    ]

    operations = [
        migrations.AddField(
            model_name="monitorpolicy",
            name="last_scan_result",
            field=models.CharField(blank=True, db_index=True, max_length=32, null=True, verbose_name="最近一次扫描结果"),
        ),
        migrations.AddField(
            model_name="monitorpolicy",
            name="last_scan_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="最近一次扫描时间"),
        ),
        migrations.AddField(
            model_name="monitorpolicy",
            name="last_scan_detail",
            field=models.JSONField(blank=True, default=dict, verbose_name="最近一次扫描明细"),
        ),
        migrations.AddField(
            model_name="monitoralert",
            name="notice_state",
            field=models.CharField(blank=True, db_index=True, max_length=32, null=True, verbose_name="通知结果"),
        ),
    ]
