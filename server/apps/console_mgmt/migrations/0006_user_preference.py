from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("console_mgmt", "0005_notification_targeting"),
    ]

    operations = [
        migrations.CreateModel(
            name="UserPreference",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("username", models.CharField(db_index=True, max_length=255, verbose_name="用户名")),
                ("domain", models.CharField(default="domain.com", max_length=255, verbose_name="域名")),
                ("key", models.CharField(max_length=64, verbose_name="偏好标识")),
                ("content", models.JSONField(default=dict, verbose_name="偏好内容")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="更新时间")),
            ],
            options={
                "verbose_name": "用户偏好",
                "verbose_name_plural": "用户偏好",
                "db_table": "console_mgmt_user_preference",
            },
        ),
        migrations.AddConstraint(
            model_name="userpreference",
            constraint=models.UniqueConstraint(fields=("username", "domain", "key"), name="uniq_console_user_preference"),
        ),
    ]
