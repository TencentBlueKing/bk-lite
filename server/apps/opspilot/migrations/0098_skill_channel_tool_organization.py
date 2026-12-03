from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("opspilot", "0097_skillconversation_flow_name"),
        ("system_mgmt", "0060_userloginlog_login_method_used_otp"),
    ]

    operations = [
        migrations.CreateModel(
            name="SkillChannelToolOrganization",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("team_id", models.PositiveIntegerField(blank=True, null=True, verbose_name="组织")),
                ("waiting", models.JSONField(blank=True, null=True, verbose_name="待选组织")),
                ("announce_pending", models.BooleanField(default=False, verbose_name="待说明组织")),
                (
                    "channel",
                    models.ForeignKey(
                        on_delete=models.deletion.CASCADE,
                        related_name="tool_organizations",
                        to="opspilot.skillchannel",
                        verbose_name="渠道",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=models.deletion.CASCADE,
                        related_name="skill_channel_tool_organizations",
                        to="system_mgmt.user",
                        verbose_name="平台用户",
                    ),
                ),
            ],
            options={
                "verbose_name": "渠道工具组织",
                "verbose_name_plural": "渠道工具组织",
                "db_table": "opspilot_skill_channel_tool_organization",
                "constraints": [
                    models.UniqueConstraint(fields=("channel", "user"), name="uniq_skill_channel_tool_org"),
                ],
            },
        ),
    ]
