from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("opspilot", "0101_conversation_branches")]

    operations = [
        migrations.AddField(
            model_name="conversationrun",
            name="position",
            field=models.PositiveBigIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="conversationrun",
            name="steer_context",
            field=models.CharField(max_length=64, default=""),
        ),
        migrations.AddIndex(
            model_name="conversationrun",
            index=models.Index(fields=["conversation", "position"], name="opspilot_turn_order"),
        ),
        migrations.AddField(
            model_name="conversationinstruction",
            name="inline",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="conversationinstruction",
            name="snapshot",
            field=models.TextField(default=""),
        ),
    ]
