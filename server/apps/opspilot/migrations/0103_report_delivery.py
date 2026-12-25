from typing import ClassVar

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies: ClassVar = [("opspilot", "0102_conversation_order")]

    operations: ClassVar = [
        migrations.CreateModel(
            name="ReportDelivery",
            fields=[
                (
                    "run",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        primary_key=True,
                        related_name="report_delivery",
                        serialize=False,
                        to="opspilot.conversationrun",
                    ),
                ),
                ("file_type", models.CharField(max_length=4)),
                ("partial", models.BooleanField(default=False)),
                ("expires_at", models.DateTimeField(db_index=True)),
                ("draft", models.BinaryField(null=True)),
            ],
        ),
    ]
