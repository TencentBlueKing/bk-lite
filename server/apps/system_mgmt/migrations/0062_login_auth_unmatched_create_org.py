from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("system_mgmt", "0061_group_is_builtin"),
    ]

    operations = [
        migrations.AddField(
            model_name="loginauthbinding",
            name="default_group_id",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
