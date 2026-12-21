from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("alerts", "0043_cloud_resource_event_actions"),
    ]

    operations = [
        migrations.AddField(
            model_name="notificationtemplatecontent",
            name="parameter_templates",
            field=models.JSONField(blank=True, default=dict, help_text="模板类渠道的变量表"),
        ),
        migrations.AlterField(
            model_name="notificationtemplatecontent",
            name="body_template",
            field=models.TextField(blank=True, default="", help_text="正文模板"),
        ),
    ]
