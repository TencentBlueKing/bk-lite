from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("node_mgmt", "0056_urldecode_header_secret_env"),
    ]

    operations = [
        migrations.AlterField(
            model_name="collectorconfiguration",
            name="collector",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                to="node_mgmt.collector",
                verbose_name="采集器",
            ),
        ),
    ]
