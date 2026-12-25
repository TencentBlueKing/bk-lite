from django.db import migrations, models


def drop_instance_contents(apps, schema_editor):
    content = apps.get_model("alerts", "NotificationTemplateContent")
    content.objects.filter(channel_id__isnull=False).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("alerts", "0044_notification_template_parameter_templates"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="notificationtemplatecontent",
            name="alerts_notification_template_channel_uniq",
        ),
        migrations.AddField(
            model_name="notificationtemplatecontent",
            name="channel_id",
            field=models.PositiveBigIntegerField(blank=True, help_text="按实例保存的通知渠道 ID", null=True),
        ),
        migrations.AddConstraint(
            model_name="notificationtemplatecontent",
            constraint=models.UniqueConstraint(
                condition=models.Q(channel_id__isnull=True),
                fields=("template", "channel_type"),
                name="alerts_notification_template_channel_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="notificationtemplatecontent",
            constraint=models.UniqueConstraint(
                condition=models.Q(channel_id__isnull=False),
                fields=("template", "channel_id"),
                name="alerts_notification_template_channel_id_uniq",
            ),
        ),
        migrations.RunPython(migrations.RunPython.noop, drop_instance_contents),
    ]
