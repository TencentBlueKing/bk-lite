from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("node_mgmt", "0052_controller_install_page"),
    ]

    operations = [
        migrations.AddField(
            model_name="controllertasknode",
            name="controller_version",
            field=models.CharField(blank=True, default="", max_length=500, verbose_name="卸载时控制器版本"),
        ),
    ]
