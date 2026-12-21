from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("system_mgmt", "0062_login_auth_unmatched_create_org"),
    ]

    operations = [
        migrations.AlterField(
            model_name="channel",
            name="channel_type",
            field=models.CharField(
                choices=[
                    ("email", "Email"),
                    ("enterprise_wechat", "Enterprise Wechat"),
                    ("enterprise_wechat_bot", "Enterprise Wechat Bot"),
                    ("nats", "NATS"),
                    ("feishu_bot", "Feishu Bot"),
                    ("dingtalk_bot", "DingTalk Bot"),
                    ("teams_bot", "Teams Bot"),
                    ("custom_webhook", "Custom Webhook"),
                    ("sms", "SMS"),
                    ("voice", "Voice"),
                ],
                max_length=30,
            ),
        ),
    ]
