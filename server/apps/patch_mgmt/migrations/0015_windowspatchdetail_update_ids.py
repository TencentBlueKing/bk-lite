from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("patch_mgmt", "0014_scan_setting_offline_catalog"),
    ]

    operations = [
        migrations.AddField(
            model_name="windowspatchdetail",
            name="update_ids",
            field=models.JSONField(default=list, verbose_name="微软更新目录编号"),
        ),
    ]
